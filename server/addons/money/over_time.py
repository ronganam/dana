"""Tracked money over time (docs/money.md, "Money over time").

**Tracked money** = the bank balance + the investment accounts' value − the card bills not paid yet. It is what
Dana can see, not net worth: accounts Dana cannot read (a pension, a savings plan elsewhere) are added by hand as
**own accounts** (:func:`add_account`: an investment account of company ``manual`` whose value the user updates;
each update is a day's value in ``money_account_values``).

- The past: the bank balance rebuilt day by day from its rows (``dashboard.balance_history``), each investment
  account's stored daily values (the last one on or before the day), and the card rows bought on or before the
  day and charged after it (one without a charge date: on the card's billing day). Since the bank was last
  read its balance then is used, with the bills charged since still owed, the point marked ``partial``.
- The future (up to ``dashboard.FORECAST_MAX_DAYS``): the bank forecast's balance and range on the day, the
  investments at today's value (the range widening by their monthly swings of the last year), minus the card
  bills charged in the month after the day.

:func:`over_time` is the money screen's chart and the ``money_over_time`` tool; amounts in minor units.
"""

import bisect
import datetime
import math
import statistics
import uuid
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from core.users import User
from addons.money import dashboard, periods, store

MAX_MONTHS = 36
AHEAD_MONTHS = 12
# Card bills "not paid yet" ahead of a future day: those charged within this many days after it.
BILL_WINDOW_DAYS = 31
LABEL = "Tracked money"
ABOUT = ("Bank balance + investments − card bills not paid yet. Only the accounts Dana can see: not net worth "
         "(add the others as your own accounts).")


class Invalid(ValueError):
    """A value or date that is refused (``field`` says which)."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def _month_end(d: datetime.date) -> datetime.date:
    nxt = (d.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return nxt - datetime.timedelta(days=1)


def _values(user: User, accounts: List[Dict[str, Any]]) -> Dict[str, Tuple[List[str], List[int]]]:
    """Each visible investment account's stored values: account id → (dates, values), oldest first."""
    ids = [a["id"] for a in accounts if a["kind"] == "investment" and not a.get("hidden")]
    out: Dict[str, Tuple[List[str], List[int]]] = {i: ([], []) for i in ids}
    if ids:
        with store.db() as conn:
            for r in conn.execute(f"SELECT account_id, date, value FROM money_account_values WHERE user_id = ? AND "
                                  f"account_id IN ({','.join('?' * len(ids))}) ORDER BY date", (user.id, *ids)):
                out[r["account_id"]][0].append(r["date"])
                out[r["account_id"]][1].append(r["value"])
    for a in accounts:
        # An account with a balance but no stored day yet: its balance from the day it was read.
        if a["id"] in out and not out[a["id"]][0] and a.get("balance") is not None:
            day = store.local_date(a.get("balance_at")) or periods.today()
            out[a["id"]] = ([day.isoformat()], [a["balance"]])
    return out


def _invested(values: Dict[str, Tuple[List[str], List[int]]], d: datetime.date) -> Tuple[Optional[int], bool]:
    """The investments' value on ``d`` (each account's last value on or before it) and whether every account
    had one; None when none had."""
    total, known = 0, 0
    key = d.isoformat()
    for dates, vals in values.values():
        i = bisect.bisect_right(dates, key)
        if i:
            total += vals[i - 1]
            known += 1
    return (total if known else None), known == len(values)


def _owed(book: dashboard.Book, billing: Dict[str, int], d: datetime.date, paid_to: str) -> int:
    """The card rows bought on or before ``d`` and charged after ``paid_to`` (positive: what is owed): ``d``,
    or the day the bank was last read, whose balance has no later bill taken off. ``billing``: each
    card's billing day, for the rows without a charge date (a statement file's, a payment notification's)."""
    key = d.isoformat()
    owed = 0
    for r in book.rows:
        if r.get("account_id") not in billing or r["purchase_date"] > key:
            continue
        charged = r.get("charge_date") or dashboard.bill_date(
            datetime.date.fromisoformat(r["purchase_date"]), billing[r["account_id"]]).isoformat()
        if charged > paid_to:
            owed -= r["amount"]
    return max(0, owed)


def _point(d: datetime.date, bank: Optional[int], invested: Optional[int], owed: int, complete: bool,
           **extra: Any) -> Dict[str, Any]:
    parts = [v for v in (bank, invested) if v is not None]
    total = sum(parts) - owed if parts else None
    return {"date": d.isoformat(), "bank": bank, "investments": invested, "card_bills": owed, "total": total,
            "partial": not complete or bank is None, **extra}


def _swing(values: Dict[str, Tuple[List[str], List[int]]], today: datetime.date) -> float:
    """The investments' typical monthly change as a share of their value (the last year's month ends)."""
    ends = []
    d = _month_end(today.replace(day=1) - datetime.timedelta(days=1))
    for _ in range(12):
        ends.append(d)
        d = _month_end(d.replace(day=1) - datetime.timedelta(days=1))
    totals = [_invested(values, e)[0] for e in reversed(ends)]
    changes = [b / a - 1 for a, b in zip(totals, totals[1:]) if a and b]
    return statistics.pstdev(changes) if len(changes) >= 3 else 0.0


def over_time(user: User, months: int = 12, at: Optional[datetime.date] = None) -> Dict[str, Any]:
    """The user's tracked money: ``{label, about, currency, now, series (each month's end, the last one today),
    projection (the month ends ahead, with low / high), at (a past or future day, or None), accounts {bank,
    investment, card, own: [{id, label, value, value_at}]}}``; each point ``{date, bank, investments,
    card_bills, total, partial, low?, high?}`` (``partial``: some part is not known that day).

    Raises:
        Invalid: ``at`` is beyond the forecast.
    """
    today = periods.today()
    months = max(1, min(int(months or 12), MAX_MONTHS))
    book = dashboard.load(user, today)
    accounts = dashboard.labelled_accounts(user)
    visible = [a for a in accounts if not a.get("hidden")]
    billing = {a["id"]: dashboard._billing_day(a, book.rows) for a in visible if a["kind"] == "card"}
    first = today
    for _ in range(months - 1):
        first = first.replace(day=1) - datetime.timedelta(days=1)
    span = (today - first.replace(day=1)).days + 1
    history = {p["date"]: p["balance"] for p in dashboard.balance_history(
        book, accounts, max(span, (today - at).days + 1 if at and at < today else 0))}
    read = max(history, default=None)
    values = _values(user, visible)

    def past(d: datetime.date) -> Dict[str, Any]:
        invested, complete = _invested(values, d)
        key = d.isoformat()
        unread = read is not None and key > read  # the bank was not read since: what it had then
        return _point(d, history[read] if unread else history.get(key), invested, _owed(book, billing, d, read if unread else key),
                      complete and not unread)

    series = []
    d = _month_end(first)
    while d < today:
        series.append(past(d))
        d = _month_end(d + datetime.timedelta(days=1))
    now = past(today)
    series.append(now)

    fc = dashboard.forecast(user, dashboard.FORECAST_MAX_DAYS, book)
    invested_now, complete_now = _invested(values, today)
    swing = _swing(values, today)

    def ahead(d: datetime.date) -> Optional[Dict[str, Any]]:
        if fc is None:
            return None
        p = next((x for x in fc["series"] if x["date"] == d.isoformat()), None)
        if p is None:
            return None
        end = (d + datetime.timedelta(days=BILL_WINDOW_DAYS)).isoformat()
        owed = -sum(e["amount"] for e in fc["events"] if e["kind"] == "card_bill" and d.isoformat() < e["date"] <= end)
        n = max(0.0, (d - today).days / 30.4)
        spread = int(round((invested_now or 0) * swing * math.sqrt(n)))
        point = _point(d, p["balance"], invested_now, max(0, owed), complete_now)
        if point["total"] is not None:
            point["low"] = point["total"] - (p["balance"] - p["low"]) - spread
            point["high"] = point["total"] + (p["high"] - p["balance"]) + spread
        return point

    projection = []
    d = _month_end(today)
    for _ in range(AHEAD_MONTHS):
        if d > today:
            p = ahead(d)
            if p is None:
                break
            projection.append(p)
        d = _month_end(d + datetime.timedelta(days=1))

    at_point = None
    if at is not None:
        if at <= today:
            at_point = {**past(at), "kind": "past"}
        else:
            p = ahead(at)
            if p is None:
                horizon = fc["end"] if fc else None
                raise Invalid("date", f"Dana can look ahead up to {horizon}" if horizon
                              else "No bank balance yet: the projection starts from the bank account's balance.")
            at_point = {**p, "kind": "future"}
    own = [{"id": a["id"], "label": a["label"], "value": a.get("balance"), "value_at": a.get("balance_at")}
           for a in visible if a["kind"] == "investment" and a["company"] == store.MANUAL]
    kinds: Dict[str, int] = defaultdict(int)
    for a in visible:
        kinds[a["kind"]] += 1
    return {"label": LABEL, "about": ABOUT, "currency": store.home_currency(), "now": now, "series": series,
            "projection": projection, "at": at_point,
            "accounts": {"bank": kinds["bank"], "investment": kinds["investment"], "card": kinds["card"], "own": own}}


# --- Own accounts -------------------------------------------------------------------------------

def _set_value(conn: Any, user: User, account_id: str, value: int) -> None:
    now = store.now_iso()
    conn.execute("UPDATE money_accounts SET balance = ?, balance_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                 (value, now, now, account_id, user.id))
    conn.execute("INSERT INTO money_account_values (user_id, account_id, date, value) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT (account_id, date) DO UPDATE SET value = excluded.value",
                 (user.id, account_id, periods.today().isoformat(), value))


def _check(label: Optional[str], value: Any) -> Tuple[Optional[str], Optional[int]]:
    if label is not None:
        label = " ".join(str(label).split())[:60]
        if not label:
            raise Invalid("label", "Give the account a name")
    if value is not None and (isinstance(value, bool) or not isinstance(value, int) or abs(value) > 10**13):
        raise Invalid("value", "value must be a whole number of hundredths")
    return label, value


def add_account(user: User, label: str, value: int) -> Dict[str, Any]:
    """Add an own account (what Dana cannot read) worth ``value`` (minor units) today; returns it as listed."""
    label, value = _check(label, value)
    if label is None or value is None:
        raise Invalid("label" if label is None else "value", "An own account needs a name and a value")
    account_id = uuid.uuid4().hex
    now = store.now_iso()
    with store.db() as conn:
        conn.execute("INSERT INTO money_accounts (id, user_id, source_id, company, kind, number, label, created_at, "
                     "updated_at) VALUES (?, ?, NULL, ?, 'investment', ?, ?, ?, ?)",
                     (account_id, user.id, store.MANUAL, f"{store.MANUAL}:{account_id}", label, now, now))
        _set_value(conn, user, account_id, value)
    return {"id": account_id, "label": label, "value": value, "value_at": now}


def _own(user: User, account_id: str) -> Dict[str, Any]:
    a = store.get_account(user, account_id)
    if a is None or a["kind"] != "investment" or a["company"] != store.MANUAL:
        raise LookupError(account_id)
    return a


def update_account(user: User, account_id: str, *, label: Optional[str] = None,
                   value: Optional[int] = None) -> Dict[str, Any]:
    """Rename an own account or give it today's value. Raises LookupError when it is not one of the user's."""
    _own(user, account_id)
    label, value = _check(label, value)
    with store.db() as conn:
        if label is not None:
            conn.execute("UPDATE money_accounts SET label = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                         (label, store.now_iso(), account_id, user.id))
        if value is not None:
            _set_value(conn, user, account_id, value)
    a = _own(user, account_id)
    return {"id": a["id"], "label": a["label"], "value": a["balance"], "value_at": a["balance_at"]}


def remove_account(user: User, account_id: str) -> None:
    """Remove an own account and its values. Raises LookupError when it is not one of the user's."""
    _own(user, account_id)
    with store.db() as conn:
        conn.execute("DELETE FROM money_account_values WHERE user_id = ? AND account_id = ?", (user.id, account_id))
        conn.execute("DELETE FROM money_accounts WHERE id = ? AND user_id = ?", (account_id, user.id))
