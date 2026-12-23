"""What the telegram_account addon gives How you write: ``style_source``, ``chat_thread``,
``chat_contact`` and ``send_text`` (docs/style.md)."""

from typing import Any, Dict, List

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
