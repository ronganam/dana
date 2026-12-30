"""Adds ``ha_left_on`` (addons/homeassistant/left_on.py): each time a user left home and everybody was out, what was
still on then (``entities``: a JSON list of ``{id, name}``, less what went off since) and how it ended (``state``:
``open``; ``off``, ``kept``, ``back``, ``over``; ``none``: nothing was on). Removing the user removes their rows."""

import sqlite3

VERSION = 3
NAME = "left_on"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE ha_left_on (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        left_at TEXT NOT NULL,
        entities TEXT NOT NULL DEFAULT '[]',
        state TEXT NOT NULL DEFAULT 'open',
        created_at TEXT NOT NULL,
        UNIQUE (user_id, left_at)
    )""")
