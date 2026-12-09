"""Adds ``usage_events.session``: the conversation (a chat's session id, ``main``
for the shared thread) a call was made for, whether by the chat's own steps or
by work the chat started that runs on its own, such as a browsing task
(core/usage.py, docs/usage.md "Per conversation"). '' for calls made for no
conversation. Existing rows get it from their ``session:<id>`` ref. Indexed by
user, session and time (a chat's cost is read with its state)."""

import sqlite3

VERSION = 17
NAME = "usage_session"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE usage_events ADD COLUMN session TEXT NOT NULL DEFAULT ''")
    conn.execute("UPDATE usage_events SET session = substr(ref, 9) WHERE ref LIKE 'session:%'")
    conn.execute("CREATE INDEX idx_usage_events_session ON usage_events(user_id, session, ts) WHERE session != ''")
