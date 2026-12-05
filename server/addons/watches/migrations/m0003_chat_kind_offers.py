"""WhatsApp's ``is_group`` became ``chat_kind`` (person | group | channel |
broadcast): stored watch conditions on ``whatsapp.message.received`` move over
(``is_group`` false → ``chat_kind`` eq person, true → eq group, so "not a group"
no longer matches channels and status updates). Adds ``watch_offers``: the
standing-watch offers made from a request the user keeps repeating
(docs/watches.md, "Repeated asks"), one per user and intent, kept with the
user's answer (offered, accepted, declined) so it stays listed and changeable."""

import json
import sqlite3

VERSION = 3
NAME = "chat_kind_offers"

WHATSAPP = "whatsapp.message.received"


def _kind(op: str, value: str) -> str:
    yes = str(value).strip().lower() in ("true", "1", "yes")
    if op == "ne":
        yes = not yes
    return "group" if yes else "person"


def _rewrite(spec: dict) -> bool:
    changed = False
    for t in spec.get("triggers") or []:
        if t.get("kind") != "event" or t.get("event_type") != WHATSAPP:
            continue
        for c in t.get("where") or []:
            if c.get("field") == "is_group" and c.get("op") in ("eq", "ne"):
                c.update({"field": "chat_kind", "op": "eq", "value": _kind(c["op"], c.get("value", ""))})
                changed = True
    return changed


def up(conn: sqlite3.Connection) -> None:
    for wid, raw in conn.execute("SELECT id, spec FROM watches").fetchall():
        try:
            spec = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(spec, dict) and _rewrite(spec):
            conn.execute("UPDATE watches SET spec = ? WHERE id = ?", (json.dumps(spec, ensure_ascii=False), wid))
    conn.execute("""CREATE TABLE watch_offers (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        intent TEXT NOT NULL,
        title TEXT NOT NULL,
        request TEXT NOT NULL,
        hour TEXT NOT NULL DEFAULT '',
        times INTEGER NOT NULL DEFAULT 0,
        examples TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'offered',
        watch_id TEXT,
        created_at TEXT NOT NULL,
        decided_at TEXT,
        UNIQUE (user_id, intent)
    )""")
