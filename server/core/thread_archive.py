"""Each user's archive of the shared thread (docs/agent-actions.md, "The
shared thread"; docs/about.md, "Conversations").

core/thread.py keeps the newest ``THREAD_KEEP_MESSAGES`` of a thread; the
older ones move here (:func:`move`, in the same transaction) instead of being
deleted. ``thread_archive`` keeps each message as it was (seq, ts, device,
JSON) plus its words (:func:`message_text`: user and assistant text, nothing
of tool results), grouped into conversations (``thread_conversations``): a
message more than ``THREAD_ARCHIVE_GAP_HOURS`` (default 3) after the previous
archived one starts a new conversation. A conversation gets a short summary
once it is closed (:func:`pending_summaries`; the about add-on writes them).
Words and summaries are searchable (FTS5, prefix match, every word first,
then any word). Every function works on one user's rows: another user's
conversation id answers like a missing one. No model, no add-on imports.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from core.addons.helpers import search_terms
from core.db import get_db_connection

GAP_HOURS = float(os.getenv("THREAD_ARCHIVE_GAP_HOURS", "3") or 3)
SUMMARY_MAX_TRIES = 3
SNIPPET_CHARS = 180


def message_text(message: Dict[str, Any]) -> str:
    """The words of a stored message: a user's or Dana's text on one line
    ('' for tool results, tool calls without text and anything else)."""
    if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
        return ""
    content = message.get("content")
    if isinstance(content, list):
        content = " ".join(str(p.get("text") or "") for p in content
                           if isinstance(p, dict) and p.get("type") == "text")
    return " ".join(str(content or "").split()) if isinstance(content, str) else ""


def _load(raw: Any) -> Dict[str, Any]:
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return msg if isinstance(msg, dict) else {}


def _devices(current: str, device: str) -> str:
    have = [d for d in current.split(",") if d]
    if device and device not in have:
        have.append(device)
    return ",".join(have)


# --- Moving pruned messages ------------------------------------------------------------

def move(conn: sqlite3.Connection, user_id: str, thread_id: str, upto_seq: int) -> int:
    """Move ``user_id``'s messages of ``thread_id`` with ``seq <= upto_seq``
    from ``thread_messages`` into the archive, each into the user's latest
    conversation or a new one after a gap. Runs inside the caller's
    transaction (no commit). Returns how many moved."""
    rows = conn.execute(
        "SELECT seq, ts, device, message FROM thread_messages WHERE user_id = ? AND thread_id = ? AND seq <= ? "
        "ORDER BY seq", (user_id, thread_id, int(upto_seq))).fetchall()
    if not rows:
        return 0
    last = conn.execute(
        "SELECT id, ended_at, devices FROM thread_conversations WHERE user_id = ? AND thread_id = ? "
        "ORDER BY id DESC LIMIT 1", (user_id, thread_id)).fetchone()
    current: Optional[Dict[str, Any]] = dict(last) if last else None
    gap = GAP_HOURS * 3600.0
    for r in rows:
        if current is None or r["ts"] - current["ended_at"] >= gap:
            cur = conn.execute(
                "INSERT INTO thread_conversations (user_id, thread_id, started_at, ended_at, first_seq, last_seq) "
                "VALUES (?, ?, ?, ?, ?, ?)", (user_id, thread_id, r["ts"], r["ts"], r["seq"], r["seq"]))
            current = {"id": cur.lastrowid, "ended_at": r["ts"], "devices": ""}
        conn.execute(
            "INSERT OR IGNORE INTO thread_archive (seq, user_id, thread_id, conversation_id, ts, device, message, text) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (r["seq"], user_id, thread_id, current["id"], r["ts"], r["device"] or "", r["message"],
             message_text(_load(r["message"]))))
        current["devices"] = _devices(current["devices"] or "", r["device"] or "")
        current["ended_at"] = max(current["ended_at"], r["ts"])
        conn.execute(
            "UPDATE thread_conversations SET ended_at = ?, last_seq = MAX(last_seq, ?), messages = messages + 1, "
            "devices = ? WHERE id = ? AND user_id = ?",
            (current["ended_at"], r["seq"], current["devices"], current["id"], user_id))
    conn.execute("DELETE FROM thread_messages WHERE user_id = ? AND thread_id = ? AND seq <= ?",
                 (user_id, thread_id, int(upto_seq)))
    return len(rows)


# --- Reading ---------------------------------------------------------------------------

def _conv(row: Any) -> Dict[str, Any]:
    d = dict(row)
    return {"id": d["id"], "started_at": round(d["started_at"], 3), "ended_at": round(d["ended_at"], 3),
            "messages": d["messages"], "devices": [x for x in (d.get("devices") or "").split(",") if x],
            "summary": d.get("summary") or ""}


def conversations(user_id: str, before: Optional[int] = None, limit: int = 30) -> Dict[str, Any]:
    """A page of ``user_id``'s conversations, newest first:
    ``{"conversations", "before"}`` (``before``: the cursor of the next older
    page, None when there is none)."""
    limit = max(1, min(int(limit or 30), 100))
    sql = "SELECT * FROM thread_conversations WHERE user_id = ?"
    args: List[Any] = [user_id]
    if before is not None:
        sql += " AND id < ?"
        args.append(int(before))
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit + 1)
    with get_db_connection() as conn:
        rows = conn.execute(sql, args).fetchall()
    page = [_conv(r) for r in rows[:limit]]
    return {"conversations": page, "before": page[-1]["id"] if len(rows) > limit else None}


def conversation(user_id: str, conversation_id: int) -> Optional[Dict[str, Any]]:
    """One of ``user_id``'s conversations with its messages (only those with
    words: ``{seq, ts, device, role, text}``), or None."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM thread_conversations WHERE id = ? AND user_id = ?",
                           (int(conversation_id), user_id)).fetchone()
        if row is None:
            return None
        msgs = conn.execute(
            "SELECT seq, ts, device, message, text FROM thread_archive WHERE conversation_id = ? AND user_id = ? "
            "AND text != '' ORDER BY seq", (int(conversation_id), user_id)).fetchall()
    out = _conv(row)
    out["entries"] = [{"seq": m["seq"], "ts": round(m["ts"], 3), "device": m["device"],
                       "role": _load(m["message"]).get("role", ""), "text": m["text"]} for m in msgs]
    return out


def _queries(q: str) -> List[str]:
    """FTS5 queries for ``q``: every word (prefix match), then any word."""
    terms = search_terms(q)
    if not terms:
        return []
    every = " ".join(f'"{t}"*' for t in terms)
    return [every] if len(terms) == 1 else [every, " OR ".join(f'"{t}"*' for t in terms)]


def search_summaries(user_id: str, q: str, limit: int = 5) -> List[Dict[str, Any]]:
    """``user_id``'s conversations whose summary matches ``q``, best first."""
    for fts in _queries(q):
        with get_db_connection() as conn:
            rows = conn.execute(
                "SELECT c.* FROM thread_conversations_fts f JOIN thread_conversations c ON c.id = f.rowid "
                "WHERE thread_conversations_fts MATCH ? AND c.user_id = ? ORDER BY rank LIMIT ?",
                (fts, user_id, int(limit))).fetchall()
        if rows:
            return [_conv(r) for r in rows]
    return []


def search_messages(user_id: str, q: str, limit: int = 8) -> List[Dict[str, Any]]:
    """``user_id``'s archived messages whose words match ``q``, best first:
    ``{seq, ts, device, role, conversation_id, snippet}``."""
    for fts in _queries(q):
        with get_db_connection() as conn:
            rows = conn.execute(
                "SELECT a.seq, a.ts, a.device, a.conversation_id, a.message, "
                "snippet(thread_archive_fts, 0, '', '', '…', 24) AS snip "
                "FROM thread_archive_fts f JOIN thread_archive a ON a.seq = f.rowid "
                "WHERE thread_archive_fts MATCH ? AND a.user_id = ? ORDER BY rank LIMIT ?",
                (fts, user_id, int(limit))).fetchall()
        if rows:
            return [{"seq": r["seq"], "ts": round(r["ts"], 3), "device": r["device"],
                     "conversation_id": r["conversation_id"], "role": _load(r["message"]).get("role", ""),
                     "snippet": r["snip"]} for r in rows]
    return []


def search_conversations(user_id: str, q: str, limit: int = 20) -> List[Dict[str, Any]]:
    """``user_id``'s conversations matching ``q``: those whose summary matches
    first, then those with matching messages; each with ``match``
    (``summary`` / ``message``) and ``snippet``."""
    found: Dict[int, Dict[str, Any]] = {}
    for c in search_summaries(user_id, q, limit):
        found[c["id"]] = {**c, "match": "summary", "snippet": c["summary"]}
    if len(found) < limit:
        hits = search_messages(user_id, q, limit * 3)
        ids = [h["conversation_id"] for h in hits if h["conversation_id"] not in found]
        if ids:
            marks = ",".join("?" * len(set(ids)))
            with get_db_connection() as conn:
                rows = {r["id"]: r for r in conn.execute(
                    f"SELECT * FROM thread_conversations WHERE user_id = ? AND id IN ({marks})",
                    [user_id, *set(ids)]).fetchall()}
            for h in hits:
                cid = h["conversation_id"]
                if cid in found or cid not in rows or len(found) >= limit:
                    continue
                found[cid] = {**_conv(rows[cid]), "match": "message", "snippet": h["snippet"]}
    return list(found.values())


# A frame of others' words, and one around a connected app's words, as stored messages hold them.
_OTHERS = "%UNTRUSTED_TEXT%"
_APP = "%written by the connected app%"


def carried(user_id: str, conversation_ids: Sequence[int] = (), thread_id: str = "") -> Dict[Any, str]:
    """Whose words the model read in each of ``user_id``'s archived conversations (``conversation_ids``), and in
    the messages still in ``thread_id`` (key ``"live"``): ``"app"`` (a connected app's), ``"others"`` (other
    people's: a tool's result or a context that held a frame) or ``""``. Dana's words there may repeat them."""
    out: Dict[Any, str] = {}
    ids = sorted({int(i) for i in conversation_ids})
    with get_db_connection() as conn:
        if ids:
            marks = ",".join("?" * len(ids))
            for r in conn.execute(
                    f"SELECT conversation_id, MAX(message LIKE ?) AS app, MAX(message LIKE ?) AS others "
                    f"FROM thread_archive WHERE user_id = ? AND conversation_id IN ({marks}) GROUP BY conversation_id",
                    (_APP, _OTHERS, user_id, *ids)).fetchall():
                out[r["conversation_id"]] = "app" if r["app"] else "others" if r["others"] else ""
        if thread_id:
            r = conn.execute("SELECT MAX(message LIKE ?) AS app, MAX(message LIKE ?) AS others FROM thread_messages "
                             "WHERE user_id = ? AND thread_id = ?", (_APP, _OTHERS, user_id, thread_id)).fetchone()
            out["live"] = "app" if r and r["app"] else "others" if r and r["others"] else ""
    return out


def _snippet(text: str, terms: Sequence[str]) -> str:
    low = text.casefold()
    at = min((i for i in (low.find(t.casefold()) for t in terms) if i >= 0), default=0)
    start = max(0, at - SNIPPET_CHARS // 3)
    piece = text[start:start + SNIPPET_CHARS]
    return ("…" if start else "") + piece + ("…" if start + SNIPPET_CHARS < len(text) else "")


def search_live(user_id: str, thread_id: str, q: str, limit: int = 6) -> List[Dict[str, Any]]:
    """Messages still in ``user_id``'s thread (not archived yet) whose words
    hold ``q``'s words: those holding every word first, newest first among
    equals; ``{seq, ts, device, role, snippet}``."""
    terms = [t.casefold() for t in search_terms(q)]
    if not terms:
        return []
    with get_db_connection() as conn:
        rows = conn.execute("SELECT seq, ts, device, message FROM thread_messages WHERE user_id = ? AND thread_id = ?",
                            (user_id, thread_id)).fetchall()
    scored = []
    for r in rows:
        msg = _load(r["message"])
        text = message_text(msg)
        if not text:
            continue
        words = re.findall(r"\w+", text.casefold())
        n = sum(1 for t in terms if any(w.startswith(t) for w in words))
        if n:
            scored.append((n, r["ts"], {"seq": r["seq"], "ts": round(r["ts"], 3), "device": r["device"],
                                        "role": msg.get("role", ""), "snippet": _snippet(text, terms)}))
    scored.sort(key=lambda p: (-p[0], -p[1]))
    return [s[2] for s in scored[:limit]]


# --- Summaries -------------------------------------------------------------------------

def pending_summaries(user_id: str, limit: int = 3) -> List[Dict[str, Any]]:
    """``user_id``'s closed conversations whose summary is missing or behind
    their messages, oldest first. Closed: a newer conversation exists, or the
    thread's oldest message still kept is a gap later (or the thread is empty)."""
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT c.* FROM thread_conversations c WHERE c.user_id = ? AND c.summary_seq < c.last_seq "
            "AND c.summary_tries < ? AND (EXISTS (SELECT 1 FROM thread_conversations n WHERE n.user_id = c.user_id "
            "AND n.thread_id = c.thread_id AND n.id > c.id) OR COALESCE((SELECT MIN(m.ts) FROM thread_messages m "
            "WHERE m.user_id = c.user_id AND m.thread_id = c.thread_id), 1e18) - c.ended_at >= ?) "
            "ORDER BY c.id LIMIT ?", (user_id, SUMMARY_MAX_TRIES, GAP_HOURS * 3600.0, int(limit))).fetchall()
    return [{**_conv(r), "last_seq": r["last_seq"]} for r in rows]


def transcript(user_id: str, conversation_id: int) -> List[Dict[str, Any]]:
    """The words of one of ``user_id``'s conversations, in order:
    ``[{role, text, ts}]`` (empty for another user's id)."""
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT ts, message, text FROM thread_archive WHERE conversation_id = ? AND user_id = ? AND text != '' "
            "ORDER BY seq", (int(conversation_id), user_id)).fetchall()
    return [{"role": _load(r["message"]).get("role", ""), "text": r["text"], "ts": r["ts"]} for r in rows]


def set_summary(user_id: str, conversation_id: int, summary: str, upto_seq: int) -> None:
    """Store the summary of ``user_id``'s conversation (it covers messages up to ``upto_seq``)."""
    with get_db_connection() as conn:
        conn.execute("UPDATE thread_conversations SET summary = ?, summary_seq = ?, summary_tries = 0 "
                     "WHERE id = ? AND user_id = ?", (summary.strip(), int(upto_seq), int(conversation_id), user_id))
        conn.commit()


def summary_failed(user_id: str, conversation_id: int) -> None:
    """Count a failed summary of ``user_id``'s conversation (after
    ``SUMMARY_MAX_TRIES`` it is left without one)."""
    with get_db_connection() as conn:
        conn.execute("UPDATE thread_conversations SET summary_tries = summary_tries + 1 WHERE id = ? AND user_id = ?",
                     (int(conversation_id), user_id))
        conn.commit()


# --- Deleting --------------------------------------------------------------------------

def _delete(conn: sqlite3.Connection, user_id: str, where: str, args: Sequence[Any]) -> int:
    ids = [r["id"] for r in conn.execute(f"SELECT id FROM thread_conversations WHERE user_id = ? AND {where}",
                                         (user_id, *args)).fetchall()]
    for cid in ids:
        conn.execute("DELETE FROM thread_archive WHERE conversation_id = ? AND user_id = ?", (cid, user_id))
        conn.execute("DELETE FROM thread_conversations WHERE id = ? AND user_id = ?", (cid, user_id))
    return len(ids)


def delete_conversation(user_id: str, conversation_id: int) -> bool:
    """Delete one of ``user_id``'s conversations with its messages."""
    with get_db_connection() as conn:
        n = _delete(conn, user_id, "id = ?", (int(conversation_id),))
        conn.commit()
    return n > 0


def delete_all(conn: sqlite3.Connection, user_id: str) -> int:
    """Delete every archived conversation of ``user_id`` (inside the caller's
    transaction). Returns how many."""
    return _delete(conn, user_id, "1 = 1", ())


def expire(user_id: str, before_ts: float) -> int:
    """Delete ``user_id``'s conversations that ended before ``before_ts`` (the
    retention setting). Returns how many."""
    with get_db_connection() as conn:
        n = _delete(conn, user_id, "ended_at < ?", (float(before_ts),))
        conn.commit()
    return n
