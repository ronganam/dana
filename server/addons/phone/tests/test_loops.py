"""Open loops (addons/phone/loops.py): questions unanswered after 2 h, missed calls and what the other side of a call owes become loops; the user's reply, a call or a later message clear them (or propose "done?"); the API, the Now section, the briefing, the tick (nudge once, expiry); suggestions with a moment, expiring into the dismissed list, the richer call and missed-call events; isolation (two users with phone, one without).

Ann has phone + people, Bob has phone, Carl has neither. The judge and the
extraction model are fakes. Every name and number is made up.

Run: bin/test test_loops  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/loops_web.json)
"""

import asyncio
import datetime
import json
import os
import sys
import time
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("loops_test")

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import clock, db, events, notify as core_notify, now as now_mod, now_hidden, signal_history, speak, speak_store, undo, users, wake  # noqa: E402
from core.addons import BriefingContext, NowContext, registry, store  # noqa: E402
from core.addons.hooks import Hook  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.people import merge, store as people_store  # noqa: E402
from addons.phone import api as phone_api, event_types, hooks as phone_hooks, loops, loops_api, loops_hooks, now_cards as phone_cards, parties  # noqa: E402,F401
from addons.phone.calls import actions as suggestion_actions, context as call_context, suggest  # noqa: E402
from addons.phone.notifications import ingest, judges, processing  # noqa: E402

db.migrate()
users.bootstrap()

results: List[bool] = []
FIXTURE = os.path.join(testenv.FIXTURES, "loops_web.json")


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ANN = users.create("Ann")
BOB = users.create("Bob")
CARL = users.create("Carl")
TOKENS = {u.id: users.issue_token(u.id, "test")[0] for u in (ANN, BOB, CARL)}


def auth(user) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[user.id]}"}


BASE = {"category": {"choice": "personal_message"}, "priority": {"score": 2.0},
        "needs_action": {"noul": 0.1}, "from_person": {"noul": 0.95}, "time_sensitive": {"noul": 0.2},
        "urgent_request": {"noul": 0.05}, "promotional": {"noul": 0.02}, "owner_wrote_it": {"noul": 0.02},
        "addressed_to_owner": {"noul": 0.9}, "tracked_elsewhere": {"noul": 0.05},
        "record_only": {"noul": 0.05}}
QUESTION = {**BASE, "priority": {"score": 3.0}, "needs_action": {"noul": 0.95}}
OWN = {**BASE, "owner_wrote_it": {"noul": 0.95}, "from_person": {"noul": 0.9}}
MISSED = {**BASE, "category": {"choice": "other"}, "priority": {"score": 3.0}, "needs_action": {"noul": 0.8},
          "from_person": {"noul": 0.4}}


class FakeJudge:
    name, batch_size = "fake", 10

    def model(self) -> str:
        return "fake-judge"

    async def judge(self, who, notes):
        out = {}
        for n in notes:
            text = n.get("text") or ""
            out[n["id"]] = (MISSED if n.get("android_category") == "missed_call" else OWN if text.startswith("Me:")
                            else QUESTION if "?" in text else BASE)
        return out


EMITTED: List[tuple] = []


async def tap(name: str, user, data: Dict[str, Any]) -> None:
    if name.startswith(("phone.loop.", "phone.call.")):
        EMITTED.append((name, user.id, data))


async def settle() -> None:
    for _ in range(3):
        await events.drain()
        await asyncio.sleep(0.02)
        while processing._tasks:
            await asyncio.gather(*list(processing._tasks), return_exceptions=True)


def ms(dt: datetime.datetime) -> int:
    return int(dt.timestamp() * 1000)


async def notify(user, *, title: str, text: str, sender: str = "", package: str = "com.whatsapp",
                 app: str = "WhatsApp", hours_ago: float = 0, category: str = "", group: bool = False) -> str:
    posted = clock.now() - datetime.timedelta(hours=hours_ago)
    item = {"key": f"0|{package}|{title}|{text[:10]}|{time.time()}", "package": package, "app_name": app,
            "title": title, "text": text, "sender": sender, "posted_at": ms(posted), "is_group": group}
    if category:
        item["category"] = category
    out = ingest.ingest(user, [item])
    processing.schedule(user, out["ids"])
    await settle()
    return out["ids"][0]


def later(hours: float) -> datetime.datetime:
    return clock.now() + datetime.timedelta(hours=hours)


def rows(user) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM phone_loops WHERE user_id = ? ORDER BY created_at",
                                              (user.id,)).fetchall()]


# --- Sources and counter-events ---------------------------------------------------------------

async def test_question() -> None:
    await notify(ANN, title="Gal Example", sender="Gal Example", text="Can you send me the contract?")
    got = rows(ANN)
    check("question: one waiting_on_me loop, from the chat",
          len(got) == 1 and got[0]["direction"] == "waiting_on_me" and got[0]["source"] == "notification"
          and got[0]["title"] == "Reply to Gal Example", got)
    check("nothing shows before 2 hours", loops.list_loops(ANN) == [] and loops.counts(ANN)["waiting_on_me"] == 0)
    shown = loops.list_loops(ANN, now=later(2.1))
    check("after 2 hours it shows", [l["title"] for l in shown] == ["Reply to Gal Example"], shown)
    await notify(ANN, title="Gal Example", sender="Gal Example", text="And can you call me about it?")
    check("a second question in the chat updates the same loop",
          len(rows(ANN)) == 1 and "call me about it" in rows(ANN)[0]["detail"], rows(ANN))
    check("Bob sees none of Ann's loops", loops.list_loops(BOB, now=later(3)) == [])

    await phone_hooks.whatsapp_message(ANN, {"from_me": True, "chat": "Gal Example", "chat_id": "972500000401@c.us",
                                             "chat_kind": "person", "text": "sure"})
    check("the user's reply in the chat before the loop showed: it is gone (never seen)", rows(ANN) == [], rows(ANN))


async def test_reply_after_shown() -> None:
    EMITTED.clear()
    await notify(ANN, title="Maya Example", sender="Maya Example", text="Are you coming on Friday?", hours_ago=3)
    check("an older question (3 h) shows at once", len(loops.list_loops(ANN)) == 1, rows(ANN))
    tick = await loops.tick(ANN)
    await settle()
    check("tick: phone.loop.opened once it shows",
          tick["shown"] == 1 and [e[0] for e in EMITTED] == ["phone.loop.opened"]
          and EMITTED[0][2]["person"] == "Maya Example" and EMITTED[0][2]["direction"] == "waiting_on_me", EMITTED)
    await notify(ANN, title="Maya Example", sender="Maya Example", text="Me: yes, I'll be there")
    done = loops.list_loops(ANN, "done")
    await settle()
    check("the user's own message in the chat (judged as theirs) closes it as replied",
          len(done) == 1 and done[0]["closed_by"] == "reply" and loops.list_loops(ANN) == [], done)
    check("phone.loop.closed with closed_by reply", any(e[0] == "phone.loop.closed" and e[2]["closed_by"] == "reply"
                                                         for e in EMITTED), EMITTED)
    await notify(ANN, title="Family", sender="Gal Example", text="Who can bring a cake?", group=True, hours_ago=3)
    check("a group question opens no loop", len(rows(ANN)) == 1, rows(ANN))


async def test_missed_calls() -> None:
    people_store.create_person(ANN, "Noa Example", phones=["+972500000301"])
    EMITTED.clear()
    await notify(ANN, title="Missed call", text="050-000-0301", package="com.example.dialer", app="Phone",
                 category="missed_call", hours_ago=3)
    await settle()
    missed = [e for e in EMITTED if e[0] == "phone.call.missed"]
    check("phone.call.missed with the person from the people add-on",
          len(missed) == 1 and missed[0][2]["person"] == "Noa Example" and missed[0][2]["person_id"]
          and missed[0][2]["number"] == "500000301", missed)
    loop = next(l for l in loops.list_loops(ANN) if l["source"] == "missed_call")
    check("missed call: a 'Call back' loop with the person", loop["title"] == "Call back Noa Example"
          and loop["person_id"] == missed[0][2]["person_id"] and loop["count"] == 1, loop)
    await notify(ANN, title="2 missed calls", text="050-000-0301", package="com.example.dialer", app="Phone",
                 category="missed_call", hours_ago=2.5)
    loop = loops.get_loop(ANN, loop["id"])
    check("a second missed call from them is folded in", loop["count"] == 2, loop)
    await notify(BOB, title="Missed call", text="050-000-0301", package="com.example.dialer", app="Phone",
                 category="missed_call", hours_ago=3)
    bob = loops.list_loops(BOB)
    check("Bob (no people add-on): his own loop, by number, no person", len(bob) == 1 and bob[0]["person_id"] is None
          and bob[0]["who"] == "050-000-0301", bob)
    res = loops.on_call(ANN, {"id": "call-x", "contact": "Noa Example", "phone_number": "0500000301",
                              "when": clock.now()})
    check("a call with Noa closes the missed-call loop (closed_by call)",
          res["closed"] == 1 and loops.get_loop(ANN, loop["id"])["closed_by"] == "call", res)
    check("Bob's loop is untouched by Ann's call", loops.list_loops(BOB)[0]["state"] == "open")
    def cards_of_calls() -> list:
        return [c for c in phone_cards.notification_cards(BOB, NowContext(now=clock.now(), hidden={})) if "missed call" in str(c).lower()]
    check("a missed call whose caller is known is told by its loop alone", cards_of_calls() == [], cards_of_calls())
    await notify(BOB, title="3 missed calls", text="", package="com.example.dialer", app="Phone",
                 category="missed_call", hours_ago=0.1)
    check("one that only says how many called has a card of its own", len(cards_of_calls()) == 1, cards_of_calls())


async def test_call_loops() -> None:
    call = {"id": "call-1", "contact": "Noa Example", "phone_number": "0500000301",
            "when": clock.now() - datetime.timedelta(hours=3)}
    analysis = {"action_items": [
        {"text": "Send the quote by Thursday", "owner": "them", "kind": "info", "confidence": 0.9, "evidence": "I'll send it"},
        {"text": "Book the venue together", "owner": "both", "kind": "task", "confidence": 0.8},
        {"text": "Call Noa back with the dates", "owner": "me", "kind": "reply", "confidence": 0.8},
        {"text": "Buy the paint", "owner": "me", "kind": "task", "confidence": 0.9},
        {"text": "Maybe someday", "owner": "them", "kind": "task", "confidence": 0.2},
    ]}
    made = loops.from_call(ANN, call, analysis, 0.6)
    got = {l["title"]: l["direction"] for l in loops.list_loops(ANN, state=None) if l["source"] == "call"}
    check("call: them / both items wait on them, a reply item on the user, low confidence and own tasks none",
          got == {"Send the quote by Thursday": "waiting_on_them", "Book the venue together": "waiting_on_them",
                  "Call Noa back with the dates": "waiting_on_me"} and len(made) == 3, got)
    loops.from_call(ANN, call, analysis, 0.6)
    check("a reanalysis replaces the call's open loops (no duplicates)",
          len([r for r in rows(ANN) if r["source"] == "call"]) == 3)
    items = [{**it, "due_date": None, "time_trigger": None, "location_zone": None, "car_trigger": None,
              "wake_trigger": None, "priority": "medium", "evidence": ""} for it in analysis["action_items"]]
    sugg = suggest.suggestions_from_analysis(ANN, call, {"action_items": items}, open_tasks=[])
    check("suggestions: only the user's own task, with a proposed moment",
          [s["payload"]["title"] for s in sugg] == ["Buy the paint"] and sugg[0]["payload"]["triggers"]
          and sugg[0]["payload"]["moment"] in ("habit", "due"), sugg)
    due = suggest.suggestions_from_analysis(ANN, call, {"action_items": [
        {**items[3], "due_date": (clock.now() + datetime.timedelta(days=3)).strftime("%Y-%m-%d")}]}, open_tasks=[])
    check("suggestions: a due date proposes that morning",
          due[0]["payload"]["moment"] == "due" and due[0]["payload"]["triggers"]["time"].endswith("09:00"), due)

    await notify(ANN, title="Noa Example", sender="Noa Example", text="here it is")
    them = loops.list_loops(ANN, "open", "waiting_on_them")
    check("a later message from Noa proposes 'done?' on what Ann waits for, never closes it",
          len(them) == 2 and all(l["proposal"] and l["state"] == "open" for l in them), them)
    await test_asked_done(them)
    later_call = loops.on_call(ANN, {"id": "call-2", "contact": "Noa Example", "when": clock.now()})
    check("a later call with Noa closes the reply loop, proposes nothing twice",
          later_call == {"closed": 1, "proposed": 0}, later_call)


async def test_asked_done(them: List[Dict[str, Any]]) -> None:
    """What looks done is asked at once, with a card for the watch, and once for each sign of it."""
    sent: List[core_notify.Message] = []

    async def fake_send(user, message):
        sent.append(message)
        return {"push": True}

    async def awake(user, now=None):
        return SimpleNamespace(known=True, asleep=False)

    with patch.object(core_notify, "send", fake_send), patch.object(wake, "presence", awake):
        asked, again = await loops_hooks.ask_done(ANN), await loops_hooks.ask_done(ANN)
    on_watch = {m.data["wrist"]["title"]: m.data["wrist"] for m in sent}
    first = on_watch.get(them[0]["title"]) or {}
    item = f"loop:{them[0]['id']}"
    check("asked done: each that looks done, once, as a card: Done, Not yet, or say something else",
          (asked, again, len(on_watch)) == (2, 0, 2) and first["kicker"] == "Did Noa Example do it?" and first["text"] == them[0]["proposal"]
          and [o["act"] for o in first["options"]] == [{"id": item, "action": "done"}] and first["no"]["act"] == {"id": item, "action": "keep"}
          and {m.card for m in sent} == {f"loop:{l['id']}" for l in them} and all(m.lane == "need" for m in sent), sent)
    ask = loops_hooks._ask(them[0], clock.now(), [])
    check("asked done: the same two answers wherever it is listed", [a["action"] for a in ask["acts"]] == ["done", "keep"] and ask["about"] == loops_hooks.DONE, ask)
    check("asked done: one that waited is said only while it looks done", await loops_hooks.still_looks_done(ANN, "", {"id": them[0]["id"]}))


async def test_known_chat() -> None:
    """The app calls a person something else than the user does: the chat's id says who it is, and a call with them closes it."""
    dor = people_store.create_person(ANN, "Dor Example", phones=["+972500000011"])

    async def which(user, package, device_key, chat_key):
        return "77" if chat_key == "ndid_77" else ""

    real = registry.providers

    def providers(key, user=None):
        found = {"notified_chat": which, "chat_contact": lambda user, chat_id: {"own": "Dor Example", "number": ""}}.get(key)
        return [Hook("telegram_account", "provide", found, key, (("source", "telegram"),))] if found else real(key, user)

    with patch.object(registry, "providers", providers):
        item = {"key": "0|com.example.chat|77|null|1", "package": "com.example.chat", "app_name": "Chat", "title": "Dordor", "sender": "Dordor",
                "text": "Did you water the plants?", "posted_at": ms(clock.now() - datetime.timedelta(hours=3)), "chat_key": "ndid_77"}
        processing.schedule(ANN, ingest.ingest(ANN, [item])["ids"])
        await settle()
        loop = next(l for l in loops.list_loops(ANN) if "water the plants" in (l["detail"] or ""))
        check("known chat: the loop is of the person, not of the name the app shows", loop["person_id"] == dor["id"], loop)
        loops.on_call(ANN, {"id": "call-dor", "contact": "Dor Example", "phone_number": "0500000011", "when": clock.now()})
        check("known chat: a call with them closes it", loops.get_loop(ANN, loop["id"])["closed_by"] == "call", loops.get_loop(ANN, loop["id"]))


def test_whose_loop() -> None:
    """A loop is of the person it names exactly, and follows them when they are merged or deleted."""
    def owes(who, key, chat_id="") -> str:
        return loops.open_loop(ANN, direction="waiting_on_them", source="call", source_id=key, source_key=key, who=who,
                               title="Send the file", opened_at=clock.now() - datetime.timedelta(hours=3))

    def loop_of(loop_id) -> Dict[str, Any]:
        return next(r for r in rows(ANN) if r["id"] == loop_id)

    levi = people_store.create_person(ANN, "Shir Levi", phones=["+972500000031"])
    near = parties.party(ANN, "Shira Levi")
    check("party: an unknown Shira Levi is not Shir Levi", near.person_id == "" and near.who == "Shira Levi", near)
    loop = loops.get_loop(ANN, owes(near, "near"))
    check("… nor is Shir's number offered on her loop", (loop["person_id"], loop["phone"]) == (None, None), loop)
    check("party: a first name one person has is them", parties.party(ANN, "Shir").person_id == levi["id"])
    people_store.create_person(ANN, "Shir Kaplan")
    check("party: one two people have is nobody", parties.party(ANN, "Shir").person_id == "")
    hidden, seen = (people_store.create_person(ANN, "Maya Cohen")["id"] for _ in range(2))
    people_store.update_person(ANN, hidden, {"hidden": True})
    check("party: a hidden person of the same name does not hide the visible one",
          parties.party(ANN, "Maya Cohen").person_id == seen)

    other = people_store.create_person(ANN, "Shirley L", phones=["+972500000032"])
    moved = owes(parties.party(ANN, "Shirley L"), "merged")
    merge.merge_people(ANN, levi["id"], other["id"])
    check("merge: what waited for the other is the kept person's",
          [l["id"] for l in loops.list_loops(ANN, person_id=levi["id"])] == [moved], rows(ANN))
    res = loops.on_call(ANN, {"id": "call-shir", "contact": "Shir Levi", "phone_number": "0500000031", "when": clock.now()})
    check("… and a call with them is about it", bool(loops.get_loop(ANN, moved)["proposal"]) or loops.get_loop(ANN, moved)["state"] == "done", res)
    gone = people_store.create_person(ANN, "Tal Gone", phones=["+972500000033"])
    left = owes(parties.party(ANN, "Tal Gone"), "deleted")
    people_store.delete_person(ANN, gone["id"])
    check("delete: the loop stays, of nobody", loop_of(left)["person_id"] == "", loop_of(left))
    with get_db_connection() as conn:
        conn.execute("DELETE FROM phone_loops WHERE user_id = ? AND source_key IN ('near', 'merged', 'deleted')", (ANN.id,))
        conn.commit()


async def test_actions_api(client: TestClient) -> None:
    await notify(ANN, title="Dor Example", sender="Dor Example", text="Did you see the plans?", hours_ago=3)
    with get_db_connection() as conn:  # with a prepared answer (addons/phone/drafts.py; test_drafts.py)
        conn.execute("UPDATE phone_loops SET source = 'chat', channel = 'whatsapp', chat_id = '972500000011@c.us', message_id = '3EB0', draft_for = '3EB0', "
                     "draft_at = ?, draft = ? WHERE user_id = ? AND who = 'Dor Example' AND state = 'open'",
                     (clock.now().isoformat(), json.dumps({"id": "d1", "to": "Dor Example", "missing": ["what you think of the kitchen"], "note": "Tomorrow: 17:00–18:30 Parents' evening", "options": [
                         {"label": "Yes", "text": "Yes, I looked at them last night. The kitchen"},
                         {"label": "Not yet", "text": "Not yet, I'll look tonight"}]}), ANN.id))
        conn.commit()
    r = await client.get("/api/loops", headers=auth(ANN))
    everything = await r.json()
    check("GET /api/loops: both directions by default (open)",
          {l["direction"] for l in everything["loops"]} == {"waiting_on_me", "waiting_on_them"}, everything)
    phones = {l["who"]: l["phone"] for l in everything["loops"]}
    check("GET /api/loops: the number to call back on, the WhatsApp chat's or the person's own",
          phones.get("Dor Example", "").replace("-", "").endswith("500000011")
          and phones.get("Noa Example", "").replace("-", "").endswith("500000301"), phones)
    card = loops_hooks.section_card(ANN, NowContext(now=clock.now(), hidden={}))
    now_card = card.to_json() if card else None
    r = await client.get("/api/loops?direction=waiting_on_them", headers=auth(ANN))
    body = await r.json()
    check("GET /api/loops: Ann's open loops with the counts", r.status == 200 and len(body["loops"]) == 2
          and body["counts"]["waiting_on_them"] == 2 and body["counts"]["proposals"] == 2, body)
    loop = body["loops"][0]
    r = await client.post(f"/api/loops/{loop['id']}/act", json={"action": "done"}, headers=auth(BOB))
    check("Bob acting on Ann's loop: 404", r.status == 404)
    r = await client.get("/api/loops", headers=auth(CARL))
    check("Carl (no phone): 403 not_connected", r.status == 403 and (await r.json()).get("error") == "not_connected")
    r = await client.get("/api/loops?state=bogus", headers=auth(ANN))
    check("a bad state: 400", r.status == 400)
    r = await client.post(f"/api/loops/{loop['id']}/act", json={"action": "keep"}, headers=auth(ANN))
    kept = await r.json()
    check("keep: the 'done?' is cleared, still open", kept["loop"]["proposal"] is None and kept["loop"]["state"] == "open", kept)
    r = await client.post(f"/api/loops/{loop['id']}/act", json={"action": "dismiss"}, headers=auth(ANN))
    act = await r.json()
    check("dismiss: listed under dismissed with an undo", act["loop"]["state"] == "dismissed" and act["undo_id"]
          and any(l["id"] == loop["id"] for l in loops.list_loops(ANN, "dismissed")), act)
    with users.acting_as(ANN):
        await undo.run(act["undo_id"])
    check("undo puts it back open", loops.get_loop(ANN, loop["id"])["state"] == "open")
    r = await client.post(f"/api/loops/{loop['id']}/act", json={"action": "snooze", "minutes": 30}, headers=auth(ANN))
    check("snooze: snoozed until then", (await r.json())["loop"]["state"] == "snoozed")
    await loops.tick(ANN, now=later(1))
    check("the tick brings a snoozed loop back", loops.get_loop(ANN, loop["id"])["state"] == "open")
    r = await client.post(f"/api/loops/{loop['id']}/act", json={"action": "done"}, headers=auth(ANN))
    r = await client.post(f"/api/loops/{loop['id']}/act", json={"action": "restore"}, headers=auth(ANN))
    restored = await r.json()
    check("restore: a done loop is open again", restored["loop"]["state"] == "open" and restored["loop"]["closed_by"] is None,
          restored)
    data = {"list": everything, "act": {k: v for k, v in act.items() if k != "undo_id"} | {"undo_id": "…"},
            "now_card": now_card}
    mine = loops.list_loops(ANN, "open", "waiting_on_me")
    for l in mine:
        loops.act(ANN, l["id"], "done")
    for key in ("list", "act", "now_card"):
        data[key] = json.loads(json.dumps(data[key]).replace(ANN.id, "{USER}"))
    if os.environ.get("WRITE_WEB_FIXTURE"):
        with open(FIXTURE, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    with open(FIXTURE, encoding="utf-8") as f:
        on_disk = json.load(f)

    def shape(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: shape(x) for k, x in v.items()}
        if isinstance(v, list):
            return [shape(v[0])] if v else []
        return type(v).__name__ if v is not None else None

    check("fixture: tests/fixtures/loops_web.json has the payloads' shape (WRITE_WEB_FIXTURE=1 rewrites it)",
          shape(on_disk["list"]["loops"][0]).keys() == shape(data["list"]["loops"][0]).keys()
          and on_disk["list"]["counts"].keys() == data["list"]["counts"].keys()
          and set(on_disk["now_card"]) == set(data["now_card"] or {})
          and [l["draft"] and {**l["draft"], "made_at": 0, "loop_id": 0} for l in on_disk["list"]["loops"]]
          == [l["draft"] and {**l["draft"], "made_at": 0, "loop_id": 0} for l in data["list"]["loops"]]
          and [set(o) for b in on_disk["now_card"]["blocks"] for o in b["options"]] == [set(o) for b in data["now_card"]["blocks"] for o in b["options"]]
          and on_disk["now_card"]["why"] == data["now_card"]["why"], (on_disk.get("now_card"), data["now_card"]))


async def test_now_briefing() -> None:
    now = clock.now()
    with users.acting_as(ANN):
        built = await now_mod.build(ANN)
    card = next((i for i in built["items"] if i["id"] == "loops:open"), None)
    check("Now: one Open loops section, a checks block for what Ann waits on (none waits on her now)",
          card and card["kind"] == "loops" and [b["key"] for b in card["blocks"]] == ["them"]
          and card["title"] == "Waiting on Noa Example" and card["primary"]["action"] == "done"
          and any(o["checked"] for o in card["blocks"][0]["options"]), card)
    with users.acting_as(BOB):
        bob = await now_mod.build(BOB)
    check("Now: Bob's own section, nothing of Ann's", all("Noa" not in json.dumps(i) for i in bob["items"]))
    first = card["blocks"][0]["options"][0]["value"]
    with users.acting_as(ANN):
        res = await now_mod.act(ANN, "loops:open", "done", {"them": [first]})
    check("Now: done marks the checked loops done, with one undo",
          res["ok"] and loops.get_loop(ANN, first)["state"] == "done" and res.get("undo_id"), res)
    with users.acting_as(ANN):
        await undo.run(res["undo_id"])
    check("Now: its undo reopens them", loops.get_loop(ANN, first)["state"] == "open")
    with users.acting_as(ANN):
        res = await now_mod.act(ANN, f"loop:{first}", "dismiss", {})
    check("Now: loop:<id> acts on one loop", loops.get_loop(ANN, first)["state"] == "dismissed", res)
    with users.acting_as(BOB):
        try:
            await now_mod.act(BOB, f"loop:{first}", "done", {})
            check("Now: Bob can't act on Ann's loop", False)
        except Exception as e:
            check("Now: Bob can't act on Ann's loop (404)", getattr(e, "status", 0) == 404, e)
    with users.acting_as(ANN):
        res = await now_mod.act(ANN, "loops:open", "snooze", {})
        hidden = await now_mod.build(ANN)
    check("Now: snooze hides the section", all(i["id"] != "loops:open" for i in hidden["items"]), res)
    later = clock.now() + datetime.timedelta(minutes=5)
    new = loops.open_loop(ANN, direction="waiting_on_them", source="call", source_id="late", source_key="call:late",
                          who=parties.party(ANN, "Dan"), title="Dan sends the plan", opened_at=clock.now() - datetime.timedelta(days=2),
                          deadline=later.isoformat(timespec="minutes"), show_after=datetime.timedelta(0))
    new_id = new if isinstance(new, str) else new["id"]
    ctx = NowContext(now=clock.now(), hidden=now_hidden.active(ANN))
    check("Now: hidden, and nothing new since: still hidden", loops_hooks.loops_now(ANN, ctx) == [])
    ctx = NowContext(now=later + datetime.timedelta(minutes=1), hidden=now_hidden.active(ANN))
    back = [c.to_json() for c in loops_hooks.loops_now(ANN, ctx)]
    check("Now: what became due since they hid it asks for them, what others owe them too",
          len(back) == 1 and [a["key"] for a in back[0]["asks"]] == [f"loop:{new_id}"], back)
    loops.act(ANN, new_id, "dismiss")

    sec = loops_hooks.briefing_loops(ANN, BriefingContext(now=now))
    check("briefing: nothing for a question without a deadline", sec.data == {"top": []} and not sec.points and not sec.soon, sec)
    owed = [{"id": str(n), "title": f"Send form {n}", "who": "Gal", "deadline": (now.date() + datetime.timedelta(days=n)).isoformat()} for n in (0, 2, 9)]
    with patch.object(loops, "list_loops", lambda *a, **k: owed):
        sec = loops_hooks.briefing_loops(ANN, BriefingContext(now=now))
    check("briefing: one due today is a fact, one of the coming days is told in time",
          sec.points == ["Today: Send form 0"] and [s.id for s in sec.soon] == ["2"], sec)


async def test_tick() -> None:
    nudged: List[str] = []

    async def fake_nudge(user, row):
        nudged.append(row["title"])

    nid = await notify(BOB, title="Gal Example", sender="Gal Example", text="Can you send the contract?", hours_ago=3)
    with get_db_connection() as conn:
        conn.execute("UPDATE phone_loops SET deadline = ? WHERE user_id = ? AND source_id = ?",
                     ((clock.now() + datetime.timedelta(days=2)).strftime("%Y-%m-%d"), BOB.id, nid))
        conn.commit()
    loop = next(l for l in loops.list_loops(BOB) if l["source_id"] == nid)
    due_at = loops.deadline_moment(loop["deadline"]) + datetime.timedelta(minutes=5)
    await loops.tick(BOB, now=due_at - datetime.timedelta(days=1), nudge=fake_nudge)
    check("no nudge before the deadline", nudged == [])
    await loops.tick(BOB, now=due_at, nudge=fake_nudge)
    await loops.tick(BOB, now=due_at + datetime.timedelta(hours=1), nudge=fake_nudge)
    check("one nudge at the deadline, never a second", nudged == ["Reply to Gal Example"], nudged)
    out = await loops.tick(BOB, now=due_at + datetime.timedelta(days=8), nudge=fake_nudge)
    expired = loops.list_loops(BOB, "dismissed", now=due_at + datetime.timedelta(days=8))
    check("left open past the expiry: to the dismissed list (expired), restorable",
          out["expired"] >= 1 and any(l["closed_by"] == "expired" for l in expired), (out, expired))
    after = due_at + datetime.timedelta(days=8)
    loops.act(BOB, loop["id"], "restore", now=after)
    await loops.tick(BOB, now=after + datetime.timedelta(minutes=1), nudge=fake_nudge)
    kept = loops.get_loop(BOB, loop["id"], now=after)
    await loops.tick(BOB, now=after + datetime.timedelta(days=7, minutes=1), nudge=fake_nudge)
    check("brought back after it expired: it stays another week, then goes", kept["state"] == "open"
          and loops.get_loop(BOB, loop["id"], now=after)["closed_by"] == "expired", kept)
    nid = await notify(BOB, title="Maya Example", sender="Maya Example", text="Can you lend me the drill?", hours_ago=3)
    week = next(l for l in loops.list_loops(BOB) if l["source_id"] == nid)
    loops.act(BOB, week["id"], "snooze", {"minutes": 10080})
    out = await loops.tick(BOB, now=later(7 * 24 + 0.1), nudge=fake_nudge)
    check("'Remind me in a week': it comes back", out["woke"] == 1 and loops.get_loop(BOB, week["id"])["state"] == "open", out)
    check("nid is Bob's", nid and not loops.get_loop(ANN, loop["id"]))


async def test_due_is_said() -> None:
    """A loop's deadline goes through the one place that decides (core/speak.py)."""
    sent: List[Dict[str, Any]] = []

    async def fake_send(user, message):
        sent.append({"user": user.id, "kind": message.kind, **message.data})
        return {"push": True}

    day = clock.now().replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(days=3)
    sleeping: List[bool] = [False]

    async def presence(user, now=None):
        return SimpleNamespace(known=True, asleep=sleeping[0])

    def loop(title: str, deadline: str) -> str:
        return loops.open_loop(ANN, direction="waiting_on_me", source="call", source_id="c", source_key=f"due:{title}",
                               who=loops.Party("Gal Example", "gal example"), title=title, deadline=deadline,
                               opened_at=day - datetime.timedelta(hours=5), now=day - datetime.timedelta(hours=5))

    async def tick(hhmm: str) -> None:
        t = day + datetime.timedelta(hours=int(hhmm[:2]), minutes=int(hhmm[3:]))
        with patch.object(clock, "now", lambda: t):
            await loops.tick(ANN, now=t)
            await speak.tick(ANN)

    def state(loop_id: str) -> tuple:
        r = next((r for r in speak_store.listed(ANN, states=speak_store.STATES) if r["data"]["id"] == loop_id), None)
        return (r["state"], r["moment"]) if r else ()

    date = day.date().isoformat()
    night = loop("Send Gal the key", f"{date}T01:00")
    first = loop("Send Gal the plan", date)
    with patch.object(core_notify, "send", fake_send), patch.object(wake, "presence", presence):
        sleeping[0] = True
        await tick("01:05")
        sleeping[0] = False
        await tick("09:05")
        check("due: said as it is due, opening the loops; one due in the night is only shown",
              state(first) == ("said", "now") and state(night)[0] == "quiet"
              and [(s["user"], s["title"], s["open"]) for s in sent] == [(ANN.id, "Send Gal the plan", f"/loops/{first}")], sent)
        driving, answered = loop("Send Gal the photos", f"{date}T10:00"), loop("Send Gal the list", f"{date}T10:00")
        signal_history.remember(ANN, "car", "enter", day + datetime.timedelta(hours=9, minutes=50), source="test")
        await tick("10:01")
        held = state(driving), state(answered)
        loops.act(ANN, answered, "done", now=day + datetime.timedelta(hours=10, minutes=20))
        signal_history.remember(ANN, "car", "leave", day + datetime.timedelta(hours=10, minutes=30), source="test")
        await tick("10:31")
        check("due while driving: said when the drive ends, not when it was answered meanwhile",
              held == (("held", "drive"),) * 2 and state(driving)[0] == "said" and state(answered)[0] == "dropped"
              and [s["title"] for s in sent[1:]] == ["Send Gal the photos"], (held, sent))
        with get_db_connection() as conn:
            conn.execute("INSERT INTO say_settings (user_id, per_day) VALUES (?, 2)", (ANN.id,))
            conn.commit()
        third = loop("Send Gal the bill", date)
        await tick("11:00")
        check("due with the day's messages used up: it waits for the next moment, for it has a last one",
              state(third) == ("held", "next") and len(sent) == 2, state(third))
    with get_db_connection() as conn:
        conn.execute("DELETE FROM phone_loops WHERE user_id = ? AND source_key LIKE 'due:%'", (ANN.id,))
        conn.commit()


async def test_suggestion_expiry() -> None:
    with get_db_connection() as conn:
        conn.execute("INSERT INTO call_suggestions (id, user_id, call_id, source_type, kind, payload, status, created_at) "
                     "VALUES ('old-1', ?, 'c', 'call', 'task', '{\"title\": \"Old thing\"}', 'pending', "
                     "datetime('now', '-15 days'))", (ANN.id,))
        conn.execute("INSERT INTO call_suggestions (id, user_id, call_id, source_type, kind, payload, status, created_at) "
                     "VALUES ('new-1', ?, 'c', 'call', 'task', '{\"title\": \"New thing\"}', 'pending', "
                     "datetime('now', '-1 days'))", (ANN.id,))
        conn.execute("INSERT INTO call_suggestions (id, user_id, call_id, source_type, kind, payload, status, created_at) "
                     "VALUES ('bob-old', ?, 'c', 'call', 'task', '{\"title\": \"Bob thing\"}', 'pending', "
                     "datetime('now', '-15 days'))", (BOB.id,))
        for i in range(5):
            conn.execute("INSERT INTO call_suggestions (id, user_id, call_id, source_type, kind, payload, status, "
                         "resolved_at) VALUES (?, ?, 'c', 'call', 'task', ?, 'dismissed', '2026-12-01 10:00:00')",
                         (f"bulk-{i}", ANN.id, json.dumps({"title": f"Bulk {i}"})))
        conn.commit()
    n = suggestion_actions.expire_pending(ANN, 14)
    s = {x["id"]: x for x in (suggestion_actions.phone_suggestions.get_suggestion(ANN, i) for i in ("old-1", "new-1"))}
    check("expiry: only Ann's suggestion pending 14+ days goes to the dismissed list (expired)",
          n == 1 and s["old-1"]["status"] == "dismissed" and s["old-1"]["result_ref"] == "expired"
          and s["new-1"]["status"] == "pending"
          and suggestion_actions.phone_suggestions.get_suggestion(BOB, "bob-old")["status"] == "pending", s)
    fb = call_context.suggestion_feedback(ANN)
    check("feedback: expired and bulk-dismissed suggestions are not few-shot decisions",
          not any("Old thing" in l or "Bulk" in l for l in fb), fb)
    app = web.Application()
    setup_auth(app)
    phone_api.setup(app)
    async with TestClient(TestServer(app)) as client:
        r = await client.post("/api/suggestions/old-1/restore", headers=auth(BOB))
        check("restore: Bob can't restore Ann's suggestion (404)", r.status == 404)
        r = await client.post("/api/suggestions/old-1/restore", headers=auth(ANN))
        body = await r.json()
        check("restore: Ann's expired suggestion is pending again", r.status == 200 and body["status"] == "pending", body)
        check("restore: and it stays, whatever its age", suggestion_actions.expire_pending(ANN, 14) == 0
              and suggestion_actions.phone_suggestions.get_suggestion(ANN, "old-1")["status"] == "pending")
        r = await client.post("/api/suggestions/new-1/restore", headers=auth(ANN))
        check("restore: a pending one is not 'restored' (409)", r.status == 409)


def test_call_event() -> None:
    with get_db_connection() as conn:
        conn.execute("INSERT INTO phone_calls (id, user_id, filename, caller, receiver, call_timestamp, title, summary, "
                     "labels, analysis, phone_number, project_id, status, duration_seconds) VALUES ('call-ev', ?, 'f.m4a', "
                     "'Noa Example', 'Me', ?, 'Quote', '- the quote', '[\"money\"]', ?, '0500000301', 'p1', 'ready', 60)",
                     (ANN.id, clock.now().isoformat(timespec="seconds"), json.dumps({
                         "key_facts": [{"kind": "money", "text": "the quote is ₪1,250"}],
                         "action_items": [{"text": "Send the quote", "owner": "them", "kind": "info"}]})))
        conn.commit()
        row = dict(conn.execute("SELECT * FROM phone_calls WHERE id = 'call-ev'").fetchone())
    d = event_types.call_data(ANN, row)
    check("phone.call.ended: person_id, labels, action items, amounts, project",
          d["person_id"] and d["labels"] == ["money"] and d["action_items"][0]["owner"] == "them"
          and d["amounts"] == [1250.0] and d["project_id"] == "p1", d)
    cat = {e.name for e in registry.event_types(ANN)}
    check("catalog: phone.call.missed and phone.loop.opened / closed for a user with phone",
          {"phone.call.missed", "phone.loop.opened", "phone.loop.closed"} <= cat)
    hist = event_types.loop_closed_history(ANN, clock.now() - datetime.timedelta(days=1))
    check("history: Ann's closed loops", hist and all(h[1]["state"] in ("done", "dismissed") for h in hist), hist[:2])


async def test_one_source_and_same_text() -> None:
    """Covered by WAHA, only the burst opens a question loop; the same words twice within 15 minutes are one loop."""
    asks = {"bucket": "now", "signals": {"needs_action": 0.95, "from_person": 0.95, "addressed_to_owner": 0.9,
                                         "owner_wrote_it": 0.02, "promotional": 0.02, "tracked_elsewhere": 0.05}}
    before = {r["id"] for r in rows(BOB)}

    def note(nid: str, sender: str, text: str, source: str = "phone", minutes_ago: float = 0) -> Dict[str, Any]:
        posted = clock.now() - datetime.timedelta(minutes=minutes_ago)
        return {"id": nid, "source": source, "package": "com.whatsapp", "app_name": "WhatsApp", "sender": sender,
                "title": sender, "text": text, "is_group": False, "posted_at": posted.isoformat()}

    with patch.object(loops.notif_whatsapp, "covered", lambda user: True):
        a = loops.on_notification(BOB, note("p1", "+972 50-000-0777", "Are you coming on Friday?"), asks)
        b = loops.on_notification(BOB, note("w1", "Maya Levi", "Are you coming on Friday?\n\n--- Earlier in this chat\nhi",
                                            source="whatsapp"), asks)
    new = [r for r in rows(BOB) if r["id"] not in before]
    check("covered WhatsApp: the phone's notification opens no loop, the burst opens the one",
          a is None and b and len(new) == 1 and new[0]["source"] == "chat" and new[0]["title"] == "Reply to Maya Levi", new)

    c = loops.on_notification(BOB, note("p2", "+972 50-000-0888", "Can you  bring the ladder tomorrow?", minutes_ago=3), asks)
    d = loops.on_notification(BOB, note("w2", "Tom Hadad", "can you bring the ladder tomorrow?", source="whatsapp"), asks)
    new = [r for r in rows(BOB) if r["id"] not in before and r["id"] != b]
    check("not covered: the same words from a number and from a name within 15 minutes are one loop, the name "
          "and the number kept", c and c == d and len(new) == 1 and new[0]["title"] == "Reply to Tom Hadad"
          and new[0]["who"] == "Tom Hadad" and new[0]["phone"] == "500000888", new)
    e = loops.on_notification(BOB, note("p3", "Noa Peretz", "Can you bring the ladder tomorrow?", minutes_ago=40), asks)
    check("the same words 40 minutes apart from another person are another loop", e and e != c)
    with get_db_connection() as conn:
        for loop_id in (b, c, e):
            conn.execute("DELETE FROM phone_loops WHERE id = ? AND user_id = ?", (loop_id, BOB.id))
        conn.commit()


async def main() -> None:
    store.connect(ANN, "phone")
    store.connect(ANN, "people")
    store.connect(BOB, "phone")
    for u, a in ((BOB, "people"), (CARL, "phone"), (CARL, "people")):
        if store.is_connected(u, a):
            store.disconnect(u, a)
    events.tap(tap)
    app = web.Application()
    setup_auth(app)
    loops_api.setup(app)
    try:
        with patch.object(judges, "judge", lambda: FakeJudge()):
            await test_question()
            await test_reply_after_shown()
            await test_missed_calls()
            await test_call_loops()
            await test_known_chat()
            test_whose_loop()
            async with TestClient(TestServer(app)) as client:
                await test_actions_api(client)
            await test_now_briefing()
            await test_tick()
            await test_due_is_said()
            await test_suggestion_expiry()
            test_call_event()
            await test_one_source_and_same_text()
    finally:
        events.untap(tap)


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} passed")
if not all(results):
    sys.exit(1)
