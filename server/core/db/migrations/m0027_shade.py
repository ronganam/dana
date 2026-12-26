"""What Dana tells a user, in lanes (core/shade.py, docs/shade.md). ``shade_notes``: one row per thing told, ``lane``
``need`` (it asks for the user) or ``know`` (good to know); the same ``tag`` told again takes the row's place while it is
open; ``seen_at``: they saw it, ``settled_at``: it is over. ``shade_kinds``: every kind that ever reached the user, with
the lane it starts in and the one they chose (NULL: none chosen)."""

import sqlite3

VERSION = 27
NAME = "shade"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE shade_notes (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        lane TEXT NOT NULL,
        tag TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        text TEXT NOT NULL DEFAULT '',
        link TEXT NOT NULL DEFAULT '',
        about TEXT NOT NULL DEFAULT '',
        rev INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        until_at TEXT NOT NULL,
        seen_at TEXT,
        settled_at TEXT
    )""")
    conn.execute("CREATE INDEX idx_shade_notes_user ON shade_notes(user_id, created_at)")
    conn.execute("""CREATE TABLE shade_kinds (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        label TEXT NOT NULL,
        lane TEXT NOT NULL,
        choice TEXT,
        last_at TEXT NOT NULL,
        PRIMARY KEY (user_id, kind)
    )""")
