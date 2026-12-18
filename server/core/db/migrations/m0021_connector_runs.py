"""The connector's limits on every path (docs/connector.md, "Limits"):

- ``connector_calls.via``: ``''`` for a connected app's own call, ``run`` for a tool call Dana's agent made in
  work done for the app (an ``ask_dana`` run, a watch the app made), so the app's limits (sends, held prompts,
  model-backed calls, result characters) count both and its record shows both.
- ``connector_steps``: how many calls of Dana's model each app's work made each day (the model steps a day);
  kept when the app is removed, so all of a user's apps' steps that day still count.

Safe on a live database: one added column with a default, and a new table."""

import sqlite3

VERSION = 21
NAME = "connector_runs"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE connector_calls ADD COLUMN via TEXT NOT NULL DEFAULT ''")
    conn.execute("""CREATE TABLE connector_steps (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        app_id TEXT NOT NULL,
        day TEXT NOT NULL,
        steps INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (user_id, app_id, day))""")
