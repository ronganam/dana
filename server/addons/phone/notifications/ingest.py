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
from typing import Any, Dict, Iterable, List, Optional, Set

from core import clock, wake
from core.db import connection
from core.text import redact_otp as redact
from core.users import User
from addons.phone import event_types
from addons.phone.notifications import messages, voice
from addons.phone.notifications.whatsapp import PACKAGES as WHATSAPP_PACKAGES
from addons.phone.notifications.values import ESCALATION_PREFIX, MAX_BATCH, clean_ids, posted_iso, s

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


# What the user closed is over at once. Apps cancel an entry and post the very same one again right away: it is a new
# event only this long after one the app closed.
_USER_CLOSED = ("opened", "swiped", "dana")
APP_REPOST = datetime.timedelta(minutes=5)


def _when(value: Any) -> datetime.datetime:
    return datetime.datetime.fromisoformat(posted_iso(value))


def _last_same(conn: sqlite3.Connection, user: User, n: Dict[str, Any]) -> Optional[sqlite3.Row]:
    """The newest row with the very content of ``n`` (not a chat)."""
    return conn.execute("SELECT id, device_key, status, removed_reason, removed_at, posted_at FROM notifications "
                        "WHERE user_id = ? AND source = 'phone' AND package = ? AND title = ? AND text = ? "
                        "AND COALESCE(sender, '') = '' AND COALESCE(conversation, '') = ? ORDER BY rowid DESC LIMIT 1",
                        (user.id, n["package"], n["title"], n["text"], n["conversation"])).fetchone()


def _happened_again(n: Dict[str, Any], last: sqlite3.Row, removed: List[Dict[str, Any]]) -> bool:
    """Whether ``n``, no chat's, tells of a new event (a second missed call) in the words of ``last``: it was posted
    after that one was closed, in Dana or by a removal of this batch. While ``last`` is active, it is the same one
    posted again. Posted no later than ``last`` it is that one too, whatever the phone's clock says beside the server's."""
    if _when(n["posted_at"]) <= _when(last["posted_at"]):
        return False
    if last["status"] != "active":
        closed = [(last["removed_reason"], _when(last["removed_at"]))] if last["removed_at"] else []
    else:
        closed = [(_REASONS.get(s(r.get("reason"), 30).lower()), _when(r["at"])) for r in removed
                  if r.get("at") and s(r["key"], 500) == last["device_key"] and _when(r["at"]) >= _when(last["posted_at"])]
        closed = [(reason, at) for reason, at in closed if reason in (*_USER_CLOSED, "app")]  # the others leave it active
    return any(_when(n["posted_at"]) > at + (datetime.timedelta() if reason in _USER_CLOSED else APP_REPOST)
               for reason, at in closed)


def _with_time(n: Dict[str, Any]) -> str:
    return hashlib.sha256(f"{n['content_hash']}\x1f{n['posted_at']}".encode()).hexdigest()


def ingest(user: User, posted: Iterable[Dict[str, Any]], removed: Iterable[Dict[str, Any]] = (),
           active_keys: Iterable[str] = ()) -> Dict[str, Any]:
    """Store ``user``'s new notifications and apply their shade's removals (``active_keys``: what is in the shade
    now). Returns ids to triage."""
    gone = [r for r in list(removed or [])[:MAX_BATCH] if isinstance(r, dict) and r.get("key")]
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
                n["content_hash"] = _with_time(n)
            same_hash = "SELECT id, device_key, status FROM notifications WHERE content_hash = ? AND user_id = ?"
            existing = conn.execute(same_hash, (n["content_hash"], user.id)).fetchone()
            # By its words, also when none has the hash: the first row with them may be purged, a later one's has its time.
            last = None if n["sender"] else _last_same(conn, user, n)
            if last and _happened_again(n, last, gone):
                n["content_hash"] = _with_time(n)
                existing = conn.execute(same_hash, (n["content_hash"], user.id)).fetchone()
            elif last:
                existing = last
            if existing:
                duplicates += 1
                # Only an active row: a closed one would take the new entry out of the shade (shade.keys_to_cancel).
                if n["device_key"] and existing["device_key"] != n["device_key"] and existing["status"] == "active":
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
        cleared = _apply_removals(conn, user, gone, set(clean_ids(active_keys, 500)))
        conn.commit()
    # A chat's notification posted again with nothing new in it (a reply from the shade, an edit) is no news.
    event_types.announce_notifications(user, [r for r in new_rows if r["messages"] != "[]"])
    voice.attach_pending(user, [r["id"] for r in new_rows if r["package"] in WHATSAPP_PACKAGES and not r["is_group"]])
    return {"accepted": len(new_ids), "duplicates": duplicates, "dropped": dropped,
            "removed": cleared, "ids": new_ids}


# Android NotificationListenerService REASON_* → what the user did.
_REASONS = {"click": "opened", "cancel": "swiped", "cancel_all": "swiped", "app": "app", "dana": "dana",
            "timeout": "timeout", "snoozed": "snoozed", "other": "other"}


def _apply_removals(conn: sqlite3.Connection, user: User, removed: List[Dict[str, Any]], in_shade: Set[str]) -> int:
    """Close what left the shade. A removal that says when (``at``) is of what was there then: never of an entry posted
    later under the same key, nor of a key that is in the shade now (cancelled and posted anew in the same second)."""
    n = 0
    for r in removed:
        reason = _REASONS.get(s(r.get("reason"), 30).lower(), "other")
        if reason == "snoozed":
            continue  # the user snoozed it; it comes back to the shade by itself
        if reason == "other" and r.get("code") is not None:
            logger.info("Notification removed with unmapped Android reason %s", s(r.get("code"), 10))
        when = posted_iso(r.get("at")) if r.get("at") else clock.now().isoformat(timespec="seconds")
        if reason in ("opened", "swiped"):
            wake.note_active(user, datetime.datetime.fromisoformat(when).astimezone(datetime.timezone.utc))
        if r.get("at") and s(r["key"], 500) in in_shade:
            continue
        # What a removal without a time closes: whatever the key has now.
        until = when if r.get("at") else "9999-12-31T00:00:00"
        if reason in _USER_CLOSED:
            cur = conn.execute(
                "UPDATE notifications SET status = 'dismissed', removed_reason = ?, removed_at = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE device_key = ? AND status = 'active' AND user_id = ? "
                "AND datetime(posted_at) <= datetime(?)", (reason, when, s(r["key"], 500), user.id, until))
        elif reason == "app":
            # The app cleared it: nearly always because the user read it there
            # (on this phone or another device), and chat apps often cancel
            # their own notification a moment before the system logs the tap.
            # Out of the Inbox, kept (archived, searchable, restorable).
            cur = conn.execute(
                "UPDATE notifications SET status = 'archived', removed_reason = 'app', removed_at = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE device_key = ? AND status = 'active' AND user_id = ? "
                "AND datetime(posted_at) <= datetime(?)", (when, s(r["key"], 500), user.id, until))
        else:
            # Timed out (or unknown): gone from the shade but still unread in
            # the Inbox — only remember why.
            cur = conn.execute(
                "UPDATE notifications SET removed_reason = COALESCE(removed_reason, ?), removed_at = COALESCE(removed_at, ?), "
                "updated_at = CURRENT_TIMESTAMP WHERE device_key = ? AND status = 'active' AND user_id = ? "
                "AND datetime(posted_at) <= datetime(?)", (reason, when, s(r["key"], 500), user.id, until))
        n += cur.rowcount
    return n
