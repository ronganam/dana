"""Proactive messages to a user (../docs/addons.md, "The manifest": ``@addon.channel``).

``await send(user, Message(...))`` delivers one message on every channel the
user has, all at once (``asyncio.gather``): Telegram (core's own: the
message's ``text`` to their chat, ``users.telegram_chat_id``) and each
``@addon.channel`` of an addon active for them (the phone addon's ``push``:
the message's ``kind`` and ``data`` as a push event). Each channel takes what
it can use from the message and says whether it delivered it; one failing
(or raising) is logged, counts as not delivered and never stops the others.

``await notify(user, text)`` is the Telegram channel alone (the text to the
user's chat). It is a no-op returning False when
the user has no chat, when no Telegram channel is registered (tests, a server
without the bot) or when sending fails (logged).

The core never imports the Telegram adapter: at startup the adapter
(core/telegram_bot.py) registers itself with :func:`register_telegram` as a
:class:`TelegramChannel`. An addon sends a message with its own buttons to a
chat with :func:`telegram_send` (``whatsapp``: a voice-note transcript with
"Summarize"); a press reaches that addon's ``@addon.telegram_button``
handler, for the user who pressed it, with a :class:`ButtonPress`.

"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Dict, List, Optional, Protocol, Sequence

from core.users import User
from core.addons import registry

logger = logging.getLogger(__name__)

TELEGRAM = "telegram"


@dataclass(frozen=True)
class Message:
    """One proactive message. ``text`` is what a person reads (Telegram;
    ``parse_mode`` "Markdown" for Telegram's legacy Markdown, values escaped
    with ``core.text.escape_markdown``); ``kind`` and ``data`` are the
    structured event a device gets (the phone's push: ``kind`` "reminder",
    ``data`` its payload); ``replace``: ``data`` is the whole state of its
    ``kind``, so a device catching up needs only the newest (the phone's push
    drops the user's earlier events of the kind). A channel skips a message
    without what it needs."""
    text: str = ""
    parse_mode: Optional[str] = None
    kind: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    replace: bool = False


# Telegram caps a button's callback data at 64 bytes: "a:<addon>:<key>".
BUTTON_PREFIX = "a:"
MAX_BUTTON_DATA = 64


@dataclass(frozen=True)
class Button:
    """An inline button of an addon's Telegram message: pressing it calls the
    addon's ``@addon.telegram_button`` handler with ``key`` (short: the whole
    callback data, ``a:<addon>:<key>``, is at most 64 bytes)."""
    label: str
    addon: str
    key: str

    @property
    def data(self) -> str:
        data = f"{BUTTON_PREFIX}{self.addon}:{self.key}"
        if len(data.encode()) > MAX_BUTTON_DATA:
            raise ValueError(f"Telegram button data {data!r} is over {MAX_BUTTON_DATA} bytes; use a shorter key")
        return data


def parse_button(data: str) -> Optional[tuple]:
    """``(addon, key)`` of an addon button's callback data, or None."""
    if not data.startswith(BUTTON_PREFIX):
        return None
    addon, sep, key = data[len(BUTTON_PREFIX):].partition(":")
    return (addon, key) if sep and addon else None


class ButtonPress(Protocol):
    """A press of an addon's Telegram button, as the adapter hands it to the addon."""

    async def answer(self, text: str = "", alert: bool = False) -> None:
        """Answer the press (a short toast, or an alert)."""
        ...

    async def edit(self, text: str, parse_mode: Optional[str] = None, buttons: Sequence[Button] = ()) -> bool:
        """Replace the pressed message's text and buttons; False when it cannot be edited."""
        ...

    async def typing(self) -> None:
        """Show "typing…" in the chat while the handler works."""
        ...


class TelegramChannel(Protocol):
    async def send_text(self, chat_id: int, text: str, parse_mode: Optional[str] = None,
                        buttons: Sequence[Button] = ()) -> None:
        """Send a message to a chat, with inline buttons; raise on failure."""
        ...


_telegram: Optional[TelegramChannel] = None


def register_telegram(channel: Optional[TelegramChannel]) -> None:
    """Make ``channel`` the Telegram sender (None removes it)."""
    global _telegram
    _telegram = channel


async def notify(user: User, text: str, *, parse_mode: Optional[str] = None) -> bool:
    """Send ``text`` to ``user``'s Telegram chat. True when it was sent."""
    chat_id = user.telegram_chat_id
    if chat_id is None or _telegram is None:
        return False
    try:
        await _telegram.send_text(chat_id, text, parse_mode=parse_mode)
    except Exception as e:
        logger.error(f"Telegram message to {user.name} failed: {e}")
        return False
    return True


async def _deliver(user: User, ch: Any, message: Message) -> bool:
    try:
        return bool(await ch.func(user, message))
    except Exception as e:
        logger.error(f"Channel {ch.name} ({ch.addon}) failed for user {user.id}: {e}", exc_info=True)
        return False


async def send(user: User, message: Message) -> Dict[str, bool]:
    """Deliver ``message`` to ``user`` on Telegram (when it has text) and on
    every channel of the addons active for them, concurrently. Returns
    channel name → whether it delivered (Telegram first, then addon order)."""
    names: List[str] = []
    sends: List[Awaitable[bool]] = []
    if message.text:
        names.append(TELEGRAM)
        sends.append(notify(user, message.text, parse_mode=message.parse_mode))
    for ch in registry.channels(user):
        names.append(ch.name)
        sends.append(_deliver(user, ch, message))
    results = await asyncio.gather(*sends, return_exceptions=True)
    out: Dict[str, bool] = {}
    for name, result in zip(names, results):
        if isinstance(result, BaseException):
            logger.error(f"Channel {name} failed for user {user.id}: {result}")
        out[name] = result is True
    return out


async def push_notify(user: User, title: str, text: str, tag: str = "", channel: str = "messages") -> bool:
    """Deliver a plain notification to ``user``'s device channels (e.g. the phone push channel)."""
    res = await send(user, Message(kind="notify", data={"title": title[:200], "text": text[:4000],
                                                        "tag": tag[:120] or None, "channel": channel}))
    return any(res.values())


async def telegram_send(chat_id: Optional[int], text: str, *, parse_mode: Optional[str] = None,
                        buttons: Sequence[Button] = ()) -> bool:
    """Send ``text`` with an addon's ``buttons`` to the Telegram chat ``chat_id``
    (a chat its user named in a ``TELEGRAM_CHAT`` setting). False when there
    is no chat or no Telegram channel, or sending failed (logged; never raises)."""
    if not chat_id or _telegram is None:
        return False
    try:
        await _telegram.send_text(chat_id, text, parse_mode=parse_mode, buttons=buttons)
    except Exception as e:
        logger.error(f"Telegram message to chat {chat_id} failed: {e}")
        return False
    return True
