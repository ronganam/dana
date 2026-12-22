"""``draft_as_me``: a message written the way the user writes, for them to pick; the ordinary send tools send it."""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List

from core.addons import Connection, DraftAsk, registry
from core.text import untrusted
from core.users import User
from addons.style import compose, store, words
from addons.style.addon import addon

logger = logging.getLogger(__name__)

THREAD = "chat_thread"
READ = 40                   # the latest messages read of the chat; the user's own among them are ``own``
SHOWN = 12
READ_SECONDS = 25.0
SEND_WITH = {"whatsapp": "send_whatsapp_message", "telegram": "send_telegram_message", "gmail": "reply_to_email or send_email"}


async def find_thread(user: User, channel: str, to: str) -> Dict[str, Any]:
    """The chat ``to`` names on ``channel`` ("" = the first of the user's channels that has it), with
    ``channel`` and its latest ``messages`` (None: not readable now).

    Raises:
        ValueError: no such chat, or several match (a sentence for the user).
    """
    hooks = {registry.source_of(h): h for h in registry.providers(THREAD, user)}
    order = [channel] if channel else (["gmail"] if "@" in to and re.search(r"@[\w-]+\.\w", to)
                                       and not to.endswith(("@c.us", "@g.us", "@lid")) else list(compose.CHANNELS))
    said: List[str] = []
    for name in order:
        hook = hooks.get(name)
        if hook is None:
            continue
        try:
            found = await asyncio.wait_for(hook.func(user, to, READ), READ_SECONDS)
        except ValueError as e:
            said.append(str(e))
            continue
        except Exception as e:
            logger.warning(f"draft_as_me: {name} could not be read for user {user.id}: {type(e).__name__}: {e}")
            said.append(f"{name.capitalize()} could not be read now.")
            continue
        if found:
            return {"channel": name, **found}
    raise ValueError(" ".join(said) or f"{(channel or 'No messaging add-on').capitalize()} is not connected.")


def ask_from(user: User, found: Dict[str, Any], about: str) -> DraftAsk:
    """The writer's request: the thread, and as ``own`` the user's words in this same chat (not Dana's drafts)."""
    rows = found.get("messages") or []
    drafted = store.drafted(user)
    own = [m["text"] for m in rows if m["from_me"] and words.own_words(m["text"]) and words.digest(m["text"]) not in drafted]
    thread = [(compose.ME if m["from_me"] else m["sender"] or found["name"], m["text"]) for m in rows[-SHOWN:]]
    return DraftAsk(found["channel"], found["name"], found["to_key"], about, tuple(thread), tuple(own[-compose.OWN_MESSAGES:]))


@addon.tool(untrusted_result=True)
async def draft_as_me(conn: Connection, to: str, about: str, channel: str = "") -> str:
    """Write a message the way the user writes, for them to approve: when they ask to write to or answer
    someone and didn't give the exact words. Reads the chat's latest messages itself. Sends nothing: after
    the user picks, send the text with the ordinary send tool.

    Args:
        to: Who it is to: a contact or group name, a chat ID, or an email address.
        about: What the message should say or do, with every fact the user gave (times, places, yes or no).
        channel: 'whatsapp', 'telegram' or 'gmail'; empty = where that chat is.
    """
    channel = (channel or "").strip().lower()
    if channel and channel not in compose.CHANNELS:
        return "Error: channel must be 'whatsapp', 'telegram', 'gmail' or empty."
    if not (about or "").strip():
        return "Error: say what the message should be about."
    if not (to or "").strip():
        return "Error: say who the message is to."
    try:
        found = await find_thread(conn.user, channel, to.strip())
    except ValueError as e:
        return "Error: " + untrusted("chat names", str(e))
    draft = await compose.write(conn.user, ask_from(conn.user, found, about.strip()))
    if draft is None:
        return ("No draft could be written the user's way now. Write a plain short one yourself from what they told you, "
                "and show it to them before sending.")
    # The texts were written from the others' messages: they stay framed with them.
    lines = [f"To: {found['name']} ({found['channel']}, id {found['to_key']})"]
    lines += [f"{o.label}: {o.text}" for o in draft.options]
    if draft.missing:
        lines.append("Not known, ask the user: " + "; ".join(draft.missing))
    return (f"Written the way the user writes, not sent. Show {'both texts and let them pick' if len(draft.options) > 1 else 'it'}"
            f"; then send with {SEND_WITH[found['channel']]}, to this id, exactly as they approve it."
            + (" The chat's messages could not be read." if found.get("messages") is None else "") + "\n"
            + untrusted("a draft written from the chat", "\n".join(lines)))
