"""Quieter notifications: summaries remember the rows they were written from
(``notification_summaries.covered``), a notification can carry a voice note's
transcript (``notifications.transcript``), a declined "keep quiet?" offer is
per app or per conversation (``notification_rule_declines.sender``, the
existing rows app-level), each kind of alert has its track-record choice
(``notification_alert_kinds``: stopped by Dana or alerting again by the
user), and pushes can wait until the user is up (``phone_held_pushes``)."""

import sqlite3

VERSION = 7
NAME = "quieter_notifications"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE notification_summaries ADD COLUMN covered TEXT NOT NULL DEFAULT '[]'")
    conn.execute("ALTER TABLE notifications ADD COLUMN transcript TEXT")
    conn.execute("""CREATE TABLE notification_rule_declines_new (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        package TEXT NOT NULL,
        sender TEXT NOT NULL DEFAULT '',
        declined_at TEXT NOT NULL,
        PRIMARY KEY (user_id, package, sender)
    )""")
    conn.execute("INSERT INTO notification_rule_declines_new (user_id, package, sender, declined_at) "
                 "SELECT user_id, package, '', declined_at FROM notification_rule_declines")
    conn.execute("DROP TABLE notification_rule_declines")
    conn.execute("ALTER TABLE notification_rule_declines_new RENAME TO notification_rule_declines")
    conn.execute("""CREATE TABLE notification_alert_kinds (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        package TEXT NOT NULL,
        category TEXT NOT NULL,
        state TEXT NOT NULL,
        ignored INTEGER NOT NULL DEFAULT 0,
        changed_at TEXT NOT NULL,
        PRIMARY KEY (user_id, package, category)
    )""")
    conn.execute("""CREATE TABLE phone_held_pushes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        type TEXT NOT NULL,
        data TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    )""")
    conn.execute("CREATE INDEX idx_phone_held_pushes_user ON phone_held_pushes (user_id, id)")
