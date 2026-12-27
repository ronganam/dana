"""Someday: the reminders without a moment, and the one Dana thinks fits today (docs/day.md, "Someday").

Most reminders are made without a time, and a list of them is never read. So the day line offers **one** a day, with
the natural moment for it (``moments.py``): when the queue is calm, at waking hours, from the user's own open
reminders that have no moment (or whose moment passed long ago). Which one changes each day; nothing is offered
again the same day once one is answered. A worn one (put off again and again, or months old) asks whether it is
still wanted. The user's own "Someday" list is where they parked things: counted, never offered. No model call.
"""
from __future__ import annotations

import datetime
import hashlib
from typing import Any, Dict, List, Optional

from core import cards, clock, now_hidden, routine, undo
from core.addons import Card, helpers
from core.db import connection
from core.users import User
from addons.tasks import moments, service

PREFIX = "someday"
TODAY_KEY = "someday:today"  # hidden once today's was answered
LIST_NAME = "someday"
CALM = 2                     # offered while at most this many cards ask
HOURS = (9, 22)
LATER_DAYS = 7
FITS_MAX = 6                 # what free time is offered (`fits`, taken by core/day.py)
MIN_AGE_DAYS = 1             # a reminder just made is not offered back at once
WORN_SNOOZES, WORN_DAYS = 5, 60


def _open(user: User) -> List[Dict[str, Any]]:
    where, args = service.visible_sql(user)
    with connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT t.*, g.name AS list_name FROM tasks t LEFT JOIN task_groups g ON g.id = t.group_id "
            f"WHERE t.status = 'needs_action' AND {where}", args).fetchall()]


def undated(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    """``user``'s open reminders without a moment, and those whose moment passed (``late``)."""
    return [{**t, "moment": m} for t in _open(user) for m in [service.moment_of(t, now)] if m in ("none", "late")]


def _age_days(t: Dict[str, Any], now: datetime.datetime) -> int:
    created = helpers.parse_time(t.get("created_at"))
    return max(0, (now - created).days) if created else 0


def _turn(t: Dict[str, Any], day: datetime.date) -> float:
    """Whose turn it is today: the smallest. Stable within a day; an important one comes twice as often."""
    n = int(hashlib.sha1(f"{day.isoformat()}:{t['id']}".encode()).hexdigest()[:8], 16)
    return n / 2 if t.get("priority") == "high" else n


def _card(user: User, t: Dict[str, Any], now: datetime.datetime) -> Card:
    moment = moments.next_moment(user, now)
    age = _age_days(t, now)
    worn = int(t.get("snooze_count") or 0) >= WORN_SNOOZES or age >= WORN_DAYS
    since = f"{age} days" if age < 60 else f"{age // 30} months"
    if worn:
        why = f"On your list for {since}. Still want it?"
    elif t["moment"] == "late":
        why = "Its time passed"
    else:
        why = "No time yet"
    return Card(id=f"{PREFIX}:{t['id']}", kind="someday", source="Someday", title=cards.clip(t["title"], 160), why=why,
                primary=cards.action("accept", f"Remind me {moment.words}", {"triggers": moment.triggers}),
                secondary=[cards.action("later", "Not today"), cards.action("drop", "Drop it")],
                schedulable=False, ref={"type": "task", "id": t["id"]}, extra={"worn": worn})


def _offered(user: User, pool: List[Dict[str, Any]], hidden: Dict[str, Any], now: datetime.datetime) -> List[Dict[str, Any]]:
    """The reminders of ``pool`` Dana may bring up: the user's own, not just made, not answered lately, not parked."""
    return [t for t in pool if user.id in (t.get("user_id"), t.get("created_by")) and f"{PREFIX}:{t['id']}" not in hidden
            and str(t.get("list_name") or "").strip().lower() != LIST_NAME and _age_days(t, now) >= MIN_AGE_DAYS]


def _fit(t: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    """A reminder as something to do in free time (``core/day_track.py``)."""
    out = {"title": str(t["title"]), "kind": "reminder", "ref": {"type": "task", "id": t["id"]}}
    return {**out, "note": "Late"} if t["moment"] == "late" else out


def overview(user: User, now: datetime.datetime, hidden: Dict[str, Any], asking: int,
             shown: Optional[set] = None) -> Optional[Dict[str, Any]]:
    """The line's ``someday``: ``{count, late, suggestion}`` (None with none), with ``fits``, what could go in
    the day's free time (core/day.py takes it out for the track). ``asking``: how many cards ask now;
    ``shown``: the reminders the queue already shows."""
    pool = [t for t in undated(user, now) if t["id"] not in (shown or set())]
    if not pool:
        return None
    out: Dict[str, Any] = {"count": len(pool), "late": sum(1 for t in pool if t["moment"] == "late"), "suggestion": None,
                           "fits": [_fit(t, now) for t in sorted(_offered(user, pool, hidden, now), key=lambda t: (
                               t["moment"] != "late", _turn(t, routine.day_of(now))))[:FITS_MAX]]}
    if asking > CALM or not HOURS[0] <= now.hour < HOURS[1] or TODAY_KEY in hidden:
        return out
    mine = _offered(user, pool, hidden, now)
    if mine:
        out["suggestion"] = _card(user, min(mine, key=lambda t: _turn(t, routine.day_of(now))), now).to_json()
    return out


def _answered(user: User, now: datetime.datetime) -> Any:
    """Nothing more is offered today; returns what puts that back."""
    before = now_hidden.row(user, TODAY_KEY)
    end = datetime.datetime.combine(routine.day_of(now) + datetime.timedelta(days=1), datetime.time(routine.DAY_START),
                                    tzinfo=clock.get_timezone())
    now_hidden.hide(user, TODAY_KEY, end, "someday")
    return lambda: now_hidden.restore(user, TODAY_KEY, before)


async def act(user: User, t: Dict[str, Any], action: str, triggers: str, phrase: str,
              now: datetime.datetime) -> Dict[str, Any]:
    """``accept`` gives the reminder its moment (not counted as put off), ``later`` offers it again in a week,
    ``drop`` deletes it; each with an Undo."""
    task_id = t["id"]
    if action == "accept":
        before = service.save_task(user, task_id, {"triggers": triggers})
        after = {**before, "triggers": triggers}

        def change() -> None:
            service.restore_task(user, task_id, before, after, ("triggers",))
        msg = f"Will remind you {phrase}"
    elif action == "later":
        item, row = f"{PREFIX}:{task_id}", now_hidden.row(user, f"{PREFIX}:{task_id}")
        now_hidden.hide(user, item, now + datetime.timedelta(days=LATER_DAYS), "someday", kind="someday",
                        title=cards.clip(t["title"], 160), source="Someday")

        def change() -> None:
            now_hidden.restore(user, item, row)
        msg = "Not today"
    elif action == "drop":
        inner = service.record_delete_undo(user, f"Deleted “{cards.clip(t['title'], 60)}”", task_id, "now.someday")
        service.delete_task(user, task_id)
        msg = "Dropped"
        back = _answered(user, now)

        async def undrop() -> None:
            await undo.run(inner or "")
            back()
        return cards.result(msg, undo.record(msg, undrop, source="now.someday"))
    else:
        raise cards.ActError(f"'{action}' isn't an action for a suggestion from Someday")
    back = _answered(user, now)

    def unanswer() -> None:
        change()
        back()
    return cards.result(msg, undo.record(msg, unanswer, source="now.someday"))
