"""The briefing (docs/people.md), per user.

Robin has the phone (a paired phone: a device a channel reaches) and tasks;
Gal has the phone add-on and tasks but only a browser signed in; Maya has
tasks only. No model is configured, so it is the plain version; the
phone's pushes are captured at ``core.notify``.

Checks: who gets one composed on their own (``notify.has_device_channel``,
``briefing.reachable``: Robin, not Gal or Maya); what could not be read, said once per outage; the facts (a line
given yesterday drops, what is dated soon is said at 3 days and the day before, a point of the model naming no fact is
dropped, at most three); what Dana suggests, attached when read and a line each in the push.

Run: bin/test test_briefing
"""

import asyncio
import datetime
import os
import sys
import uuid
from typing import Any, Dict, List, Tuple
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("briefing_test")
os.environ["API_TOKEN"] = "briefing-test-env-token"  # a test value: the first admin's token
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
from core.addons import Addon, Soon, Unread, store  # noqa: E402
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


# --- 2. The facts -------------------------------------------------------------------------------

SOON = datetime.date(2026, 12, 9)


def test_facts() -> None:
    parts = {"tasks": Section({"due": [{"id": "t1", "title": "Pay rent"}]}, points=["Due today: Pay rent", "Due today: Old one"],
                              soon=[Soon("t2", "Use the voucher", "2026-12-12"), Soon("t3", "Far away", "2026-12-14")]),
             "waited": Section({"items": []}, first=["Word for word"])}
    got = briefing.facts(parts, {"tasks": ["Due today: Old one"]}, [], SOON)
    check("facts: a line given yesterday drops, what is soon enough is said with its day, a section with its own lines gives none",
          [f["text"] for f in got] == ["Due today: Pay rent", "Use the voucher, in 3 days, on Saturday"]
          and [f["about"]["id"] for f in got] == ["t1", "t2"], got)
    mark = got[1]["mark"]

    def soon(days: int, said: List[str]) -> List[str]:
        return [f["text"] for f in briefing.facts({"tasks": Section(soon=parts["tasks"].soon[:1])}, {}, said, SOON + datetime.timedelta(days=days))]

    check("facts: said at 3 days, it waits for the day before", soon(1, [mark]) == []
          and soon(2, [mark]) == ["Use the voucher, tomorrow"] and soon(3, [mark]) == [])
    check("facts: one that was not said is offered again", soon(1, []) == ["Use the voucher, in 2 days, on Saturday"])
    many = [{"text": f"Fact {n}", "about": {"section": "tasks", "id": str(n)}, "mark": f"m{n}"} for n in range(1, 6)]
    d = {"date": "2026-12-09", "weekday": "Wednesday", "calendar_ok": True, "events": [], briefing.FACTS: many, briefing.SECTIONS: parts}
    plain = briefing.plain_briefing(d)
    check("plain: the first three, remembered as said", plain["points"] == ["Fact 1", "Fact 2", "Fact 3"] and plain["marks"] == ["m1", "m2", "m3"], plain)
    prompt = briefing.briefing_prompt(d, ROBIN)
    check("prompt: the facts numbered; what is said word for word is not there", "2. Fact 2" in prompt and "Word for word" not in prompt, prompt[-900:])


async def test_model() -> None:
    offered = [{"text": t, "about": {"section": "tasks", "id": i}, "mark": m} for t, i, m in (("One", "a", ""), ("Two", "b", "k"))]
    d = {"date": "2026-12-09", "weekday": "Wednesday", "events": [], briefing.FACTS: offered, briefing.SECTIONS: {}}

    async def answer(*a: Any, **kw: Any) -> Dict[str, Any]:
        return {"headline": "Quiet day.", "points": [{"text": "- You have 5 things.", "facts": []}, {"text": "Two.", "facts": [2]},
                                                     {"text": "Nine", "facts": [9]}]}

    with patch.object(briefing.llm, "configured", lambda *_: True), patch.object(briefing.llm, "complete_json", answer):
        got = await briefing.compose(d, ROBIN)
    check("the model's: a point that names no fact is dropped, the rest know what they are about and what was said",
          got == {"headline": "Quiet day", "points": ["Two"], "about": [{"section": "tasks", "id": "b"}], "marks": ["k"], "model": True}, got)


probe = Addon("probe", title="Probe", description="A calendar, a date and an idea")
READ: Dict[str, Any] = {"unread": False, "soon": []}


@probe.briefing("events", default=[], rank=20)
def _events(user: Any, ctx: Any) -> Any:
    if READ["unread"]:
        raise Unread("Your calendar")
    return Section([], soon=READ["soon"])


@probe.provide("day_ideas")
def _ideas(user: Any, now: Any) -> Dict[str, Any]:
    return {"count": 1, "new": 1, "items": [{"id": "i1", "title": "Tell Gal Friday works", "why": "Gal asked", "steps": []}], "later": [], "reasons": []}


async def test_mornings() -> None:
    noa = users.create("Noa")
    store.connect(noa, "probe")

    async def said(days: int, unread: bool = False) -> List[str]:
        READ.update(unread=unread)
        with patch.object(clock, "now", lambda: NOW + datetime.timedelta(days=days)):
            return (await briefing.build_and_store(noa, "wake"))["points"]

    cal = "Your calendar could not be read"
    check("an ordinary morning says nothing more than its headline", await said(10) == [])
    check("what could not be read is said, also when made again the same morning", await said(11, True) == [cal] == await said(11, True))
    check("what could not be read: once per outage", await said(12, True) == [] and await said(13) == [] and await said(14, True) == [cal])
    READ["soon"] = [Soon("v", "Voucher", (NOW + datetime.timedelta(days=23)).date().isoformat())]
    check("soon: at 3 days, not at 2, the day before, not on the day", [len(await said(n)) for n in (19, 20, 21, 22, 23)] == [0, 1, 0, 1, 0])
    b = briefing.get_day(noa, (NOW + datetime.timedelta(days=22)).date().isoformat())
    check("the stored briefing keeps no ideas", b is not None and "ideas" not in b and b["about"] == [{"section": "events", "id": "v"}], b)
    with_them = await briefing.with_ideas(noa, b)
    pushed = briefing.push_payload(with_them, {"due": 2})
    check("the ideas come with it as they are, and in the push a line each",
          [i["id"] for i in with_them["ideas"]] == ["i1"] and pushed["points"][-1] == "Tell Gal Friday works"
          and pushed["ideas"] == [{"id": "i1", "title": "Tell Gal Friday works", "why": "Gal asked"}] and pushed["due"] == 2, pushed)
    READ.update(unread=False, soon=[])


async def test_points_and_live(client: Any) -> None:
    d = {"events": [{"title": "Dentist", "time": "11:00"}]}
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
          and len(body["about"]) == len(body["points"]) and body["ideas"] == []
          and "refreshed_at" not in briefing.get_today(ROBIN), (was, now))


async def main() -> None:
    test_reachable()
    test_facts()
    await test_model()
    await test_mornings()
    async with TestClient(TestServer(build_app())) as client:
        await test_points_and_live(client)


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {failed}" if failed else ""))
sys.exit(1 if failed else 0)
