"""What Dana reads of WhatsApp when she goes over everything (docs/looks.md): each chat somebody wrote in since the last
look, and whose turn it is. Nothing is downloaded or transcribed."""

import asyncio
import datetime
import logging
from typing import Any, Dict, List, Optional

import httpx

from core import cards
from core.addons import Connection, News, NewsContext, store
from core.addons.helpers import at_most, parse_time
from core.users import User
from addons.whatsapp import accounts, client as waha, contacts, event_types, messages
from addons.whatsapp.addon import addon
from addons.whatsapp.config import ADDON

logger = logging.getLogger(__name__)

CHATS = 50              # looked at: those with the newest messages
READ = 30               # of them, read: the others are said by their last message alone
MESSAGES = 30           # of each chat
AT_ONCE = 6
WAIT = 8.0              # seconds for one chat, and for the list
SHOWN = 3               # the last messages of a chat, in its line


@addon.news(rank=15)
async def news(user: User, ctx: NewsContext) -> Optional[News]:
    conn = store.get(user, ADDON)
    if conn is None:
        return None
    since, chats = ctx.since.timestamp(), []
    for chat in await _chats(conn):
        jid = messages._id_of(chat)
        last = chat.get("lastMessage") or {}
        if (event_types.chat_kind(jid) in ("person", "group") and messages._ts(last) >= since
                and not (chat.get("archived") or (chat.get("_chat") or {}).get("archived"))
                and accounts.account_key(jid) != accounts.account_key(conn.account)):
            chats.append((jid, chat))
    chats.sort(key=lambda c: -messages._ts(c[1].get("lastMessage") or {}))
    names = await waha.get_chat_id_to_name_map(conn) if chats else {}
    limit = asyncio.Semaphore(AT_ONCE)

    async def line(place: int, jid: str, chat: Dict[str, Any]) -> str:
        found: List[Dict[str, Any]] = []
        if place < READ:
            try:
                async with limit:
                    found = await asyncio.wait_for(messages.recent(conn, jid, MESSAGES), WAIT)
            except (httpx.HTTPError, asyncio.TimeoutError, ValueError) as e:
                logger.warning(f"A WhatsApp chat was not read for a look: {type(e).__name__}")
        name = contacts.saved_name(user, jid) or chat.get("name") or names.get(jid) or jid.split("@")[0]
        return _line(name, jid, [m for m in found if m["at"] and (parse_time(m["at"]) or ctx.since) >= ctx.since],
                     chat.get("lastMessage") or {}, len(found) >= MESSAGES, ctx.now)
    return News(at_most(list(await asyncio.gather(*(line(i, *c) for i, c in enumerate(chats)))), CHATS, "find_last_chats"))


async def _chats(conn: Connection) -> List[Dict[str, Any]]:
    url, headers, session = waha.config(conn)
    async with httpx.AsyncClient() as client:
        r = await client.get(waha.api_url(conn, session, "chats", "overview"), headers=headers, params={"limit": CHATS}, timeout=WAIT)
        if r.status_code != 200:
            r = await client.get(waha.api_url(conn, session, "chats"), headers=headers, params={"limit": CHATS}, timeout=WAIT)
    r.raise_for_status()
    return [c for c in r.json() or [] if isinstance(c, dict)]


def _line(name: str, jid: str, found: List[Dict[str, Any]], last: Dict[str, Any], more: bool, now: datetime.datetime) -> str:
    group = event_types.chat_kind(jid) == "group"
    read = bool(found)
    if not read:                        # only the chat's last message is known
        found = [{"from_me": bool(last.get("fromMe")), "sender": "somebody" if group else name, "text": str(last.get("body") or "") or "(a file)",
                  "at": datetime.datetime.fromtimestamp(messages._ts(last), datetime.timezone.utc).isoformat()}]
        count = "new messages"
    else:
        n = len(found)
        count = f"{n}{' or more' if more and n >= MESSAGES else ''} new message{'s' if n > 1 else ''}"
    mine = sum(1 for m in found if m["from_me"])
    if found[-1]["from_me"]:
        turn = "the user wrote last"
    elif group:
        turn = "the user wrote there too" if mine else "the user wrote nothing" if read else "not read"
    else:
        turn = "WAITING FOR THE USER: they wrote last" + (", after the user's own message" if mine else "")
    said = " / ".join(f"{'the user' if m['from_me'] else m['sender'] or name}, {_at(m['at'], now)}: {cards.clip(m['text'], 130)}"
                      for m in found[-SHOWN:])
    return f"{name} ({'group' if group else 'person'}, {count}, {turn}): {said} [chat_id {jid}]"


def _at(value: Any, now: datetime.datetime) -> str:
    at = parse_time(value)
    if at is None:
        return ""
    at = at.astimezone(now.tzinfo)
    return f"{at:%H:%M}" if at.date() == now.date() else f"{at:%a} {at:%H:%M}"
