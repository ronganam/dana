"""What Dana reads of the matters when she goes over everything (docs/looks.md): what is open with a business or an
office (a delivery, a booking, a bill, a refund), what does not add up in it, and what a message only claims."""

import datetime
from typing import Any, Dict, List, Optional

from core import cards
from core.addons import News, NewsContext
from core.addons.helpers import at_most, on_day
from core.users import User
from addons.matters import checks, records, store
from addons.matters.addon import addon
from addons.matters.moments import Moment
from addons.matters.screens import DUE, STATUS

# Where a matter's latest message can be read: the name of the id its tool takes.
IDS = {"gmail": ("message_id", "ref"), "whatsapp": ("chat_id", "to_key"), "call": ("call_id", "ref")}
OPEN_MOST = 40


@addon.news(rank=30)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    entries = store.entries(user)
    sources, wrong = store.latest_sources(user), store.flags(user)
    by_matter: Dict[str, List[Dict[str, Any]]] = {}
    for f in wrong:
        by_matter.setdefault(f["matter_id"], []).append(f)
    entries.sort(key=lambda e: (e.matter.id not in by_matter, _next(e.matter, ctx.now)))
    lines = {e.matter.id: _line(e, by_matter.get(e.matter.id, []), sources.get(e.matter.id), ctx.now) for e in entries}
    told = sorted((e for e in entries if e.matter.told and e.matter.told >= ctx.since), key=lambda e: e.matter.told, reverse=True)
    fresh = [lines.pop(e.matter.id) for e in told]
    return News(fresh, at_most(list(lines.values()), OPEN_MOST, "the Matters page"))


def _next(m: records.Matter, now: datetime.datetime) -> datetime.datetime:
    """The nearest date still ahead of it; without one, the end of time."""
    ahead = [x.begins for x in (m.starts_at, m.due_at, m.cancel_by) if x is not None and x.passes > now]
    return min(ahead, default=datetime.datetime.max.replace(tzinfo=datetime.timezone.utc))


def _day(at: Moment, now: datetime.datetime) -> str:
    return on_day(at.day, now.date()) + (f" at {at.time:%H:%M}" if at.time else "")


def _line(e: store.Entry, wrong: List[Dict[str, Any]], source: Optional[Dict[str, Any]], now: datetime.datetime) -> str:
    m, bits = e.matter, []
    if m.starts_at:
        bits.append(_day(m.starts_at, now))
    if m.was:
        bits.append(f"moved, it was {_day(m.was, now)}")
    if m.due_at:
        bits.append(f"{DUE.get(m.type, 'By').lower()} {_day(m.due_at, now)}" + (" (PASSED)" if m.due_at.passes <= now else ""))
    if m.cancel_by and m.cancel_by.passes > now:
        bits.append(f"free cancellation until {_day(m.cancel_by, now)}")
    if m.amount:
        bits.append(checks.money(m.amount, m.currency))
    if m.reference:
        bits.append(f"number {m.reference}")
    if STATUS.get(m.status):
        bits.append(f"they said: {STATUS[m.status].lower()}")
    if e.wrote_at:
        bits.append(f"the user wrote to them {on_day(e.wrote_at.astimezone(now.tzinfo).date(), now.date())}")
    text = records.label(m.type, m.party) + (f" ({cards.clip(m.what, 80)})" if m.what else "") + (": " + ", ".join(bits) if bits else "")
    for f in wrong:
        text += f". DOES NOT ADD UP: {cards.clip(f['title'], 100)}" + (f": {cards.clip(f['text'], 160)}" if f["text"] else "")
    for c in checks.open_claims(m, now):
        text += f". Only claimed, by {cards.clip(c.sender, 60)}: " + ("cancelled" if c.record.status == records.CANCELLED else f"now {_day(c.to, now)}" if c.to else "a change")
    name, column = IDS.get(source["source"], ("", "")) if source else ("", "")
    return text + (f" [{name} {source[column]}]" if source and name and source.get(column) else "")
