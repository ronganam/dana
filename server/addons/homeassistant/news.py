"""What Dana reads of the home when she goes over everything (docs/looks.md): devices that stopped answering days ago.
Not what is on or off: that is no news."""

import datetime
from typing import Optional

from core.addons import News, NewsContext, store
from core.addons.helpers import at_most, parse_time
from core.users import User
from addons.homeassistant import client, home_map
from addons.homeassistant.addon import addon
from addons.homeassistant.config import ADDON

GONE = datetime.timedelta(days=2)
MOST = 10


@addon.news(rank=80)
async def news(user: User, ctx: NewsContext) -> Optional[News]:
    conn = store.get(user, ADDON)
    known = home_map.known_devices(user)
    if conn is None or not known:
        return None
    gone = []
    for s in await client.cached_states(conn):
        since = parse_time(s.get("last_changed"))
        if s.get("state") != "unavailable" or s.get("entity_id") not in known or since is None or ctx.now - since < GONE:
            continue
        name, area = known[s["entity_id"]]
        gone.append((since, f"Not answering for {(ctx.now - since).days} days: {name or s['entity_id']}" + (f" ({area})" if area else "")
                     + f" [entity_id {s['entity_id']}]"))
    return News(open=at_most([line for _, line in sorted(gone, reverse=True)], MOST, "get_ha_exposed_entities"))
