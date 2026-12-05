"""Proposals to fill in a person: table ``person_proposals`` — a value Dana
read from the user's calls (a relation, a name, a notes line, a birthday, an
email) waiting for the user to accept, edit or dismiss it
(addons/people/proposals.py). One row per person, field and value: a
dismissed value is never proposed again and stays listed, restorable.
"""

import sqlite3

VERSION = 2
NAME = "proposals"

STATEMENTS = [
    """CREATE TABLE person_proposals (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        field TEXT NOT NULL,
        value TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        sources TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'pending',
        accepted_value TEXT,
        previous TEXT,
        created_at TEXT NOT NULL,
        resolved_at TEXT,
        UNIQUE (user_id, person_id, field, value)
    )""",
    """CREATE INDEX idx_person_proposals_user ON person_proposals(user_id, status)""",
    """CREATE INDEX idx_person_proposals_person ON person_proposals(person_id)""",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
