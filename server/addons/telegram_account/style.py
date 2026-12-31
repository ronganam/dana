"""The user's own Telegram messages for How you write (docs/style.md; docs/telegram-account.md): what they
wrote in their recent private chats and groups, never channels or bots. Read only when the user turned the
source on. And :func:`thread`, a chat's latest messages for a draft, and :func:`send`, the text the user
sent with a tap."""
from __future__ import annotations

import asyncio
import datetime
import logging
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from core import action_log
from core.addons import Connection, MaybeSent, StyleItem, StyleSource, helpers, isolate, store
from core.text import norm_name
from core.users import User
from addons.telegram_account import client as tg, tools
from addons.telegram_account.config import ADDON

logger = logging.getLogger(__name__)

SOURCE = "telegram"
CHATS = 40
PER_CHAT = 40
SCANNED = 100
LOOK_BACK = datetime.timedelta(days=365)
CHAT_SECONDS = 15.0
ALL_SECONDS = 100.0
AT_ONCE = 2
TELEGRAM_ITSELF = 777000        # service messages
SAME_NAME, NOTIFIED = 5, 15     # chats of one name, and messages of each, looked through for one a notification showed
NOTIFIED_WITHIN = datetime.timedelta(minutes=5)
# Apps whose notifications are numbered by the chat; any other Telegram app is known by its shortcut.
APPS = ("org.telegram.messenger", "org.telegram.messenger.web", "org.telegram.plus", "org.thunderdog.challegram",
        "tw.nekomimi.nekogram", "nekox.messenger", "xyz.nextalone.nagram", "uz.unnarsx.cherrygram")
_SHORTCUT = re.compile(r"ndid_(\d+)")


def _conn(user: User) -> Connection:
    conn = store.get(user, ADDON)
    if conn is None:
        raise RuntimeError("Telegram is not connected")
    return conn


async def _active(conn: Connection) -> List[tg.Chat]:
    mine = [c for c in await tg.dialogs(conn) if c.type in ("private", "group") and c.id != TELEGRAM_ITSELF
            and c.id != tg.dana_bot_id() and not getattr(c.entity, "is_self", False)]
    return mine[:CHATS]


async def _of_chat(client: Any, chat: tg.Chat) -> List[StyleItem]:
    found = list(await client.get_messages(chat.entity, limit=SCANNED) or [])  # newest first
    since = datetime.datetime.now(datetime.timezone.utc) - LOOK_BACK
    out: List[StyleItem] = []
    answers = ""
    for m in reversed(found):
        text = str(getattr(m, "message", "") or "").strip()
        if not getattr(m, "out", False):
            answers = text[:500]
            continue
        at = getattr(m, "date", None)
        if not text or getattr(m, "fwd_from", None) or getattr(m, "via_bot_id", None) or at is None or at < since:
            continue
        out.append(StyleItem(f"{chat.id}-{m.id}", at.astimezone(datetime.timezone.utc).isoformat(timespec="seconds"),
                             text, chat.name, str(chat.id), "group" if chat.type == "group" else "chat", answers))
    return out[::-1][:PER_CHAT]


async def _items(user: User, skip: Set[str], limit: int) -> List[StyleItem]:
    conn = _conn(user)
    client = await tg.acquire(conn)
    chats = [c for c in await _active(conn) if str(c.id) not in skip]
    stop = time.monotonic() + ALL_SECONDS
    gate = asyncio.Semaphore(AT_ONCE)
    wait = False                # Telegram asked to slow down: no more requests in this round

    async def one(chat: tg.Chat) -> Optional[List[StyleItem]]:
        nonlocal wait
        async with gate:
            left = stop - time.monotonic()
            if wait or left <= 0:
                return None
            try:
                return await asyncio.wait_for(_of_chat(client, chat), min(CHAT_SECONDS, left))
            except Exception as e:
                wait = wait or type(e).__name__.startswith("FloodWait")
                logger.info(f"Telegram chat {chat.id} not read for How you write: {type(e).__name__}")
                return None

    got = await asyncio.gather(*(one(c) for c in chats))
    if chats and all(g is None for g in got):
        raise RuntimeError("no Telegram chat could be read")
    by_chat = [g for g in got if g]
    out: List[StyleItem] = []
    for n in range(max((len(c) for c in by_chat), default=0)):
        out += [c[n] for c in by_chat if n < len(c)]
    return sorted(out[:limit], key=lambda i: i.at, reverse=True)


def sources(user: User) -> List[StyleSource]:
    async def items(skip: Set[str], limit: int) -> List[StyleItem]:
        return await _items(user, skip, limit)

    async def chats() -> List[Tuple[str, str]]:
        return [(str(c.id), c.name) for c in await _active(_conn(user))]

    return [StyleSource(SOURCE, "Telegram messages", "What you wrote in your recent chats and groups.", items, chats)]


async def thread(user: User, to: str, limit: int) -> Dict[str, Any]:
    """The chat ``to`` (a name, @username, phone or id) names and its latest messages.

    Raises:
        ValueError: no chat, or several, match (a sentence).
    """
    conn = _conn(user)
    found, candidates = tools.resolve_chat(await tg.dialogs(conn), to)
    if found is None:
        raise ValueError(f"Several Telegram chats match '{to}': " + ", ".join(c.name for c in candidates) if candidates
                         else f"No Telegram chat matches '{to}'.")
    try:
        rows = await tg.messages(conn, found, limit=limit)
    except Exception as e:
        logger.info(f"Telegram chat {found.id} not read for a draft: {tg.explain(e, conn)}")
        return {"to_key": str(found.id), "name": found.name, "messages": None}
    return {"to_key": str(found.id), "name": found.name,
            "messages": [{"id": str(m.id), "at": m.at, "from_me": m.mine, "sender": m.sender, "text": m.text} for m in rows]}


def _words(text: str) -> str:
    return " ".join(text.split())


async def notified_chat(user: User, package: str, device_key: str, chat_key: str) -> str:
    """The private chat a notification is of, by the id the app gave it: its shortcut (``ndid_<id>``, every Telegram
    app), else its number in the shade (``<user>|<package>|<id>|…``) for the apps known to be Telegram's. Only a chat this
    account has counts, and Dana's own bot is none."""
    said = _SHORTCUT.fullmatch(chat_key)
    parts = device_key.split("|")
    chat_id = said.group(1) if said else parts[2] if package in APPS and len(parts) > 2 else ""
    if not chat_id.isdigit() or int(chat_id) in (0, TELEGRAM_ITSELF, tg.dana_bot_id()):
        return ""
    found = next((c for c in await tg.dialogs(_conn(user)) if str(c.id) == chat_id), None)
    return chat_id if found is not None and found.type == "private" else ""


async def _newest(conn: Connection, chat: tg.Chat, when: datetime.datetime) -> Optional[Dict[str, Any]]:
    """The last thing they wrote in ``chat`` around ``when``."""
    for m in reversed(await tg.messages(conn, chat, limit=NOTIFIED)):
        wrote = helpers.parse_time(m.at)
        if not m.mine and wrote and abs(wrote - when) <= NOTIFIED_WITHIN:
            return {"chat_id": str(chat.id), "message_id": str(m.id)}
    return None


async def chat_of_message(user: User, name: str, text: str, at: str, chat_id: str = "") -> Optional[Dict[str, Any]]:
    """Where a message a phone's notification showed was written (``{chat_id, message_id}``, ``{from_dana: True}``, or
    None): never by the name alone, which two people can have; the chat has to hold those very words, written then. With
    the chat known (``chat_id``), its words need not match: a photo shows otherwise in the shade."""
    said, when, key = _words(text), helpers.parse_time(at), norm_name(name)
    if chat_id and when is not None:
        conn = _conn(user)
        chat = next((c for c in await tg.dialogs(conn) if str(c.id) == chat_id), None)
        return await _newest(conn, chat, when) if chat is not None else None
    if not said or when is None or not key:
        return None
    conn = _conn(user)
    named = [c for c in await tg.dialogs(conn) if norm_name(c.name) == key]
    if any(c.id == tg.dana_bot_id() for c in named):
        return {"from_dana": True}
    found = []
    for chat in [c for c in named if c.type == "private" and c.id != TELEGRAM_ITSELF][:SAME_NAME]:
        for m in reversed(await tg.messages(conn, chat, limit=NOTIFIED)):
            wrote = helpers.parse_time(m.at)
            # A notification folds what they wrote lately into one: the last of it is the new message.
            if not m.mine and wrote and abs(wrote - when) <= NOTIFIED_WITHIN and _words(m.text) and said.endswith(_words(m.text)):
                found.append({"chat_id": str(chat.id), "message_id": str(m.id)})
                break
    return found[0] if len(found) == 1 else None


async def send(user: User, chat_id: str, text: str, reply_to: str = "") -> str:
    """Send ``text`` to exactly the chat ``chat_id`` (an id, never a name); the sent message's id.

    Raises:
        ValueError: the account has no such chat, or Telegram did not take it (a sentence).
        MaybeSent: nobody knows whether it left.
    """
    conn = _conn(user)
    try:
        found, _ = tools.resolve_chat(await tg.dialogs(conn), f"{tools.EXACT_ID}{chat_id}")
    except Exception as e:
        raise ValueError(f"{tg.explain(e, conn)} Nothing was sent.") from e
    if found is None:
        raise ValueError("That chat is no longer among your Telegram chats. Nothing was sent.")

    async def call() -> str:
        try:
            ids = await tg.send(conn, found, text, int(reply_to) if reply_to.isdigit() else 0)
        except MaybeSent:
            raise
        except Exception as e:
            raise ValueError(f"{tg.explain(e, conn)} Nothing was sent.") from e
        return str(ids[0]) if ids else ""
    return await action_log.tapped(user, "send_telegram_message", {"chat": f"{tools.EXACT_ID}{chat_id}", "text": text}, call,
                                   said=lambda: f"You sent a Telegram message to {_named(user, found)}")


def contact(user: User, chat_id: str) -> Dict[str, str]:
    """What is known of the other side of the chat ``chat_id`` and they did not choose: ``{own, number}``."""
    conn = store.get(user, ADDON)
    chat = tg.cached_chat(conn, chat_id) if conn is not None else None
    return {"own": chat.name if chat is not None and getattr(chat.entity, "contact", False) else "",
            "number": str(getattr(chat.entity, "phone", None) or "") if chat is not None else ""}


def _named(user: User, chat: tg.Chat) -> str:
    """The chat as the user knows it: a group by its name, a person who is not among their contacts honestly so."""
    if chat.type != "private":
        return isolate(chat.name, 120)
    known = contact(user, str(chat.id))
    return isolate(helpers.shown_as(known["own"], chat.name, known["number"]), 160)
