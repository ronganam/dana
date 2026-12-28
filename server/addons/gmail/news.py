"""What Dana reads of the mail when she goes over everything (docs/looks.md): what came since the last look, without
ads, social networks and forums; which of it the user answered; and what they starred, or Gmail marked important and
they never opened, in the last week."""

import datetime
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core import cards, clock
from core.addons import Connection, News, NewsContext, store
from core.users import User
from addons.gmail import client, content, tools
from addons.gmail.addon import addon
from addons.gmail.config import ADDON

NO_ADS = "-in:sent -in:drafts -category:promotions -category:social -category:forums"
NEW_MOST, SENT_MOST, OPEN_MOST = 40, 40, 15


@addon.news(rank=20)
async def news(user: User, ctx: NewsContext) -> Optional[News]:
    conn = store.get(user, ADDON)
    if conn is None:
        return None
    came, sent, kept = await client.run(_read, conn, int(ctx.since.timestamp()))
    answered: Dict[str, int] = {}
    for m in sent:
        answered[m.get("threadId") or ""] = max(answered.get(m.get("threadId") or "", 0), _ms(m))
    new = [_line(m, ctx.now, answered) for m in came]
    if len(came) >= NEW_MOST:
        new.append(f"There may be more mail than these {NEW_MOST}: search_emails")
    seen = {m.get("id") for m in came}
    return News(new, [_line(m, ctx.now, answered) for m in kept if m.get("id") not in seen])


def _read(conn: Connection, since: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    return (tools._find(conn, f"in:inbox after:{since} {NO_ADS}", (), NEW_MOST),
            tools._find(conn, f"in:sent after:{since}", (), SENT_MOST),
            tools._find(conn, f"in:inbox newer_than:7d {{is:starred (is:important is:unread)}} {NO_ADS}", (), OPEN_MOST))


def _ms(message: Mapping[str, Any]) -> int:
    try:
        return int(message.get("internalDate") or 0)
    except (TypeError, ValueError):
        return 0


def _line(message: Mapping[str, Any], now: datetime.datetime, answered: Mapping[str, int]) -> str:
    s, labels = content.summary(message), set(message.get("labelIds") or [])
    at = clock.from_timestamp(_ms(message) / 1000)
    files = [a["name"] for a in content.attachments(message.get("payload"))]
    state = [w for w, yes in (("starred", "STARRED" in labels), ("important", "IMPORTANT" in labels), ("not opened yet", s["unread"]),
                              ("the user answered it", answered.get(s["thread_id"], 0) > _ms(message))) if yes]
    when = f"{at:%H:%M}" if at.date() == now.date() else f"{at:%a} {at.day} {at:%b} {at:%H:%M}"
    return (f"{cards.clip(s['from'], 90)}, {when}: “{cards.clip(s['subject'], 140)}”: {cards.clip(s['snippet'], 180)}"
            + (f" Files: {cards.clip(', '.join(files), 120)}." if files else "") + (f" ({', '.join(state)})" if state else "")
            + f" [message_id {s['id']}]")
