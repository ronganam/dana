"""Noticing that a task is done (addons/tasks/evidence.py): ``tasks.done_by``
('' | 'dana': who marked it done) and ``tasks.done_why`` (Dana's few words;
both cleared when the task is reopened), and the table ``task_evidence``: what
arrived about a user's open task (a notification, their own message, a
payment, a call) with the model's ``about`` / ``done`` answers and what was
decided (``state``: linked | proposed | completed | not_yet | undone;
``before``: for a task Dana completed, its triggers, snooze count and last
change as JSON, so "Not done" reopens it exactly as it was).
"""

import sqlite3

VERSION = 3
NAME = "evidence"

STATEMENTS = [
    "ALTER TABLE tasks ADD COLUMN done_by TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN done_why TEXT NOT NULL DEFAULT ''",
    """CREATE TABLE task_evidence (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        task_id TEXT NOT NULL,
        at TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT '',
        ref_type TEXT NOT NULL DEFAULT '',
        ref_id TEXT NOT NULL DEFAULT '',
        summary TEXT NOT NULL DEFAULT '',
        about REAL NOT NULL DEFAULT 0,
        done REAL NOT NULL DEFAULT 0,
        why TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'linked',
        before TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX idx_task_evidence_user_task ON task_evidence(user_id, task_id)",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
