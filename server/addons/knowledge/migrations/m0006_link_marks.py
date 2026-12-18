"""An entry's link, tags, and what the media pipeline filled from the link (summary, transcript) are marked per
column too (``entries.app_text``; core/authorship.py; docs/connector.md, "Rows an app wrote"). A row an app has
words in (``written_by_app`` set) gives the app's mark to each of those columns that holds text, and its link
counts as chosen by nobody (``url_set_by`` empty), so it is never downloaded freely again (core/outbound.py):
which of the row's columns the app wrote before this is not known, so the safe side is taken. Safe on a live
database: no column added, one UPDATE of the rows an app wrote."""

import json
import sqlite3

VERSION = 6
NAME = "link_marks"
COLUMNS = ("tags", "url", "summary", "transcript")


def up(conn: sqlite3.Connection) -> None:
    rows = conn.execute("SELECT rowid, written_by_app, app_text, tags, url, summary, transcript FROM entries "
                        "WHERE written_by_app IS NOT NULL AND written_by_app != ''").fetchall()
    for row in rows:
        app = row[1]
        try:
            marks = json.loads(row[2]) if row[2] else {}
        except ValueError:
            marks = {}
        marks = marks if isinstance(marks, dict) else {}
        marks.update({c: app for c, v in zip(COLUMNS, row[3:]) if v not in (None, "", "[]")})
        conn.execute("UPDATE entries SET app_text = ?, url_set_by = CASE WHEN url IS NULL THEN url_set_by "
                     "ELSE NULL END WHERE rowid = ?", (json.dumps(marks, sort_keys=True) if marks else "", row[0]))
