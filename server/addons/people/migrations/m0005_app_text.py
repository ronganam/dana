"""Which connected app wrote each of a person's name, aliases, relation and notes (core/authorship.py; docs/connector.md, "Whose words"):
``people.app_text``, a JSON object ``{column: app id}`` of the columns an app wrote ('' when none). A row an
app wrote before this (``written_by_app`` set) keeps the app's mark on each of those columns that holds text;
``written_by_app`` stays the id of an app that still has words in the row. Safe on a live database: one added
column with a default, and one UPDATE of the rows an app wrote."""

import json
import sqlite3

VERSION = 5
NAME = "app_text"
COLUMNS = ('name', 'aliases', 'relation', 'notes')


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE people ADD COLUMN app_text TEXT NOT NULL DEFAULT ''")
    rows = conn.execute("SELECT rowid, written_by_app, name, aliases, relation, notes FROM people "
                        "WHERE written_by_app IS NOT NULL AND written_by_app != ''").fetchall()
    for row in rows:
        app = row[1]
        marks = {c: app for c, v in zip(COLUMNS, row[2:]) if v not in (None, "", "[]")}
        conn.execute("UPDATE people SET app_text = ?, written_by_app = ? WHERE rowid = ?",
                     (json.dumps(marks, sort_keys=True) if marks else "", app if marks else "", row[0]))
