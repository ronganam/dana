"""Light events for the dashboards of a user's tablets and TVs (docs/dashboard.md, "Events").

Each open dashboard (``GET /api/dashboard/events``, core/dashboard_api.py) holds a queue here under its
owner's id; :func:`publish` puts one event on every queue of that user and never waits: a queue that is
full (a stalled screen) drops the event. Kept in memory only: a screen that was away reads the dashboard
again when it comes back. Events (``{"type", "data"}``):

- ``glance``: a message the user shows on room screens (core/notify.py): ``{kind, title, body, tag, data, at}``
- ``live``: the user's live activities changed (core/live.py): read ``/api/dashboard/widget`` of a Live widget
"""

import asyncio
import contextlib
import logging
from typing import Any, Dict, Iterator, Set

from core.users import User

logger = logging.getLogger(__name__)

QUEUE_SIZE = 20
_queues: Dict[str, Set[asyncio.Queue]] = {}


@contextlib.contextmanager
def subscribe(user: User) -> Iterator[asyncio.Queue]:
    """A queue receiving ``user``'s dashboard events while the ``with`` block runs."""
    queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
    _queues.setdefault(user.id, set()).add(queue)
    try:
        yield queue
    finally:
        held = _queues.get(user.id)
        if held is not None:
            held.discard(queue)
            if not held:
                _queues.pop(user.id, None)


def listening(user: User) -> int:
    """How many dashboards of ``user`` are open now."""
    return len(_queues.get(user.id, ()))


def publish(user: User, etype: str, data: Dict[str, Any]) -> int:
    """Put an event on each of ``user``'s open dashboards; returns how many took it."""
    took = 0
    for queue in list(_queues.get(user.id, ())):
        try:
            queue.put_nowait({"type": etype, "data": data})
            took += 1
        except asyncio.QueueFull:
            logger.debug(f"Dashboard events: a screen of user {user.id} is not reading; dropped {etype}")
    return took
