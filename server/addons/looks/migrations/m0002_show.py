"""``ideas.show``: how much of the user's attention an idea took when it came (docs/looks.md, "How loud"): ``quiet`` (only in
the list), ``normal`` (a notification) or ``full`` (it lit the screen)."""

import sqlite3

VERSION = 2
NAME = "show"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE ideas ADD COLUMN show TEXT NOT NULL DEFAULT 'normal'")
