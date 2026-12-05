"""Which tools each user's chat calls, and so which tools a chat turn always
offers (docs/usage.md, "Where the tokens go"; core/addons/registry.py
``turn_tools``).

Every tool call Dana's model makes for a user (the agent loop, an approved
call, a learned phrase, realtime voice) adds one to ``tool_calls_daily``
(core migration ``m0013_tool_calls``) for that user and day (:func:`record`).

A user's **favourites** (:func:`favourites`) are their most-called tools of the
last ``FAVOURITES_DAYS`` days up to yesterday: at most ``AGENT_FAVOURITE_TOOLS``
(default 12), each called at least ``FAVOURITES_MIN_CALLS`` times. Today's calls
never count, so the set is computed once a day and is the same after a
restart: the tool list a turn starts with stays a stable, cacheable prefix.

**Mode** (:func:`mode`): ``auto`` (the default) sends a turn the tools of
everyone's addons, the favourites and ``use_tools``, and the model loads any
other connected addon's tools with ``use_tools``; ``all`` sends every tool the
user has on every call (a small deployment, debugging). ``AGENT_TOOLS`` in env
wins over the server setting ``agent_tools`` (core/server_settings.py).
"""

import logging
import os
from datetime import timedelta
from typing import Dict, Optional, Tuple

from core import clock, server_settings
from core.db import get_db_connection
from core.users import User

logger = logging.getLogger(__name__)

FAVOURITES_DAYS = 30
FAVOURITES_MIN_CALLS = 2
SETTING = "agent_tools"
MODES = ("auto", "all")

# user id → (the day they were computed, the favourite tool names)
_cache: Dict[str, Tuple[str, Tuple[str, ...]]] = {}


def _max_favourites() -> int:
    try:
        return max(0, int(os.getenv("AGENT_FAVOURITE_TOOLS", "12") or 12))
    except ValueError:
        return 12


def _today() -> str:
    return clock.now().strftime("%Y-%m-%d")


def record(user: Optional[User], name: str) -> None:
    """Count one call of tool ``name`` by ``user``'s chat today. Never raises."""
    if user is None or not name:
        return
    try:
        with get_db_connection() as conn:
            conn.execute("INSERT INTO tool_calls_daily (user_id, day, tool, calls) VALUES (?, ?, ?, 1) "
                         "ON CONFLICT(user_id, day, tool) DO UPDATE SET calls = calls + 1",
                         (user.id, _today(), name))
            conn.commit()
    except Exception:
        logger.warning(f"Could not count a call of {name}", exc_info=True)


def favourites(user: User) -> Tuple[str, ...]:
    """``user``'s most-called tools (most first, then by name), computed once a day."""
    today = _today()
    hit = _cache.get(user.id)
    if hit is not None and hit[0] == today:
        return hit[1]
    since = (clock.now() - timedelta(days=FAVOURITES_DAYS)).strftime("%Y-%m-%d")
    try:
        with get_db_connection() as conn:
            rows = conn.execute(
                "SELECT tool, SUM(calls) AS n FROM tool_calls_daily WHERE user_id = ? AND day >= ? AND day < ? "
                "GROUP BY tool HAVING n >= ? ORDER BY n DESC, tool LIMIT ?",
                (user.id, since, today, FAVOURITES_MIN_CALLS, _max_favourites())).fetchall()
    except Exception:
        logger.warning(f"Could not read the tool calls of user {user.id}", exc_info=True)
        return ()
    names = tuple(r["tool"] for r in rows)
    _cache[user.id] = (today, names)
    return names


def forget_cache() -> None:
    """Drop the computed favourites (tests)."""
    _cache.clear()


def mode() -> str:
    """``auto`` or ``all`` (see the module docstring): ``AGENT_TOOLS``, else the server setting."""
    value = os.getenv("AGENT_TOOLS", "").strip().lower()
    if value in MODES:
        return value
    stored = server_settings.get(SETTING)
    return stored if stored in MODES else "auto"


def set_mode(value: str, *, by: Optional[str] = None) -> None:
    """Store the server's mode (``AGENT_TOOLS`` in env still wins).

    Raises:
        ValueError: not one of :data:`MODES`.
    """
    if value not in MODES:
        raise ValueError(f"agent_tools must be one of {MODES}")
    server_settings.put(SETTING, value, by=by)


def send_all() -> bool:
    """Every call gets every tool the user has (mode ``all``)."""
    return mode() == "all"
