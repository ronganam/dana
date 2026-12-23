"""The user's own WhatsApp messages for How you write (docs/style.md; docs/whatsapp.md, "The user's own
messages"): what they wrote in their most recently active chats, and the voice notes they recorded that Dana
transcribed. Read only when the user turned the source on; every chat is bounded in time and one that fails
is skipped. And :func:`thread`, a chat's latest messages for a draft, and :func:`send`, the text the user
sent with a tap."""
from __future__ import annotations

import asyncio
import datetime
import logging
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx

from core import action_log
from core.addons import Connection, StyleItem, StyleSource, store
from core.users import User
from addons.whatsapp import accounts, client as waha, config, messages, resolve, tools

logger = logging.getLogger(__name__)

SOURCE, VOICE = "whatsapp", "whatsapp_voice"
CHATS = 40
PER_CHAT = 40                   # of the user's own messages
SCANNED = messages.PAGE         # messages looked through in a chat for them
LOOK_BACK_SECONDS = 365 * 86400
CHAT_SECONDS = 10.0
ALL_SECONDS = 100.0
AT_ONCE = 4


def _conn(user: User) -> Connection:
    conn = store.get(user, config.ADDON)
    if conn is None:
        raise RuntimeError("WhatsApp is not connected")
    return conn


def _when(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat(timespec="seconds")


async def _active(conn: Connection) -> List[Tuple[str, str]]:
    """(chat id, name) of the most recently active chats: people and groups, not channels, status or the
    user's chat with themselves."""
    _, headers, session = waha.config(conn)
    params = {"limit": CHATS + 10}
    async with httpx.AsyncClient() as client:
        r = await client.get(waha.api_url(conn, session, "chats", "overview"), headers=headers, params=params,
                             timeout=30.0)
        if r.status_code != 200:
            r = await client.get(waha.api_url(conn, session, "chats"), headers=headers, params=params, timeout=30.0)
        r.raise_for_status()
    names = await waha.get_chat_id_to_name_map(conn)
    me = accounts.account_key(conn.account)
    out = []
    for chat in r.json() or []:
        chat_id = chat.get("id") if isinstance(chat, dict) else ""
        if isinstance(chat_id, dict):  # some engines nest it
            chat_id = chat_id.get("_serialized")
        chat_id = str(chat_id or "")
        if not chat_id.endswith(("@c.us", "@g.us", "@lid", "@s.whatsapp.net")) or (me and accounts.account_key(chat_id) == me):
            continue
        out.append((chat_id, str(chat.get("name") or names.get(chat_id) or chat_id.split("@")[0])))
    return out[:CHATS]


def _forwarded(msg: Dict[str, Any]) -> bool:
    """WhatsApp marks the message as passed on (each engine says it in its own place)."""
    def look(value: Any, depth: int) -> bool:
        if not isinstance(value, dict) or depth > 5:
            return False
        if value.get("isForwarded") or value.get("forwardingScore"):
            return True
        return any(look(v, depth + 1) for v in value.values())
    return look(msg.get("_data"), 0) or bool(msg.get("isForwarded"))


def _own_text(msg: Dict[str, Any]) -> str:
    """The user's words in one of their messages ("": passed on, sent through Dana or another program, a file)."""
    if not msg.get("fromMe") or msg.get("source") == "api" or _forwarded(msg):
        return ""
    body = str(msg.get("body") or "").strip()
    return "" if body and body == str((msg.get("media") or {}).get("filename") or "").strip() else body


async def _of_chat(conn: Connection, chat_id: str, name: str, after: float) -> List[StyleItem]:
    read = await messages.history(conn, chat_id, limit=SCANNED, after=after, media=False)
    register = "group" if chat_id.endswith("@g.us") else "chat"
    out: List[StyleItem] = []
    answers = ""
    for n, msg in enumerate(read.messages):  # oldest first
        if not msg.get("fromMe"):
            answers = str(msg.get("body") or "")[:500]
            continue
        text = _own_text(msg)
        if text:
            ts = float(msg.get("timestamp") or 0)
            out.append(StyleItem(f"{chat_id}-{int(ts)}-{n}", _when(ts), text, name, chat_id, register, answers))
    return out[::-1][:PER_CHAT]


async def _items(user: User, skip: Set[str], limit: int) -> List[StyleItem]:
    conn = _conn(user)
    chats = [c for c in await _active(conn) if c[0] not in skip]
    after, stop = time.time() - LOOK_BACK_SECONDS, time.monotonic() + ALL_SECONDS
    gate = asyncio.Semaphore(AT_ONCE)

    async def one(chat_id: str, name: str) -> Optional[List[StyleItem]]:
        async with gate:
            left = stop - time.monotonic()
            if left <= 0:
                return None
            try:
                return await asyncio.wait_for(_of_chat(conn, chat_id, name, after), min(CHAT_SECONDS, left))
            except Exception as e:
                logger.info(f"WhatsApp chat {chat_id} not read for How you write: {type(e).__name__}")
                return None

    got = await asyncio.gather(*(one(*c) for c in chats))
    if chats and all(g is None for g in got):
        raise RuntimeError("no WhatsApp chat could be read")
    return _spread([g for g in got if g], limit)


def _spread(by_chat: List[List[StyleItem]], limit: int) -> List[StyleItem]:
    """At most ``limit`` items, the newest of every chat in turns; newest first."""
    out: List[StyleItem] = []
    for n in range(max((len(c) for c in by_chat), default=0)):
        out += [c[n] for c in by_chat if n < len(c)]
    return sorted(out[:limit], key=lambda i: i.at, reverse=True)


async def _voice(user: User, skip: Set[str], limit: int) -> List[StyleItem]:
    conn = _conn(user)
    said = [v for v in messages.own_transcripts(user.id) if v[0] not in skip]
    names = await waha.get_chat_id_to_name_map(conn) if said else {}
    out = [StyleItem(f"voice-{chat}-{int(at)}-{n}", _when(at), text, names.get(chat, chat.split("@")[0]), chat,
                     "group" if chat.endswith("@g.us") else "chat") for n, (chat, text, at) in enumerate(said)]
    return sorted(out, key=lambda i: i.at, reverse=True)[:limit]


def sources(user: User) -> List[StyleSource]:
    async def items(skip: Set[str], limit: int) -> List[StyleItem]:
        return await _items(user, skip, limit)

    async def chats() -> List[Tuple[str, str]]:
        return await _active(_conn(user))

    async def voice(skip: Set[str], limit: int) -> List[StyleItem]:
        return await _voice(user, skip, limit)

    async def voice_chats() -> List[Tuple[str, str]]:
        names = await waha.get_chat_id_to_name_map(_conn(user))
        return [(c, names.get(c, c.split("@")[0])) for c in dict.fromkeys(v[0] for v in messages.own_transcripts(user.id))]

    async def voice_count() -> int:
        return len(messages.own_transcripts(user.id))

    return [
        StyleSource(SOURCE, "WhatsApp messages", "What you wrote in your recent chats and groups.", items, chats),
        StyleSource(VOICE, "WhatsApp voice notes", "Notes you recorded and Dana wrote down since it last started.",
                    voice, voice_chats, voice_count),
    ]


async def thread(user: User, to: str, limit: int) -> Dict[str, Any]:
    """The chat ``to`` (a name or a chat id) names and its latest messages.

    Raises:
        ValueError: no chat, or several, match (a sentence).
    """
    conn = _conn(user)
    chat_id, name = await resolve.exact_chat(conn, to)
    try:
        rows = await messages.recent(conn, chat_id, limit)
    except Exception as e:
        logger.info(f"WhatsApp chat {chat_id} not read for a draft: {type(e).__name__}")
        return {"to_key": chat_id, "name": name, "messages": None}
    return {"to_key": chat_id, "name": name,
            "messages": [{k: m[k] for k in ("id", "at", "from_me", "sender", "text")} for m in rows]}


async def send(user: User, chat_id: str, text: str, reply_to: str = "") -> str:
    """Send ``text`` to exactly the chat ``chat_id`` (an id, never a name); the sent message's id.

    Raises:
        ValueError: it is no chat id, or WhatsApp did not take it (a sentence).
    """
    conn = _conn(user)
    if resolve.chat_of(chat_id) != chat_id:
        raise ValueError("That is not a WhatsApp chat. Nothing was sent.")

    async def call() -> str:
        return await messages.send_text(conn, chat_id, text, reply_to)
    return await action_log.tapped(user, "send_whatsapp_message",
                                   {"chat_id": chat_id, "text": text, **({"reply_to": reply_to} if reply_to else {})}, call,
                                   said=lambda: f"You sent a WhatsApp message to {tools.known_as(user, chat_id)}")
