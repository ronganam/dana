"""Limits per connected app (server/docs/connector.md, "Limits"), both kinds, each a setting:

| Limit | Setting | Default | Counted from |
|---|---|---|---|
| calls a minute | ``CONNECTOR_CALLS_PER_MINUTE`` | 60 | memory: the app's ``tools/call`` requests run in the last 60 s |
| result characters a day | ``CONNECTOR_RESULT_CHARS_PER_DAY`` | 2,000,000 | the record (``connector_calls.result_chars`` today) |
| held calls made a day | ``CONNECTOR_HELD_PER_DAY`` | 40 | ``held_calls`` made today |
| sends a day | ``CONNECTOR_SENDS_PER_DAY`` | 20 | the record: calls of the always-ask class approved today |
| ``ask_dana`` calls a day | ``CONNECTOR_ASKS_PER_DAY`` | 50 | the record: ``ask_dana`` calls today that were not refused, and those running |
| model-backed calls a day | ``CONNECTOR_MODEL_CALLS_PER_DAY`` | 100 | the record: calls today of tools marked ``Connector(model=True)``, and those running |
| model steps a day | ``CONNECTOR_MODEL_STEPS_PER_DAY`` | 300 | ``connector_steps``: every call of Dana's model made in the app's work (each step of an ``ask_dana`` run or of a watch the app made, and a tool's own model calls) |

A cloud app's held calls a day are ``CONNECTOR_CLOUD_HELD_PER_DAY`` (15): it is reachable from the internet.

Every limit counts the app's work on every path: its direct calls, and the tool calls Dana's agent makes in
work done for it (an ``ask_dana`` run, a watch it made: ``policy.judge_in_run``, recorded with ``via``
``run``), including the prompts such a run holds for the user's OK and the sends the user approves there.

**All of a user's apps together** get at most ``CONNECTOR_USER_LIMIT_TIMES`` (2) times one app's limit of
each day's limit (an app's own limit is reached first; then the user's ceiling), and a user may have at most
``CONNECTOR_MAX_APPS`` (10) apps.
Every limit is checked before any model call or other costly work of the call (core/connector/protocol.py:
the arguments, then the limits, then the pin, which may compile a watch).

"Today" is the server's day (midnight in its zone). A minute's count is lost on a restart (it
is a minute); the day's counts are read from the database, so they hold across one.

Past a limit the call is refused as a tool result that says which limit and when it resets
(``isError``, ``structuredContent`` ``{"status": "limit_reached", "limit", "resets_at"}``), never a
transport error; the user is told once per limit per day (core/connector/notices.py). Nothing
here imports the rest of the connector, so every part may ask it.
"""

import contextlib
import datetime
import os
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Iterator, Optional, Sequence, Tuple

from core import clock
from core.db import get_db_connection

CALLS, RESULT_CHARS, HELD, SENDS = "calls_per_minute", "result_chars_per_day", "held_per_day", "sends_per_day"
ASKS, MODEL, STEPS = "asks_per_day", "model_calls_per_day", "model_steps_per_day"
NAMES = (CALLS, RESULT_CHARS, HELD, SENDS, ASKS, MODEL, STEPS)
DEFAULTS = {CALLS: 60, RESULT_CHARS: 2_000_000, HELD: 40, SENDS: 20, ASKS: 50, MODEL: 100, STEPS: 300}
ENV = {CALLS: "CONNECTOR_CALLS_PER_MINUTE", RESULT_CHARS: "CONNECTOR_RESULT_CHARS_PER_DAY",
       HELD: "CONNECTOR_HELD_PER_DAY", SENDS: "CONNECTOR_SENDS_PER_DAY", ASKS: "CONNECTOR_ASKS_PER_DAY",
       MODEL: "CONNECTOR_MODEL_CALLS_PER_DAY", STEPS: "CONNECTOR_MODEL_STEPS_PER_DAY"}
# All of a user's apps together: this many times one app's limit of each day's limit; and how many apps.
USER_TIMES_ENV, USER_TIMES_DEFAULT = "CONNECTOR_USER_LIMIT_TIMES", 2
MAX_APPS_ENV, MAX_APPS_DEFAULT = "CONNECTOR_MAX_APPS", 10
# The record's ``via`` of a tool call Dana's agent made in work done for an app (not the app's own call).
VIA_RUN = "run"
# A cloud app (reachable from the internet) has its own, lower, held calls a day.
CLOUD_HELD_ENV, CLOUD_HELD_DEFAULT = "CONNECTOR_CLOUD_HELD_PER_DAY", 15
WORDS = {CALLS: "calls a minute", RESULT_CHARS: "characters of results a day", HELD: "requests for your OK a day",
         SENDS: "sends a day", ASKS: "requests to Dana (ask_dana) a day", MODEL: "calls that use Dana's model a day",
         STEPS: "steps of Dana's model a day"}
SEND_CLASS = "send_or_destroy"
ASK_TOOL = "ask_dana"
# The longest ask_dana message (characters): longer is refused before anything runs.
ASK_MAX_CHARS = 8000
WINDOW = 60.0

_minute: Dict[str, Deque[float]] = {}
# Calls of each app running now, by limit (ASKS, MODEL): a call is recorded when it ends, so many at once would
# all pass the day's count; these count too.
_running: Dict[Tuple[str, str], int] = {}


@contextlib.contextmanager
def running(app_id: str, name: str) -> Iterator[None]:
    """Inside, a call of the app counted by limit ``name`` (ASKS, MODEL) runs and is not recorded yet."""
    key = (app_id, name)
    _running[key] = _running.get(key, 0) + 1
    try:
        yield
    finally:
        _running[key] -= 1
        if not _running[key]:
            del _running[key]


@dataclass(frozen=True)
class Reached:
    """A limit an app reached: which, the most it allows, when it resets (aware, the server's zone);
    ``everyone``: the ceiling of all the user's apps together, not the app's own."""
    limit: str
    most: int
    resets_at: datetime.datetime
    everyone: bool = False

    @property
    def sentence(self) -> str:
        """What the app reads."""
        when = self.resets_at.strftime("%H:%M")
        if self.limit != CALLS:
            when = f"midnight ({when}, the server's time)"
        who = "The user's connected apps together reached their" if self.everyone else "This app reached its"
        return (f"{who} limit of {self.most:,} {WORDS[self.limit]} in Dana, so nothing was done. It "
                f"resets at {when}; do not retry before then.")

    @property
    def structured(self) -> Dict[str, object]:
        return {"status": "limit_reached", "limit": self.limit, "most": self.most,
                "resets_at": self.resets_at.isoformat(timespec="seconds"),
                **({"all_apps": True} if self.everyone else {})}


def _setting(env: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(env) or default))
    except ValueError:
        return default


def user_most(name: str, kind: str = "local") -> int:
    """The most all of a user's apps together get of the day's limit ``name``."""
    return most(name, kind) * _setting(USER_TIMES_ENV, USER_TIMES_DEFAULT)


def max_apps() -> int:
    """How many connected apps a user may have (``CONNECTOR_MAX_APPS``)."""
    return _setting(MAX_APPS_ENV, MAX_APPS_DEFAULT)


def _over(name: str, app_count: int, user_count: int, kind: str = "local") -> Optional[Reached]:
    """The day's limit ``name`` reached by the app (``app_count``) or by all the user's apps (``user_count``)."""
    if app_count >= most(name, kind):
        return Reached(name, most(name, kind), _midnight())
    if user_count >= user_most(name, kind):
        return Reached(name, user_most(name, kind), _midnight(), everyone=True)
    return None


def most(name: str, kind: str = "local") -> int:
    """The limit ``name`` allows an app of ``kind`` (its setting, a whole number of at least 1; else its
    default). A cloud app's held calls a day: ``CONNECTOR_CLOUD_HELD_PER_DAY`` (15)."""
    env, default = ENV[name], DEFAULTS[name]
    if name == HELD and kind == "cloud":
        env, default = CLOUD_HELD_ENV, CLOUD_HELD_DEFAULT
    try:
        return max(1, int(os.getenv(env) or default))
    except ValueError:
        return default


def all_most(kind: str = "local") -> Dict[str, int]:
    """Every limit's most for an app of ``kind``, by name (the API's ``limits``)."""
    return {n: most(n, kind) for n in NAMES}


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


def _whose(user_id: str, app_id: Optional[str]) -> Tuple[str, Tuple[str, ...]]:
    """What follows ``user_id = ?`` in a WHERE for one app of the user's (``app_id``) or all of them (None), and
    the arguments from the user's id on."""
    if app_id is None:
        return "", (user_id,)
    return " AND app_id = ?", (user_id, app_id)


def result_chars_today(user_id: str, app_id: Optional[str]) -> int:
    """Characters of results the app (None: all the user's apps) got today, in its calls and its runs."""
    where, args = _whose(user_id, app_id)
    with get_db_connection() as conn:
        row = conn.execute(f"SELECT COALESCE(SUM(result_chars), 0) FROM connector_calls WHERE user_id = ?{where} AND at >= ?",
                           (*args, _utc(_day_start()))).fetchone()
    return int(row[0])


def held_today(user_id: str, app_id: Optional[str]) -> int:
    """Held calls the app (None: all the user's apps) made today, and the prompts its runs asked for the user's
    OK (recorded ``via`` ``run``)."""
    where, args = _whose(user_id, app_id)
    with get_db_connection() as conn:
        held = conn.execute(f"SELECT COUNT(*) FROM held_calls WHERE user_id = ?{where} AND created_at >= ?",
                            (*args, _utc(_day_start()))).fetchone()
        asked = conn.execute(f"SELECT COUNT(*) FROM connector_calls WHERE user_id = ?{where} AND via = ? AND outcome IN "
                             "('held', 'approved', 'denied', 'expired') AND at >= ?",
                             (*args, VIA_RUN, _utc(_day_start()))).fetchone()
    return int(held[0]) + int(asked[0])


def sends_today(user_id: str, app_id: Optional[str]) -> int:
    """Calls of the always-ask class (``send_or_destroy``) the user approved today and that ran (the app's own and
    its runs'; None: all the user's apps)."""
    where, args = _whose(user_id, app_id)
    with get_db_connection() as conn:
        row = conn.execute(f"SELECT COUNT(*) FROM connector_calls WHERE user_id = ?{where} AND class = ? "
                           "AND outcome = 'approved' AND at >= ?",
                           (*args, SEND_CLASS, _utc(_day_start()))).fetchone()
    return int(row[0])


def calls_of_today(user_id: str, app_id: Optional[str], tools: Sequence[str], *, refused: bool = True) -> int:
    """The app's calls today of the connector tools ``tools`` (a call refused by a limit is not recorded), its runs'
    too; None: all the user's apps. ``refused``: count the refused ones too (a refused call of a model-backed tool
    may have cost a model call in its pin; a refused ``ask_dana`` never ran)."""
    if not tools:
        return 0
    marks = ",".join("?" * len(tools))
    also = "" if refused else "AND outcome != 'refused' "
    where, args = _whose(user_id, app_id)
    with get_db_connection() as conn:
        row = conn.execute(f"SELECT COUNT(*) FROM connector_calls WHERE user_id = ?{where} AND tool IN ({marks}) "
                           f"{also}AND at >= ?", (*args, *tools, _utc(_day_start()))).fetchone()
    return int(row[0])


def steps_today(user_id: str, app_id: Optional[str]) -> int:
    """Calls of Dana's model made today in the app's work (None: all the user's apps' work)."""
    where, args = _whose(user_id, app_id)
    with get_db_connection() as conn:
        row = conn.execute(f"SELECT COALESCE(SUM(steps), 0) FROM connector_steps WHERE user_id = ?{where} AND day = ?",
                           (*args, _day_start().date().isoformat())).fetchone()
    return int(row[0])


def used(user_id: str, app_id: str, model_tools: Sequence[str] = ()) -> Dict[str, int]:
    """What the app used of each limit (the API's ``used``); ``model_tools``: the connector names of the tools
    marked ``Connector(model=True)``."""
    return {CALLS: calls_this_minute(app_id), RESULT_CHARS: result_chars_today(user_id, app_id),
            HELD: held_today(user_id, app_id), SENDS: sends_today(user_id, app_id),
            ASKS: calls_of_today(user_id, app_id, (ASK_TOOL,), refused=False),
            MODEL: calls_of_today(user_id, app_id, model_tools), STEPS: steps_today(user_id, app_id)}


def before_reading(user_id: str, app_id: str) -> Optional[Reached]:
    """Before the app (or its run) reads more: the result characters a day, its own and all the user's apps'."""
    return _over(RESULT_CHARS, result_chars_today(user_id, app_id), result_chars_today(user_id, None))


def take_call(user_id: str, app_id: str) -> Optional[Reached]:
    """Before a ``tools/call`` of the app: the limit it would pass (None: it may run, and it is counted)."""
    now = time.monotonic()
    times = _trim(app_id, now)
    if len(times) >= most(CALLS):
        resets = clock.now() + datetime.timedelta(seconds=max(1.0, WINDOW - (now - times[0])))
        return Reached(CALLS, most(CALLS), resets.replace(microsecond=0))
    reached = before_reading(user_id, app_id)
    if reached is not None:
        return reached
    times.append(now)
    return None


def take_step(user_id: str, app_id: str) -> Optional[Reached]:
    """Before a call of Dana's model in the app's work (a step of its run, a tool's model call): the model steps a
    day, the app's and all the user's apps'; None: it may run, and it is counted."""
    reached = _over(STEPS, steps_today(user_id, app_id), steps_today(user_id, None))
    if reached is not None:
        return reached
    with get_db_connection() as conn:
        conn.execute("INSERT INTO connector_steps (user_id, app_id, day, steps) VALUES (?, ?, ?, 1) "
                     "ON CONFLICT(user_id, app_id, day) DO UPDATE SET steps = steps + 1",
                     (user_id, app_id, _day_start().date().isoformat()))
        conn.commit()
    return None


def refused_today(user_id: str, app_id: Optional[str], tools: Sequence[str]) -> int:
    """The app's calls today of the connector tools ``tools`` that were refused (a watch request that did not
    compile cost a model call all the same); None: all the user's apps."""
    if not tools:
        return 0
    marks = ",".join("?" * len(tools))
    where, args = _whose(user_id, app_id)
    with get_db_connection() as conn:
        row = conn.execute(f"SELECT COUNT(*) FROM connector_calls WHERE user_id = ?{where} AND tool IN ({marks}) "
                           "AND outcome = 'refused' AND at >= ?", (*args, *tools, _utc(_day_start()))).fetchone()
    return int(row[0])


def before_hold(user_id: str, app_id: str, cls: str, kind: str = "local", costly: Sequence[str] = ()) -> Optional[Reached]:
    """Before a new held call of the app (class ``cls``, an app of ``kind``), or a prompt its run asks: the limit
    it would pass (None: it may be held). ``costly``: tools whose pin costs a model call before they are held
    (``add_watch_rule``'s compile): their refused calls today count as held calls too, so a request that never
    compiles is limited the same."""
    reached = _over(HELD, held_today(user_id, app_id) + refused_today(user_id, app_id, costly),
                    held_today(user_id, None) + refused_today(user_id, None, costly), kind)
    if reached is not None:
        return reached
    if cls == SEND_CLASS:
        return before_send(user_id, app_id)
    return None


def before_ask(user_id: str, app_id: str) -> Optional[Reached]:
    """Before an ``ask_dana`` of the app (a whole turn of Dana's agent): its asks a day, when it would pass them."""
    return _over(ASKS, calls_of_today(user_id, app_id, (ASK_TOOL,), refused=False) + _running.get((app_id, ASKS), 0),
                 calls_of_today(user_id, None, (ASK_TOOL,), refused=False))


def before_model(user_id: str, app_id: str, model_tools: Sequence[str]) -> Optional[Reached]:
    """Before a call of a tool marked ``Connector(model=True)``: the app's model-backed calls a day."""
    return _over(MODEL, calls_of_today(user_id, app_id, model_tools) + _running.get((app_id, MODEL), 0),
                 calls_of_today(user_id, None, model_tools))


def before_send(user_id: str, app_id: str) -> Optional[Reached]:
    """Before a send of the app runs (held, or approved, in its own call or in its run): the sends limit."""
    return _over(SENDS, sends_today(user_id, app_id), sends_today(user_id, None))


def forget(app_id: str) -> None:
    """Drop an app's minute (it was removed)."""
    _minute.pop(app_id, None)


def clear() -> None:
    """Forget every minute (tests)."""
    _minute.clear()
    _running.clear()
