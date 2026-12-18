"""The net under "Whose words" (docs/connector.md, "The net"): ``connector_texts`` keeps, per user, pieces of
the free text connected apps wrote in their calls' arguments, so a prompt that holds one outside a frame is
found (``core/connector/written.py``). Kept when the app is removed (its words can outlive it in rows); pruned
after ``written.WINDOW_DAYS``.

Safe on a live database: a new table."""

import sqlite3

VERSION = 22
NAME = "connector_texts"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS connector_texts (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        app_id TEXT NOT NULL,
        at TEXT NOT NULL,
        piece TEXT NOT NULL,
        PRIMARY KEY (user_id, piece))""")
    conn.execute("CREATE INDEX IF NOT EXISTS connector_texts_at ON connector_texts (user_id, at)")
