"""WhatsApp voice notes' transcripts in the Inbox (docs/notifications.md, "Voice notes").

The ``whatsapp`` addon transcribes an incoming 1:1 voice note and announces
the message (``whatsapp.message.received``) with its ``transcript``. Here the
transcript goes in one place: on the phone's own WhatsApp notification of that
voice note (``notifications.transcript``, shown with the row, read by the
triage and the summaries, and the row triaged again with it), plus one phone
notification carrying it (``notify``, tagged by the message so a redelivery
replaces it; it waits while the user sleeps). The phone's notification often
arrives a moment after the transcript: the transcript then waits
:data:`PENDING_SECONDS` (in memory) and :func:`attach_pending` puts it on the
row when the batch brings it.

A row matches when it is of a voice note (:data:`VOICE`) in the same chat: the same
number or person, or the very name the chat goes by, posted in the last
:data:`MATCH_MINUTES` without a transcript, the newest first. None that is
surely it, none gets it: what somebody said must never stand under another's name.
"""
from __future__ import annotations

import datetime
import logging
import re
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional

from core import clock, shade
from core.db import connection
from core.users import User
from addons.phone import parties, push
from addons.phone.notifications import messages, processing
from addons.phone.notifications.whatsapp import PACKAGES

logger = logging.getLogger(__name__)

PENDING_SECONDS = 600
MATCH_MINUTES = 10
# A voice note as WhatsApp shows it, in any language: the microphone, or how long it is.
VOICE = re.compile(r"🎤|\(\d{1,2}:\d{2}\)")

# user id → transcripts waiting for their notification row: {message_id, chat, chat_id, transcript, at (monotonic)}
_pending: Dict[str, List[Dict[str, Any]]] = {}


def _candidates(conn, user: User, since: str) -> List[Dict[str, Any]]:
    marks = ",".join("?" * len(PACKAGES))
    return [dict(r) for r in conn.execute(
        f"SELECT id, sender, title, text, is_group, messages, person_id, triage_status FROM notifications WHERE user_id = ? AND package IN ({marks}) "
        "AND source = 'phone' AND is_group = 0 AND transcript IS NULL AND posted_at >= ? ORDER BY posted_at DESC",
        (user.id, *PACKAGES, since)).fetchall()]


def _same_chat(user: User, row: Mapping[str, Any], chat: str, chat_id: str) -> bool:
    if chat and chat in (row["sender"], row["title"]):
        return True
    if not chat_id:
        return False
    wrote = parties.of_chat(user, "whatsapp", chat_id, chat)
    shown = parties.party(user, row["sender"] or row["title"] or "", person_id=row["person_id"] or "")
    return parties.same({"person_id": shown.person_id, "phone": shown.phone, "who_key": shown.who_key}, wrote)


def attach(user: User, chat: str, transcript: str, only: Optional[Iterable[str]] = None, chat_id: str = "") -> Optional[str]:
    """Put ``transcript`` on ``user``'s WhatsApp notification of a voice note in ``chat`` (one of
    ``only`` when given); its id, or None when no row matches. A row already
    triaged is triaged again with the transcript."""
    since = (clock.now() - datetime.timedelta(minutes=MATCH_MINUTES)).isoformat(timespec="seconds")
    with connection() as conn:
        rows = _candidates(conn, user, since)
        if only is not None:
            keep = set(only)
            rows = [r for r in rows if r["id"] in keep]
        pick = next((r for r in rows if VOICE.search(messages.new_text(r)) and _same_chat(user, r, chat, chat_id)), None)
        if pick is None:
            return None
        conn.execute("UPDATE notifications SET transcript = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? "
                     "AND user_id = ?", (transcript[:4000], pick["id"], user.id))
        conn.commit()
    if pick.get("triage_status") != "pending":
        processing.queue(user, [pick["id"]])
    return pick["id"]


def ref(chat_id: str) -> str:
    """What the notification of a chat's voice message is about: it goes when the user writes there."""
    return f"voice:{chat_id}" if chat_id else ""


async def on_message(user: User, data: Mapping[str, Any]) -> Optional[str]:
    """The ``whatsapp.message.received`` handler for voice notes: the transcript
    on its Inbox row (now or when the row arrives) and in one phone
    notification. Returns the row's id when it was found now."""
    transcript = str(data.get("transcript") or "").strip()
    if not transcript or data.get("from_me") or data.get("is_group"):
        return None
    chat = str(data.get("chat") or data.get("sender") or "").strip()
    message_id, chat_id = str(data.get("message_id") or ""), str(data.get("chat_id") or "")
    nid = attach(user, chat, transcript, chat_id=chat_id)
    if nid is None:
        waiting = [p for p in _pending.get(user.id, []) if time.monotonic() - p["at"] < PENDING_SECONDS]
        waiting.append({"message_id": message_id, "chat": chat, "chat_id": chat_id, "transcript": transcript, "at": time.monotonic()})
        _pending[user.id] = waiting
    title, tag = f"{chat}: voice message" if chat else "Voice message", f"wa_voice_{message_id}"
    to = shade.route(user, about="phone.voice", label="What a voice message says", hours=12, ref=ref(chat_id),
                     data={"title": title, "text": transcript, "tag": tag})
    if to.lane != shade.OFF:
        await push.notify(user, title, transcript, tag=tag, channel="messages", wait_while_asleep=True, lane=to.lane, need=to.need)
    return nid


def attach_pending(user: User, new_ids: List[str]) -> int:
    """Put waiting transcripts on ``user``'s just-ingested rows ``new_ids``. Returns how many."""
    waiting = [p for p in _pending.get(user.id, []) if time.monotonic() - p["at"] < PENDING_SECONDS]
    if not waiting or not new_ids:
        _pending.pop(user.id, None) if not waiting else None
        return 0
    done = 0
    left: List[Dict[str, Any]] = []
    for p in waiting:
        if attach(user, p["chat"], p["transcript"], only=new_ids, chat_id=p["chat_id"]):
            done += 1
        else:
            left.append(p)
    _pending[user.id] = left
    return done
