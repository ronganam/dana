"""The day drawn true to scale, and the one sentence over it (docs/day.md, "Track" and "Moment").

:func:`track` turns a line's timed things (``core/day.py``) into what a client can draw with an hour always the same
height: **blocks** (events, trips, and the points that take no time), in lanes where they overlap, and the **free** time
between them, each with the reminders that could go in it. It shows the rest of today, or tomorrow once today is over.

:func:`moment` picks what matters right now, as a title, one line, and the scene to draw behind them. Fixed rules, the
first that holds: it must be the same sentence on every surface and never a guess.

Neither calls a model or reads the database: everything comes from the line.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional, Tuple

from core import cards, routine, signal_history

MINUTE = datetime.timedelta(minutes=1)
# Today is drawn until this hour (later when something is), and tomorrow between these.
DAY_ENDS, TOMORROW_FROM, TOMORROW_TO = 23, 8, 22
# From this hour a day with nothing left in it gives way to tomorrow; from DAY_ENDS it always does.
DONE_FROM = 21
FREE_MIN = 45                # a shorter gap is no free time
FITS_MIN, FITS_MAX = 60, 3   # a gap this long takes this many reminders
FITS_HOURS = (8, 22)
LANES_MAX = 3
SOON = 30                    # minutes before it starts, something is what the day says
PACKED_HOURS, PACKED_SHARE = 2, 0.75
GOING = ("event", "trip", "leave", "train")  # what the user has to be somewhere for
WAITS_HOURS = 12             # a message older than this is no headline


def _at(value: Any) -> Optional[datetime.datetime]:
    return cards.parse_local(value) if value else None


def _iso(at: datetime.datetime) -> str:
    return at.isoformat(timespec="minutes")


def _clock(at: datetime.datetime) -> str:
    return at.strftime("%H:%M")


def length(minutes: float) -> str:
    """"45 minutes", "1 hour", "2½ hours": free time as a person says it, never more than there is."""
    if minutes < 60:
        return f"{max(5, 5 * int(minutes // 5))} minutes"
    halves = int(minutes // 30)
    whole, half = divmod(halves, 2)
    return f"{whole}{'½' if half else ''} {'hour' if halves == 2 else 'hours'}"


def _isolated(text: str) -> str:
    """A name or title inside an English sentence, so a Hebrew one does not reorder it."""
    return f"\u2068{text}\u2069"


# --- Blocks -----------------------------------------------------------------------------------------------

def _block(key: str, item: Dict[str, Any], start: datetime.datetime, end: Optional[datetime.datetime], **more: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"key": key, "title": item["title"], "kind": item["kind"], "start": start, "end": end}
    for name in ("ref", "note", "open"):
        if item.get(name):
            out[name] = item[name]
    out.update({k: v for k, v in more.items() if v})
    return out


def _of_today(shown: Dict[str, Any], now: datetime.datetime) -> List[Dict[str, Any]]:
    out = []
    for n, item in enumerate(shown["happening"]):
        out.append(_block(f"now:{n}", item, _at(item.get("start")) or now, _at(item.get("end")), on=True, about=item.get("about")))
    for p in shown["ahead"]:
        at = _at(p.get("at"))
        if at is None:
            continue  # a moment nobody can put a time on is under the timeline, in words
        for n, item in enumerate(p["items"]):
            if item.get("by") != "dana" or item["kind"] == "leave":
                out.append(_block(f"{p['key']}:{n}", item, at, _at(item.get("end")), about=p.get("about"), label=p.get("label")))
    return out


def _of_tomorrow(shown: Dict[str, Any]) -> List[Dict[str, Any]]:
    items = (shown.get("tomorrow") or {}).get("items") or []
    return [_block(f"tom:{n}", item, start, _at(item.get("end"))) for n, item in enumerate(items)
            for start in [_at(item.get("start"))] if start and (item.get("by") != "dana" or item["kind"] == "leave")]


def _ways(blocks: List[Dict[str, Any]]) -> None:
    """"Leave for Dentist" lasts until the dentist: the way there is a trip of its own."""
    begins = {b["ref"]["id"]: b["start"] for b in blocks if b["kind"] == "event" and b.get("ref")}
    for b in blocks:
        if b["kind"] == "leave":
            to = begins.get((b.get("ref") or {}).get("id"))
            if to and to > b["start"]:
                b["kind"], b["end"] = "trip", to


def _lanes(blocks: List[Dict[str, Any]]) -> None:
    """``lane`` of ``lanes`` for the blocks that overlap (points take the whole track)."""
    group: List[Dict[str, Any]] = []
    ends: List[datetime.datetime] = []

    def close() -> None:
        for b in group:
            b["lanes"] = max(1, min(len(ends), LANES_MAX))
            b["lane"] = min(b["lane"], b["lanes"] - 1)
        group.clear()
        ends.clear()

    for b in blocks:
        if b["end"] is None:
            b["lane"], b["lanes"] = 0, 1
            continue
        if ends and b["start"] >= max(ends):
            close()
        lane = next((n for n, end in enumerate(ends) if end <= b["start"]), len(ends))
        ends[lane:lane + 1] = [b["end"]]
        b["lane"] = lane
        group.append(b)
    close()


def _gaps(blocks: List[Dict[str, Any]], start: datetime.datetime, end: datetime.datetime) -> List[Tuple[datetime.datetime, datetime.datetime]]:
    out, at = [], start
    for b in blocks:
        if b["start"] - at >= FREE_MIN * MINUTE:
            out.append((at, b["start"]))
        at = max(at, b["end"] or b["start"])
    if end - at >= FREE_MIN * MINUTE:
        out.append((at, end))
    return out


def _fits(gaps: List[Dict[str, Any]], things: List[Dict[str, Any]]) -> None:
    """The reminders without a time, dealt to the longest free times of the waking day first."""
    left = list(things)
    for g in sorted(gaps, key=lambda g: -g["minutes"]):
        hours = [h for h in (g["_from"].hour, (g["_to"] - MINUTE).hour) if FITS_HOURS[0] <= h < FITS_HOURS[1]]
        if g["minutes"] >= FITS_MIN and hours and left:
            g["fits"], left = left[:FITS_MAX], left[FITS_MAX:]


def track(shown: Dict[str, Any], now: datetime.datetime, day_end: datetime.datetime,
          trip: Optional[Dict[str, Any]] = None, things: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """What to draw of ``shown`` (a line): ``{date, today, from, to, blocks, free}``. ``trip``: the way home they usually
    take (:func:`way_home`). ``things``: the reminders that could go in free time."""
    blocks = _of_today(shown, now)
    last = max([b["end"] or b["start"] for b in blocks], default=None)
    evening = now.hour < routine.DAY_START or now.hour >= DAY_ENDS
    today = bool(blocks) or not (evening or now.hour >= DONE_FROM)
    if today:
        if trip:
            blocks.append(trip)
            last = max(last or trip["end"], trip["end"])
        start = now.replace(second=0, microsecond=0)
        close = now.replace(hour=DAY_ENDS, minute=0, second=0, microsecond=0) if now.hour >= routine.DAY_START else day_end
        end = min(day_end, max(close, last + 15 * MINUTE if last else close, start + 60 * MINUTE))
    else:
        blocks = _of_tomorrow(shown)
        date = routine.day_of(now) + datetime.timedelta(days=1)
        at = lambda hour: datetime.datetime.combine(date, datetime.time(hour), tzinfo=now.tzinfo)  # noqa: E731
        start = min([at(TOMORROW_FROM)] + [b["start"].replace(minute=0) for b in blocks])
        end = max([at(TOMORROW_TO)] + [(b["end"] or b["start"]) + 15 * MINUTE for b in blocks])
    _ways(blocks)
    blocks.sort(key=lambda b: (b["start"], b["end"] is None, -(b["end"] or b["start"]).timestamp()))
    _lanes(blocks)
    free = [{"_from": a, "_to": b, "minutes": int((b - a) / MINUTE), "words": f"{length((b - a) / MINUTE)} free"}
            for a, b in _gaps(blocks, start, end)]
    _fits(free, things or [])
    for b in blocks:
        b["time"] = _clock(b["start"])
        b["start"] = _iso(b["start"])
        b["end"], b["until"] = (_iso(b["end"]), _clock(b["end"])) if b["end"] else (None, None)
    return {"date": start.date().isoformat(), "today": today, "from": _iso(start), "to": _iso(end),
            "blocks": [{k: v for k, v in b.items() if v is not None} for b in blocks],
            "free": [{"from": _iso(g.pop("_from")), "to": _iso(g.pop("_to")), **g} for g in free]}


def way_home(leave: Optional[routine.Usual], arrive: Optional[routine.Usual], shown: Dict[str, Any], place: str,
             now: datetime.datetime) -> Optional[Dict[str, Any]]:
    """The usual way home from ``place``, only when both its ends are what most days are like (``firm``), it is still
    ahead, and nothing on the calendar says they will be somewhere else then."""
    if not leave or not arrive or not (leave.firm and arrive.firm) or not now < leave.at < arrive.at:
        return None
    if arrive.at - leave.at > datetime.timedelta(hours=3):
        return None
    for item in [*shown["happening"], *(i for p in shown["ahead"] for i in p["items"])]:
        start, end = _at(item.get("start")), _at(item.get("end"))
        if item["kind"] == "event" and start and end and start < arrive.at and end > leave.at:
            return None
    # A train around then is the way home, and it says exactly when.
    rides = [(_at(p.get("at")), _at(i.get("end"))) for p in shown["ahead"] for i in p["items"] if i["kind"] == "train"]
    if any(s and e and s < arrive.at + 60 * MINUTE and e > leave.at - 60 * MINUTE for s, e in rides):
        return None
    return {"key": "way_home", "title": "The way home", "kind": "trip", "start": leave.at, "end": arrive.at, "about": True,
            "note": f"You usually leave {_isolated(place)} about then"}


# --- The moment -------------------------------------------------------------------------------------------

def _tone(now: datetime.datetime) -> str:
    if now.hour < 5 or now.hour >= 21:
        return "night"
    if not signal_history.is_workday(now.date()):
        return "weekend"
    if now.hour < 10:
        return "morning"
    return "day" if (now.hour, now.minute) < (16, 30) else "evening"


def _waiting(needs: List[Dict[str, Any]], now: datetime.datetime, urgent: bool) -> Optional[Dict[str, Any]]:
    for n in needs:
        at = _at(n.get("at"))
        if n.get("who") and at and now - at < datetime.timedelta(hours=WAITS_HOURS) and bool(n.get("urgent")) >= urgent:
            return n
    return None


def _busy(blocks: List[Dict[str, Any]]) -> Optional[Tuple[datetime.datetime, datetime.datetime]]:
    """The first stretch of the day that is mostly taken (:data:`PACKED_HOURS` or more), by three things or more."""
    timed = [(s, e) for b in blocks for s, e in [(_at(b["start"]), _at(b.get("end")))] if s and e]
    for i, (start, _) in enumerate(timed):
        end, taken, at, count = start, datetime.timedelta(), start, 0
        for s, e in timed[i:]:
            if s - end > 30 * MINUTE:
                break
            taken += max(e - max(s, at), datetime.timedelta())
            at = max(at, e)
            end, count = max(end, e), count + 1
        if count >= 3 and end - start >= datetime.timedelta(hours=PACKED_HOURS) and taken >= PACKED_SHARE * (end - start):
            return start, end
    return None


def _part(at: datetime.datetime) -> str:
    return "morning" if at.hour < 12 else "afternoon" if at.hour < 17 else "evening"


def moment(shown: Dict[str, Any], drawn: Dict[str, Any], needs: List[Dict[str, Any]], now: datetime.datetime,
           at_home: bool = False, weather: str = "", train: str = "") -> Dict[str, Any]:
    """``{tone, scene, title, text, until?, card?, block?}``: what matters now. ``until``: the title says a time that
    passes then, so a client that could not refresh says the day instead. ``card`` / ``block``: what it is about."""
    tone = _tone(now)
    scene = {"night": "night", "weekend": "park"}.get(tone, "home" if at_home else "office")
    out: Dict[str, Any] = {"tone": tone, "scene": scene}
    blocks = drawn["blocks"] if drawn["today"] else []
    free = drawn["free"]

    def said(title: str, text: str = "", **more: Any) -> Dict[str, Any]:
        out.update({"title": title, "text": text, **{k: v for k, v in more.items() if v}})
        return out

    who = _waiting(needs, now, urgent=True)
    if who:
        return said(f"{_isolated(cards.clip(who['who'], 24))} needs you now", cards.clip(who.get("text"), 90), card=who.get("card"))
    # What starts or must be left for within the half hour.
    for b in blocks:
        start = _at(b["start"])
        if start is None or b.get("on") or b.get("about") or b["kind"] not in GOING:
            continue
        if start - now > SOON * MINUTE:
            break
        title = cards.clip(b["title"], 28)
        if b["kind"] == "event":
            out.update(tone="event", scene="event")
            note = b.get("note") or f"Until {b['until']}" if b.get("until") else ""
            return said(f"{_isolated(title)} at {b['time']}", cards.clip(note, 60), until=b["start"], block=b["key"])
        if b["kind"] == "train":
            out["scene"] = "train"
            return said(f"Train at {b['time']}", cards.clip(b.get("note") or b["title"], 60), until=b["start"], block=b["key"])
        out["scene"] = "train" if train else "road"
        return said(f"Leave at {b['time']}", cards.clip(b["title"], 60), until=b["start"], block=b["key"])
    on = next((b for b in blocks if b.get("on") and not b.get("about")), None)
    if on and on["kind"] == "train":
        out["scene"] = "train"
        return said(cards.clip(on["title"], 28), f"Arrives {on['until']}", until=on.get("end"), block=on["key"])
    if on and on.get("until"):
        out.update(tone="event", scene="event")
        return said(cards.clip(on["title"], 28), f"Until {on['until']}", until=on.get("end"), block=on["key"])
    home = next((b for b in blocks if b["key"] == "way_home"), None)
    if home and _at(home["start"]) - now <= SOON * MINUTE:
        out["scene"] = "train" if train else "road"
        return said("Time to head home soon", train or f"You're usually home about {home['until']}", block="way_home")
    if not drawn["today"]:
        first = (shown.get("tomorrow") or {}).get("first") or ""
        return said("That's all for today", f"Tomorrow starts at {first.partition(' ')[0]} with {_isolated(first.partition(' ')[2])}"
                    if first else "Nothing planned for tomorrow")
    who = _waiting(needs, now, urgent=False)
    if who:
        return said(f"{_isolated(cards.clip(who['who'], 20))} is waiting for you", cards.clip(who.get("text"), 90), card=who.get("card"))
    packed = _busy(blocks)
    if packed:
        return said(f"A packed {_part(packed[0])}", f"Busy from {_clock(packed[0])} to {_clock(packed[1])}")
    ahead = next((b for b in blocks if b["kind"] in GOING and not b.get("on")), None)
    if ahead is None:
        rest = "today" if now.hour < 17 else "this evening"
        return said(f"Nothing planned {rest}", weather or (f"{len(blocks)} reminders to come" if len(blocks) > 1 else ""))
    if free and _at(free[0]["from"]) <= now and free[0]["minutes"] >= 60:
        about = "about " if ahead.get("about") else ""
        return said(f"Free until {about}{ahead['time']}", f"Then {_isolated(cards.clip(ahead['title'], 50))}", until=ahead["start"], block=ahead["key"])
    return said(f"Next at {ahead['time']}", cards.clip(ahead["title"], 60), until=ahead["start"], block=ahead["key"])
