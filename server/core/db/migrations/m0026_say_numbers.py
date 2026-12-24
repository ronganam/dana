"""Adds ``say_numbers`` (core/speak_store.py, docs/speak.md): the daily numbers a user chose besides ``say_settings``'
messages: ``name`` is a kind that is counted by itself (``phone.answer_ready``) or ``urgent``, what still comes once the
messages are used up."""

import sqlite3

VERSION = 26
NAME = "say_numbers"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE say_numbers (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        per_day INTEGER NOT NULL,
        PRIMARY KEY (user_id, name)
    )""")
