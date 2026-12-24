"""A loop's prepared answer as the clients draw it (docs/now.md, "The draft block"), and what a loop keeps of the chat
its answer goes to (addons/phone/loops.py, addons/phone/drafts.py)."""
from __future__ import annotations

import datetime
from typing import Any, Dict, Mapping, Optional

from core import cards, clock
from core.db import get_db_connection
from core.users import User

CHANNELS = {"whatsapp": "WhatsApp", "telegram": "Telegram", "gmail": "Gmail"}  # those an answer can be sent on


def message_key(message_id: Any) -> str:
    """A message's id to compare by: WhatsApp's without the chat in it, which one chat can write in two ways
    (``false_972…@c.us_3EB0`` and ``false_123@lid_3EB0`` → ``3EB0``); any other as it is."""
    value = str(message_id or "").strip()
    return value.rsplit("_", 1)[-1] if "@" in value and "_" in value else value


def chat_of(n: Mapping[str, Any]) -> Dict[str, str]:
    """Where an answer to the notification ``n`` goes: ``{channel, chat_id, message_id}``, all "" for a group and for the
    phone's own notification (it names no chat, and none is guessed from a name), unless the message was found in the
    user's own account of that app (``chat_channel``: addons/phone/found_chat.py)."""
    channel, chat_id = str(n.get("chat_channel") or n.get("source") or ""), str(n.get("chat_id") or "").strip()
    if n.get("is_group") or channel not in CHANNELS or not chat_id or is_group(channel, chat_id):
        return {"channel": "", "chat_id": "", "message_id": ""}
    return {"channel": channel, "chat_id": chat_id, "message_id": message_key(n.get("message_id"))}


def is_group(channel: str, chat_id: str) -> bool:
    """Not one person's chat (a WhatsApp group, channel or status; a Telegram group or channel)."""
    if channel == "whatsapp":
        return not chat_id.endswith(("@c.us", "@lid", "@s.whatsapp.net"))
    return channel == "telegram" and chat_id.startswith("-")


def forget_all(user: User) -> None:
    """Delete ``user``'s prepared answers that were not sent (Phone or "Prepare answers" is off)."""
    with get_db_connection() as conn:
        conn.execute("UPDATE phone_loops SET draft = '', draft_for = NULL WHERE user_id = ? AND draft_for IS NOT NULL "
                     "AND state IN ('open', 'snoozed')", (user.id,))
        conn.commit()


def ready(row: Mapping[str, Any]) -> bool:
    """The loop ``row`` has a prepared answer to its newest message, not sent."""
    return bool(row["draft"] and row["channel"] and row["chat_id"] and not row["sent_at"]
                and row["draft_for"] == row["message_id"] and row["state"] in ("open", "snoozed"))


def block(row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The ``draft`` block of the loop ``row`` (None without a prepared answer)."""
    if not ready(row):
        return None
    d = cards.loads(row["draft"], {})
    made = datetime.datetime.fromisoformat(row["draft_at"]).astimezone(clock.get_timezone())
    return {"type": "draft", "loop_id": row["id"], "to": d.get("to") or row["who"], "app": CHANNELS[row["channel"]],
            "made_at": made.isoformat(timespec="seconds"), "options": d.get("options") or [], "missing": d.get("missing") or [],
            "note": d.get("note") or ""}
