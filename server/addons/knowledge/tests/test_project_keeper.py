"""The project keeper, links and keeping things (docs/knowledge.md, "The project keeper", "Links", "Keep this").

Users: Bob and Eve (knowledge, phone, money, people), Carl (phone only). Calls
tagged with a project and money transactions are written straight into their
tables, the way the call pipeline and the bank sync leave them.

Covers: what a call proposes to the project's options (a phone number and a
price an option lacks, what was agreed, a new option for a caller none of
them is, matching by name or number; amounts read only where a currency is
written); the phone addon's suggestions picking them up for a fresh call only;
``update_project_from_calls`` compiling every call at once, quiet, never twice;
accepting through the suggestion actions and the Now card, each with an Undo
that puts the entry and the suggestion back; the overview (calls, people,
amounts, decisions with prices, payments, budget / committed / paid /
remaining); a transaction linked to a project (HTTP and tool) for its owner
only; a receipt entry linked to its transaction; a chat photo kept in a
project (HTTP and the tool in a run); 404 for another user's project, photo,
transaction or link, 403 ``not_connected`` without knowledge; the payload in
``tests/fixtures/project_keeper_web.json``.

Run: bin/test test_project_keeper   (WRITE_WEB_FIXTURE=1 writes the fixture)
"""

import asyncio
import json
import os
import sys
import types
import uuid
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("project_keeper_test")
os.environ["API_TOKEN"] = "project-keeper-test-env-token"  # a test value
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import clock, db, images, llm, runs, session, undo, users

db.migrate()
users.bootstrap()

from addons import bootstrap as addons_bootstrap

addons_bootstrap.bootstrap()

from core.auth import setup_auth
from core.addons import registry, store
from core.db import get_db_connection
from addons.knowledge import api as knowledge_api, entries, keeper, projects, sections
from addons.phone import now_cards
from addons.phone.calls import actions as suggestion_actions, suggest


async def fake_read_file(data: bytes, mime: str, **_: Any) -> str:
    return "a photo"


llm.read_file = fake_read_file

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


NOW = clock.now()
BOB, EVE, CARL = users.create("Bob"), users.create("Eve"), users.create("Carl")
for u in (BOB, EVE):
    for name in ("knowledge", "phone", "money", "people"):
        store.connect(u, name)
if store.is_connected(CARL, "knowledge"):  # a default addon: Carl turns it off
    store.disconnect(CARL, "knowledge")
store.connect(CARL, "phone")
TOKENS = {u.id: users.issue_token(u.id, "test")[0] for u in (BOB, EVE, CARL)}
LOOP = asyncio.new_event_loop()


def run(coro):
    return LOOP.run_until_complete(coro)


def auth(u) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[u.id]}"}


def add_call(owner, cid: str, caller: str, number: str, project_id: str, facts: List[Dict[str, str]],
             summary: str, participants: List[Dict[str, str]] = ()) -> Dict[str, Any]:
    analysis = {"title": f"Call {cid}", "summary": summary, "labels": [], "participants": list(participants),
                "key_facts": facts, "action_items": [], "project_id": project_id}
    at = NOW.isoformat(timespec="seconds")
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO phone_calls (id, user_id, filename, caller, receiver, call_timestamp, transcript, summary, "
            "title, status, phone_number, direction, labels, analysis, project_id) "
            "VALUES (?, ?, ?, ?, 'Me', ?, 'hello', ?, ?, 'ready', ?, 'incoming', '[]', ?, ?)",
            (cid, owner.id, f"{cid}.m4a", caller, at, summary, f"Call {cid}", number, json.dumps(analysis), project_id))
        conn.commit()
    return {"id": cid, "contact": caller, "phone_number": number, "call_timestamp": at, "title": f"Call {cid}",
            "summary": summary, "analysis": analysis}


def add_transaction(owner, merchant: str, amount_minor: int) -> str:
    tid = uuid.uuid4().hex
    at = NOW.isoformat(timespec="seconds")
    with get_db_connection() as conn:
        conn.execute("INSERT INTO money_transactions (id, user_id, ext_key, source, status, purchase_date, amount, "
                     "merchant, created_at, updated_at) VALUES (?, ?, ?, 'scrape', 'completed', ?, ?, ?, ?, ?)",
                     (tid, owner.id, tid, NOW.date().isoformat(), amount_minor, merchant, at, at))
        conn.commit()
    return tid


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    knowledge_api.setup(app)
    return app


async def tool(who, name: str, **args) -> str:
    with users.acting_as(who):
        return str(await registry.execute(who, name, args))


def entry_of(user, entry_id: str) -> Dict[str, Any]:
    return entries.get_entry(user, entry_id) or {}


def field(e: Dict[str, Any], name: str) -> Any:
    return next((f.get("value") for f in e.get("fields") or [] if f.get("name") == name), None)


# --- Bob's project ------------------------------------------------------------------------------

PID = projects.create_project(BOB, "Wedding", budget=100000)
COLS = [{"name": "Price", "type": "money", "role": "price"}, {"name": "Phone", "type": "phone"}]
SID = sections.create_section(BOB, PID, "Venues", kind="options", columns=COLS)
NOTES = sections.create_section(BOB, PID, "Ideas", kind="notes")
GARDEN = run(entries.create_entry(BOB, PID, kind="record", title="Garden Hall", section_id=SID, decision="chosen",
                                  fields=[{"name": "Price", "type": "money", "value": 50000},
                                          {"name": "Phone", "type": "phone", "value": "0501234567"}]))
SEA = run(entries.create_entry(BOB, PID, kind="record", title="Sea View", section_id=SID, decision="rejected",
                               fields=[{"name": "Price", "type": "money", "value": 60000}]))
MILL = run(entries.create_entry(BOB, PID, kind="record", title="Old Mill", section_id=SID))
EVE_PID = projects.create_project(EVE, "Trip")

C1 = add_call(BOB, "k-c1", "Old Mill", "0529990000", PID,
              [{"kind": "money", "text": "Price is 45,000 ₪ for 200 guests"}], "- Agreed on a tasting on Friday",
              participants=[{"name": "Bob"}, {"name": "Maya", "role": "events manager at Old Mill"}])
C2 = add_call(BOB, "k-c2", "Lake House", "0521110000", PID, [{"kind": "money", "text": "about 38k ₪ all in"},
                                                              {"kind": "money", "text": "200 guests"}],
              "- They have Saturday free")
C3 = add_call(BOB, "k-c3", "0501234567", "0501234567", PID, [], "- Confirmed the date")


def proposals_of(call) -> List[Dict[str, Any]]:
    return [s["payload"] for s in keeper.entry_updates_for_call(BOB, call, call["analysis"])]


def test_proposals() -> None:
    p1 = proposals_of(C1)
    changes = sorted((p["change"], p.get("field") or "") for p in p1)
    check("call: an option it names gets its phone, its price and what was agreed",
          changes == [("append_note", ""), ("set_field", "Phone"), ("set_field", "Price")], changes)
    price = next(p for p in p1 if p.get("field") == "Price")
    check("call: the price is the amount written with a currency", price["value"] == 45000 and price["entry_id"] == MILL
          and price["confidence"] == keeper.FRESH_CONFIDENCE, price)
    p2 = proposals_of(C2)
    check("call: a caller none of the options is becomes a new option, phone and price filled",
          [p["change"] for p in p2] == ["new_option"] and p2[0]["entry_title"] == "Lake House"
          and p2[0]["section_id"] == SID
          and {f["name"]: f["value"] for f in p2[0]["fields"]} == {"Phone": "0521110000", "Price": 38000}, p2)
    p3 = proposals_of(C3)
    check("call: a number-only caller matches the option with that phone (only a note: nothing else to add)",
          [(p["change"], p["entry_id"]) for p in p3] == [("append_note", GARDEN)], p3)
    check("amounts: '38k ₪' is 38000, '200 guests' is no amount, '$1.5k' is 1500",
          keeper.amount_in("about 38k ₪") == 38000 and keeper.amount_in("200 guests") is None
          and keeper.amount_in("$1.5k deposit") == 1500)
    check("per user: Eve's call naming Bob's project proposes nothing",
          keeper.entry_updates_for_call(EVE, C1, C1["analysis"]) == [])
    call = {**C1, "when": NOW}
    fresh = suggest.suggestions_from_analysis(BOB, call, C1["analysis"], open_tasks=[])
    old = suggest.suggestions_from_analysis(BOB, call, C1["analysis"], open_tasks=[], only_future=True)
    check("phone: a fresh call's suggestions include the entry updates, a backlog recording's do not",
          sum(1 for s in fresh if s["kind"] == "entry_update") == 3 and not any(s["kind"] == "entry_update" for s in old))


def test_compile() -> None:
    out = keeper.compile_from_calls(BOB, PID)
    check("compile: every call read, every proposal stored once", out["calls"] == 3 and out["new"] == 5
          and len(out["proposals"]) == 5, out)
    check("compile: stored quiet (low confidence)", all(p["confidence"] == keeper.COMPILED_CONFIDENCE for p in out["proposals"]))
    again = keeper.compile_from_calls(BOB, PID)
    check("compile: a second run makes nothing new", again["new"] == 0 and len(again["proposals"]) == 5)
    try:
        keeper.compile_from_calls(EVE, PID)
        refused = False
    except LookupError:
        refused = True
    check("compile: another user's project is not found", refused)
    text = run(tool(BOB, "update_project_from_calls", project="Wedding"))
    check("tool: one call, the proposals out", "Read 3 call(s)" in text and "0 new" in text and "Lake House" in text, text)


def test_accept() -> None:
    pending = keeper.pending_proposals(BOB, PID)
    new = next(p for p in pending if p["change"] == "new_option")
    with users.acting_as(BOB):
        res = run(suggestion_actions.accept_suggestion(BOB, new["id"]))
    made = res["result_ref"].split(":", 1)[1]
    e = entry_of(BOB, made)
    check("accept: the new option is made in its section with its values",
          res["status"] == "accepted" and res["kind"] == "entry_update" and e.get("section_id") == SID
          and e.get("title") == "Lake House" and field(e, "Price") == 38000, (res, e))
    with users.acting_as(BOB):
        run(undo.run(res["undo_id"]))
    check("accept: its Undo removes the option", entries.get_entry(BOB, made) is None)

    price = next(p for p in pending if p.get("field") == "Price")
    with users.acting_as(BOB):
        out = run(now_cards.act_suggestion(BOB, price["id"], "accept", {}, NOW))
    check("now: Apply sets the price, with an undo", out["ok"] and out["undo_id"]
          and field(entry_of(BOB, MILL), "Price") == 45000, out)
    with users.acting_as(BOB):
        run(undo.run(out["undo_id"]))
    check("now: its Undo puts the entry and the suggestion back",
          field(entry_of(BOB, MILL), "Price") is None
          and any(p["id"] == price["id"] for p in keeper.pending_proposals(BOB, PID)))
    note = next(p for p in pending if p["change"] == "append_note" and p["entry_id"] == MILL)
    with users.acting_as(BOB):
        run(suggestion_actions.accept_suggestion(BOB, note["id"]))
    check("accept: what was agreed is noted on the option", "Agreed on a tasting" in (entry_of(BOB, MILL).get("body") or ""))
    try:
        with users.acting_as(EVE):
            run(suggestion_actions.accept_suggestion(EVE, price["id"]))
        refused = False
    except LookupError:
        refused = True
    check("accept: another user's proposal is not found", refused)


async def test_http(c: TestClient) -> None:
    r = await c.get(f"/api/projects/{PID}/keeper", headers=auth(CARL))
    check("http: 403 not_connected without knowledge", r.status == 403)
    r = await c.get(f"/api/projects/{PID}/keeper", headers=auth(EVE))
    check("http: another user's project is 404", r.status == 404)

    txn = add_transaction(BOB, "Garden Hall", -1500000)
    eve_txn = add_transaction(EVE, "Bakery", -5000)
    r = await c.post("/api/knowledge/links", headers=auth(EVE), json={"ref_type": "transaction", "ref_id": txn,
                                                                      "project_id": EVE_PID})
    check("links: Eve linking Bob's transaction is 404", r.status == 404)
    r = await c.post("/api/knowledge/links", headers=auth(EVE), json={"ref_type": "transaction", "ref_id": eve_txn,
                                                                      "project_id": PID})
    check("links: Eve linking to Bob's project is 404", r.status == 404)
    r = await c.post("/api/knowledge/links", headers=auth(BOB), json={"ref_type": "transaction", "ref_id": txn,
                                                                      "project_id": PID})
    link = await r.json()
    check("links: Bob links his payment (201, with an undo)", r.status == 201 and link["undo_id"], link)
    r = await c.get(f"/api/knowledge/links?ref_type=transaction&ref_id={txn}", headers=auth(BOB))
    check("links: the transaction lists its project", [x["project_title"] for x in (await r.json())["links"]] == ["Wedding"])
    r = await c.delete(f"/api/knowledge/links/{link['link']['id']}", headers=auth(EVE))
    check("links: Eve cannot remove Bob's link", r.status == 404)

    r = await c.get(f"/api/projects/{PID}/keeper", headers=auth(BOB))
    k = await r.json()
    check("overview: the calls, newest first, with their amounts", len(k["calls"]) == 3
          and any(c["amounts"] == ["Price is 45,000 ₪ for 200 guests"] for c in k["calls"]), k["calls"])
    check("overview: the people in them (a number-only caller is its number)",
          {p["name"] for p in k["people"]} == {"Old Mill", "Lake House", "0501234567"}, k["people"])
    check("overview: amounts quoted, read where a currency is written",
          sorted((a["value"] or 0) for a in k["amounts"]) == [0, 38000, 45000], k["amounts"])
    check("overview: chosen and rejected options with prices",
          sorted((d["title"], d["decision"], d["price"]) for d in k["decisions"])
          == [("Garden Hall", "chosen", 50000), ("Sea View", "rejected", 60000)], k["decisions"])
    b = k["budget"]
    check("overview: budget vs committed vs paid vs remaining",
          (b["budget"], b["committed"], b["paid"], b["remaining"], b["left_to_pay"]) == (100000, 50000, 15000, 85000, 35000), b)
    check("overview: the payment listed", [p["amount"] for p in k["payments"]] == [15000])
    r = await c.get(f"/api/projects/{EVE_PID}/keeper", headers=auth(EVE))
    check("overview: Eve's own project has none of Bob's calls or payments",
          (await r.json())["calls"] == [] and (await r.json())["payments"] == [])
    await web_fixture(k)

    r = await c.post("/api/knowledge/receipts", headers=auth(BOB), json={"transaction_id": txn, "warranty_until": "2029-01-01"})
    rec = await r.json()
    e = entry_of(BOB, rec.get("entry_id", ""))
    check("receipt: an entry with the amount and warranty in the Receipts project, linked to the transaction",
          r.status == 201 and field(e, "Amount") == 15000 and field(e, "Warranty until") == "2029-01-01"
          and projects.title_of(e["project_id"]) == "Receipts" and rec["link"]["role"] == "receipt", (rec, e))
    r = await c.post("/api/knowledge/receipts", headers=auth(EVE), json={"transaction_id": txn})
    check("receipt: another user's transaction is 404", r.status == 404)

    url = images.save_image(b"\x89PNG fake", "image/png", BOB)
    r = await c.post("/api/knowledge/keep", headers=auth(EVE), json={"image": url, "project_id": EVE_PID})
    check("keep: another user's photo is 404", r.status == 404)
    r = await c.post("/api/knowledge/keep", headers=auth(BOB), json={"image": url, "project_id": PID, "title": "Menu"})
    kept = await r.json()
    e = entry_of(BOB, kept.get("entry_id", ""))
    check("keep: the photo is a file on a new note in the project", r.status == 201 and kept["created"]
          and e.get("title") == "Menu" and len(e.get("files") or []) == 1, kept)


WEB_FIXTURE = os.path.join(testenv.FIXTURES, "project_keeper_web.json")


def shape(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return sorted((shape(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True))
    return type(value).__name__ if value is not None else None


async def web_fixture(keeper_payload: Dict[str, Any]) -> None:
    """``GET /api/projects/{id}/keeper`` as the project page and the apps read it."""
    captured = {"keeper": keeper_payload}
    text = json.dumps(captured, indent=1, ensure_ascii=False, sort_keys=True)
    if os.getenv("WRITE_WEB_FIXTURE"):
        with open(WEB_FIXTURE, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"wrote {WEB_FIXTURE}")
        return
    with open(WEB_FIXTURE, encoding="utf-8") as f:
        stored = json.load(f)
    drift = [k for k in captured if shape(captured[k]) != shape(stored.get(k))]
    check("fixture: tests/fixtures/project_keeper_web.json has the payload's current shape "
          "(regenerate with WRITE_WEB_FIXTURE=1 bin/test test_project_keeper)", not drift, drift)


def test_chat_tools() -> None:
    url = images.save_image(b"\x89PNG quote", "image/png", BOB)
    session.append_history(BOB.id, "s-keep", [{"role": "user", "content": [
        {"type": "text", "text": "keep this quote"}, {"type": "image_url", "image_url": {"url": url}}]}])
    token = runs._current_run.set(types.SimpleNamespace(user=BOB, session_id="s-keep"))
    try:
        out = run(tool(BOB, "keep_chat_images", item_id=MILL, note="their quote"))
    finally:
        runs._current_run.reset(token)
    check("tool: the photo the user just sent is kept on the entry",
          "Kept 1 photo(s)" in out and len(entry_of(BOB, MILL).get("files") or []) == 1, out)
    out = run(tool(BOB, "keep_chat_images", project="Wedding"))
    check("tool: outside a conversation with a photo it says so", out.startswith("Error: no photo"), out)
    txn = add_transaction(BOB, "Florist", -300000)
    out = run(tool(BOB, "link_transaction_to_project", transaction_id=txn, project="Wedding"))
    check("tool: a payment linked to the project", "Linked the payment" in out
          and keeper.overview(BOB, PID)["budget"]["paid"] == 18000, out)
    text = run(tool(BOB, "get_project_overview", project="Wedding"))
    check("tool: the overview in words", "paid 18,000" in text and "Garden Hall — chosen" in text, text)


test_proposals()
test_compile()
test_accept()


async def http_tests() -> None:
    async with TestClient(TestServer(build_app())) as c:
        await test_http(c)


run(http_tests())
test_chat_tools()
passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
