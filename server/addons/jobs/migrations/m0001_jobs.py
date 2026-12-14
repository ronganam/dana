"""The jobs addon's tables (docs/jobs.md, "What a job holds"): ``jobs`` (one row per job: its card —
title, goal, state, status, who it waits on and what it asks, the next step, when Dana looks again, the
due date and the outcome — its session ``job-<id>``, the wakes queued while it was busy, today's
background run count, when it started needing the user and the one nudge, plus ``held_until`` (past a
run cap, background wakes wait until then), ``capped_day`` (the day the cap note was written) and
``due_woken`` (the due date the day-before wake was given for)); ``job_steps`` (the job's own log:
notes, replies, what the user said, what woke it, its own changes) and ``job_waits`` (what it waits for,
each a watch the job owns). A user's jobs go with the user. Turns jobs on for every user who already has
watches (default add-ons otherwise reach only new users)."""

import sqlite3

VERSION = 1
NAME = "jobs"

STATEMENTS = [
    """CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        goal TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'active',
        waiting_on TEXT NOT NULL DEFAULT '',
        ask TEXT NOT NULL DEFAULT '',
        next_text TEXT NOT NULL DEFAULT '',
        next_when TEXT,
        check_at TEXT,
        check_why TEXT NOT NULL DEFAULT '',
        due TEXT,
        outcome TEXT NOT NULL DEFAULT '',
        session_id TEXT NOT NULL DEFAULT '',
        wakes_json TEXT NOT NULL DEFAULT '[]',
        runs_day TEXT,
        runs_count INTEGER NOT NULL DEFAULT 0,
        held_until TEXT,
        capped_day TEXT,
        due_woken TEXT,
        needs_since TEXT,
        nudged_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        closed_at TEXT
    )""",
    """CREATE TABLE job_steps (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        text TEXT NOT NULL DEFAULT '',
        run_id TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE job_waits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        watch_id TEXT NOT NULL DEFAULT '',
        condition TEXT NOT NULL,
        until TEXT,
        status TEXT NOT NULL DEFAULT 'waiting',
        created_at TEXT NOT NULL,
        closed_at TEXT
    )""",
    "CREATE INDEX idx_jobs_user_status ON jobs(user_id, status)",
    "CREATE INDEX idx_job_steps_job ON job_steps(user_id, job_id, at)",
    "CREATE INDEX idx_job_waits_job ON job_waits(user_id, job_id, status)",
    "CREATE INDEX idx_job_waits_watch ON job_waits(user_id, watch_id)",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
    # Jobs is on by default, but default add-ons reach only new users: turn it on once, here, for every user
    # who already has watches (what jobs is built on), so an existing household gets it with the upgrade.
    conn.execute("INSERT OR IGNORE INTO connections (user_id, addon, credentials, settings, account, created_at, "
                 "updated_at) SELECT user_id, 'jobs', NULL, '{}', NULL, strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now'), "
                 "strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now') FROM connections WHERE addon = 'watches'")
