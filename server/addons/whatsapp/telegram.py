"""Inbound voice-note transcripts on Telegram (docs/whatsapp.md): sent to the
chat of the user's ``voice_telegram_chat_id`` setting with a "✨ Summarize"
button (``core.notify.telegram_send``); a press summarizes the transcript for
the user it belongs to (``@addon.telegram_button``). The transcripts behind
the buttons are kept in memory (the newest :data:`CACHE_MAX`): after a restart
an old button says so."""

import hashlib
import html
import logging
from collections import OrderedDict
from typing import Dict, Optional

from core import notify
from core.users import User
from core.voice import summarize_text
from addons.whatsapp.addon import addon
from addons.whatsapp.config import ADDON

logger = logging.getLogger(__name__)

# Keep the Telegram copy readable and under Telegram's 4096-character limit.
MAX_TEXT = 3000
MAX_SUMMARY = 3500
CACHE_MAX = 200
NO_SPEECH = "(no speech detected)"

# button key → {user_id, sender, transcript, text}
_transcripts: "OrderedDict[str, Dict[str, str]]" = OrderedDict()


def _key(user: User, message_id: str) -> str:
    """A short key for a user's WhatsApp message (Telegram caps a button's data at 64 bytes)."""
    return hashlib.sha1(f"{user.id}:{message_id or ''}".encode()).hexdigest()[:12]


def _summarize_button(key: str) -> notify.Button:
    return notify.Button("✨ Summarize", ADDON, key)


async def send_voice(user: User, chat_id: Optional[int], sender: str, transcript: str, message_id: str) -> bool:
    """Send ``user``'s inbound voice transcript to ``chat_id`` (their setting; None: not sent, logged)
    with a Summarize button only they can use. False when it was not sent; never raises."""
    if not chat_id:
        logger.error(f"Cannot send the WhatsApp voice transcript of user {user.id} to Telegram: their whatsapp "
                     "setting voice_telegram_chat_id is not set (or not a valid chat id).")
        return False
    body = (transcript or "").strip()
    has_speech = bool(body)
    body = body or NO_SPEECH
    if len(body) > MAX_TEXT:
        body = body[:MAX_TEXT].rstrip() + "… (truncated)"
    key = _key(user, message_id)
    text = f"🎙️ <b>WhatsApp voice — {html.escape(sender or 'Unknown')}</b>\n\n{html.escape(body)}"
    _transcripts[key] = {"user_id": user.id, "sender": sender or "Unknown", "transcript": body if has_speech else "",
                         "text": text}
    _transcripts.move_to_end(key)
    while len(_transcripts) > CACHE_MAX:
        _transcripts.popitem(last=False)
    sent = await notify.telegram_send(chat_id, text, parse_mode="HTML",
                                      buttons=(_summarize_button(key),) if has_speech else ())
    if sent:
        logger.info(f"Sent WhatsApp voice transcript to Telegram chat {chat_id}")
    return sent


@addon.telegram_button
async def summarize(user: User, key: str, press: notify.ButtonPress) -> None:
    """✨ Summarize: the transcript summarized under it, only for the user it belongs to."""
    entry = _transcripts.get(key)
    if entry is None:
        await press.answer("⚠️ Transcript no longer available (the assistant may have restarted).", alert=True)
        return
    if entry["user_id"] != user.id:
        await press.answer("⛔ This transcript belongs to someone else.", alert=True)
        return
    if not entry["transcript"]:
        await press.answer("Nothing to summarize in this voice note.", alert=True)
        return
    await press.answer("✨ Summarizing…")
    await press.typing()
    try:
        summary = await summarize_text(entry["transcript"])
    except Exception as e:
        logger.error(f"Failed to summarize WhatsApp voice transcript: {e}", exc_info=True)
        summary = ""
    if not summary:
        await press.edit(f"{entry['text']}\n\n⚠️ <i>Could not summarize. Tap the button to try again.</i>",
                         parse_mode="HTML", buttons=(_summarize_button(key),))
        return
    if len(summary) > MAX_SUMMARY:
        summary = summary[:MAX_SUMMARY].rstrip() + "…"
    await press.edit(f"{entry['text']}\n\n<b>✨ Summary</b>\n{html.escape(summary)}", parse_mode="HTML")
