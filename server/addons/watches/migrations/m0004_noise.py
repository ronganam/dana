"""Noisy watches (addons/watches/noise.py): ``watches.checks`` (the model checks
asked for the watch, counted from its trace so far), ``checks_day`` /
``checks_today`` (today's, for backing off) and ``noise`` (JSON: ``auto``, the
user's choice to narrow it when noisy, and ``narrowed``: the words and sources
it was narrowed to)."""

import sqlite3

VERSION = 4
NAME = "noise"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE watches ADD COLUMN checks INTEGER NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE watches ADD COLUMN checks_day TEXT")
    conn.execute("ALTER TABLE watches ADD COLUMN checks_today INTEGER NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE watches ADD COLUMN noise TEXT NOT NULL DEFAULT '{}'")
    conn.execute("UPDATE watches SET checks = (SELECT COUNT(*) FROM watch_trace t WHERE t.watch_id = watches.id "
                 "AND t.user_id = watches.user_id AND t.outcome IN ('semantic_yes', 'semantic_no', 'semantic_failed'))")
