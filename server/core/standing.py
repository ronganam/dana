"""Calls the user lets one of their own watches make without asking (docs/watches.md, "Without asking").

Dana asks before a call; the user approves the same call of the same watch :data:`TIMES` times in a row;
then she may offer to stop asking for exactly that call. This module keeps the count and the answer, per
user, source (``"watch"``), source id, tool and arguments (:func:`same`). It decides nothing about safety:
whether a call may ever stand is its tool's own declaration (``core.addons.registry.may_stand``) and the
source's own rules (``addons/watches/standing.py``), both checked again each time the call is about to run.

``counting`` → ``offered`` after :data:`TIMES` approvals → ``on`` when the user says yes. A denial starts the
count again and ends one that was on. ``off``: the user said no, or "ask me again"; that is remembered, and
only the user turns it on again. :func:`edited`: the source changed, so everything but the noes is forgotten.
"""

import datetime
import json
import uuid
from typing import Any, Dict, List, Mapping, Optional

from core.db import get_db_connection
from core.users import User

COUNTING, OFFERED, ON, OFF = "counting", "offered", "on", "off"
TIMES = 3
_COLUMNS = "id, source, source_id, tool, args, streak, status, updated_at"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _tidy(value: Any) -> Any:
    if isinstance(value, Mapping):
        out = {str(k): _tidy(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v is not None and v != "" and v != {} and v != []}
    if isinstance(value, (list, tuple)):
        return [_tidy(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value.strip() if isinstance(value, str) else value


def same(args: Any) -> str:
    """The arguments of a call in the one form two calls are compared in: keys sorted, what is left empty
    dropped, texts trimmed, 21.0 as 21. Nothing else is taken for equal."""
    return json.dumps(_tidy(args if isinstance(args, Mapping) else {}), ensure_ascii=False, sort_keys=True)


def _row(r: Any) -> Dict[str, Any]:
    return {**dict(r), "args": json.loads(r["args"])}


def get(user: User, standing_id: str) -> Optional[Dict[str, Any]]:
    """``user``'s row, or None (also for someone else's id)."""
    with get_db_connection() as conn:
        r = conn.execute(f"SELECT {_COLUMNS} FROM standing WHERE id = ? AND user_id = ?",
                         (standing_id, user.id)).fetchone()
    return _row(r) if r else None


def find(user: User, source: str, source_id: str, tool: str, args: Any) -> Optional[Dict[str, Any]]:
    """The row of exactly this call of this source, or None."""
    with get_db_connection() as conn:
        r = conn.execute(f"SELECT {_COLUMNS} FROM standing WHERE user_id = ? AND source = ? AND source_id = ? "
                         "AND tool = ? AND args = ?", (user.id, source, source_id, tool, same(args))).fetchone()
    return _row(r) if r else None


def listing(user: User, source: str, source_id: str = "", status: str = "") -> List[Dict[str, Any]]:
    """``user``'s rows of ``source`` (of one source id, of one status), oldest first."""
    with get_db_connection() as conn:
        rows = conn.execute(f"SELECT {_COLUMNS} FROM standing WHERE user_id = ? AND source = ? "
                            "AND (? = '' OR source_id = ?) AND (? = '' OR status = ?) ORDER BY rowid",
                            (user.id, source, source_id, source_id, status, status)).fetchall()
    return [_row(r) for r in rows]


def answered(user: User, source: str, source_id: str, tool: str, args: Any, approved: bool) -> str:
    """The user answered this call's card; returns the status after. An approval counts one more in a row (the
    third makes it ``offered``); anything else starts over and ends an offer or a standing yes. ``off`` stays."""
    key = (user.id, source, source_id, tool, same(args))
    with get_db_connection() as conn:
        conn.execute("INSERT INTO standing (id, user_id, source, source_id, tool, args, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", (uuid.uuid4().hex[:12], *key, _now()))
        if approved:
            conn.execute("UPDATE standing SET streak = streak + 1, updated_at = ?, status = CASE WHEN "
                         "status = 'counting' AND streak + 1 >= ? THEN 'offered' ELSE status END "
                         "WHERE user_id = ? AND source = ? AND source_id = ? AND tool = ? AND args = ?",
                         (_now(), TIMES, *key))
        else:
            conn.execute("UPDATE standing SET streak = 0, updated_at = ?, "
                         "status = CASE WHEN status = 'off' THEN 'off' ELSE 'counting' END "
                         "WHERE user_id = ? AND source = ? AND source_id = ? AND tool = ? AND args = ?", (_now(), *key))
        status = conn.execute("SELECT status FROM standing WHERE user_id = ? AND source = ? AND source_id = ? "
                              "AND tool = ? AND args = ?", key).fetchone()["status"]
        conn.commit()
    return str(status)


def choose(user: User, standing_id: str, on: bool) -> bool:
    """The user's own choice for a call they were offered: without asking (``on``), or ask (remembered: not
    offered again). False when it is not theirs or was never offered."""
    with get_db_connection() as conn:
        done = conn.execute("UPDATE standing SET status = ?, streak = 0, updated_at = ? WHERE id = ? AND user_id = ? "
                            "AND status != 'counting'", (ON if on else OFF, _now(), standing_id, user.id)).rowcount
        conn.commit()
    return bool(done)


def edited(user: User, source: str, source_id: str) -> None:
    """The source changed: every count, offer and yes of it ends; the user's noes stay."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM standing WHERE user_id = ? AND source = ? AND source_id = ? AND status != 'off'",
                     (user.id, source, source_id))
        conn.commit()


def gone(user: User, source: str, source_id: str) -> None:
    """The source was deleted: nothing of it is kept."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM standing WHERE user_id = ? AND source = ? AND source_id = ?",
                     (user.id, source, source_id))
        conn.commit()
