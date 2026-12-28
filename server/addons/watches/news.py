"""What Dana reads of the watches when she goes over everything (docs/looks.md): what each found since the last look.
A repeating reminder that rang found nothing."""

from typing import Optional

from core import cards
from core.addons import News, NewsContext
from core.addons.helpers import when_phrase
from core.db import connection
from core.users import User
from addons.watches import actions, spec, store
from addons.watches.addon import addon


@addon.news(rank=50)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    with connection() as conn:
        reminders = {r["id"] for r in conn.execute("SELECT id FROM watches WHERE user_id = ? AND kind = 'reminder'", (user.id,))}
    out = []
    for f in store.fires_since(user, ctx.since):
        did = [a for a in f["actions"] if a.get("status") in (actions.DONE, actions.HELD, actions.FAILED) and not a.get("said")]
        if f["watch_id"] in reminders or not did:
            continue
        at = spec.parse_local(f["at"])
        note = next((str(a.get("reply") or a.get("detail")) for a in did if a.get("reply") or a.get("detail")), "")
        held = any(a["status"] == actions.HELD for a in did)
        out.append(f"“{f['title']}”" + (f", {f['times']} times, the last" if f["times"] > 1 else "") + (f" {when_phrase(at, ctx.now)}" if at else "")
                   + (f": {cards.clip(note, 300)}" if note else "") + (" (waits for the user's OK)" if held else "")
                   + (" (it failed)" if all(a["status"] == actions.FAILED for a in did) else "") + f" [watch_id {f['watch_id']}]")
    return News(out)
