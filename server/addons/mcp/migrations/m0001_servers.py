"""The mcp addon's table ``mcp_servers``: each user's MCP servers (how to reach
one: a streamable HTTP URL or, for admins, a command; its secrets encrypted),
the namespace of its tools (``key``, unique on the server) and the tool list
last read from it."""

import sqlite3

VERSION = 1
NAME = "servers"

STATEMENTS = [
    """CREATE TABLE mcp_servers (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        key TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        transport TEXT NOT NULL,
        url TEXT,
        command TEXT,
        secrets TEXT,
        tools TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'new',
        error TEXT,
        refreshed_at TEXT,
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX idx_mcp_servers_user ON mcp_servers(user_id)",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
