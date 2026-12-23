"""What others say of a matter and Dana does not take by herself (``matters.claims``: docs/matters.md, "What a message only
says"), which of its messages came from the sender it began with (``matter_sources.own``), and every text that went to
the business in the last half hour (``matters.wrote``: ``[[hash, time], …]``) in place of the latest one's hash."""

import sqlite3

VERSION = 2
NAME = "claims"

STATEMENTS = [
    "ALTER TABLE matters ADD COLUMN claims TEXT NOT NULL DEFAULT '[]'",
    "ALTER TABLE matters ADD COLUMN wrote TEXT NOT NULL DEFAULT '[]'",
    "ALTER TABLE matters DROP COLUMN wrote_hash",
    "ALTER TABLE matter_sources ADD COLUMN own INTEGER NOT NULL DEFAULT 0",
    """UPDATE matter_sources SET own = 1 WHERE (source, sender_key) = (
        SELECT f.source, f.sender_key FROM matter_sources f WHERE f.matter_id = matter_sources.matter_id ORDER BY f.id LIMIT 1)""",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
