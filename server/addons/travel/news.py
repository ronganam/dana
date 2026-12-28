"""What Dana reads of the way to the coming events when she goes over everything (docs/looks.md): when to leave, where it
is known. Only what was already worked out: nothing is asked of a map here."""

from typing import Optional

from core import cards
from core.addons import News, NewsContext
from core.addons.helpers import when_phrase
from core.users import User
from addons.travel import plan
from addons.travel.addon import addon


@addon.news(rank=8)
async def news(user: User, ctx: NewsContext) -> Optional[News]:
    out = []
    for t in plan.trips(user, await plan.near(user), ctx.now):
        if t.why or t.leave is None or t.minutes is None:
            continue
        there = t.place.name if t.place and t.place.name else t.event.location
        out.append(f"{'TIME TO LEAVE HAS PASSED: ' if t.leave < ctx.now else ''}Leave at {when_phrase(t.leave, ctx.now)} for "
                   f"“{cards.clip(t.event.title, 120)}” ({when_phrase(t.event.start, ctx.now)}, {cards.clip(there, 100)}): {t.minutes} min"
                   + (f" from {t.origin.name}" if t.origin and t.origin.name else "") + f" [event_id {t.event.id}]")
    return News(open=out)
