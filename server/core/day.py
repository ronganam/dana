"""The day line: the user's day as one line, what Dana did, what is happening now and what comes next (docs/day.md).

:func:`line` arranges what the Now screen already gathered (``core/now.py`` calls it and sends it as the payload's
``line``) and what the add-ons tell about the day (``@addon.day_items`` ahead, ``@addon.day_past`` behind) into:

- ``queue``: which cards ask for the user now, and which can wait;
- ``needs``: the same, one entry per thing, with its count: what every device shows as "Needs you", and ``know``: what
  is good to know and not seen yet (core/shade.py);
- ``earlier``: what happened since the day began, by Dana and by the user;
- ``happening``: what is going on now: events, and what an add-on says takes until later (a train);
- ``ahead``: the points still to come, at their time, and the moments ("When you leave Work") where the user's own
  routine puts them (``core/routine.py``);
- ``anytime``: today without a time;
- ``tomorrow``, and ``someday``: the reminders without a moment, with one Dana thinks fits today.

Everything is there once: a reminder with two moments shows at the first. The day turns at 04:00
(``routine.DAY_START``), so at one in the morning it is still the evening. No model call; plain reads.
"""
from __future__ import annotations

import datetime
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from core import action_log, briefing, cards, day_track, routine, shade, zones
from core.addons import DayItem, NowContext, registry
from core.addons.helpers import parse_time
from core.db import connection
from core.users import User

logger = logging.getLogger(__name__)

EARLIER_MAX = 60
TOMORROW_MAX = 8
# Tomorrow opens by itself from this hour (before it, only when nothing is left today).
TOMORROW_FROM_HOUR = 18
# Without a confirmed waking by this hour, "When you wake up" means tomorrow.
WOKE_BY_HOUR = 14
SLOT_HOME, SLOT_WAKE, SLOT_TODAY, SLOT_WAY_HOME = "home", "wake", "today", "way_home"


def bounds(now: datetime.datetime) -> Tuple[datetime.datetime, datetime.datetime]:
    """When the user's day began and when it ends (``routine.DAY_START`` to the next one)."""
    start = datetime.datetime.combine(routine.day_of(now), datetime.time(routine.DAY_START), tzinfo=now.tzinfo)
    return start, start + datetime.timedelta(days=1)


# --- The queue ------------------------------------------------------------------------------------------

def queue(items: List[Dict[str, Any]], held: List[Dict[str, Any]], now: datetime.datetime,
          told: Optional[Set[str]] = None, put_away: Optional[Set[str]] = None) -> Dict[str, Any]:
    """``{first, rest}``: the ids of the cards that ask now, in order, and of those that can wait.

    A card asks unless its add-on says it can wait (``can_wait``) or its moment passed (``asks_until``). All that ask do: what is
    counted and notified is what the day shows (core/shade.py). ``told``: the cards the day so far already tells (with
    their way back). ``put_away``: the kinds the user keeps out of "Needs you"
    (core/shade.py), whose cards wait."""
    asking: List[Dict[str, Any]] = []
    rest: List[Dict[str, Any]] = []
    # A broken connection waits for the people and the things of the day.
    for item in [*held, *sorted(items, key=lambda i: i.get("kind") == "reconnect")]:
        if item["id"] in (told or ()):
            continue
        until = cards.parse_local(item.get("asks_until"))
        waits = bool(item.get("can_wait")) or (until is not None and until <= now) or shade.waits(item, put_away or ())
        (rest if waits else asking).append(item)
    return {"first": [i["id"] for i in asking], "rest": [i["id"] for i in rest]}


# --- Behind -----------------------------------------------------------------------------------------------

def _ref(fields: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """What an item is about, from its ``<type>_id`` field: ``{type, id}``."""
    for key, value in fields.items():
        if key.endswith("_id") and value:
            return {"type": key[:-3], "id": str(value)}
    return None


def _words(text: Any, n: int) -> str:
    """One plain line of a text that may be Markdown (what a watch wrote)."""
    return cards.clip(re.sub(r"[*_`#>]+|\[([^\]]*)\]\([^)]*\)", lambda m: m.group(1) or "", str(text or "")), n)


def _entry(at: datetime.datetime, title: str, kind: str, by: str, **more: Any) -> Dict[str, Any]:
    out = {"at": at.isoformat(timespec="seconds"), "time": at.strftime("%H:%M"), "title": cards.clip(title, 160),
           "kind": kind, "by": by}
    out.update({k: v for k, v in more.items() if v})
    return out


def _logged(user: User, start: datetime.datetime) -> List[Dict[str, Any]]:
    """What Dana did by herself since ``start`` (core/action_log.py), and what the user let her do. What they sent
    with a tap on its whole text is their own doing (by ``you``). A coding agent's questions are its own business, and
    one nobody answered did nothing."""
    out = []
    rows, _ = action_log.entries(user, limit=EARLIER_MAX)
    for r in rows:
        at = parse_time(r["at"])
        if at is None or at < start:
            break
        if r["why"]["kind"] == "agent" or r["outcome"] in ("asked", "no_answer", "denied"):
            continue
        tap = r["why"]["kind"] == "tap"
        failed = r["outcome"] == "failed" or tap and action_log.failed(r.get("result"))
        unsure = tap and action_log.unsure(r.get("result"))
        out.append(_entry(at, r["title"], "failed" if failed else "action", "you" if tap else "dana",
                          note="Didn't work" if failed else "It may have been sent" if unsure else r["why"].get("label"), undo=r.get("undo"),
                          ref={"type": "action", "id": r["id"]}))
    return out


def _past_event(e: Dict[str, Any], start: datetime.datetime, now: datetime.datetime) -> Optional[Dict[str, Any]]:
    began, ended = cards.parse_local(e.get("start")), cards.parse_local(e.get("end"))
    if e.get("all_day") or began is None or began < start or (ended or began) > now:
        return None
    return _entry(began, e.get("title") or "(No title)", "event", "you", ref={"type": "event", "id": str(e.get("id") or "")})


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def earlier(user: User, now: datetime.datetime, events: Iterable[Dict[str, Any]], ctx: NowContext) -> Dict[str, Any]:
    """``{count, summary, entries}``: the day so far, oldest first."""
    start = ctx.since or bounds(now)[0]
    entries = _logged(user, start)
    entries += [x for x in (_past_event(e, start, now) for e in events) if x]
    for hook in registry.hooks("day_past", user):
        try:
            for item in hook.func(user, ctx) or []:
                if item.at is None or not start <= item.at <= now:
                    continue
                fields = dict(item.fields)
                entries.append(_entry(item.at.astimezone(now.tzinfo), item.title, item.kind, fields.get("by") or "you",
                                      note=_words(fields.get("note"), 160), act=fields.get("act"),
                                      answers=fields.get("answers"),
                                      open=fields.get("open"), ref=_ref(fields)))
        except Exception as e:
            logger.warning(f"The day so far of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
    entries.sort(key=lambda x: x["at"])
    dana = sum(1 for x in entries if x["by"] == "dana" and x["kind"] not in ("failed", "noticed"))
    noticed = sum(1 for x in entries if x["kind"] == "noticed")
    failed = sum(1 for x in entries if x["kind"] == "failed")
    calls = sum(1 for x in entries if x["kind"] == "call")
    done = sum(1 for x in entries if x["kind"] == "done" and x["by"] == "you")
    met = sum(1 for x in entries if x["kind"] == "event")
    words = [w for n, w in ((dana, f"Dana did {_plural(dana, 'thing', 'things')}"),
                            (noticed, f"Dana noticed {_plural(noticed, 'thing', 'things')}" if not dana
                             else f"noticed {noticed}"),
                            (failed, f"{failed} didn't work"),
                            (done, f"you finished {done}"),
                            (calls, _plural(calls, "call", "calls")),
                            (met, _plural(met, "event", "events"))) if n]
    summary = ", ".join(words)
    return {"count": len(entries), "summary": summary[:1].upper() + summary[1:], "entries": entries[-EARLIER_MAX:]}


# --- Ahead ------------------------------------------------------------------------------------------------

@dataclass
class _Point:
    """One point of the line while it is put in order: ``sort`` is where it goes, ``time`` what is said."""
    key: str
    sort: datetime.datetime
    label: str = ""
    time: Optional[datetime.datetime] = None
    about: bool = False
    today: bool = True
    items: List[Dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"key": self.key, "items": self.items}
        if self.label:
            out["label"] = self.label
        if self.time is not None:
            out["time"] = self.time.strftime("%H:%M")
            out["at"] = self.time.isoformat(timespec="minutes")
        if self.about:
            out["about"] = True
        return out


class _Places:
    """Where the user is and when they usually move, read once for a line."""

    def __init__(self, user: User, now: datetime.datetime, end: datetime.datetime):
        self.now, self.end = now, end
        self.day = routine.day_of(now)
        home = zones.home(user)
        self.home = home.name if home else ""
        self.rows = routine.history(user, now) if self.home else []
        self.here = routine.whereabouts(self.rows, now)
        self.names = {z.name.casefold(): z.name for z in zones.list_zones(user)}

    def name(self, zone: str) -> str:
        return self.home if zone.casefold() in ("home", self.home.casefold()) else self.names.get(zone.casefold(), zone)

    def at(self, zone: str) -> bool:
        return bool(self.here) and str(self.here).casefold() == zone.casefold()

    def point(self, action: str, zone: str) -> _Point:
        """The moment of arriving at / leaving ``zone``, where the user's routine puts it today."""
        zone = self.name(zone)
        home = zone.casefold() == self.home.casefold()
        where = "home" if home else zone
        label = f"When you leave {where}" if action == "leave" else ("When you get home" if home else f"When you get to {zone}")
        point = _Point(f"{action}:{zone}", self.end, label)
        usual = routine.usual(self.rows, zone, action, self.day)
        first = (action == "arrive") == self.at(zone)  # it needs going away (or coming back) before it
        if first and (usual is None or not self.now < usual.at < self.end):
            point.label, point.today = label.replace("When you", "Next time you"), False
            return point
        if usual is None:
            return point
        if usual.at <= self.now:
            point.sort = self.now  # past its usual time: any minute now
        elif usual.at < self.end:
            point.sort = usual.at
            if usual.firm:
                point.time, point.about = usual.at, True
        return point


def _woke(user: User, now: datetime.datetime) -> bool:
    with connection() as conn:
        row = conn.execute("SELECT 1 FROM wake_log WHERE user_id = ? AND date = ?",
                           (user.id, routine.day_of(now).isoformat())).fetchone()
    return row is not None or not routine.DAY_START <= now.hour < WOKE_BY_HOUR


def _item(title: Any, kind: str, ref: Optional[Dict[str, str]], **more: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"title": str(title or "(No title)"), "kind": kind}
    if ref:
        out["ref"] = ref
    out.update({k: v for k, v in more.items() if v})
    return out


def _event_item(e: Dict[str, Any]) -> Dict[str, Any]:
    ends = cards.parse_local(e.get("end")) if not e.get("all_day") else None
    began = cards.parse_local(e.get("start")) if not e.get("all_day") else None
    return _item(e.get("title"), "event", {"type": "event", "id": str(e.get("id") or "")},
                 note=cards.clip(e.get("location"), 80), until=ends.strftime("%H:%M") if ends else None,
                 start=began.isoformat(timespec="minutes") if began else None, end=ends.isoformat(timespec="minutes") if ends else None)


def _day_items(user: User, ctx: NowContext) -> List[DayItem]:
    out: List[DayItem] = []
    for hook in registry.hooks("day_items", user):
        try:
            out += [i for i in hook.func(user, ctx) or [] if isinstance(i, DayItem)]
        except Exception as e:
            logger.warning(f"Day items of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
    return out


def _covers(e: Dict[str, Any], day: datetime.date) -> bool:
    """An all-day event on ``day`` (its end date is exclusive)."""
    try:
        first = datetime.date.fromisoformat(str(e.get("start") or "")[:10])
        last = datetime.date.fromisoformat(str(e.get("end") or e.get("start") or "")[:10])
    except ValueError:
        return False
    return first <= day < max(last, first + datetime.timedelta(days=1))


def ahead(user: User, now: datetime.datetime, events: List[Dict[str, Any]], ctx: NowContext,
          asked: Set[str]) -> Dict[str, Any]:
    """``{happening, ahead, anytime, tomorrow}``. ``asked``: the reminders already asking in the queue (shown there)."""
    _, end = bounds(now)
    after = end + datetime.timedelta(days=1)
    today = routine.day_of(now)
    points: Dict[str, _Point] = {}
    later: List[Tuple[datetime.datetime, Dict[str, Any]]] = []
    happening: List[Dict[str, Any]] = []
    anytime: List[Dict[str, Any]] = []
    waking: List[Dict[str, Any]] = []
    placed: Set[str] = set(asked)

    def put(at: datetime.datetime, item: Dict[str, Any], n: int) -> None:
        if now <= at < end:
            key = f"t:{at:%Y-%m-%dT%H:%M}:{n}"
            points[key] = _Point(key, at, time=at, items=[item])
        elif end <= at < after:
            later.append((at, {**item, "time": at.strftime("%H:%M"), "start": at.isoformat(timespec="minutes")}))

    for n, e in enumerate(events):
        if e.get("all_day"):
            if _covers(e, today):
                anytime.append(_event_item(e))
            elif _covers(e, today + datetime.timedelta(days=1)):
                later.append((end, _event_item(e)))
            continue
        began, ended = cards.parse_local(e.get("start")), cards.parse_local(e.get("end"))
        if began is None:
            continue
        if began <= now < (ended or began):
            happening.append(_event_item(e))
        else:
            put(began, _event_item(e), n)

    items = _day_items(user, ctx)
    # Today's trains, for what waits for one: (item, when it arrives).
    rides = sorted(((i, off) for i in items if i.kind == "train" and i.at is not None
                    for off in [cards.parse_local(i.fields.get("until"))] if off and i.at < end), key=lambda r: r[0].at)
    places: Optional[_Places] = None

    def where() -> _Places:
        nonlocal places
        places = places or _Places(user, now, end)
        return places

    def moment(action: str, zone: str) -> _Point:
        p = where().point(action, zone)
        return points.setdefault(p.key, p)

    # Something with a time first, then waking, then places: a reminder with two moments shows at its first.
    order = {SLOT_WAKE: 1, SLOT_TODAY: 3, SLOT_WAY_HOME: 4}
    for n, i in enumerate(sorted(items, key=lambda i: 0 if not i.slot else order.get(i.slot, 2)), start=len(events)):
        ref = _ref(i.fields)
        name = f"{ref['type']}:{ref['id']}" if ref else ""
        if name and name in placed:
            continue
        ends = cards.parse_local(i.fields.get("until")) if i.fields.get("until") else None
        item = _item(i.title, i.kind, ref, note=i.fields.get("note"), by=i.fields.get("by"),
                     until=ends.strftime("%H:%M") if ends else None, end=ends.isoformat(timespec="minutes") if ends else None,
                     open=i.fields.get("open"))
        slot = i.slot
        if not slot:
            if i.at is not None and ends is not None and i.at <= now < ends:
                # Under way, like an event: a train the user is on.
                happening.append({**item, "start": i.at.astimezone(now.tzinfo).isoformat(timespec="minutes"),
                                  **({"about": True} if i.fields.get("about") else {})})
                continue
            if i.at is None or i.at < now or i.at >= after:
                continue
            put(i.at.astimezone(now.tzinfo), item, n)
        elif slot == SLOT_TODAY:
            anytime.append(item)
        elif slot == SLOT_WAKE:
            waking.append(item)
        elif slot == SLOT_HOME:
            moment("arrive", "home").items.append(item)
        elif slot.startswith("place:"):
            _, action, zone = slot.split(":", 2)
            moment(action, zone).items.append(item)
        elif slot.startswith("car:"):
            label = "When you get out of the car" if slot.endswith("leave") else "When you get in the car"
            points.setdefault(slot, _Point(slot, end, label)).items.append(item)
        elif slot.startswith("train:"):
            off = slot.endswith("leave")
            ride = next(((i.at, end) for i, end in rides if (end if off else i.at) > now), None)
            label = "When you get off the train" if off else "When you're on the train"
            time = (ride[1] if off else ride[0]).astimezone(now.tzinfo) if ride else None
            points.setdefault(slot, _Point(slot, time or end, label, time=time)).items.append(item)
        elif slot == SLOT_WAY_HOME:
            here = where().here
            if not where().home or here is None or where().at(where().home):
                continue  # not on the way home, or no way to tell
            if here:
                moment("leave", here).items.append(item)
            else:
                p = where().point("arrive", where().home)
                points["way_home"] = _Point("way_home", p.sort, "On the way home", items=[item])
        else:
            continue
        if name:
            placed.add(name)

    if waking and not _woke(user, now):
        points["wake"] = _Point("wake", now, "When you wake up", items=waking)
        waking = []
    # What Dana does by herself at a moment that is not coming today is no part of today.
    coming = [p for p in points.values() if p.today or any(i.get("by") != "dana" for i in p.items)]
    ordered = sorted(coming, key=lambda p: (p.sort, p.time is None or p.about, p.key != "way_home"))
    later.sort(key=lambda x: x[0])
    then = ([{**w, "when": "When you wake up"} for w in waking] + [x for _, x in later])
    tomorrow = None
    if then:
        timed = [x for x in then if x.get("time") and x.get("by") != "dana"]
        tomorrow = {"date": (today + datetime.timedelta(days=1)).isoformat(), "count": len(then), "items": then[:TOMORROW_MAX],
                    "first": f"{timed[0]['time']} {cards.clip(timed[0]['title'], 60)}" if timed else "",
                    "open": now.hour >= TOMORROW_FROM_HOUR or now.hour < routine.DAY_START
                            or not any(p.time is not None and not p.about for p in ordered)}
    return {"happening": happening, "ahead": [p.to_json() for p in ordered], "anytime": anytime, "tomorrow": tomorrow}


def overview(shown: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A line's rest of the day for a model (``now.overview``): ``{when, items}``, tomorrow last."""
    def words(i: Dict[str, Any], timed: bool = False) -> str:
        out = f"{i['time']} {i['title']}" if timed and i.get("time") else str(i["title"])
        if i.get("by") != "dana":
            return out
        # About an event of the user's, it is what she worked out for them ("Leave for Dentist"), not something she does.
        return out + (" (Dana worked this out)" if (i.get("ref") or {}).get("type") == "event" else " (Dana does this by herself)")
    out = [{"when": when, "items": [words(i) for i in items]}
           for when, items in (("Now", shown["happening"]), ("Today (no set time)", shown["anytime"])) if items]
    for p in shown["ahead"]:
        time = (f"about {p['time']}" if p.get("about") else p["time"]) if p.get("time") else ""
        out.append({"when": ", ".join(x for x in (p.get("label"), time) if x), "items": [words(i) for i in p["items"]]})
    if shown.get("tomorrow"):
        out.append({"when": "Tomorrow", "items": [words(i, True) for i in shown["tomorrow"]["items"]]})
    return out


def rows(shown: Dict[str, Any]) -> List[Dict[str, str]]:
    """A line's rest of today as rows a chat can draw as a list: ``{title, time, when}``."""
    out = [{"title": str(i["title"]), "time": "", "when": "No set time"} for i in shown["anytime"]]
    for p in shown["ahead"]:
        out += [{"title": str(i["title"]), "time": p.get("time") or "", "when": p.get("label") or ""} for i in p["items"]]
    return out


# --- The whole line ---------------------------------------------------------------------------------------

def _briefing(user: User, now: datetime.datetime) -> Optional[Dict[str, Any]]:
    """The day's briefing for the start of the line, once it is made (``core/briefing.py``)."""
    day = routine.day_of(now).isoformat()
    for edition in (briefing.EVENING, briefing.MORNING):
        b = briefing.get_day(user, day, edition)
        if b and b.get("headline"):
            return {"edition": edition, "date": day, "headline": b["headline"], "points": len(b.get("points") or [])}
    return None


def _ideas(user: User, now: datetime.datetime) -> Optional[Dict[str, Any]]:
    """What Dana suggests now (provider ``day_ideas``, docs/looks.md); None when there is nothing."""
    hook = registry.provider("day_ideas", user)
    try:
        found = hook.func(user, now) if hook is not None else None
    except Exception as e:
        logger.warning(f"The ideas for user {user.id} failed: {e}", exc_info=True)
        return None
    return found if found and found["count"] else None


def _drawn(user: User, now: datetime.datetime, shown: Dict[str, Any], someday: Optional[Dict[str, Any]],
           asking: List[Dict[str, Any]], glances: Optional[List[Dict[str, Any]]], weather: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """``{track, moment}``: the day to scale and the sentence over it (core/day_track.py)."""
    end = bounds(now)[1]
    places = _Places(user, now, end)
    here, trip = places.here, None
    if places.home and here and not places.at(places.home):
        trip = day_track.way_home(routine.usual(places.rows, here, "leave", places.day),
                                  routine.usual(places.rows, places.home, "arrive", places.day), shown, here, now)
    things = [i for i in shown["anytime"] if i["kind"] != "event" and i.get("by") != "dana"] + ((someday or {}).pop("fits", None) or [])
    drawn = day_track.track(shown, now, end, trip, things)
    # The next train an add-on knows of, for a trip that is about to start.
    train = next((g for g in glances or [] if str(g.get("icon", "")).startswith("train")), None)
    words = ""
    if train:
        words = ", ".join(x for x in (f"Train at {train['title']}", train.get("note")) if x)
    degrees = (weather or {}).get("temperature")
    sky = str((weather or {}).get("condition") or "").replace("_", " ")
    outside = f"{round(degrees)}°" + (f" and {sky}" if sky else "") if isinstance(degrees, (int, float)) else ""
    return {"track": drawn, "moment": day_track.moment(shown, drawn, asking, now, bool(places.home) and places.at(places.home), outside, words)}


def line(user: User, now: datetime.datetime, *, items: List[Dict[str, Any]], held: List[Dict[str, Any]],
         events: Optional[List[Dict[str, Any]]], ctx: NowContext, partial: bool = False,
         glances: Optional[List[Dict[str, Any]]] = None, weather: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The day line of ``user`` (the payload's ``line``, docs/day.md). ``events``: their calendar from yesterday to
    the day after tomorrow, None when it could not be read (``calendar`` false). ``partial``: some of the cards could
    not be read, so a device takes nothing away for it."""
    near = events or []
    so_far = earlier(user, now, near, ctx)
    order = queue(items, held, now, {str(x["act"].get("id")) for x in so_far["entries"] if x.get("act")}, shade.put_away(user))
    asking = shade.needs(user, [*held, *items], order["first"])
    asked = {f"task:{i['id'].partition(':')[2]}" for i in items if str(i.get("id") or "").startswith("task:")}
    hook = registry.provider("day_someday", user)
    someday: Optional[Dict[str, Any]] = None
    if hook is not None:
        try:
            someday = hook.func(user, now, ctx.hidden, len(order["first"]))
        except Exception as e:
            logger.warning(f"Someday of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
    shown = ahead(user, now, near, ctx, asked)
    ideas = _ideas(user, now)
    return {"day": routine.day_of(now).isoformat(), "queue": order,
            "needs": {"count": len(asking), "items": asking, **({"partial": True} if partial else {})}, "know": shade.known(user),
            **({"ideas": ideas} if ideas else {}), "briefing": _briefing(user, now),
            "earlier": so_far, **shown, "someday": someday,
            "calendar": events is not None, **_drawn(user, now, shown, someday, asking, glances, weather)}
