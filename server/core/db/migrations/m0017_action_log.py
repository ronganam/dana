"""Adds ``action_log``: what Dana did on its own and every approval, per user
(core/action_log.py). One row per write tool run outside a chat turn (``kind``
``action``: outcome ``done`` / ``failed``) or per approval (``kind``
``approval``: outcome ``asked`` until answered, then ``approved`` / ``denied`` /
``no_answer``, with ``answered_at`` and the ``surface`` it was answered on).
``title`` / ``detail`` describe it in words (core/approval_text.py), ``why_*``
is what made Dana do it (a watch, a job, an event, a live activity, a learned
phrase, a chat, a coding agent), ``result`` the start of what came back,
``undo`` the JSON list of undo ids registered with it (core/undo.py; shown
while still valid). Times are UTC ISO 8601 with microseconds, so they compare
as text. Old rows are deleted after the retention (``action_log_days``).
Removing the user removes their rows (``ON DELETE CASCADE``)."""

import sqlite3

VERSION = 17
NAME = "action_log"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE action_log (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        tool TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        why_kind TEXT NOT NULL,
        why_ref TEXT NOT NULL DEFAULT '',
        why_label TEXT NOT NULL DEFAULT '',
        outcome TEXT NOT NULL,
        result TEXT NOT NULL DEFAULT '',
        surface TEXT NOT NULL DEFAULT '',
        answered_at TEXT,
        undo TEXT NOT NULL DEFAULT '[]'
    )""")
    conn.execute("CREATE INDEX action_log_user_at ON action_log(user_id, at DESC, id DESC)")
    conn.execute("CREATE INDEX action_log_at ON action_log(at)")
