"""No reminder is suggested out of a single notification any more (docs/looks.md took its place): the suggestions still
open that came from one are dismissed, as unanswered ones are (``result_ref`` ``expired``: not the user's decision)."""

import sqlite3

VERSION = 9
NAME = "call_suggestions_only"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE call_suggestions SET status = 'dismissed', result_ref = 'expired', "
                 "resolved_at = CURRENT_TIMESTAMP WHERE source_type = 'notification' AND status = 'pending'")
