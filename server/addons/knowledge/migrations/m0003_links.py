"""Links from something outside knowledge to a project or an entry: table
``knowledge_links`` (addons/knowledge/links.py). ``ref_type`` / ``ref_id`` name
the outside item (``transaction``: a money transaction); ``user_id`` is the
user whose item it is and who linked it; ``role`` says what it is to the
project (``payment``, ``receipt``). A link points at a project, an entry, or
both (a receipt entry kept in a project).
"""

import sqlite3

VERSION = 3
NAME = "links"

STATEMENTS = [
    """CREATE TABLE knowledge_links (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        ref_type TEXT NOT NULL,
        ref_id TEXT NOT NULL,
        project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
        entry_id TEXT REFERENCES entries(id) ON DELETE CASCADE,
        role TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        CHECK (project_id IS NOT NULL OR entry_id IS NOT NULL)
    )""",
    """CREATE UNIQUE INDEX idx_knowledge_links_unique
        ON knowledge_links(user_id, ref_type, ref_id, COALESCE(project_id, ''), COALESCE(entry_id, ''))""",
    """CREATE INDEX idx_knowledge_links_project ON knowledge_links(project_id)""",
    """CREATE INDEX idx_knowledge_links_entry ON knowledge_links(entry_id)""",
]


def up(conn: sqlite3.Connection) -> None:
    for sql in STATEMENTS:
        conn.execute(sql)
