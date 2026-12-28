"""The briefing's lines and its editions (docs/people.md), per user.

Robin has the phone (a paired phone: a device a channel reaches) and tasks;
Gal has the phone add-on and tasks but only a browser signed in; Maya has
tasks only. No model is configured, so it is the plain version; the
phone's pushes are captured at ``core.notify``.

Checks: who gets one composed on their own (``notify.has_device_channel``,
``briefing.reachable``: Robin, not Gal or Maya); its own lines (what could not be read,
once per outage; how many answers are ready, when it changed); since yesterday (a section's
line said yesterday drops, a changed number stays, a section with only old
lines is named unchanged and its data left out of the prompt; the plain
version says only what changed); the evening edition (its setting, GET / PUT
``/api/briefing/settings`` per user, made once the time has come for reachable
users only, speaking for tomorrow, delivered as a notification, read with
``?edition=evening``).

Run: bin/test test_briefing_editions
"""

import asyncio
import datetime
import json
import os
import sys
import uuid
from typing import Any, Dict, List, Tuple
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("briefing_editions_test")
os.environ["API_TOKEN"] = "briefing-editions-test-env-token"  # a test value: the first admin's token
os.environ["TIMEZONE"] = "Asia/Jerusalem"
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import briefing, briefing_api, clock, devices, notify  # noqa: E402
from addons.phone import push as phone_push  # noqa: E402
from addons.tasks import service  # noqa: E402
from core.addons import Addon, Unread, store  # noqa: E402
from core.addons.hooks import Section  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.tasks import groups as task_groups  # noqa: E402
from addons.tasks.groups import ensure_default_groups_for_everyone  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


ROBIN = users.create("Robin")
GAL = users.create("Gal")
MAYA = users.create("Maya")
for _u in (ROBIN, GAL):
    store.connect(_u, "phone")
for _u in (ROBIN, GAL, MAYA):
    store.connect(_u, "tasks")
ensure_default_groups_for_everyone()
phone_push.register(ROBIN, devices.create(ROBIN, "phone", "Robin's phone")[1], "unifiedpush", "https://ntfy.example.com/up-robin")
devices.create(GAL, "browser", "Gal's laptop")
TOKENS = {u.id: users.issue_token(u.id, "test")[0] for u in (ROBIN, GAL, MAYA)}

PUSHED: List[Tuple[str, str, str]] = []  # (user id, kind or tag, headline)


async def fake_send(user: Any, message: notify.Message) -> Dict[str, bool]:
    PUSHED.append((user.id, message.kind, str((message.data or {}).get("headline") or "")))
    return {"phone": True}


async def fake_push_notify(user: Any, title: str, body: str, **kw: Any) -> bool:
    PUSHED.append((user.id, kw.get("tag") or "", title))
    return True


async def fake_telegram(user: Any, text: str, **kw: Any) -> bool:
    return False


notify.send = fake_send
notify.push_notify = fake_push_notify
briefing.notify = fake_telegram


def auth(u: Any) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[u.id]}"}


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    briefing_api.setup(app)
    return app


NOW = clock.now()
TODAY = NOW.date()


def add_overdue(user: Any, title: str, days: int = 3) -> str:
    tid = str(uuid.uuid4())
    stamp = (NOW - datetime.timedelta(days=30)).astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection() as conn:
        conn.execute("INSERT INTO tasks (id, title, description, priority, status, triggers, due_date, group_id, "
                     "created_at, updated_at, snooze_count, user_id, created_by) "
                     "VALUES (?, ?, '', 'medium', 'needs_action', '{}', ?, ?, ?, ?, 0, ?, ?)",
                     (tid, title, (TODAY - datetime.timedelta(days=days)).isoformat(),
                      task_groups.default_group_id(user), stamp, stamp, user.id, user.id))
        conn.commit()
    return tid


# --- 1. Who gets one ----------------------------------------------------------------------------

def test_reachable() -> None:
    check("a phone registered for push is a device channel; a browser not subscribed to web push is not; no phone add-on is not",
          notify.has_device_channel(ROBIN) and not notify.has_device_channel(GAL)
          and not notify.has_device_channel(MAYA))
    check("briefings are composed on their own for Robin only", briefing.reachable(ROBIN)
          and not briefing.reachable(GAL) and not briefing.reachable(MAYA))
    check("Gal may still read one (a delivery channel)", briefing.available(GAL) and not briefing.available(MAYA))


# --- 2. Since yesterday -------------------------------------------------------------------------

def test_since_yesterday() -> None:
    parts = {"tasks": Section({"due": 3}, points=["3 tasks due today", "Pay rent is overdue"]),
             "inbox": Section({"needs_you": 2}, points=["2 notifications need you"]),
             "quiet": Section({}, points=[])}
    before = {"data": {"section_points": {"tasks": ["2 tasks due today", "Pay rent is overdue"],
                                          "inbox": ["2 notifications need you"]}}}
    changed, unchanged = briefing.since_yesterday(parts, before)
    check("since yesterday: a changed number stays, a line said yesterday drops, in section order",
          changed == ["3 tasks due today"], changed)
    check("since yesterday: a section with only old lines is unchanged (an empty one is not)",
          unchanged == ["inbox"], unchanged)
    check("since yesterday: with no briefing yesterday everything is new",
          briefing.since_yesterday(parts, None) == (["3 tasks due today", "Pay rent is overdue",
                                                     "2 notifications need you"], []))
    d = {"date": TODAY.isoformat(), "weekday": "Monday", "edition": "morning", "calendar_ok": True,
         "tasks": {"due": 3}, "inbox": {"needs_you": 2}, "changed": changed, "yesterday": ["Old line"],
         "section_points": {}, briefing.SECTIONS: parts, briefing.UNCHANGED: unchanged}
    plain = briefing.plain_briefing(d)
    check("plain: only what changed", plain["points"] == ["3 tasks due today"], plain)
    check("plain: nothing changed says so",
          briefing.plain_briefing({**d, "changed": []})["points"] == ["Nothing new since yesterday"])
    prompt = briefing.briefing_prompt(d, ROBIN)
    check("prompt: the unchanged section named, its data left out; the new lines lead",
          "Unchanged since yesterday's briefing (do not mention them): inbox" in prompt
          and '"needs_you"' not in prompt and '"due": 3' in prompt and "3 tasks due today" in prompt
          and "Old line" in prompt, prompt[:600])
    evening = briefing.briefing_prompt({**d, "edition": "evening", "for_date": "2026-12-06", "open_loops": 4}, ROBIN)
    check("prompt: the evening edition speaks of tomorrow and the open loops",
          "evening note for tomorrow" in evening and "open_loops" in evening, evening[:300])
    late = datetime.datetime(2026, 12, 5, 21, 30, tzinfo=NOW.tzinfo)
    check("speaks_for: the evening's sections speak for the next morning",
          briefing.speaks_for(late, "evening") == datetime.datetime(2026, 12, 6, 8, 0, tzinfo=NOW.tzinfo)
          and briefing.speaks_for(late, "morning") == late)


async def test_gather_twice() -> None:
    add_overdue(ROBIN, "File the tax form")
    first = await briefing.gather(ROBIN)
    pts = first["section_points"]
    check("gather: Robin's sections have lines to say", any(pts.values()), pts)
    with get_db_connection() as conn:
        conn.execute("INSERT INTO briefings (user_id, date, edition, headline, points, data, trigger, created_at) "
                     "VALUES (?, ?, 'morning', 'Yesterday', '[\"Old\"]', ?, 'wake', ?)",
                     (ROBIN.id, (TODAY - datetime.timedelta(days=1)).isoformat(),
                      json.dumps({"section_points": pts}), NOW.isoformat()))
        conn.commit()
    again = await briefing.gather(ROBIN)
    check("gather: the same lines as yesterday's → nothing changed, those sections unchanged",
          again["changed"] == [] and set(again[briefing.UNCHANGED]) == {k for k, v in pts.items() if v}
          and again["yesterday"] == ["Old"], (again["changed"], again[briefing.UNCHANGED]))
    b = await briefing.build_and_store(ROBIN, "wake")
    check("the stored briefing says nothing is new (plain)", b["points"] == ["Nothing new since yesterday"]
          and b["edition"] == "morning", b["points"])
    gals = await briefing.gather(GAL)
    check("Gal's yesterday is not Robin's", gals["yesterday"] == [], gals["yesterday"])


probe = Addon("probe", title="Probe", description="A calendar and answers")
READ: Dict[str, Any] = {"unread": False, "answers": None}


@probe.briefing("events", default=[], rank=20)
def _events(user: Any, ctx: Any) -> Any:
    if READ["unread"]:
        raise Unread("Your calendar")
    return Section([])


@probe.provide("ready_answers")
def _ready(user: Any) -> Any:
    return READ["answers"]


async def test_own_lines() -> None:
    noa = users.create("Noa")
    store.connect(noa, "probe")

    async def morning(days: int, unread: bool, answers: Any, edition: str = "morning") -> Dict[str, Any]:
        READ.update(unread=unread, answers=answers)
        with patch.object(clock, "now", lambda: NOW + datetime.timedelta(days=days)):
            return await briefing.build_and_store(noa, "wake", edition)

    async def said(*args: Any) -> List[str]:
        return (await morning(*args))["points"]

    nothing, cal = ["Nothing new since yesterday"], "Your calendar could not be read"
    check("own lines: an ordinary morning stays one line", await said(10, False, 0) == nothing)
    b = await morning(11, True, 2)
    check("own lines: what could not be read, and the answers that are ready, each about its section; no clear calendar",
          b["points"] == [cal, "2 answers are ready"] and [a["section"] for a in b["about"]] == ["events", "loops"]
          and "clear calendar" not in b["headline"], b)
    check("own lines: made again the same morning they stay", await said(11, True, 2) == [cal, "2 answers are ready"])
    check("own lines: said once per outage and while the number is the same, in either edition",
          await said(11, True, 2, "evening") == nothing and await said(12, True, 2) == nothing)
    check("own lines: read again, then not: said again; another number is said",
          await said(13, False, 1) == ["1 answer is ready"] and await said(14, True, 1) == [cal])
    d = await briefing.gather(noa)
    check("own lines: the model gets neither", cal not in briefing.briefing_prompt(d, noa)
          and "ready_answers" not in briefing.briefing_prompt(d, noa))
    READ.update(unread=False, answers=None)


async def test_points_and_live(client: Any) -> None:
    d = {"date": "x", "events": [{"title": "Dentist", "time": "11:00"}], "weather": {"condition": "rain"},
         "tasks": {"due": [{"id": "t1", "title": "Pay rent"}]}, "money": {"due": [{"label": "Rent"}]}}
    points, about = briefing.sourced_points(
        ["- Dentist at 11:00.", "", "Pay the rent", "Rain", "Rent is due", "A thought"],
        ["events/Dentist", "", "tasks/t1", "weather/noon", "money/Rent", "date/x"], d)
    check("points: cleaned, each naming its section and the item it is about (an unknown one named empty)",
          points == ["Dentist at 11:00", "Pay the rent", "Rain", "Rent is due", "A thought"]
          and [(a["section"], a["id"]) for a in about] == [("events", "Dentist"), ("tasks", "t1"), ("weather", ""),
                                                           ("money", "Rent"), ("", "")], (points, about))
    check("points: a model without sources still gives its points",
          briefing.sourced_points(["One"], None, d) == (["One"], [{"section": "", "id": ""}]))
    was, less = {"tasks": {"due": [{"id": "a"}, {"id": "b"}]}}, {"tasks": {"due": [{"id": "b"}]}}
    swapped = {"tasks": {"due": [{"id": "b"}, {"id": "c"}]}}
    at = {"section": "tasks", "id": "a"}
    check("points: dealt with once its item left a shorter list, not when another took its place or it is an event",
          briefing._gone(at, was, less) and not briefing._gone(at, was, swapped) and not briefing._gone(at, was, was)
          and not briefing._gone({"section": "events", "id": "Dentist"}, d, {"events": []}))
    tid = add_overdue(ROBIN, "Return the drill")
    await briefing.build_and_store(ROBIN, "manual")
    service.complete_task(ROBIN, tid)
    body = (await (await client.get("/api/briefing/today", headers=auth(ROBIN))).json())["briefing"]
    live = (await (await client.get("/api/briefing/today?live=1", headers=auth(ROBIN))).json())["briefing"]
    was = {t["id"] for t in body["data"]["tasks"]["due"]}
    now = {t["id"] for t in live["data"]["tasks"]["due"]}
    check("live=1: what was done since is gone, the words stay, nothing is stored",
          (tid in was or len(was) >= 3) and tid not in now and live["headline"] == body["headline"] and live["refreshed_at"]
          and len(body["about"]) == len(body["points"])
          and "refreshed_at" not in briefing.get_today(ROBIN), (was, now))


# --- 3. The evening edition ---------------------------------------------------------------------

async def test_evening(client: TestClient) -> None:
    check("evening: off by default", briefing.evening_time(ROBIN) == "")
    try:
        briefing.set_evening_time(ROBIN, "25:00")
        check("evening: a bad time is refused", False)
    except ValueError:
        check("evening: a bad time is refused", True)
    r = await client.put("/api/briefing/settings", json={"evening": "21:00"}, headers=auth(ROBIN))
    check("PUT /api/briefing/settings sets the time", r.status == 200 and (await r.json()) == {"evening": "21:00"})
    r = await client.put("/api/briefing/settings", json={"evening": "late"}, headers=auth(ROBIN))
    check("PUT with a bad time → 400", r.status == 400)
    r = await client.get("/api/briefing/settings", headers=auth(GAL))
    check("GET /api/briefing/settings is per user (Gal's is off)", r.status == 200 and (await r.json())["evening"] == "")
    await client.put("/api/briefing/settings", json={"evening": "21:00"}, headers=auth(GAL))
    r = await client.get("/api/briefing/settings", headers=auth(MAYA))
    check("settings: Maya gets no briefing → 403", r.status == 403)

    early = NOW.replace(hour=20, minute=0)
    check("evening: nothing before the time", await briefing.evening_once(early) == {})
    PUSHED.clear()
    late = NOW.replace(hour=21, minute=5)
    made = await briefing.evening_once(late)
    check("evening: made once the time came, for Robin (Gal set one but nothing reaches her phone)",
          made == {ROBIN.id: True}, made)
    b = briefing.get_today(ROBIN, "evening")
    check("evening: stored as its own edition, speaking for tomorrow, delivered as a notification",
          b is not None and b["edition"] == "evening"
          and b["data"]["for_date"] == (TODAY + datetime.timedelta(days=1)).isoformat()
          and b["headline"].startswith("Tomorrow") and b["delivered_at"]
          and PUSHED == [(ROBIN.id, "briefing-evening", b["headline"])], (b, PUSHED))
    check("evening: the morning's is still there", briefing.get_today(ROBIN, "morning") is not None)
    check("evening: not made twice", await briefing.evening_once(late) == {})
    r = await client.get("/api/briefing/today?edition=evening", headers=auth(ROBIN))
    body = await r.json()
    check("GET /api/briefing/today?edition=evening", r.status == 200 and (body.get("briefing") or body).get("edition")
          == "evening", body)
    r = await client.get("/api/briefing/today?edition=noon", headers=auth(ROBIN))
    check("GET with an unknown edition → 400", r.status == 400)


async def main() -> None:
    test_reachable()
    test_since_yesterday()
    await test_gather_twice()
    await test_own_lines()
    async with TestClient(TestServer(build_app())) as client:
        await test_points_and_live(client)
        await test_evening(client)


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {failed}" if failed else ""))
sys.exit(1 if failed else 0)
