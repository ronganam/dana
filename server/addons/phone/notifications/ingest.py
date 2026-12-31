"""Batch ingest from a user's phone: validation, OTP redaction, loop guards,
dedupe per user (``content_hash``) and the shade's removals.

The Android ``NotificationListenerService`` batches what the phone shows
(minus denied apps, OTPs redacted) to ``POST /api/notifications/batch``
together with removals from the shade (``{key, reason}``); everything is
stored for the user whose token sent it. The same content on two people's
phones is two rows, one each. A chat's row keeps which messages it brought
(:mod:`.messages`), and the same words written again are a new row. Each new row is emitted as
``phone.notification.received`` (``phone.email.received`` from an email app;
addons/phone/event_types.py); a WhatsApp voice note's transcript that came
first is put on its row (:mod:`.voice`). A notification the user opened or
swiped away is a sign they are looking at the phone (``core.wake.note_active``).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import datetime
import uuid
from typing import Any, Dict, Iterable, List, Optional

from core import clock, wake
from core.db import connection
from core.text import redact_otp as redact
from core.users import User
from addons.phone import event_types
from addons.phone.notifications import messages, voice
from addons.phone.notifications.whatsapp import PACKAGES as WHATSAPP_PACKAGES
from addons.phone.notifications.values import ESCALATION_PREFIX, MAX_BATCH, posted_iso, s

logger = logging.getLogger(__name__)

# Our own notifications and the escalation re-posts must never loop back in.
# The app and its .kiosk / .tv flavors (a prefix), and the app built before the
# rename, while a phone still has it installed beside the new one.
_OWN_PACKAGES = ("io.github.ronganam.dana", "app.ganam.assistant")


def content_hash(n: Dict[str, Any]) -> str:
    raw = "\x1f".join([n.get("package") or "", n.get("title") or "", n.get("text") or "",
                       n.get("sender") or "", n.get("conversation") or ""])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def normalize_item(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Validate one posted notification; None when it should be dropped."""
    if not isinstance(raw, dict):
        return None
    package = s(raw.get("package"), 200)
    if not package or package.startswith(_OWN_PACKAGES):
        return None
    title = redact(s(raw.get("title"), 500))
    text = redact(s(raw.get("big_text") or raw.get("text")))
    if not title and not text:
        return None
    if title.startswith(ESCALATION_PREFIX) or text.startswith(ESCALATION_PREFIX):
        return None
    n = {
        "device_key": s(raw.get("key"), 500) or None,
        "package": package,
        "app_name": s(raw.get("app_name"), 200) or package,
        "title": title,
        "text": text,
        "sub_text": redact(s(raw.get("sub_text"), 500)),
        "sender": s(raw.get("sender"), 200),
        "conversation": s(raw.get("conversation"), 200),
        "is_group": 1 if raw.get("is_group") else 0,
        "android_category": s(raw.get("category"), 50) or None,
        "channel": s(raw.get("channel"), 200) or None,
        "posted_at": posted_iso(raw.get("posted_at")),
        "actions": _actions(raw.get("actions")),
        "chat_key": s(raw.get("chat_key"), 200),
        "told": messages.clean(raw.get("messages")),
    }
    n["content_hash"] = content_hash(n)
    return n


def _actions(raw) -> Optional[str]:
    """The notification's buttons: [{"title", "reply"}] (max 6), as JSON."""
    if not isinstance(raw, list):
        return None
    out = []
    for a in raw[:6]:
        if isinstance(a, dict) and s(a.get("title"), 60):
            out.append({"title": s(a.get("title"), 60), "reply": bool(a.get("reply"))})
    return json.dumps(out, ensure_ascii=False) if out else None


def _earlier(conn: sqlite3.Connection, user: User, n: Dict[str, Any]) -> List[sqlite3.Row]:
    """The last rows of the shade entry ``n`` is a new version of, newest first."""
    if not n["device_key"]:
        return []
    return conn.execute("SELECT text, messages, status, removed_at FROM notifications WHERE user_id = ? AND device_key = ? AND package = ? "
                        "AND source = 'phone' ORDER BY posted_at DESC, rowid DESC LIMIT 20",
                        (user.id, n["device_key"], n["package"])).fetchall()


def _written_again(n: Dict[str, Any], earlier: List[sqlite3.Row]) -> bool:
    """A chat's notification with words a stored row has already is a new message all the same: the phone says it was
    written later, or (an app that does not say) the chat was cleared before this was posted."""
    if any(m["ts"] for m in n["told"]) and any(m.get("ts") for r in earlier for m in messages.loads(r["messages"]) or []):
        return bool(messages.brought(n, n["told"], earlier))
    if not n["sender"] or not earlier or earlier[0]["status"] == "active" or not earlier[0]["removed_at"]:
        return False
    return datetime.datetime.fromisoformat(n["posted_at"]) > datetime.datetime.fromisoformat(posted_iso(earlier[0]["removed_at"]))


def ingest(user: User, posted: Iterable[Dict[str, Any]], removed: Iterable[Dict[str, Any]] = ()) -> Dict[str, Any]:
    """Store ``user``'s new notifications and apply their shade's removals. Returns ids to triage."""
    new_ids: List[str] = []
    new_rows: List[Dict[str, Any]] = []
    duplicates = dropped = 0
    items = list(posted or [])[:MAX_BATCH]
    named: set = set()
    with connection() as conn:
        for raw in items:
            n = normalize_item(raw)
            if not n:
                dropped += 1
                continue
            if n["app_name"] != n["package"] and n["package"] not in named:
                # Older app versions couldn't read other apps' labels.
                named.add(n["package"])
                conn.execute("UPDATE notifications SET app_name = ? WHERE package = ? AND app_name = package "
                             "AND user_id = ?", (n["app_name"], n["package"], user.id))
            earlier = _earlier(conn, user, n) if n["sender"] else []
            again = _written_again(n, earlier)
            if again:
                n["content_hash"] = hashlib.sha256(f"{n['content_hash']}\x1f{n['posted_at']}".encode()).hexdigest()
            existing = conn.execute("SELECT id, device_key FROM notifications WHERE content_hash = ? AND user_id = ?",
                                    (n["content_hash"], user.id)).fetchone()
            if existing:
                duplicates += 1
                if n["device_key"] and existing["device_key"] != n["device_key"]:
                    # scoped: the row found by content_hash AND user_id above
                    conn.execute("UPDATE notifications SET device_key = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                                 (n["device_key"], existing["id"]))
                if n["actions"]:
                    # scoped: the row found by content_hash AND user_id above
                    conn.execute("UPDATE notifications SET actions = ? WHERE id = ?", (n["actions"], existing["id"]))
                continue
            nid = str(uuid.uuid4())
            found = messages.brought(n, n["told"], earlier) if n["sender"] else None
            if again and not found:  # the very same words, by an app that does not say when
                found = [{"ts": 0, "sender": n["sender"], "text": n["text"]}]
            n["messages"] = None if found is None else json.dumps(found, ensure_ascii=False)
            if n["device_key"]:
                # Same shade entry with new content (a chat getting another
                # message): the older version leaves the Inbox but is kept.
                conn.execute(
                    "UPDATE notifications SET status = 'archived', removed_reason = 'updated', removed_at = ?, "
                    "updated_at = CURRENT_TIMESTAMP WHERE device_key = ? AND package = ? AND status = 'active' "
                    "AND user_id = ?", (n["posted_at"], n["device_key"], n["package"], user.id))
            conn.execute(
                """INSERT INTO notifications (id, user_id, device_key, package, app_name, title, text, sub_text, sender,
                       conversation, is_group, android_category, channel, posted_at, content_hash, actions, messages, chat_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (nid, user.id, n["device_key"], n["package"], n["app_name"], n["title"], n["text"], n["sub_text"],
                 n["sender"], n["conversation"], n["is_group"], n["android_category"], n["channel"],
                 n["posted_at"], n["content_hash"], n["actions"], n["messages"], n["chat_key"]),
            )
            new_ids.append(nid)
            new_rows.append({**n, "id": nid})
        cleared = _apply_removals(conn, user, removed or [])
        conn.commit()
    # A chat's notification posted again with nothing new in it (a reply from the shade, an edit) is no news.
    event_types.announce_notifications(user, [r for r in new_rows if r["messages"] != "[]"])
    voice.attach_pending(user, [r["id"] for r in new_rows if r["package"] in WHATSAPP_PACKAGES and not r["is_group"]])
    return {"accepted": len(new_ids), "duplicates": duplicates, "dropped": dropped,
            "removed": cleared, "ids": new_ids}


# Android NotificationListenerService REASON_* → what the user did.
_REASONS = {"click": "opened", "cancel": "swiped", "cancel_all": "swiped", "app": "app", "dana": "dana",
            "timeout": "timeout", "snoozed": "snoozed", "other": "other"}


def _apply_removals(conn: sqlite3.Connection, user: User, removed: Iterable[Dict[str, Any]]) -> int:
    n = 0
    for r in list(removed)[:MAX_BATCH]:
        if not isinstance(r, dict) or not r.get("key"):
            continue
        reason = _REASONS.get(s(r.get("reason"), 30).lower(), "other")
        if reason == "snoozed":
            continue  # the user snoozed it; it comes back to the shade by itself
        if reason == "other" and r.get("code") is not None:
            logger.info("Notification removed with unmapped Android reason %s", s(r.get("code"), 10))
        when = posted_iso(r.get("at")) if r.get("at") else clock.now().isoformat(timespec="seconds")
        if reason in ("opened", "swiped"):
            wake.note_active(user, datetime.datetime.fromisoformat(when).astimezone(datetime.timezone.utc))
        if reason in ("opened", "swiped", "dana"):
            cur = conn.execute(
                "UPDATE notifications SET status = 'dismissed', removed_reason = ?, removed_at = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE device_key = ? AND status = 'active' AND user_id = ?",
                (reason, when, s(r["key"], 500), user.id))
        elif reason == "app":
            # The app cleared it: nearly always because the user read it there
            # (on this phone or another device), and chat apps often cancel
            # their own notification a moment before the system logs the tap.
            # Out of the Inbox, kept (archived, searchable, restorable).
            cur = conn.execute(
                "UPDATE notifications SET status = 'archived', removed_reason = 'app', removed_at = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE device_key = ? AND status = 'active' AND user_id = ?",
                (when, s(r["key"], 500), user.id))
        else:
            # Timed out (or unknown): gone from the shade but still unread in
            # the Inbox — only remember why.
            cur = conn.execute(
                "UPDATE notifications SET removed_reason = COALESCE(removed_reason, ?), removed_at = COALESCE(removed_at, ?), "
                "updated_at = CURRENT_TIMESTAMP WHERE device_key = ? AND status = 'active' AND user_id = ?",
                (reason, when, s(r["key"], 500), user.id))
        n += cur.rowcount
    return n
