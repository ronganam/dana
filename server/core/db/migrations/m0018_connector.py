"""Adds Dana's connector (core/connector/, docs/connector.md):

- ``connected_apps``: another app's access for one user: its name, its token
  (a ``user_tokens`` row labelled ``mcp``; revoking the token removes the app,
  ``ON DELETE CASCADE``), the user's add-ons it may see (``addons``, a JSON
  list), ``level`` (``read`` | ``act``), the ``acts_outside`` tools it may run
  without asking (``allowed``, connector names, a JSON list), ``state`` (``on``
  | ``paused``), an optional ``expires_at``, when and from where it was last
  used. Turning an add-on off for a user takes it out of their apps (the
  trigger ``connected_apps_addon_off`` on ``connections``).
- ``held_calls``: a call that waits for the user's OK: the app, the tool (its
  Dana name and connector name), the arguments and their key (the same call
  again is the same held call), the approval card, ``status`` (``waiting``,
  ``running``, ``approved``, ``denied``, ``expired``, ``failed``), the result
  once run, the "What Dana did" row, where it was answered and the times.
- ``connector_calls``: every call of every app: when, the tool, its class, the
  arguments (clipped), the outcome, the result's size, the client's address,
  the held call it made.
- ``connector_asks``: what each ``ask_dana`` call came to, by its action id:
  ``status`` (``working``, ``waiting_for_user``, ``answered``, ``failed``,
  ``superseded``) and the reply or what it waits for.

Every existing ``mcp`` token becomes a connected app named "MCP token", level
``act``, with the add-on ``tasks`` when its user has it. Times are UTC ISO
8601 with microseconds (they compare as text)."""

import datetime
import json
import sqlite3
import uuid

VERSION = 18
NAME = "connector"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE connected_apps (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        token_id TEXT NOT NULL UNIQUE REFERENCES user_tokens(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        addons TEXT NOT NULL DEFAULT '[]',
        level TEXT NOT NULL DEFAULT 'act',
        allowed TEXT NOT NULL DEFAULT '[]',
        state TEXT NOT NULL DEFAULT 'on',
        expires_at TEXT,
        created_at TEXT NOT NULL,
        last_used_at TEXT,
        last_client TEXT NOT NULL DEFAULT ''
    )""")
    conn.execute("CREATE INDEX idx_connected_apps_user ON connected_apps(user_id)")
    conn.execute("""CREATE TRIGGER connected_apps_addon_off AFTER DELETE ON connections BEGIN
        UPDATE connected_apps SET addons = (SELECT json_group_array(value) FROM json_each(connected_apps.addons)
                                            WHERE value != OLD.addon)
        WHERE user_id = OLD.user_id;
    END""")
    conn.execute("""CREATE TABLE held_calls (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        app_id TEXT NOT NULL REFERENCES connected_apps(id) ON DELETE CASCADE,
        tool TEXT NOT NULL,
        name TEXT NOT NULL,
        args TEXT NOT NULL,
        args_key TEXT NOT NULL,
        card TEXT NOT NULL,
        status TEXT NOT NULL,
        result TEXT NOT NULL DEFAULT '',
        log_id TEXT NOT NULL DEFAULT '',
        surface TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        decided_at TEXT
    )""")
    conn.execute("CREATE INDEX idx_held_calls_app ON held_calls(app_id, status, args_key)")
    conn.execute("CREATE INDEX idx_held_calls_user ON held_calls(user_id, status)")
    conn.execute("""CREATE TABLE connector_calls (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        app_id TEXT NOT NULL REFERENCES connected_apps(id) ON DELETE CASCADE,
        at TEXT NOT NULL,
        tool TEXT NOT NULL,
        class TEXT NOT NULL DEFAULT '',
        arguments TEXT NOT NULL DEFAULT '{}',
        outcome TEXT NOT NULL,
        result_chars INTEGER NOT NULL DEFAULT 0,
        client TEXT NOT NULL DEFAULT '',
        held_id TEXT
    )""")
    conn.execute("CREATE INDEX idx_connector_calls_app ON connector_calls(app_id, at DESC, id DESC)")
    conn.execute("CREATE INDEX idx_connector_calls_held ON connector_calls(held_id) WHERE held_id IS NOT NULL")
    conn.execute("CREATE INDEX idx_connector_calls_at ON connector_calls(at)")
    conn.execute("""CREATE TABLE connector_asks (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        app_id TEXT NOT NULL REFERENCES connected_apps(id) ON DELETE CASCADE,
        status TEXT NOT NULL,
        reply TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    conn.execute("CREATE INDEX idx_connector_asks_app ON connector_asks(app_id, created_at)")

    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")
    # scoped: the migration moves every user's mcp tokens
    for token in conn.execute("SELECT id, user_id, created_at, last_used_at FROM user_tokens WHERE label = 'mcp'"
                              ).fetchall():
        has_tasks = conn.execute("SELECT 1 FROM connections WHERE user_id = ? AND addon = 'tasks'",
                                 (token[1],)).fetchone()
        conn.execute("INSERT INTO connected_apps (id, user_id, token_id, name, addons, level, created_at, last_used_at) "
                     "VALUES (?, ?, ?, 'MCP token', ?, 'act', ?, ?)",
                     (uuid.uuid4().hex[:12], token[1], token[0], json.dumps(["tasks"] if has_tasks else []),
                      token[2] or now, token[3]))
