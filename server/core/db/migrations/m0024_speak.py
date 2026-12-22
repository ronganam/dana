"""Adds what Dana says unasked (core/speak.py, docs/speak.md): ``says``, one row per
thing (its kind and key, words, reason why, link, the kind's own ``data`` as JSON), what was
decided (``state`` ``said`` | ``held`` | ``quiet`` | ``dropped``, with ``reason``), the
``moment`` it waits for or was said at, the last moment it helps (``by_at``) and is true
(``until_at``), when it was said or shown (``said_at``), seen, and the user's ``answer``;
``say_kinds``, the level a user (or their answers) gave a kind, with why; and
``say_settings``, how many messages a day they want. Times are UTC ISO 8601 with
microseconds, so they compare as text."""

import sqlite3

VERSION = 24
NAME = "speak"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE says (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        key TEXT NOT NULL,
        title TEXT NOT NULL,
        text TEXT NOT NULL DEFAULT '',
        why TEXT NOT NULL DEFAULT '',
        link TEXT NOT NULL DEFAULT '',
        data TEXT NOT NULL DEFAULT '{}',
        state TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        moment TEXT NOT NULL DEFAULT '',
        by_at TEXT,
        until_at TEXT,
        created_at TEXT NOT NULL,
        said_at TEXT,
        seen_at TEXT,
        answer TEXT,
        answered_at TEXT
    )""")
    conn.execute("CREATE INDEX idx_says_key ON says(user_id, kind, key)")
    conn.execute("CREATE INDEX idx_says_state ON says(user_id, state, said_at)")
    conn.execute("""CREATE TABLE say_kinds (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        level TEXT NOT NULL,
        why TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL,
        PRIMARY KEY (user_id, kind)
    )""")
    conn.execute("""CREATE TABLE say_settings (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        per_day INTEGER NOT NULL
    )""")
