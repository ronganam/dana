"""The style addon's tables (docs/style.md, "What is kept"): ``style_sources`` (each source the user ever
switched, on or off, with its label, when it was last read, how many messages and what went wrong),
``style_skips`` (chats left out of a source), ``style_measures`` (what code counted, per register and
language), ``style_cards`` (how they write, in words, per register and language: the text, their own words,
which sources it came from, whether the user edited it and the newer version waiting beside an edited one),
``style_examples`` (masked examples; a removed one keeps only its hash, so it is not picked again; ``chat``
is a hash of the chat it came from), ``style_drafts`` (what Dana wrote as the user and what was sent
instead: the texts for 60 days, the hashes longer, so her own words are never learned as theirs) and
``style_samples`` (texts the user pasted). No message read from a source is kept. A user's rows go with
the user. Turns the addon on for every user who has ``about`` (default add-ons otherwise reach only new
users); it reads nothing until a source is turned on."""

import sqlite3

VERSION = 1
NAME = "style"

STATEMENTS = [
    """CREATE TABLE style_sources (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        key TEXT NOT NULL,
        label TEXT NOT NULL DEFAULT '',
        active INTEGER NOT NULL DEFAULT 0,
        read_at TEXT,
        read_count INTEGER NOT NULL DEFAULT 0,
        error TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL,
        PRIMARY KEY (user_id, key)
    )""",
    """CREATE TABLE style_skips (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        to_key TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        PRIMARY KEY (user_id, source, to_key)
    )""",
    """CREATE TABLE style_measures (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        register TEXT NOT NULL,
        language TEXT NOT NULL,
        data TEXT NOT NULL,
        sources TEXT NOT NULL DEFAULT '[]',
        updated_at TEXT NOT NULL,
        PRIMARY KEY (user_id, register, language)
    )""",
    """CREATE TABLE style_cards (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        register TEXT NOT NULL,
        language TEXT NOT NULL,
        text TEXT NOT NULL,
        words TEXT NOT NULL DEFAULT '[]',
        sources TEXT NOT NULL DEFAULT '[]',
        count INTEGER NOT NULL DEFAULT 0,
        edited INTEGER NOT NULL DEFAULT 0,
        next_text TEXT NOT NULL DEFAULT '',
        next_sources TEXT NOT NULL DEFAULT '[]',
        learned_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (user_id, register, language)
    )""",
    """CREATE TABLE style_examples (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        register TEXT NOT NULL,
        language TEXT NOT NULL,
        source TEXT NOT NULL,
        chat TEXT NOT NULL DEFAULT '',
        hash TEXT NOT NULL,
        text TEXT NOT NULL,
        removed INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        UNIQUE (user_id, hash)
    )""",
    """CREATE TABLE style_drafts (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        channel TEXT NOT NULL,
        register TEXT NOT NULL,
        language TEXT NOT NULL,
        options TEXT NOT NULL DEFAULT '[]',
        hashes TEXT NOT NULL DEFAULT '[]',
        sent TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        sent_at TEXT
    )""",
    """CREATE TABLE style_samples (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        register TEXT NOT NULL,
        text TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX idx_style_drafts_user ON style_drafts(user_id, created_at)",
    "CREATE INDEX idx_style_samples_user ON style_samples(user_id, id)",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
    conn.execute("INSERT OR IGNORE INTO connections (user_id, addon, credentials, settings, account, created_at, "
                 "updated_at) SELECT user_id, 'style', NULL, '{}', NULL, strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now'), "
                 "strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now') FROM connections WHERE addon = 'about'")
