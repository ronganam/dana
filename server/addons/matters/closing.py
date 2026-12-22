"""When a matter is finished (docs/matters.md, "Closing"): only on proof. Pure.

:func:`proof` answers what proves it, or None: a transaction of the amount from that business, a message that says it
came, or its time having passed. The proof's ``key`` is kept: a matter the user opened again is not closed by the
same proof twice."""
from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Optional, Sequence

from core import clock
from addons.matters import records
from addons.matters.checks import Move, money
from addons.matters.moments import DAY, Moment
from addons.matters.records import CANCELLED, DELIVERED, PAID, REFUNDED, Matter, family

# How long something without a written end goes on.
LASTS = datetime.timedelta(hours=3)


@dataclass(frozen=True)
class Proof:
    key: str
    text: str


def proof(m: Matter, now: datetime.datetime, charges: Sequence[Move] = ()) -> Optional[Proof]:
    """What proves ``m`` finished, with the words the page shows."""
    found = _by_money(m, charges) or _by_message(m) or _by_time(m, now)
    return None if found is None or found.key in m.refused else found


def _by_money(m: Matter, charges: Sequence[Move]) -> Optional[Proof]:
    """The refund that arrived, or the invoice that was paid: the exact amount, that business, not before the message."""
    if m.type not in ("refund", "invoice") or not m.amount or not m.first:
        return None
    since = m.first.astimezone(clock.get_timezone()).date() - DAY
    c = next((c for c in sorted(charges, key=lambda c: c.day) if c.money_in == (m.type == "refund") and c.day >= since
              and (not m.currency or c.currency == m.currency) and records.named_in(m.party, c.names)), None)
    if c is None:
        return None
    return Proof(f"money:{c.id}", f"{money(m.amount, c.currency)} {'came back' if c.money_in else 'was paid'} on {Moment(c.day).words()}")


def _by_message(m: Matter) -> Optional[Proof]:
    at = Moment(m.told.astimezone(clock.get_timezone()).date()).words() if m.told else ""
    done = {("parcel", DELIVERED): "They wrote that it was delivered", ("refund", REFUNDED): "They wrote that the money was sent back",
            ("invoice", PAID): "They wrote that it was paid"}.get((family(m.type), m.status))
    if done is None and m.status == CANCELLED:
        done = "They wrote that it was cancelled"
    return Proof(f"message:{m.status}:{at}", f"{done}, {at}") if done else None


def _by_time(m: Matter, now: datetime.datetime) -> Optional[Proof]:
    at = m.starts_at if family(m.type) == "date" else m.due_at if family(m.type) == "expiry" else None
    if at is None:
        return None
    over = m.ends_at.passes if m.ends_at and at is m.starts_at else at.passes + (LASTS if at.time else datetime.timedelta())
    return Proof(f"passed:{at}", f"It was on {at.words(now)}") if over <= now else None
