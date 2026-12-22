"""``watches.say_kind``: a watch whose notify goes through the one place that decides what Dana says unasked
(core/speak.py, docs/speak.md), as that kind; NULL for every watch the user asked for. Only the server sets it.

The default money watches made before this (``money_default_watches`` names them, one kind each) get theirs, except
one whose action the user already changed or that another app made: those are the user's own."""

import json
import sqlite3

VERSION = 8
NAME = "say_kind"

# What a default money watch did when it was made; one that does anything else now was changed.
DEFAULT_ACTION = {"type": "notify", "text": "{text}", "urgency": "now"}


def _untouched(spec: str) -> bool:
    try:
        sp = json.loads(spec or "{}")
        acts = sp.get("on_match") or []
        return (len(acts) == 1 and not sp.get("on_deadline")
                and {k: acts[0].get(k) for k in DEFAULT_ACTION} == DEFAULT_ACTION)
    except (ValueError, AttributeError):
        return False


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE watches ADD COLUMN say_kind TEXT")
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'money_default_watches'").fetchone():
        return
    rows = conn.execute("SELECT w.id, w.spec, d.kind FROM money_default_watches d "
                        "JOIN watches w ON w.id = d.watch_id AND w.user_id = d.user_id WHERE w.app_id IS NULL").fetchall()
    for watch_id, spec, kind in rows:
        if _untouched(spec):
            conn.execute("UPDATE watches SET say_kind = ? WHERE id = ?", (f"money.{kind}", watch_id))
