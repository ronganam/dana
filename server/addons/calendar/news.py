"""What Dana reads of the calendar when she goes over everything (docs/looks.md): the days ahead, and first of all what
cannot be: events that overlap, and places too close in time to get from one to the other. Both are computed here: a
model that reads twenty events does not see them reliably."""

import asyncio
import datetime
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from core import cards
from core.addons import News, NewsContext, store
from core.addons.helpers import at_most, on_day, parse_time
from core.users import User
from addons.calendar import client, config, events
from addons.calendar.addon import addon

DAYS, WEEK_DAYS = 8, 15
GAP = datetime.timedelta(minutes=15)                # less than this between two different places is said
EARLY, LATE = datetime.time(7), datetime.time(22)   # a start outside these is said
OPEN_MOST = 40


@dataclass(frozen=True)
class Event:
    raw: Dict[str, Any]
    start: datetime.datetime
    end: datetime.datetime

    @property
    def title(self) -> str:
        return f"“{cards.clip(self.raw['title'], 120)}”"

    @property
    def ref(self) -> str:
        return f"[event_id {self.raw['id']}, calendar_id {self.raw['calendar_id']}]"

    @property
    def hours(self) -> str:
        return f"{self.start:%H:%M}–{self.end:%H:%M}" + (f" ({self.end:%a})" if self.end.date() != self.start.date() else "")


@addon.news(rank=5)
async def news(user: User, ctx: NewsContext) -> Optional[News]:
    conn = store.get(user, config.ADDON)
    if conn is None:
        return None
    fixed = client.read_only(await asyncio.to_thread(client.calendar_list, conn))
    until = ctx.now + datetime.timedelta(days=WEEK_DAYS if ctx.week else DAYS)
    found = _events(await asyncio.to_thread(events.list_events, conn, ctx.now, until, 100, True), ctx.now)
    new = []
    for e in found:
        created, updated = parse_time(e.raw.get("created")), parse_time(e.raw.get("updated"))
        word = "Added" if created and created >= ctx.since else "Changed" if updated and updated >= ctx.since else ""
        if word:
            new.append(f"{word}: {_line(e, ctx.now, ref=False)}")
    return News(new, at_most(collisions(found, ctx.now) + [_line(e, ctx.now, read_only=e.raw["calendar_id"] in fixed) for e in found], OPEN_MOST, "search_calendar"))


def _events(raw: Sequence[Dict[str, Any]], now: datetime.datetime) -> List[Event]:
    """Each event once (the same one is often in two calendars), soonest first, its times local."""
    out, seen = [], set()
    for r in raw:
        start, end = cards.parse_local(r["start"]), cards.parse_local(r["end"])
        if start is None:
            continue
        start, end = start.astimezone(now.tzinfo), (end or start).astimezone(now.tzinfo)
        same = (start, end, str(r["title"]).casefold())
        if same not in seen:
            seen.add(same)
            out.append(Event(r, start, end))
    return sorted(out, key=lambda e: (e.start, not e.raw["all_day"]))


def collisions(found: Sequence[Event], now: datetime.datetime) -> List[str]:
    """What cannot both happen, soonest first; an event that does not block the time (``free``) or takes the whole day collides with nothing."""
    busy = [e for e in found if not e.raw["all_day"] and not e.raw["free"] and e.end > e.start]
    out = []
    for i, a in enumerate(busy):
        for b in busy[i + 1:]:
            if b.start >= a.end + GAP:
                break                               # sorted by start: nothing after b is nearer
            day = on_day(b.start.date(), now.date())
            pair = f"{a.title} {a.hours}", f"{b.title} {b.hours}"
            if b.start < a.end:
                both = int((min(a.end, b.end) - b.start).total_seconds() // 60)
                out.append(f"CLASH: {day}: {pair[0]} and {pair[1]} overlap by {both} min")
            elif _apart(a.raw, b.raw):
                gap = int((b.start - a.end).total_seconds() // 60)
                out.append(f"TOO TIGHT: {day}: {pair[0]} ends at {cards.clip(a.raw['location'], 80)}, and {gap} min later {pair[1]} "
                           f"starts at {cards.clip(b.raw['location'], 80)}")
    return out


def _apart(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Both have a place to be at, and not the same one."""
    x, y = (" ".join(str(e["location"] or "").casefold().split()) for e in (a, b))
    return bool(x and y) and not (a["online"] or b["online"]) and x not in y and y not in x


def _line(e: Event, now: datetime.datetime, ref: bool = True, read_only: bool = False) -> str:
    """An event as the model reads it; ``ref``: with its ids, once, in the list of the days ahead (they are
    long); one in a calendar that can only be read says so instead."""
    r, bits = e.raw, []
    day = "now, since" if e.start <= now and not r["all_day"] else on_day(e.start.date(), now.date())
    if r["all_day"]:
        last = (e.end - datetime.timedelta(days=1)).date()        # Google's end is the day after
        when = f"{on_day(max(e.start.date(), now.date()), now.date())}, all day" + (f" until {last:%a} {last.day} {last:%b}" if last > e.start.date() else "")
    else:
        when = f"{day} {e.hours}"
        if e.start.time() < EARLY or e.start.time() >= LATE:
            bits.append("at an unusual hour")
    if r["location"]:
        bits.append(f"at {cards.clip(r['location'], 100)}")
    if r["online"]:
        bits.append("online")
    if r["attendees"]:
        names = [str(x) for x in r["attendees"]]
        bits.append("with " + ", ".join(cards.clip(x, 40) for x in names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else ""))
    if r["free"]:
        bits.append("does not block the time")
    return f"{when}: {e.title}" + "".join(f", {b}" for b in bits) + ("" if not ref else " (read only: it can't be changed from here)" if read_only else f" {e.ref}")
