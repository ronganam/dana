"""One record per errand (addons/tasks/matching.py, evidence.py; addons/phone/tracked.py): ``add_task`` for an errand already on the list adds its details to that task instead of a second one (two languages, ``separate=true`` adds anyway, an unusable answer never guesses); what happens is checked against the open tasks and decided in code (``decide``): surely done → Dana completes it (``done_by``, told once and quietly, the "Done: …" card, "Not done" reopens it exactly), probably done → a "Done? …" card ("Not yet" keeps it and that thing never asks again), about it → linked; never the task's own origin, nor something older than the task; a needs-you notification about a task moves to ``normal`` with ``triage.task`` (a person waiting stays), a new task picks up the needs-you notifications about it, completing a task (however it is completed) dismisses them and the pending suggestions about it; the user's own WhatsApp message is batched into one check.

Robin (the first admin) and Gal have tasks and phone, Maya has phone only: one user's event never
touches another's task, and without the tasks add-on the phone path does nothing. The model is a
fake that reads the prompt; every name, shop and parcel is made up.

Run: bin/test test_task_evidence
"""

import asyncio
import datetime
import json
import os
import sys
import uuid
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("task_evidence_test")

from core import clock, db, events, now as now_screen, notify as core_notify, speak_store, users, wake  # noqa: E402
from core.addons import NowContext, registry, store  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.phone import hooks as phone_hooks, tracked  # noqa: E402,F401
from addons.phone.calls import context as call_context, suggest  # noqa: E402
from addons.phone.notifications import buckets, format as notif_format, store as notification_store  # noqa: E402
from addons.tasks import evidence, hooks as tasks_hooks, links, matching, service, titles  # noqa: E402

db.migrate()
users.bootstrap()

FIXTURE = testenv.FIXTURES / "task_done_push_web.json"
results: List[bool] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
GAL = users.create("Gal")
MAYA = users.create("Maya")
for u, addons in ((ROBIN, ("tasks", "phone")), (GAL, ("tasks", "phone")), (MAYA, ("phone",))):
    for a in addons:
        if not store.is_connected(u, a):
            store.connect(u, a)


async def _plain_title(title: str) -> str:
    return title.strip()


async def _general(title: str, available: list) -> str:
    return "General"

titles.sanitize_task_title = _plain_title  # no model call for an emoji
titles.get_fitting_group_ai = _general     # nor for a list


class Model:
    """The fake background model: reads the tasks and the new things off the prompt and answers
    from a table of (words in the new thing, words in the task's title) → the three numbers."""

    def __init__(self) -> None:
        self.table: List[tuple] = []
        self.prompts: List[str] = []
        self.raw: Optional[Any] = None

    def say(self, new: str, task: str, **answers: Any) -> None:
        self.table.insert(0, (new, task, answers))

    async def complete_json(self, prompt: str, schema: Dict[str, Any], **kw: Any) -> Any:
        assert kw.get("purpose") == "task_match", kw
        self.prompts.append(prompt)
        if self.raw is not None:
            return self.raw
        lines = [json.loads(l) for l in prompt.splitlines() if l.startswith('{"')]
        tasks, items = [l for l in lines if "id" in l], [l for l in lines if "key" in l]
        out = []
        for it in items:
            hit = next(((t, a) for new, word, a in self.table for t in tasks
                        if new in it["text"] and word in t["title"]), None)
            out.append({"key": it["key"], "task": hit[0]["id"] if hit else "", "same": 0.0, "about": 0.0, "done": 0.0,
                        "why": "", **(hit[1] if hit else {})})
        return {"items": out}


MODEL = Model()
SENT: List[core_notify.Message] = []


async def awake(user, now=None):
    return SimpleNamespace(known=True, asleep=False)


async def fake_send(user, message):
    SENT.append(message)
    return {"push": True}


def task_row(task_id: str) -> Dict[str, Any]:
    with get_db_connection() as conn:
        return dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())


def evidence_rows(user, task_id: str) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM task_evidence WHERE user_id = ? AND task_id = ? "
                                              "ORDER BY rowid", (user.id, task_id))]


def open_titles(user) -> List[str]:
    with get_db_connection() as conn:
        return [r[0] for r in conn.execute("SELECT title FROM tasks WHERE user_id = ? AND status = 'needs_action' "
                                           "ORDER BY rowid", (user.id,))]


def clear(user) -> None:
    with get_db_connection() as conn:
        for table in ("tasks", "task_evidence", "notifications", "call_suggestions", "now_hidden"):
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user.id,))
        conn.commit()
    SENT.clear()
    MODEL.prompts.clear()
    MODEL.table.clear()


async def tool(user, name: str, **args: Any) -> str:
    with users.acting_as(user):
        return str(await registry.execute(user, name, args))


def thing(key: str, text: str, source: str = "Corner Shop notification", ref: str = "") -> Dict[str, Any]:
    return {"key": key, "text": text, "source": source, "at": clock.now().isoformat(timespec="seconds"),
            "ref_type": "notification" if ref else "", "ref_id": ref}


def cards_of(user) -> Dict[str, Dict[str, Any]]:
    from core import now_hidden
    ctx = NowContext(now=clock.now(), hidden=now_hidden.active(user))
    return {c.id: c.to_json() for c in tasks_hooks.done_cards(user, ctx)}


def notification(user, text: str, *, bucket: str = "needs_you", from_person: float = 0.1, app: str = "Corner Shop",
                 sender: str = "", category: str = "delivery", hours_ago: float = 0.1) -> str:
    nid = str(uuid.uuid4())
    tri = {"model": "fake", "needs_action": 0.9, "from_person": from_person, "time_sensitive": 0.2, "promotional": 0.0}
    posted = (clock.now() - datetime.timedelta(hours=hours_ago)).isoformat(timespec="seconds")
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO notifications (id, user_id, device_key, package, app_name, title, text, sender, posted_at, status, "
            "triage_status, category, priority, priority_score, bucket, triage, content_hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 'done', ?, 'important', 3, ?, ?, ?)",
            (nid, user.id, f"key-{nid[:8]}", "shop.corner.app", app, "" if sender else app, text, sender or None, posted,
             category, bucket, json.dumps(tri), nid))
        conn.commit()
    return nid


def note_row(nid: str) -> Dict[str, Any]:
    with get_db_connection() as conn:
        r = dict(conn.execute("SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone())
    r["triage"] = json.loads(r["triage"] or "{}")
    return r


# --- decide() ------------------------------------------------------------------------------------

def test_decide() -> None:
    table = [((0.9, 0.95), "completed"), ((0.8, 0.9), "completed"), ((0.79, 0.95), "proposed"), ((0.9, 0.89), "proposed"),
             ((0.6, 0.6), "proposed"), ((0.1, 0.6), None), ((0.9, 0.59), "linked"), ((0.75, 0.0), "linked"), ((0.74, 0.5), None),
             ((0.0, 0.0), None)]
    got = [(args, evidence.decide(*args)) for args, _ in table]
    check("decide: done ≥ 0.9 with about ≥ 0.8 completes, done ≥ 0.6 proposes, about ≥ 0.75 links, else nothing",
          got == table, got)
    check("decide: something older than the task is never proof (linked at most)",
          evidence.decide(0.9, 0.95, before_task=True) == "linked" and evidence.decide(0.2, 0.95, before_task=True) is None)
    check("decide: what another person wrote never completes; it asks only when surely done and about the task",
          evidence.decide(0.95, 0.95, by="person") == "proposed" and evidence.decide(0.9, 0.7, by="person") == "linked"
          and evidence.decide(0.5, 0.95, by="person") is None and evidence.decide(0.95, 0.95, by="you") == "completed"
          and evidence.decide(0.95, 0.95, by="app") == "completed")
    check("the constants are the documented ones",
          (evidence.COMPLETE_DONE, evidence.COMPLETE_ABOUT, evidence.PROPOSE_DONE, evidence.LINK_ABOUT) == (0.9, 0.8, 0.6, 0.75))


# --- add_task: already on the list ---------------------------------------------------------------

async def test_add_task() -> None:
    clear(ROBIN)
    out = await tool(ROBIN, "add_task", title="Pick up the parcel", remind=False)
    first = service.find_task(ROBIN, "Pick up the parcel")[0]
    check("the first add: a task, and no model call with nothing on the list", first and not MODEL.prompts, out)
    MODEL.say("לאסוף את החבילה", "Pick up the parcel", same=0.93, about=0.95, why="the same pickup")
    out = await tool(ROBIN, "add_task", title="לאסוף את החבילה", description="Locker 12 at the Corner Shop",
                     due_date="2031-03-02")
    row = task_row(first["id"])
    check("the same errand in another language: no second task, the answer names the one on the list",
          open_titles(ROBIN) == ["Pick up the parcel"] and out.startswith("Already on the list: 'Pick up the parcel'")
          and first["id"] in out and "separate=true" in out, (out, open_titles(ROBIN)))
    check("…its description went on the task as a dated note, its due date on a task that had none",
          "Locker 12 at the Corner Shop" in (row["description"] or "") and row["due_date"] == "2031-03-02"
          and (row["triggers"] or "{}") == "{}", row)
    check("…one model call, with the open list and the new to-do as a todo, framed as others' text",
          len(MODEL.prompts) == 1 and '"kind": "todo"' in MODEL.prompts[0] and "Pick up the parcel" in MODEL.prompts[0]
          and "UNTRUSTED_TEXT" in MODEL.prompts[0])
    out = await tool(ROBIN, "add_task", title="לאסוף את החבילה", description="Locker 12 at the Corner Shop")
    check("again with nothing new: nothing is written", "nothing new to add" in out
          and task_row(first["id"])["description"] == row["description"], out)
    before = len(MODEL.prompts)
    out = await tool(ROBIN, "add_task", title="לאסוף את החבילה", separate=True, remind=False)
    check("separate=true: added without asking", out.startswith("Added task") and len(MODEL.prompts) == before
          and open_titles(ROBIN) == ["Pick up the parcel", "לאסוף את החבילה"], out)
    MODEL.say("Return the drill", "Pick up the parcel", same=0.5, about=0.2)
    out = await tool(ROBIN, "add_task", title="Return the drill to Gal", remind=False)
    check("another errand (same 0.5): added", out.startswith("Added task") and len(open_titles(ROBIN)) == 3, out)
    MODEL.raw = {"items": [{"key": "new", "task": "t1", "same": "yes", "about": 1, "done": 0, "why": ""}]}
    out = await tool(ROBIN, "add_task", title="Pick up the parcel today", remind=False)
    MODEL.raw = None
    check("an unusable answer never guesses: the task is added", out.startswith("Added task"), out)


# --- Evidence -------------------------------------------------------------------------------------

async def test_evidence() -> None:
    clear(ROBIN)
    trig = json.dumps({"time": "2031-03-02 18:00"})
    tid = service.create_task(ROBIN, title="📦 Pick up the parcel", triggers=trig)
    was = task_row(tid)
    MODEL.say("נאספה", "Pick up the parcel", about=0.95, done=0.96, why="the shop confirmed the parcel was collected")
    with patch.object(events, "emit") as emitted:
        got = await evidence.check(ROBIN, [thing("a", "Corner Shop: ההזמנה נאספה ואושרה", ref="n-done")])
    row = task_row(tid)
    check("done 0.96 / about 0.95: Dana completes the task and says why",
          got.get("a", {}).get("state") == "completed" and got["a"]["task_id"] == tid and row["status"] == "completed"
          and row["done_by"] == "dana" and row["done_why"] == "the shop confirmed the parcel was collected", (got, row))
    check("…through the normal path: tasks.task.completed is emitted once",
          [c.args[0] for c in emitted.call_args_list] == ["tasks.task.completed"], emitted.call_args_list)
    said = speak_store.listed(ROBIN, states=speak_store.STATES)
    check("…the reminder leaves the phone at once; that Dana did it is only shown, with why",
          [m.kind for m in SENT] == ["reminder_clear"]
          and [(s["kind"], s["state"], s["title"], s["why"]) for s in said]
          == [("tasks.marked_done", "quiet", "Done: 📦 Pick up the parcel",
               "the shop confirmed the parcel was collected · Corner Shop notification")], (SENT, said))
    earlier = [e for e in (await now_screen.build(ROBIN))["line"]["earlier"]["entries"] if e["title"].endswith("📦 Pick up the parcel")]
    check("…once on the day's line, with Not done", [(e["kind"], (e.get("act") or {}).get("label")) for e in earlier] == [("done", "Not done")],
          earlier)
    check("…the next briefing may say it while it is so", await tasks_hooks.still_marked_done(ROBIN, "", said[0]["data"]))
    public = service.public_task(ROBIN, row)
    check("…the payload carries done_by / done_why (and an open task neither)",
          public["done_by"] == "dana" and public["done_why"] and "done_by" not in service.public_task(ROBIN, was))
    card = cards_of(ROBIN).get(f"taskauto:{tid}")
    check("…and Now shows 'Done: …' with Not done / OK",
          card and card["title"] == "Done: 📦 Pick up the parcel" and card["kind"] == "reminder"
          and card["why"] == "the shop confirmed the parcel was collected · Corner Shop notification · Dana marked it done"
          and card["primary"] == {"action": "undo", "label": "Not done"}
          and card["secondary"] == [{"action": "dismiss", "label": "OK"}], card)
    with users.acting_as(ROBIN):
        res = await tasks_hooks.act_on_auto_done(ROBIN, tid, "undo", {}, clock.now())
    row = task_row(tid)
    check("Not done: open again exactly as it was (status, triggers, last change), done_by cleared",
          res["ok"] and row["status"] == "needs_action" and row["triggers"] == trig and row["done_by"] == ""
          and row["done_why"] == "" and row["updated_at"] == was["updated_at"]
          and [r["state"] for r in evidence_rows(ROBIN, tid)] == ["undone"] and not cards_of(ROBIN), row)
    check("…and no briefing says it was done", not await tasks_hooks.still_marked_done(ROBIN, "", said[0]["data"]))
    got = await evidence.check(ROBIN, [thing("a", "Corner Shop: ההזמנה נאספה ואושרה", ref="n-done")])
    check("…and that thing is not used for it again", got == {} and task_row(tid)["status"] == "needs_action", got)

    MODEL.say("on its way out", "Pick up the parcel", about=0.9, done=0.7, why="the locker was opened")
    got = await evidence.check(ROBIN, [thing("b", "Corner Shop: locker 12 on its way out", ref="n-maybe")])
    card = cards_of(ROBIN).get(f"taskdone:{tid}")
    check("done 0.7: a 'Done? …' card asks, the task stays open",
          got["b"]["state"] == "proposed" and task_row(tid)["status"] == "needs_action" and card
          and card["title"] == "Done? 📦 Pick up the parcel" and card["why"] == "Looks done: the locker was opened · Corner Shop notification"
          and card["primary"] == {"action": "done", "label": "Done"}
          and card["secondary"] == [{"action": "dismiss", "label": "Not yet"}], (got, card))
    asked = [m for m in SENT if m.about == evidence.QUESTION]
    on_watch = asked[0].data["wrist"] if asked else {}
    check("…and it is asked at once, on the watch as a card: Done, Not yet, or say something else",
          len(asked) == 1 and asked[0].lane == "need" and asked[0].card == f"taskdone:{tid}" and on_watch["title"] == "📦 Pick up the parcel"
          and on_watch["options"][0]["act"] == {"id": f"taskdone:{tid}", "action": "done"}
          and on_watch["no"]["act"]["action"] == "dismiss" and on_watch["talk"] == {"kind": "task", "id": tid}, asked)
    shown = json.loads(json.dumps({k: v for k, v in asked[0].data.items() if k != "say"}).replace(tid, "t1"))
    shown["wrist"]["until"] = "2026-12-30T11:00:00+02:00"
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(shown, ensure_ascii=False, indent=1) + "\n")
    check("fixture: tests/fixtures/task_done_push_web.json is this push (WRITE_WEB_FIXTURE=1 rewrites it)",
          FIXTURE.exists() and json.loads(FIXTURE.read_text()) == shown, shown)
    check("…while it waits for an answer it still holds", await tasks_hooks.still_asks_done(ROBIN, "", {"task_id": tid}))
    with users.acting_as(ROBIN):
        res = await tasks_hooks.act_on_proposal(ROBIN, tid, "dismiss", {}, clock.now())
    check("…answered, it no longer does", not await tasks_hooks.still_asks_done(ROBIN, "", {"task_id": tid}))
    check("Not yet: the task and its reminder stay, the card goes",
          res["ok"] and task_row(tid)["status"] == "needs_action" and task_row(tid)["triggers"] == trig
          and not cards_of(ROBIN) and evidence_rows(ROBIN, tid)[-1]["state"] == "not_yet", res)
    got = await evidence.check(ROBIN, [thing("b", "Corner Shop: locker 12 on its way out", ref="n-maybe")])
    check("…and the same thing never proposes it again", got == {} and not cards_of(ROBIN), got)
    SENT.clear()
    await evidence.check(ROBIN, [thing("c", "Corner Shop: locker 12 on its way out (2)", ref="n-maybe-2")])
    await evidence.check(ROBIN, [thing("d", "Corner Shop: locker 12 on its way out (3)", ref="n-maybe-3")])
    check("another sign asks again after a Not yet, a third one does not ask on top of it", len([m for m in SENT if m.about == evidence.QUESTION]) == 1, SENT)
    states = {r["ref_id"]: r["state"] for r in evidence_rows(ROBIN, tid)}
    check("one open proposal per task: a newer one replaces it",
          states["n-maybe-2"] == "linked" and states["n-maybe-3"] == "proposed" and len(cards_of(ROBIN)) == 1, states)
    SENT.clear()
    with users.acting_as(ROBIN):
        res = await tasks_hooks.act_on_proposal(ROBIN, tid, "done", {}, clock.now())
    row = task_row(tid)
    check("Done on the card: the user's own completion (no done_by), the reminder cleared, with an Undo",
          res["ok"] and res.get("undo_id") and row["status"] == "completed" and row["done_by"] == ""
          and [m.kind for m in SENT] == ["reminder_clear"] and not cards_of(ROBIN), (res, row))

    origin = "n-origin"
    t2 = service.create_task(ROBIN, title="Pay the plumber", task_links=[("notification", origin, "origin")])
    MODEL.say("plumber", "Pay the plumber", about=0.95, done=0.97, why="paid")
    got = await evidence.check(ROBIN, [thing("o", "Bank: you paid the plumber", ref=origin)])
    check("the task's own origin is never proof: nothing happens",
          got == {} and task_row(t2)["status"] == "needs_action" and not evidence_rows(ROBIN, t2), got)
    old = thing("p", "Bank: you paid the plumber last week", ref="n-old")
    old["at"] = (clock.now() - datetime.timedelta(days=2)).isoformat(timespec="seconds")
    got = await evidence.check(ROBIN, [old])
    check("what happened before the task was added is linked, never proof",
          got["p"]["state"] == "linked" and task_row(t2)["status"] == "needs_action", got)
    MODEL.say("invoice", "Pay the plumber", about=0.8, done=0.1, why="the plumber's invoice")
    got = await evidence.check(ROBIN, [thing("q", "Plumber: the invoice is attached", ref="n-invoice"),
                                       thing("r", "Weather: rain tomorrow", ref="n-rain")])
    check("about 0.8: linked to the task (task_links role about); something about nothing gets no row",
          set(got) == {"q"} and got["q"]["state"] == "linked" and links.is_linked(t2, "notification", "n-invoice")
          and len(MODEL.prompts[-1].split('"kind": "event"')) == 3, got)


# --- The phone: tracked on a reminder ---------------------------------------------------------------

async def test_tracked() -> None:
    clear(ROBIN)
    tid = service.create_task(ROBIN, title="Pick up the parcel")
    MODEL.say("ממתינה", "Pick up the parcel", about=0.9, done=0.05, why="the parcel waiting at the shop")
    n1 = notification(ROBIN, "ההזמנה שלך ממתינה בנקודת האיסוף")
    n2 = notification(ROBIN, "החבילה ממתינה, תגיע היום?", from_person=0.9, app="WhatsApp", sender="Gal")
    n3 = notification(ROBIN, "ההזמנה ממתינה: 20% off today", category="promotion")
    tracked_n = await tracked.after_triage(ROBIN, [n1, n2, n3])
    r1, r2, r3 = note_row(n1), note_row(n2), note_row(n3)
    check("a needs-you notification about an open task moves to normal with triage.task",
          tracked_n == 1 and r1["bucket"] == "normal" and r1["priority"] == "normal"
          and r1["triage"]["task"] == {"id": tid, "title": "Pick up the parcel", "state": "linked", "from_bucket": "needs_you"},
          r1)
    check("…what another person wrote in a chat and a promotion are never asked about (the person stays in Needs you)",
          r2["bucket"] == "needs_you" and "task" not in r2["triage"] and "task" not in r3["triage"]
          and len(MODEL.prompts) == 1 and "20% off" not in MODEL.prompts[0] and "תגיע היום" not in MODEL.prompts[0], (r2, r3))
    api = notification_store.get_notification(ROBIN, n1)
    check("…the API row carries the task, and its why says where it is",
          api["task"] == {"id": tid, "title": "Pick up the parcel", "state": "linked"} and api["bucket"] == "normal"
          and "task" not in notification_store.get_notification(ROBIN, n3)
          and notif_format.notification_why(dict(r1, triage=json.dumps(r1["triage"])), None) == "On your reminders: Pick up the parcel",
          api)
    buckets.reapply_rule(ROBIN, "shop.corner.app", "", "important")
    check("…and a rule change does not put it back", note_row(n1)["bucket"] == "normal")

    with get_db_connection() as conn:
        suggest.add_suggestions(conn, ROBIN, "call-1", [
            {"kind": "task_update", "payload": {"title": "The parcel is at locker 12", "task_id": tid}},
            {"kind": "task", "payload": {"title": "Collect the order", "points_at": {"type": "task", "id": tid}}},
            {"kind": "task", "payload": {"title": "Book the vet for Pepper"}}])
        conn.commit()
    with users.acting_as(ROBIN), patch.object(events, "emit", wraps=events.emit) as emitted:
        service.save_task(ROBIN, tid, {"status": "completed"})  # what PUT /api/tasks/{id} does
    await events.drain()
    check("completing a task by any path emits tasks.task.completed",
          [c.args[0] for c in emitted.call_args_list] == ["tasks.task.completed"], emitted.call_args_list)
    r1, r2 = note_row(n1), note_row(n2)
    check("…the notifications tracked on it are dismissed as the Inbox dismisses (restorable, the shade is cleared)",
          r1["status"] == "dismissed" and r2["status"] == "active" and r1["removed_reason"] == "dana"
          and note_row(n3)["status"] == "active", (r1["status"], r2["status"]))
    with get_db_connection() as conn:
        sugg = {json.loads(r["payload"])["title"]: (r["status"], r["result_ref"]) for r in conn.execute(
            "SELECT payload, status, result_ref FROM call_suggestions WHERE user_id = ?", (ROBIN.id,))}
    check("…and the pending suggestions about it go to the dismissed list (known:done:<task id>), others stay",
          sugg["The parcel is at locker 12"] == ("dismissed", f"known:done:{tid}")
          and sugg["Collect the order"] == ("dismissed", f"known:done:{tid}")
          and sugg["Book the vet for Pepper"][0] == "pending", sugg)
    check("…which is not the user's own decision in the prompts' feedback",
          not any("locker 12" in line or "Collect the order" in line
                  for line in call_context.suggestion_feedback(ROBIN)))

    clear(ROBIN)
    n4 = notification(ROBIN, "Your booking at the garage is confirmed for Sunday")
    MODEL.say("garage", "Take the car to the garage", about=0.9, done=0.1, why="the garage booking")
    with users.acting_as(ROBIN):
        t2 = service.create_task(ROBIN, title="Take the car to the garage")
    await events.drain()
    r4 = note_row(n4)
    check("a new task takes the needs-you notifications about it (asked about that task alone)",
          r4["bucket"] == "normal" and r4["triage"]["task"]["id"] == t2 and MODEL.prompts
          and MODEL.prompts[-1].count('{"id": "t') == 1, r4)
    MODEL.say("collected", "Take the car to the garage", about=0.95, done=0.97, why="the garage says the car was collected")
    n5 = notification(ROBIN, "Garage: your car was collected, thank you", hours_ago=0)
    await tracked.after_triage(ROBIN, [n5])
    await events.drain()
    check("a notification that shows the task done closes it and goes with it, and so does the one tracked before",
          task_row(t2)["done_by"] == "dana" and note_row(n5)["status"] == "dismissed"
          and note_row(n5)["triage"]["task"]["state"] == "completed" and note_row(n4)["status"] == "dismissed",
          (task_row(t2), note_row(n5)))


# --- The add-on's own sources, isolation ---------------------------------------------------------------

async def test_sources_and_users() -> None:
    clear(ROBIN)
    clear(GAL)
    tid = service.create_task(ROBIN, title="Send Gal the lease")
    gal_task = service.create_task(GAL, title="Water the plants")
    MODEL.say("the lease", "Send Gal the lease", about=0.95, done=0.95, why="Robin sent the lease")
    own = {"message_id": "m1", "chat": "Gal", "chat_kind": "person", "from_me": True, "text": "Here is the lease, signed"}
    events.emit("whatsapp.message.received", ROBIN, **own)
    events.emit("whatsapp.message.received", ROBIN, **{**own, "message_id": "m2", "from_me": False})
    events.emit("whatsapp.message.received", ROBIN, **{**own, "message_id": "m3", "chat_kind": "group"})
    events.emit("money.transaction.added", ROBIN, transaction_id="tx1", amount=-120.0, direction="out",
                counterparty="Corner Shop")
    await events.drain()
    before = len(MODEL.prompts)
    got = await evidence.flush(ROBIN)
    prompt = MODEL.prompts[-1]
    check("the user's own message to one person and a new payment wait and make one model call",
          len(MODEL.prompts) == before + 1 and "You wrote to Gal: Here is the lease, signed" in prompt
          and "at Corner Shop" in prompt and prompt.count('"kind": "event"') == 2, prompt[-900:])
    check("…the message shows the task done: Dana completes it, linked to the message",
          got.get("whatsapp:m1", {}).get("state") == "completed" and task_row(tid)["done_by"] == "dana"
          and links.is_linked(tid, "whatsapp", "m1"), got)
    with users.acting_as(ROBIN):
        res = await tasks_hooks.act_on_auto_done(ROBIN, tid, "dismiss", {}, clock.now())
    check("OK on the 'Done: …' card hides it, the task stays done",
          res["ok"] and f"taskauto:{tid}" not in cards_of(ROBIN) and task_row(tid)["status"] == "completed", res)

    clear(ROBIN)
    mine = service.create_task(ROBIN, title="Pick up the parcel")
    MODEL.say("parcel", "Pick up the parcel", about=0.95, done=0.97, why="collected")
    got = await evidence.check(GAL, [thing("g", "Corner Shop: your parcel was collected", ref="n-gal")])
    check("Gal's event is compared with Gal's tasks only and never touches Robin's",
          got == {} and "Pick up the parcel" not in MODEL.prompts[-1] and "Water the plants" in MODEL.prompts[-1]
          and task_row(mine)["status"] == "needs_action" and task_row(gal_task)["status"] == "needs_action"
          and not evidence_rows(ROBIN, mine), got)
    got = await evidence.check(GAL, [thing("g", "Corner Shop: your parcel was collected", ref="n-gal")], only_task=mine)
    check("…not even when asked about Robin's task by its id", got == {} and task_row(mine)["status"] == "needs_action", got)
    with users.acting_as(GAL):
        try:
            await tasks_hooks.act_on_proposal(GAL, mine, "done", {}, clock.now())
            refused = False
        except Exception as e:
            refused = getattr(e, "status", 0) == 404
    check("…and Gal cannot act on a card of Robin's task (404)", refused and task_row(mine)["status"] == "needs_action")

    before = len(MODEL.prompts)
    nm = notification(MAYA, "Corner Shop: your parcel was collected")
    n = await tracked.after_triage(MAYA, [nm])
    check("without the tasks add-on the phone path does nothing (no provider, no model call)",
          n == 0 and registry.provider("task_evidence", MAYA) is None and len(MODEL.prompts) == before
          and note_row(nm)["bucket"] == "needs_you" and "task" not in note_row(nm)["triage"])
    check("the provider is the tasks add-on's for a user who has it",
          registry.provider("task_evidence", ROBIN) is not None and registry.provider("task_evidence", ROBIN).addon == "tasks")


async def test_promises() -> None:
    """"I'll write to Avi" said on a call with Gal is kept by a message to Avi, also one written before the call was understood."""
    clear(ROBIN)
    from addons.phone import loops
    call = {"id": "call-p", "contact": "Gal Example", "phone_number": "0500000301", "when": clock.now() - datetime.timedelta(minutes=30)}
    loops.from_call(ROBIN, call, {"action_items": [{"text": "Write to Tamar about the desk", "owner": "me", "kind": "reply", "confidence": 0.9}]}, 0.6)
    promise = evidence.promises(ROBIN)[0]
    MODEL.say("The desk is yours", "Write to Tamar", about=0.95, done=0.95, why="wrote to Tamar")
    wrote = {**thing("whatsapp:1", "You wrote to +972 50-000-0777: The desk is yours", "your WhatsApp message"), "by": evidence.YOU}
    check("promise: what the user writes is compared, with no task open", evidence.offer(ROBIN, wrote))
    evidence._pending.pop(ROBIN.id, None)
    await evidence.recheck_promises(ROBIN, call["when"])
    check("promise: kept by a message to somebody else than the call's", evidence.promises(ROBIN) == [], evidence.promises(ROBIN))


async def main() -> None:
    test_decide()
    with patch.object(matching.llm, "complete_json", MODEL.complete_json), patch.object(core_notify, "send", fake_send), patch.object(wake, "presence", awake):
        await test_add_task()
        await test_evidence()
        await test_tracked()
        await test_sources_and_users()
        await test_promises()
        await events.drain()


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
