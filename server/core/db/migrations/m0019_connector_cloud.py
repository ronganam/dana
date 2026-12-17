"""Adds the connector's public door (core/connector/door.py, docs/connector.md "The network"):

- ``connected_apps.kind``: ``local`` (served on the main listener's ``/mcp``) or
  ``cloud`` (served only on the connector listener, from the allowed source
  ranges); chosen when the app is made, never changed. Every existing app is
  ``local``. A cloud app's token is a ``user_tokens`` row labelled
  ``mcp-cloud``.
- ``connector_notices``: the notices Dana sent about an app that must go once
  (``key``: a limit reached on a day, a source range first used, an expiry
  coming), with when; they go with the app.
- ``connector_refusals``: requests the connector listener refused before they
  reached an app (outside the ranges, a wrong token, a bad shape, paused),
  counted per hour (``hour``: UTC ``YYYY-MM-DDTHH``) and reason, never stored
  one by one; kept as long as the record (``CONNECTOR_LOG_DAYS``)."""

import sqlite3

VERSION = 19
NAME = "connector_cloud"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE connected_apps ADD COLUMN kind TEXT NOT NULL DEFAULT 'local'")
    conn.execute("""CREATE TABLE connector_notices (
        app_id TEXT NOT NULL REFERENCES connected_apps(id) ON DELETE CASCADE,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        key TEXT NOT NULL,
        at TEXT NOT NULL,
        PRIMARY KEY (app_id, key)
    )""")
    conn.execute("""CREATE TABLE connector_refusals (
        hour TEXT NOT NULL,
        reason TEXT NOT NULL,
        count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (hour, reason)
    )""")
