"""Proposals Dana set aside itself: column ``person_proposals.set_aside`` — why a
proposal was dismissed without the user (``duplicate:<kept id>``, ``limit``,
``stale``, ``filled``, ``thin``), ``restored`` once the user brought one back (never set
aside again), NULL for the user's own choices (addons/people/proposals.py, ``tidy``).
"""

import sqlite3

VERSION = 3
NAME = "proposal_set_aside"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE person_proposals ADD COLUMN set_aside TEXT")
