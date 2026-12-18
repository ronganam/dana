"""Which connected app wrote a task's text (core/authorship.py; docs/connector.md, "Whose words"):
``tasks.written_by_app``, the app's id ('' the user's), set when an app's work writes the title or
description and cleared when the user changes them."""

import sqlite3

VERSION = 4
NAME = "written_by_app"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE tasks ADD COLUMN written_by_app TEXT NOT NULL DEFAULT ''")
