"""The one conversation with Dana that every device shares (session id ``main``).

Phone, watch, tablet, TV, Mac, desktop (the Omarchy plugin) and web all post
to ``session_id: "main"`` with their ``device``. Every user has their own: the
wire id is ``main`` for everyone and resolves to the user's thread (rows carry
``user_id``). It always exists (created on first use), cannot be deleted, and
is not listed among the ordinary sessions; per-device sessions keep working as
before.

Storage: one row per message in ``thread_messages`` (the LiteLLM message JSON
in ``message``; ``ts`` and ``device`` in their own columns, so they can never
reach the model). A user message also keeps, inside its JSON, how it was
said and where: ``input`` (``spoken`` | ``typed``: :data:`INPUTS`) and
``surface`` (:data:`SURFACES`), and ``ignored: true`` when Dana judged the
speech was not meant for her (core/speech.py; :func:`mark_ignored`). Those
keys are display only (:data:`DISPLAY_KEYS`): the model window strips them and
leaves ignored messages out. The user's ``sessions`` row ``main`` still holds status,
pending approval and title like any session; its ``history`` column stays
empty (core/session.py creates it and builds the client state).

Two views of the same messages:

* **model** (:func:`model_window`): only the messages after the last quiet gap
  of ``THREAD_GAP_MINUTES`` (default 20) before a user message and after the
  user's last "new topic" (:func:`clear`, ``sessions.cleared_seq``), then
  bounded by the usual history limits (40 messages / ``MAX_HISTORY_CHARS``). A
  command sent after a pause starts fresh instead of dragging in the morning's
  chat. :func:`context_info` tells clients where that window starts.
* **display** (:func:`display_page`): pages of up to a few hundred messages
  with ``seq`` / ``ts`` / ``device``, newest last, paged backwards with
  ``before=<seq>``. The oldest rows beyond ``THREAD_KEEP_MESSAGES`` (default
  500) move to the user's archive (core/thread_archive.py: conversations,
  summaries, search); :func:`delete_history` deletes both.
"""
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional, Sequence

from core import thread_archive
from core.db import get_db_connection
from core.history import prune_history

logger = logging.getLogger(__name__)

THREAD_ID = "main"
THREAD_TITLE = "Dana"
DEVICES = ("phone", "watch", "tablet", "tv", "mac", "desktop", "web")
# How a user message was said, and the place it was sent from (car: Android Auto).
INPUTS = ("spoken", "typed")
SURFACES = ("app", "overlay", "call_card", "widget", "watch", "tv", "tablet", "web", "desktop", "raycast",
            "telegram", "car")

THREAD_GAP_MINUTES = float(os.getenv("THREAD_GAP_MINUTES", "20") or 20)
THREAD_KEEP_MESSAGES = int(os.getenv("THREAD_KEEP_MESSAGES", "500") or 500)
PAGE_DEFAULT = 60
PAGE_MAX = 300
# Rows read to build the model window (it never needs more than this).
_MODEL_SCAN_ROWS = 400
# Keys that live in columns, never inside the stored message.
_META_KEYS = ("seq", "ts", "device")
# Keys stored inside a user message for clients only, never sent to the model.
DISPLAY_KEYS = ("input", "surface", "ignored")

def is_thread(session_id: Any) -> bool:
    return str(session_id) == THREAD_ID


def normalize_device(value: Any) -> str:
    """One of :data:`DEVICES`, ``other`` for anything else, ``""`` when absent."""
    v = str(value or "").strip().lower()
    if not v:
        return ""
    return v if v in DEVICES else "other"


def normalize_input(value: Any) -> str:
    """One of :data:`INPUTS`, ``""`` for anything else."""
    v = str(value or "").strip().lower()
    return v if v in INPUTS else ""


def normalize_surface(value: Any) -> str:
    """One of :data:`SURFACES`, ``""`` for anything else."""
    v = str(value or "").strip().lower()
    return v if v in SURFACES else ""


def clean(message: Dict[str, Any]) -> Dict[str, Any]:
    """The message without column metadata (``seq``, ``ts``, ``device``)."""
    return {k: v for k, v in message.items() if k not in _META_KEYS}


def for_model(message: Dict[str, Any]) -> Dict[str, Any]:
    """The stored message as LiteLLM gets it: without the display-only keys."""
    return {k: v for k, v in message.items() if k not in DISPLAY_KEYS}


def append(user_id: str, entries: Sequence[Dict[str, Any]], device: str = "", ts: Optional[float] = None,
           thread_id: str = THREAD_ID, input: str = "", surface: str = "") -> List[int]:
    """Store messages at the end of the user's thread and move the oldest beyond
    ``THREAD_KEEP_MESSAGES`` to its archive (core/thread_archive.py). ``input`` / ``surface`` (normalized) are
    kept on the user messages among them. Returns the new rows' ``seq``."""
    entries = [e for e in (entries or []) if isinstance(e, dict)]
    if not entries:
        return []
    when = time.time() if ts is None else ts
    dev = normalize_device(device)
    said = {k: v for k, v in (("input", normalize_input(input)), ("surface", normalize_surface(surface))) if v}
    seqs: List[int] = []
    with get_db_connection() as conn:
        for entry in entries:
            stored = clean(entry)
            if stored.get("role") == "user":
                stored.update(said)
            cur = conn.execute(
                "INSERT INTO thread_messages (user_id, thread_id, ts, device, message) VALUES (?, ?, ?, ?, ?)",
                (user_id, thread_id, when, dev, json.dumps(stored, ensure_ascii=False, default=str)))
            seqs.append(int(cur.lastrowid))
        cut = conn.execute(
            "SELECT seq FROM thread_messages WHERE user_id = ? AND thread_id = ? ORDER BY seq DESC LIMIT 1 OFFSET ?",
            (user_id, thread_id, THREAD_KEEP_MESSAGES)).fetchone()
        if cut is not None:
            thread_archive.move(conn, user_id, thread_id, cut["seq"])
        conn.execute("UPDATE sessions SET updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND session_id = ?",
                     (user_id, thread_id))
        conn.commit()
    return seqs


def user_message(user_id: str, seq: int, thread_id: str = THREAD_ID) -> Optional[Dict[str, Any]]:
    """The user's stored user message ``seq`` (its JSON plus ``seq``, ``ts``, ``device``); None
    when there is none (another user's answers the same)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT seq, ts, device, message FROM thread_messages "
                         "WHERE user_id = ? AND thread_id = ? AND seq = ?", (user_id, thread_id, int(seq))).fetchone()
    try:
        msg = json.loads(r["message"]) if r else None
    except (TypeError, ValueError):
        return None
    if not isinstance(msg, dict) or msg.get("role") != "user":
        return None
    return {**msg, "seq": r["seq"], "ts": r["ts"], "device": r["device"]}


def mark_ignored(user_id: str, seq: int, thread_id: str = THREAD_ID) -> bool:
    """Mark the user's message ``seq`` as speech not meant for Dana: it stays shown (``ignored:
    true``) and the model never sees it. False when there is no such user message."""
    msg = user_message(user_id, seq, thread_id)
    if msg is None:
        return False
    stored = {**clean(msg), "ignored": True}
    with get_db_connection() as conn:
        conn.execute("UPDATE thread_messages SET message = ? WHERE user_id = ? AND thread_id = ? AND seq = ?",
                     (json.dumps(stored, ensure_ascii=False, default=str), user_id, thread_id, int(seq)))
        conn.commit()
    return True


def delete_message(user_id: str, seq: int, thread_id: str = THREAD_ID) -> bool:
    """Remove the user's message ``seq`` (an ignored one that is sent again); False when none."""
    with get_db_connection() as conn:
        n = conn.execute("DELETE FROM thread_messages WHERE user_id = ? AND thread_id = ? AND seq = ?",
                         (user_id, thread_id, int(seq))).rowcount
        conn.commit()
    return n > 0


def _rows(user_id: str, thread_id: str, before: Optional[int] = None,
          limit: int = PAGE_DEFAULT) -> List[Dict[str, Any]]:
    """Up to ``limit`` of the user's rows with ``seq < before``, oldest first."""
    sql = "SELECT seq, ts, device, message FROM thread_messages WHERE user_id = ? AND thread_id = ?"
    args: List[Any] = [user_id, thread_id]
    if before is not None:
        sql += " AND seq < ?"
        args.append(int(before))
    sql += " ORDER BY seq DESC LIMIT ?"
    args.append(int(limit))
    with get_db_connection() as conn:
        rows = conn.execute(sql, args).fetchall()
    out = []
    for r in reversed(rows):
        try:
            msg = json.loads(r["message"])
        except (TypeError, ValueError):
            continue
        out.append({"seq": r["seq"], "ts": r["ts"], "device": r["device"], "message": msg})
    return out


def _cleared_seq(user_id: str, thread_id: str) -> int:
    with get_db_connection() as conn:
        row = conn.execute("SELECT cleared_seq FROM sessions WHERE user_id = ? AND session_id = ?",
                           (user_id, thread_id)).fetchone()
    return int(row["cleared_seq"] or 0) if row else 0


def _window_rows(user_id: str, thread_id: str, gap_minutes: Optional[float] = None) -> List[Dict[str, Any]]:
    """The stored rows of the model window (see :func:`model_window`)."""
    cleared = _cleared_seq(user_id, thread_id)
    rows = [{**r, "message": for_model(r["message"])} for r in _rows(user_id, thread_id, limit=_MODEL_SCAN_ROWS)
            if r["seq"] > cleared and not r["message"].get("ignored")]
    # Never start mid-turn (a clear can land between a tool call and its result).
    first_user = next((i for i, r in enumerate(rows) if r["message"].get("role") == "user"), None)
    rows = rows[first_user:] if first_user is not None else []
    gap = 60.0 * (THREAD_GAP_MINUTES if gap_minutes is None else gap_minutes)
    start = 0
    for i in range(1, len(rows)):
        if rows[i]["message"].get("role") == "user" and rows[i]["ts"] - rows[i - 1]["ts"] >= gap:
            start = i
    rows = rows[start:]
    kept = prune_history([r["message"] for r in rows])  # a suffix of the list
    return rows[len(rows) - len(kept):]


def model_window(user_id: str, thread_id: str = THREAD_ID,
                 gap_minutes: Optional[float] = None) -> List[Dict[str, Any]]:
    """What the model sees: the messages after the last quiet gap before a
    user message and after the last :func:`clear`, bounded by the history
    limits; ignored speech left out. Clean LiteLLM dicts (no display keys)."""
    return [r["message"] for r in _window_rows(user_id, thread_id, gap_minutes)]


def context_info(user_id: str, thread_id: str = THREAD_ID) -> Dict[str, Any]:
    """Where Dana's memory of the thread starts, for clients to draw it.

    ``context_from_seq``: the ``seq`` of the oldest message the model would
    see now, ``None`` when it sees none (just cleared, or empty).
    ``context_expires_at``: epoch seconds when the quiet gap runs out and the
    next message starts fresh (``None`` with nothing in memory).
    """
    rows = _window_rows(user_id, thread_id)
    if not rows:
        return {"context_from_seq": None, "context_expires_at": None}
    return {"context_from_seq": rows[0]["seq"],
            "context_expires_at": round(rows[-1]["ts"] + 60.0 * THREAD_GAP_MINUTES, 3)}


def topic_started(user_id: str, thread_id: str = THREAD_ID) -> Optional[float]:
    """When the current topic began (epoch seconds): the first user message
    after the last "new topic" (:func:`clear`) and the last quiet gap, the same
    start as the model window's before the history limits trim it. Stays the
    same after the gap runs out, until the next message starts a new topic.
    ``None`` when there is none yet (just cleared, or empty). What the thread
    has cost is counted from here (core/sessions_api.py, docs/usage.md)."""
    cleared = _cleared_seq(user_id, thread_id)
    rows = [r for r in _rows(user_id, thread_id, limit=_MODEL_SCAN_ROWS)
            if r["seq"] > cleared and not r["message"].get("ignored")]
    users_at = [i for i, r in enumerate(rows) if r["message"].get("role") == "user"]
    if not users_at:
        return None
    gap = 60.0 * THREAD_GAP_MINUTES
    start = users_at[0]
    for i in users_at[1:]:
        if rows[i]["ts"] - rows[i - 1]["ts"] >= gap:
            start = i
    return float(rows[start]["ts"])


def clear(user_id: str, thread_id: str = THREAD_ID) -> int:
    """Start a new topic: the model forgets every message stored so far
    (they stay stored and shown). Returns the new mark."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT MAX(seq) AS m FROM thread_messages WHERE user_id = ? AND thread_id = ?",
                           (user_id, thread_id)).fetchone()
        mark = int(row["m"] or 0)
        conn.execute("UPDATE sessions SET cleared_seq = ?, updated_at = CURRENT_TIMESTAMP"
                     " WHERE user_id = ? AND session_id = ?", (mark, user_id, thread_id))
        conn.commit()
    return mark


def delete_history(user_id: str, thread_id: str = THREAD_ID) -> int:
    """Delete every message of the user's thread and every archived
    conversation (the user asked to delete their conversation history).
    Returns how many messages were deleted from the thread."""
    with get_db_connection() as conn:
        n = conn.execute("DELETE FROM thread_messages WHERE user_id = ? AND thread_id = ?",
                         (user_id, thread_id)).rowcount
        thread_archive.delete_all(conn, user_id)
        conn.execute("UPDATE sessions SET cleared_seq = 0, updated_at = CURRENT_TIMESTAMP"
                     " WHERE user_id = ? AND session_id = ?", (user_id, thread_id))
        conn.commit()
    return n


def display_page(user_id: str, thread_id: str = THREAD_ID, before: Optional[int] = None,
                 limit: int = PAGE_DEFAULT) -> Dict[str, Any]:
    """A page of the user's thread for clients, oldest first.

    Returns ``{"entries", "has_more", "before"}``: entries are the stored
    messages (a user message with its ``input`` / ``surface`` / ``ignored``)
    plus ``seq``, ``ts`` (epoch seconds) and ``device``; a page never
    starts in the middle of a turn (it is extended back to the user message);
    ``before`` is the cursor for the next older page (None when there is none).
    """
    limit = max(1, min(int(limit or PAGE_DEFAULT), PAGE_MAX))
    rows = _rows(user_id, thread_id, before=before, limit=limit)
    # Extend back to the turn's user message so tool cards keep their call.
    extra = 0
    while rows and rows[0]["message"].get("role") != "user" and extra < 100:
        older = _rows(user_id, thread_id, before=rows[0]["seq"], limit=10)
        if not older:
            break
        rows = older + rows
        extra += len(older)
    if rows and rows[0]["message"].get("role") != "user":
        # Retention cut off this turn's start: drop the orphaned tail.
        first_user = next((i for i, r in enumerate(rows) if r["message"].get("role") == "user"), None)
        rows = rows[first_user:] if first_user is not None else rows
    has_more = bool(rows) and bool(_rows(user_id, thread_id, before=rows[0]["seq"], limit=1))
    entries = [{**r["message"], "seq": r["seq"], "ts": round(r["ts"], 3), "device": r["device"]} for r in rows]
    return {"entries": entries, "has_more": has_more, "before": rows[0]["seq"] if rows and has_more else None}
