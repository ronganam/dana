"""Money alerts: what Dana notices in the user's money, emitted as events that watches act on
(docs/money.md, "Alerts").

Kinds (:data:`KINDS`), each a money event (``event_types.py``) emitted once per key (``money_events``):

- ``low_balance`` → ``money.forecast.low``: the forecast's bank balance goes below :data:`FLOOR_AGOROT` within
  :data:`LOW_DAYS` days (key ``low_balance:<date>``), with what is charged that day.
- ``unusual`` → ``money.charge.unusual``: an unusual or duplicate charge of the last :data:`UNUSUAL_DAYS` days
  (``insights.unusual``: neither answered by the user nor explained elsewhere; ``unusual:<transaction id>``).
- ``salary`` → ``money.income.late``: the salary has not arrived :data:`SALARY_LATE_DAYS` days after its usual
  day (``salary:<expected date>``).
- ``renewal`` → ``money.bill.due`` (``kind`` yearly): a yearly charge (an insurance renewal, the car licence)
  within :data:`RENEWAL_DAYS` days (``renewal:<merchant key>:<date>``).
- ``card_bill`` → ``money.bill.due`` (``kind`` card_bill): a card bill in the next :data:`BILL_DAYS` days
  (``card_bill:<account id>:<date>``); ``bigger_than_usual`` when it is much bigger than the card's usual bill.
- ``price`` → ``money.price.changed``: a regular charge whose new price started in the last :data:`PRICE_DAYS`
  days (``price:<merchant key>:<since>``).
- ``move`` → ``money.saving.suggested``: once a month, "this month's move": the best open way to save
  (``savings.overview``'s first open, active item with a saving), with its first step (``move:<YYYY-MM>``; the
  item key in the data, for the Now card :func:`month_move`).

Delivery is the watches': each kind has a **default watch** (:data:`DEFAULTS`: an event trigger on its event, a
notify action whose text is the event's ``text``), made once per user by :func:`ensure_defaults` through the watches
add-on's ``watch_create`` provider (``money_default_watches`` keeps which; a deleted one is not made again). The user
sees, pauses and changes them on the Watches page like any watch. Nobody asked for these, so each tells the user as
its kind ``money.<kind>`` (``Addon(says=)``, docs/speak.md): now, at a good moment or only shown, asked right before
whether it still holds (:func:`holds`).

:func:`candidates` is pure (the tests); :func:`tick` runs from the addon's job: only between
:data:`QUIET_UNTIL` and :data:`QUIET_FROM` local time, at most :data:`PER_TICK` events a run.
"""

import datetime
import logging
import statistics
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from core import clock
from core.addons import registry, store as connections
from core.users import User
from addons.money import config, dashboard, event_types, insights, periods, plan, savings, store

logger = logging.getLogger(__name__)

KINDS = {"low_balance": "money.forecast.low", "unusual": "money.charge.unusual", "salary": "money.income.late",
         "renewal": "money.bill.due", "card_bill": "money.bill.due", "price": "money.price.changed",
         "move": "money.saving.suggested"}
FLOOR_AGOROT = dashboard.LOW_BALANCE_AGOROT
LOW_DAYS = 14
UNUSUAL_DAYS = 2
SALARY_LATE_DAYS = 2
RENEWAL_DAYS = 14
BILL_DAYS = 5
PRICE_DAYS = 14
# A card bill is "bigger than usual" at this share of the median of its last bills, and this much more.
BILL_FACTOR = 1.25
BILL_MIN_MORE = 100_000
BILL_HISTORY = 6
QUIET_UNTIL = datetime.time(8, 0)
QUIET_FROM = datetime.time(21, 30)
PER_TICK = 3
# How long a default watch runs: for good (it is paused or deleted by the user).
DEFAULT_YEARS = 20
# The page a notice opens.
PAGE = "/money"
WATCH_PROVIDER = "watch_create"

# kind → (the watch's title, its event, its conditions): one default watch per alert kind.
DEFAULTS: Dict[str, tuple] = {
    "low_balance": ("Money: the bank balance may run low", "money.forecast.low",
                    [{"field": "days", "op": "lte", "value": LOW_DAYS}]),
    "unusual": ("Money: an unusual charge", "money.charge.unusual",
                [{"field": "reason", "op": "in", "value": "large|first_time|duplicate"}]),
    "salary": ("Money: the salary is late", "money.income.late",
               [{"field": "days_late", "op": "gte", "value": SALARY_LATE_DAYS}]),
    "renewal": ("Money: a yearly charge renews soon", "money.bill.due",
                [{"field": "kind", "op": "eq", "value": "yearly"}]),
    "card_bill": ("Money: a bigger card bill", "money.bill.due",
                  [{"field": "kind", "op": "eq", "value": "card_bill"},
                   {"field": "bigger_than_usual", "op": "eq", "value": "yes"}]),
    "price": ("Money: a regular charge changed its price", "money.price.changed",
              [{"field": "change", "op": "ne", "value": 0}]),
    "move": ("Money: this month's way to save", "money.saving.suggested",
             [{"field": "saving_high", "op": "gt", "value": 0}]),
}


@dataclass(frozen=True)
class Notice:
    key: str
    kind: str
    title: str
    text: str
    data: Dict[str, Any] = field(default_factory=dict)
    # The last moment telling it helps (None: any time).
    by: Optional[datetime.datetime] = None

    @property
    def event(self) -> str:
        return KINDS[self.kind]

    def event_data(self) -> Dict[str, Any]:
        return {**self.data, "title": self.title, "text": self.text, "key": self.key,
                "by": self.by.isoformat() if self.by else "", "open": PAGE}


def _major(agorot: Optional[int]) -> float:
    return round((agorot or 0) / 100, 2)


def _before(d: datetime.date) -> datetime.datetime:
    """The last moment before the day ``d`` begins: money can still be moved, prices compared."""
    return datetime.datetime.combine(d, datetime.time(), tzinfo=clock.get_timezone())


def _day(d: datetime.date, today: datetime.date) -> str:
    return f"{d.strftime('%a')} {periods.short_date(d, d.year != today.year)}"


def _bill_history(book: dashboard.Book, card_id: str, today: datetime.date) -> List[int]:
    """The card's last :data:`BILL_HISTORY` bills before today (its rows summed per charge date)."""
    per: Dict[str, int] = {}
    for r in book.rows:
        if r.get("account_id") == card_id and r.get("charge_date") and r["charge_date"] < today.isoformat():
            per[r["charge_date"]] = per.get(r["charge_date"], 0) - r["amount"]
    return [v for _, v in sorted(per.items())[-BILL_HISTORY:] if v > 0]


def candidates(book: dashboard.Book, today: datetime.date, *, forecast: Optional[Dict[str, Any]],
               unusual: Sequence[Dict[str, Any]], saving_items: Sequence[Dict[str, Any]]) -> List[Notice]:
    """Everything worth an event today (pure; :func:`tick` drops those emitted before)."""
    sh = store.money_text
    out: List[Notice] = []
    if forecast:
        # From today on: the forecast starts on the day the bank was last read.
        last = (today + datetime.timedelta(days=LOW_DAYS)).isoformat()
        low = next((p for p in forecast["series"][1:]
                    if today.isoformat() <= p["date"] <= last and p["balance"] < FLOOR_AGOROT), None)
        if low:
            d = datetime.date.fromisoformat(low["date"])
            that_day = sorted((e for e in forecast["events"] if e["date"] == low["date"] and e["amount"] < 0),
                              key=lambda e: e["amount"])
            why = f" — {that_day[0]['label']} ({sh(-that_day[0]['amount'])}) is due that day" if that_day else ""
            out.append(Notice(f"low_balance:{low['date']}", "low_balance", "Your bank balance may run low",
                              f"Expected {sh(low['balance'])} on {_day(d, today)}{why}.",
                              {"date": low["date"], "days": (d - today).days, "balance": _major(low["balance"]),
                               "floor": _major(FLOOR_AGOROT), "due": that_day[0]["label"] if that_day else "",
                               "due_amount": _major(-that_day[0]["amount"]) if that_day else 0},
                              # Low today: money can still be moved until the day ends.
                              _before(max(d, today + datetime.timedelta(days=1)))))
        for e in forecast["events"]:
            if e["kind"] != "card_bill" or not e.get("account_id"):
                continue
            d = datetime.date.fromisoformat(e["date"])
            if not today <= d <= today + datetime.timedelta(days=BILL_DAYS):
                continue
            past = _bill_history(book, e["account_id"], today)
            usual = int(statistics.median(past)) if len(past) >= 3 else None
            amount = -e["amount"]
            bigger = usual is not None and amount >= usual * BILL_FACTOR and amount - usual >= BILL_MIN_MORE
            title = f"A bigger card bill on {_day(d, today)}" if bigger else f"Card bill on {_day(d, today)}"
            text = (f"{e['label']}: about {sh(amount)}, {sh(amount - usual)} more than its usual {sh(usual)}."
                    if bigger else f"{e['label']}: about {sh(amount)}"
                    + (f" (usually {sh(usual)})." if usual else "."))
            out.append(Notice(f"card_bill:{e['account_id']}:{e['date']}", "card_bill", title, text,
                              {"kind": "card_bill", "counterparty": e["label"], "amount": _major(amount),
                               "usual": _major(usual), "bigger_than_usual": "yes" if bigger else "no",
                               "date": e["date"], "days": (d - today).days, "payments": 1}, _before(d)))
    for u in unusual:
        t = u["transaction"]
        out.append(Notice(f"unusual:{t['id']}", "unusual", u["title"], u["why"][:1].upper() + u["why"][1:] + ".",
                          {"transaction_id": t["id"], "amount": _major(t["amount"]), "counterparty": t["merchant"],
                           "account": t["account_label"], "reason": u["reason"], "why": u["why"],
                           "typical": _major(u.get("typical")), "card": f"money:{t['id']}"}))
    pay = plan.salary(book)
    if pay is not None:
        expected = dashboard.bank_day(datetime.date.fromisoformat(pay["next_date"]))
        last = datetime.date.fromisoformat(pay["dates"][-1])
        if expected > last and (today - expected).days >= SALARY_LATE_DAYS:
            out.append(Notice(f"salary:{expected.isoformat()}", "salary", "Your salary hasn't arrived",
                              f"{pay['merchant']} usually pays about {sh(pay['amount'])} by {_day(expected, today)}; "
                              f"nothing has reached the bank yet.",
                              {"counterparty": pay["merchant"], "amount": _major(pay["amount"]),
                               "expected_date": expected.isoformat(), "days_late": (today - expected).days}))
    for y in book.yearly:
        d = datetime.date.fromisoformat(y["next_date"])
        if today <= d <= today + datetime.timedelta(days=RENEWAL_DAYS):
            n = y.get("payments") or 1
            payments = f" in {n} payments" if n > 1 else ""
            out.append(Notice(f"renewal:{y['merchant_key']}:{y['next_date']}", "renewal",
                              f"{y['merchant']} renews on {_day(d, today)}",
                              f"Last year it was {sh(y['amount'])}{payments}. A good moment to compare prices.",
                              {"kind": "yearly", "counterparty": y["merchant"], "amount": _major(y["amount"]),
                               "usual": _major(y["amount"]), "bigger_than_usual": "no", "date": y["next_date"],
                               "days": (d - today).days, "payments": n}, _before(d)))
    for c in book.charges:
        ch = c.get("price_change")
        if not ch or (today - datetime.date.fromisoformat(ch["since"])).days > PRICE_DAYS:
            continue
        diff = ch["to"] - ch["from"]
        word = "went up" if diff > 0 else "went down"
        out.append(Notice(f"price:{c['merchant_key']}:{ch['since']}", "price", f"{c['merchant']}'s price {word}",
                          f"{sh(ch['from'])} → {sh(ch['to'])} ({insights.cadence_text(c['cadence'])}).",
                          {"counterparty": c["merchant"], "old_amount": _major(ch["from"]), "new_amount": _major(ch["to"]),
                           "change": _major(diff), "change_pct": round(diff / ch["from"] * 100, 1) if ch["from"] else 0,
                           "cadence": c["cadence"], "since": ch["since"]}))
    pick = month_pick(saving_items)
    if pick is not None:
        s = pick["saving"]
        saves = f"{sh(s['low'])}–{sh(s['high'])}" if s["low"] != s["high"] else sh(s["high"])
        step = pick["steps"][0]["text"] if pick.get("steps") else ""
        out.append(Notice(f"move:{today.strftime('%Y-%m')}", "move", f"This month's move: {pick['title']}",
                          f"Saves {saves} a year." + (f" First step: {step}" if step else ""),
                          {"saving": pick["key"], "saving_low": _major(s["low"]), "saving_high": _major(s["high"]),
                           "step": step}))
    return out


def month_pick(saving_items: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The best open way to save: the first open, active item with a saving (``savings.overview`` ranks them)."""
    return next((i for i in saving_items if i["group"] == "save" and i["status"] == "open" and i["active"]
                 and i.get("saving")), None)


def month_move(user: User, today: datetime.date) -> Optional[str]:
    """The savings item key of this month's move, once it was emitted (None before)."""
    return (event_types.emitted(user, f"move:{today.strftime('%Y-%m')}") or {}).get("saving")


def holds(user: User, key: str, data: Dict[str, Any], today: datetime.date) -> bool:
    """Whether what was noticed under ``key`` still holds: the balance still runs low that day, the charge is still
    unexplained and unanswered, the salary still missing, the bill or renewal still ahead, the price still changed,
    the way to save still open."""
    kind = key.partition(":")[0]
    if kind == "unusual":
        row = store.txn_rows(user, "t.id = ?", (str(data["transaction_id"]),))
        return bool(row) and any(u["transaction"]["id"] == row[0]["id"]
                                 for u in insights.unusual(user, str(row[0]["purchase_date"])))
    book = dashboard.load(user, today)
    if kind == "move":
        return key == f"move:{today.strftime('%Y-%m')}" and any(
            i["key"] == data["saving"] and i["status"] == "open" and i["active"]
            for i in savings.overview(user, today, book)["items"])
    forecast = dashboard.forecast(user, 60, book) if kind in ("low_balance", "card_bill") else None
    found = candidates(book, today, forecast=forecast, unusual=[], saving_items=[])
    return any(n.key == key and (kind != "card_bill" or n.data["bigger_than_usual"] == data["bigger_than_usual"])
               for n in found)


def _emitted_keys(user: User) -> set:
    with store.db() as conn:
        return {r["key"] for r in conn.execute("SELECT key FROM money_events WHERE user_id = ?", (user.id,))}


def due(user: User, now: datetime.datetime) -> List[Notice]:
    """What to emit now: not emitted before, only outside quiet hours."""
    if not QUIET_UNTIL <= now.time() < QUIET_FROM:
        return []
    today = now.date()
    book = dashboard.load(user, today)
    fc = dashboard.forecast(user, 60, book)
    unusual = insights.unusual(user, today - datetime.timedelta(days=UNUSUAL_DAYS - 1))
    items: List[Dict[str, Any]] = []
    try:
        items = savings.overview(user, today, book)["items"]
    except Exception as e:
        logger.warning(f"Money alerts: savings for user {user.id} failed: {e}")
    sent = _emitted_keys(user)
    return [n for n in candidates(book, today, forecast=fc, unusual=unusual, saving_items=items) if n.key not in sent]


async def tick(user: User, now: datetime.datetime) -> List[str]:
    """Make the default watches still missing, then emit what is due (at most :data:`PER_TICK`); the keys emitted."""
    if not connections.is_connected(user, config.ADDON):
        return []
    try:
        await ensure_defaults(user, now)
    except Exception as e:
        logger.warning(f"Money default watches for user {user.id} failed: {e}")
    out = []
    for n in due(user, now)[:PER_TICK]:
        if event_types.emit_once(user, n.key, n.event, n.event_data()):
            out.append(n.key)
    return out


# --- Default watches ----------------------------------------------------------------------------

def default_spec(kind: str, now: datetime.datetime) -> Dict[str, Any]:
    """The watch spec of ``kind``'s default watch (docs/watches.md, "The spec")."""
    title, event, where = DEFAULTS[kind]
    end = now.replace(year=now.year + DEFAULT_YEARS, month=1, day=1)
    return {"title": title, "kind": "watch",
            "triggers": [{"id": "t1", "kind": "event", "event_type": event, "where": where}],
            "repeat": "each", "cooldown_minutes": 0, "window_end": end.strftime("%Y-%m-%d %H:%M"),
            "on_match": [{"type": "notify", "text": "{text}", "urgency": "now"}]}


def defaults(user: User) -> List[Dict[str, Any]]:
    """The user's default money watches as the money screen lists them: ``{kind, title, event, watch_id}``
    (``watch_id`` None until made: without the watches add-on)."""
    with store.db() as conn:
        rows = {r["kind"]: r for r in conn.execute("SELECT kind, watch_id FROM money_default_watches WHERE user_id = ?",
                                                    (user.id,))}
    return [{"kind": k, "title": DEFAULTS[k][0], "event": DEFAULTS[k][1],
             "watch_id": rows[k]["watch_id"] if k in rows else None} for k in DEFAULTS]


async def ensure_defaults(user: User, now: datetime.datetime) -> List[str]:
    """Make the user's default money watches not made yet (a new user gets them all, active), through the
    watches add-on (nothing without it); returns the kinds made."""
    if registry.provider(WATCH_PROVIDER, user) is None:
        return []
    with store.db() as conn:
        rows = {r["kind"]: dict(r) for r in conn.execute(
            "SELECT kind, status, watch_id FROM money_default_watches WHERE user_id = ?", (user.id,))}
        for kind in DEFAULTS:
            if kind not in rows:
                conn.execute("INSERT OR IGNORE INTO money_default_watches (user_id, kind, status) VALUES (?, ?, 'active')",
                             (user.id, kind))
                rows[kind] = {"kind": kind, "status": "active", "watch_id": None}
    made = []
    for kind in DEFAULTS:
        if rows[kind]["watch_id"]:
            continue
        title = DEFAULTS[kind][0]
        _, watch_id = await registry.answer(WATCH_PROVIDER, user, default_spec(kind, now),
                                            f"{title} (a money alert Dana set up)", rows[kind]["status"],
                                            say_kind=f"{config.ADDON}.{kind}")
        if not watch_id:
            continue
        with store.db() as conn:
            conn.execute("UPDATE money_default_watches SET watch_id = ?, created_at = ? WHERE user_id = ? AND kind = ? "
                         "AND watch_id IS NULL", (str(watch_id), store.now_iso(), user.id, kind))
        made.append(kind)
    return made
