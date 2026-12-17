"""A watch made for a connected app (docs/watches.md, "Made by a connected app"): ``watches.app_id``,
the app whose work made it (core/connector/scope.py), NULL for the user's own. Every run of such a
watch is done for that app; when the app is paused or removed the watch is paused instead."""

import sqlite3

VERSION = 6
NAME = "made_by_app"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE watches ADD COLUMN app_id TEXT")
