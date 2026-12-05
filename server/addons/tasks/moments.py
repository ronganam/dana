"""The next natural moment for a reminder the user gave no time for
(docs/tasks-and-triggers.md, "No time given").

It comes from the user's own history, never a fixed default alone: where the
phone last said they were (their latest location transition in
``task_trigger_marks``, if recent), whether their phone reports location and
waking (``core.signals``), when they usually get home (their last arrival at
Home) and wake up (their confirmed wakes), and which trigger kinds their own
reminders use. In order:

- at a place that is not Home → when they leave it;
- they just left a place → when they get home;
- location reported, where they are unknown, and place reminders are what
  they use most → when they get home;
- before their usual evening → this evening at their usual arrival time
  (19:00 without one);
- later → when they wake up (their phone reports waking), else tomorrow
  morning half an hour after their usual wake-up (``wake_log``; 09:00
  without one).
"""

import datetime
import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from core import signals, zones
from core.db import get_db_connection
from core.users import User

RECENT_HOURS = 14            # a location transition older than this says nothing about now
EVENING = datetime.time(19, 0)
MORNING = datetime.time(9, 0)
EVENING_RANGE = (datetime.time(16, 0), datetime.time(21, 30))  # a usual arrival home outside it is not "evening"
EVENING_LEAD = datetime.timedelta(minutes=30)                  # "this evening" only this long before it, at least
MARK = "last_event_v2_location_"


@dataclass
class Moment:
    """A moment to remind at: in words for the user, and as a task's triggers."""
    words: str
    kind: str
    triggers: Dict[str, Any] = field(default_factory=dict)


def _local(at: str, tz: Any) -> Optional[datetime.datetime]:
    try:
        dt = datetime.datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)).astimezone(tz)


def _transitions(user: User, now: datetime.datetime) -> Dict[Tuple[str, str], datetime.datetime]:
    """(event, place) → when ``user`` last did it (arrive / leave, lower-case place names)."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT key, at FROM task_trigger_marks WHERE user_id = ? AND key LIKE ?",
                            (user.id, MARK + "%")).fetchall()
    out: Dict[Tuple[str, str], datetime.datetime] = {}
    for r in rows:
        rest = r["key"][len(MARK):]
        event, _, place = rest.partition("_")
        at = _local(r["at"], now.tzinfo)
        if event in ("arrive", "leave") and place and at is not None:
            out[(event, place)] = at
    return out


def _uses(user: User) -> Counter:
    """How many of ``user``'s own reminders use each trigger kind (time, location, car, wake)."""
    with get_db_connection() as conn:
        # scoped: created_by is the user: the reminders they made, on any list
        rows = conn.execute("SELECT triggers FROM tasks WHERE created_by = ? AND triggers IS NOT NULL AND "
                            "triggers != '{}'", (user.id,)).fetchall()
    counts: Counter = Counter()
    for r in rows:
        try:
            trig = json.loads(r["triggers"] or "{}")
        except ValueError:
            continue
        counts.update(k for k in ("time", "location", "car", "wake") if isinstance(trig, dict) and trig.get(k))
    return counts


def _place_name(user: User, place: str) -> str:
    found = zones.find(user, place)
    return found.name if found else place


def _evening(home: str, seen: Dict[Tuple[str, str], datetime.datetime]) -> datetime.time:
    """The user's usual arrival home (the last one, when in the evening range), else :data:`EVENING`."""
    at = seen.get(("arrive", home))
    if at is not None and EVENING_RANGE[0] <= at.time() <= EVENING_RANGE[1]:
        return at.time().replace(second=0, microsecond=0, minute=at.minute - at.minute % 5)
    return EVENING


def _morning(user: User, now: datetime.datetime) -> datetime.time:
    """Half an hour after the user's usual wake-up (the median of their last 14 confirmed
    wakes, ``wake_log``), else :data:`MORNING`."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT at FROM wake_log WHERE user_id = ? ORDER BY date DESC LIMIT 14",
                            (user.id,)).fetchall()
    minutes = sorted(t.hour * 60 + t.minute for t in (_local(r["at"], now.tzinfo) for r in rows) if t is not None)
    if not minutes:
        return MORNING
    at = minutes[len(minutes) // 2] + 30
    at -= at % 5
    return datetime.time(at // 60, at % 60) if 5 * 60 <= at <= 11 * 60 else MORNING


def next_moment(user: User, now: datetime.datetime) -> Moment:
    """The next natural moment to remind ``user`` (``now``: aware, their zone), from their habits."""
    home_zone = zones.home(user)
    home = home_zone.name.strip().lower() if home_zone else ""
    located = bool(home) and signals.usable(user, "location")
    seen = _transitions(user, now)
    if located:
        recent = [(at, event, place) for (event, place), at in seen.items()
                  if now - at <= datetime.timedelta(hours=RECENT_HOURS)]
        if recent:
            _, event, place = max(recent)
            if event == "arrive" and place != home:
                name = _place_name(user, place)
                return Moment(f"when you leave {name}", "leave_place",
                              {"location": {"location": place, "event": "leave"}})
            if event == "leave":
                return Moment("when you get home", "arrive_home", {"location": {"location": home, "event": "arrive"}})
        else:
            uses = _uses(user)
            if uses["location"] > max(uses["time"], uses["wake"]):
                return Moment("when you get home", "arrive_home", {"location": {"location": home, "event": "arrive"}})
    evening = datetime.datetime.combine(now.date(), _evening(home, seen), tzinfo=now.tzinfo)
    if now + EVENING_LEAD <= evening:
        return Moment(f"this evening at {evening:%H:%M}", "evening", {"time": evening.strftime("%Y-%m-%d %H:%M")})
    if signals.usable(user, "wake"):
        return Moment("when you wake up", "wake", {"wake": True})
    morning = datetime.datetime.combine(now.date() + datetime.timedelta(days=1), _morning(user, now), tzinfo=now.tzinfo)
    return Moment(f"tomorrow at {morning:%H:%M}", "morning", {"time": morning.strftime("%Y-%m-%d %H:%M")})
