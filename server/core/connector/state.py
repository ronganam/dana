"""The connector's server-wide state (server/docs/connector.md, "The switch" and "Refused requests").

**The switch**: one setting, stored in the database (``server_settings`` key
:data:`PAUSED_KEY`), read on every request, so a change made by the page, the phone
app or ``bin/dana connector pause --all`` (another process) holds at once, without a
restart. While it is on, every connected app is paused: the connector listener answers
404 to everything, ``/mcp`` on the main listener answers 401 to every connected app
(``apps.App.usable``), work done for an app stops as for a paused app, and held calls
that wait cannot be approved (they expire as usual).

**Refused requests**: what the connector listener refused before a request reached an
app is counted per hour and reason (:data:`REASONS`), never stored one by one. Counts
gather in memory and are written by :func:`flush` (the notices loop, every minute, and
at shutdown); :func:`refused` reads the stored and the unwritten ones together. Kept as
long as the record (``record.retention_days``).
"""

import datetime
import logging
import threading
from typing import Dict, Optional, Tuple

from core import server_settings
from core.db import get_db_connection

logger = logging.getLogger(__name__)

PAUSED_KEY = "connector_paused"
# Why a request was refused before it reached an app.
PAUSED, ADDRESS, PATH, SHAPE, TOKEN = "paused", "address", "path", "shape", "token"
# A connected app's call past one of its limits (core/connector/limits.py): it reached the app, but is counted here too.
LIMIT = "limit"
REASONS = (PAUSED, ADDRESS, PATH, SHAPE, TOKEN, LIMIT)

_pending: Dict[Tuple[str, str], int] = {}
_lock = threading.Lock()


def paused() -> bool:
    """Every connected app is paused (the switch is on)."""
    return bool((server_settings.get(PAUSED_KEY) or {}).get("paused"))


def switch() -> Dict[str, Optional[str]]:
    """The switch as stored: ``{paused, changed_at, changed_by}`` (``changed_*`` None when never changed)."""
    stored = server_settings.get(PAUSED_KEY) or {}
    return {"paused": bool(stored.get("paused")), "changed_at": stored.get("changed_at"),
            "changed_by": stored.get("changed_by")}


def set_paused(value: bool, *, by: Optional[str] = None) -> None:
    """Turn the switch on (every connected app paused) or off; ``by``: the user id who did it."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    server_settings.put(PAUSED_KEY, {"paused": bool(value), "changed_at": now, "changed_by": by}, by=by)
    logger.warning(f"Connected apps {'paused' if value else 'resumed'}, all of them"
                   f"{f' (by user {by})' if by else ''}")


def _hour(at: Optional[datetime.datetime] = None) -> str:
    return (at or datetime.datetime.now(datetime.timezone.utc)).astimezone(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H")


def count(reason: str) -> None:
    """Count one request refused for ``reason`` (one of :data:`REASONS`) in this hour."""
    if reason not in REASONS:
        raise ValueError(f"reason must be one of {', '.join(REASONS)}")
    with _lock:
        key = (_hour(), reason)
        _pending[key] = _pending.get(key, 0) + 1


def flush() -> int:
    """Write the counts gathered in memory; returns how many requests they were. Never raises."""
    with _lock:
        pending = dict(_pending)
        _pending.clear()
    if not pending:
        return 0
    try:
        with get_db_connection() as conn:
            for (hour, reason), n in pending.items():
                conn.execute("INSERT INTO connector_refusals (hour, reason, count) VALUES (?, ?, ?) "
                             "ON CONFLICT(hour, reason) DO UPDATE SET count = count + excluded.count", (hour, reason, n))
            conn.commit()
    except Exception as e:
        logger.warning(f"Connector refusals not written ({sum(pending.values())} kept for the next pass): {e}")
        with _lock:
            for key, n in pending.items():
                _pending[key] = _pending.get(key, 0) + n
        return 0
    return sum(pending.values())


def refused(days: int = 7) -> Dict[str, object]:
    """Requests refused in the last ``days`` days and today (in UTC hours): ``{week, today, by_reason}``
    (``week`` is the whole span, ``by_reason`` over it, every reason named)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    since, today = _hour(now - datetime.timedelta(days=days)), _hour(now.replace(hour=0))
    with get_db_connection() as conn:
        rows = conn.execute("SELECT hour, reason, count FROM connector_refusals WHERE hour >= ?", (since,)).fetchall()
    found = [(r["hour"], r["reason"], int(r["count"])) for r in rows]
    with _lock:
        found += [(h, r, n) for (h, r), n in _pending.items() if h >= since]
    by_reason = {r: 0 for r in REASONS}
    for _, reason, n in found:
        by_reason[reason] = by_reason.get(reason, 0) + n
    return {"week": sum(n for _, _, n in found), "today": sum(n for h, _, n in found if h >= today),
            "by_reason": by_reason}


def prune(days: int) -> int:
    """Delete the counts older than ``days`` days; returns how many rows."""
    cutoff = _hour(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days))
    with get_db_connection() as conn:
        gone = conn.execute("DELETE FROM connector_refusals WHERE hour < ?", (cutoff,)).rowcount
        conn.commit()
    return gone
