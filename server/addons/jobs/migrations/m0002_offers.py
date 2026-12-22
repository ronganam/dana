"""Adds Dana's offers to take one of the user's tasks (docs/jobs.md, "I can take this one"):
``job_offers``, one row per task she offered (what she would do first, what she needs, ``state`` ``open`` |
``accepted`` (``job_id``: the job it became) | ``declined`` | ``lapsed``), and ``job_offer_pause``, how many
offers in a row the user said no to and until when she stops offering. A user's rows go with the user; a
deleted job leaves its offer without one."""

import sqlite3

VERSION = 2
NAME = "offers"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE job_offers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        task_id TEXT NOT NULL,
        title TEXT NOT NULL,
        first_step TEXT NOT NULL,
        needs TEXT NOT NULL DEFAULT '',
        confidence REAL NOT NULL DEFAULT 0,
        state TEXT NOT NULL DEFAULT 'open',
        job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
        created_at TEXT NOT NULL,
        answered_at TEXT,
        UNIQUE (user_id, task_id)
    )""")
    conn.execute("""CREATE TABLE job_offer_pause (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        noes INTEGER NOT NULL DEFAULT 0,
        until TEXT
    )""")
