"""When to leave for each event ahead, and saying so once (docs/travel.md).

- :func:`trips` puts together, from the calendar and what is kept, what is known of each event: where from, how long,
  when to leave, or why not. It asks nobody, so the page and the day's line use it too.
- :func:`tick` (every minute) looks again at the events whose time has come (:func:`look`) and says what is due: once
  shortly before the leaving time, and once more when it has come and they are still there (:func:`goes`). Once they left,
  or the event is gone, what was said goes from their devices.
- In the evening it also looks at tomorrow's early events, and says when to leave for one while the user is still up
  (:func:`tell_early`): in the morning it would come while they sleep.
"""
from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass, replace
from time import monotonic
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from core import clock, notify, routine, shade, speak, speak_store, wake_window, wrist, zones as zone_store
from core.addons import registry
from core.cards import clip
from core.users import User
from addons.travel import drives, google, store
from addons.travel.addon import addon
from addons.travel.places import (NOT_SURE_WHY, THERE_WHY, UTC, WIDE_WHY, UNKNOWN_WHY, Event, Place, here_of, local, origin_of,
                                  place_of, settled, upcoming)
from addons.travel.store import CAR, TRANSIT, Known

logger = logging.getLogger(__name__)

MINUTE = datetime.timedelta(minutes=1)
KIND, EARLY_KIND = "travel.leave", "travel.early"
PAGE = "/screens/travel/leave"
# Minutes before the leaving time at which Dana looks again.
LOOKS = (180, 90, 60, 45, 30, 20, 10, 0)
# The way is taken to be this long until it is known, only to choose when to look first.
FIRST_GUESS = 60
AHEAD = datetime.timedelta(minutes=LOOKS[0] + FIRST_GUESS)
# A longer way is a trip the user plans, a shorter one is next door.
LONGEST, SHORTEST = 180, 4
TELL_BEFORE = 15 * MINUTE
# Who has not left by the leaving time is told so for this long after it.
GO_FOR = 10 * MINUTE
# After it was said, an earlier leaving time is said again from this much; an event moved this much is a new one.
MOVED = 10 * MINUTE
# With traffic, a time older than this is not said.
FRESH = 40 * MINUTE
# A way just asked about is not asked again (seconds; under the 10 minutes between two looks).
CACHE_SECONDS, CACHE_MAX = 8 * 60, 500
CALENDAR_WAIT = 5.0
# Leaving before this hour (later for who wakes later) is said the evening before: Dana looks from EVENING on, and it
# helps until TOLD_BY.
EARLY, EVENING, TOLD_BY = datetime.time(8), datetime.time(18), datetime.time(21, 45)
# In the evening a way that could not be found out is asked about again after this.
EVENING_AGAIN = 30 * MINUTE

DRIVES, GOOGLE = "drives", "google"
SOURCES = {DRIVES: "your own drives", GOOGLE: "Google"}
FREE_WHY = "It is marked as free time"
FAR_WHY, NEAR_WHY = "It is more than 3 hours away", "It is right by where you leave from"
NO_KEY_WHY = "Dana doesn't know how long the way takes"
LIMIT_WHY = f"Dana asked Google {store.CALLS_A_DAY} times today, the most for one day"
NO_WAY_WHY = "Google found no way there"
SAME_WHY = "It is at the same place as the event before it"

_ways: Dict[Tuple[str, str, int], Tuple[float, int]] = {}
_told_early: Set[Tuple[str, str]] = set()
_told_go: Set[Tuple[str, str]] = set()


@dataclass(frozen=True)
class Trip:
    """What is known about getting to ``event``. ``why``: why Dana will not say when to leave (then nothing after it
    counts). ``place``: where it is; ``origin``: where from; ``trip``: these and how, as one text; ``row``: what is kept
    of it, still about this event at this time and place. ``minutes``, ``source`` and ``leave`` once known."""
    event: Event
    why: str = ""
    place: Optional[Place] = None
    origin: Optional[Place] = None
    trip: str = ""
    row: Optional[Known] = None
    moved: bool = False
    minutes: Optional[int] = None
    source: str = ""
    leave: Optional[datetime.datetime] = None


def google_key() -> str:
    return addon.server_value("google_key")


def source_words(source: str, mode: str) -> str:
    """"your own drives", "Google, with traffic"."""
    return SOURCES[source] + (", with traffic" if source == GOOGLE and mode == CAR else "")


def trips(user: User, events: Optional[Sequence[Mapping[str, Any]]], now: datetime.datetime) -> List[Trip]:
    """Each timed event still to come, soonest first."""
    now = now.astimezone(UTC)
    all_events = upcoming(events)
    ahead = [e for e in all_events if e.start > now]
    if not ahead:
        return []
    zones, places, rows = zone_store.list_zones(user), store.places(user, now), store.known(user)
    here, chosen, has_key = here_of(user, zones, now), store.choices(user), bool(google_key())

    def one(e: Event) -> Trip:
        if e.free:
            return Trip(e, FREE_WHY)
        named = place_of(e, zones)
        if isinstance(named, str):
            return Trip(e, named)
        row = rows.get(e.key)
        moved = row is not None and (row.place != named.key or abs(row.start_at - e.start) >= MOVED)
        place = settled(named, zones, places)
        if isinstance(place, str):
            return Trip(e, place, named)
        origin = origin_of(e, all_events, here, zones, places, now)
        if isinstance(origin, str):
            return Trip(e, UNKNOWN_WHY if origin in (NOT_SURE_WHY, WIDE_WHY) else origin, place)
        if origin.key == place.key:
            return Trip(e, THERE_WHY if here.zone is not None and origin.zone == here.zone else SAME_WHY, place, origin)
        # What the time was asked for: another way of travelling, a new key or (for a timetable) other minutes to spare
        # make it another question.
        trip = f"{origin.key}>{place.key}|{chosen.mode}|{chosen.buffer if chosen.mode == TRANSIT else ''}|{int(has_key)}"
        t = Trip(e, "", place, origin, trip, row, moved)
        if row is None or moved or row.trip != trip or row.minutes is None:
            return t
        t = replace(t, minutes=row.minutes, source=row.source)
        if row.minutes > LONGEST:
            return replace(t, why=FAR_WHY)
        if row.minutes < SHORTEST:
            return replace(t, why=NEAR_WHY)
        return replace(t, leave=e.start - (row.minutes + chosen.buffer) * MINUTE)

    return [one(e) for e in ahead]


# --- Looking ------------------------------------------------------------------------------------------------

def next_look(leave: datetime.datetime, now: datetime.datetime) -> Optional[datetime.datetime]:
    """The next of :data:`LOOKS` before ``leave`` (None: none is left)."""
    return min((at for at in (leave - n * MINUTE for n in LOOKS) if at > now), default=None)


def first_look(e: Event) -> datetime.datetime:
    return e.start - AHEAD


def early_until(user: User) -> datetime.time:
    """Who leaves before this hour is told the evening before: :data:`EARLY`, or when they usually wake if that is later."""
    return max(EARLY, datetime.time.fromisoformat(wake_window.get(user).start))


def tomorrow_early(t: Trip, now: datetime.datetime, until: datetime.time) -> bool:
    """It is the evening before ``t``, the user is at Home, and they leave before ``until`` (or may: the way is not known)."""
    if t.origin is None or t.origin.zone is None or not t.origin.zone.is_home:
        return False
    here = local(now)
    midnight = datetime.datetime.combine(here.date() + datetime.timedelta(days=1), datetime.time(), tzinfo=clock.get_timezone())
    first = datetime.datetime.combine(midnight.date(), until, tzinfo=clock.get_timezone())
    if here.time() < EVENING or t.event.start < midnight:
        return False
    return midnight <= t.leave < first if t.leave is not None else t.event.start - LONGEST * MINUTE < first


def due(t: Trip, now: datetime.datetime, early: bool = False) -> bool:
    """Whether it is time to look at the way of ``t`` (``early``: it is :func:`tomorrow_early`, so once this evening too)."""
    if t.why not in ("", FAR_WHY, NEAR_WHY):
        return False
    if first_look(t.event) > now and (not early or t.minutes is not None):
        return False
    if t.row is None or t.moved or t.row.trip != t.trip:
        return True
    return t.row.next_at is not None and t.row.next_at <= now


async def _ask(user: User, t: Trip, key: str, leave: datetime.datetime, arrive: datetime.datetime,
               zones: Sequence[zone_store.Zone], now: datetime.datetime) -> Tuple[Optional[int], str]:
    """Google's minutes for ``t``, or why there are none; what it says of an address is kept."""
    assert t.origin is not None and t.place is not None
    cached = (user.id, t.trip, int(max(leave, now).timestamp() // 600))
    hit = _ways.get(cached)
    if hit is not None and monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1], ""
    if not store.take_call(user, now):
        return None, LIMIT_WHY
    try:
        answer = await google.ask(key, t.origin, t.place, store.choices(user).mode, arrive=arrive, leave=leave, zones=zones, now=now)
    except google.Failed as e:
        store.mark(user, str(e), now)
        return None, str(e)
    store.mark(user, "", now)
    if answer.stale:
        store.forget_places(user, *(p.key for p in (t.origin, t.place) if p.zone is None))
        return None, google.NO_ANSWER
    for address, found in answer.found.items():
        store.remember_place(user, address, found, now)
    if answer.minutes is None:
        return None, NO_WAY_WHY
    if len(_ways) >= CACHE_MAX:
        _ways.clear()
    _ways[cached] = (monotonic(), answer.minutes)
    return answer.minutes, ""


async def look(user: User, t: Trip, now: datetime.datetime) -> None:
    """Find out how long the way of ``t`` takes, and keep it with the time of the next look. When nothing can tell, what
    was known of the same way stays."""
    assert t.origin is not None and t.place is not None
    chosen, zones, e = store.choices(user), zone_store.list_zones(user), t.event
    arrive = e.start - chosen.buffer * MINUTE
    leave = arrive - (t.minutes or FIRST_GUESS) * MINUTE
    minutes, source, why = None, "", ""
    if chosen.mode == CAR and t.origin.zone is not None and t.place.zone is not None:
        minutes, source = drives.typical(user, t.origin.zone, t.place.zone, zones, leave, now), DRIVES
    if minutes is None:
        key = google_key()
        source = GOOGLE
        minutes, why = await _ask(user, t, key, leave, arrive, zones, now) if key else (None, NO_KEY_WHY)
    named = place_of(e, zones)
    assert isinstance(named, Place)
    old = t.row or Known(e.key, e.start, named.key)
    looked: Optional[datetime.datetime] = now
    if minutes is None and t.minutes is not None:  # the same way, known from before
        minutes, source, looked = t.minutes, t.source, old.looked_at
    again = next_look(arrive - (minutes or FIRST_GUESS) * MINUTE, now)
    if why == NO_WAY_WHY:
        again = None  # asking again would not find one
    elif minutes is None and first_look(e) > now:  # the evening before
        again = now + EVENING_AGAIN
    elif minutes is None and again is None:  # not known, and it may be late already
        again = now + 10 * MINUTE
    store.save(user, Known(e.key, e.start, named.key, t.trip, minutes, source if minutes is not None else "", why,
                           looked if minutes is not None else None, again, old.said, None if t.moved else old.said_leave_at))


# --- Saying -------------------------------------------------------------------------------------------------

def tells(t: Trip, now: datetime.datetime) -> bool:
    """Whether it is time to say when to leave for ``t``, for the first time or because it became earlier."""
    if t.leave is None or t.row is None or t.leave - now > TELL_BEFORE or not _sound(t, now):
        return False
    return t.row.said_leave_at is None or t.row.said_leave_at - t.leave >= MOVED


def _sound(t: Trip, now: datetime.datetime) -> bool:
    """The leaving time is known, and with traffic it is a fresh one."""
    return not t.why and t.row is not None and (t.source != GOOGLE or (t.row.looked_at is not None and now - t.row.looked_at <= FRESH))


def _go_key(t: Trip) -> str:
    return f"{t.event.key}:{store.utc(t.event.start)}:go"


def goes(user: User, t: Trip, now: datetime.datetime) -> bool:
    """Whether the leaving time they were told has come and they are still there (said once for each event and its start)."""
    return (t.leave is not None and t.row is not None and t.row.said_leave_at is not None and t.leave <= now < t.leave + GO_FOR
            and _sound(t, now) and (user.id, _go_key(t)) not in _told_go)


def tag(event: str) -> str:
    """The notification about when to leave for the event of this key: the second telling takes the first one's place."""
    return f"leave-{event}"


async def tell(user: User, t: Trip, now: datetime.datetime) -> speak.Decision:
    """Say it, then keep that it was said: its key makes a crash in between say nothing twice."""
    assert t.leave is not None and t.row is not None and t.origin is not None and t.place is not None
    e, row, late = t.event, t.row, t.leave <= now
    title = f"Leave now: {t.minutes} min to {clip(e.title, 80)}" if late else f"Leave by {local(t.leave):%H:%M} ({t.minutes} min)"
    text = f"It starts at {local(e.start):%H:%M}" if late else f"{clip(e.title, 120)}, {local(e.start):%H:%M}"
    how = source_words(t.source, store.choices(user).mode)
    # The way there opens in the phone's map app: a place of their own by its point, as no map knows it by their name for it.
    zone = t.place.zone
    way = wrist.navigate("Navigate", f"{zone.latitude},{zone.longitude}" if zone is not None else t.place.address)
    card = wrist.card(tag(e.key), "Leave now" if late else f"Leave by {local(t.leave):%H:%M}",
                      f"{t.minutes} min from {clip(t.origin.name, 60)}, by {how}", kicker=f"{clip(e.title, 40)}, {local(e.start):%H:%M}",
                      options=[way], talk=("trip", e.key), until=e.start, full=late)
    message = notify.Message(text=f"{title}\n{text}", kind="notify", hours=max((e.start - now).total_seconds() / 3600, 0.1),
                             data={"title": title, "text": text, "tag": tag(e.key), "channel": "messages", "open": PAGE, wrist.KEY: card})
    said = await speak.say(user, speak.Say(
        KIND, key=_go_key(t) if late else f"{e.key}:{store.utc(e.start)}:{row.said}", title=title, text=text,
        why=f"From {clip(t.origin.name, 80)}, by {how}",
        by=e.start if late else t.leave, until=e.start, link=PAGE, message=message,
        data={"event": e.key, "start": store.utc(e.start), "place": row.place, "title": clip(e.title, 120), "where": clip(e.location, 200),
              "from": t.origin.name, "minutes": t.minutes, "leave": store.utc(t.leave)}))
    store.save(user, replace(row, start_at=e.start, said=row.said + 1, said_leave_at=t.leave))
    if late:
        if len(_told_go) >= CACHE_MAX:
            _told_go.clear()
        _told_go.add((user.id, _go_key(t)))
    return said


def told_of(user: User, event: str) -> Optional[Dict[str, Any]]:
    """What ``user`` was last told about leaving for the event of this key (None: nothing in the last day)."""
    rows = speak_store.listed(user, since=clock.now() - datetime.timedelta(days=1))
    return next((r["data"] for r in rows if r["kind"] == KIND and r["data"].get("event") == event and r["data"].get("title")), None)


def settle(user: User, known: Sequence[Trip], now: datetime.datetime) -> None:
    """Take away what was said of an event they left for, are at, or that is gone, moved or began."""
    waits = {t.event.key for t in known if not t.why and not t.moved}
    for key, row in store.known(user).items():
        if row.said_leave_at is not None and row.start_at > now - datetime.timedelta(hours=1) and key not in waits:
            shade.settle(user, tag=tag(key))


async def tell_early(user: User, t: Trip, now: datetime.datetime) -> None:
    """Say the evening before when to leave tomorrow, once for each event and its start; ``travel.leave`` stays as it is."""
    assert t.leave is not None and t.row is not None
    e, key = t.event, f"{t.event.key}:{store.utc(t.event.start)}"
    if (user.id, key) in _told_early:
        return
    leave = local(t.leave)
    leave -= datetime.timedelta(minutes=leave.minute % 5)
    night = "Tonight" if leave.hour < routine.DAY_START else "Tomorrow"
    until = datetime.datetime.combine(local(now).date(), TOLD_BY, tzinfo=clock.get_timezone())
    await speak.say(user, speak.Say(
        EARLY_KIND, key=key, title=f"{night}: leave by about {leave:%H:%M} for {clip(e.title, 80)}",
        text=f"It starts at {local(e.start):%H:%M}, {t.minutes} min from Home", why=f"By {source_words(t.source, store.choices(user).mode)}",
        by=max(until, now + 15 * MINUTE), until=t.leave, link=PAGE, data={"event": e.key, "start": store.utc(e.start), "place": t.row.place}))
    if len(_told_early) >= CACHE_MAX:
        _told_early.clear()
    _told_early.add((user.id, key))


async def still_planned(user: User, data: Mapping[str, Any], now: datetime.datetime) -> Optional[bool]:
    """Whether what waited since this evening may still be said: the event is where and when it was (None: the calendar
    could not be read). Where the user is does not matter yet."""
    events = await near(user)
    if events is None:
        return None
    e = next((e for e in upcoming(events) if e.key == data.get("event") and not e.free), None)
    named = place_of(e, zone_store.list_zones(user)) if e is not None else ""
    return e is not None and isinstance(named, Place) and named.key == data.get("place") and store.utc(e.start) == data.get("start")


async def still_so(user: User, data: Mapping[str, Any], now: datetime.datetime) -> Optional[bool]:
    """Whether what waited may still be said: the event is where and when it was, and they have not left (None: the
    calendar could not be read)."""
    events = await near(user)
    if events is None:
        return None
    t = next((t for t in trips(user, events, now) if t.event.key == data.get("event")), None)
    return t is not None and not t.why and t.leave is not None and t.row is not None \
        and t.row.place == data.get("place") and store.utc(t.event.start) == data.get("start")


async def near(user: User) -> Optional[List[Dict[str, Any]]]:
    """The user's events from yesterday to the day after tomorrow (None: they could not be read)."""
    hook = registry.provider("events_near", user)
    return await hook.func(user, CALENDAR_WAIT) if hook is not None else None


async def tick(user: User, now: datetime.datetime) -> None:
    now = now.astimezone(UTC)
    events = await near(user)
    if events is None:
        return
    settle(user, trips(user, events, now), now)
    until = early_until(user) if local(now).time() >= EVENING else None
    for t in trips(user, events, now):
        early = until is not None and tomorrow_early(t, now, until)
        if first_look(t.event) > now and not early:
            continue
        try:
            if due(t, now, early):
                await look(user, t, now)
                t = next(x for x in trips(user, events, now) if x.event.key == t.event.key)
            if tells(t, now) or goes(user, t, now):
                await tell(user, t, now)
            elif until is not None and not t.why and t.leave is not None and tomorrow_early(t, now, until):
                await tell_early(user, t, now)
        except Exception as e:
            logger.error(f"The way to an event of user {user.id} failed: {type(e).__name__}: {e}", exc_info=True)
