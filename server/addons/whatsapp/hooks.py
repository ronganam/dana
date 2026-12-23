"""The WhatsApp addon's background work (docs/whatsapp.md):

- at start: report where each connected user's inbound voice transcripts go on Telegram;
- every ``accounts.REFRESH_SECONDS``: learn the account of a connection that has none;
- providers: ``style_source``, ``chat_thread``, ``chat_contact`` and ``send_text`` (docs/style.md).
"""

import datetime
import logging
from typing import Any, Dict, List, Optional

from core.addons import StyleSource, store
from core.users import User
from addons.whatsapp import accounts, config, contacts, style
from addons.whatsapp.addon import addon

logger = logging.getLogger(__name__)


def report_voice_chat(user: User) -> None:
    """Log where ``user``'s inbound WhatsApp voice transcripts go on Telegram."""
    conn = store.get(user, config.ADDON)
    if conn is None:
        return
    chat_id = config.voice_chat_id(conn)
    if chat_id is None and conn.settings.get(config.VOICE_CHAT) not in (None, ""):
        logger.warning(f"WhatsApp voice transcripts of user {user.id} will NOT be sent to Telegram: their "
                       f"{config.ADDON} setting {config.VOICE_CHAT} is not a chat id.")
    elif chat_id is None:
        logger.info(f"WhatsApp voice transcripts of user {user.id} stay in their Inbox (no Telegram chat chosen: "
                    f"{config.ADDON} setting {config.VOICE_CHAT})")
    else:
        logger.info(f"WhatsApp voice transcripts of user {user.id} go to Telegram chat {chat_id}")


@addon.job(at_start=True)
async def log_voice_chat(user: User) -> None:
    report_voice_chat(user)
    if not addon.server_value(config.WEBHOOK_SECRET):
        logger.error(f"User {user.id} has WhatsApp, but the server has no WAHA webhook key (Addons → WhatsApp, or "
                     f"{config.WEBHOOK_SECRET_ENV}): every WAHA webhook is refused, so incoming messages and voice "
                     f"notes are not received. Set it to WAHA's WHATSAPP_HOOK_HMAC_KEY (docs/whatsapp.md)")


@addon.job(every=datetime.timedelta(seconds=accounts.REFRESH_SECONDS))
async def learn_account(user: User) -> Optional[str]:
    return await accounts.refresh_user(user)


@addon.provide("style_source", source="whatsapp")
def style_source(user: User) -> List[StyleSource]:
    """The user's own WhatsApp messages for How you write (docs/style.md)."""
    return style.sources(user)


@addon.provide("chat_thread", source="whatsapp")
async def chat_thread(user: User, to: str, limit: int) -> Dict[str, Any]:
    """The latest messages of the chat ``to`` names (a name or a ``to_key``), for a draft: ``{to_key, name, messages}`` (``messages``:
    ``{id, at, from_me, sender, text}``, oldest first; None: they could not be read). ValueError: none or several match."""
    return await style.thread(user, to, limit)


@addon.provide("chat_contact", source="whatsapp")
def chat_contact(user: User, chat_id: str) -> Dict[str, str]:
    """What is known of the other side of a chat and they did not choose (docs/style.md, "Sending"): ``{own, number}``:
    the name the user saved for it, its number's digits ("" when there is none)."""
    return {"own": contacts.saved_name(user, chat_id) or "", "number": contacts.number_of(chat_id)}


@addon.provide("send_text", source="whatsapp")
async def send_text(user: User, to_key: str, text: str, *, reply_to: str = "") -> str:
    """Send ``text`` the user just tapped Send on to ``to_key`` (a chat id, never a name): the sent message's id;
    ValueError in plain words when it cannot (docs/style.md, "Sending")."""
    return await style.send(user, to_key, text, reply_to)
