"""Answers kept on the home screen (core/kept.py, docs/kept.md). ``kept_answers``: one row per question, its ``state``
(``working`` | ``ready`` | ``failed``), ``plan`` (JSON: the reading tool calls that answer it and the blocks that draw
them, and the local ``day`` it was made for), ``blocks`` (JSON: what was drawn last) with ``at``, the time of its data;
``error``: why it failed, or why it could not be brought up to date; ``tried_on``: the last local day the model was asked
to make the plan again."""

import sqlite3

VERSION = 28
NAME = "kept"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE kept_answers (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        ask TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL,
        error TEXT NOT NULL DEFAULT '',
        plan TEXT NOT NULL DEFAULT '{}',
        blocks TEXT NOT NULL DEFAULT '[]',
        at TEXT,
        tried_on TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )""")
    conn.execute("CREATE INDEX idx_kept_answers_user ON kept_answers(user_id, created_at)")
