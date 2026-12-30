"""The calendar addon's composer hooks:

- self-check: ``calendar``;
- briefing: ``events`` (today's events; its facts are the first timed one and those that overlap);
- providers: ``events_today`` and ``events_near`` (Now's cache: today; yesterday to the day after tomorrow) and ``events_between`` (meeting cards),
  ``calendar_range``, ``calendar_add``, ``calendar_move`` and ``calendar_remove`` (changes.py: what the user taps on
  a matter, docs/matters.md);
- ``drive_facts``: the next event, for what Dana says as a drive starts (docs/speak.md);
- the dashboard's Calendar widget (``calendar``: today and tomorrow, and two weeks for its grid; drawn by
  ``web/widget.js``);
- jobs: ``starting`` (``calendar.event.starting`` before each event: event_types.py) and its daily prune.
"""

import asyncio
import datetime
import logging
from typing import Any, Dict, List, Optional

from core import clock
from core.addons import BriefingContext, Check, Field, Section, Unread, WidgetContext, helpers, store
from core.aloud import Fact, when
from core.cards import clip
from core.db import connection
from core.users import User
from addons.calendar import changes, config, event_types, events as calendar_events, today as calendar_today
from addons.calendar.addon import addon

logger = logging.getLogger(__name__)


def _hhmm(iso: Optional[str]) -> str:
    try:
        dt = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo:
            dt = dt.astimezone(clock.get_timezone())
        return dt.strftime("%H:%M")
    except (TypeError, ValueError):
        return ""


def _at(iso: str) -> datetime.datetime:
    dt = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=clock.get_timezone())


@addon.job(every=datetime.timedelta(minutes=1), timeout=50.0)
async def starting(user: User) -> int:
    """Announce the user's events that start in the next few minutes (``calendar.event.starting``)."""
    return await event_types.announce_starting(user)


@addon.job(daily="03:50")
async def prune_starting(user: User) -> int:
    """Forget announced event starts older than 30 days."""
    return event_types.prune(user)


@addon.selfcheck("calendar", "Calendar")
def check_calendar(user: User, now: datetime.datetime) -> Check:
    with connection() as conn:
        m = dict(conn.execute("SELECT * FROM system_marks WHERE key = ?",
                              (calendar_today.mark_key(user.id),)).fetchone() or {})
    ok_at, fail_at = helpers.parse_time(m.get("last_ok_at")), helpers.parse_time(m.get("last_fail_at"))
    if not ok_at and not fail_at:
        return Check(True, "not checked yet")
    if m.get("ok") == 0:
        return Check(False, f"failing since {helpers.ago(fail_at, now) if fail_at else 'never'}", ok_at,
                     title="The calendar can't be read",
                     why="Events are missing from Now and the briefing.",
                     blocks=[{"type": "text", "label": "Error", "text": m.get("detail") or "Unknown error"}])
    return Check(True, f"read {helpers.ago(ok_at, now)}", ok_at)


@addon.briefing("events", default=[], rank=20)
def briefing_events(user: User, ctx: BriefingContext) -> Optional[Section]:
    conn = store.get(user, config.ADDON)
    if conn is None:
        return None
    try:
        start = ctx.now.replace(hour=0, minute=0, second=0, microsecond=0)
        evs = calendar_events.list_events(conn, start, start + datetime.timedelta(days=1))
    except Exception as e:
        logger.info(f"Briefing: calendar unavailable ({e})")
        raise Unread("Your calendar") from e
    out = []
    for e in evs:
        if e["all_day"] and str(e["start"])[:10] != start.date().isoformat():
            continue
        out.append({"title": e["title"], "time": "all day" if e["all_day"] else _hhmm(e["start"]),
                    "end": "" if e["all_day"] else _hhmm(e["end"]), "location": e["location"][:80]})
    timed = [e for e in evs if not e["all_day"] and e["start"][:10] and _hhmm(e["start"])]
    points = [f"{_hhmm(e['start'])} {e['title']}" for e in timed[:1]]
    last = None                                        # of what already started, what ends last
    for e in (e for e in timed if e["end"] and not e.get("free")):
        if last and _at(e["start"]) < _at(last["end"]):
            points.append(f"{e['title']} at {_hhmm(e['start'])} overlaps {last['title']}, which ends at {_hhmm(last['end'])}")
        if not last or _at(e["end"]) > _at(last["end"]):
            last = e
    return Section(out, points=points)


@addon.provide("events_near")
async def provide_events_near(user: User, wait: float = 1.5) -> Optional[List[Dict[str, Any]]]:
    return await calendar_today.events_near(user, wait)


@addon.provide("events_today")
async def provide_events_today(user: User, wait: float = 1.5) -> Optional[List[Dict[str, Any]]]:
    return await calendar_today.events_today(user, wait)


# What starts within this is worth hearing about as the car starts.
DRIVE_AHEAD = datetime.timedelta(hours=3)


@addon.provide("drive_facts")
async def next_for_the_drive(user: User, now: datetime.datetime) -> List[Fact]:
    """The next event (two when they start together); with nothing soon, none."""
    ahead = [(_at(e["start"]).astimezone(now.tzinfo), e) for e in await calendar_today.events_near(user, 2.5) or [] if not e["all_day"] and not e.get("free")]
    ahead = sorted(((at, e) for at, e in ahead if now < at <= now + DRIVE_AHEAD), key=lambda x: x[0])
    return [Fact(f"event:{e['id']}", f"Next in the calendar, {when(at, now)}: “{clip(e['title'], 120)}”"
                 + (", online" if e.get("online") else f", at {clip(e['location'], 80)}" if e.get("location") else ""), 10)
            for at, e in ahead[:2] if at == ahead[0][0]]


@addon.provide("events_between")
async def provide_events_between(user: User, start: datetime.datetime, end: datetime.datetime,
                                 limit: int = 50) -> Optional[List[Dict[str, Any]]]:
    conn = store.get(user, config.ADDON)
    if conn is None:
        return None
    return await asyncio.to_thread(calendar_events.list_events, conn, start, end, limit)


@addon.provide("calendar_range")
async def provide_calendar_range(user: User, start: datetime.datetime, end: datetime.datetime) -> List[Dict[str, Any]]:
    """Every event of every calendar of the user's account in a range, or an exception: never a part of them."""
    return await asyncio.to_thread(changes.in_range, store.require(user, config.ADDON), start, end)


@addon.provide("calendar_add")
async def provide_calendar_add(user: User, title: str, start: str, end: str = "", notes: str = "") -> changes.Changed:
    return await changes.add(user, title, start, end, notes)


@addon.provide("calendar_move")
async def provide_calendar_move(user: User, event: Dict[str, Any], start: str) -> changes.Changed:
    return await changes.move(user, event, start)


@addon.provide("calendar_remove")
async def provide_calendar_remove(user: User, event: Dict[str, Any]) -> changes.Changed:
    return await changes.remove(user, event)


@addon.widget("calendar", title="Calendar", script="widget.js", icon="calendar-days", refresh=300,
              sizes=("medium", "wide", "large", "small"),
              settings=(Field("weeks", "Weeks shown at first (1 or 2)", "1", label="Weeks",
                              help="The grid starts on this many weeks; its 1W / 2W switch changes it on the spot."),),
              choices={"weeks": lambda user: [{"value": "1", "label": "One week"}, {"value": "2", "label": "Two weeks"}]},
              description="Your week at a glance: one or two weeks of events, today and tomorrow when small")
def calendar_widget(user: User, ctx: WidgetContext) -> Dict[str, Any]:
    """``days``: today and tomorrow (``{date, label, events}``); ``today``; ``weeks``: the two calendar weeks from
    the start of this one (``clock.week_start``), ``{start, days: [{date, events}] × 14}``, so the grid's 1W / 2W
    switch never waits. An event is ``{id, title, start, end, all_day, location, calendar_id}``."""
    conn = store.require(user, config.ADDON)
    start = ctx.now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = start - (start.date() - clock.week_start(start.date()))
    found = calendar_events.list_events(conn, week_start, week_start + datetime.timedelta(days=14), limit=250)
    tz = ctx.now.tzinfo

    def on(day: datetime.date) -> List[Dict[str, Any]]:
        return [{k: e.get(k) for k in ("id", "title", "start", "end", "all_day", "location", "calendar_id")}
                for e in found if _on_day(e, day, tz)]

    days = [{"date": (start + datetime.timedelta(days=offset)).date().isoformat(), "label": label,
             "events": on((start + datetime.timedelta(days=offset)).date())}
            for offset, label in ((0, "Today"), (1, "Tomorrow"))]
    grid = [{"date": d.isoformat(), "events": on(d)}
            for d in ((week_start + datetime.timedelta(days=i)).date() for i in range(14))]
    return {"today": start.date().isoformat(), "days": days,
            "weeks": {"start": week_start.date().isoformat(), "days": grid}}


def _local_date(value: Any, tz: Any, end: bool = False) -> Optional[datetime.date]:
    """The local date of an event's start / end (an end is exclusive: an all-day one, or one at midnight, is
    the day before's)."""
    text = str(value or "")
    if not text:
        return None
    if len(text) == 10:
        d = datetime.date.fromisoformat(text)
        return d - datetime.timedelta(days=1) if end else d
    moment = datetime.datetime.fromisoformat(text)
    moment = (moment if moment.tzinfo is not None else moment.replace(tzinfo=tz)).astimezone(tz)
    if end and moment.time() == datetime.time(0, 0):
        return moment.date() - datetime.timedelta(days=1)   # ends at midnight: not on the next day
    return moment.date()


def _on_day(event: Dict[str, Any], day: datetime.date, tz: Any) -> bool:
    """Whether ``event`` takes part of ``day`` (local)."""
    try:
        first = _local_date(event.get("start"), tz)
        last = _local_date(event.get("end"), tz, end=True) or first
    except ValueError:
        return False
    return first is not None and first <= day <= max(first, last or first)
