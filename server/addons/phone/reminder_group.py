"""Reminders that arrive together reach the phone as one ``reminder`` event (docs/notifications.md, "Push").

The app's reminder screen shows one event at a time, so reminders that land in
the same moment from different places (a place trigger, a car trigger, a
watch's reminder) are held for a short window and sent as one event:
:func:`add` puts a ``reminder`` message's data with what is held for its user;
the window is ``REMINDER_GROUP_SECONDS`` (default 3) after the last arrival,
at most :data:`MAX_HOLD_SECONDS` after the first, then one ``push.send`` with
``core.notify.reminder_data`` of all of them. ``REMINDER_GROUP_SECONDS=0``
sends each at once.

What is held lives in memory, per user: :func:`flush` sends it now (the
server's shutdown calls it, addons/phone/api.py; tests call it instead of
waiting), :func:`flush_due` only what is due on :data:`clock`.
"""

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from core import notify
from core.users import User
from addons.phone import push

logger = logging.getLogger(__name__)

MAX_HOLD_SECONDS = 8.0
clock: Callable[[], float] = time.monotonic


@dataclass
class _Held:
    user: User
    first: float
    last: float
    reminders: List[Dict[str, Any]] = field(default_factory=list)


_held: Dict[str, _Held] = {}
_timers: Dict[str, "asyncio.Task[None]"] = {}


def window() -> float:
    """Seconds a reminder waits for others (``REMINDER_GROUP_SECONDS``, default 3; 0 sends at once)."""
    try:
        return max(0.0, float(os.getenv("REMINDER_GROUP_SECONDS", "3")))
    except ValueError:
        return 3.0


def deadline(first: float, last: float) -> float:
    """When a group that got its first reminder at ``first`` and its newest at ``last`` is sent."""
    return min(last + window(), first + MAX_HOLD_SECONDS)


async def _send(user: User, reminders: List[Dict[str, Any]]) -> bool:
    try:
        return await push.send(user, "reminder", notify.reminder_data(reminders))
    except Exception as e:
        logger.error(f"Phone push: {len(reminders)} reminder(s) for user {user.id} not sent: {e}", exc_info=True)
        return False


async def _timer(user_id: str) -> None:
    while user_id in _held:
        held = _held[user_id]
        wait = deadline(held.first, held.last) - clock()
        if wait > 0:
            await asyncio.sleep(wait)
            continue
        del _held[user_id]
        await _send(held.user, held.reminders)


def _timer_done(user_id: str, task: "asyncio.Task[None]") -> None:
    if _timers.get(user_id) is task:
        del _timers[user_id]


async def add(user: User, data: Dict[str, Any]) -> bool:
    """Send a ``reminder`` message's ``data`` to ``user``'s phone, together with the reminders that arrive
    within the window. True when a phone is registered to get it: once held it counts as sent, like an
    event queued for a phone that missed its ping."""
    reminders = notify.reminder_entries(data)
    if window() <= 0:
        return await _send(user, reminders)
    now = clock()
    held = _held.get(user.id)
    if held is None:
        held = _held[user.id] = _Held(user, now, now)
    held.last = now
    held.reminders.extend(reminders)
    if user.id not in _timers:
        task = asyncio.get_running_loop().create_task(_timer(user.id), name=f"reminder-group-{user.id}")
        _timers[user.id] = task
        task.add_done_callback(lambda t, uid=user.id: _timer_done(uid, t))
    return bool(push.devices(user))


async def flush_due() -> int:
    """Send the groups whose window is over on :data:`clock`. Returns how many events went out."""
    now = clock()
    due = [uid for uid, h in _held.items() if deadline(h.first, h.last) <= now]
    return await _flush(due)


async def flush(user: Optional[User] = None) -> int:
    """Send what is held now, for ``user`` or for everyone (None). Returns how many events went out."""
    return await _flush([user.id] if user is not None else list(_held))


async def _flush(user_ids: List[str]) -> int:
    sent = 0
    for uid in user_ids:
        held = _held.pop(uid, None)
        if held is not None:
            await _send(held.user, held.reminders)
            sent += 1
    return sent


async def flush_on_shutdown(app: Any) -> None:
    """The server is stopping: what is held goes out now (an aiohttp ``on_shutdown`` handler)."""
    n = await flush()
    if n:
        logger.info(f"Phone push: {n} held reminder event(s) sent at shutdown")
