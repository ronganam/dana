"""``phone_loops.fresh_from``: when the user brought the loop back, or it came back from a snooze (UTC; NULL: never).
Its days on the list count from then (addons/phone/loops.py, ``tick``)."""

import sqlite3

VERSION = 11
NAME = "loop_fresh_from"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE phone_loops ADD COLUMN fresh_from TEXT")
