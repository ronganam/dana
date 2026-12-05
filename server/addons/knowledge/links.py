"""Links from a user's outside items to projects and entries (table
``knowledge_links``, migration ``m0003_links``; docs/knowledge.md, "Links").

The one outside item type today is ``transaction`` (a money transaction of the
user's, the ``money`` addon): linked to a project it is a payment toward it,
linked to an entry it is that entry's purchase (a receipt or warranty kept as
an entry). A link belongs to the user whose item it is: only they see it (a
shared project shows each user the payments they linked), and only to a
project or entry they can still see and change. Another user's link or item
answers like an unknown one.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from core import clock, undo
from core.db import get_db_connection
from core.users import User
from core.addons import store
from addons.knowledge import entries, projects
from addons.money import store as money_store

REF_TYPES = ("transaction",)
ROLES = ("payment", "receipt")
MONEY = "money"


def item(user: User, ref_type: str, ref_id: str) -> Optional[Dict[str, Any]]:
    """``user``'s outside item (None: not theirs, or unknown).

    Raises:
        ValueError: an unknown ``ref_type``.
        NotConnected: ``user`` lacks the addon the item comes from.
    """
    if ref_type not in REF_TYPES:
        raise ValueError(f"ref_type must be one of {', '.join(REF_TYPES)}")
    store.require(user, MONEY)
    return money_store.get_transaction(user, ref_id)


def _payload(r: Any) -> Dict[str, Any]:
    return {"id": r["id"], "ref_type": r["ref_type"], "ref_id": r["ref_id"], "project_id": r["project_id"],
            "entry_id": r["entry_id"], "role": r["role"], "created_at": r["created_at"]}


def link(user: User, ref_type: str, ref_id: str, *, project_id: Optional[str] = None,
         entry_id: Optional[str] = None, role: str = "payment") -> Dict[str, Any]:
    """Link ``user``'s item to a project and / or an entry they can change; returns
    ``{link, undo_id, already}``.

    Raises:
        LookupError: the item, project or entry is not one they can see.
        projects.ReadOnly: the project is shared with them read-only.
        ValueError: neither a project nor an entry, or an unknown type / role.
    """
    if not project_id and not entry_id:
        raise ValueError("Link to a project or an entry")
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    if item(user, ref_type, ref_id) is None:
        raise LookupError("Not found")
    if project_id:
        projects.writable_project(user, project_id)
    if entry_id:
        entries.writable_entry(user, entry_id)
    with get_db_connection() as conn:
        found = conn.execute(
            "SELECT * FROM knowledge_links WHERE user_id = ? AND ref_type = ? AND ref_id = ? "
            "AND COALESCE(project_id, '') = ? AND COALESCE(entry_id, '') = ?",
            (user.id, ref_type, ref_id, project_id or "", entry_id or "")).fetchone()
        if found:
            return {"link": _payload(found), "undo_id": None, "already": True}
        link_id = uuid.uuid4().hex
        conn.execute("INSERT INTO knowledge_links (id, user_id, ref_type, ref_id, project_id, entry_id, role, "
                     "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (link_id, user.id, ref_type, ref_id, project_id, entry_id, role,
                      clock.now().isoformat(timespec="seconds")))
        conn.commit()
        row = conn.execute("SELECT * FROM knowledge_links WHERE id = ? AND user_id = ?", (link_id, user.id)).fetchone()
    undo_id = undo.record("Linked to the project" if project_id else "Linked to the entry",
                          lambda: unlink(user, link_id), source="knowledge.link")
    return {"link": _payload(row), "undo_id": undo_id, "already": False}


def unlink(user: User, link_id: str) -> bool:
    """Remove ``user``'s link (False: not theirs, or gone)."""
    with get_db_connection() as conn:
        n = conn.execute("DELETE FROM knowledge_links WHERE id = ? AND user_id = ?", (link_id, user.id)).rowcount
        conn.commit()
    return n > 0


def links_of(user: User, ref_type: str, ref_id: str) -> List[Dict[str, Any]]:
    """``user``'s links of one item, each with the project's / entry's title (only the projects
    and entries they can still see)."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM knowledge_links WHERE user_id = ? AND ref_type = ? AND ref_id = ? "
                            "ORDER BY created_at", (user.id, ref_type, ref_id)).fetchall()
    out = []
    for r in rows:
        p = projects.get_project(user, r["project_id"]) if r["project_id"] else None
        e = entries.get_entry(user, r["entry_id"]) if r["entry_id"] else None
        if (r["project_id"] and p is None) or (r["entry_id"] and e is None):
            continue
        out.append({**_payload(r), "project_title": (p or {}).get("title"), "project_icon": (p or {}).get("icon"),
                    "entry_title": (e or {}).get("title")})
    return out


def project_links(user: User, project_id: str, ref_type: str = "transaction") -> List[Dict[str, Any]]:
    """``user``'s links of ``ref_type`` into project ``project_id`` (directly, or to one of its
    entries), oldest first; empty when they cannot see it."""
    if projects.access(user, project_id) is None:
        return []
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT l.* FROM knowledge_links l LEFT JOIN entries e ON e.id = l.entry_id "
            "WHERE l.user_id = ? AND l.ref_type = ? AND (l.project_id = ? OR e.project_id = ?) "
            "ORDER BY l.created_at", (user.id, ref_type, project_id, project_id)).fetchall()
    return [_payload(r) for r in rows]
