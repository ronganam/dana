"""Where an event is, and where the user is (docs/travel.md, "Which events", "From where"). Code only, no lookups:

- :func:`place_of` reads an event's location: one of the user's own places by its name, an address, or why it is neither;
- :func:`here_of` says where the user is by the phone's arrivals and departures;
- :func:`origin_of` says where they will leave from.
"""
from __future__ import annotations

import datetime
import hashlib
import math
import re
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

from core import cards, clock, routine, signal_history, speak
from core.addons.hooks import one_line
from core.text import norm_name
from core.users import User
from core.zones import Zone
from addons.travel.store import Found

UTC = datetime.timezone.utc
ADDRESS_MAX = 200
# A zone wider than this is an area, not a place to leave from or arrive at.
WIDEST_M = 1000
# A road's point beside a small zone still is that place.
NEAR_M = 150
# An event that ended this long before the next one says where the user comes from.
JUST_BEFORE = datetime.timedelta(hours=1)
# Without a newer sign, the user is still at Home for this long.
HOME_FOR_HOURS = signal_history.MAX_STAY_HOURS

URL = re.compile(r"\b(?:https?://|www\.)\S+", re.I)
ONLINE = re.compile(r"\b(?:zoom|(?:microsoft |ms )?teams|google meet|meet|webex|skype|whatsapp|facetime|online|virtual|remote|"
                    r"video ?call|phone call|call|זום|טימס|מקוון|אונליין|וירטואלי|שיחת וידאו|שיחת טלפון|טלפוני)\b", re.I)
ROOM = re.compile(r"\b(?:room|floor|suite|meeting id|passcode|חדר|קומה)\b", re.I)
WORD = re.compile(r"[^\W\d_]{2,}")

ONLINE_WHY, NO_PLACE_WHY = "It is online", "It has no address"
VAGUE_WHY = "Its place has no full address. Add one, or save the place by this name"
NOT_SURE_WHY = "Google is not sure which address this is"
WIDE_WHY = "The place you saved is too wide to know the way to it"
UNKNOWN_WHY = "Dana doesn't know where you will leave from"
MOVING_WHY, THERE_WHY = "You are on the way", "You are there"


@dataclass(frozen=True)
class Event:
    """A timed event of the calendar. ``key``: its id, hashed; ``start`` / ``end`` in UTC, so that hours are counted
    right when the clock changes."""
    id: str
    key: str
    title: str
    start: datetime.datetime
    end: datetime.datetime
    location: str
    online: bool = False
    free: bool = False


@dataclass(frozen=True)
class Place:
    """A place to leave from or go to: one of the user's own (``zone``), or an ``address`` (``place_id`` once Google
    knows it). ``key`` tells one place from another."""
    key: str
    name: str
    zone: Optional[Zone] = None
    address: str = ""
    place_id: str = ""


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def read(e: Mapping[str, Any]) -> Optional[Event]:
    """A calendar event as this add-on sees it (None: all day, or without an id or a time)."""
    start = None if e.get("all_day") else cards.parse_local(e.get("start"))
    if start is None or not e.get("id"):
        return None
    end = cards.parse_local(e.get("end")) or start
    return Event(str(e["id"]), _hash(str(e["id"])), one_line(e.get("title")) or "(No title)", start.astimezone(UTC),
                 end.astimezone(UTC), str(e.get("location") or ""), bool(e.get("online")), bool(e.get("free")))


def upcoming(events: Optional[Sequence[Mapping[str, Any]]]) -> List[Event]:
    """The timed events, soonest first; the same place at the same time (one event in two calendars) once."""
    seen, out = set(), []
    for e in sorted((x for x in map(read, events or []) if x), key=lambda x: (x.start, x.key)):
        same = (e.start, norm_name(e.location)) if e.location else e.key
        if same not in seen and e.key not in seen:
            seen |= {same, e.key}
            out.append(e)
    return out


# --- Where an event is ----------------------------------------------------------------------------------------

def _full_address(text: str) -> bool:
    """Whether ``text`` says where in the world it is: a place and its town, or a number with a street and a town."""
    parts = [p for p in re.split(r"[,;\n]", text) if WORD.search(p)]
    return len(parts) >= 2 or (bool(re.search(r"\d", text)) and len(WORD.findall(text)) >= 3)


def zone_place(zone: Zone) -> Place:
    return Place(f"zone:{zone.id}", zone.name, zone=zone)


def address_place(text: str) -> Place:
    return Place(f"address:{_hash(norm_name(text))}", text, address=text)


def place_of(e: Event, zones: Sequence[Zone]) -> Union[Place, str]:
    """Where ``e`` is, or why there is nowhere to go."""
    whole = one_line(e.location)
    named = next((z for z in zones if norm_name(z.name) == norm_name(whole)), None) if norm_name(whole) else None
    if named is not None:
        return zone_place(named)
    linked = e.online or bool(URL.search(whole))
    parts = [one_line(p) for p in re.split(r"[,;\n]", URL.sub(" ", e.location))]
    said_online = any(ONLINE.search(p) for p in parts)
    text = ", ".join(p for p in parts if p and not ROOM.search(p) and not (said_online and ONLINE.search(p)))
    if not _full_address(text) or len(text) > ADDRESS_MAX:
        if linked or said_online:
            return ONLINE_WHY
        return VAGUE_WHY if text else NO_PLACE_WHY
    return address_place(text)


def settled(p: Place, zones: Sequence[Zone], known: Mapping[str, Found]) -> Union[Place, str]:
    """``p`` with what is known of its address: the user's own place it lies in, Google's id, or why it cannot be used."""
    if p.zone is None:
        found = known.get(p.key)
        if found is None:
            return p
        inside = next((z for z in zones if z.id == found.zone_id), None)
        if inside is None:
            return replace(p, place_id=found.place_id) if found.place_id else NOT_SURE_WHY
        p = zone_place(inside)
    assert p.zone is not None
    return p if p.zone.radius_m <= WIDEST_M else WIDE_WHY


def metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """The distance between two points."""
    a, b, c, d = map(math.radians, (lat1, lon1, lat2, lon2))
    h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(min(1.0, h)))


def zone_at(latitude: float, longitude: float, zones: Sequence[Zone]) -> Optional[Zone]:
    """The user's own place a point lies in: the nearest one that is a place, not an area."""
    near = [(metres(latitude, longitude, z.latitude, z.longitude), z) for z in zones if z.radius_m <= WIDEST_M]
    near = [(far, z) for far, z in near if far <= max(z.radius_m, NEAR_M)]
    return min(near, key=lambda x: x[0])[1] if near else None


# --- Where the user is ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Here:
    """Where the user is: ``zone`` (None with ``away``: at none of their places; None without it: not known), and
    whether they are ``driving``."""
    zone: Optional[Zone] = None
    away: bool = False
    driving: bool = False


def zone_called(name: str, zones: Sequence[Zone]) -> Optional[Zone]:
    """The user's place a transition names (Home by either of its names)."""
    wanted = name.casefold()
    return next((z for z in zones if z.name.casefold() == wanted or (z.is_home and wanted == "home")), None)


def here_of(user: User, zones: Sequence[Zone], now: datetime.datetime) -> Here:
    rows = signal_history.transitions(user, ["location", "car"], now - datetime.timedelta(hours=HOME_FOR_HOURS), now)
    car = next((t for t in reversed(rows) if t.signal == "car"), None)
    driving = car is not None and car.action == "enter" and now - car.at.astimezone(UTC) < speak.DRIVE_MAX
    places = [t for t in rows if t.signal == "location"]
    name = routine.whereabouts(places, now)
    if name is None and places and places[-1].action == "arrive":
        zone = zone_called(places[-1].zone, zones)
        return Here(zone if zone is not None and zone.is_home else None, driving=driving)
    return Here(zone_called(name, zones) if name else None, away=name == "", driving=driving)


def before(e: Event, others: Sequence[Event], zones: Sequence[Zone]) -> Optional[Event]:
    """The event at a real place just before ``e``: over by its start, and less than an hour earlier."""
    found = [o for o in others if o.key != e.key and not o.free and o.start < e.start
             and e.start - JUST_BEFORE < o.end <= e.start and isinstance(place_of(o, zones), Place)]
    return max(found, key=lambda o: (o.end, o.start), default=None)


def origin_of(e: Event, others: Sequence[Event], here: Here, zones: Sequence[Zone], known: Dict[str, Found],
              now: datetime.datetime) -> Union[Place, str]:
    """Where the user leaves from for ``e``: the place of an event still to come just before it, else where they are,
    else the place of the event they come from; or why that is not known."""
    if here.driving:
        return MOVING_WHY
    prior = before(e, others, zones)
    if prior is not None and (prior.start > now or here.zone is None):
        place = place_of(prior, zones)
        assert isinstance(place, Place)
        return settled(place, zones, known)
    if here.zone is None:
        return UNKNOWN_WHY
    return settled(zone_place(here.zone), zones, known)


def local(at: datetime.datetime) -> datetime.datetime:
    return at.astimezone(clock.get_timezone())
