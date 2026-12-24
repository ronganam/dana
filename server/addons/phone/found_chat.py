"""In which chat a message that only the phone's own notification told of was written (docs/notifications.md, "Prepared
answers"): the add-on that has the user's account of the app finds that very message there (``chat_of_message``)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Mapping

from core.addons import registry
from core.users import User
from addons.phone import draft_block, loops

logger = logging.getLogger(__name__)

FIND = "chat_of_message"
SECONDS = 20.0


async def with_chat(user: User, n: Mapping[str, Any], decision: Mapping[str, Any]) -> Dict[str, Any]:
    """The judged notification ``n``, with the chat of its message (``chat_channel``, ``chat_id``, ``message_id``) when it
    may be a question to the user and one of their accounts has it; ``from_dana``: it is Dana's own bot speaking."""
    n = dict(n)
    if (n.get("source") or "phone") != "phone" or draft_block.chat_of(n)["chat_id"] \
            or not loops.is_question(n, decision, in_chat=True) or loops.has_other_source(user, n):
        return n
    for hook in registry.providers(FIND, user):
        try:
            found = await asyncio.wait_for(hook.func(user, str(n.get("sender") or ""), str(n.get("text") or ""), str(n.get("posted_at") or "")), SECONDS)
        except Exception as e:
            logger.info(f"Where a message of user {user.id} was written is not known: {type(e).__name__}")
            continue
        if found and found.get("from_dana"):
            return {**n, "from_dana": True}
        if found:
            return {**n, "chat_channel": registry.source_of(hook), "chat_id": found["chat_id"], "message_id": found["message_id"]}
    return n
