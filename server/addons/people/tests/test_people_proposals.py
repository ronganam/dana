"""Proposals that fill people in from their calls, and when a person's brief is rewritten (docs/people.md).

Users: Bob and Eve (``people``), Carl (no ``people``). Calls with labels and an
analysis (participants, key facts) are written straight into ``phone_calls``
and linked to people the way the call pipeline does.

Covers: a relation from the calls' labels (≥ 60% of ≥ 2 calls), a name for a
hidden number-only caller from the participants (the user's own name left
out), notes lines from address / person facts, a birthday from a date fact
that says birthday, an email from a summary; nothing proposed twice;
accept (as is, edited, an invalid edit refused) writes the person and its Undo
puts the person and the proposal back; dismissed ones stay listed and are
restorable; another user's proposal is 404 / None both ways; 403
``not_connected`` without ``people``; the Now card once a day (Save / Not
today) and the ``proposals`` setting (off: none made, page: no card); the
weekly review's proposal items and their action; a merge keeps the choices;
the brief is rewritten after a new call or a burst of messages, and at most
once a day for a few messages or an edit; the payloads in
``tests/fixtures/people_proposals_web.json``.

Run: bin/test test_people_proposals   (WRITE_WEB_FIXTURE=1 writes the fixture)
"""

import asyncio
import datetime
import json
import os
import sys
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("people_proposals_test")
os.environ["DEFAULT_COUNTRY_CODE"] = "972"
os.environ["API_TOKEN"] = "people-proposals-test-env-token"  # a test value
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import clock, db, undo, users

db.migrate()
users.bootstrap()

from addons import bootstrap as addons_bootstrap

addons_bootstrap.bootstrap()

from core.auth import setup_auth
from core.addons import BriefingContext, NowContext, store
from core.db import get_db_connection
from addons.people import api as people_api, briefs, hooks, linking, merge, proposals
from addons.people import store as people_store

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


NOW = clock.now()
BOB, EVE, CARL = users.create("Bob"), users.create("Eve"), users.create("Carl")
for u in (BOB, EVE):
    store.connect(u, "people")
TOKENS = {u.id: users.issue_token(u.id, "test")[0] for u in (BOB, EVE, CARL)}
LOOP = asyncio.new_event_loop()


def run(coro):
    return LOOP.run_until_complete(coro)


def auth(u) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[u.id]}"}


def iso(days_ago: float = 0) -> str:
    return (NOW - datetime.timedelta(days=days_ago)).isoformat(timespec="seconds")


def add_call(owner, cid: str, caller: str, number: str, days_ago: float, labels: List[str],
             participants: List[Dict[str, str]] = (), facts: List[Dict[str, str]] = (), summary: str = "We talked.") -> None:
    analysis = {"title": f"Call {cid}", "summary": summary, "labels": labels, "participants": list(participants),
                "key_facts": list(facts), "action_items": []}
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO phone_calls (id, user_id, filename, caller, receiver, call_timestamp, transcript, summary, "
            "title, status, phone_number, direction, labels, analysis) "
            "VALUES (?, ?, ?, ?, 'Me', ?, 'hello', ?, ?, 'ready', ?, 'incoming', ?, ?)",
            (cid, owner.id, f"{cid}.m4a", caller, iso(days_ago), summary, f"Call {cid}", number,
             json.dumps(labels), json.dumps(analysis)))
        conn.commit()


def add_note(owner, nid: str, sender: str, days_ago: float = 0) -> None:
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO notifications (id, user_id, package, app_name, title, text, sender, conversation, is_group, "
            "posted_at, content_hash) VALUES (?, ?, 'com.whatsapp', 'WhatsApp', ?, 'hi', ?, ?, 0, ?, ?)",
            (nid, owner.id, sender, sender, sender, iso(days_ago), f"h-{nid}"))
        conn.commit()


def by_field(items, field: str) -> List[Dict[str, Any]]:
    return [p for p in items if p["field"] == field]


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    people_api.setup(app)
    return app


# --- The calls ---------------------------------------------------------------------------------

ADDRESS = {"kind": "address", "text": "Herzl 5, Springfield"}
BDAY = {"kind": "date", "text": "Gal's birthday is on 14/03"}
for i, labels in enumerate((["family"], ["family", "logistics"], ["family"], ["work"])):
    add_call(BOB, f"b-gal-{i}", "Gal Bob", "0501112222", 10 - i, labels,
             participants=[{"name": "Bob"}, {"name": "Gal Bob", "role": "Bob's sister"}],
             facts=[ADDRESS, BDAY] if i == 0 else [],
             summary="- Send the photos to gal.bob@example.com" if i == 1 else "- Talked")
add_call(BOB, "b-num-1", "0529998888", "0529998888", 5, ["home"],
         participants=[{"name": "Bob"}, {"name": "Maya Cohen", "role": "the plumber"}])
add_call(BOB, "b-num-2", "0529998888", "0529998888", 4, ["home"],
         participants=[{"name": "Bob"}, {"name": "Maya Cohen", "role": "plumber"}, {"name": "the other side"}])
add_call(EVE, "e-dan-1", "Dan Eve", "0507770000", 3, ["friends"])
add_call(EVE, "e-dan-2", "Dan Eve", "0507770000", 2, ["friends"])
for u in (BOB, EVE):
    linking.link_pending(u)
GAL = people_store.find_by_phone(BOB, "0501112222")
NUM = people_store.find_by_phone(BOB, "0529998888")
DAN = people_store.find_by_phone(EVE, "0507770000")


def test_candidates() -> None:
    check("setup: the callers are Bob's and Eve's people", GAL and NUM and DAN)
    added = proposals.refresh(BOB)
    proposals.refresh(EVE)
    mine = proposals.list_proposals(BOB)
    gal = [p for p in mine if p["person_id"] == GAL]
    check("relation: the label on 3 of 4 calls", [p["value"] for p in by_field(gal, "relation")] == ["family"]
          and "3 of 4 calls" in by_field(gal, "relation")[0]["reason"], gal)
    check("notes: the address fact, one line", [p["value"] for p in by_field(gal, "notes")] == ["Address: Herzl 5, Springfield"])
    check("birthday: from the date fact that says birthday", [p["value"] for p in by_field(gal, "birthday")] == ["03-14"])
    check("email: from a summary", [p["value"] for p in by_field(gal, "email")] == ["gal.bob@example.com"])
    num = [p for p in mine if p["person_id"] == NUM]
    check("name: the number-only caller's name from the participants (Bob and 'the other side' left out)",
          [p["value"] for p in by_field(num, "name")] == ["Maya Cohen"] and by_field(num, "name")[0]["sources"]
          == ["b-num-2", "b-num-1"], num)
    check("relation: not proposed from one label on 'home' calls", not by_field(num, "relation"))
    check("order: the person with the most calls first", mine[0]["person_id"] == GAL)
    check("refresh: nothing proposed twice", proposals.refresh(BOB) == 0 and added == len(mine), (added, len(mine)))
    check("per user: Eve's proposals are hers only",
          {p["person_id"] for p in proposals.list_proposals(EVE)} == {DAN}
          and not any(p["person_id"] == DAN for p in mine))
    check("per user: Bob's proposal is unknown to Eve", proposals.get(EVE, mine[0]["id"]) is None)


async def test_http_and_undo(c: TestClient) -> None:
    r = await c.get("/api/people/proposals", headers=auth(CARL))
    check("http: 403 not_connected without people", r.status == 403 and (await r.json()).get("error") == "not_connected")
    rel = by_field(proposals.list_proposals(BOB, person_id=GAL), "relation")[0]
    r = await c.post(f"/api/people/proposals/{rel['id']}/accept", headers=auth(EVE), json={})
    check("http: Eve accepting Bob's proposal is 404", r.status == 404)
    r = await c.post(f"/api/people/proposals/{rel['id']}/accept", headers=auth(BOB), json={})
    body = await r.json()
    check("accept: the relation is written into the person", r.status == 200 and body["person"]["relation"] == "family"
          and body["proposal"]["status"] == "accepted" and body["undo_id"], body)
    check("accept: a filled field has no pending proposal left",
          not by_field(proposals.list_proposals(BOB, person_id=GAL), "relation"))
    with users.acting_as(BOB):
        await undo.run(body["undo_id"])
    with get_db_connection() as conn:
        rel_now = people_store.row(conn, BOB, GAL)["relation"]
    check("undo: the person and the proposal are back", rel_now == "" and proposals.get(BOB, rel["id"])["status"] == "pending")

    name = by_field(proposals.list_proposals(BOB, person_id=NUM), "name")[0]
    r = await c.post(f"/api/people/proposals/{name['id']}/accept", headers=auth(BOB), json={})
    person = (await r.json())["person"]
    check("accept name: renamed, shown, the number kept as another name",
          person["name"] == "Maya Cohen" and not person["hidden"] and "0529998888" in person["aliases"], person)

    bday = by_field(proposals.list_proposals(BOB, person_id=GAL), "birthday")[0]
    r = await c.post(f"/api/people/proposals/{bday['id']}/accept", headers=auth(BOB), json={"value": "tomorrow"})
    check("accept edited: an invalid birthday is 400", r.status == 400)
    r = await c.post(f"/api/people/proposals/{bday['id']}/accept", headers=auth(BOB), json={"value": "1990-03-14"})
    body = await r.json()
    check("accept edited: the edit is written and kept as the accepted value",
          body["person"]["birthday"] == "1990-03-14" and body["proposal"]["accepted_value"] == "1990-03-14"
          and body["proposal"]["value"] == "03-14", body)

    email = by_field(proposals.list_proposals(BOB, person_id=GAL), "email")[0]
    r = await c.post(f"/api/people/proposals/{email['id']}/dismiss", headers=auth(BOB))
    check("dismiss: 200 with an undo", r.status == 200 and (await r.json())["undo_id"])
    r = await c.get("/api/people/proposals?status=dismissed", headers=auth(BOB))
    check("dismiss: still listed as dismissed", [p["id"] for p in (await r.json())["proposals"]] == [email["id"]])
    check("dismiss: not proposed again", proposals.refresh(BOB) == 0)
    r = await c.post(f"/api/people/proposals/{email['id']}/restore", headers=auth(BOB))
    check("restore: pending again", (await r.json())["proposal"]["status"] == "pending")
    r = await c.get(f"/api/people/{GAL}", headers=auth(BOB))
    statuses = sorted(p["status"] for p in (await r.json())["proposals"])
    check("person page: every proposal of theirs with its status", statuses == ["accepted", "pending", "pending", "pending"],
          statuses)
    await web_fixture(c)


WEB_FIXTURE = os.path.join(testenv.FIXTURES, "people_proposals_web.json")


def shape(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return sorted((shape(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True))
    return type(value).__name__ if value is not None else None


async def web_fixture(c: TestClient) -> None:
    """The payloads the person page and the apps read: the proposals list and a person's ``proposals``."""
    r = await c.get("/api/people/proposals?status=all", headers=auth(BOB))
    listing = await r.json()
    r = await c.get(f"/api/people/{GAL}", headers=auth(BOB))
    person = await r.json()
    captured = {"proposals": listing, "person_proposals": person["proposals"]}
    text = json.dumps(captured, indent=1, ensure_ascii=False, sort_keys=True)
    if os.getenv("WRITE_WEB_FIXTURE"):
        with open(WEB_FIXTURE, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"wrote {WEB_FIXTURE}")
        return
    with open(WEB_FIXTURE, encoding="utf-8") as f:
        stored = json.load(f)
    drift = [k for k in captured if shape(captured[k]) != shape(stored.get(k))]
    check("fixture: tests/fixtures/people_proposals_web.json has the payloads' current shape "
          "(regenerate with WRITE_WEB_FIXTURE=1 bin/test test_people_proposals)", not drift, drift)


def test_now_card() -> None:
    ctx = NowContext(now=NOW, hidden={})
    check("now: no card unless the user asks for them there", hooks.proposal_card(EVE, ctx) == [])
    for user in (EVE, BOB):
        store.update(user, "people", settings={"proposals": "now"})
    cards = hooks.proposal_card(EVE, ctx)
    check("now: one card for Eve's proposal", len(cards) == 1 and cards[0].kind == "person_proposal"
          and cards[0].id == f"ppl_prop:{NOW.date().isoformat()}", [c.to_json() for c in cards])
    pid = cards[0].primary["args"]["proposal_id"]
    out = run(hooks.act_proposal_card(EVE, NOW.date().isoformat(), "accept", {"proposal_id": pid}, NOW))
    with get_db_connection() as conn:
        rel = people_store.row(conn, EVE, DAN)["relation"]
    check("now: Save writes the person, with an undo", out["ok"] and out["undo_id"] and rel == "friends", (out, rel))
    check("now: one a day: decided today, no card", hooks.proposal_card(EVE, ctx) == [])
    check("now: Bob decided today too (on the page), so no card for him", hooks.proposal_card(BOB, ctx) == [])
    tomorrow = NowContext(now=NOW + datetime.timedelta(days=1), hidden={})
    check("now: Bob's next day has a card again", proposals.card_proposal(BOB, (NOW + datetime.timedelta(days=1)).date())
          is not None)
    out = run(hooks.act_proposal_card(BOB, "x", "later", {}, NOW))
    check("now: Not today hides the card with an undo", out["ok"] and out["undo_id"])
    store.update(BOB, "people", settings={"proposals": "page"})
    check("setting page: no Now card", proposals.card_proposal(BOB, tomorrow.now.date()) is None)
    store.update(BOB, "people", settings={"proposals": "off"})
    add_call(BOB, "b-gal-9", "Gal Bob", "0501112222", 1, ["family"],
             facts=[{"kind": "address", "text": "Oak Road 12"}])
    linking.link_pending(BOB)
    check("setting off: nothing new proposed", proposals.refresh(BOB) == 0)
    store.update(BOB, "people", settings={"proposals": "now"})
    check("setting now: the new fact is proposed", proposals.refresh(BOB) == 1)


def test_review_and_merge() -> None:
    section = hooks.review_people(BOB, BriefingContext(now=NOW))
    items = [i for i in section.items if i["type"] == "person_proposal"]
    check("review: pending proposals are items", items and all(i["why"] == "proposal" for i in items), section.items)
    out = run(hooks.apply_review_proposal(BOB, items[0], "dismiss", {}, NOW.date()))
    check("review: dismiss acts on the proposal", out == "dismissed" and proposals.get(BOB, items[0]["ref"])["status"]
          == "dismissed")
    other = people_store.create_person(BOB, "Gal B", phones=["0501113333"])
    with get_db_connection() as conn:
        conn.execute("UPDATE person_proposals SET person_id = ? WHERE id = ?", (other["id"], items[0]["ref"]))
        conn.commit()
    merge.merge_people(BOB, GAL, other["id"])
    check("merge: the other person's proposals (and choices) come along",
          proposals.get(BOB, items[0]["ref"])["person_id"] == GAL
          and proposals.get(BOB, items[0]["ref"])["status"] == "dismissed")


def test_brief_staleness() -> None:
    with get_db_connection() as conn:
        r = people_store.row(conn, EVE, DAN)
        sig = briefs.signature(conn, EVE, r)
        conn.execute("UPDATE people SET brief = ?, brief_signature = ?, brief_updated_at = ? WHERE id = ?",
                     (json.dumps({"points": ["x"], "open": []}), sig, iso(0), DAN))
        conn.commit()

    def stale() -> bool:
        with get_db_connection() as conn:
            return briefs.is_stale(conn, EVE, people_store.row(conn, EVE, DAN))

    check("brief: fresh after it was written", not stale())
    for i in range(2):
        add_note(EVE, f"e-n{i}", "Dan Eve", -0.001)
    linking.link_pending(EVE)
    check("brief: a few new messages wait (the brief is not a day old)", not stale())
    with get_db_connection() as conn:
        conn.execute("UPDATE people SET brief_updated_at = ? WHERE id = ?", (iso(1.5), DAN))
        conn.commit()
    check("brief: a few new messages rewrite it once it is a day old", stale())
    with get_db_connection() as conn:
        conn.execute("UPDATE people SET brief_updated_at = ? WHERE id = ?", (iso(0), DAN))
        conn.commit()
    for i in range(2, 8):
        add_note(EVE, f"e-n{i}", "Dan Eve", -0.002)
    linking.link_pending(EVE)
    check("brief: a burst of messages rewrites it at once", stale())
    with get_db_connection() as conn:
        r = people_store.row(conn, EVE, DAN)
        conn.execute("UPDATE people SET brief_signature = ?, brief_updated_at = ? WHERE id = ?",
                     (briefs.signature(conn, EVE, r), (NOW + datetime.timedelta(minutes=5)).isoformat(timespec="seconds"),
                      DAN))
        conn.commit()
    people_store.update_person(EVE, DAN, {"notes": "Likes chess"})
    check("brief: an edit of the notes waits a day", not stale())
    add_call(EVE, "e-dan-3", "Dan Eve", "0507770000", -0.01, ["friends"])
    linking.link_pending(EVE)
    check("brief: a new call rewrites it at once", stale())


def test_tidy() -> None:
    """Few proposals: nothing that repeats the person or a pending one; one per single field; stale retired."""
    person = {"relation": "family", "name": "Gal Bob", "notes": "Address: Herzl 5, Springfield", "birthday": None,
              "emails": ["Gal.Bob@example.com"], "phones": ["972501112222"]}
    check("covered: a phone line with the person's own number", proposals.covered(
        "notes", "Phone: caller number 050-111-2222", person, []))
    check("covered: an email they have (another case), the relation they have, a line in their notes",
          proposals.covered("email", "gal.bob@example.com", person, [])
          and proposals.covered("relation", "Family", person, [])
          and proposals.covered("notes", "Address: Herzl 5, Springfield", person, []))
    check("covered: a pending one in other words (same digits; a name inside a longer line)",
          proposals.covered("notes", "Phone: 0529998888", person, ["Phone: +972 52-999-8888 (office)"])
          and proposals.covered("notes", "Maya", person, ["Maya, the plumber's assistant"]))
    check("not covered: something new", not proposals.covered("notes", "Phone: 0531234567", person, [])
          and not proposals.covered("notes", "Mayan", person, ["Maya, the plumber"]))

    now = NOW
    people = {"p1": {"relation": "", "name": "Gal", "source": "manual", "birthday": None},
              "p2": {"relation": "work", "name": "Dan", "source": "manual", "birthday": None}}

    def r(i, pid, field, value, days, set_aside=None):
        return {"id": i, "person_id": pid, "field": field, "value": value, "created_at": iso(days), "set_aside": set_aside}
    rows = [r("a", "p1", "relation", "friends", 1), r("b", "p1", "relation", "DJ at the Blue Hall", 1),
            r("c", "p1", "relation", "family", 3),
            r("d", "p1", "email", "gal@example.com", 1), r("e", "p1", "email", "GAL@example.com", 2),
            r("f", "p1", "notes", "Phone: 0529998888", 1), r("g", "p1", "notes", "Phone: +972-52-999-8888 (office)", 2),
            r("h", "p1", "notes", "Address: Oak Road 12", 1), r("i", "p1", "notes", "She likes chess", 1.5),
            r("j", "p1", "notes", "She has a dog", 2.5), r("k", "p1", "notes", "She plays the piano", 4, "restored"),
            r("l", "p1", "notes", "Old fact about the car", 40), r("m", "p2", "relation", "colleague", 1),
            r("n", "p2", "notes", "Phone: the number he called from", 1), r("o", "p2", "notes", "Noa", 1),
            r("p", "p2", "name", "Dan", 1)]
    plan = dict(proposals.plan_tidy(rows, people, now))
    check("tidy: one relation kept, the newest (the longer of equally new ones)",
          "b" not in plan and plan.get("a") == "duplicate:b" and plan.get("c") == "duplicate:b", plan)
    check("tidy: the same email in another case, the same phone digits → the most complete kept",
          len([x for x in ("d", "e") if x in plan]) == 1 and plan.get("f") == "duplicate:g" and "g" not in plan, plan)
    check("tidy: at most 3 note lines, the newest (a merged line as new as its newest twin; the one the user restored always stays)",
          "k" not in plan and "g" not in plan and "h" not in plan and plan.get("i") == plan.get("j") == "limit", plan)
    check("tidy: stale after STALE_DAYS; a field filled in since → filled",
          plan.get("l") == "stale" and plan.get("m") == "filled", plan)
    check("tidy: a note that says nothing (a phone line without a number, a bare name) → thin; a value they have → filled",
          plan.get("n") == plan.get("o") == "thin" and plan.get("p") == "filled", plan)

    # In the database: set aside, listed with the reason, restorable, and then left alone.
    with get_db_connection() as conn:
        conn.execute("DELETE FROM person_proposals WHERE user_id = ?", (EVE.id,))
        for i, (field, value, days) in enumerate((("notes", "Phone: 0541112233", 1), ("notes", "Phone: 054-111-2233 home", 2),
                                                   ("notes", "Old fact about his car", 40))):
            conn.execute("INSERT INTO person_proposals (id, user_id, person_id, field, value, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (f"t{i}", EVE.id, DAN, field, value, iso(days)))
        conn.commit()
    n = proposals.tidy(EVE)
    gone = {p["id"]: p for p in proposals.list_proposals(EVE, status="dismissed")}
    check("tidy: dismissed, not deleted, listed with why (duplicate, stale)",
          n == 2 and gone.get("t0", {}).get("set_aside") == "duplicate" and gone.get("t2", {}).get("set_aside") == "stale"
          and [p["id"] for p in proposals.list_proposals(EVE)] == ["t1"], (n, gone))
    proposals.restore(EVE, "t2")
    check("restore: back to pending, no reason shown, and tidy leaves it alone",
          proposals.tidy(EVE) == 0 and proposals.get(EVE, "t2")["status"] == "pending"
          and proposals.get(EVE, "t2")["set_aside"] is None)
    proposals.dismiss(EVE, "t1")
    check("the user's own dismissal has no reason (set_aside None)", proposals.get(EVE, "t1")["set_aside"] is None)

    add_call(EVE, "e-dan-4", "Dan Eve", "0507770000", 0.5, ["friends"],
             facts=[{"kind": "phone", "text": "Dan's number 050-777-0000"}, {"kind": "phone", "text": "0541112233"}])
    linking.link_pending(EVE)
    proposals.refresh(EVE)
    values = [p["value"] for p in proposals.list_proposals(EVE, person_id=DAN, status=None)]
    check("refresh: never proposes the person's own number, nor a value already proposed in other words",
          not any("777" in v for v in values) and values.count("Phone: 0541112233") == 1, values)


async def http_tests() -> None:
    async with TestClient(TestServer(build_app())) as c:
        await test_http_and_undo(c)


test_candidates()
run(http_tests())
test_now_card()
test_review_and_merge()
test_brief_staleness()
test_tidy()
passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
