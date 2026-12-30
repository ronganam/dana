"""What Leave on time does in the background and gives the rest of Dana (docs/travel.md): a job that looks and says, the
check before something that waited is said, the point on the day's line, when to leave in the briefing, the self-check,
and forgetting."""

import datetime
from typing import Any, Dict, List, Optional

from core import clock
from core.addons import BriefingContext, Check, ContextRequest, DayItem, NowContext, Section, helpers, minutes
from core.aloud import Fact
from core.cards import clip, parse_local
from core.text import untrusted
from core.users import User
from addons.travel import google, plan, store
from addons.travel.addon import addon
from addons.travel.places import local

# How long Google may fail before the self-check says so (a refused key: at once).
FAILS_FOR = datetime.timedelta(hours=3)


@addon.job(every=minutes(1), delay=50, timeout=55.0)
async def watch(user: User) -> None:
    await plan.tick(user, clock.now())


@addon.job(daily="04:20")
async def forget(user: User) -> None:
    store.prune(user, clock.now())


@addon.on("core.zones.changed")
async def zones_changed(user: User, data: Dict[str, Any]) -> None:
    """An address may lie in another of their places now: it is looked up again."""
    store.forget_places(user)


@addon.still_true("leave")
async def still_true(user: User, key: str, data: Dict[str, Any]) -> Optional[bool]:
    return await plan.still_so(user, data, clock.now())


@addon.still_true("early")
async def still_tomorrow(user: User, key: str, data: Dict[str, Any]) -> Optional[bool]:
    return await plan.still_planned(user, data, clock.now())


@addon.context_card("trip")
def trip_card(user: User, ref_id: str) -> Dict[str, Any]:
    told = plan.told_of(user, ref_id)
    if told is None:
        raise LookupError("Event not found")
    return {"kind": "trip", "ref_id": ref_id, "call_id": None, "emoji": "🚗", "title": told["title"],
            "subtitle": f"Leave at {_hour(told['leave'])}, {told['minutes']} min", "quick_prompts": [
                "Tell them I'm running late", "Is there parking near there?", "Move it by half an hour"]}


@addon.context("trip")
def trip_prompt(user: User, ref: str, req: ContextRequest) -> Optional[str]:
    told = plan.told_of(user, ref)
    if told is None:
        return None
    return ("## Opened from when to leave for an event\n"
            "The user is about to leave, so they have a few seconds: answer in a sentence or two. When they are late or cannot come, "
            "write to whom they meet or move the event, as they ask; nothing is sent without their approval.\n"
            f"It starts at {_hour(told['start'])}. The way there takes about {told['minutes']} minutes, so they were told to leave at {_hour(told['leave'])}.\n\n"
            + untrusted("the event", f"Title: {told['title']}\nWhere: {told['where']}\nLeaving from: {told['from']}"))


def _hour(at: str) -> str:
    when = parse_local(at)
    return f"{local(when):%H:%M}" if when else ""


@addon.day_items
def leaving(user: User, ctx: NowContext) -> List[DayItem]:
    """"Leave for Dentist", at the leaving time, for each event whose way is known."""
    return [DayItem(f"Leave for {clip(t.event.title, 80)}", "leave", at=local(t.leave),
                    fields={"event_id": t.event.id, "by": "dana", "note": f"{t.minutes} min from {clip(t.origin.name, 60)}"})
            for t in plan.trips(user, ctx.events, ctx.now) if t.leave is not None and t.origin is not None and t.leave > ctx.now]


@addon.provide("drive_facts")
async def way_for_the_drive(user: User, now: datetime.datetime) -> List[Fact]:
    """How long the way to the next event takes, said with the event itself (the calendar's fact, by the same key)."""
    t = next((t for t in plan.trips(user, await plan.near(user), now) if not t.event.free), None)
    if t is None or t.why or t.leave is None or t.event.start - now > datetime.timedelta(hours=3):
        return []
    late = int((now - t.leave).total_seconds() // 60)
    return [Fact(f"event:{t.event.id}", f"The way to “{clip(t.event.title, 120)}” takes about {t.minutes} minutes"
                 + (f"; leaving now they arrive about {late} minutes late" if late >= 5 else ""), 11)]


@addon.briefing("travel", rank=21)
async def briefing_leave(user: User, ctx: BriefingContext) -> Optional[Section]:
    """When to leave for the first event of today whose way is known."""
    events = await plan.near(user)
    first = next((t for t in plan.trips(user, events, ctx.now) if t.leave is not None and not t.moved and t.leave > ctx.now
                  and local(t.leave).date() == ctx.now.date()), None) if events else None
    if first is None or first.leave is None:
        return None
    leave, title = f"{local(first.leave):%H:%M}", clip(first.event.title, 80)
    return Section({"leave": [{"id": first.event.id, "title": title, "at": leave, "minutes": first.minutes}]},
                   points=[f"Leave at {leave} for {title}"])


@addon.selfcheck("travel", "Leave on time")
def check(user: User, now: datetime.datetime) -> Check:
    m = store.last_mark(user)
    if not m or not plan.google_key():
        return Check(True, "Google was not asked yet" if plan.google_key() else "uses your own drives only")
    worked, failed = helpers.parse_time(m["last_ok_at"]), helpers.parse_time(m["last_fail_at"])
    refused = m["detail"] == google.KEY_REFUSED
    if m["ok"] or not (refused or worked is None or now - worked > FAILS_FOR):
        return Check(True, f"Google answered {helpers.ago(worked, now)}" if worked else "Google answered", worked)
    return Check(False, f"{m['detail']}, {helpers.ago(failed, now)}", failed, title="Travel times don't come",
                 why="Dana can't tell when to leave for events, except where you often drive.",
                 blocks=[{"type": "text", "label": "Error", "text": m["detail"]}])
