"""Which connected app wrote an entry's text (core/authorship.py; docs/connector.md, "Whose words"):
``entries.written_by_app``, the app's id ('' the user's), set when an app's work adds an entry or changes
its title, body or fields and cleared when the user does."""

import sqlite3

VERSION = 4
NAME = "written_by_app"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE entries ADD COLUMN written_by_app TEXT NOT NULL DEFAULT ''")
