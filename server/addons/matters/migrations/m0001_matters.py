"""The matters add-on's tables (docs/matters.md, "What is kept"): ``matters`` (each thing followed: its validated
fields and one short quote, its state and what proved it finished), ``matter_sources`` (the messages it came from:
where, who, and where an answer goes), ``matter_queue`` (messages waiting to be read; their words go once they
are), ``matter_calls`` (how many times a model was asked each day), ``matter_flags`` (what did not add up, and what the
user said of it) and ``matter_ignored`` ("Not a matter": a sender's records of a type). A user's rows go with the user.
Turns the add-on on for every user who has ``about`` (default add-ons otherwise reach only new users)."""

import sqlite3

VERSION = 1
NAME = "matters"

STATEMENTS = [
    """CREATE TABLE matters (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        type TEXT NOT NULL,
        party TEXT NOT NULL,
        what TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'open',
        starts_at TEXT,
        ends_at TEXT,
        due_at TEXT,
        cancel_by TEXT,
        was_at TEXT,
        amount INTEGER,
        currency TEXT NOT NULL DEFAULT '',
        reference TEXT NOT NULL DEFAULT '',
        evidence TEXT NOT NULL DEFAULT '',
        first_at TEXT NOT NULL,
        told_at TEXT NOT NULL,
        closed_at TEXT,
        proof_key TEXT NOT NULL DEFAULT '',
        proof TEXT NOT NULL DEFAULT '',
        refused TEXT NOT NULL DEFAULT '[]',
        wrote_at TEXT,
        wrote_hash TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE matter_sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        ref TEXT NOT NULL,
        sender TEXT NOT NULL DEFAULT '',
        sender_key TEXT NOT NULL DEFAULT '',
        to_key TEXT NOT NULL DEFAULT '',
        reply_to TEXT NOT NULL DEFAULT '',
        at TEXT NOT NULL,
        UNIQUE (matter_id, source, ref)
    )""",
    """CREATE TABLE matter_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        ref TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}',
        print TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'waiting',
        reason TEXT NOT NULL DEFAULT '',
        tries INTEGER NOT NULL DEFAULT 0,
        next_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        read_at TEXT,
        UNIQUE (user_id, source, ref)
    )""",
    """CREATE TABLE matter_calls (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        day TEXT NOT NULL,
        count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (user_id, day)
    )""",
    """CREATE TABLE matter_flags (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        matter_id TEXT NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
        key TEXT NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        text TEXT NOT NULL DEFAULT '',
        by_at TEXT,
        until_at TEXT,
        fix TEXT NOT NULL DEFAULT '',
        write INTEGER NOT NULL DEFAULT 0,
        state TEXT NOT NULL DEFAULT 'current',
        found_at TEXT NOT NULL,
        UNIQUE (user_id, key)
    )""",
    """CREATE TABLE matter_ignored (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        sender_key TEXT NOT NULL,
        type TEXT NOT NULL,
        sender TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        PRIMARY KEY (user_id, sender_key, type)
    )""",
    "CREATE INDEX idx_matters_user ON matters(user_id, state)",
    "CREATE INDEX idx_matter_sources_matter ON matter_sources(user_id, matter_id)",
    "CREATE INDEX idx_matter_queue_waiting ON matter_queue(user_id, state, next_at)",
    "CREATE INDEX idx_matter_flags_matter ON matter_flags(user_id, matter_id)",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
    conn.execute("INSERT OR IGNORE INTO connections (user_id, addon, credentials, settings, account, created_at, "
                 "updated_at) SELECT user_id, 'matters', NULL, '{}', NULL, strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now'), "
                 "strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now') FROM connections WHERE addon = 'about'")
