"""Adds ``tool_calls_daily``: how many times each user's chat called each tool
per day (core/tool_usage.py), the source of the tools a chat turn always gets
(core/addons/registry.py ``turn_tools``). ``day`` is ``YYYY-MM-DD``. Filled
once from the tool calls already stored: the shared thread's messages (each on
the UTC day of its ``ts``) and the other sessions' histories (on the day the
session was last updated). Removing the user removes their rows
(``ON DELETE CASCADE``).

Learned phrases (core/shortcuts.py) now count by outcome across wordings: each
outcome (tool + arguments, strings trimmed and empty values dropped) that the
user's phrases already reached three times in all gets its five most recently
updated phrases (with a reply) made active."""

import datetime
import json
import sqlite3
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Tuple

VERSION = 13
NAME = "tool_calls"


def _names(message: Any) -> Iterable[str]:
    """The tool names an assistant message called."""
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return ()
    found = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") if isinstance(call, dict) else None
        name = fn.get("name") if isinstance(fn, dict) else None
        if isinstance(name, str) and name:
            found.append(name)
    return found


def _load(text: Any) -> Any:
    try:
        return json.loads(text or "null")
    except (TypeError, ValueError):
        return None


def _plain(value: Any) -> Any:
    """Arguments as one outcome (as core/shortcuts.py normalize_args at the time)."""
    if isinstance(value, dict):
        out = {k: _plain(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, "", {}, [])}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value.strip() if isinstance(value, str) else value


def _activate_phrases(conn: sqlite3.Connection) -> None:
    groups: Dict[Tuple[str, str, str], List[Tuple[float, str, int]]] = defaultdict(list)
    for user, phrase_id, tool, args, streak, updated, reply in conn.execute(
            "SELECT user_id, id, tool, args, streak, updated_at, reply FROM shortcuts WHERE streak > 0"):
        loaded = _load(args)
        key = json.dumps(_plain(loaded if isinstance(loaded, dict) else {}), sort_keys=True, ensure_ascii=False)
        if reply:
            groups[(user, tool, key)].append((float(updated or 0), phrase_id, int(streak)))
    for rows in groups.values():
        if sum(streak for _, _, streak in rows) < 3:
            continue
        for updated, phrase_id, _ in sorted(rows, reverse=True)[:5]:
            conn.execute("UPDATE shortcuts SET active = 1, learned_at = COALESCE(learned_at, updated_at) WHERE id = ?",
                         (phrase_id,))


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE tool_calls_daily (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        day TEXT NOT NULL,
        tool TEXT NOT NULL,
        calls INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (user_id, day, tool)
    )""")
    counts: Counter[Tuple[str, str, str]] = Counter()
    for row in conn.execute("SELECT user_id, ts, message FROM thread_messages"):
        day = datetime.datetime.fromtimestamp(float(row[1]), datetime.timezone.utc).strftime("%Y-%m-%d")
        for name in _names(_load(row[2])):
            counts[(row[0], day, name)] += 1
    for row in conn.execute("SELECT user_id, history, updated_at FROM sessions"):
        day = str(row[2] or "")[:10]
        history = _load(row[1])
        if len(day) != 10 or not isinstance(history, list):
            continue
        for message in history:
            for name in _names(message):
                counts[(row[0], day, name)] += 1
    conn.executemany("INSERT INTO tool_calls_daily (user_id, day, tool, calls) VALUES (?, ?, ?, ?)",
                     [(user, day, tool, n) for (user, day, tool), n in counts.items()])
    _activate_phrases(conn)
