"""Watches a connected app made before watches recorded their app (m0006) count as that app's
(docs/watches.md, "Made by a connected app"): a watch with no ``app_id`` whose making is in the
connector's record (``connector_calls``: the app's ``add_watch_rule`` call, approved or run, with
the same request, the watch made within a day after it, or just before a call that ran) gets that app's id. Each call marks one
watch, the nearest made after it.

What this cannot tell: a watch an app made through ``ask_dana`` (Dana's agent made it; the record
holds the ask, not the tool call), one made more than ``CONNECTOR_LOG_DAYS`` ago (the record is
pruned), and one whose app was removed (its record went with it): those stay the user's own."""

import datetime
import json
import sqlite3
from typing import Dict, Optional

VERSION = 7
NAME = "app_watches_before"

TOOLS = ("add_watch_rule", "create_watch")
OUTCOMES = ("ran", "approved")
WITHIN = datetime.timedelta(days=1)
# A call that ran is recorded once it returned, just after its watch was made.
BEFORE = datetime.timedelta(minutes=2)


def _when(raw: str) -> Optional[datetime.datetime]:
    try:
        at = datetime.datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=datetime.timezone.utc)


def _request(arguments: str) -> Optional[str]:
    """The request a recorded call gave (None: not readable); a long one was cut and ends with "…"."""
    try:
        args = json.loads(arguments)
    except ValueError:
        return None
    value = args.get("request") if isinstance(args, dict) else None
    return value if isinstance(value, str) and value else None


def _same(recorded: str, request: str) -> bool:
    return request == recorded or (recorded.endswith("…") and request.startswith(recorded[:-1]))


def up(conn: sqlite3.Connection) -> None:
    has_record = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'connector_calls'").fetchone()
    if not has_record:
        return
    calls = conn.execute(f"SELECT user_id, app_id, at, arguments FROM connector_calls WHERE tool IN ({','.join('?' * len(TOOLS))}) "
                         f"AND outcome IN ({','.join('?' * len(OUTCOMES))}) ORDER BY at",
                         (*TOOLS, *OUTCOMES)).fetchall()
    watches = conn.execute("SELECT id, user_id, request, created_at FROM watches WHERE app_id IS NULL").fetchall()
    marked: Dict[str, str] = {}
    for user_id, app_id, at, arguments in calls:
        asked, request = _when(at), _request(arguments)
        if asked is None or request is None:
            continue
        best = None
        for wid, owner, said, created in watches:
            made = _when(created)
            if (owner != user_id or wid in marked or made is None or not (asked - BEFORE <= made <= asked + WITHIN)
                    or not _same(request, str(said or ""))):
                continue
            if best is None or made < best[1]:
                best = (wid, made)
        if best is not None:
            marked[best[0]] = app_id
    for wid, app_id in marked.items():
        conn.execute("UPDATE watches SET app_id = ? WHERE id = ? AND app_id IS NULL", (app_id, wid))
