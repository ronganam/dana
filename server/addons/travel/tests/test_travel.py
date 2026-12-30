"""Leave on time (docs/travel.md), with a calendar, a phone's transitions and Google that are fakes and a fixed clock:
which events count and why not, where from, own drives before Google, what Google is sent and what is kept, said once and
again only when it became earlier, moved events, already left, no key, failures, the day's limit, a restart, the clock
change, two users with it and one without, the page and the day's line.

Run: bin/test test_travel
"""
import asyncio
import datetime
import json
import os
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Tuple

import httpx
from cryptography.fernet import Fernet

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("travel_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, str(testenv.SERVER))

_connect = sqlite3.connect


def _no_waiting(*args: Any, **kwargs: Any) -> sqlite3.Connection:
    """Hundreds of ticks each write a little: not one waits for the disk."""
    conn = _connect(*args, **kwargs)
    conn.execute("PRAGMA synchronous = OFF")
    return conn

sqlite3.connect = _no_waiting

from core import db, users
db.migrate()
users.bootstrap()
import addons  # noqa: F401 — registers every addon

from core import context_chats, clock, day, notify, screens, shade, signal_history, speak, undo, wake_window, zones
from core.addons import Addon, BriefingContext, NowContext, registry, store as addon_store
from core.db import connection
from addons.calendar.events import _online
from addons.travel import google, hooks, places, plan, store
from addons.travel.addon import addon

ROBIN = users.first_admin()
GAL = users.create("Gal", telegram_ids=[222])
MAYA = users.create("Maya", telegram_ids=[333])
results: List[tuple] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail != "" and not cond else ""))


# --- Fakes ---------------------------------------------------------------------------------------------

TZ = clock.get_timezone()
UTC = datetime.timezone.utc
DAY = datetime.date(2027, 1, 4)     # a Monday
_now = [datetime.datetime(2027, 1, 4, 9, 0, tzinfo=TZ)]
clock.now = lambda: _now[0]
_mono = [1000.0]
plan.monotonic = lambda: _mono[0]

EVENTS: Dict[str, Optional[List[Dict[str, Any]]]] = {}
TOLD: List[Tuple[str, Dict[str, Any]]] = []
ASKED: List[httpx.Request] = []
WAY: Dict[str, Any] = {"minutes": 35, "geo": {}, "status": 200, "error": None, "end": (32.1, 34.9), "routes": None}
fakes = Addon("calfake", title="Fakes", description="A calendar")


@fakes.provide("events_near", rank=1)
async def _near(user: Any, wait: float = 0) -> Optional[List[Dict[str, Any]]]:
    return EVENTS.get(user.id, [])


async def fake_notify(user: Any, message: notify.Message) -> Dict[str, bool]:
    TOLD.append((user.id, message.data))
    shade.route(user, about=message.about, label=message.label, lane=message.lane, data=message.data, hours=message.hours)
    return {"push": True}

notify.send = fake_notify


def answer(request: httpx.Request) -> httpx.Response:
    ASKED.append(request)
    if WAY["error"]:
        raise WAY["error"]
    if WAY["status"] != 200:
        return httpx.Response(WAY["status"], json={"error": {"code": WAY["status"], "message": "no"}})
    asked = json.loads(request.content)
    routes = WAY["routes"] if WAY["routes"] is not None else [{"duration": f"{WAY['minutes'] * 60}s"}]
    out: Dict[str, Any] = {"routes": routes}
    if "geocodingResults" in request.headers["X-Goog-FieldMask"]:
        lat, lon = WAY["end"]
        for r in routes:
            r["legs"] = [{"startLocation": {"latLng": {"latitude": 32.0, "longitude": 34.8}},
                          "endLocation": {"latLng": {"latitude": lat, "longitude": lon}}}]
        out["geocodingResults"] = {side: {"geocoderStatus": {}, "type": ["street_address"], "placeId": f"id-{side}", **WAY["geo"]}
                                   for side in ("origin", "destination") if "address" in asked[side]}
    return httpx.Response(200, json=out)

google.transport = httpx.MockTransport(answer)


def at(hour: int, minute: int = 0, day_: datetime.date = DAY) -> datetime.datetime:
    return datetime.datetime.combine(day_, datetime.time(hour, minute), tzinfo=TZ)


def event(title: str, start: datetime.datetime, location: str = "12 Oak Street, Rivertown", minutes: int = 60, **more: Any) -> Dict[str, Any]:
    end = (start.astimezone(UTC) + datetime.timedelta(minutes=minutes)).astimezone(TZ)
    return {"id": f"id {title}", "title": title, "start": start.isoformat(), "end": end.isoformat(), "all_day": False,
            "location": location, "attendees": [], "calendar_id": "primary", "free": False, "online": False, **more}


def moved(user: Any, signal: str, action: str, when: datetime.datetime, zone: str = "") -> None:
    real, signal_history.HISTORY_DAYS = signal_history.HISTORY_DAYS, 10_000
    signal_history.remember(user, signal, action, when, zone=zone)
    signal_history.HISTORY_DAYS = real


def fresh(*events: Dict[str, Any], user: Any = ROBIN, now: datetime.datetime = at(9), home: bool = True) -> None:
    """A clean start for ``user``: these events, at Home since seven (or nowhere known), nothing said or known."""
    with connection() as conn:
        for table in ("travel_events", "travel_places", "travel_calls", "says", "signal_history", "shade_notes"):
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user.id,))
        conn.commit()
    EVENTS[user.id] = list(events)
    TOLD.clear(), ASKED.clear(), plan._ways.clear(), plan._told_early.clear(), plan._told_go.clear()
    WAY.update(minutes=35, geo={}, status=200, error=None, end=(32.1, 34.9), routes=None)
    _now[0] = now
    if home:
        moved(user, "location", "arrive", (now.astimezone(UTC) - datetime.timedelta(hours=2)).astimezone(TZ), "Home")


async def run(until: datetime.datetime, user: Any = ROBIN) -> None:
    """From now to ``until`` with a tick each 5 minutes of the clock (the times here are all on them), and at the end."""
    while True:
        await plan.tick(user, _now[0])
        if _now[0].astimezone(UTC) >= until.astimezone(UTC):
            return
        step = min(datetime.timedelta(minutes=5 - _now[0].minute % 5), until.astimezone(UTC) - _now[0].astimezone(UTC))
        _now[0] = (_now[0].astimezone(UTC) + step).astimezone(TZ)
        _mono[0] += step.total_seconds()


def why(user: Any = ROBIN) -> List[str]:
    return [t.why for t in plan.trips(user, EVENTS[user.id], _now[0])]


GO = "Leave now: 35 min to Dentist"      # said when the leaving time came and they are still there


def titles() -> List[str]:
    return [d["title"] for _, d in TOLD]


def key(value: Optional[str]) -> None:
    addon.set_server_value("google_key", value)


def setup() -> None:
    addon_store.connect(ROBIN, "calendar", credentials={"refresh_token": "x"})
    addon_store.connect(GAL, "calendar", credentials={"refresh_token": "y"})
    for u in (ROBIN, GAL):
        addon_store.connect(u, "travel")
        addon_store.connect(u, "calfake")
        zones.create(u, "Home", 32.0, 34.8, 100, is_home=True)
    zones.create(ROBIN, "Office", 32.1, 34.85, 100)
    zones.create(ROBIN, "The north", 33.0, 35.5, 20_000)


# --- Which events, and from where -----------------------------------------------------------------------

async def test_which() -> None:
    key("test-key")
    at11 = at(11)
    cases = {
        "all day": (event("A", at11, all_day=True), None),
        "no address": (event("A", at11, ""), "It has no address"),
        "a meeting link and nothing else": (event("A", at11, "", online=True), "It is online"),
        "the link as its place": (event("A", at11, "https://meet.example.org/abc"), "It is online"),
        "Zoom in words, with its numbers": (event("A", at11, "Zoom Meeting, ID 834 2345"), "It is online"),
        "Teams and a room": (event("A", at11, "Microsoft Teams Meeting; Room 4"), "It is online"),
        "in Hebrew": (event("A", at11, "שיחת טלפון"), "It is online"),
        "free time": (event("A", at11, free=True), "It is marked as free time"),
        "only a name": (event("A", at11, "Riverside Clinic"), places.VAGUE_WHY),
        "where they are, by name": (event("A", at11, "home"), "You are there"),
        "an area they saved": (event("A", at11, "The north"), plan.WIDE_WHY),
        "an address and a link: a place": (event("A", at11, "Zoom, 12 Oak Street, Rivertown", online=True), ""),
        "an address in Hebrew without commas": (event("A", at11, "האלון 12 עיר הנהר"), ""),
        "another of their places": (event("A", at11, "office"), ""),
    }
    for name, (e, expected) in cases.items():
        fresh(e)
        got = why()
        check(f"which: {name}", got == ([] if expected is None else [expected]), got)
        if expected:
            await run(at(9, 1))
            check(f"which: {name}: Google is not asked", not ASKED)
    check("the calendar tells a meeting link from a note", _online({"description": "Join: https://us02.zoom.us/j/1"})
          and _online({"hangoutLink": "x"}) and not _online({"description": "Bring the zoom lens", "location": "12 Oak Street"}))


async def test_origin() -> None:
    key("test-key")
    dentist = event("Dentist", at(12))
    fresh(dentist, home=False)
    check("from: nothing known, nothing said", why() == [plan.UNKNOWN_WHY])
    moved(ROBIN, "location", "arrive", at(9, 0, DAY - datetime.timedelta(days=2)), "Home")
    check("from: Home two days ago, and no sign of leaving", why() == [""])
    moved(ROBIN, "location", "leave", at(8, 50), "Home")
    check("from: left Home, at none of their places", why() == [plan.UNKNOWN_WHY])
    moved(ROBIN, "car", "enter", at(8, 55))
    check("from: driving", why() == ["You are on the way"])
    lunch = event("Lunch", at(10), "3 Elm Road, Rivertown", 75)
    fresh(lunch, dentist)
    t = plan.trips(ROBIN, EVENTS[ROBIN.id], _now[0])[1]
    check("from: another event comes just before it", t.origin.address == "3 Elm Road, Rivertown", t)
    fresh(event("Lunch", at(10), "3 Elm Road, Rivertown", 30), dentist)
    t = plan.trips(ROBIN, EVENTS[ROBIN.id], _now[0])[1]
    check("from: one that ends more than an hour before does not count", t.origin.name == "Home", t)
    fresh(lunch, dentist, now=at(11, 20), home=False)
    moved(ROBIN, "location", "leave", at(9, 40), "Home")
    t = plan.trips(ROBIN, EVENTS[ROBIN.id], _now[0])[0]
    check("from: it ended, and they are at none of their places", t.origin and t.origin.address == "3 Elm Road, Rivertown", t)
    fresh(event("Lunch", at(11), minutes=50), event("Dentist", at(12)))
    check("from: two at one place", why() == ["", plan.SAME_WHY], why())


# --- Google ------------------------------------------------------------------------------------------------

async def test_google() -> None:
    key("test-key")
    fresh(event("Dentist, private", at(14)))
    await run(at(12, 0))
    first, later = ASKED[0], ASKED[1:]
    body = json.loads(first.content)
    check("Google: what it is sent", first.headers["X-Goog-Api-Key"] == "test-key" and body == {
        "origin": {"location": {"latLng": {"latitude": 32.0, "longitude": 34.8}}},
        "destination": {"address": "12 Oak Street, Rivertown"}, "travelMode": "DRIVE", "routingPreference": "TRAFFIC_AWARE",
        "departureTime": body.get("departureTime")} and body["departureTime"] == "2027-01-04T10:55:00Z", body)
    check("Google: never the title", all(b"private" not in r.content for r in ASKED))
    check("Google: the address once, then its id and only the duration",
          later and all(json.loads(r.content)["destination"] == {"placeId": "id-destination"}
                        and r.headers["X-Goog-FieldMask"] == "routes.duration" for r in later), [r.content for r in later])
    # Leaves 13:20: first at 10:00, then 180, 90, 60 … before it.
    k = next(iter(store.known(ROBIN).values()))
    check("Google: looks at 10:00, 10:20, 11:50, and next at 12:20",
          len(ASKED) == 3 and k.next_at == at(12, 20) and k.minutes == 35, (len(ASKED), k))
    with connection() as conn:
        kept = json.dumps([tuple(r) for t in ("travel_places", "travel_events") for r in conn.execute(f"SELECT * FROM {t}")])
    check("kept: no address and no title", "Oak" not in kept and "Dentist" not in kept, kept)
    for name, geo in (("a part of the address", {"partialMatch": True}), ("a town", {"type": ["locality", "political"]}),
                      ("not found", {"geocoderStatus": {"code": 5}})):
        fresh(event("Dentist", at(12)))
        WAY["geo"] = geo
        await run(at(11, 59))
        check(f"Google took it for {name}: asked once, nothing said", len(ASKED) == 1 and not TOLD
              and why() == [plan.NOT_SURE_WHY], (len(ASKED), TOLD, why()))
    fresh(event("Dentist", at(12)))
    WAY["end"] = (32.0, 34.8)
    await run(at(9, 5))
    check("an address that is Home: they are there", why() == ["You are there"] and len(ASKED) == 1, why())
    zones.create(ROBIN, "Clinic", 32.1, 34.9, 80)
    check("another place saved: addresses are looked up again", not store.places(ROBIN, _now[0]) or await _settle())
    fresh(event("Dentist", at(12)))
    await run(at(9, 5))
    t = plan.trips(ROBIN, EVENTS[ROBIN.id], _now[0])[0]
    check("an address that lies in a place they saved is that place", t.place.name == "Clinic" and t.minutes == 35, t)
    zones.delete(ROBIN, zones.find(ROBIN, "Clinic").id)
    fresh(event("Dentist", at(12)))
    WAY["minutes"] = 200
    await run(at(11, 59))
    check("a trip of more than 3 hours is left to them", not TOLD and why() == [plan.FAR_WHY], (TOLD, why()))
    fresh(event("Dentist", at(12)))
    WAY["routes"] = []
    await run(at(11, 59))
    check("no way there: nothing said", not TOLD and len(ASKED) == 1 and why() == [""], (TOLD, len(ASKED)))


async def _settle() -> bool:
    """The handlers of events run as tasks."""
    for _ in range(20):
        await asyncio.sleep(0)
    return not store.places(ROBIN, _now[0])


async def test_transit() -> None:
    key("test-key")
    addon_store.update(ROBIN, "travel", settings={"mode": "transit"})
    fresh(event("Dentist", at(12)))
    # There by 11:55: a bus at 11:00 after a walk of 6 minutes, though the way itself takes 48.
    WAY["routes"] = [{"duration": "2880s", "legs": []}]
    legs = [{"steps": [{"staticDuration": "360s"}, {"staticDuration": "2400s", "transitDetails": {
        "stopDetails": {"departureTime": "2027-01-04T09:00:00Z"}}}, {"staticDuration": "120s"}]}]
    check("a timetable: leave for the bus that goes", google._lead({"duration": "2880s", "legs": legs}, "transit", at(11, 55)) == 61 * 60)
    await run(at(9, 1))
    body = json.loads(ASKED[0].content)
    check("public transport asks for the time to be there", body["travelMode"] == "TRANSIT" and body["arrivalTime"] == "2027-01-04T09:55:00Z"
          and "routingPreference" not in body and "departureTime" not in body, body)
    addon_store.update(ROBIN, "travel", settings={"mode": "walking"})
    ASKED.clear()
    await plan.tick(ROBIN, _now[0])
    body = json.loads(ASKED[0].content)
    check("another way of going is looked at at once", body["travelMode"] == "WALK" and "routingPreference" not in body, body)
    addon_store.update(ROBIN, "travel", settings={"mode": "car"})


# --- Own drives -------------------------------------------------------------------------------------------------

def drove(day_: datetime.date, hour: int, minutes: int, user: Any = ROBIN, to: str = "Office") -> None:
    began = at(hour, 0, day_)
    moved(user, "location", "leave", began + datetime.timedelta(minutes=2), "Home")
    moved(user, "car", "enter", began)
    moved(user, "location", "arrive", began + datetime.timedelta(minutes=minutes - 1), to)
    moved(user, "car", "leave", began + datetime.timedelta(minutes=minutes))
    moved(user, "location", "leave", began + datetime.timedelta(minutes=minutes + 200), to)
    moved(user, "location", "arrive", began + datetime.timedelta(minutes=minutes + 230), "Home")


async def test_drives() -> None:
    key(None)
    days = [DAY - datetime.timedelta(days=n) for n in range(1, 20)]
    fresh(event("Stand-up", at(12), "Office"), home=False)
    for d, m in zip(days, (20, 24, 90)):
        drove(d, 11, m)
    moved(ROBIN, "location", "arrive", at(7), "Home")
    await run(at(9, 1))
    k = next(iter(store.known(ROBIN).values()))
    check("own drives: three are not enough, and without a key nothing is known", k.minutes is None and k.why == plan.NO_KEY_WHY, k)
    drove(days[3], 11, 26)
    fresh_rows = list(days[4:8])
    k0 = plan.drives.typical(ROBIN, *_places(), zones.list_zones(ROBIN), at(11), _now[0])
    check("own drives: the middle of four", k0 == 25, k0)
    for d in fresh_rows:
        drove(d, 17, 50)
    k1 = [plan.drives.typical(ROBIN, *_places(), zones.list_zones(ROBIN), at(h), _now[0]) for h in (11, 17)]
    check("own drives: those near the same hour", k1 == [25, 50], k1)
    k2 = plan.drives.typical(ROBIN, *reversed(_places()), zones.list_zones(ROBIN), at(11), _now[0])
    check("own drives: the way back was never driven", k2 is None, k2)
    key("test-key")
    await run(at(11, 20))
    check("own drives win over Google: said, and Google not asked", titles() == ["Leave by 11:30 (25 min)"] and not ASKED, (titles(), len(ASKED)))
    said = _says(ROBIN)
    check("the page says how it knows", said[0]["why"] == "From Home, by your own drives" and TOLD[0][1]["open"] == plan.PAGE, said)


def _places() -> Tuple[Any, Any]:
    return zones.home(ROBIN), zones.find(ROBIN, "Office")


def _says(user: Any) -> List[Dict[str, Any]]:
    with connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM says WHERE user_id = ? ORDER BY created_at, id", (user.id,))]


# --- Saying ------------------------------------------------------------------------------------------------------

async def test_said() -> None:
    key("test-key")
    fresh(event("Dentist", at(12)))
    await run(at(11, 4))
    check("said: not before 15 minutes to go", not TOLD)
    await run(at(11, 59))
    s = _says(ROBIN)
    check("said: when it helps, and once more when it is time", titles() == ["Leave by 11:20 (35 min)", GO] and TOLD[0][1]["text"] == "Dentist, 12:00", TOLD)
    check("said: by the leaving time, worth nothing after the start",
          [store.when(s[0][x]) for x in ("by_at", "until_at", "said_at")] == [at(11, 20), at(12), at(11, 5)], s)
    soft, go = (d["wrist"] for _, d in TOLD)
    check("the watch: softly first, then over the whole face, with the way there as its button",
          (soft["title"], soft.get("full"), go["title"], go.get("full")) == ("Leave by 11:20", None, "Leave now", True)
          and go["options"] == [{"label": "Navigate", "navigate": "12 Oak Street, Rivertown"}] and go["kicker"] == "Dentist, 12:00"
          and go["id"] == soft["id"] == TOLD[0][1]["tag"] == TOLD[1][1]["tag"], (soft, go))
    ref = go["talk"]["id"]
    chat = context_chats.build_chat_context(ROBIN, "trip", ref)
    prompt = context_chats.context_prompt(ROBIN, chat) or ""
    check("a chat about it knows the event, the way and the hour", chat["title"] == "Dentist" and "12 Oak Street" in prompt and "leave at 11:20" in prompt, (chat, prompt))
    try:
        context_chats.build_chat_context(GAL, "trip", ref)
        check("a chat about it: nobody else's", False)
    except LookupError:
        check("a chat about it: nobody else's", True)

    fresh(event("Work", at(12), "Office"))
    await run(at(11, 6))
    check("the watch: a place of their own by its point", TOLD[0][1]["wrist"]["options"][0]["navigate"] == "32.1,34.85", TOLD)
    check("it needs them until they go", [n["title"] for n in shade.notes(ROBIN, shade.NEED)] == ["Leave by 11:20 (35 min)"], shade.notes(ROBIN, shade.NEED))
    moved(ROBIN, "location", "leave", at(11, 15), "Home")
    await run(at(11, 59))
    check("they left: it goes, and nothing more is said", len(TOLD) == 1 and not shade.notes(ROBIN, shade.NEED), titles())

    fresh(event("Dentist", at(12)))
    await run(at(11, 6))
    WAY["minutes"] = 42
    await run(at(11, 11))
    check("traffic: 7 minutes earlier is not said again", len(TOLD) == 1, titles())
    fresh(event("Dentist", at(12)))
    await run(at(11, 6))
    WAY["minutes"] = 50
    await run(at(11, 59))
    check("traffic: 15 minutes earlier is said again, once", titles() == ["Leave by 11:20 (35 min)", "Leave now: 50 min to Dentist"], titles())

    fresh(event("Dentist", at(12)))
    await run(at(11, 6))
    EVENTS[ROBIN.id] = [event("Dentist", at(14))]
    await run(at(13, 59))
    check("moved to later: said again for the new time", titles() == ["Leave by 11:20 (35 min)", "Leave by 13:20 (35 min)", GO], titles())
    fresh(event("Dentist", at(12)))
    await run(at(11, 6))
    EVENTS[ROBIN.id] = [event("Dentist", at(12, 5))]
    await run(at(12, 4))
    check("moved by 5 minutes: nothing new", titles() == ["Leave by 11:20 (35 min)", GO], titles())
    fresh(event("Dentist", at(12)))
    await run(at(10, 50))
    EVENTS[ROBIN.id] = []
    await run(at(11, 59))
    check("deleted: nothing is said", not TOLD)

    fresh(event("Dentist", at(9, 20)))
    await run(at(9, 19))
    check("first known when it is late: leave now, once", titles() == ["Leave now: 35 min to Dentist"]
          and TOLD[0][1]["text"] == "It starts at 09:20", TOLD)
    fresh(event("Dentist", at(9)), now=at(9, 1))
    await run(at(9, 5))
    check("it has started: nothing", not TOLD and not ASKED)

    fresh(event("Dentist", at(12)))
    await run(at(11, 3))
    moved(ROBIN, "location", "leave", at(11, 3), "Home")
    await run(at(11, 59))
    check("already left: nothing", not TOLD, titles())
    fresh(event("Dentist", at(12)))
    await run(at(11, 3))
    moved(ROBIN, "car", "enter", at(11, 3))
    await run(at(11, 59))
    check("driving: nothing", not TOLD, titles())

    fresh(event("Dentist", at(12)), event("Dentist", at(12), id="the same in another calendar"))
    await run(at(11, 59))
    check("one event in two calendars is said once", titles() == ["Leave by 11:20 (35 min)", GO], titles())
    fresh(event("\u202eDent\nist " + "x" * 300, at(9, 20)))
    await run(at(9, 2))
    check("others' words: one line, cut, no direction tricks", len(TOLD[0][1]["title"]) <= 120 and "\n" not in TOLD[0][1]["title"]
          and "\u202e" not in TOLD[0][1]["title"], TOLD)


async def test_early() -> None:
    key("test-key")
    next_day = DAY + datetime.timedelta(days=1)
    flight = event("Flight", at(6, 20, next_day), "Terminal 3, Rivertown Airport")
    lunch = event("Lunch", at(12, 0, next_day), "3 Elm Road, Rivertown")
    said = lambda: [(s["kind"], s["title"]) for s in _says(ROBIN)]  # noqa: E731
    fresh(flight, lunch, now=at(17))
    await run(at(17, 59))
    check("early: nothing before the evening", not said() and not ASKED)
    await run(at(18, 5))
    s = _says(ROBIN)
    check("early: the evening before, when to leave for the early one", said() == [("travel.early", "Tomorrow: leave by about 05:40 for Flight")]
          and s[0]["text"] == "It starts at 06:20, 35 min from Home" and len(ASKED) == 1, (said(), len(ASKED)))
    check("early: it waits for a good moment of this evening", s[0]["state"] == "held" and store.when(s[0]["by_at"]) == at(21, 45)
          and store.when(s[0]["until_at"]) == at(5, 40, next_day), s)
    data = json.loads(s[0]["data"])
    ask = lambda: hooks.still_tomorrow(ROBIN, "", data)  # noqa: E731
    moved(ROBIN, "location", "leave", at(18, 6), "Home")
    check("early: still so while they are out", await ask() is True)
    moved(ROBIN, "location", "arrive", at(18, 20), "Home")
    for name, other in (("moved", [event("Flight", at(9, 0, next_day), flight["location"])]), ("deleted", [])):
        EVENTS[ROBIN.id] = other
        check(f"early: {name}: no longer", await ask() is False)
    EVENTS[ROBIN.id] = [flight, lunch]
    await run(at(18, 30))
    await speak.tick(ROBIN)
    check("early: said in the evening", titles() == ["Tomorrow: leave by about 05:40 for Flight"], titles())
    plan._told_early.clear()   # a restart
    await run(at(23, 55))
    check("early: once, also after a restart", len(said()) == 1 and len(ASKED) == 1, (said(), len(ASKED)))
    _now[0] = at(2, 0, next_day)
    await run(at(5, 40, next_day))
    s = _says(ROBIN)
    check("early: the morning's own word stays as it is", [x["kind"] for x in s] == ["travel.early", "travel.leave", "travel.leave"] and s[1]["title"] == "Leave by 05:40 (35 min)", s)

    fresh(flight, now=at(18), home=False)
    moved(ROBIN, "location", "arrive", at(17), "Office")
    await run(at(19))
    check("early: not from somewhere else than Home", not said() and not ASKED)
    moved(ROBIN, "location", "leave", at(19), "Office")
    moved(ROBIN, "location", "arrive", at(19, 30), "Home")
    await run(at(19, 35))
    check("early: once they are at Home", [k for k, _ in said()] == ["travel.early"] and len(titles()) == 1, said())
    fresh(flight, now=at(18))
    WAY["status"] = 500
    await run(at(18, 20))
    check("early: a way that is not known: nothing is said, and Google is not asked every minute", not said() and len(ASKED) == 1, (said(), len(ASKED)))
    WAY["status"] = 200
    await run(at(18, 35))
    check("early: it is asked about again the same evening", [k for k, _ in said()] == ["travel.early"], said())
    fresh(lunch, event("Visit", at(9, 0, next_day)), now=at(18))
    await run(at(21))
    check("early: leaving at 08:20 is not early", not said(), said())
    wake_window.set_window(ROBIN, {"start": "09:00", "end": "12:00"})
    fresh(event("Visit", at(9, 0, next_day)), now=at(18))
    await run(at(18, 5))
    check("early: for who wakes later it is", said() == [("travel.early", "Tomorrow: leave by about 08:20 for Visit")], said())
    wake_window.set_window(ROBIN, None)
    fresh(event("Train", at(3, 0, next_day), "1 Station Road, Rivertown"), now=at(18))
    await run(at(18, 5))
    check("early: in the small hours it is still tonight", said() == [("travel.early", "Tonight: leave by about 02:20 for Train")], said())


async def test_still_true() -> None:
    key("test-key")
    fresh(event("Dentist", at(12)))
    await run(at(11, 6))
    data = json.loads(_says(ROBIN)[0]["data"])
    ask = lambda: hooks.still_true(ROBIN, "", data)  # noqa: E731
    check("still so: as it was", await ask() is True)
    e = EVENTS[ROBIN.id]
    for name, other in (("moved", [event("Dentist", at(12, 5))]), ("elsewhere", [event("Dentist", at(12), "9 Pine Lane, Rivertown")]),
                        ("deleted", [])):
        EVENTS[ROBIN.id] = other
        check(f"still so: {name}", await ask() is False)
    EVENTS[ROBIN.id] = None
    check("still so: a calendar that cannot be read tells nothing", await ask() is None)
    EVENTS[ROBIN.id] = e
    moved(ROBIN, "location", "leave", at(11, 5), "Home")
    check("still so: they left", await ask() is False)


# --- What goes wrong ------------------------------------------------------------------------------------------------

async def test_failures() -> None:
    key(None)
    fresh(event("Dentist", at(12)))
    await run(at(11, 59))
    page = await _page(ROBIN)
    check("no key: nothing said, nobody asked, the page says what is missing", not TOLD and not ASKED
          and any(r["title"] == "There is no Google Maps key" for s in page["sections"] for r in s["rows"]), page)
    key("test-key")
    for name, change, words in (("a refused key", {"status": 403}, google.KEY_REFUSED), ("an error", {"status": 500}, google.NO_ANSWER),
                                ("no connection", {"error": httpx.ConnectError("down")}, google.NO_ANSWER),
                                ("a strange answer", {"routes": [{"duration": "soon"}]}, google.NO_ANSWER)):
        fresh(event("Dentist", at(12)))
        WAY.update(change)
        await run(at(11, 59))
        k = next(iter(store.known(ROBIN).values()))
        check(f"{name}: nothing said, the reason kept, not asked every minute",
              not TOLD and k.why == words and len(ASKED) <= 16, (TOLD, k, len(ASKED)))
    WAY.update(status=403, routes=None)
    fresh(event("Dentist", at(12)))
    WAY["status"] = 403
    await run(at(9, 1))
    c = hooks.check(ROBIN, _now[0])
    check("the self-check says that the key is refused", not c.ok and google.KEY_REFUSED in c.detail, c)
    fresh(event("Dentist", at(12)))
    await run(at(10, 52))
    WAY["status"] = 500
    await run(at(11, 59))
    check("Google fails at the last look: what it said a moment before is said", titles() == ["Leave by 11:20 (35 min)", GO], titles())
    fresh(event("Dentist", at(12)))
    await run(at(9, 55))
    WAY["status"] = 500
    await run(at(11, 59))
    check("Google fails for an hour: an old time is not said", not TOLD, titles())
    check("one failed look after a good one is not yet a problem", hooks.check(ROBIN, at(10)).ok)
    EVENTS[ROBIN.id] = None
    await plan.tick(ROBIN, _now[0])
    page = await _page(ROBIN)
    check("a calendar that cannot be read: the page says so", "Your calendar can't be read right now"
          in [r["title"] for s in page["sections"] for r in s["rows"]])


async def test_limit() -> None:
    key("test-key")
    fresh(user=GAL)
    fresh()
    EVENTS[ROBIN.id] = [event(f"Visit {n}", at(12), f"{n} Oak Street, Rivertown") for n in range(1, 36)]
    EVENTS[GAL.id] = [event("Gym", at(12))]
    await plan.tick(ROBIN, _now[0])
    whys = {k.why for k in store.known(ROBIN).values()}
    check("the day's limit: 30 questions, then the page says why", len(ASKED) == store.CALLS_A_DAY and whys == {"", plan.LIMIT_WHY}, (len(ASKED), whys))
    await plan.tick(GAL, _now[0])
    check("the limit is each user's own", len(ASKED) == store.CALLS_A_DAY + 1)
    check("the next day counts again", store.take_call(ROBIN, at(9, 0, DAY + datetime.timedelta(days=1))))


async def test_restart() -> None:
    key("test-key")
    fresh(event("Dentist", at(12)))
    await run(at(10, 0))
    asked = len(ASKED)
    plan._ways.clear()  # nothing but the database is kept
    await run(at(10, 5))
    check("a restart: nothing is asked again", len(ASKED) == asked)
    await run(at(11, 5))
    k = next(iter(store.known(ROBIN).values()))
    store.save(ROBIN, plan.replace(k, said=0, said_leave_at=None))  # it stopped between saying and keeping that it did
    await run(at(11, 59))
    check("a restart in between: not said twice", titles() == ["Leave by 11:20 (35 min)", GO], titles())
    store.prune(ROBIN, at(9, 0, DAY + datetime.timedelta(days=3)))
    check("old events are forgotten, addresses stay", not store.known(ROBIN) and store.places(ROBIN, _now[0]))
    late = at(9, 0, DAY + datetime.timedelta(days=91))
    check("an address is forgotten after 90 days", not store.places(ROBIN, late))


async def test_clock_change() -> None:
    key("test-key")
    spring = datetime.date(2027, 3, 26)     # 02:00 becomes 03:00
    start = at(3, 30, spring)               # half an hour after the change
    fresh(event("Airport bus", start), now=at(0, 0, spring))
    await run(at(1, 30, spring))
    t = plan.trips(ROBIN, EVENTS[ROBIN.id], _now[0])[0]
    # 40 minutes before 03:30 is 01:50 on that night, not 02:50.
    check("the clock change: minutes are real minutes", t.leave.astimezone(TZ).strftime("%H:%M") == "01:50", t.leave)


# --- Two users, the page, the day ---------------------------------------------------------------------------------------

async def _page(user: Any) -> Dict[str, Any]:
    with users.acting_as(user):
        return await screens.render(user, "travel", "leave", {})


async def test_users() -> None:
    key("test-key")
    fresh(event("Dentist", at(12)))
    fresh(event("Yoga", at(12), "7 Birch Way, Rivertown"), user=GAL)
    addon_store.update(GAL, "travel", settings={"buffer": "20"})
    for u in (ROBIN, GAL):
        _now[0] = at(9)
        await run(at(9, 1), u)
    ctx = NowContext(now=_now[0], hidden={}, events=EVENTS[ROBIN.id])
    mine = hooks.leaving(ROBIN, ctx)
    theirs = hooks.leaving(GAL, NowContext(now=_now[0], hidden={}, events=EVENTS[GAL.id]))
    check("the day's line: each their own, by their own minutes to spare",
          [(i.title, i.at.strftime("%H:%M")) for i in mine + theirs] == [("Leave for Dentist", "11:20"), ("Leave for Yoga", "11:05")], mine + theirs)
    shown = day.ahead(ROBIN, _now[0], EVENTS[ROBIN.id], ctx, set())
    first = shown["ahead"][0]
    check("the day's line: a point at the leaving time, by Dana, that opens the event", first["time"] == "11:20" and first["items"] == [
        {"title": "Leave for Dentist", "kind": "leave", "ref": {"type": "event", "id": "id Dentist"}, "note": "35 min from Home", "by": "dana"}], first)
    said = day.overview({**shown, "happening": [], "anytime": []})
    check("a model is not told that Dana leaves", "Leave for Dentist (Dana worked this out)" in said[0]["items"], said)
    brief = [await hooks.briefing_leave(u, BriefingContext(now=n)) for u, n in ((ROBIN, _now[0]), (GAL, _now[0]), (ROBIN, at(11, 30)))]
    check("the morning briefing: when to leave for the first event, each their own; nothing once it is past",
          [b.points if b else None for b in brief] == [["Leave at 11:20 for Dentist"], ["Leave at 11:05 for Yoga"], None], brief)
    page = await _page(ROBIN)
    row = page["sections"][0]["rows"][0]
    check("the page: from where, how long, how it is known", row["title"] == "Dentist"
          and row["text"] == "12:00 · From Home, 35 min by Google, with traffic" and row["trailing"] == {"value": "Leave 11:20"}
          and "Yoga" not in json.dumps(page), page)
    check("the page: says plainly what Google gets", "are sent to Google Maps" in page["sections"][-1]["text"])
    with users.acting_as(ROBIN):
        done = await screens.act(ROBIN, "travel", action="save", args={"mode": "walking", "buffer": 10})
    check("settings: saved", store.choices(ROBIN) == store.Choices("walking", 10), store.choices(ROBIN))
    with users.acting_as(ROBIN):
        await undo.run(done["undo_id"])
    check("settings: undone", store.choices(ROBIN) == store.Choices("car", 5), store.choices(ROBIN))
    for bad in ({"mode": "rocket"}, {"buffer": "31"}, {"buffer": "2.5"}, {"buffer": "nan"}):
        try:
            addon_store.update(ROBIN, "travel", settings=bad)
            check(f"settings: {bad} refused", False)
        except ValueError:
            check(f"settings: {bad} refused", True)
    check("off until it is turned on, and nothing for who lacks it", not addon.default_on and "travel" not in registry.active_addons(MAYA)
          and not any(h.addon == "travel" for h in registry.hooks("day_items", MAYA)) and "travel.leave" not in speak.kinds(MAYA))
    addon_store.disconnect(ROBIN, "travel")
    check("turned off: what was looked up of events and addresses goes, for this user only", not store.known(ROBIN) and not store.places(ROBIN, _now[0])
          and store.known(GAL) and store.places(GAL, _now[0]))
    addon_store.connect(ROBIN, "travel")
    store.mark(ROBIN, "", _now[0])
    store.mark(GAL, "", _now[0])
    users.remove(GAL.id)
    with connection() as conn:
        left = [conn.execute(f"SELECT COUNT(*) FROM {t} WHERE user_id = ?", (GAL.id,)).fetchone()[0]
                for t in ("travel_events", "travel_places", "travel_calls")]
    check("a user's rows go with them", left == [0, 0, 0] and not store.last_mark(GAL) and store.last_mark(ROBIN), left)


async def main() -> None:
    setup()
    for test in (test_which, test_origin, test_google, test_transit, test_drives, test_said, test_early, test_still_true, test_failures,
                 test_limit, test_restart, test_clock_change, test_users):
        await test()


if __name__ == "__main__":
    asyncio.run(main())
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; failed: {failed}" if failed else ""))
    sys.exit(1 if failed else 0)
