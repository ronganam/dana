"""Adds the pinned home controls (addons/homeassistant/pinned.py): ``ha_pinned``,
the entity ids a user pinned, in their order (a JSON list; no row = never
chosen, the defaults apply), and ``ha_entity_use``, how often each user
controlled each entity from Dana (the chat's call_ha_service, the
service route, a tile's toggle) and when last, which orders the defaults.
Removing the user removes their rows (``ON DELETE CASCADE``)."""

import sqlite3

VERSION = 2
NAME = "pinned_controls"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE ha_pinned (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        entity_ids TEXT NOT NULL DEFAULT '[]',
        updated_at TEXT NOT NULL
    )""")
    conn.execute("""CREATE TABLE ha_entity_use (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        entity_id TEXT NOT NULL,
        uses INTEGER NOT NULL DEFAULT 0,
        last_used TEXT NOT NULL,
        PRIMARY KEY (user_id, entity_id)
    )""")
