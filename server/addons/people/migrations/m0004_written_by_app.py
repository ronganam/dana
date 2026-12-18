"""Which connected app wrote a person's words (core/authorship.py; docs/connector.md, "Whose words"):
``people.written_by_app``, the app's id ('' the user's), set when an app's work changes the person's name,
relation or notes and cleared when the user does."""

import sqlite3

VERSION = 4
NAME = "written_by_app"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE people ADD COLUMN written_by_app TEXT NOT NULL DEFAULT ''")
