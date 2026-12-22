"""How long the user's own drives between two of their places take (docs/travel.md, "How long"), from the kept car and
place transitions (``core.signal_history``: names and times, never a track)."""
from __future__ import annotations

import datetime
import math
import statistics
from typing import List, Optional, Sequence, Tuple

from core import signal_history
from core.signal_history import Transition
from core.users import User
from core.zones import Zone
from addons.travel.places import UTC, local, zone_called

ENOUGH = 4
NEAR_MINUTES = 90
# The phone tells of leaving or arriving some minutes from when the car does.
AROUND = datetime.timedelta(minutes=10)
LONGEST = datetime.timedelta(hours=4)

Drive = Tuple[datetime.datetime, float]


def between(rows: Sequence[Transition], a: Zone, b: Zone, zones: Sequence[Zone]) -> List[Drive]:
    """(when it began, minutes) of each drive from ``a`` to ``b``: from getting in the car to getting out of it, where the
    first place left around it is ``a`` and the last one arrived at is ``b``."""
    out: List[Drive] = []
    entered: Optional[datetime.datetime] = None
    moves = [(t.at.astimezone(UTC), t.action, zone_called(t.zone, zones)) for t in rows if t.signal == "location"]
    for t in rows:
        if t.signal != "car":
            continue
        at = t.at.astimezone(UTC)
        if t.action == "enter":
            entered = at
            continue
        began, entered = entered, None
        if began is None or not datetime.timedelta(0) < at - began <= LONGEST:
            continue
        left = next((z for when, action, z in moves if action == "leave" and began - AROUND <= when <= at), None)
        came = next((z for when, action, z in reversed(moves) if action == "arrive" and began <= when <= at + AROUND), None)
        if left is not None and came is not None and left.id == a.id and came.id == b.id:
            out.append((began, (at - began).total_seconds() / 60))
    return out


def _apart(one: datetime.datetime, other: datetime.datetime) -> int:
    """Minutes between two times of the day, whatever the days."""
    a, b = local(one), local(other)
    far = abs(a.hour * 60 + a.minute - b.hour * 60 - b.minute)
    return min(far, 24 * 60 - far)


def typical(user: User, a: Zone, b: Zone, zones: Sequence[Zone], leave: datetime.datetime,
            now: datetime.datetime) -> Optional[int]:
    """The middle one of the user's drives from ``a`` to ``b``, in minutes: those near the hour of ``leave`` when there
    are :data:`ENOUGH` of them, else all; None with fewer than that."""
    rows = signal_history.transitions(user, ["location", "car"],
                                      now - datetime.timedelta(days=signal_history.HISTORY_DAYS), now)
    found = between(rows, a, b, zones)
    near = [d for d in found if _apart(d[0], leave) <= NEAR_MINUTES]
    chosen = near if len(near) >= ENOUGH else found
    return math.ceil(statistics.median(m for _, m in chosen)) if len(chosen) >= ENOUGH else None
