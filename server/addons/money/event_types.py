"""The events the ``money`` addon emits for the event catalog (../docs/addons.md,
"Events"), each with its history (dry runs of watches):

- ``money.transaction.added``, once per transaction stored for the first time
  (history: the user's own transactions);
- what Dana noticed (``alerts.py`` finds them; each emitted once per key and
  kept in ``money_events``, which is their history: :func:`emit_once`):
  ``money.forecast.low``, ``money.charge.unusual``, ``money.income.late``,
  ``money.bill.due``, ``money.price.changed``, ``money.saving.suggested``.

Where it is emitted: a provisional row made from a payment notification
(``signals.py``) at once; a synced or imported row after the sync's
reconciliation and classification (``classify.on_sync``), so its flow and
category are known; a synced row a payment signal points at (the scraped twin
a provisional row was merged into, or the row that replaced a pending one) is
not announced again. A row dated more than
:data:`MAX_AGE_DAYS` before it was stored (a first sync's history, an old
statement file) is not announced.
"""

import datetime
import json
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

from core import events
from core.addons import EventType
from core.addons.hooks import PastEvent
from core.users import User
from addons.money import store

# A row dated this many days before it was stored is history, not news.
MAX_AGE_DAYS = 7
# Flows whose other side is a bank (or the user's own money); transfers' is a person.
BANK_FLOWS = frozenset({"card_bill", "loan", "interest", "investment", "own_transfer", "fee"})
TRANSFER_FLOWS = frozenset({"transfer_in", "transfer_out"})
# A company's name: בע"מ, LTD, INC.
_COMPANY = re.compile(r"בע[\"״']?מ|(?<![A-Za-z])(?:ltd|inc)(?![A-Za-z])", re.IGNORECASE)

_SELECT = ("SELECT t.id, t.amount, t.merchant, t.description, t.flow, t.category, t.status, t.purchase_date, "
           "t.orig_amount, t.orig_currency, t.created_at, EXISTS (SELECT 1 FROM money_signals s WHERE s.user_id = t.user_id "
           "AND s.transaction_id = t.id) AS signalled, a.company, a.kind, a.number, a.label "
           "FROM money_transactions t JOIN money_accounts a ON a.id = t.account_id WHERE t.user_id = ? ")


def counterparty_kind(flow: str, counterparty: str) -> str:
    """person | business | bank | unknown: who is on the other side of a transaction, by its flow
    (a transfer is a person's unless the name is a company's) and name."""
    if flow in TRANSFER_FLOWS:
        return "business" if _COMPANY.search(counterparty or "") else "person"
    if flow in BANK_FLOWS:
        return "bank"
    if not flow and not (counterparty or "").strip():
        return "unknown"
    return "business"


def transaction_data(row: Mapping[str, Any]) -> Dict[str, Any]:
    """``money.transaction.added``'s data of a transaction row joined with its account."""
    amount = round(int(row["amount"] or 0) / 100, 2)
    counterparty = (row["merchant"] or row["description"] or "").strip()
    flow = row["flow"] or ""
    return {"transaction_id": row["id"], "amount": amount, "direction": "in" if amount > 0 else "out",
            "counterparty": counterparty, "counterparty_kind": counterparty_kind(flow, counterparty),
            "flow": flow, "category": row["category"] or "",
            "account": store.account_label(row["company"], row["kind"], row["number"], row["label"]),
            "account_kind": row["kind"] or "", "status": row["status"] or ""}


def _fresh(row: Mapping[str, Any]) -> bool:
    """The row is news: dated at most :data:`MAX_AGE_DAYS` before it was stored."""
    stored = store.local_date(row["created_at"])
    try:
        dated = datetime.date.fromisoformat(str(row["purchase_date"])[:10])
    except ValueError:
        return False
    return stored is None or (stored - dated).days <= MAX_AGE_DAYS


def announce(user: User, ids: Iterable[str], *, synced: bool = True) -> int:
    """Emit ``money.transaction.added`` for ``user``'s new transactions ``ids``
    (those still there and fresh; ``synced``: leave out those a payment signal
    points at, announced already as the provisional row, and pending foreign ones,
    announced once their amount in the user's currency is known). Returns how many."""
    wanted = list(dict.fromkeys(ids))
    rows: List[Any] = []
    with store.db() as conn:
        for i in range(0, len(wanted), 500):
            chunk = wanted[i:i + 500]
            rows += conn.execute(_SELECT + f"AND t.id IN ({','.join('?' * len(chunk))})",
                                 (user.id, *chunk)).fetchall()
    n = 0
    for row in sorted(rows, key=lambda r: (r["purchase_date"], r["id"])):
        if not _fresh(row) or (synced and row["signalled"]) or store.unconverted(user, row):
            continue
        events.emit("money.transaction.added", user, **transaction_data(row))
        n += 1
    return n


def history(user: User, since: datetime.datetime) -> List[PastEvent]:
    """``user``'s transactions stored since ``since`` (fresh ones, not unmatched), oldest first."""
    with store.db() as conn:
        rows = conn.execute(_SELECT + "AND t.created_at >= ? AND t.status != 'unmatched' ORDER BY t.created_at",
                            (user.id, store.iso(since))).fetchall()
    out: List[PastEvent] = []
    for row in rows:
        when = store.parse(row["created_at"])
        if when is not None and _fresh(row) and not store.unconverted(user, row):
            out.append((when, transaction_data(row)))
    return out


def lookup(user: User, transaction_id: str) -> Optional[Dict[str, Any]]:
    """The data of ``user``'s transaction ``transaction_id`` (None: not theirs)."""
    with store.db() as conn:
        row = conn.execute(_SELECT + "AND t.id = ?", (user.id, transaction_id)).fetchone()
    return transaction_data(row) if row else None


def emit_once(user: User, key: str, event: str, data: Dict[str, Any]) -> bool:
    """Emit ``event`` with ``data`` for ``user`` unless ``key`` was emitted before (kept in ``money_events``,
    its history); False when it was."""
    with store.db() as conn:
        cur = conn.execute("INSERT OR IGNORE INTO money_events (user_id, key, event, at, data) VALUES (?, ?, ?, ?, ?)",
                           (user.id, key, event, store.now_iso(), json.dumps(data, ensure_ascii=False)))
        if cur.rowcount != 1:
            return False
    events.emit(event, user, **data)
    return True


def emitted(user: User, key: str) -> Optional[Dict[str, Any]]:
    """The data ``key`` was emitted with (None: not emitted)."""
    with store.db() as conn:
        row = conn.execute("SELECT data FROM money_events WHERE user_id = ? AND key = ?", (user.id, key)).fetchone()
    return (json.loads(row["data"] or "{}") or {}) if row else None


def _recorded(event: str):
    def history(user: User, since: datetime.datetime) -> List[PastEvent]:
        with store.db() as conn:
            rows = conn.execute("SELECT at, data FROM money_events WHERE user_id = ? AND event = ? AND at >= ? "
                                "ORDER BY at", (user.id, event, store.iso(since))).fetchall()
        out: List[PastEvent] = []
        for r in rows:
            when = store.parse(r["at"])
            try:
                data = json.loads(r["data"] or "{}")
            except ValueError:
                continue
            if when is not None and data:
                out.append((when, data))
        return out
    return history


_WORDS = {"title": "what Dana says, in a few words", "text": "the whole message",
          "key": "what it is about (each is told once)", "by": "until when it helps (ISO time), or empty",
          "open": "the page of Dana it opens"}

MONEY_EVENTS = (
    EventType("money.transaction.added", "A new bank or card transaction (synced, imported, or from a payment "
              "notification).",
              {"transaction_id": "the transaction's id",
               "amount": "in shekels (ILS), signed: + money in, - money out",
               "direction": "in | out",
               "counterparty": "the merchant or the other side's name",
               "counterparty_kind": "person | business | bank | unknown",
               "flow": "purchase | refund | transfer_out | transfer_in | income | card_bill | own_transfer | fee | "
                       "cash | loan | investment | other, or empty (card rows)",
               "category": "its spending category, or empty",
               "account": "the account's name",
               "account_kind": "bank | card",
               "status": "provisional (from a notification) | pending | completed"},
              history=history, lookup=lookup),
    EventType("money.forecast.low", "The bank balance forecast goes below the low-balance line within the next "
              "two weeks (checked during the day; once per day it is expected).",
              {"date": "the day it is expected low (YYYY-MM-DD)", "days": "days from today",
               "balance": "the expected balance on that day", "floor": "the low-balance line",
               "due": "the biggest charge that day, or empty", "due_amount": "its amount, or 0", **_WORDS},
              history=_recorded("money.forecast.low")),
    EventType("money.charge.unusual", "A charge much bigger than usual there, a first big one from a merchant, or "
              "a double charge — one nothing else in Dana explains (a call's quote, an email) and the user did "
              "not answer.",
              {"transaction_id": "the transaction's id", "amount": "signed: - money out",
               "counterparty": "the merchant", "account": "the account's name",
               "reason": "large | first_time | duplicate", "why": "why it stands out, in words",
               "typical": "the usual charge there, or 0", "card": "the id of its card on the day", **_WORDS},
              history=_recorded("money.charge.unusual")),
    EventType("money.income.late", "The salary (the regular income) has not arrived some days after its usual day.",
              {"counterparty": "who usually pays it", "amount": "its usual amount",
               "expected_date": "the day it was expected (YYYY-MM-DD)", "days_late": "days since then", **_WORDS},
              history=_recorded("money.income.late")),
    EventType("money.bill.due", "A bill comes up in the next days: a card bill (within 5 days) or a yearly "
              "charge such as an insurance renewal (within 14 days).",
              {"kind": "card_bill | yearly", "counterparty": "the card or the merchant",
               "amount": "about how much", "usual": "the card's usual bill (card bills), or last year's amount",
               "bigger_than_usual": "yes | no (a card bill well above its usual one)",
               "date": "when (YYYY-MM-DD)", "days": "days from today", "payments": "payments it is split into",
               **_WORDS},
              history=_recorded("money.bill.due")),
    EventType("money.price.changed", "A subscription or other regular charge changed its price.",
              {"counterparty": "the merchant", "old_amount": "the price before", "new_amount": "the price now",
               "change": "new - old (+ it went up)", "change_pct": "the change in percent",
               "cadence": "monthly | bimonthly | weekly | yearly", "since": "the first charge at the new price",
               **_WORDS},
              history=_recorded("money.price.changed")),
    EventType("money.saving.suggested", "Once a month, this month's way to save: the best open saving Dana found.",
              {"saving": "the saving's key (update_saving takes it)", "saving_low": "it saves at least this a year",
               "saving_high": "and at most this", "step": "the first step", **_WORDS},
              history=_recorded("money.saving.suggested")),
)

# The amounts of these events are in the user's currency, major units (1234.5).
NOTICED = tuple(t.name for t in MONEY_EVENTS[1:])
