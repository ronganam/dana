"""Drops Dana's daily offers to take a task (``job_offers``, ``job_offer_pause``): what she could do for the user is
an idea of a look now (docs/looks.md)."""

import sqlite3

VERSION = 4
NAME = "drop_offers"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE job_offers")
    conn.execute("DROP TABLE job_offer_pause")
