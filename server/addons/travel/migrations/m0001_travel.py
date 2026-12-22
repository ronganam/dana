"""Leave on time's tables (docs/travel.md, "What is kept"): ``travel_events`` (what Dana worked out for an event ahead,
when she looks again, and what she said), ``travel_places`` (what Google knows an address as: its place id and which of
the user's own places it lies in; never the address, only its hash) and ``travel_calls`` (questions to Google each day).
A user's rows go with the user."""

import sqlite3

VERSION = 1
NAME = "travel"

STATEMENTS = [
    """CREATE TABLE travel_events (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        event TEXT NOT NULL,
        start_at TEXT NOT NULL,
        place TEXT NOT NULL,
        trip TEXT NOT NULL DEFAULT '',
        minutes INTEGER,
        source TEXT NOT NULL DEFAULT '',
        why TEXT NOT NULL DEFAULT '',
        looked_at TEXT,
        next_at TEXT,
        said INTEGER NOT NULL DEFAULT 0,
        said_leave_at TEXT,
        PRIMARY KEY (user_id, event)
    )""",
    """CREATE TABLE travel_places (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        address TEXT NOT NULL,
        place_id TEXT NOT NULL DEFAULT '',
        zone_id TEXT NOT NULL DEFAULT '',
        looked_at TEXT NOT NULL,
        PRIMARY KEY (user_id, address)
    )""",
    """CREATE TABLE travel_calls (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        day TEXT NOT NULL,
        count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (user_id, day)
    )""",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
