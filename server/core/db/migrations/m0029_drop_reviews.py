"""Drops the weekly review: its reviews (``weekly_reviews``) and the items put off in them (``review_snoozes``), and what
was kept about its card and its messages. The looks take its place (docs/looks.md). The hidden cards of Dana's daily
offer to take a task and of the reminder she suggested go too."""

import sqlite3

VERSION = 29
NAME = "drop_reviews"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE weekly_reviews")
    conn.execute("DROP TABLE review_snoozes")
    for prefix, kind in (("review", "review"), ("joboffer", "job_offer"), ("someday", "someday")):
        conn.execute("DELETE FROM now_hidden WHERE item_id LIKE ? OR item_id = ?", (f"{prefix}:%", f"fewer:{kind}"))
    for table in ("shade_notes", "shade_kinds"):
        conn.execute(f"DELETE FROM {table} WHERE kind = 'weekly_review'")
