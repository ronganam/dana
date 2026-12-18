"""A connected app's words, kept where Dana can find them (docs/connector.md, "The net"; docs/writing-an-addon.md,
"Text a connected app writes"):

- ``connector_texts``: per user, pieces of the free text connected apps wrote in their calls' arguments, so a
  prompt that holds one outside a frame is found (``core/connector/written.py``). Kept when the app is removed
  (its words can outlive it in rows); pruned after ``written.WINDOW_DAYS``.
- ``addon_text_marks``: per user, which connected app wrote each text column of a row of an add-on's table (a
  ``UserTable`` over a table a tool declared in ``Connector(stores=)``), and the text it wrote
  (``core/addons/marks.py``).

Safe on a live database: two new tables."""

import sqlite3

VERSION = 22
NAME = "app_words"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS connector_texts (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        app_id TEXT NOT NULL,
        at TEXT NOT NULL,
        piece TEXT NOT NULL,
        PRIMARY KEY (user_id, piece))""")
    conn.execute("CREATE INDEX IF NOT EXISTS connector_texts_at ON connector_texts (user_id, at)")
    conn.execute("""CREATE TABLE IF NOT EXISTS addon_text_marks (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        tbl TEXT NOT NULL,
        row_id TEXT NOT NULL,
        col TEXT NOT NULL,
        app_id TEXT NOT NULL,
        value TEXT NOT NULL DEFAULT '',
        at TEXT NOT NULL,
        PRIMARY KEY (user_id, tbl, row_id, col))""")
