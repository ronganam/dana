"""Which connected app wrote an item's text (core/authorship.py; docs/connector.md, "Whose words"):
``shopping_items.written_by_app``, the app's id ('' the user's), set when an app's work adds an item or
changes its name or note and cleared when a person does."""

import sqlite3

VERSION = 2
NAME = "written_by_app"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE shopping_items ADD COLUMN written_by_app TEXT NOT NULL DEFAULT ''")
