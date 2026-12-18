"""Adds ``sessions.for_app``: the connected app (its id) whose work wrote into the session, NULL for
a session that holds only the user's and Dana's own words (docs/connector.md, "Whose words").
Set when a run done for a connected app stores messages there (``core.session.append_history``),
never cleared: a connected app's words are never read as the user's own (the About learner, the
watch offers: ``core.session.owner_histories``). Existing rows: the apps' own sessions
(``connector-<app id>``) get their app; every other row stays NULL."""

import sqlite3

VERSION = 20
NAME = "session_app"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE sessions ADD COLUMN for_app TEXT")
    conn.execute("UPDATE sessions SET for_app = substr(session_id, 11) WHERE session_id LIKE 'connector-%'")
