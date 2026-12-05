"""The WhatsApp addon's background work (docs/whatsapp.md):

- at start: report where each connected user's inbound voice transcripts go on Telegram;
- every ``accounts.REFRESH_SECONDS``: learn the account of a connection that has none.
"""

import datetime
import logging
from typing import Optional

from core.addons import store
from core.users import User
from addons.whatsapp import accounts, config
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
