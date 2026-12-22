"""The pages add-on's table (docs/pages.md, "What is kept"): one row per user and page an active watch of theirs names.

``text`` is the readable text of the last look (until the third look: of the first, which the third is compared
with), ``hashes`` the lines of the second look, ``noise`` what was learned to change by itself. Every user who has
the core add-ons gets this one on: it does nothing until a watch names a page."""

import sqlite3

VERSION = 1
NAME = "pages"

STATEMENTS = [
    """CREATE TABLE pages (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        url TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL DEFAULT '',
        text_at TEXT,
        hashes TEXT NOT NULL DEFAULT '[]',
        noise TEXT NOT NULL DEFAULT '{}',
        price REAL,
        currency TEXT NOT NULL DEFAULT '',
        looks INTEGER NOT NULL DEFAULT 0,
        etag TEXT NOT NULL DEFAULT '',
        modified TEXT NOT NULL DEFAULT '',
        looked_at TEXT,
        next_at TEXT NOT NULL,
        every INTEGER NOT NULL,
        fails INTEGER NOT NULL DEFAULT 0,
        failed_since TEXT,
        gone INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        PRIMARY KEY (user_id, url)
    )""",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
    conn.execute("INSERT OR IGNORE INTO connections (user_id, addon, credentials, settings, account, created_at, "
                 "updated_at) SELECT user_id, 'pages', NULL, '{}', NULL, strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now'), "
                 "strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now') FROM connections WHERE addon = 'about'")
