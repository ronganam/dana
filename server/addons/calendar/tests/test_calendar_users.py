"""Google Calendar per user (docs/access.md, "Addons"; docs/now.md; docs/people.md).
Run: bin/test test_calendar_users

Google's client is faked where it is built (``addons.calendar.client.build``):
each refresh token opens its own fake account with its own calendars and
events, and every request is recorded with the token it came with. The first
admin's calendar is connected by the operator (on a converted 9.0 database);
Bob connects his own account; Carl has no calendar.
Checked: nothing reads the old env names, the import tables or the memory;
tools, ``/api/calendar/*``, the selection, undo of added / changed events, accepting a suggestion (HTTP and
Now, with Now's undo), Now's events and approval card names, the briefing,
meeting cards and the self-check use only the acting
user's calendar with their own token; the credential cache per connection;
Carl: no tools, 403 on every endpoint, composers skip. No network.
"""

import asyncio
import datetime
import json
import os
import pathlib
import re
import sqlite3
import sys
import uuid
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
DB_PATH = testenv.isolate("calendar_users_test")
os.environ["API_TOKEN"] = "cal-users-test-env-token"  # a test value: the first admin's token (a headless install)
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials
os.environ["GOOGLE_CLIENT_ID"] = "server-client-id"  # the server's OAuth app (fake)
os.environ["GOOGLE_CLIENT_SECRET"] = "server-client-secret"
os.environ["GOOGLE_REFRESH_TOKEN"] = "robin-refresh"  # the old env import's names: read by nothing now
os.environ["TIMEZONE"] = "Asia/Jerusalem"

FIXTURE = os.path.join(testenv.FIXTURES, "db_9_0.sql")
ROBIN_SELECTION = ["robin-cal", "robin-work"]

# A production database before converting (9.0).
_db = sqlite3.connect(DB_PATH)
with open(FIXTURE, encoding="utf-8") as f:
    _db.executescript(f.read())
_db.commit()
_db.close()

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import db, users  # noqa: E402

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()
testenv.connect_admin("calendar", credentials={"refresh_token": "robin-refresh"},
                      settings={"calendar_id": "robin-cal", "selected_calendars": ROBIN_SELECTION})

from addons.calendar import api as calendar_api  # noqa: E402
from addons.phone import api as phone_api  # noqa: E402
from core import actions_api, approval_text, briefing, checks, clock, now as now_mod, now_api, undo  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.calendar import client as cal_client, events as calendar_events, today as cal_today  # noqa: E402
from addons.google_account import oauth as google_oauth  # noqa: E402
from core.addons import registry, store  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


# --- A fake Google Calendar, one account per refresh token ---------------------------------------

class HttpError(Exception):
    pass


class FakeAccount:
    def __init__(self, name: str, calendars: Dict[str, Dict[str, Any]]) -> None:
        self.name = name
        self.calendars = calendars  # id -> {"summary", "primary", "events": {id: event}}
        self.fail = False
        self.seq = 0

    def event(self, cal: str, eid: str) -> Dict[str, Any]:
        ev = self.calendars.get(cal, {}).get("events", {}).get(eid)
        if ev is None:
            raise HttpError(f"<HttpError 404 when requesting {eid}>")
        return ev


NOW = clock.now()
# Starting in a few minutes, but still today (Now / the briefing read today only).
SOON = min(NOW + datetime.timedelta(minutes=5), NOW.replace(hour=23, minute=59, second=59)).isoformat()


def _ev(eid: str, title: str, start: str, **extra: Any) -> Dict[str, Any]:
    return {"id": eid, "summary": title, "start": {"dateTime": start}, "end": {"dateTime": start},
            "updated": "u0", **extra}


ACCOUNTS = {
    "robin-refresh": FakeAccount("robin", {
        "robin-cal": {"summary": "Robin", "primary": True, "events": {"r1": _ev("r1", "Robin standup", SOON)}},
        "robin-work": {"summary": "Robin work", "events": {"r2": _ev("r2", "Robin review", SOON, location="Office")}},
        "robin-other": {"summary": "Robin other (not selected)", "events": {"r3": _ev("r3", "Robin hidden", SOON)}},
    }),
    "bob-refresh": FakeAccount("bob", {
        "primary": {"summary": "Bob", "primary": True, "events": {"b1": _ev("b1", "Bob dentist", SOON)}},
        "bob-family": {"summary": "Bob family", "events": {"b2": _ev("b2", "Bob dinner", SOON)}},
    }),
}
REQUESTS: List[Tuple[str, str, str]] = []  # (account, method, calendar id)
BUILT: List[Any] = []  # the credentials each service was built with


def _when(raw: Optional[str]):
    if not raw:
        return None
    value = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=clock.get_timezone())


class _Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeEvents:
    def __init__(self, acct: FakeAccount) -> None:
        self.a = acct

    def _log(self, method: str, cal: str) -> None:
        REQUESTS.append((self.a.name, method, cal))
        if self.a.fail:
            raise HttpError("invalid_grant: Token has been expired or revoked.")

    def list(self, calendarId: str, **kw: Any) -> _Call:
        def run():
            self._log("events.list", calendarId)
            items = list(self.a.calendars.get(calendarId, {}).get("events", {}).values())
            q = kw.get("q")
            lo, hi = _when(kw.get("timeMin")), _when(kw.get("timeMax"))
            return {"items": [e for e in items if (not q or q.lower() in e["summary"].lower())
                              and (lo is None or _when(e["start"].get("dateTime")) >= lo)
                              and (hi is None or _when(e["start"].get("dateTime")) <= hi)]}
        return _Call(run)

    def get(self, calendarId: str, eventId: str) -> _Call:
        def run():
            self._log("events.get", calendarId)
            return dict(self.a.event(calendarId, eventId))
        return _Call(run)

    def insert(self, calendarId: str, body: Dict[str, Any], **kw: Any) -> _Call:
        def run():
            self._log("events.insert", calendarId)
            self.a.seq += 1
            eid = f"{self.a.name}-new{self.a.seq}"
            ev = {**body, "id": eid, "updated": f"u{self.a.seq}"}
            self.a.calendars.setdefault(calendarId, {"events": {}})["events"][eid] = ev
            return dict(ev)
        return _Call(run)

    def patch(self, calendarId: str, eventId: str, body: Dict[str, Any], **kw: Any) -> _Call:
        def run():
            self._log("events.patch", calendarId)
            ev = self.a.event(calendarId, eventId)
            # As Google's patch: an object inside is merged, None removes a key.
            new = {k: {x: y for x, y in {**ev.get(k, {}), **v}.items() if y is not None} if isinstance(v, dict) else v
                   for k, v in body.items()}
            for k in ("start", "end"):
                if {"date", "dateTime"} <= set(new.get(k) or {}):
                    raise HttpError(f"<HttpError 400 \"Invalid {k} time.\">")
            self.a.seq += 1
            ev.update(new, updated=f"u{self.a.seq}")
            return dict(ev)
        return _Call(run)

    def delete(self, calendarId: str, eventId: str) -> _Call:
        def run():
            self._log("events.delete", calendarId)
            self.a.event(calendarId, eventId)
            del self.a.calendars[calendarId]["events"][eventId]
            return {}
        return _Call(run)


class FakeCalendarList:
    def __init__(self, acct: FakeAccount) -> None:
        self.a = acct

    def list(self) -> _Call:
        def run():
            REQUESTS.append((self.a.name, "calendarList.list", ""))
            if self.a.fail:
                raise HttpError("invalid_grant")
            return {"items": [{"id": cid, "summary": c["summary"], "description": c.get("description"),
                               **({"primary": True} if c.get("primary") else {})} for cid, c in self.a.calendars.items()]}
        return _Call(run)


class FakeService:
    def __init__(self, acct: FakeAccount) -> None:
        self.a = acct

    def events(self) -> FakeEvents:
        return FakeEvents(self.a)

    def calendarList(self) -> FakeCalendarList:
        return FakeCalendarList(self.a)


def fake_build(name: str, version: str, credentials: Any = None, **kw: Any) -> FakeService:
    assert (name, version) == ("calendar", "v3")
    BUILT.append(credentials)
    if ACCOUNTS[credentials.refresh_token].fail:
        raise HttpError("invalid_grant: Token has been expired or revoked.")
    if credentials.client_id != "server-client-id" or credentials.client_secret != "server-client-secret":
        raise AssertionError("not the server's OAuth client")
    return FakeService(ACCOUNTS[credentials.refresh_token])


cal_client.build = fake_build


def requests() -> List[Tuple[str, str, str]]:
    out = list(REQUESTS)
    REQUESTS.clear()
    return out


def accounts_hit() -> set:
    return {r[0] for r in requests()}


ADMIN = users.first_admin()
assert ADMIN is not None
BOB = users.create("Bob Levi", "member")
CARL = users.create("Carl Cohen", "member")
BOB_TOKEN, _ = users.issue_token(BOB.id, "test")
CARL_TOKEN, _ = users.issue_token(CARL.id, "test")
AUTH = {ADMIN.id: {"Authorization": f"Bearer {os.environ['API_TOKEN']}"},
        BOB.id: {"Authorization": f"Bearer {BOB_TOKEN}"},
        CARL.id: {"Authorization": f"Bearer {CARL_TOKEN}"}}
NOT_CONNECTED = {"error": "not_connected", "addon": "calendar"}


# --- 1. No env import: the old names and tables -----------------------------------------------------

def test_import() -> None:
    cal = store.require(ADMIN, "calendar")
    check("connection: the operator's refresh token, calendar and selection",
          dict(cal.credentials) == {"refresh_token": "robin-refresh"}
          and dict(cal.settings) == {"calendar_id": "robin-cal", "selected_calendars": ROBIN_SELECTION},
          dict(cal.settings))
    with get_db_connection() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        memory = conn.execute("SELECT 1 FROM memories WHERE key = 'selected_calendars'").fetchone()
    check("the import tables are gone (core m0003) and the memory too",
          not {"connection_imports", "connection_import_settings"} & tables and memory is None)

    root = testenv.SERVER
    old_names = ("GOOGLE_REFRESH_TOKEN", "GOOGLE_CALENDAR_ID")
    readers = []
    memory_readers = []
    for path in list((root / "core").rglob("*.py")) + [p for p in (root / "addons").rglob("*.py") if "tests" not in p.parts] + [root / "main.py"]:
        text = path.read_text(encoding="utf-8")
        readers += [f"{path.relative_to(root)}: {n}" for n in old_names if re.search(rf'["\']{n}["\']', text)]
        if path.parent.name != "migrations" and re.search(r"key\s*=\s*'selected_calendars'", text):
            memory_readers.append(str(path.relative_to(root)))
    check("old env names: read by nothing", not readers, readers)
    check("the selected_calendars memory: read by nothing", not memory_readers, memory_readers)


# --- 2. Tools ---------------------------------------------------------------------------------------

async def run_tool(user, name: str, **args: Any) -> Tuple[str, List[str]]:
    with users.acting_as(user), undo.collect() as ids:
        out = await registry.execute(user, name, args)
    return str(out), [i["id"] for i in ids]


async def undo_as(user, undo_id: str) -> None:
    with users.acting_as(user):
        await undo.run(undo_id)


async def test_tools() -> None:
    store.connect(BOB, "calendar", credentials={"refresh_token": "bob-refresh"})
    requests()
    out_a, _ = await run_tool(ADMIN, "list_calendars")
    hit_a = accounts_hit()
    out_b, _ = await run_tool(BOB, "list_calendars")
    hit_b = accounts_hit()
    check("list_calendars: each user's own calendars and selection",
          "Robin work" in out_a and "Bob" not in out_a and "- Robin other (not selected) · ID: robin-other" in out_a
          and "- Robin work · ID: robin-work · searched by default\n" in out_a
          and "- Robin · ID: robin-cal · primary, searched by default, new events go here" in out_a
          and "Bob family" in out_b and "Robin" not in out_b
          and "- Bob · ID: primary · primary, searched by default, new events go here" in out_b
          and out_b.endswith("- Bob family · ID: bob-family"),
          (out_a, out_b))
    check("list_calendars: only the user's own account was asked", hit_a == {"robin"} and hit_b == {"bob"}, (hit_a, hit_b))

    out_a, _ = await run_tool(ADMIN, "search_calendar")
    hit_a = requests()
    out_b, _ = await run_tool(BOB, "search_calendar")
    hit_b = requests()
    check("search_calendar: the admin's selected calendars only (not the unselected one, nothing of Bob's)",
          "Robin standup" in out_a and "Robin review" in out_a and "Robin hidden" not in out_a and "Bob" not in out_a, out_a)
    check("search_calendar: Bob's default calendar (no selection), nothing of Robin's",
          "Bob dentist" in out_b and "Bob dinner" not in out_b and "Robin" not in out_b, out_b)
    check("search_calendar: requests went to each user's own account",
          {r[0] for r in hit_a} == {"robin"} and {(r[1], r[2]) for r in hit_a if r[1] == "events.list"}
          == {("events.list", "robin-cal"), ("events.list", "robin-work")}
          and {r[0] for r in hit_b} == {"bob"}, (hit_a, hit_b))

    out, ids = await run_tool(BOB, "add_event", summary="Bob gym", start_time="2030-01-02T10:00:00",
                              end_time="2030-01-02T11:00:00")
    hit = requests()
    new_id = re.search(r"ID: (\S+?)\.$", out).group(1) if "ID:" in out else ""
    check("add_event: Bob's event in Bob's default calendar, with an undo",
          new_id in ACCOUNTS["bob-refresh"].calendars["primary"]["events"] and len(ids) == 1
          and hit == [("bob", "events.insert", "primary")], (out, hit))
    with users.acting_as(ADMIN):
        try:
            await undo.run(ids[0])
            refused = False
        except KeyError:
            refused = True
    check("undo: the admin cannot undo Bob's add_event", refused and new_id in ACCOUNTS["bob-refresh"].calendars["primary"]["events"])
    with users.acting_as(BOB):
        await undo.run(ids[0])
    hit = requests()
    check("undo: Bob's undo deletes it from Bob's calendar only",
          new_id not in ACCOUNTS["bob-refresh"].calendars["primary"]["events"] and {r[0] for r in hit} == {"bob"}, hit)

    out, ids = await run_tool(ADMIN, "add_event", summary="Robin lunch", start_time="2030-01-02T12:00:00",
                              end_time="2030-01-02T13:00:00")
    robin_new = re.search(r"ID: (\S+?)\.$", out).group(1)
    check("add_event: the admin's goes to the calendar of his setting (robin-cal), as before",
          robin_new in ACCOUNTS["robin-refresh"].calendars["robin-cal"]["events"] and requests() == [("robin", "events.insert", "robin-cal")])
    out, upd = await run_tool(ADMIN, "update_event", event_id=robin_new, summary="Robin long lunch")
    check("update_event: changed in the admin's calendar, with an undo",
          ACCOUNTS["robin-refresh"].calendars["robin-cal"]["events"][robin_new]["summary"] == "Robin long lunch" and len(upd) == 1)
    # The default calendar changes later: undo still targets the calendar the event was written to.
    store.update(ADMIN, "calendar", settings={"calendar_id": "robin-work"})
    requests()
    await undo_as(ADMIN, upd[0])
    hit = requests()
    check("undo: the change is reversed in the calendar it happened in",
          ACCOUNTS["robin-refresh"].calendars["robin-cal"]["events"][robin_new]["summary"] == "Robin lunch"
          and hit and all(r[:1] == ("robin",) and r[2] == "robin-cal" for r in hit), hit)
    store.update(ADMIN, "calendar", settings={"calendar_id": "robin-cal"})
    out, ids = await run_tool(ADMIN, "add_event", summary="Robin tea", start_time="2030-01-03T12:00:00",
                              end_time="2030-01-03T13:00:00")
    tea = re.search(r"ID: (\S+?)\.$", out).group(1)
    store.update(ADMIN, "calendar", settings={"calendar_id": "robin-work"})
    requests()
    await undo_as(ADMIN, ids[0])
    hit = requests()
    check("undo: the add is reversed in the calendar it happened in",
          tea not in ACCOUNTS["robin-refresh"].calendars["robin-cal"]["events"]
          and hit and all(r[:1] == ("robin",) and r[2] == "robin-cal" for r in hit), hit)
    store.update(ADMIN, "calendar", settings={"calendar_id": "robin-cal"})
    del ACCOUNTS["robin-refresh"].calendars["robin-cal"]["events"][robin_new]

    out, _ = await run_tool(BOB, "delete_event", event_id="r1")
    check("delete_event: Bob cannot reach the admin's event id (not found in his calendar)",
          out.startswith("Error") and "r1" in ACCOUNTS["robin-refresh"].calendars["robin-cal"]["events"]
          and {r[0] for r in requests()} == {"bob"}, out)

    names = {s["function"]["name"] for s in registry.tool_schemas(CARL)}
    check("Carl: no calendar tools offered", not names & {"list_calendars", "search_calendar", "add_event",
                                                           "update_event", "delete_event"}, names)
    try:
        await run_tool(CARL, "search_calendar")
        refused = False
    except registry.ToolNotAvailable:
        refused = True
    check("Carl: a calendar tool call is refused like an unknown tool, Google not asked", refused and not requests())
    await test_tool_inputs()


async def test_changes() -> None:
    """What a tap on a matter does (changes.py): the whole range or nothing, and one change with its Undo."""
    def hook(name: str) -> Any:
        return registry.provider(name, BOB).func

    acct = ACCOUNTS["bob-refresh"]
    day = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
    in_family = acct.calendars["bob-family"]["events"]
    in_family["b9"] = _ev("b9", "Clinic", SOON, attendees=[{"self": True, "responseStatus": "declined"}, {"email": "gal@example.com"}],
                          transparency="transparent", location="Main street")
    found = {e["id"]: e for e in await hook("calendar_range")(BOB, day, day + datetime.timedelta(days=1))}
    check("calendar_range: every calendar, with what a comparison needs", {"b1", "b2", "b9"} <= set(found)
          and (found["b9"]["declined"], found["b9"]["free"], found["b9"]["editable"], found["b9"]["words"]) == (True, True, False, "Main street\n")
          and (found["b1"]["declined"], found["b1"]["editable"], found["b1"]["shown"], found["b2"]["shown"]) == (False, True, True, False), found)
    acct.fail = True
    try:
        await hook("calendar_range")(BOB, day, day + datetime.timedelta(days=1))
        failed = False
    except Exception:
        failed = True
    acct.fail = False
    check("calendar_range: a calendar that cannot be read is an error, not a shorter list", failed)
    with users.acting_as(BOB):
        done = await hook("calendar_add")(BOB, "Appointment at Noga Clinic", "2027-01-04T10:00")
        event = acct.calendars["primary"]["events"][done.event_id]
        check("calendar_add: added, with the id of its Undo", event["summary"] == "Appointment at Noga Clinic" and done.undo_id, done)
        ref = {"id": done.event_id, "calendar_id": "primary", "title": event["summary"]}
        await hook("calendar_move")(BOB, ref, "2027-01-05T12:00")
        check("calendar_move: moved, its length kept", (event["start"]["dateTime"][:16], event["end"]["dateTime"][:16])
              == ("2027-01-05T12:00", "2027-01-05T13:00"), event)

        def delete(self: Any, calendarId: str, eventId: str) -> _Call:      # Google keeps a deleted event as cancelled
            return _Call(lambda: self.a.event(calendarId, eventId).update(status="cancelled"))

        with patch.object(FakeEvents, "delete", delete):
            gone = await hook("calendar_remove")(BOB, ref)
        check("calendar_remove: removed", event["status"] == "cancelled")
        await undo.run(gone.undo_id)
        check("calendar_remove: Undo brings the same event back", event["status"] == "confirmed")
        acct.fail = True
        try:
            await hook("calendar_move")(BOB, ref, "2027-01-06T12:00")
            said = ""
        except ValueError as e:
            said = str(e)
        acct.fail = False
        check("a change that fails says so in plain words", said.startswith("The calendar could not be changed"), said)
    del acct.calendars["primary"]["events"][done.event_id], in_family["b9"]
    check("a user without a calendar has none of it", registry.provider("calendar_range", CARL) is None)


async def test_tool_inputs() -> None:
    """Dates as the model writes them, calendars by name, a move keeps the length, long text is cut."""
    bob = ACCOUNTS["bob-refresh"].calendars
    out, _ = await run_tool(BOB, "add_event", summary="Bob day off", start_time="2030-02-01", end_time="2030-02-02")
    eid = re.search(r"ID: (\S+?)\.$", out).group(1)
    check("add_event: an all-day end names the last day (Google's exclusive end is the day after)",
          bob["primary"]["events"][eid]["start"] == {"date": "2030-02-01"}
          and bob["primary"]["events"][eid]["end"] == {"date": "2030-02-03"} and "(all day)" in out, out)
    ev = bob["primary"]["events"][eid]
    day = {"start": dict(ev["start"]), "end": dict(ev["end"])}
    out, ids = await run_tool(BOB, "update_event", event_id=eid, start_time="2030-02-01T18:00")
    check("update_event: an all-day event is given a time", "dateTime" in ev["start"] and "date" not in ev["start"]
          and _when(ev["start"]["dateTime"]).hour == 18
          and _when(ev["end"]["dateTime"]) - _when(ev["start"]["dateTime"]) == datetime.timedelta(hours=1), (out, ev))
    await undo_as(BOB, ids[0])
    check("undo: it is all day again", {k: ev[k] for k in day} == day, ev)
    ev["start"], ev["end"] = ({"dateTime": f"2030-02-01T{h}:00:00+02:00", "timeZone": "Asia/Jerusalem"} for h in ("18", "19"))
    timed = {"start": dict(ev["start"]), "end": dict(ev["end"])}
    out, ids = await run_tool(BOB, "update_event", event_id=eid, start_time="2030-02-03")
    check("update_event: one with a time is made all day", ev["start"] == {"date": "2030-02-03"} and ev["end"] == {"date": "2030-02-04"}, (out, ev))
    await undo_as(BOB, ids[0])
    check("undo: it has its time and zone again", {k: ev[k] for k in timed} == timed, ev)
    out, _ = await run_tool(BOB, "update_event", event_id=eid, start_time="2030-02-01T20:00")
    check("update_event: a new time keeps the event's zone", ev["start"]["timeZone"] == "Asia/Jerusalem", ev)
    del bob["primary"]["events"][eid]  # the fake's search reads timed events only
    out, _ = await run_tool(BOB, "add_event", summary="Bob call", start_time="2030-02-05T09:30",
                            calendar_id="bob family")
    eid = re.search(r"ID: (\S+?)\.$", out).group(1)
    ev = bob["bob-family"]["events"][eid]
    check("add_event: a calendar by its name; no end_time is an hour",
          _when(ev["end"]["dateTime"]) - _when(ev["start"]["dateTime"]) == datetime.timedelta(hours=1), (out, ev))
    out, _ = await run_tool(BOB, "update_event", event_id=eid, start_time="2030-02-06T14:00",
                            calendar_id="bob-family")
    check("update_event: a new start alone keeps the event's length",
          _when(ev["start"]["dateTime"]).hour == 14
          and _when(ev["end"]["dateTime"]) - _when(ev["start"]["dateTime"]) == datetime.timedelta(hours=1), (out, ev))
    out, _ = await run_tool(BOB, "update_event", event_id=eid, summary="x")
    check("update_event: an event of another calendar without calendar_id says how to find it",
          out.startswith("Error: no event") and "calendar_id" in out, out)
    requests()
    out, _ = await run_tool(BOB, "add_event", summary="x", start_time="next tuesday")
    check("add_event: a time it cannot read is an error naming the format, Google not asked",
          out.startswith("Error: start_time") and "YYYY-MM-DD" in out
          and not [r for r in requests() if r[1] == "events.insert"], out)
    out, _ = await run_tool(BOB, "search_calendar", calendar_id="Nope")
    check("search_calendar: an unknown calendar lists the real ones", out.startswith("Error: no calendar")
          and "Bob family (ID: bob-family)" in out, out)
    bob["primary"]["events"]["long"] = _ev("long", "Bob offsite", "2030-03-10T10:00:00", description="<p>" + "plan " * 400)
    bob["primary"]["events"]["other"] = _ev("other", "Bob other", "2030-03-11T10:00:00", description="plan " * 400)
    asked = []
    real_list = FakeEvents.list

    def spy(self, calendarId, **kw):
        asked.append(kw)
        return real_list(self, calendarId, **kw)
    FakeEvents.list = spy
    try:
        out, _ = await run_tool(BOB, "search_calendar", start_time="2030-03-10", end_time="2030-03-11")
    finally:
        FakeEvents.list = real_list
    check("search_calendar: dates become the bounds of whole days in the user's zone",
          asked and asked[0]["timeMin"].startswith("2030-03-10T00:00:00") and asked[0]["timeMax"].startswith("2030-03-12T00:00:00")
          and "Bob offsite" in out and "Bob other" in out, (asked, out))
    check("search_calendar: long descriptions are cut with a note, HTML left out",
          "[cut: 1,999 characters]" in out and "<p>" not in out and len(out) < 1500, out)
    for k in ("long", "other"):
        del bob["primary"]["events"][k]


# --- 3. Token cache per connection ---------------------------------------------------------------

async def test_credentials_cache() -> None:
    sigs = {(s[0], s[2]) for s in google_oauth._credentials}
    check("credentials: one cache entry per connection, each with its own refresh token",
          sigs == {(ADMIN.id, "robin-refresh"), (BOB.id, "bob-refresh")}, sigs)
    a1 = google_oauth.credentials(store.require(ADMIN, "calendar"))
    a2 = google_oauth.credentials(store.require(ADMIN, "calendar"))
    b = google_oauth.credentials(store.require(BOB, "calendar"))
    check("credentials: reused for the same connection (access token kept), never shared",
          a1 is a2 and a1 is not b and a1.refresh_token == "robin-refresh" and b.refresh_token == "bob-refresh")
    check("credentials: every service so far was built with the acting user's own token",
          {c.refresh_token for c in BUILT} == {"robin-refresh", "bob-refresh"})
    ACCOUNTS["bob-refresh-2"] = ACCOUNTS["bob-refresh"]
    store.update(BOB, "calendar", credentials={"refresh_token": "bob-refresh-2"})
    b2 = google_oauth.credentials(store.require(BOB, "calendar"))
    check("credentials: a new refresh token starts over and drops the old entry",
          b2 is not b and b2.refresh_token == "bob-refresh-2" and (BOB.id, "calendar", "bob-refresh") not in google_oauth._credentials
          and (ADMIN.id, "calendar", "robin-refresh") in google_oauth._credentials)
    store.update(BOB, "calendar", credentials={"refresh_token": "bob-refresh"})


# --- 4. HTTP ------------------------------------------------------------------------------------

def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    now_api.setup(app)
    actions_api.setup(app)
    r = app.router
    r.add_get("/api/calendar/calendars", calendar_api.get_calendar_calendars_api)
    r.add_post("/api/calendar/selections", calendar_api.save_calendar_selections_api)
    r.add_get("/api/calendar/events", calendar_api.get_calendar_events_api)
    r.add_post("/api/suggestions/{id}/accept", phone_api.accept_suggestion_api)
    return app


def event_suggestion(title: str, owner) -> str:
    sid = str(uuid.uuid4())
    payload = {"title": title, "start": "2030-01-05 10:00", "end": "2030-01-05 11:00"}
    with get_db_connection() as conn:
        conn.execute("INSERT INTO call_suggestions (id, user_id, call_id, source_type, kind, payload, status) "
                     "VALUES (?, ?, 'call_x', 'call', 'event', ?, 'pending')", (sid, owner.id, json.dumps(payload)))
        conn.commit()
    return sid


def titles(account: str) -> List[str]:
    return sorted(e["summary"] for c in ACCOUNTS[account].calendars.values() for e in c["events"].values())


async def test_http() -> None:
    async with TestClient(TestServer(build_app())) as http:
        async def get(user, path):
            r = await http.get(path, headers=AUTH[user.id])
            return r.status, await r.json()

        requests()
        status, body = await get(ADMIN, "/api/calendar/calendars")
        check("GET /api/calendar/calendars: the admin's calendars, payload as before",
              status == 200 and body == [
                  {"id": "robin-cal", "summary": "Robin", "description": None, "primary": True, "selected": True},
                  {"id": "robin-work", "summary": "Robin work", "description": None, "primary": False, "selected": True},
                  {"id": "robin-other", "summary": "Robin other (not selected)", "description": None, "primary": False,
                   "selected": False}], body)
        status, body = await get(BOB, "/api/calendar/calendars")
        check("GET /api/calendar/calendars: Bob's, nothing chosen → his primary selected",
              status == 200 and [(c["id"], c["selected"]) for c in body] == [("primary", True), ("bob-family", False)],
              body)
        check("GET /api/calendar/calendars: each from their own account",
              [r[0] for r in requests()] == ["robin", "bob"])

        r = await http.post("/api/calendar/selections", json={"calendar_ids": ["bob-family"]}, headers=AUTH[BOB.id])
        body = await r.json()
        check("POST /api/calendar/selections: saved for Bob, payload as before",
              r.status == 200 and body == {"status": "saved", "calendar_ids": ["bob-family"]}
              and store.require(BOB, "calendar").settings["selected_calendars"] == ["bob-family"]
              and store.require(ADMIN, "calendar").settings["selected_calendars"] == ROBIN_SELECTION, body)
        r = await http.post("/api/calendar/selections", json={"calendar_ids": "x"}, headers=AUTH[BOB.id])
        check("POST /api/calendar/selections: not a list → 400 as before", r.status == 400)

        status, body = await get(ADMIN, "/api/calendar/events?start_date=2026-01-01T00:00:00&end_date=2031-01-01T00:00:00")
        check("GET /api/calendar/events: the admin's selected calendars, payload fields as before",
              status == 200 and sorted(e["summary"] for e in body) == ["Robin review", "Robin standup"]
              and body[0].keys() == {"id", "calendar_id", "summary", "start", "end", "all_day", "location",
                                     "description", "attendees"}
              and {(e["id"], e["calendar_id"], e["location"]) for e in body}
              == {("r1", "robin-cal", None), ("r2", "robin-work", "Office")}, body)
        status, body = await get(BOB, "/api/calendar/events")
        check("GET /api/calendar/events: Bob's new selection (family only), nothing of Robin's",
              status == 200 and [e["summary"] for e in body] == ["Bob dinner"], body)
        requests()
        status, body = await get(BOB, "/api/calendar/events?calendars=robin-cal")
        hit = requests()
        check("GET /api/calendar/events?calendars=<the admin's id>: asked of Bob's own account, nothing of Robin's",
              status == 200 and body == [] and hit == [("bob", "events.list", "robin-cal")], (body, hit))
        status, body = await get(ADMIN, "/api/calendar/events?start_date=nope")
        check("GET /api/calendar/events: a malformed date → 500 with the error, as before",
              status == 500 and "error" in body)

        for method, path in (("GET", "/api/calendar/calendars"), ("POST", "/api/calendar/selections"),
                             ("GET", "/api/calendar/events")):
            r = await http.request(method, path, headers=AUTH[CARL.id], json={"calendar_ids": []})
            check(f"Carl: {method} {path} → 403 not_connected", r.status == 403 and await r.json() == NOT_CONNECTED)
        check("Carl: Google never asked", not requests())

        # Accepting an event suggestion (the owner's, who has phone): the acting user's calendar.
        store.connect(BOB, "phone")
        store.connect(CARL, "phone")
        sid = event_suggestion("Bob call follow-up", BOB)
        before_robin = titles("robin-refresh")
        r = await http.post(f"/api/suggestions/{sid}/accept", json={}, headers=AUTH[BOB.id])
        body = await r.json()
        check("suggestion accept: Bob's → in Bob's default calendar, nothing in Robin's",
              r.status == 200 and body.get("kind") == "event" and "Bob call follow-up" in titles("bob-refresh")
              and titles("robin-refresh") == before_robin, body)
        sid = event_suggestion("Carl thing", CARL)
        r = await http.post(f"/api/suggestions/{sid}/accept", json={}, headers=AUTH[CARL.id])
        check("suggestion accept: Carl → 403 not_connected, still pending",
              r.status == 403 and await r.json() == NOT_CONNECTED)
        sid = event_suggestion("Bob now thing", BOB)

        r = await http.post("/api/now/act", json={"id": f"sug:{sid}", "action": "accept"}, headers=AUTH[BOB.id])
        body = await r.json()
        check("Now accept: Bob's → in Bob's calendar, with an undo",
              r.status == 200 and body.get("undo_id") and "Bob now thing" in titles("bob-refresh"), body)
        r = await http.post(f"/api/undo/{body['undo_id']}", headers=AUTH[ADMIN.id])
        check("Now accept undo: another user's undo id → 404, event kept",
              r.status == 404 and "Bob now thing" in titles("bob-refresh"))
        requests()
        r = await http.post(f"/api/undo/{body['undo_id']}", headers=AUTH[BOB.id])
        check("Now accept undo: Bob's undo removes it from Bob's calendar (his account only)",
              r.status == 200 and "Bob now thing" not in titles("bob-refresh")
              and {x[0] for x in requests()} == {"bob"}, await r.json())

        # Now: today's events of the caller.
        store.update(BOB, "calendar", settings={"selected_calendars": None})
        r = await http.get("/api/now", headers=AUTH[ADMIN.id])
        p_admin = await r.json()
        r = await http.get("/api/now", headers=AUTH[BOB.id])
        p_bob = await r.json()
        r = await http.get("/api/now", headers=AUTH[CARL.id])
        p_carl = await r.json()
        check("Now: the day strip has calendar data for the admin and Bob, none for Carl",
              p_admin["day"]["calendar"] is True and p_bob["day"]["calendar"] is True
              and p_carl["day"]["calendar"] is False, (p_admin["day"]["calendar"], p_carl["day"]["calendar"]))


# --- 5. Composers -------------------------------------------------------------------------------

async def test_composers() -> None:
    requests()
    with users.acting_as(ADMIN):
        ev_admin = await now_mod.calendar_today(ADMIN, wait=2)
        name_admin = approval_text.describe("delete_event", {"event_id": "r1"})["title"]
    with users.acting_as(BOB):
        ev_bob = await now_mod.calendar_today(BOB, wait=2)
        name_bob = approval_text.describe("delete_event", {"event_id": "r1"})["title"]
    with users.acting_as(CARL):
        ev_carl = await now_mod.calendar_today(CARL, wait=2)
    check("Now events: each user's own today (the admin's selection, Bob's default), Carl none",
          sorted(e["title"] for e in ev_admin or []) == ["Robin review", "Robin standup"]
          and [e["title"] for e in ev_bob or []] == ["Bob dentist"] and ev_carl is None, (ev_admin, ev_bob))
    check("approval card: an event name only from the user's own cache",
          name_admin == "Delete the event \u2018\u2068Robin standup\u2069\u2019 from the calendar" and "Robin standup" not in name_bob, (name_admin, name_bob))
    keys = {k[0] for k in cal_today._cache}
    check("Now events cache: one entry per connection", keys == {(ADMIN.id, "robin-refresh"), (BOB.id, "bob-refresh")}, keys)

    requests()
    with users.acting_as(BOB):
        brief_bob = await briefing.gather(BOB)
    hit = requests()
    with users.acting_as(CARL):
        brief_carl = await briefing.gather(CARL)
    check("briefing: Bob's own calendar only",
          [e["title"] for e in brief_bob["events"]] == ["Bob dentist"] and brief_bob["calendar_ok"]
          and hit and all(r[0] == "bob" for r in hit), (brief_bob, hit))
    with patch.object(calendar_events, "list_events", side_effect=RuntimeError("503")), users.acting_as(BOB):
        broken = await briefing.gather(BOB)
    check("briefing: a calendar that cannot be read is said to its user; having none is not",
          broken["unread"] == {"events": "Your calendar"} and not broken["calendar_ok"] and brief_carl["unread"] == {}
          and brief_bob["unread"] == {}, broken["unread"])
    check("briefing: skipped without a calendar (no Google call)",
          not brief_carl["calendar_ok"] and brief_carl["events"] == [] and not requests())

    from addons.phone import push as phone_push
    from core import devices
    _, bob_phone = devices.create(BOB, "phone", "Bob's phone")
    phone_push.register(BOB, bob_phone, "unifiedpush", "https://push.invalid/up/bob")  # a phone reaches Bob
    with patch.object(phone_push, "send", AsyncMock()):
        with users.acting_as(BOB):
            await briefing.check_meetings(BOB)
        hit = requests()
        with users.acting_as(CARL):
            sent = await briefing.check_meetings(CARL)
        check("meeting cards: Bob's run reads only Bob's calendar; Carl's sends nothing and asks no one",
              hit and all(r[0] == "bob" for r in hit) and sent == 0 and not requests(), hit)

    # The self-check: per user.
    ACCOUNTS["bob-refresh"].fail = True
    await cal_today.refresh_now(BOB)
    await cal_today.refresh_now(ADMIN)
    ACCOUNTS["bob-refresh"].fail = False
    by = {u.id: {c["key"]: c for c in checks.compute(user=u)}["calendar"] for u in (ADMIN, BOB, CARL)}
    check("self-check: Bob's failing calendar is his, the admin's is fine, Carl not connected",
          by[ADMIN.id]["ok"] and not by[BOB.id]["ok"] and by[CARL.id]["ok"]
          and by[CARL.id]["detail"] == "not connected", by)


async def main() -> None:
    test_import()
    await test_tools()
    await test_changes()
    await test_credentials_cache()
    await test_http()
    await test_composers()


if __name__ == "__main__":
    asyncio.run(main())
    passed = sum(1 for _, ok in results if ok)
    print(f"\n{passed}/{len(results)} passed")
    raise SystemExit(0 if passed == len(results) else 1)
