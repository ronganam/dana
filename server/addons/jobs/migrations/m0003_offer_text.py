"""``job_offers.task_text``: a hash of the task's title and notes as Dana read them when she offered, so a yes counts
only while the task still says that (docs/jobs.md, "I can take this one"). An offer made before this has none and is
taken back."""

import sqlite3

VERSION = 3
NAME = "offer_text"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE job_offers ADD COLUMN task_text TEXT NOT NULL DEFAULT ''")
