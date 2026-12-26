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
:class:`TelegramChannel`. An addon sends a message with its own buttons to a
chat with :func:`telegram_send` (``whatsapp``: a voice-note transcript with
"Summarize"); a press reaches that addon's ``@addon.telegram_button``
handler, for the user who pressed it, with a :class:`ButtonPress`.

"""

import asyncio
import dataclasses
import datetime
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Dict, Iterable, List, Optional, Protocol, Sequence

from core import dashboard_events, devices, shade, webpush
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
# One reminder of a ``reminder`` message: the fields every one has, and those a watch's adds.
REMINDER_FIELDS = ("task_id", "task_title", "priority", "trigger_type")
REMINDER_EXTRA_FIELDS = ("text", "watch_id", "added_by_app", "lane", "need")
_PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass(frozen=True)
class Message:
    """One proactive message. ``text`` is what a person reads (Telegram;
    ``parse_mode`` "Markdown" for Telegram's legacy Markdown, values escaped
    with ``core.text.escape_markdown``); ``kind`` and ``data`` are the
    structured event a device gets (the phone's push: ``kind`` "reminder",
    ``data`` its payload, made by :func:`reminder_data`; what Dana says unasked carries ``say: {id, answers}``,
    the answers it offers: core/speak.py); ``replace``: ``data`` is the whole state of its
    ``kind``, so a device catching up needs only the newest (the phone's push
    drops the user's earlier events of the kind). A channel skips a message
    without what it needs.

    ``about`` names the kind of thing it tells (``watch.<id>``, ``money.signin``) with ``label``, its words for the user,
    and ``lane`` where it shows: ``need`` (it asks for them) or ``know`` (good to know, no sound), unless they chose
    otherwise (core/shade.py, docs/shade.md). ``card``: the Now card that is about the same thing; ``hours``: how long
    it counts; ``ref``: what it is about, for ``shade.settle``. What has no ``about`` is in no lane (a silent event)."""
    text: str = ""
    parse_mode: Optional[str] = None
    kind: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    replace: bool = False
    about: str = ""
    label: str = ""
    lane: str = ""
    card: str = ""
    hours: float = 0
    ref: str = ""


def reminder_entries(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The reminders a ``reminder`` message's ``data`` carries: its ``reminders``, or the one its own fields are."""
    listed = data.get("reminders")
    if isinstance(listed, list) and listed:
        return [dict(r) for r in listed if isinstance(r, dict)]
    return [dict(data)]


def reminder_data(reminders: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The ``data`` of one ``reminder`` message for ``reminders`` (at least one; each ``task_id``,
    ``task_title``, ``priority``, ``trigger_type``, a watch's also ``text`` and ``watch_id``): the first one's
    fields (what an app that shows one reminder reads) plus ``reminders``, all of them, no task twice, high
    priority first, then by title."""
    entries: List[Dict[str, Any]] = []
    seen = set()
    for r in reminders:
        entry = {k: str(r.get(k) or "") for k in REMINDER_FIELDS}
        entry.update({k: r[k] for k in REMINDER_EXTRA_FIELDS if r.get(k)})
        key = entry["task_id"] or f"watch:{entry.get('watch_id', '')}:{entry['task_title']}"
        if key not in seen:
            seen.add(key)
            entries.append(entry)
    if not entries:
        raise ValueError("a reminder message needs at least one reminder")
    entries.sort(key=lambda e: (_PRIORITY_ORDER.get(e["priority"], 1), e["task_title"].casefold()))
    return {**entries[0], "reminders": entries}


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
    if message.data.get("answer"):  # an answer to somebody, with what only the user should see: not for a room
        return
    if message.kind not in KIND_NAMES or message.kind not in prefs(user)["glance_kinds"]:
        return
    shown = webpush.render(message.kind, message.data)
    if shown is None:
        return
    data = {k: v for k, v in shown["data"].items() if k not in ("action_token", "say")}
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
    addon order). What the user keeps off their notifications goes nowhere
    (``shade``: true); else the lane it goes in is in the event's ``lane``, with ``need`` (core/shade.py)."""
    if message.about:
        to = shade.route(user, about=message.about, label=message.label, lane=message.lane or shade.KNOW, data=message.data,
                         card=message.card, hours=message.hours, ref=message.ref)
        if to.lane == shade.OFF:
            return {"shade": True}
        data = {**message.data, **to.mark()}
        if message.kind == "reminder":  # several reach the phone as one event: each says where it goes itself
            data["reminders"] = [{**r, "lane": to.lane, "need": f"task:{r['task_id']}" if message.card else to.need}
                                 for r in reminder_entries(message.data)]
        message = dataclasses.replace(message, data=data)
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
    told = [message.data]                  # and each thing of a push that tells several (the review's ``items`` is a number)
    for name in ("reminders", "items"):
        several = message.data.get(name)
        told += [d for d in several if isinstance(d, dict)] if isinstance(several, list) else []
    if any(d.get("need") for d in told):
        shade.told(user)
    return out


async def push_notify(user: User, title: str, text: str, tag: str = "", channel: str = "messages", **lane: Any) -> bool:
    """Deliver a plain notification to ``user``'s device channels (e.g. the phone push channel). ``lane``: the message's
    ``about``, ``label``, ``lane``, ``hours`` (:class:`Message`)."""
    res = await send(user, Message(kind="notify", data={"title": title[:200], "text": text[:4000],
                                                        "tag": tag[:120] or None, "channel": channel}, **lane))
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
