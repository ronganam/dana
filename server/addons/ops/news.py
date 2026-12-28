"""What Dana reads of the servers when she goes over everything (docs/looks.md): the alerts that fire now and nobody silenced."""

from typing import Optional

from core import cards
from core.addons import News, NewsContext
from core.addons.helpers import ago, at_most, parse_time
from core.users import User
from addons.ops import tools
from addons.ops.addon import addon

MOST = 10


@addon.news(rank=85)
async def news(user: User, ctx: NewsContext) -> Optional[News]:
    new, old, seen = [], [], set()
    for a in await tools._manager_alerts():
        labels, status = a.get("labels") or {}, a.get("status") or {}
        name = str(labels.get("alertname") or "")
        text = cards.clip((a.get("annotations") or {}).get("summary") or (a.get("annotations") or {}).get("description"), 240)
        if (not name or name in tools.HOUSEKEEPING or labels.get("severity") in ("info", "none") or status.get("silencedBy")
                or status.get("inhibitedBy") or (name, text) in seen):
            continue
        seen.add((name, text))
        since = parse_time(a.get("startsAt"))
        line = f"Alert {name}" + (f", since {ago(since, ctx.now)}" if since else "") + (f": {text}" if text else "") + f" [alertname {name}]"
        (new if since and since >= ctx.since else old).append(line)
    return News(new[:MOST], at_most(old, MOST, "list_alerts"))
