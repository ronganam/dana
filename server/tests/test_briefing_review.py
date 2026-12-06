"""The briefing's editions and the weekly review's sections (docs/people.md), per user.

Robin has the phone (a paired phone: a device a channel reaches) and tasks;
Gal has the phone add-on and tasks but only a browser signed in; Maya has
tasks only. No model is configured, so both are their plain versions; the
phone's pushes are captured at ``core.notify``.

Checks: who gets one composed on their own (``notify.has_device_channel``,
``briefing.reachable``: Robin, not Gal or Maya); since yesterday (a section's
line said yesterday drops, a changed number stays, a section with only old
lines is named unchanged and its data left out of the prompt; the plain
version says only what changed); the evening edition (its setting, GET / PUT
``/api/briefing/settings`` per user, made once the time has come for reachable
users only, speaking for tomorrow, delivered as a notification, read with
``?edition=evening``); the weekly review (the tasks section capped at its
``max_items`` with the rest counted, every item with its actions, snooze for
two weeks keeps it out of the next review, a new review supersedes the
pending one of an earlier week, the schedule skips a user with nothing to
decide and one it cannot reach).

Run: bin/test test_briefing_review
"""

import asyncio
import datetime
import json
import os
import sys
import uuid
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("briefing_review_test")
os.environ["API_TOKEN"] = "briefing-review-test-env-token"  # a test value: the first admin's token
os.environ["TIMEZONE"] = "Asia/Jerusalem"
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import briefing, briefing_api, clock, devices, notify, weekly_review  # noqa: E402
from addons.phone import push as phone_push  # noqa: E402
from core.addons import store  # noqa: E402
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
weekly_review.notify = fake_telegram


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
    check("the weekly review reaches Robin only", weekly_review.reachable(ROBIN) and not weekly_review.reachable(GAL)
          and not weekly_review.reachable(MAYA))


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


# --- 4. The weekly review -----------------------------------------------------------------------

async def test_review() -> None:
    ids = [add_overdue(ROBIN, f"Overdue chore {i}", days=2 + i) for i in range(18)]
    c = weekly_review.candidates(ROBIN)
    tasks = next((s for s in c["sections"] if s["key"] == "tasks"), None)
    shown = [i for i in c["items"] if i["section"] == "tasks"]
    check("review: the tasks section capped at its max_items, the rest counted, its title",
          tasks is not None and tasks["title"] == "Tasks" and len(shown) == 15 and tasks["count"] == 15
          and tasks["more"] == 4, tasks)
    first = await weekly_review.generate(ROBIN, week="2026-W40")
    check("review: every item carries its actions, snooze and keep last", first["items"] and all(
        i["actions"][-2:] == ["snooze", "keep"] and "reschedule" in i["actions"] for i in first["items"]),
        first["items"][:1])
    check("review: the sections are stored with it", first["sections"] == c["sections"], first["sections"])
    second = await weekly_review.generate(ROBIN, week="2026-W41")
    check("review: a new review supersedes the pending one of an earlier week",
          weekly_review.get_review(ROBIN, first["id"])["status"] == "superseded"
          and weekly_review.latest(ROBIN)["id"] == second["id"])
    snoozed_ref = second["items"][0]["ref"]
    res = await weekly_review.apply(ROBIN, second["id"], [{"ref": snoozed_ref, "action": "snooze", "enabled": True}] + [
        {"ref": i["ref"], "action": "keep"} for i in second["items"][1:]])
    check("review: snooze applied", res["applied"] == 1 and res["items"][0]["action"] == "snooze"
          and res["items"][0]["result"] == f"Snoozed until {(TODAY + datetime.timedelta(days=14)).isoformat()}", res)
    stored = weekly_review.get_review(ROBIN, second["id"])
    check("review: the applied review carries its result (what the finished page lists)",
          stored["status"] == "applied" and stored["result"] == res, stored["result"])
    later = weekly_review.candidates(ROBIN)
    check("review: a snoozed item stays out of the next review", snoozed_ref not in {i["ref"] for i in later["items"]})
    after = weekly_review.candidates(ROBIN, NOW + datetime.timedelta(days=15))
    check("review: back once the snooze is over", snoozed_ref in {i["ref"] for i in after["items"]})
    check("review: Gal's candidates know nothing of Robin's tasks",
          not {i["ref"] for i in weekly_review.candidates(GAL)["items"]} & set(ids))
    check("review: nothing to decide is not worth making",
          not weekly_review.worth_making(weekly_review.candidates(MAYA)))


async def test_schedule() -> None:
    with get_db_connection() as conn:
        conn.execute("DELETE FROM weekly_reviews")
        conn.commit()
    add_overdue(GAL, "Gal's overdue chore")
    due = NOW
    real_due = weekly_review.is_due
    weekly_review.is_due = lambda now: True  # type: ignore[assignment]
    try:
        made = await weekly_review.schedule_once(due)
    finally:
        weekly_review.is_due = real_due  # type: ignore[assignment]
    check("schedule: Robin's review made; Gal's skipped (not reachable), Maya's (nothing in it)",
          made.get(ROBIN.id) is True and GAL.id not in made and not made.get(MAYA.id), made)


async def main() -> None:
    test_reachable()
    test_since_yesterday()
    await test_gather_twice()
    async with TestClient(TestServer(build_app())) as client:
        await test_evening(client)
    await test_review()
    await test_schedule()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {failed}" if failed else ""))
sys.exit(1 if failed else 0)
