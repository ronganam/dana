"""The briefing's facts and the weekly review's sections (docs/people.md), per user.

Robin has the phone (a paired phone: a device a channel reaches) and tasks;
Gal has the phone add-on and tasks but only a browser signed in; Maya has
tasks only. No model is configured, so both are their plain versions; the
phone's pushes are captured at ``core.notify``.

Checks: who gets one composed on their own (``notify.has_device_channel``,
``briefing.reachable``: Robin, not Gal or Maya); what could not be read, said once per outage; the facts (a line
given yesterday drops, what is dated soon is said at 3 days and the day before, a point of the model naming no fact is
dropped, at most three); what Dana suggests, attached when read and a line each in the push; the weekly review (the tasks section capped at its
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
from unittest.mock import patch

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

from core import briefing, briefing_api, clock, devices, notify, undo, weekly_review  # noqa: E402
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


async def test_review_undo() -> None:
    gone, moved = add_overdue(ROBIN, "Delete me"), add_overdue(ROBIN, "Move me")
    r = await weekly_review.generate(ROBIN)
    due = (TODAY + datetime.timedelta(days=3)).isoformat()
    with users.acting_as(ROBIN):
        res = await weekly_review.apply(ROBIN, r["id"], [{"ref": i["ref"], "enabled": False} for i in r["items"]
                                                         if i["ref"] not in (gone, moved)] + [
            {"ref": gone, "action": "delete", "enabled": True},
            {"ref": moved, "action": "reschedule", "due_date": due, "enabled": True}])
        ids = {x["ref"]: x.get("undo_id") for x in res["items"]}
        check("review: a deletion and a new date answer with their undo, the stored result without", all(
            ids.get(x) for x in (gone, moved)) and not any(
                "undo_id" in x for x in weekly_review.get_review(ROBIN, r["id"])["result"]["items"]), res)
        for x in (gone, moved):
            await undo.run(ids[x])
    back = {t["id"]: t["due_date"] for t in (service.writable_task(ROBIN, x) for x in (gone, moved))}
    check("review: undone, both tasks are as they were", back[gone] and back[moved] and back[moved] != due, back)
    c = {**weekly_review.candidates(ROBIN), "items": [{"ref": "x", "type": "task", "title": "X", "why": "stale"}]}
    m = weekly_review.merge_proposals(c, {"items": [{"ref": "x", "action": "delete"}]}, TODAY)
    check("review: a proposed deletion is never ticked for the user", m[0]["action"] == "delete" and not m[0]["enabled"], m)
    check("review: what an addon asks about first is not ticked either",
          weekly_review.asks_first("saving", "target") and not weekly_review.asks_first("saving", "dismiss")
          and not weekly_review.asks_first("task", "reschedule"))
    with get_db_connection() as conn:  # the next tests count their own
        conn.execute("DELETE FROM weekly_reviews")
        conn.execute("DELETE FROM tasks WHERE id IN (?, ?)", (gone, moved))
        conn.commit()


# --- 3. The weekly review -----------------------------------------------------------------------

async def test_review() -> None:
    ids = [add_overdue(ROBIN, f"Overdue chore {i}", days=2 + i) for i in range(18)]
    c = weekly_review.candidates(ROBIN)
    tasks = next((s for s in c["sections"] if s["key"] == "tasks"), None)
    shown = [i for i in c["items"] if i["section"] == "tasks"]
    check("review: the tasks section capped at its max_items, the rest counted, its title",
          tasks is not None and tasks["title"] == "Tasks" and len(shown) == 15 and tasks["count"] == 15
          and tasks["more"] == 3, tasks)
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


def _past_review(user: Any, days_ago: int, status: str, items: List[Dict[str, Any]], acted: List[str] = (),
                 week: str = "") -> str:
    rid = str(uuid.uuid4())
    at = (NOW - datetime.timedelta(days=days_ago)).isoformat(timespec="seconds")
    result = {"applied": len(acted), "failed": 0, "items": [{"ref": r, "action": "reschedule", "ok": True} for r in acted]}
    with get_db_connection() as conn:
        conn.execute("INSERT INTO weekly_reviews (id, user_id, week, status, headline, data, result, created_at) "
                     "VALUES (?, ?, ?, ?, 'x', ?, ?, ?)",
                     (rid, user.id, week or f"2026-W{30 + days_ago}", status, json.dumps({"items": items}),
                      json.dumps(result) if status == "applied" else None, at))
        conn.commit()
    return rid


def _set_task(tid: str, **cols: Any) -> None:
    with get_db_connection() as conn:
        conn.execute(f"UPDATE tasks SET {', '.join(k + ' = ?' for k in cols)} WHERE id = ?", (*cols.values(), tid))
        conn.commit()


async def test_passed_over_and_worn_out() -> None:
    with get_db_connection() as conn:
        conn.execute("DELETE FROM weekly_reviews WHERE user_id = ?", (MAYA.id,))
        conn.commit()
    a, b = add_overdue(MAYA, "Return the library books"), add_overdue(MAYA, "Renew the parking permit")
    now_items = {i["ref"]: i for i in weekly_review.candidates(MAYA)["items"]}
    _past_review(MAYA, 14, "superseded", [now_items[a], now_items[b]])     # never answered
    _past_review(MAYA, 7, "applied", [now_items[a], now_items[b]], acted=[b])  # a left unticked
    c = weekly_review.candidates(MAYA)
    tasks = next(s for s in c["sections"] if s["key"] == "tasks")
    check("passed over in the last 2 reviews (never answered, then unticked) and unchanged → left out, and listed",
          a not in {i["ref"] for i in c["items"]} and b in {i["ref"] for i in c["items"]}
          and [i["ref"] for i in c["left_out"]] == [a] and tasks["left_out"] == 1, (c["left_out"], tasks))
    review = await weekly_review.generate(MAYA, week="2026-W50")
    check("…the review payload lists what it left out", [i["ref"] for i in review["left_out"]] == [a], review["left_out"])
    with get_db_connection() as conn:
        conn.execute("UPDATE weekly_reviews SET status = 'superseded', created_at = ? WHERE id = ?",
                     ((NOW - datetime.timedelta(days=4)).isoformat(timespec="seconds"), review["id"]))
        conn.commit()
    check("…and keeps leaving it out while it stays as it was (left out counts as passed over)",
          a not in {i["ref"] for i in weekly_review.candidates(MAYA)["items"]})
    _set_task(a, due_date=(TODAY - datetime.timedelta(days=1)).isoformat(), updated_at="2031-01-01 00:00:00")
    check("…back once it changed (a new date)", a in {i["ref"] for i in weekly_review.candidates(MAYA)["items"]})

    worn = add_overdue(MAYA, "Sort out the photo albums")
    _set_task(worn, snooze_count=6)
    old = add_overdue(MAYA, "Plan the garden shed")
    _set_task(old, updated_at=(NOW - datetime.timedelta(days=70)).astimezone(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S"), due_date=None)
    items = {i["ref"]: i for i in weekly_review.candidates(MAYA)["items"]}
    check("worn out (snoozed ≥ 5 times, untouched > 60 days): offered drop / someday / break down, not a date",
          items[worn]["why"] == items[old]["why"] == "worn_out"
          and items[worn]["allowed"] == ["delete", "someday", "break_down"], items.get(worn))
    c = weekly_review.candidates(MAYA)
    check("…the prompt explains worn-out items only when there are some",
          "is worn out" in weekly_review.review_prompt(c, None, TODAY, MAYA)
          and "is worn out" not in weekly_review.review_prompt({**c, "items": [i for i in c["items"] if i["why"] != "worn_out"]},
                                                               None, TODAY, MAYA))
    review = await weekly_review.generate(MAYA, week="2026-W51")
    mine = {i["ref"]: i for i in review["items"]}
    check("…its actions are those three (then snooze, keep); with no model the proposal is someday",
          mine[worn]["actions"] == ["delete", "someday", "break_down", "snooze", "keep"]
          and mine[worn]["action"] == "someday" and mine[worn]["enabled"], mine[worn])
    res = await weekly_review.apply(MAYA, review["id"], [
        {"ref": worn, "action": "someday", "enabled": True}, {"ref": old, "action": "break_down", "enabled": True},
        {"ref": b, "action": "reschedule", "enabled": True}] + [
        {"ref": r, "action": "keep"} for r in mine if r not in (worn, old, b)])
    from addons.tasks import service as task_service
    parked, broken = task_service.get_task(MAYA, worn), task_service.get_task(MAYA, old)
    someday = task_groups.find_group(MAYA, "Someday")
    with get_db_connection() as conn:
        step = conn.execute("SELECT title, due_date FROM tasks WHERE user_id = ? AND description LIKE ?",
                            (MAYA.id, "A first step of: Plan the garden shed%")).fetchone()
    check("someday: no date, no reminder, on the Someday list (made for it)",
          someday and parked["group_id"] == someday["id"] and not parked["due_date"] and parked["snooze_count"] == 0, parked)
    check("break down: its first step is a task of its own, due on the week's first day; the task keeps no date",
          step is not None and step["due_date"] and not broken["due_date"], (step and dict(step), res))

    # An unanswered review does not linger once a week passes with nothing to make.
    with get_db_connection() as conn:
        conn.execute("DELETE FROM tasks WHERE user_id = ?", (MAYA.id,))
        conn.execute("DELETE FROM weekly_reviews WHERE user_id = ?", (MAYA.id,))
        conn.commit()
    stale = _past_review(MAYA, 7, "pending", [], week="2026-W60")
    made = await weekly_review._scheduled_for(MAYA, NOW, "2026-W61")
    check("unanswered: the next week with nothing to make supersedes last week's pending review",
          made is False and weekly_review.get_review(MAYA, stale)["status"] == "superseded"
          and weekly_review.latest(MAYA) is None)


async def main() -> None:
    test_reachable()
    test_facts()
    await test_model()
    await test_mornings()
    async with TestClient(TestServer(build_app())) as client:
        await test_points_and_live(client)
    await test_review_undo()
    await test_review()
    await test_schedule()
    await test_passed_over_and_worn_out()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {failed}" if failed else ""))
sys.exit(1 if failed else 0)
