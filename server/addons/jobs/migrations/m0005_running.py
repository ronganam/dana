"""``jobs.running_since``: when the job's own run now going started (UTC ISO; empty: none). One still set when the
server starts was cut off, and the job looks again (docs/jobs.md, "Waking")."""

import sqlite3

VERSION = 5
NAME = "running"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE jobs ADD COLUMN running_since TEXT")
