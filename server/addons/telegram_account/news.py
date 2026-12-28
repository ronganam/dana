"""What Dana reads of the user's own Telegram when she goes over everything (docs/looks.md): people and groups that
wrote since the last look, and whose turn it is. Channels, bots, and muted or archived chats are left out."""

import asyncio
import logging
from typing import List, Optional

from core import cards
from core.addons import News, NewsContext, store
from core.addons.helpers import parse_time
from core.users import User
from addons.telegram_account import client as tg
from addons.telegram_account.addon import addon
from addons.telegram_account.config import ADDON

logger = logging.getLogger(__name__)

CHATS = 15              # read, the most recent
MESSAGES, SHOWN = 20, 3
AT_ONCE = 3
WAIT = 6.0
SERVICE = 777000        # Telegram's own notices and sign-in codes


@addon.news(rank=16)
async def news(user: User, ctx: NewsContext) -> Optional[News]:
    conn = store.get(user, ADDON)
    if conn is None:
        return None
    chats = [c for c in await tg.dialogs(conn)
             if c.type in ("private", "group") and not c.muted and not c.archived and c.id not in (SERVICE, tg.dana_bot_id())
             and not getattr(c.entity, "is_self", False) and (parse_time(c.at) or ctx.now) >= ctx.since][:CHATS]
    limit = asyncio.Semaphore(AT_ONCE)

    async def line(chat: tg.Chat) -> str:
        try:
            async with limit:
                found = await asyncio.wait_for(tg.messages(conn, chat, limit=MESSAGES), WAIT)
        except Exception as e:  # noqa: BLE001 - one chat that can't be read leaves the others
            logger.warning(f"A Telegram chat was not read for a look: {type(e).__name__}")
            return ""
        return _line(chat, [m for m in found if m.at and (parse_time(m.at) or ctx.since) >= ctx.since], ctx)
    return News([x for x in await asyncio.gather(*(line(c) for c in chats)) if x])


def _line(chat: tg.Chat, found: List[tg.Message], ctx: NewsContext) -> str:
    if not found:
        return ""
    group, n = chat.type == "group", len(found)
    turn = ("the user wrote last" if found[-1].mine else f"{chat.mentions} mention the user" if group and chat.mentions
            else "the user did not write last" if group else "WAITING FOR THE USER: they wrote last")
    said = " / ".join(f"{'the user' if m.mine else m.sender or chat.name}, {_at(m.at, ctx)}: {cards.clip(m.text, 130)}" for m in found[-SHOWN:])
    return (f"{chat.name} ({'group' if group else 'person'}, {n}{' or more' if n >= MESSAGES else ''} new message{'s' if n > 1 else ''}, "
            f"{turn}): {said} [chat {chat.id}]")


def _at(value: str, ctx: NewsContext) -> str:
    at = parse_time(value)
    if at is None:
        return ""
    at = at.astimezone(ctx.now.tzinfo)
    return f"{at:%H:%M}" if at.date() == ctx.now.date() else f"{at:%a} {at:%H:%M}"
