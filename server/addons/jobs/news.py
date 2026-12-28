"""What Dana reads of her own jobs when she goes over everything (docs/looks.md): those that wait for the user, those
that just ended, and in a word those still going on, so that no idea does the same work again."""

from typing import Any, Dict, Optional

from core import cards
from core.addons import News, NewsContext
from core.addons.helpers import ago, parse_time
from core.users import User
from addons.jobs import payloads, store
from addons.jobs.addon import addon


@addon.news(rank=45)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    active = store.list_for(user, (store.ACTIVE,))
    active.sort(key=lambda j: j["waiting_on"] != "you")
    lines = {j["id"]: _line(j, ctx) for j in active}
    asks = [lines.pop(j["id"]) for j in active if j["waiting_on"] == "you" and (parse_time(j["needs_since"]) or ctx.since) > ctx.since]
    ended = [f"{'Done' if j['status'] == store.DONE else 'Stopped'}: {j['title']}" + (f": {cards.clip(j['outcome'], 240)}" if j["outcome"] else "")
             + f" [job {j['id']}]" for j in store.list_for(user, (store.DONE, store.STOPPED), 20)
             if (parse_time(j["closed_at"]) or ctx.since) > ctx.since]
    return News(asks + ended, list(lines.values()))


def _line(j: Dict[str, Any], ctx: NewsContext) -> str:
    since = parse_time(j["needs_since"])
    if j["waiting_on"] == "you":
        how = f"WAITS FOR THE USER{f' (since {ago(since, ctx.now)})' if since else ''}: {cards.clip(j['ask'] or j['state'], 240)}"
    else:
        how = "Dana is on it" + (" and waits for somebody else" if j["waiting_on"] == "them" else "")
        how += f": {cards.clip(j['state'], 180)}" if j["state"] else ""
        how += f". Next: {cards.clip(j['next_text'], 120)}" if j["next_text"] else ""
    due = payloads.due_label(j["due"], ctx.now)
    return f"Job “{j['title']}”" + (f", due {due}" if due else "") + f": {how} [job {j['id']}]"
