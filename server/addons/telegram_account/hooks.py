"""What the telegram_account addon gives How you write: ``style_source`` and ``chat_thread`` (docs/style.md)."""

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
    """The latest messages of the chat ``to`` names, for a draft: ``{to_key, name, messages}`` (``messages``:
    ``{from_me, sender, text}``, oldest first; None: they could not be read). ValueError: none or several match."""
    return await style.thread(user, to, limit)
