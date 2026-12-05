"""Proactive messages to a user (../docs/addons.md, "The manifest": ``@addon.channel``).

``await send(user, Message(...))`` delivers one message on every channel the
user has, all at once (``asyncio.gather``): Telegram (core's own: the
message's ``text`` to their chat, ``users.telegram_chat_id``), web push
(core's own, ``webpush``: core/webpush.py, the kinds a browser shows, to the
user's subscribed browsers when no device channel reaches them, or for the
kinds they chose in ``notify_prefs.webpush_kinds``) and each
``@addon.channel`` of an addon active for them (the phone addon's ``push``:
the message's ``kind`` and ``data`` as a push event). Each channel takes what
it can use from the message and says whether it delivered it; one failing
(or raising) is logged, counts as not delivered and never stops the others.
A message of a kind the user shows on their room screens
(``notify_prefs.glance_kinds``, default :data:`GLANCE_DEFAULT`) also goes to
their tablets' and TVs' dashboards as a ``glance`` (core/dashboard_events.py).

:func:`has_channel` says whether anything can reach a user now (a Telegram
chat, a subscribed browser, or an addon channel whose ``reaches`` says so: the
phone's needs a registered phone); composers that only push (the briefing,
the wake flow, meeting cards) run only for such users.

``await notify(user, text)`` is the Telegram channel alone (the text to the
user's chat). It is a no-op returning False when
the user has no chat, when no Telegram channel is registered (tests, a server
without the bot) or when sending fails (logged).

The core never imports the Telegram adapter: at startup the adapter
(core/telegram_bot.py) registers itself with :func:`register_telegram` as a
:class:`TelegramChannel`. The same channel also renders a user's inbound
WhatsApp voice transcripts (:func:`whatsapp_voice`, sent to the chat their
``whatsapp`` addon names in its ``voice_telegram_chat_id`` setting).

"""

import asyncio
import datetime
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Dict, Iterable, List, Optional, Protocol

from core import dashboard_events, devices, webpush
from core.db import get_db_connection
from core.users import User
from core.addons import registry

logger = logging.getLogger(__name__)

TELEGRAM = "telegram"
WEBPUSH = "webpush"
# The kinds a person can choose where they go (Settings → Notifications), with their words.
KINDS = (("dana_reply", "Answers and questions from Dana"), ("reminder", "Reminders"),
         ("notify", "Messages from Dana and add-ons"), ("briefing", "Morning briefing"),
         ("weekly_review", "Weekly review"), ("context_card", "Before a meeting"))
KIND_NAMES = tuple(k for k, _ in KINDS)
GLANCE_DEFAULT = ("reminder", "notify")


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


class TelegramChannel(Protocol):
    async def send_text(self, chat_id: int, text: str, parse_mode: Optional[str] = None) -> None:
        """Send a message to a chat; raise on failure."""
        ...

    async def notify_whatsapp_voice(self, user: User, chat_id: Optional[int], sender: str, transcript: str,
                                    message_id: str) -> bool:
        """Show ``user``'s inbound WhatsApp voice transcript in ``chat_id`` (with a
        Summarize button only ``user`` can use)."""
        ...


_telegram: Optional[TelegramChannel] = None


def register_telegram(channel: Optional[TelegramChannel]) -> None:
    """Make ``channel`` the Telegram sender (None removes it)."""
    global _telegram
    _telegram = channel


def has_device_channel(user: User) -> bool:
    """Whether a structured message (a card) can reach a device of ``user``'s: a registered phone a
    channel delivers to (:func:`device_reaches`) or a browser subscribed to web push."""
    return device_reaches(user) or webpush.has_subscription(user)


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


def _kinds(raw: Any, default: Iterable[str]) -> List[str]:
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        value = None
    if not isinstance(value, list):
        return list(default)
    return [k for k in KIND_NAMES if k in value]


def prefs(user: User) -> Dict[str, List[str]]:
    """``user``'s delivery choices: ``webpush_kinds`` (also to their browsers when a phone gets them) and
    ``glance_kinds`` (shown on their tablets' and TVs' dashboards)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT webpush_kinds, glance_kinds FROM notify_prefs WHERE user_id = ?",
                         (user.id,)).fetchone()
    return {"webpush_kinds": _kinds(r["webpush_kinds"] if r else None, ()),
            "glance_kinds": _kinds(r["glance_kinds"] if r else None, GLANCE_DEFAULT)}


def set_prefs(user: User, webpush_kinds: Optional[Iterable[str]] = None,
              glance_kinds: Optional[Iterable[str]] = None) -> Dict[str, List[str]]:
    """Change ``user``'s delivery choices (None keeps one; unknown kinds are dropped). Returns them."""
    now = prefs(user)
    web = _kinds(list(webpush_kinds), ()) if webpush_kinds is not None else now["webpush_kinds"]
    glance = _kinds(list(glance_kinds), ()) if glance_kinds is not None else now["glance_kinds"]
    with get_db_connection() as conn:
        conn.execute("INSERT INTO notify_prefs (user_id, webpush_kinds, glance_kinds, updated_at) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(user_id) DO UPDATE SET webpush_kinds = excluded.webpush_kinds, "
                     "glance_kinds = excluded.glance_kinds, updated_at = excluded.updated_at",
                     (user.id, json.dumps(web), json.dumps(glance),
                      datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")))
        conn.commit()
    return {"webpush_kinds": web, "glance_kinds": glance}


def _reaches(user: User, ch: Any) -> bool:
    if ch.reaches is None:
        return True
    try:
        return bool(ch.reaches(user))
    except Exception as e:
        logger.warning(f"Channel {ch.name} ({ch.addon}): reaches failed for user {user.id}: {e}")
        return False


def device_reaches(user: User) -> bool:
    """Whether an addon channel (the phone app) can reach ``user`` now."""
    return any(_reaches(user, ch) for ch in registry.channels(user))


def has_channel(user: Optional[User]) -> bool:
    """Whether a message can reach ``user`` now: a Telegram chat, a subscribed browser or a reachable addon channel."""
    if user is None:
        return False
    return (user.telegram_chat_id is not None and _telegram is not None) or webpush.has_subscription(user) \
        or device_reaches(user)


def _webpush_wanted(user: User, message: Message) -> bool:
    if message.kind not in webpush.RENDERED or not webpush.has_subscription(user):
        return False
    return message.kind in prefs(user)["webpush_kinds"] or not device_reaches(user)


def _glance(user: User, message: Message) -> None:
    if message.kind not in KIND_NAMES or message.kind not in prefs(user)["glance_kinds"]:
        return
    shown = webpush.render(message.kind, message.data)
    if shown is None:
        return
    data = {k: v for k, v in shown["data"].items() if k != "action_token"}
    dashboard_events.publish(user, "glance", {"kind": message.kind, "title": shown["title"], "body": shown["body"],
                                              "tag": shown["tag"], "data": data,
                                              "at": datetime.datetime.now(datetime.timezone.utc)
                                              .isoformat(timespec="seconds")})


async def _deliver(user: User, ch: Any, message: Message) -> bool:
    try:
        return bool(await ch.func(user, message))
    except Exception as e:
        logger.error(f"Channel {ch.name} ({ch.addon}) failed for user {user.id}: {e}", exc_info=True)
        return False


async def send(user: User, message: Message) -> Dict[str, bool]:
    """Deliver ``message`` to ``user`` on Telegram (when it has text), web push
    (when it is routed there) and every channel of the addons active for them,
    concurrently, and show it on their room screens when they chose its kind.
    Returns channel name → whether it delivered (Telegram first, web push, then
    addon order)."""
    names: List[str] = []
    sends: List[Awaitable[bool]] = []
    if message.text:
        names.append(TELEGRAM)
        sends.append(notify(user, message.text, parse_mode=message.parse_mode))
    try:
        if _webpush_wanted(user, message):
            names.append(WEBPUSH)
            sends.append(webpush.send(user, message.kind, dict(message.data)))
        _glance(user, message)
    except Exception as e:
        logger.error(f"Web push / glance routing failed for user {user.id}: {e}", exc_info=True)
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


async def whatsapp_voice(user: User, chat_id: Optional[int], sender: str, transcript: str, message_id: str) -> bool:
    """Hand ``user``'s inbound WhatsApp voice transcript to the Telegram
    channel, for ``chat_id`` (their ``voice_telegram_chat_id`` setting; None:
    none, nothing is sent). False when there is no channel or it could not be sent."""
    if _telegram is None:
        logger.debug("No Telegram channel for the WhatsApp voice transcript")
        return False
    try:
        return bool(await _telegram.notify_whatsapp_voice(user=user, chat_id=chat_id, sender=sender,
                                                          transcript=transcript, message_id=message_id))
    except Exception as e:
        # Telegram must never break the WhatsApp pipeline (or the webhook).
        logger.error(f"Failed to send WhatsApp voice transcript to Telegram: {e}")
        return False
