"""Events: how addons (and core) react to each other without importing each
other (../docs/addons.md, "Events").

``emit("tasks.task.created", user, task_id=..., title=...)`` calls every
``@addon.on("tasks.task.created")`` handler of an addon active for ``user``
(``registry.active_addons``), each in its own background task, as ``user``
(``users.acting_as``), with the keyword arguments as one ``data`` dict. A
failing handler is logged and never reaches the emitter or the other
handlers. Names are ``<addon>.<thing>.<what happened>``; core's own start
with ``core.`` (``core.user.woke``).

**Taps** (:func:`tap` / :func:`untap`) see every event: ``fn(name, user,
data)`` is started like a handler for each :func:`emit`, whoever has a handler
for it (the ``watches`` addon matches any event this way).

**The catalog**: what an event means and its data keys are declared as an
:class:`~core.addons.hooks.EventType`: core's in :data:`CORE_EVENTS`, an
addon's in ``Addon(events=)``; ``core.addons.registry.event_types(user)``
lists those of a user.

Where the handlers run:

- emitted on the event loop's thread: tasks on that loop;
- emitted from another thread (a sync function the loop runs with
  ``asyncio.to_thread``) while the server's loop runs: handed to that loop
  with ``call_soon_threadsafe`` (the loop :func:`bind` named, else the last
  loop :func:`emit` ran on);
- without any running loop (a script): at once, one after another, before
  :func:`emit` returns.

:func:`stop` (the app's cleanup) cancels the handlers still running. Tests
wait for the handlers of everything emitted so far with :func:`drain`.

**Interest** (:func:`set_interest` / :func:`interest` / :func:`on_interest`):
a hint from consumers so producers can skip work, e.g. the ``watches`` addon
says which ``entity_id`` values of ``homeassistant.state.changed`` its active
watches name, and the Home Assistant addon subscribes to just those. Per
(user, event type, field): ``None`` = no narrowing (everything may be
wanted), a set = only events whose field is one of those, an empty set =
nothing. In memory only. A producer that ignores it stays correct: emitting
more than asked never breaks a consumer.
"""

import asyncio
import datetime
import functools
import logging
import threading
from typing import Any, Awaitable, Callable, Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

from core import action_log, clock, signal_history, users
from core.db import connection
from core.users import User
from core.addons import registry
from core.addons.hooks import EventType, PastEvent

# A tap: fn(name, user, data), called for every emitted event.
Tap = Callable[[str, User, Dict[str, Any]], Awaitable[None]]
# What one emit starts: (who it is, for the log; fn(user, data)).
_Call = Tuple[str, Callable[[User, Dict[str, Any]], Awaitable[None]]]

logger = logging.getLogger(__name__)

_pending: Set["asyncio.Task[None]"] = set()
# The loop handlers from other threads go to (bind(), or the last one emit ran on).
_loop: Optional[asyncio.AbstractEventLoop] = None
# Handed over with call_soon_threadsafe, not started yet (drain waits for them too).
_handed = 0
_lock = threading.Lock()
_taps: List[Tap] = []
# (user id, event type, field) -> the values wanted (absent: None, no narrowing).
_interest: Dict[Tuple[str, str, str], FrozenSet[str]] = {}
_interest_listeners: List[Callable[[str, str], None]] = []


async def _run(call: _Call, user: User, name: str, data: Dict[str, Any]) -> None:
    who, fn = call
    try:
        # A handler serves the user whoever emitted the event (a connected app's call included).
        with users.acting_as(user), action_log.because("event", name, name), registry.own_work():
            await fn(user, data)
    except Exception:
        logger.exception(f"Event {name}: {who} failed for user {user.id}")


def _start(loop: asyncio.AbstractEventLoop, calls: List[_Call], user: User, name: str,
           data: Dict[str, Any]) -> None:
    for call in calls:
        task = loop.create_task(_run(call, user, name, dict(data)), name=f"event-{name}-{call[0]}")
        _pending.add(task)
        task.add_done_callback(_pending.discard)


def _start_handed(calls: List[_Call], user: User, name: str, data: Dict[str, Any]) -> None:
    global _handed
    try:
        _start(asyncio.get_running_loop(), calls, user, name, data)
    finally:
        with _lock:
            _handed -= 1


def tap(fn: Tap) -> None:
    """Call ``fn(name, user, data)`` for every event emitted from now on, like
    a handler (its own task, as the user, a failure logged); once per function."""
    if fn not in _taps:
        _taps.append(fn)


def untap(fn: Tap) -> None:
    """Stop calling ``fn`` (nothing when it is not tapped)."""
    if fn in _taps:
        _taps.remove(fn)


def set_interest(user_id: str, event_type: str, field: str, values: Optional[Iterable[str]]) -> None:
    """Say which values of ``field`` the consumers of ``event_type`` want for ``user_id``:
    ``None`` = no narrowing, an empty iterable = nothing. Calls every :func:`on_interest`
    listener (``fn(user_id, event_type)``) when the value changed."""
    key = (user_id, event_type, field)
    new = None if values is None else frozenset(str(v) for v in values)
    with _lock:
        if _interest.get(key) == new:
            return
        if new is None:
            del _interest[key]
        else:
            _interest[key] = new
        listeners = list(_interest_listeners)
    for fn in listeners:
        try:
            fn(user_id, event_type)
        except Exception:
            logger.exception(f"Interest listener {getattr(fn, '__name__', 'fn')} failed for {event_type}")


def interest(user_id: str, event_type: str, field: str) -> Optional[FrozenSet[str]]:
    """The values of ``field`` wanted of ``event_type`` for ``user_id``; None when never set or set to None."""
    with _lock:
        return _interest.get((user_id, event_type, field))


def on_interest(fn: Callable[[str, str], None]) -> None:
    """Call ``fn(user_id, event_type)`` synchronously (in the setter's thread) after each
    :func:`set_interest` that changes a value; once per function, a failure logged."""
    with _lock:
        if fn not in _interest_listeners:
            _interest_listeners.append(fn)


def bind(loop: asyncio.AbstractEventLoop) -> None:
    """Make ``loop`` (the server's) the one handlers emitted from other threads run on."""
    global _loop
    _loop = loop


def emit(name: str, user: User, /, **data: Any) -> int:
    """Hand event ``name`` for ``user`` to every handler of an addon active for
    them and to every tap (``name`` and ``user`` are positional, so the data may
    carry keys of those names); returns how many handlers were started (or handed
    to the server's loop), taps not counted. Never raises because of a handler."""
    global _loop, _handed
    handlers = registry.handlers(name, user)
    calls: List[_Call] = [(f"the {h.addon} handler {h.func.__name__}", h.func) for h in handlers]
    calls += [(f"the tap {getattr(t, '__name__', 'tap')}", functools.partial(t, name)) for t in list(_taps)]
    if not calls:
        return 0
    try:
        running: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is not None:
        if _loop is None or _loop.is_closed():
            _loop = running
        _start(running, calls, user, name, data)
    elif _loop is not None and _loop.is_running() and not _loop.is_closed():
        with _lock:
            _handed += 1
        try:
            _loop.call_soon_threadsafe(_start_handed, calls, user, name, dict(data))
        except RuntimeError:  # the loop closed in between
            with _lock:
                _handed -= 1
            for call in calls:
                asyncio.run(_run(call, user, name, dict(data)))
    else:
        for call in calls:
            asyncio.run(_run(call, user, name, dict(data)))
    logger.debug(f"Event {name} for user {user.id}: {len(handlers)} handler(s), {len(calls) - len(handlers)} tap(s)")
    return len(handlers)


async def drain() -> None:
    """Wait until every handler and tap started so far (and any they emit, or
    handed over from another thread) has finished (tests)."""
    while _pending or _handed:
        running = [t for t in _pending if not t.done()]
        if running:
            await asyncio.gather(*running, return_exceptions=True)
        else:
            # only finished tasks whose done callbacks have not run yet, or starts handed over from
            # another thread: give the loop a turn (awaiting finished futures alone never yields)
            await asyncio.sleep(0.01)


def pending() -> List["asyncio.Task[None]"]:
    """The handlers and taps still running."""
    return list(_pending)


async def stop(app: Any = None) -> None:
    """Cancel the handlers and taps still running and forget the bound loop (the app's cleanup)."""
    global _loop
    tasks = list(_pending)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    _loop = None


# --- Core's events (the catalog) --------------------------------------------------------


def _woke_history(user: User, since: datetime.datetime) -> List[PastEvent]:
    """``user``'s confirmed wakes since ``since`` (wake_log), oldest first."""
    first_day = (since.astimezone(clock.get_timezone()).date() - datetime.timedelta(days=1)).isoformat()
    with connection() as conn:
        rows = conn.execute("SELECT at, why FROM wake_log WHERE user_id = ? AND date >= ?",
                            (user.id, first_day)).fetchall()
    out: List[PastEvent] = []
    for at, why in rows:
        try:
            when = datetime.datetime.fromisoformat(at)
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=clock.get_timezone())
        if when >= since:
            out.append((when, {"why": why or ""}))
    out.sort(key=lambda item: item[0])
    return out


_SIGNAL_FIELDS = {"source": "the source that delivered it (\"phone\": Dana's phone app)",
                  "late": "true when it happened more than 30 minutes before it arrived (no reminders then)"}

CORE_EVENTS: Tuple[EventType, ...] = (
    EventType("core.signal.car", "The user got into or out of their car (the phone's car Bluetooth).",
              {"action": "enter | leave", **_SIGNAL_FIELDS,
               "drive_minutes": "on leave: minutes since getting in (null when not known)"},
              history=signal_history.car_history, measured=True),
    EventType("core.signal.train", "The user got on a train, or off it (from an add-on that follows their train).",
              {"action": "enter | leave", **_SIGNAL_FIELDS}, history=signal_history.train_history, measured=True),
    EventType("core.signal.location", "The user arrived at or left one of their places (zones).",
              {"action": "arrive | leave", "zone": "the place's name (\"Home\")",
               "target": "the place's name (the same as zone)", **_SIGNAL_FIELDS,
               "stayed_minutes": "on leave: minutes since arriving there (\"stayed over 9 hours\": gt 540; "
                                 "null when not known)",
               "away_minutes": "on arrive: minutes since last leaving that place (null when not known)",
               "usual_time": "the user's usual time (HH:MM) for this arrive / leave at this place on this kind of "
                             "day (work day or weekend), from the last 4 weeks; empty until known",
               "vs_usual_minutes": "the day's first such arrive / leave: minutes later (+) or earlier (-) than "
                                   "usual_time (\"home later than usual\": gt 30); null otherwise"},
              history=signal_history.location_history, measured=True),
    EventType("core.user.woke", "The user is up for the day (once a day, from the phone's unlocks or screen time).",
              {"why": "what showed they are up, in a few words"}, history=_woke_history, measured=True),
    # core/connector/held.py: a connected app's call that waits for the user's OK.
    EventType("core.held_call.asked", "A connected app (another assistant using Dana) asked to do something that "
              "waits for the user's OK.",
              {"held_id": "the held call's id (POST /api/connector/held/{id})", "app_id": "the connected app's id",
               "app": "the connected app's name (\"Claude\")", "tool": "the Dana tool it would run",
               "name": "the tool's name on the connector", "title": "what it would do, in words (the card's title)",
               "expires_at": "when it expires unanswered (ISO 8601, the server's zone)"}),
    EventType("core.held_call.decided", "A connected app's held call ended: approved and run, denied, expired "
              "unanswered, or failed.",
              {"held_id": "the held call's id", "app_id": "the connected app's id", "app": "the connected app's name",
               "tool": "the Dana tool", "name": "the tool's name on the connector",
               "title": "what it would do, in words", "status": "approved | denied | expired | failed",
               "surface": "where the user answered (empty when nobody did)"}),
)
