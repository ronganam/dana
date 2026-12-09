"""Every conversation a user has with Dana, for every client (``GET /api/conversations``).

One list serves the phone, the web, the watch (through the phone) and anything else: the
shared thread (``main``, core/thread.py) first, then every other session of the user from
any device (Telegram ``tg_…``, the web's ``web_…``, Raycast's ``raycast-…``, the app's and
context chats' UUIDs, a watch rule's agent runs ``watch-…``), newest first. Each item says
what it is about (``title``, ``snippet``), what it waits for (``status``, ``needs_you``,
``waiting`` with the approval's title in its card's words), when it last changed
(``updated_at``, ISO 8601 UTC) and where it came from (``source``). A client opens one with
``GET /api/sessions/{id}`` and continues it like the thread (``POST /api/assistant/message``
with its ``session_id``, approvals, the stream).

Hidden: sessions with nothing in them (no message, nothing waiting, no run), which is what a
"New chat" left unused or an opened context chat never asked leaves behind: nothing to read
or continue. Everything else is listed, Dana's own background runs too, since an approval
can wait there. ``GET /api/sessions`` (the older list without the thread) stays as it was.
"""

import datetime
import json
import re
from typing import Any, Dict, List, Optional

from core import thread
from core.db import get_db_connection
from core.runs import runs
from core.users import User

LIMIT_DEFAULT = 30
LIMIT_MAX = 100
SNIPPET_CHARS = 120
TITLE_CHARS = 80
# Rows of the thread read to find its latest message with words.
_THREAD_SCAN = 30

# Where a session came from, by its id (sessions keep no device of their own).
SOURCES = ("thread", "telegram", "web", "raycast", "watches", "context", "app")

# What a waiting session waits for, by its status.
_WAITING = {"waiting_approval": "approval", "awaiting_selection": "selection", "iterations_exceeded": "steps"}

_UNTITLED = ("", "New Chat", "New Session", "New chat")


def source_of(session_id: str, has_context: bool = False) -> str:
    """Where a conversation came from (:data:`SOURCES`): the shared thread, Telegram, the web
    UI, Raycast, a watch rule's agent (addons/watches), a chat opened from an item (a call,
    a suggestion, a task), else the app."""
    sid = str(session_id or "")
    if thread.is_thread(sid):
        return "thread"
    if sid.startswith("tg_"):
        return "telegram"
    if sid.startswith("web_"):
        return "web"
    if sid.startswith("raycast"):
        return "raycast"
    if sid.startswith("watch-"):
        return "watches"
    if has_context:
        return "context"
    return "app"


def _text(message: Any) -> str:
    """A stored message's words, whitespace collapsed ('' for a tool result or a bare tool call)."""
    if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
        return ""
    content = message.get("content")
    if isinstance(content, list):
        content = " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return re.sub(r"\s+", " ", str(content or "")).strip()


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _iso(value: Any) -> str:
    """A stored time (SQLite ``CURRENT_TIMESTAMP`` text, or epoch seconds) as ISO 8601 UTC."""
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)):
        when = datetime.datetime.fromtimestamp(float(value), datetime.timezone.utc)
    else:
        try:
            when = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return str(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
    return when.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _loads(raw: Optional[str], default: Any) -> Any:
    try:
        return json.loads(raw) if raw else default
    except ValueError:
        return default


def _status(user: User, session_id: str, stored: str) -> str:
    """The status a client should show: running while a run goes, a stale ``running``
    (a run that died with the process) as idle (as core/sessions_api.py's state does)."""
    if runs.active(user.id, session_id) is not None:
        return "running"
    stored = stored or "idle"
    return "idle" if stored == "running" else stored


def _waiting(user: User, status: str, pending: Any) -> Optional[Dict[str, str]]:
    """What the conversation waits for from the user: ``{kind, title}`` (kind ``approval`` |
    ``selection`` | ``steps``; an approval's title in its card's words), or None."""
    kind = _WAITING.get(status)
    if not kind or not isinstance(pending, dict):
        return None
    title = ""
    if kind == "approval" and pending.get("tool_name"):
        from core import approval_text
        try:
            title = str(approval_text.describe(str(pending["tool_name"]), pending.get("tool_args"), user)
                        .get("title") or "")
        except Exception:
            title = ""
    elif kind == "selection":
        title = str(pending.get("prompt") or "")
    return {"kind": kind, "title": _cut(re.sub(r"\s+", " ", title).strip(), TITLE_CHARS)}


def _item(user: User, session_id: str, *, title: str, snippet: str, last_from: str, stored_status: str,
          pending: Any, updated: Any, context: Any) -> Dict[str, Any]:
    status = _status(user, session_id, stored_status)
    waiting = _waiting(user, status, pending)
    return {
        "session_id": session_id,
        "thread": thread.is_thread(session_id),
        "title": title,
        "snippet": snippet,
        "last_from": last_from,
        "status": status,
        "needs_you": waiting is not None,
        "waiting": waiting,
        "updated_at": _iso(updated),
        "source": source_of(session_id, bool(context)),
        "context_kind": context.get("kind") if isinstance(context, dict) else None,
    }


def _thread_item(user: User) -> Dict[str, Any]:
    """The shared thread: always there, its latest words and its row's state."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT status, pending_approval, updated_at FROM sessions "
                           "WHERE user_id = ? AND session_id = ?", (user.id, thread.THREAD_ID)).fetchone()
        rows = conn.execute("SELECT ts, message FROM thread_messages WHERE user_id = ? AND thread_id = ? "
                            "ORDER BY seq DESC LIMIT ?", (user.id, thread.THREAD_ID, _THREAD_SCAN)).fetchall()
    snippet, last_from, last_ts = "", "", None
    for r in rows:
        last_ts = r["ts"] if last_ts is None else last_ts
        msg = _loads(r["message"], {})
        if isinstance(msg, dict) and msg.get("ignored"):
            continue
        words = _text(msg)
        if words:
            snippet, last_from = _cut(words, SNIPPET_CHARS), ("you" if msg.get("role") == "user" else "dana")
            break
    updated = last_ts
    if row is not None and row["updated_at"]:
        row_iso = _iso(row["updated_at"])
        if last_ts is None or row_iso > _iso(last_ts):
            updated = row["updated_at"]
    return _item(user, thread.THREAD_ID, title=thread.THREAD_TITLE, snippet=snippet, last_from=last_from,
                 stored_status=row["status"] if row else "idle",
                 pending=_loads(row["pending_approval"], None) if row else None, updated=updated, context=None)


def _session_item(user: User, row: Any) -> Dict[str, Any]:
    history = _loads(row["history"], [])
    history = history if isinstance(history, list) else []
    first_user = next((_text(m) for m in history if isinstance(m, dict) and m.get("role") == "user" and _text(m)), "")
    snippet, last_from = "", ""
    for m in reversed(history):
        words = _text(m)
        if words:
            snippet, last_from = _cut(words, SNIPPET_CHARS), ("you" if m.get("role") == "user" else "dana")
            break
    stored_title = (row["title"] or "").strip()
    title = stored_title if stored_title not in _UNTITLED else first_user
    return _item(user, row["session_id"], title=_cut(title, TITLE_CHARS), snippet=snippet, last_from=last_from,
                 stored_status=row["status"], pending=_loads(row["pending_approval"], None),
                 updated=row["updated_at"], context=_loads(row["context"], None))


def list_conversations(user: User, limit: int = LIMIT_DEFAULT, offset: int = 0) -> Dict[str, Any]:
    """``{"conversations": [...], "has_more"}``: the thread first (on the first page), then the
    user's other sessions with something in them, newest first; ``limit`` (1..100) sessions
    after ``offset``."""
    limit = max(1, min(int(limit or LIMIT_DEFAULT), LIMIT_MAX))
    offset = max(0, int(offset or 0))
    live = runs.active_sessions(user.id)
    marks = ",".join("?" for _ in live)
    running = f" OR session_id IN ({marks})" if live else ""
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT session_id, status, title, history, pending_approval, context, updated_at FROM sessions "
            "WHERE user_id = ? AND session_id != ? AND ((history IS NOT NULL AND history NOT IN ('', '[]')) "
            f"OR pending_approval IS NOT NULL{running}) ORDER BY updated_at DESC, session_id LIMIT ? OFFSET ?",
            (user.id, thread.THREAD_ID, *live, limit + 1, offset)).fetchall()
    items = [_session_item(user, r) for r in rows[:limit]]
    if offset == 0:
        items.insert(0, _thread_item(user))
    return {"conversations": items, "has_more": len(rows) > limit}
