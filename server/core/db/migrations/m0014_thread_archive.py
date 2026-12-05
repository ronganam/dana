"""Adds the shared thread's archive (core/thread_archive.py): messages the
thread prunes move to ``thread_archive`` (the message's own ``seq``, ``ts``,
``device`` and JSON, plus ``text``: its user / assistant words, '' for tool
results), grouped into ``thread_conversations`` (a gap of
``THREAD_ARCHIVE_GAP_HOURS`` starts a new one). A conversation's ``summary``
covers its messages up to ``summary_seq`` (0: none yet); ``summary_tries``
counts failed attempts. ``thread_archive_fts`` and ``thread_conversations_fts``
index the words (rowid = the message's seq / the conversation's id), kept in
step by triggers. Times are epoch seconds like ``thread_messages.ts``.
Removing the user removes their rows (``ON DELETE CASCADE``)."""

import sqlite3

VERSION = 14
NAME = "thread_archive"

STATEMENTS = [
    """CREATE TABLE thread_conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        thread_id TEXT NOT NULL,
        started_at REAL NOT NULL,
        ended_at REAL NOT NULL,
        first_seq INTEGER NOT NULL,
        last_seq INTEGER NOT NULL,
        messages INTEGER NOT NULL DEFAULT 0,
        devices TEXT NOT NULL DEFAULT '',
        summary TEXT NOT NULL DEFAULT '',
        summary_seq INTEGER NOT NULL DEFAULT 0,
        summary_tries INTEGER NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX thread_conversations_user ON thread_conversations(user_id, ended_at)",
    """CREATE TABLE thread_archive (
        seq INTEGER PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        thread_id TEXT NOT NULL,
        conversation_id INTEGER NOT NULL REFERENCES thread_conversations(id) ON DELETE CASCADE,
        ts REAL NOT NULL,
        device TEXT NOT NULL DEFAULT '',
        message TEXT NOT NULL,
        text TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX thread_archive_conversation ON thread_archive(conversation_id, seq)",
    "CREATE INDEX thread_archive_user ON thread_archive(user_id, ts)",
    "CREATE VIRTUAL TABLE thread_archive_fts USING fts5(text, tokenize='unicode61')",
    """CREATE TRIGGER thread_archive_ai AFTER INSERT ON thread_archive WHEN new.text != '' BEGIN
        INSERT INTO thread_archive_fts(rowid, text) VALUES (new.seq, new.text);
    END""",
    """CREATE TRIGGER thread_archive_ad AFTER DELETE ON thread_archive BEGIN
        DELETE FROM thread_archive_fts WHERE rowid = old.seq;
    END""",
    "CREATE VIRTUAL TABLE thread_conversations_fts USING fts5(summary, tokenize='unicode61')",
    """CREATE TRIGGER thread_conversations_au AFTER UPDATE OF summary ON thread_conversations BEGIN
        DELETE FROM thread_conversations_fts WHERE rowid = old.id;
        INSERT INTO thread_conversations_fts(rowid, summary) SELECT new.id, new.summary WHERE new.summary != '';
    END""",
    """CREATE TRIGGER thread_conversations_ad AFTER DELETE ON thread_conversations BEGIN
        DELETE FROM thread_conversations_fts WHERE rowid = old.id;
    END""",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
