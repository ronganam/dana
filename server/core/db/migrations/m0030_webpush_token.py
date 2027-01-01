"""A browser's Web Push subscription names the token it was made with (``webpush_subscriptions.token_id``), so that
removing the browser's device, or revoking its token, ends its pushes too (core/webpush.py). NULL for the subscriptions
from before this, until that browser opens Dana again (it sends its subscription on every load), and for one made
without a stored token (``API_TOKEN``, local development)."""

import sqlite3

VERSION = 30
NAME = "webpush_token"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE webpush_subscriptions ADD COLUMN token_id TEXT REFERENCES user_tokens(id) ON DELETE CASCADE")
    conn.execute("CREATE INDEX webpush_subscriptions_token ON webpush_subscriptions(token_id)")
