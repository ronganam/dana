"""What the telegram_account addon gives How you write: ``style_source``, ``chat_thread``,
``chat_of_message``, ``chat_contact`` and ``send_text`` (docs/style.md)."""

from typing import Any, Dict, List, Optional

from core.addons import StyleSource
from core.users import User
from addons.telegram_account import style
from addons.telegram_account.addon import addon


@addon.provide("style_source", source="telegram")
def style_source(user: User) -> List[StyleSource]:
    """The user's own Telegram messages for How you write (docs/style.md)."""
    return style.sources(user)


@addon.provide("chat_thread", source="telegram")
async def chat_thread(user: User, to: str, limit: int) -> Dict[str, Any]:
    """The latest messages of the chat ``to`` names (a name or a ``to_key``), for a draft: ``{to_key, name, messages}`` (``messages``:
    ``{id, at, from_me, sender, text}``, oldest first; None: they could not be read). ValueError: none or several match."""
    return await style.thread(user, to, limit)


@addon.provide("chat_of_message", source="telegram")
async def chat_of_message(user: User, name: str, text: str, at: str, chat_id: str = "") -> Optional[Dict[str, Any]]:
    """The private chat in which somebody called ``name`` wrote ``text`` around ``at``: ``{chat_id, message_id}``,
    ``{from_dana: True}`` for Dana's own bot, None when it is not in exactly one. ``chat_id``: it is that chat."""
    return await style.chat_of_message(user, name, text, at, chat_id)


@addon.provide("notified_chat", source="telegram")
async def notified_chat(user: User, package: str, device_key: str, chat_key: str) -> str:
    """The private chat of ``user``'s account that a Telegram app's notification is of ("": none)."""
    return await style.notified_chat(user, package, device_key, chat_key)


@addon.provide("chat_contact", source="telegram")
def chat_contact(user: User, chat_id: str) -> Dict[str, str]:
    """What is known of the other side of a chat and they did not choose (docs/style.md, "Sending"): ``{own, number}``:
    the name the user has for a contact of theirs, and the number Telegram shows ("" when there is none)."""
    return style.contact(user, chat_id)


@addon.provide("send_text", source="telegram")
async def send_text(user: User, to_key: str, text: str, *, reply_to: str = "") -> str:
    """Send ``text`` the user just tapped Send on to ``to_key`` (a chat id, never a name): the sent message's id;
    ValueError in plain words when it cannot (docs/style.md, "Sending")."""
    return await style.send(user, to_key, text, reply_to)
