"""In which chat a message that only the phone's own notification told of was written (docs/notifications.md, "Which
chat it is").

A chat app's notification carries the chat's own id (its shortcut, or its place in the shade). The add-on that has the
user's account of the app says whether it is a chat of theirs (``notified_chat``): then the row keeps it
(:func:`identify`), and who wrote is known by the chat, whatever the app calls them. Without it, that add-on looks for the
very message in the chats of that name, when it may be a question (``chat_of_message``)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Mapping

from core.addons import registry
from core.db import connection
from core.users import User
from addons.phone import draft_block, loops

logger = logging.getLogger(__name__)

FIND = "chat_of_message"
KNOW = "notified_chat"
SECONDS = 20.0
KNOW_SECONDS = 8.0  # the triage waits for it


async def identify(user: User, rows: List[Dict[str, Any]]) -> None:
    """Which chat of ``user``'s each of these new phone notifications is of, kept on the row (``chat_channel``,
    ``chat_id``) and on the earlier ones of the same shade entry, whose person is then looked up by it."""
    hooks = registry.providers(KNOW, user)
    for n in rows:
        if (n.get("source") or "phone") != "phone" or n.get("chat_channel") or n.get("is_group") or not n.get("sender") or not n.get("device_key"):
            continue
        for hook in hooks:
            try:
                chat_id = await asyncio.wait_for(hook.func(user, n["package"], n["device_key"], n.get("chat_key") or ""), KNOW_SECONDS)
            except Exception as e:
                logger.info(f"Which chat a notification of user {user.id} is of is not known: {type(e).__name__}")
                continue
            if not chat_id:
                continue
            n["chat_channel"], n["chat_id"] = registry.source_of(hook), chat_id
            with connection() as conn:
                conn.execute("UPDATE notifications SET chat_channel = ?, chat_id = ?, person_id = NULLIF(person_id, '') WHERE user_id = ? "
                             "AND device_key = ? AND package = ? AND source = 'phone'",
                             (n["chat_channel"], chat_id, user.id, n["device_key"], n["package"]))
                conn.commit()
            break


async def with_chat(user: User, n: Mapping[str, Any], decision: Mapping[str, Any]) -> Dict[str, Any]:
    """The judged notification ``n``, with the chat of its message (``chat_channel``, ``chat_id``, ``message_id``) when it
    may be a question to the user and one of their accounts has it; ``from_dana``: it is Dana's own bot speaking."""
    n = dict(n)
    if (n.get("source") or "phone") != "phone" or draft_block.chat_of(n)["message_id"] \
            or not loops.is_question(n, decision, in_chat=True) or loops.has_other_source(user, n):
        return n
    known = draft_block.chat_of(n)
    for hook in registry.providers(FIND, user):
        if known["channel"] and registry.source_of(hook) != known["channel"]:
            continue
        there = {"chat_id": known["chat_id"]} if known["chat_id"] else {}
        try:
            found = await asyncio.wait_for(hook.func(user, str(n.get("sender") or ""), str(n.get("text") or ""), str(n.get("posted_at") or ""), **there), SECONDS)
        except Exception as e:
            logger.info(f"Where a message of user {user.id} was written is not known: {type(e).__name__}")
            continue
        if found and found.get("from_dana"):
            return {**n, "from_dana": True}
        if found:
            return {**n, "chat_channel": registry.source_of(hook), "chat_id": found["chat_id"], "message_id": found["message_id"]}
    return n
