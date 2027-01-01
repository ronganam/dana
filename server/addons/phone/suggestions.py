"""Reading suggestions (table ``call_suggestions``): the API shape, lists and lookups.

Suggestions come from calls (``call_id``); creating, accepting and dismissing
them is the call package's (addons/phone/calls/: ``suggest``, ``actions``).
Until 10.25 they came from notifications too (``source_type='notification'``):
those rows are history and are not read here (docs/looks.md took their place).

Whose suggestion is whose: every suggestion has its user (``user_id``: the
user of the call it came from, :func:`visible_sql`); another
user's suggestion answers like one that does not exist.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from core.db import connection
from core.users import User
from addons.phone.calls.labels import label_details

# In a suggestion's payload: the user brought it back themselves, so it is not set aside again for its age or date.
RESTORED = "restored"


def _loads(raw, default):
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        return default


def visible_sql(user: Optional[User], s: str = "s") -> Tuple[str, List[Any]]:
    """A WHERE condition (and its parameters) for the suggestions ``user`` may
    see, on ``call_suggestions`` aliased ``s``: those of their own calls (none without a user)."""
    if user is None:
        return "0", []
    return f"{s}.user_id = ? AND {s}.source_type = 'call'", [user.id]


def suggestion_to_api(user: Optional[User], row) -> Dict[str, Any]:
    d = dict(row)
    out = {
        "id": d["id"],
        "call_id": d["call_id"],
        "source_type": "call",
        "source_id": d["call_id"],
        "kind": d["kind"],
        "status": d["status"],
        "payload": _loads(d.get("payload"), {}),
        "result_ref": d.get("result_ref"),
        "created_at": d.get("created_at"),
        "resolved_at": d.get("resolved_at"),
    }
    if "call_title" in d:
        labels = _loads(d.get("call_labels"), [])
        out["call"] = {
            "id": d["call_id"],
            "title": d.get("call_title"),
            "contact": d.get("call_receiver") if d.get("call_caller") == "Me" else d.get("call_caller"),
            "call_timestamp": d.get("call_timestamp"),
            "summary": (d.get("call_summary") or "")[:1500] or None,
            "labels": labels,
            "label_details": label_details(user, labels),
        }
    return out


# scoped: every use appends visible_sql (s.user_id = ?)
_SUGGESTION_SELECT = """
    SELECT s.*, c.title AS call_title, c.caller AS call_caller, c.receiver AS call_receiver, c.summary AS call_summary,
           c.call_timestamp AS call_timestamp, c.labels AS call_labels
    FROM call_suggestions s
    LEFT JOIN phone_calls c ON c.id = s.call_id
"""


def list_suggestions(user: Optional[User], status: Optional[str] = "pending", call_id: Optional[str] = None,
                     limit: int = 100) -> List[Dict[str, Any]]:
    """The suggestions ``user`` may see (``call_id``: only that call's)."""
    where, params = [], []
    vis, vis_args = visible_sql(user)
    where.append(vis)
    params += vis_args
    if status:
        where.append("s.status = ?")
        params.append(status)
    if call_id:
        where.append("s.call_id = ?")
        params.append(call_id)
    sql = _SUGGESTION_SELECT + f" WHERE {' AND '.join(where)}"
    # Alerts first, then the newest calls first.
    sql += " ORDER BY (s.kind = 'alert') DESC, c.call_timestamp DESC, s.created_at DESC LIMIT ?"
    params.append(limit)
    with connection() as conn:
        return [suggestion_to_api(user, r) for r in conn.execute(sql, params).fetchall()]


def get_suggestion(user: Optional[User], suggestion_id: str) -> Optional[Dict[str, Any]]:
    """One suggestion ``user`` may see (None: no such suggestion, or not theirs)."""
    vis, vis_args = visible_sql(user)
    with connection() as conn:
        row = conn.execute(_SUGGESTION_SELECT + f" WHERE s.id = ? AND {vis}", (suggestion_id, *vis_args)).fetchone()
    return suggestion_to_api(user, row) if row else None
