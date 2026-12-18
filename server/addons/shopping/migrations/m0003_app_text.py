"""Which connected app wrote each of an item's name, quantity and note (core/authorship.py; docs/connector.md, "Whose words"):
``shopping_items.app_text``, a JSON object ``{column: app id}`` of the columns an app wrote ('' when none). A row an
app wrote before this (``written_by_app`` set) keeps the app's mark on each of those columns that holds text;
``written_by_app`` stays the id of an app that still has words in the row. Safe on a live database: one added
column with a default, and one UPDATE of the rows an app wrote."""

import json
import sqlite3

VERSION = 3
NAME = "app_text"
COLUMNS = ('name', 'quantity', 'note')


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE shopping_items ADD COLUMN app_text TEXT NOT NULL DEFAULT ''")
    rows = conn.execute("SELECT rowid, written_by_app, name, quantity, note FROM shopping_items "
                        "WHERE written_by_app IS NOT NULL AND written_by_app != ''").fetchall()
    for row in rows:
        app = row[1]
        marks = {c: app for c, v in zip(COLUMNS, row[2:]) if v not in (None, "", "[]")}
        conn.execute("UPDATE shopping_items SET app_text = ?, written_by_app = ? WHERE rowid = ?",
                     (json.dumps(marks, sort_keys=True) if marks else "", app if marks else "", row[0]))
