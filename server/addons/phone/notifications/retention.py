"""Retention: each user's notifications older than ``NOTIFICATION_RETENTION_DAYS``
(30) are deleted every 6 h, except ones a task was created from (and the
accepted / dismissed suggestions, which only pending ones are not). With the
history on (core/model_history.py), each is kept there as it last was."""
from __future__ import annotations

import asyncio
import datetime
import logging

from core import clock, model_history
from core.db import connection
from core.users import User
from addons.phone.config import for_each_user
from addons.phone.notifications.store import delete_ids
from addons.phone.notifications.values import RETENTION_DAYS

logger = logging.getLogger(__name__)


def purge_old(user: User, days: int = RETENTION_DAYS) -> int:
    """Delete ``user``'s notifications older than ``days``. Returns how many."""
    if days <= 0:
        return 0
    cutoff = (clock.now() - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    with connection() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM notifications WHERE user_id = ? AND posted_at < ? AND id NOT IN "
            "(SELECT ref_id FROM task_links WHERE ref_type = 'notification' AND role = 'origin')",
            (user.id, cutoff)).fetchall()]
        for i in range(0, len(ids) if model_history.enabled() else 0, 500):
            chunk = ids[i:i + 500]
            model_history.add_items(user.id, "notification", [dict(r) for r in conn.execute(
                f"SELECT * FROM notifications WHERE user_id = ? AND id IN ({','.join('?' * len(chunk))})",
                (user.id, *chunk))])
        delete_ids(conn, ids)
        conn.commit()
    if ids:
        logger.info(f"Notification retention: deleted {len(ids)} of user {user.id} older than {days} days")
    return len(ids)


async def purge_all() -> dict:
    """:func:`purge_old` for every user with ``phone``. Returns user id → how many."""
    async def one(user: User) -> int:
        return await asyncio.to_thread(purge_old, user)
    return await for_each_user("Notification retention", one)
