"""The browser addon's tables: ``browser_profiles`` (each user's named persistent
profiles; the folder is ``<data dir>/browser/profiles/<user id>/<id>``) and
``browser_tasks`` (each browsing task: its request, status, ask mode, the steps,
what it waits on and the result)."""

import sqlite3

VERSION = 1
NAME = "browser"

STATEMENTS = [
    """CREATE TABLE browser_profiles (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        last_used_at TEXT
    )""",
    "CREATE UNIQUE INDEX idx_browser_profiles_name ON browser_profiles(user_id, name COLLATE NOCASE)",
    """CREATE TABLE browser_tasks (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        session_id TEXT NOT NULL,
        profile_id TEXT,
        text TEXT NOT NULL,
        status TEXT NOT NULL,
        ask TEXT NOT NULL,
        steps TEXT NOT NULL DEFAULT '[]',
        pending TEXT,
        result TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX idx_browser_tasks_user ON browser_tasks(user_id, updated_at)",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
