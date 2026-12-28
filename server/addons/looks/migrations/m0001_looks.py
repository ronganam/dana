"""The looks add-on's tables (docs/looks.md, "What is kept"): ``looks`` (each time Dana went over everything: when, what it
read, what came of it), ``ideas`` (what she suggests: the reasons, the prepared steps, what the user did with it),
``look_rules`` (what the user said about them, in their words), ``look_settings`` (when, and how many) and ``look_chats``
(conversations going on, read once they go quiet). A user's rows go with the user.
Turns the add-on on for every user who has ``about`` (default add-ons otherwise reach only new users)."""

import sqlite3

VERSION = 1
NAME = "looks"

USER = "user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE"
STATEMENTS = [
    f"""CREATE TABLE looks (
        id TEXT PRIMARY KEY,
        {USER},
        kind TEXT NOT NULL,
        since TEXT NOT NULL,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        state TEXT NOT NULL DEFAULT 'running',
        about TEXT NOT NULL DEFAULT '',
        reads TEXT NOT NULL DEFAULT '[]',
        held TEXT NOT NULL DEFAULT '[]',
        note TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX idx_looks_user ON looks(user_id, started_at)",
    f"""CREATE TABLE ideas (
        id TEXT PRIMARY KEY,
        {USER},
        look_id TEXT NOT NULL REFERENCES looks(id) ON DELETE CASCADE,
        key TEXT NOT NULL,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        why TEXT NOT NULL,
        sources TEXT NOT NULL DEFAULT '[]',
        page TEXT NOT NULL DEFAULT '',
        steps TEXT NOT NULL DEFAULT '[]',
        by_at TEXT,
        until_at TEXT,
        state TEXT NOT NULL DEFAULT 'open',
        state_at TEXT NOT NULL,
        later_at TEXT,
        reason TEXT NOT NULL DEFAULT '',
        result TEXT NOT NULL DEFAULT '',
        seen_at TEXT,
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX idx_ideas_user ON ideas(user_id, state, created_at)",
    f"""CREATE TABLE look_rules (
        id TEXT PRIMARY KEY,
        {USER},
        text TEXT NOT NULL,
        idea_id TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE look_settings (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        data TEXT NOT NULL DEFAULT '{}'
    )""",
    f"""CREATE TABLE look_chats (
        {USER},
        source TEXT NOT NULL,
        chat_id TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        count INTEGER NOT NULL DEFAULT 0,
        mine INTEGER NOT NULL DEFAULT 0,
        first_at TEXT NOT NULL,
        last_at TEXT NOT NULL,
        PRIMARY KEY (user_id, source, chat_id)
    )""",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
    conn.execute("INSERT OR IGNORE INTO connections (user_id, addon, credentials, settings, account, created_at, "
                 "updated_at) SELECT user_id, 'looks', NULL, '{}', NULL, strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now'), "
                 "strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now') FROM connections WHERE addon = 'about'")
