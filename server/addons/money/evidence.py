"""What another add-on may ask of the user's transactions: was this amount charged, or given back?
(``@addon.provide("money_moves")``, docs/matters.md). Read only; an amount alone proves nothing, so each row carries
the names the statement gives and the asker compares them."""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

from core.users import User
from addons.money import store

MAX_ROWS = 50


def read_through(user: User) -> Optional[datetime.date]:
    """The last day every bank and card source of the user was read through (None: there is none, or one was never
    read), so what is not there by then did not come."""
    days = [store.local_date(s.get("last_ok_at")) for s in store.list_sources(user)]
    return min(d for d in days if d) if days and all(days) else None


def moves(user: User, amount: int, start: datetime.date, end: datetime.date) -> Dict[str, Any]:
    """The user's transactions of ``amount`` (positive, in hundredths; its own currency's amount counts too) bought
    between two days, inclusive: ``{through, rows}``. A row: ``id``, ``day``, ``money_in``, ``currency``, ``names`` (the
    merchant and the statement's words, others' text), ``settled`` (on the statement, not only expected) and
    ``part`` (a payment of a plan)."""
    rows = store.txn_rows(
        user, "t.purchase_date >= ? AND t.purchase_date <= ? AND t.status != 'unmatched' "
              "AND (ABS(t.amount) = ? OR ABS(COALESCE(t.orig_amount, 0)) = ?)",
        (start.isoformat(), end.isoformat(), amount, amount), limit=MAX_ROWS)
    out: List[Dict[str, Any]] = []
    for r in rows:
        foreign = store.is_foreign(r)
        if abs(r["orig_amount"] if foreign else r["amount"]) != amount:
            continue
        out.append({"id": r["id"], "day": r["purchase_date"], "money_in": r["amount"] > 0,
                    "currency": r["orig_currency"] if foreign else store.home_currency(),
                    "names": "\n".join(str(r.get(k) or "") for k in ("merchant", "description", "memo")),
                    "settled": r["status"] == "completed", "part": (r.get("installment_total") or 0) > 1})
    through = read_through(user)
    return {"through": through.isoformat() if through else None, "rows": out}
