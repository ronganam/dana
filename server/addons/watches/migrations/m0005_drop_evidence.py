"""The watches' own reminder evidence is gone (the tasks add-on checks every open
task against incoming events): stored specs lose ``evidence_event_types``,
``evidence_keywords`` and ``evidence_question`` and any ``suggest_complete``
action, and the fires that only asked "Done?" (trigger ``evidence``) are
deleted."""

import json
import sqlite3

VERSION = 5
NAME = "drop_evidence"

KEYS = ("evidence_event_types", "evidence_keywords", "evidence_question")


def strip(spec: dict) -> bool:
    """Remove the evidence keys and ``suggest_complete`` actions from ``spec``; whether it changed."""
    changed = False
    for k in KEYS:
        if k in spec:
            del spec[k]
            changed = True
    for key in ("on_match", "on_deadline"):
        acts = spec.get(key)
        if isinstance(acts, list) and any(isinstance(a, dict) and a.get("type") == "suggest_complete" for a in acts):
            spec[key] = [a for a in acts if not (isinstance(a, dict) and a.get("type") == "suggest_complete")]
            changed = True
    return changed


def up(conn: sqlite3.Connection) -> None:
    for wid, raw in conn.execute("SELECT id, spec FROM watches").fetchall():
        try:
            spec = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(spec, dict) and strip(spec):
            conn.execute("UPDATE watches SET spec = ? WHERE id = ?", (json.dumps(spec, ensure_ascii=False), wid))
    conn.execute("DELETE FROM watch_fires WHERE trigger_id = 'evidence'")
