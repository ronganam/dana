"""Reaching the user wherever they are: web push subscriptions, their
delivery choices, per-push action tokens, and what a hidden Now card was.

- ``webpush_subscriptions``: one browser's Web Push subscription
  (core/webpush.py): its push service ``endpoint`` (unique), the browser's
  keys ``p256dh`` / ``auth`` (base64url), the page ``origin`` it was made
  from (the VAPID subject), the browser's name, when it last worked and the
  last error.
- ``notify_prefs``: a user's delivery choices (core/notify.py): the message
  kinds that also go to their browsers when a phone gets them
  (``webpush_kinds``, JSON list) and the kinds shown on their tablets' and
  TVs' dashboards (``glance_kinds``, JSON list; NULL: the default).
- ``push_actions``: the short-lived token a follow-up push carries
  (core/followup.py), stored as its SHA-256: whose, which session / run /
  waiting call it answers, when it expires and when an approve / deny used it.
- ``now_hidden`` gains ``kind``, ``title`` and ``source``: what the card was
  when it was hidden (core/now_hidden.py), so the Hidden list can show it
  after its source is gone (rows hidden before stay without them).

Removing the user removes their rows (``ON DELETE CASCADE``)."""

import sqlite3

VERSION = 14
NAME = "reach"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE webpush_subscriptions (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        endpoint TEXT NOT NULL UNIQUE,
        p256dh TEXT NOT NULL,
        auth TEXT NOT NULL,
        origin TEXT NOT NULL DEFAULT '',
        browser TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        last_ok_at TEXT,
        last_error TEXT
    )""")
    conn.execute("CREATE INDEX webpush_subscriptions_user ON webpush_subscriptions(user_id)")
    conn.execute("""CREATE TABLE notify_prefs (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        webpush_kinds TEXT NOT NULL DEFAULT '[]',
        glance_kinds TEXT,
        updated_at TEXT NOT NULL
    )""")
    conn.execute("""CREATE TABLE push_actions (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        session_id TEXT NOT NULL,
        run_id TEXT NOT NULL,
        call_id TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used_at TEXT
    )""")
    conn.execute("CREATE INDEX push_actions_expires ON push_actions(expires_at)")
    for column in ("kind", "title", "source"):
        conn.execute(f"ALTER TABLE now_hidden ADD COLUMN {column} TEXT")
