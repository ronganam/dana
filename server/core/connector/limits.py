"""Limits per connected app (server/docs/connector.md, "Limits"), both kinds, each a setting:

| Limit | Setting | Default | Counted from |
|---|---|---|---|
| calls a minute | ``CONNECTOR_CALLS_PER_MINUTE`` | 60 | memory: the app's ``tools/call`` requests run in the last 60 s |
| result characters a day | ``CONNECTOR_RESULT_CHARS_PER_DAY`` | 2,000,000 | the record (``connector_calls.result_chars`` today) |
| held calls made a day | ``CONNECTOR_HELD_PER_DAY`` | 40 | ``held_calls`` made today |
| sends a day | ``CONNECTOR_SENDS_PER_DAY`` | 20 | the record: calls of the always-ask class approved today |

"Today" is the server's day (midnight in its zone). A minute's count is lost on a restart (it
is a minute); the day's counts are read from the database, so they hold across one.

Past a limit the call is refused as a tool result that says which limit and when it resets
(``isError``, ``structuredContent`` ``{"status": "limit_reached", "limit", "resets_at"}``), never a
transport error; the user is told once per limit per day (core/connector/notices.py). Nothing
here imports the rest of the connector, so every part may ask it.
"""

import datetime
import os
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional

from core import clock
from core.db import get_db_connection

CALLS, RESULT_CHARS, HELD, SENDS = "calls_per_minute", "result_chars_per_day", "held_per_day", "sends_per_day"
NAMES = (CALLS, RESULT_CHARS, HELD, SENDS)
DEFAULTS = {CALLS: 60, RESULT_CHARS: 2_000_000, HELD: 40, SENDS: 20}
ENV = {CALLS: "CONNECTOR_CALLS_PER_MINUTE", RESULT_CHARS: "CONNECTOR_RESULT_CHARS_PER_DAY",
       HELD: "CONNECTOR_HELD_PER_DAY", SENDS: "CONNECTOR_SENDS_PER_DAY"}
WORDS = {CALLS: "calls a minute", RESULT_CHARS: "characters of results a day", HELD: "requests for your OK a day",
         SENDS: "sends a day"}
SEND_CLASS = "send_or_destroy"
WINDOW = 60.0

_minute: Dict[str, Deque[float]] = {}


@dataclass(frozen=True)
class Reached:
    """A limit an app reached: which, the most it allows, when it resets (aware, the server's zone)."""
    limit: str
    most: int
    resets_at: datetime.datetime

    @property
    def sentence(self) -> str:
        """What the app reads."""
        when = self.resets_at.strftime("%H:%M")
        if self.limit != CALLS:
            when = f"midnight ({when}, the server's time)"
        return (f"This app reached its limit of {self.most:,} {WORDS[self.limit]} in Dana, so nothing was done. It "
                f"resets at {when}; do not retry before then.")

    @property
    def structured(self) -> Dict[str, object]:
        return {"status": "limit_reached", "limit": self.limit, "most": self.most,
                "resets_at": self.resets_at.isoformat(timespec="seconds")}


def most(name: str) -> int:
    """The limit ``name`` allows (its setting, a whole number of at least 1; else its default)."""
    try:
        return max(1, int(os.getenv(ENV[name]) or DEFAULTS[name]))
    except ValueError:
        return DEFAULTS[name]


def all_most() -> Dict[str, int]:
    """Every limit's most, by name (the API's ``limits``)."""
    return {n: most(n) for n in NAMES}


def _day_start() -> datetime.datetime:
    return clock.now().replace(hour=0, minute=0, second=0, microsecond=0)


def _utc(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")


def _midnight() -> datetime.datetime:
    return _day_start() + datetime.timedelta(days=1)


def _trim(app_id: str, now: float) -> Deque[float]:
    times = _minute.setdefault(app_id, deque())
    while times and now - times[0] >= WINDOW:
        times.popleft()
    return times


def calls_this_minute(app_id: str) -> int:
    """The app's calls run in the last minute."""
    return len(_trim(app_id, time.monotonic()))


def result_chars_today(user_id: str, app_id: str) -> int:
    """Characters of results the app got today."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT COALESCE(SUM(result_chars), 0) FROM connector_calls WHERE user_id = ? AND "
                           "app_id = ? AND at >= ?", (user_id, app_id, _utc(_day_start()))).fetchone()
    return int(row[0])


def held_today(user_id: str, app_id: str) -> int:
    """Held calls the app made today."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT COUNT(*) FROM held_calls WHERE user_id = ? AND app_id = ? AND created_at >= ?",
                           (user_id, app_id, _utc(_day_start()))).fetchone()
    return int(row[0])


def sends_today(user_id: str, app_id: str) -> int:
    """Calls of the always-ask class (``send_or_destroy``) the user approved today and that ran."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT COUNT(*) FROM connector_calls WHERE user_id = ? AND app_id = ? AND class = ? "
                           "AND outcome = 'approved' AND at >= ?",
                           (user_id, app_id, SEND_CLASS, _utc(_day_start()))).fetchone()
    return int(row[0])


def used(user_id: str, app_id: str) -> Dict[str, int]:
    """What the app used of each limit (the API's ``used``)."""
    return {CALLS: calls_this_minute(app_id), RESULT_CHARS: result_chars_today(user_id, app_id),
            HELD: held_today(user_id, app_id), SENDS: sends_today(user_id, app_id)}


def take_call(user_id: str, app_id: str) -> Optional[Reached]:
    """Before a ``tools/call`` of the app: the limit it would pass (None: it may run, and it is counted)."""
    now = time.monotonic()
    times = _trim(app_id, now)
    if len(times) >= most(CALLS):
        resets = clock.now() + datetime.timedelta(seconds=max(1.0, WINDOW - (now - times[0])))
        return Reached(CALLS, most(CALLS), resets.replace(microsecond=0))
    if result_chars_today(user_id, app_id) >= most(RESULT_CHARS):
        return Reached(RESULT_CHARS, most(RESULT_CHARS), _midnight())
    times.append(now)
    return None


def before_hold(user_id: str, app_id: str, cls: str) -> Optional[Reached]:
    """Before a new held call of the app (class ``cls``): the limit it would pass (None: it may be held)."""
    if held_today(user_id, app_id) >= most(HELD):
        return Reached(HELD, most(HELD), _midnight())
    if cls == SEND_CLASS:
        return before_send(user_id, app_id)
    return None


def before_send(user_id: str, app_id: str) -> Optional[Reached]:
    """Before a send of the app runs (held, or approved): the sends limit, when it would pass it."""
    if sends_today(user_id, app_id) >= most(SENDS):
        return Reached(SENDS, most(SENDS), _midnight())
    return None


def forget(app_id: str) -> None:
    """Drop an app's minute (it was removed)."""
    _minute.pop(app_id, None)


def clear() -> None:
    """Forget every minute (tests)."""
    _minute.clear()
