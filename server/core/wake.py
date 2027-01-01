"""The wake flow: one daily "the user is up" event per user → the event
``core.user.woke`` (``why``; the tasks addon fires the wake-trigger tasks) and
their morning briefing (docs/people.md, "Wake detection"; docs/signals.md),
and whether the user is up and looking at their phone right now
(:func:`presence`, :func:`awake_and_looking`: for anything that decides when
to interrupt them).
A composer: a delivery channel plus a source of the ``wake`` signal
(core/signals.py: Dana's phone app). Anyone without both
is skipped.

Inside the user's wake window (core/wake_window.py), today:

- an **unlock** (:func:`unlock`, from the phone) starts a check: after
  :data:`WAKE_CONFIRM_SECONDS` the screen must have been on at least
  :data:`WAKE_MIN_SCREEN_SECONDS` since (the highest-ranked
  ``screen_sessions`` provider that answers: the phone's own screen
  sessions; none → the unlock is trusted);
- a **sleep** session (:func:`sleep_ended`, Health Connect through the
  phone) ending in the window is the wake, at that exact time;
- the **poll** (:func:`poll_once`) fires on enough screen use in the last
  30 minutes when no signal came.

An unlock or the poll counts only after a night's sleep: the screen use it
rests on must follow a screen-off stretch of at least
:data:`WAKE_SLEEP_GAP_MINUTES`, and start today no earlier than
:data:`WAKE_EARLY_MINUTES` before the window (:func:`slept_before`), so
using the phone until 03:00 and falling asleep is no 03:05 wake.

Each goes through ``signals.deliver``: a lower-ranked source's wake is
ignored while a higher-ranked one is recent. Per user: the confirmed wakes
(``wake_log``, one row per user and date: the "once a day" record), the
check in flight and the last moment they used a device (in memory).
"""

import asyncio
import datetime
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from core import briefing, clock, composers, events, signals, users, wake_window
from core.addons import registry
from core.db import connection
from core.users import User

logger = logging.getLogger(__name__)

WAKE_CONFIRM_SECONDS = int(os.getenv("WAKE_CONFIRM_SECONDS", "600"))
WAKE_MIN_SCREEN_SECONDS = int(os.getenv("WAKE_MIN_SCREEN_SECONDS", "90"))
WAKE_FALLBACK_SECONDS = int(os.getenv("WAKE_FALLBACK_SECONDS", "360"))
WAKE_FALLBACK_SESSIONS = int(os.getenv("WAKE_FALLBACK_SESSIONS", "3"))
WAKE_POLL_SECONDS = int(os.getenv("WAKE_POLL_SECONDS", "300"))
WAKE_SLEEP_GAP_MINUTES = int(os.getenv("WAKE_SLEEP_GAP_MINUTES", "90"))
WAKE_EARLY_MINUTES = int(os.getenv("WAKE_EARLY_MINUTES", "60"))
# How far back the screen sessions are read to find the night before a wake.
LOOKBACK_HOURS = 18
PRESENCE_LOOKING_MINUTES = float(os.getenv("PRESENCE_LOOKING_MINUTES", "5"))
PRESENCE_NIGHT_OFF_MINUTES = float(os.getenv("PRESENCE_NIGHT_OFF_MINUTES", "30"))
PRESENCE_NIGHT_FROM = os.getenv("PRESENCE_NIGHT_FROM", "23:00")

Stretch = Tuple[datetime.datetime, datetime.datetime]

# user id → the local date a confirmation check is running for.
_pending: Dict[str, str] = {}
# user id → the last moment (UTC) they did something on a device (note_active).
_active: Dict[str, datetime.datetime] = {}


def available(user: Optional[User]) -> bool:
    """Whether the wake flow runs for ``user``: a delivery channel and a
    ``wake`` source that delivered recently or is set up."""
    return user is not None and bool(registry.channels(user)) and signals.usable(user, "wake")


def done_today(user: User, today: str) -> bool:
    """Whether ``user``'s wake was already confirmed on ``today``."""
    try:
        with connection() as conn:
            return conn.execute("SELECT 1 FROM wake_log WHERE user_id = ? AND date = ?",
                                (user.id, today)).fetchone() is not None
    except Exception as e:
        logger.error(f"Error checking the wake date of user {user.id}: {e}")
        return False


async def screen_sessions(user: User, since_utc: datetime.datetime,
                          until_utc: datetime.datetime) -> Tuple[Optional[str], Optional[List[Stretch]]]:
    """Each screen-on stretch of ``user`` in [since, until] (UTC start and end,
    clipped to it, oldest first) from the highest-ranked ``screen_sessions``
    provider that answers, and its source (recorded as the ``screen``
    signal's); (None, None) when none answers."""
    source, stretches = await _stretches(user, since_utc, until_utc)
    if source is not None:
        signals.record(user, "screen", source, f"{seconds(stretches or []):.0f}s on")
    return source, stretches


async def _stretches(user: User, since_utc: datetime.datetime,
                     until_utc: datetime.datetime) -> Tuple[Optional[str], Optional[List[Stretch]]]:
    hook, answer = await registry.answer("screen_sessions", user, since_utc, until_utc)
    if hook is None:
        return None, None
    return registry.source_of(hook), sorted((a, b) for a, b in answer)


def seconds(stretches: List[Stretch], since: Optional[datetime.datetime] = None) -> float:
    """Seconds the screen was on in ``stretches`` (from ``since`` on, when given)."""
    total = 0.0
    for start, end in stretches:
        if since is not None:
            start = max(start, since)
        total += max(0.0, (end - start).total_seconds())
    return total


def streak_start(stretches: List[Stretch], at: datetime.datetime,
                 gap_minutes: Optional[int] = None) -> Optional[datetime.datetime]:
    """When the run of screen use that ``at`` belongs to began: the start of the
    first stretch after the last screen-off gap of at least ``gap_minutes``
    (:data:`WAKE_SLEEP_GAP_MINUTES`) before ``at``; None without stretches."""
    gap = datetime.timedelta(minutes=WAKE_SLEEP_GAP_MINUTES if gap_minutes is None else gap_minutes)
    before = [s for s in stretches if s[0] <= at + datetime.timedelta(minutes=1)]
    if not before:
        return None
    start = before[-1][0]
    for prev, cur in zip(reversed(before[:-1]), reversed(before[1:])):
        if cur[0] - prev[1] >= gap:
            break
        start = prev[0]
    return start


def slept_before(user: User, stretches: List[Stretch], at: datetime.datetime) -> bool:
    """Whether the screen use around ``at`` follows a night's sleep: its run
    began (after a screen-off gap of :data:`WAKE_SLEEP_GAP_MINUTES`) today, no
    earlier than :data:`WAKE_EARLY_MINUTES` before ``user``'s wake window.
    True when there is no screen use to judge by."""
    start = streak_start(stretches, at)
    if start is None:
        return True
    local = _local(start)
    if local.date() != _local(at).date():
        return False
    window = wake_window.get(user)
    earliest = int(window.start[:2]) * 60 + int(window.start[3:]) - WAKE_EARLY_MINUTES
    return local.hour * 60 + local.minute >= earliest


def _local(dt: datetime.datetime) -> datetime.datetime:
    return dt.astimezone(clock.get_timezone())


async def unlock(user: User, at_utc: Optional[datetime.datetime] = None, source: str = "phone") -> str:
    """``user``'s phone was unlocked at ``at_utc`` (default now). Returns
    "unavailable" | "ignored" (a higher-ranked source is active) | "outside_window" | "done" | "confirming"."""
    at = at_utc or datetime.datetime.now(datetime.timezone.utc)
    note_active(user, at)
    wake_window.note_unlock(user, _local(at))
    if not signals.deliver(user, "wake", source, at=at, detail="unlock"):
        return "unavailable" if not available(user) else "ignored"
    return await handle_wake(user, "unlock", at)


async def sleep_ended(user: User, start_utc: datetime.datetime, end_utc: datetime.datetime,
                      source: str = "phone") -> str:
    """A sleep session of ``user`` (Health Connect through the phone). Ending
    in today's wake window it is the wake, at ``end_utc``. Returns
    "unavailable" | "ignored" | "outside_window" | "done" | "woke"."""
    start, end = _local(start_utc), _local(end_utc)
    signals.deliver(user, "sleep", source, at=end_utc, start=start_utc, detail=f"{start:%H:%M}–{end:%H:%M}")
    if not available(user):
        return "unavailable"
    today = clock.now().date()
    if end.date() != today or not wake_window.get(user).contains(end.time()):
        return "outside_window"
    if done_today(user, today.isoformat()):
        return "done"
    if not signals.deliver(user, "wake", source, at=end_utc, detail="sleep"):
        return "ignored"
    fired = await _fire_wake(user, today.isoformat(), f"sleep ended {end:%H:%M}", at=end)
    return "woke" if fired else "done"


async def handle_wake(user: User, source: str, signal_utc: datetime.datetime) -> str:
    """A wake signal of ``user`` at ``signal_utc`` that counts. Returns
    "unavailable" | "outside_window" | "done" | "confirming"."""
    if not available(user):
        logger.info(f"Wake signal ({source}) for user {user.id} without a channel or a wake source; skipped.")
        return "unavailable"
    local = _local(signal_utc)
    today = clock.now().date()
    if local.date() != today or not wake_window.get(user).contains(local.time()):
        logger.info(f"Wake signal ({source}) at {local:%H:%M} is outside user {user.id}'s wake window; ignored.")
        return "outside_window"
    if done_today(user, today.isoformat()):
        return "done"
    if _pending.get(user.id) == today.isoformat():
        return "confirming"
    _pending[user.id] = today.isoformat()
    with users.acting_as(user):
        asyncio.create_task(_confirm_wake(user, today.isoformat(), signal_utc, source))
    return "confirming"


async def _confirm_wake(user: User, today: str, since_utc: datetime.datetime, source: str) -> None:
    try:
        logger.info(f"Wake signal ({source}) for user {user.id}: checking in {WAKE_CONFIRM_SECONDS}s that they are up...")
        await asyncio.sleep(WAKE_CONFIRM_SECONDS)
        now = datetime.datetime.now(datetime.timezone.utc)
        _, stretches = await screen_sessions(user, since_utc - datetime.timedelta(hours=LOOKBACK_HOURS), now)
        if stretches is None:
            logger.info("Wake check: no screen sessions from any source; trusting the signal.")
        else:
            on = seconds(stretches, since_utc)
            if on < WAKE_MIN_SCREEN_SECONDS:
                logger.info(f"Wake check: screen on {on:.0f}s since the {source} signal "
                            f"(< {WAKE_MIN_SCREEN_SECONDS}s) — still asleep; waiting for the next one.")
                return
            if not slept_before(user, stretches, since_utc):
                logger.info(f"Wake check: no night's sleep before the {source} signal (screen use since "
                            "before the window) — not a wake; waiting for the next one.")
                return
        await _fire_wake(user, today, f"{source}, screen {seconds(stretches or [], since_utc):.0f}s")
    except Exception as e:
        logger.error(f"Wake handling for user {user.id} failed: {e}", exc_info=True)
    finally:
        if _pending.get(user.id) == today:
            _pending.pop(user.id, None)


async def check_wake_fallback(user: User) -> bool:
    """The poll: no signal came, but ``user``'s screen sessions say they have been up a while."""
    if not available(user):
        return False
    now = clock.now()
    if not wake_window.get(user).contains(now.time()):
        return False
    today = now.date().isoformat()
    if done_today(user, today) or _pending.get(user.id) == today:
        return False
    until = datetime.datetime.now(datetime.timezone.utc)
    source, stretches = await screen_sessions(user, until - datetime.timedelta(hours=LOOKBACK_HOURS), until)
    if not stretches or source is None:
        return False
    since = until - datetime.timedelta(minutes=30)
    recent = [(max(a, since), b) for a, b in stretches if b > since]
    total, count = seconds(recent), sum(1 for a, b in recent if (b - a).total_seconds() >= 5)
    if total < WAKE_FALLBACK_SECONDS or count < WAKE_FALLBACK_SESSIONS:
        return False
    if not slept_before(user, stretches, recent[0][0]):
        return False
    if not signals.deliver(user, "wake", source, detail="screen"):
        return False
    await _fire_wake(user, today, f"screen sessions: {total:.0f}s in {count}")
    return True


async def poll_once() -> Dict[str, bool]:
    """One fallback poll for every user with the wake flow."""
    return await composers.for_each("Wake poll", available, check_wake_fallback)


async def wake_watch_loop() -> None:
    """Poll the screen sessions of every user with the wake flow when no signal comes."""
    while True:
        try:
            await poll_once()
        except Exception:
            logger.exception("Wake poll: a pass failed; the loop goes on")
        await asyncio.sleep(WAKE_POLL_SECONDS)


async def _fire_wake(user: User, today: str, why: str, at: Optional[datetime.datetime] = None) -> bool:
    """Record ``user``'s wake of ``today`` (``at``: when, default now) and send
    ``core.user.woke`` and the briefing; False when it was already recorded."""
    when = _local(at) if at is not None else clock.now()
    with connection() as conn:
        cur = conn.execute("INSERT OR IGNORE INTO wake_log (user_id, date, at, why) VALUES (?, ?, ?, ?)",
                           (user.id, today, when.isoformat(timespec="seconds"), (why or "")[:200]))
        conn.commit()
    if not cur.rowcount:
        return False  # already confirmed today
    logger.info(f"User {user.id} is up ({why}): core.user.woke and the briefing.")
    events.emit("core.user.woke", user, why=why)
    await briefing.on_wake(user)
    return True


# --- Up and looking: when to interrupt ------------------------------------------------------------

def note_active(user: User, at: Optional[datetime.datetime] = None) -> None:
    """``user`` just did something on one of their devices (unlocked the phone,
    opened or cleared a notification): a sign they are up and looking, kept in
    memory. Any add-on that sees such a thing may call it."""
    at = at or datetime.datetime.now(datetime.timezone.utc)
    if at > _active.get(user.id, at - datetime.timedelta(seconds=1)):
        _active[user.id] = at


@dataclass(frozen=True)
class Presence:
    """Whether a user is up and looking at their phone, as far as Dana can tell."""
    known: bool                             # a screen source answered or a device reported use
    looking: bool                           # used in the last PRESENCE_LOOKING_MINUTES
    asleep: bool                            # a long screen-off stretch at night
    last_seen: Optional[datetime.datetime]  # the last screen use or device action (UTC)

    def to_json(self) -> Dict[str, Any]:
        return {"known": self.known, "looking": self.looking, "asleep": self.asleep,
                "last_seen": clock.from_timestamp(self.last_seen.timestamp()).isoformat(timespec="seconds")
                if self.last_seen else None}


def _night(user: User, local: datetime.datetime) -> bool:
    """From :data:`PRESENCE_NIGHT_FROM` until ``user``'s wake today (or the end of their window)."""
    t = local.hour * 60 + local.minute
    try:
        h, m = PRESENCE_NIGHT_FROM.split(":")
        night_from = int(h) * 60 + int(m)
    except ValueError:
        night_from = 23 * 60
    if t >= night_from:
        return True
    end = wake_window.get(user).end_time
    return t < end.hour * 60 + end.minute and not done_today(user, local.date().isoformat())


async def presence(user: User, now: Optional[datetime.datetime] = None) -> Presence:
    """``user``'s :class:`Presence` at ``now`` (UTC, default now), from their
    screen sessions (the ranked ``screen_sessions`` provider), the device use
    add-ons report (:func:`note_active`) and their wake today."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    source, stretches = await _stretches(user, now - datetime.timedelta(hours=12), now)
    seen = [b for _, b in stretches or []]
    active = _active.get(user.id)
    if active is not None and active <= now:
        seen.append(active)
    last = max(seen) if seen else None
    known = source is not None or active is not None
    looking = last is not None and (now - last).total_seconds() <= PRESENCE_LOOKING_MINUTES * 60
    off_long = last is None or (now - last).total_seconds() >= PRESENCE_NIGHT_OFF_MINUTES * 60
    asleep = known and not looking and off_long and _night(user, _local(now))
    return Presence(known=known, looking=looking, asleep=asleep, last_seen=last)


async def awake_and_looking(user: User, now: Optional[datetime.datetime] = None) -> bool:
    """Whether ``user`` is up and using their phone now, so an interruption
    reaches them; True when Dana can't tell (no screen source, no device use),
    so nothing waits forever."""
    p = await presence(user, now)
    return p.looking or not p.known
