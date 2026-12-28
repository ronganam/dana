"""Someday: the reminders without a moment (docs/day.md, "Someday").

Most reminders are made without a time, and a list of them is never read. The day line counts them, and the ones
that could fit a free stretch of the day go on its track (``fits``, taken by core/day.py): the user's own, those
whose moment passed long ago first, the others changing each day. The user's own "Someday" list is where they
parked things: counted, never brought up. No model call.
"""
from __future__ import annotations

import datetime
import hashlib
from typing import Any, Dict, List, Optional

from core import routine
from core.addons import helpers
from core.db import connection
from core.users import User
from addons.tasks import service

LIST_NAME = "someday"
FITS_MAX = 6                 # what free time is offered
MIN_AGE_DAYS = 1             # a reminder just made is not brought up at once


def _open(user: User) -> List[Dict[str, Any]]:
    where, args = service.visible_sql(user)
    with connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT t.*, g.name AS list_name FROM tasks t LEFT JOIN task_groups g ON g.id = t.group_id "
            f"WHERE t.status = 'needs_action' AND {where}", args).fetchall()]


def undated(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    """``user``'s open reminders without a moment, and those whose moment passed (``late``)."""
    return [{**t, "moment": m} for t in _open(user) for m in [service.moment_of(t, now)] if m in ("none", "late")]


def _turn(t: Dict[str, Any], day: datetime.date) -> float:
    """Whose turn it is today: the smallest. Stable within a day; an important one comes twice as often."""
    n = int(hashlib.sha1(f"{day.isoformat()}:{t['id']}".encode()).hexdigest()[:8], 16)
    return n / 2 if t.get("priority") == "high" else n


def _may_fit(user: User, t: Dict[str, Any], now: datetime.datetime) -> bool:
    """Whether Dana may bring ``t`` up: the user's own, not just made, not parked."""
    return (user.id in (t.get("user_id"), t.get("created_by"))
            and str(t.get("list_name") or "").strip().lower() != LIST_NAME
            and (helpers.age_days(t.get("created_at"), now) or 0) >= MIN_AGE_DAYS)


def _fit(t: Dict[str, Any]) -> Dict[str, Any]:
    """A reminder as something to do in free time (``core/day_track.py``)."""
    out = {"title": str(t["title"]), "kind": "reminder", "ref": {"type": "task", "id": t["id"]}}
    return {**out, "note": "Late"} if t["moment"] == "late" else out


def overview(user: User, now: datetime.datetime, shown: Optional[set] = None) -> Optional[Dict[str, Any]]:
    """The line's ``someday``: ``{count, late}`` (None with none), with ``fits``, what could go in the day's
    free time (core/day.py takes it out for the track). ``shown``: the reminders the queue already shows."""
    pool = [t for t in undated(user, now) if t["id"] not in (shown or set())]
    if not pool:
        return None
    day = routine.day_of(now)
    mine = sorted((t for t in pool if _may_fit(user, t, now)), key=lambda t: (t["moment"] != "late", _turn(t, day)))
    return {"count": len(pool), "late": sum(1 for t in pool if t["moment"] == "late"),
            "fits": [_fit(t) for t in mine[:FITS_MAX]]}
