"""Adds the calls a user lets one of their own watches make without asking (core/standing.py,
docs/watches.md "Without asking"): ``standing``, one row per watch (``source`` / ``source_id``)
and exact call (``tool``, ``args`` as sorted JSON), with how many times in a row the user
approved it (``streak``) and its ``status``: ``counting`` | ``offered`` | ``on`` | ``off`` (the
user said no: not offered again). Times are UTC ISO 8601."""

import sqlite3

VERSION = 25
NAME = "standing"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE standing (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        source_id TEXT NOT NULL,
        tool TEXT NOT NULL,
        args TEXT NOT NULL,
        streak INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'counting',
        updated_at TEXT NOT NULL,
        UNIQUE (user_id, source, source_id, tool, args)
    )""")
