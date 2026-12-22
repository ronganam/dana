"""When the user usually leaves a place or comes back to it (docs/day.md, "Usual times").

The day line puts "When you leave Work" and "When you get home" where they usually happen. The raw transitions
(``core.signal_history``) cannot be averaged as they are: a phone that lost its position reports leaving Work at five
in the morning, and a trip to the car reports leaving home and coming back. So each earlier day counts once, with the
transition that ended its **longest** stay (a leave) or longest absence (an arrival), at least :data:`MIN_MINUTES`
long and begun the same day (the day turns at ``DAY_START``); the usual time is the median of those days, on the same
kind of day (work day or weekend). It is always good enough to order the day by, but Dana *says* it ("usually about
18:10") only when it is firm: true, within an hour, of most of those days.
"""
from __future__ import annotations

import datetime
import statistics
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from core import clock, signal_history
from core.signal_history import Transition
from core.users import User

# The user's day turns at this hour: what happens at 01:00 belongs to the evening before.
DAY_START = 4
DAYS = 28
MIN_DAYS = 3
MIN_MINUTES = 45
# A usual time is firm (said, not only used to order the day) from FIRM_DAYS days, FIRM_SHARE of them this close.
FIRM_DAYS = 4
FIRM_SHARE = 0.6
FIRM_MINUTES = 60
OPPOSITE = {"leave": "arrive", "arrive": "leave"}


@dataclass(frozen=True)
class Usual:
    """The usual time of a transition on one day: ``at`` (to 5 minutes) and whether it may be said (``firm``)."""
    at: datetime.datetime
    firm: bool


def day_of(at: datetime.datetime) -> datetime.date:
    """The user's day ``at`` belongs to (it turns at :data:`DAY_START`)."""
    return (at.astimezone(clock.get_timezone()) - datetime.timedelta(hours=DAY_START)).date()


def _minute(at: datetime.datetime) -> int:
    """Minutes since the day's own midnight (past 24 h for the small hours)."""
    local = at.astimezone(clock.get_timezone())
    return local.hour * 60 + local.minute + (24 * 60 if local.hour < DAY_START else 0)


def main_moments(rows: Iterable[Transition], zone: str, action: str) -> Dict[datetime.date, datetime.datetime]:
    """day → when ``action`` at ``zone`` ended that day's longest stay (leave) or absence (arrive)."""
    since: Optional[datetime.datetime] = None
    best: Dict[datetime.date, Tuple[datetime.timedelta, datetime.datetime]] = {}
    for t in rows:
        if t.signal != "location" or t.zone.casefold() != zone.casefold():
            continue
        if t.action == OPPOSITE[action]:
            since = since if since is not None and day_of(since) == day_of(t.at) else t.at
        elif t.action == action:
            if since is not None and day_of(since) == day_of(t.at):
                lasted = t.at - since
                day = day_of(t.at)
                if lasted >= datetime.timedelta(minutes=MIN_MINUTES) and (day not in best or lasted > best[day][0]):
                    best[day] = (lasted, t.at)
            since = None
    return {day: at for day, (_, at) in best.items()}


def usual(rows: List[Transition], zone: str, action: str, day: datetime.date) -> Optional[Usual]:
    """When ``action`` at ``zone`` usually happens on a day like ``day``; None with fewer than :data:`MIN_DAYS`
    such days."""
    minutes = [_minute(at) for d, at in main_moments(rows, zone, action).items()
               if 0 < (day - d).days <= DAYS and signal_history.is_workday(d) == signal_history.is_workday(day)]
    if len(minutes) < MIN_DAYS:
        return None
    middle = statistics.median(minutes)
    close = sum(abs(m - middle) <= FIRM_MINUTES for m in minutes)
    midnight = datetime.datetime.combine(day, datetime.time(0, 0), tzinfo=clock.get_timezone())
    return Usual(midnight + datetime.timedelta(minutes=5 * round(middle / 5)),
                 len(minutes) >= FIRM_DAYS and close >= FIRM_SHARE * len(minutes))


def history(user: User, now: datetime.datetime) -> List[Transition]:
    """``user``'s place transitions the usual times are read from, oldest first."""
    return signal_history.transitions(user, ["location"], now - datetime.timedelta(days=DAYS + 1), now)


def whereabouts(rows: List[Transition], now: datetime.datetime, *, hours: float = 16) -> Optional[str]:
    """The zone the user is at by their last transition ("" away from every zone; None when it is too old to say)."""
    last = rows[-1] if rows else None
    if last is None or now - last.at > datetime.timedelta(hours=hours):
        return None
    here: Dict[str, bool] = {}
    for t in rows:
        here[t.zone] = t.action == "arrive"
    if last.action == "arrive":
        return last.zone
    # They left one place; still at another only when it was entered after that place was (nested zones).
    inside = [t.zone for t in reversed(rows) if t.action == "arrive" and here.get(t.zone)
              and now - t.at <= datetime.timedelta(hours=hours)]
    return inside[0] if inside else ""
