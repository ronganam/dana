"""Adds ``signal_history``: each user's place, car and sleep transitions
(core/signals.py, docs/signals.md "History"): the signal (``location``, ``car``,
``sleep``), the transition (arrive / leave, enter / leave, asleep / awake), the
zone's name for a place, when (UTC ISO 8601, compares as text), the source and
whether it arrived late. Zone names and times only, never coordinates; pruned
after ``SIGNAL_HISTORY_DAYS`` (90). Adds ``review_snoozes``: weekly-review items
the user put off until a date (core/weekly_review.py). Adds ``briefing_settings``
(the evening edition's time, '' = off) and rebuilds ``briefings`` with an
``edition`` (``morning`` | ``evening``) in its key; the existing rows are the
morning's."""

import sqlite3

VERSION = 16
NAME = "signal_history"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE signal_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        signal TEXT NOT NULL,
        action TEXT NOT NULL,
        zone TEXT NOT NULL DEFAULT '',
        at TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT '',
        late INTEGER NOT NULL DEFAULT 0
    )""")
    conn.execute("CREATE INDEX idx_signal_history ON signal_history(user_id, signal, at)")
    conn.execute("""CREATE TABLE review_snoozes (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        item_type TEXT NOT NULL,
        ref TEXT NOT NULL,
        until TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (user_id, item_type, ref)
    )""")
    conn.execute("""CREATE TABLE briefing_settings (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        evening TEXT NOT NULL DEFAULT ''
    )""")
    conn.execute("""CREATE TABLE briefings_new (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        date TEXT NOT NULL,
        edition TEXT NOT NULL DEFAULT 'morning',
        headline TEXT NOT NULL,
        points TEXT NOT NULL DEFAULT '[]',
        data TEXT NOT NULL DEFAULT '{}',
        trigger TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        delivered_at TEXT,
        PRIMARY KEY (user_id, date, edition)
    )""")
    conn.execute("INSERT INTO briefings_new (user_id, date, edition, headline, points, data, trigger, created_at, "
                 "delivered_at) SELECT user_id, date, 'morning', headline, points, data, trigger, created_at, "
                 "delivered_at FROM briefings")
    conn.execute("DROP TABLE briefings")
    conn.execute("ALTER TABLE briefings_new RENAME TO briefings")
