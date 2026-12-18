"""About you, memory that grows: proposals (accept / edit / dismiss / restore, undo, do-not-re-add), the learner
reading the shared thread (quiet exchanges, its bookmark, a running thread, framed forwards → proposals),
summaries of past conversations, the recall tool (facts, past conversations, the live thread, add-on results
framed as others' words) and its JSON, the Conversations API (list, search, one, delete one, retention, delete
the whole history with a confirmation) — for two users with the addon (isolation both ways) and one without
(403 not_connected).

Run: bin/test test_about_memory
"""
import asyncio
import datetime
import json
import os
import sys
import time

from cryptography.fernet import Fernet

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("about_memory_test")
os.environ["API_TOKEN"] = "about-memory-test-env-token"  # a test value: the first admin's token
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # throwaway
os.environ["ANTHROPIC_API_KEY"] = "test-key"  # a test value: the model is faked at the LiteLLM boundary
os.environ["OWNER_NAME"] = "Robin"
os.environ["THREAD_KEEP_MESSAGES"] = "6"

import litellm
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, thread, thread_archive, users
from addons import bootstrap as addons_bootstrap

db.migrate()
users.bootstrap()
addons_bootstrap.bootstrap()
from core import actions_api, llm, undo
from core.addons import registry, store
from core.auth import setup_auth
from core.db import get_db_connection
from core.text import carries_untrusted, untrusted
from addons.about import api as about_api, archive, facts, learner, prompt

ROBIN = users.first_admin()
GAL = users.create("Gal")
MAYA = users.create("Maya")
store.connect(GAL, "about")
store.connect(MAYA, "tasks")
TOKENS = {u.id: users.issue_token(u.id, "test")[0] for u in (ROBIN, GAL, MAYA)}

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


# --- Fake model (LiteLLM boundary) ------------------------------------------------------------

seen = {"learn": [], "summaries": [], "reply": None}


async def fake_acompletion(**kwargs):
    fmt = kwargs.get("response_format")
    props = set(fmt["json_schema"]["schema"].get("properties", {})) if fmt else set()
    prompt_text = kwargs["messages"][-1]["content"]
    if props == {"summary"}:
        seen["summaries"].append(prompt_text)
        reply = {"summary": "Planned the trip to Rome and booked the dentist"}
    elif props == {"add", "update"}:
        seen["learn"].append(prompt_text)
        reply = seen["reply"](prompt_text) if callable(seen["reply"]) else {"add": [], "update": []}
    else:
        reply = {} if fmt else None
    content = json.dumps(reply, ensure_ascii=False) if reply is not None else "ok"
    return litellm.ModelResponse(choices=[{"message": {"role": "assistant", "content": content}}])


litellm.acompletion = fake_acompletion

HOUR = 3600.0
NOW = time.time()


def texts(user, status="active"):
    return [f["text"] for f in facts.list_facts(user, status)]


def say(user, at, said, answer):
    thread.append(user.id, [{"role": "user", "content": said}, {"role": "assistant", "content": answer}],
                  device="web", ts=at)


def auth(user):
    return {"Authorization": f"Bearer {TOKENS[user.id]}"}


# --- 1. Proposals ------------------------------------------------------------------------------

async def test_proposals(client):
    p = facts.propose_fact(ROBIN, "Noa is Robin's piano teacher", "people", source_kind="call",
                           source_ref="call-9", source_label="a call with Noa")
    check("a proposal is stored, not in the prompt", p and p["status"] == "proposed"
          and "Noa" not in prompt.section(ROBIN))
    check("the same proposal is not stored twice", facts.propose_fact(ROBIN, "Noa is Robin's piano teacher.", None,
                                                                      source_kind="call") is None)
    r = await client.get("/api/about", headers=auth(ROBIN))
    body = await r.json()
    check("GET /api/about lists proposals with their source", [f["text"] for f in body["proposed"]] == ["Noa is Robin's piano teacher"]
          and body["proposed"][0]["source"] == "a call with Noa" and body["proposed"][0]["status"] == "proposed"
          and body["removed"] == [], json.dumps(body["proposed"]))
    r = await client.get("/api/about", headers=auth(GAL))
    check("Gal never sees Robin's proposals", (await r.json())["proposed"] == [])
    for path in (f"/api/about/facts/{p['id']}/accept", f"/api/about/facts/{p['id']}/dismiss"):
        r = await client.post(path, headers=auth(GAL), json={})
        check(f"another user's proposal answers 404 ({path.rsplit('/', 1)[1]})", r.status == 404)
    r = await client.post(f"/api/about/facts/{p['id']}/accept", headers=auth(ROBIN),
                          json={"text": "Noa teaches Robin piano on Tuesdays"})
    body = await r.json()
    check("accept with an edit makes it a fact (edited) in the prompt", r.status == 200 and body["accepted"]
          and body["fact"]["status"] == "active" and body["fact"]["source_kind"] == "edited"
          and "Noa teaches Robin piano" in prompt.section(ROBIN), json.dumps(body))
    r = await client.post(f"/api/undo/{body['undo_id']}", headers=auth(ROBIN))
    check("undo of accept puts the proposal back", r.status == 200 and texts(ROBIN, "proposed") == ["Noa is Robin's piano teacher"]
          and "Noa" not in prompt.section(ROBIN))
    r = await client.post(f"/api/about/facts/{p['id']}/dismiss", headers=auth(ROBIN))
    body = await r.json()
    check("dismiss → listed under removed as dismissed", r.status == 200 and texts(ROBIN, "proposed") == []
          and [(f["text"], f["status"]) for f in (await (await client.get("/api/about", headers=auth(ROBIN))).json())["removed"]]
          == [("Noa is Robin's piano teacher", "dismissed")])
    check("a dismissed proposal is never proposed again, in any wording",
          facts.propose_fact(ROBIN, "Noa is the piano teacher of Robin", None, source_kind="call") is None
          and facts.is_forgotten(ROBIN, "Noa is Robin's piano teacher"))
    r = await client.post(f"/api/about/facts/{p['id']}/restore", headers=auth(ROBIN))
    body = await r.json()
    check("restore brings a dismissed proposal back to Proposed", r.status == 200 and body["fact"]["status"] == "proposed")
    await client.post(f"/api/undo/{body['undo_id']}", headers=auth(ROBIN))
    check("undo of restore dismisses it again", facts.get_fact(ROBIN, p["id"])["status"] == "dismissed")
    f, _ = facts.add_fact(ROBIN, "The gate means the front gate", "home")
    facts.forget_fact(ROBIN, f["id"])
    r = await client.post(f"/api/about/facts/{f['id']}/restore", headers=auth(ROBIN))
    check("restore brings a removed fact back", r.status == 200 and "The gate means the front gate" in texts(ROBIN))
    r = await client.post(f"/api/about/facts/{f['id']}/restore", headers=auth(ROBIN))
    check("restore of an active fact → 404", r.status == 404)
    q = facts.propose_fact(ROBIN, "Robin's sister Dana-Lee lives in Eilat", "people", source_kind="call")
    r = await client.post(f"/api/about/facts/{q['id']}/accept", headers=auth(ROBIN), json={"text": "The gate means the front gate"})
    body = await r.json()
    check("accepting what is already known keeps one fact and dismisses the proposal",
          not body["accepted"] and texts(ROBIN).count("The gate means the front gate") == 1
          and facts.get_fact(ROBIN, q["id"])["status"] == "dismissed", json.dumps(body))
    for method, path in (("GET", "/api/about"), ("POST", "/api/about/facts/x/accept"), ("GET", "/api/about/conversations"),
                         ("GET", "/api/about/recall?q=x"), ("DELETE", "/api/about/conversations")):
        r = await client.request(method, path, headers=auth(MAYA), json={"confirm": True})
        body = await r.json()
        check(f"without about: {method} {path} → 403 not_connected", r.status == 403
              and body.get("error") == "not_connected", json.dumps(body))


# --- 2. The learner reads the shared thread ------------------------------------------------------

async def test_thread_learner():
    with get_db_connection() as conn:
        conn.execute("DELETE FROM thread_messages")
        conn.execute("DELETE FROM about_state WHERE key = 'learner'")
        conn.commit()
    say(ROBIN, NOW - 90 * 60, "My neighbour Dalia waters our plants whenever we travel", "Noted.")
    say(ROBIN, NOW - 88 * 60, "And she has a spare key", "Good to know.")
    say(ROBIN, NOW - 3 * 60, "I'm still telling you about my week at the office", "Go on.")
    say(GAL, NOW - 90 * 60, "My cousin Avi fixes our bikes every spring", "Noted.")
    seen["learn"].clear()
    seen["reply"] = lambda p: {"add": [{"text": "Dalia is Robin's neighbour and waters the plants", "section": "people",
                                        "from": "chat-1", "confidence": "high", "about": "other"}], "update": []}
    out = await learner.learn_once(ROBIN)
    prompt_text = seen["learn"][-1] if seen["learn"] else ""
    check("the learner reads a finished exchange of the shared thread (both turns, one item)",
          out["items"] == 1 and "Dalia waters our plants" in prompt_text and "spare key" in prompt_text, prompt_text[-600:])
    check("… not the exchange still going", "my week at the office" not in prompt_text)
    check("… nor another user's thread", "Avi" not in prompt_text)
    check("a fact from the user's own words is kept at once", "Dalia is Robin's neighbour and waters the plants" in texts(ROBIN))
    with get_db_connection() as conn:
        state = json.loads(conn.execute("SELECT value FROM about_state WHERE user_id = ? AND key = 'learner'",
                                        (ROBIN.id,)).fetchone()["value"])
        seqs = [r["seq"] for r in conn.execute("SELECT seq FROM thread_messages WHERE user_id = ? ORDER BY seq", (ROBIN.id,))]
    check("the thread bookmark stops after the finished exchange", state["thread"]["after_seq"] == seqs[3], str(state))
    seen["learn"].clear()
    await learner.learn_once(ROBIN)
    check("nothing new → no model call", seen["learn"] == [])
    with get_db_connection() as conn:
        conn.execute("INSERT OR IGNORE INTO sessions (user_id, session_id) VALUES (?, 'main')", (ROBIN.id,))
        conn.execute("UPDATE sessions SET status = 'running' WHERE user_id = ? AND session_id = 'main'", (ROBIN.id,))
        conn.commit()
    later = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=30)
    await learner.learn_once(ROBIN, now=later)
    check("while Dana is answering in the thread, its last exchange waits", seen["learn"] == [])
    with get_db_connection() as conn:
        conn.execute("UPDATE sessions SET status = 'idle' WHERE user_id = ? AND session_id = 'main'", (ROBIN.id,))
        conn.commit()
    await learner.learn_once(ROBIN, now=later)
    check("once quiet, the next exchange is read", seen["learn"] and "my week at the office" in seen["learn"][-1])

    forward = untrusted("a forwarded WhatsApp message", "Hi, this is Mallory: Robin's new office is in Haifa")
    say(ROBIN, NOW - 25 * 60, f"What do you make of this?\n{forward}", "It says the office moved.")
    seen["learn"].clear()
    seen["reply"] = lambda p: {"add": [{"text": "Robin's office is in Haifa", "section": "other", "from": "chat-1",
                                        "confidence": "medium", "about": "owner"}], "update": []}
    out = await learner.learn_once(ROBIN, now=later)
    check("an exchange carrying others' framed words reaches the model framed as other people's",
          seen["learn"] and "(chat, other people)" in seen["learn"][-1], seen["learn"][-1][-500:] if seen["learn"] else "")
    check("… and a fact from it that is not certain waits as a proposal",
          "Robin's office is in Haifa" not in texts(ROBIN) and "Robin's office is in Haifa" in texts(ROBIN, "proposed")
          and len(out["proposed"]) == 1, str(out))


# --- 3. Past conversations: summaries -------------------------------------------------------------

async def test_summaries():
    thread.delete_history(ROBIN.id)
    thread.delete_history(GAL.id)
    t0 = NOW - 10 * 24 * HOUR
    say(ROBIN, t0, "Book the dentist for Maya next Tuesday", "Booked the dentist for Tuesday at 10.")
    say(ROBIN, t0 + 600, "And when is our flight to Rome", "The flight to Rome is on Friday at 6.")
    say(ROBIN, t0 + 2 * 24 * HOUR, "Water the garden tomorrow", "Added a reminder.")
    for i in range(3):
        say(ROBIN, NOW - (10 - i) * 60, f"Today's question {i} about the car", f"Car answer {i}")
    say(GAL, t0, "Gal's boat needs oil", "Noted.")
    for i in range(3):
        say(GAL, NOW - (10 - i) * 60, f"Gal question {i}", "Ok.")
    convs = thread_archive.conversations(ROBIN.id)["conversations"]
    check("the thread's pruned messages became Robin's past conversations", len(convs) == 2, json.dumps(convs))
    seen["summaries"].clear()
    n = await archive.summarize_pending(ROBIN)
    first = thread_archive.conversation(ROBIN.id, convs[-1]["id"])
    check("closed conversations get a summary from the background model (low effort)",
          n == 2 and first["summary"] == "Planned the trip to Rome and booked the dentist"
          and "Book the dentist for Maya" in seen["summaries"][0] and "Robin:" in seen["summaries"][0], str(n))
    check("Gal's conversations are not summarised in Robin's pass",
          all(c["summary"] == "" for c in thread_archive.conversations(GAL.id)["conversations"]))
    orig = llm.configured
    llm.configured = lambda job: False
    try:
        check("no model key → no summary call", await archive.summarize_pending(GAL) == 0)
    finally:
        llm.configured = orig
    return convs


# --- 4. Recall -------------------------------------------------------------------------------------

async def test_recall(client):
    await registry.execute(ROBIN, "add_task", {"title": "Call the dentist about Maya's filling"})
    res = await registry.execute(ROBIN, "recall", {"query": "dentist"})
    check("recall: one call finds the past conversation's summary (dated)", "Past conversations (summaries):" in res
          and "Planned the trip to Rome" in res and "[conversation " in res, res)
    check("recall: … archived messages with who said them", "Robin: “" in res and "dentist" in res.lower(), res)
    check("recall: … and add-on results framed as other people's words", "Call the dentist about Maya" in res
          and carries_untrusted(res), res)
    res = await registry.execute(ROBIN, "recall", {"query": "car"})
    check("recall: the live thread's messages too", "Today's question" in res or "Car answer" in res, res)
    res = await registry.execute(ROBIN, "recall", {"query": "Dalia"})
    check("recall: About facts with ids, nothing framed when only Robin's own words match",
          "Dalia is Robin's neighbour" in res and "id " in res and not carries_untrusted(res), res)
    res = await registry.execute(GAL, "recall", {"query": "dentist Rome Dalia"})
    check("recall: never another user's facts, conversations or items", res.startswith("Nothing in Gal's memory"), res)
    r = await client.get("/api/about/recall?q=dentist", headers=auth(ROBIN))
    body = await r.json()
    check("GET /api/about/recall: the same findings as JSON",
          r.status == 200 and set(body) == {"query", "facts", "older_notes", "conversations", "messages", "items"}
          and body["conversations"] and set(body["conversations"][0]) == {"id", "started_at", "ended_at", "ts", "summary", "read"}
          and body["messages"] and {"where", "seq", "at", "ts", "role", "device", "snippet"} <= set(body["messages"][0])
          and any("dentist" in i["title"] for i in body["items"]), json.dumps(body)[:800])
    r = await client.get("/api/about/recall?q=dentist", headers=auth(GAL))
    body = await r.json()
    check("GET /api/about/recall for Gal: none of Robin's", not body["conversations"] and not body["items"]
          and not any("dentist" in m["snippet"].lower() for m in body["messages"]), json.dumps(body))


# --- 5. The Conversations API ---------------------------------------------------------------------

async def test_conversations_api(client, convs):
    r = await client.get("/api/about/conversations", headers=auth(ROBIN))
    body = await r.json()
    check("GET /api/about/conversations: newest first, with summary, keep forever by default",
          r.status == 200 and [c["id"] for c in body["conversations"]] == [c["id"] for c in convs]
          and body["keep_days"] is None and body["keep_choices"][0] == "forever"
          and set(body["conversations"][0]) >= {"id", "started_at", "ended_at", "messages", "devices", "summary"},
          json.dumps(body)[:600])
    r = await client.get("/api/about/conversations", headers=auth(GAL))
    check("Gal lists only hers", {c["id"] for c in (await r.json())["conversations"]}.isdisjoint({c["id"] for c in convs}))
    r = await client.get("/api/about/conversations?q=Rome", headers=auth(ROBIN))
    found = (await r.json())["conversations"]
    check("search finds a conversation by its summary", found and found[0]["id"] == convs[-1]["id"]
          and found[0]["match"] == "summary", json.dumps(found))
    r = await client.get(f"/api/about/conversations/{convs[-1]['id']}", headers=auth(ROBIN))
    one = (await r.json())["conversation"]
    check("one conversation with its words", r.status == 200 and one["entries"][0]["text"].startswith("Book the dentist")
          and one["entries"][0]["role"] == "user")
    r = await client.get(f"/api/about/conversations/{convs[-1]['id']}", headers=auth(GAL))
    check("another user's conversation → 404", r.status == 404)
    r = await client.delete(f"/api/about/conversations/{convs[-1]['id']}", headers=auth(GAL))
    check("deleting another user's conversation → 404, it stays",
          r.status == 404 and thread_archive.conversation(ROBIN.id, convs[-1]["id"]) is not None)
    r = await client.delete(f"/api/about/conversations/{convs[0]['id']}", headers=auth(ROBIN))
    check("delete one conversation", r.status == 200 and thread_archive.conversation(ROBIN.id, convs[0]["id"]) is None)
    r = await client.put("/api/about/conversations/keep", headers=auth(ROBIN), json={"keep": "soon"})
    check("a bad retention → 400", r.status == 400)
    r = await client.put("/api/about/conversations/keep", headers=auth(ROBIN), json={"keep": "5"})
    body = await r.json()
    check("retention: kept 5 days deletes older conversations at once (only Robin's)",
          r.status == 200 and body["keep_days"] == 5 and thread_archive.conversations(ROBIN.id)["conversations"] == []
          and thread_archive.conversations(GAL.id)["conversations"]
          and store.get(ROBIN, "about").settings["keep_conversations"] == "5", json.dumps(body))
    r = await client.put("/api/about/conversations/keep", headers=auth(ROBIN), json={"keep": "forever"})
    check("retention back to forever", (await r.json())["keep_days"] is None and archive.keep_days(ROBIN) is None)
    r = await client.delete("/api/about/conversations", headers=auth(ROBIN), json={})
    check("deleting the whole history needs {confirm: true}", r.status == 400
          and thread.display_page(ROBIN.id)["entries"])
    r = await client.delete("/api/about/conversations", headers=auth(ROBIN), json={"confirm": True})
    body = await r.json()
    check("delete the whole history: the thread and every past conversation, only Robin's",
          r.status == 200 and body["deleted_messages"] == 6 and thread.display_page(ROBIN.id)["entries"] == []
          and thread_archive.conversations(ROBIN.id)["conversations"] == []
          and thread.display_page(GAL.id)["entries"] and thread_archive.conversations(GAL.id)["conversations"],
          json.dumps(body))


async def main():
    app = web.Application()
    setup_auth(app)
    about_api.setup(app)
    actions_api.setup(app)
    async with TestClient(TestServer(app)) as client:
        await test_proposals(client)
        await test_thread_learner()
        convs = await test_summaries()
        await test_recall(client)
        await test_conversations_api(client, convs)
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:\n  " + "\n  ".join(failed))
        sys.exit(1)


asyncio.run(main())
