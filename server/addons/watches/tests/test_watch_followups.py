"""Watches beyond one request (docs/watches.md): "Watch this", repeated asks, the budget, the trace history.

A temporary database with the first admin (Robin), Bob (``watches`` and
``tasks``) and Carl (no ``watches``). The event catalog is a local stand-in: a
notification type with a history and a lookup, and a chat type with neither
(what WhatsApp is: its dry runs read the trace). The models are faked at
``core.llm.complete`` (no network); ``core.notify.send`` is captured.

Covers: "Watch this" (the event looked up through its type's ``lookup``, the
follow-ups stored paused with the suggestion mark and their dry run, hidden
from the lists and the tool, turned on with ``PATCH {status: active}``,
an over-budget or invalid proposal refused, 404 for another user's event or an
unknown id, 400 for a type with no lookup, 403 without the add-on, pruned after
a day; the web fixture ``tests/fixtures/watch_suggest_web.json``, written with
``WRITE_WEB_FIXTURE=1``, else checked for key drift); the budget refused for
good (a compile that stays over budget, a PATCH of an over-budget spec, while
the dry run still answers); a type with no history read from the trace; the
m0003 rewrite of ``is_group`` conditions; repeated asks (the detector: three
days at about one hour → an offer at that hour with the latest ask as the
request; a command at any hour, two days, or different asks → none; Hebrew
prefixes; the scan offers once and never again after an answer; the Now card
and its actions; the API lists every answer and changes it, per user); the
briefing's watches section.

Run: bin/test test_watch_followups
"""

import asyncio
import datetime as dt
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
DB_PATH = testenv.isolate("watch_followups_test")
os.environ["API_TOKEN"] = "watch-followups-test-env-token"  # a test value: the first admin's token
os.environ["TIMEZONE"] = "Asia/Jerusalem"
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import clock, db, events, llm, notify, thread, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap

addons_bootstrap.bootstrap()

from core import actions_api
from core.addons import registry, store as addon_store
from core.addons.hooks import BriefingContext, EventType, NowContext
from core.auth import setup_auth
from core.cards import ActError
from core.db import get_db_connection
from addons.watches import actions, api, compiler, engine, hooks, offers, service, store, suggest
from addons.watches import spec as S
from addons.watches.migrations import m0003_chat_kind_offers as m0003

failures = 0
WEB_FIXTURE = os.path.join(testenv.FIXTURES, "watch_suggest_web.json")


def check(name: str, cond: bool, detail: object = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


# --- Users ----------------------------------------------------------------------------------------

ADMIN = users.first_admin()
assert ADMIN is not None
BOB = users.create("Bob Builder", telegram_ids=[222])
CARL = users.create("Carl", telegram_ids=[333])
for who in (ADMIN, BOB):
    for name in ("watches", "tasks"):
        if not addon_store.is_connected(who, name):
            addon_store.connect(who, name)
if addon_store.is_connected(CARL, "watches"):
    addon_store.disconnect(CARL, "watches")
TOKENS = {u.id: users.issue_token(u.id, f"test {u.name}")[0] for u in (ADMIN, BOB, CARL)}


def h(user: Any) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[user.id]}"}


# --- Stand-ins ------------------------------------------------------------------------------------

# (user id, notification id, when, data): the notifications each user has.
NOTES: List[Tuple[str, str, dt.datetime, Dict[str, Any]]] = []


def note_history(user: Any, since: dt.datetime) -> List[Tuple[dt.datetime, Dict[str, Any]]]:
    return [(ts, d) for uid, _, ts, d in NOTES if uid == user.id and ts >= since]


def note_lookup(user: Any, notification_id: str) -> Optional[Dict[str, Any]]:
    return next((dict(d) for uid, nid, _, d in NOTES if uid == user.id and nid == notification_id), None)


NOTIF = EventType("phone.notification.received", "A notification on the user's phone.",
                  {"notification_id": "id", "app": "the app", "sender": "who wrote", "title": "title",
                   "text": "text", "amount": "ILS amount in the text or null"}, note_history, lookup=note_lookup)
CHAT = EventType("whatsapp.message.received", "A WhatsApp message (no history of its own).",
                 {"message_id": "id", "chat_kind": "person, group, channel or broadcast", "sender": "who wrote",
                  "text": "text"})


def fake_event_types(user: Any) -> List[EventType]:
    extra = [NOTIF, CHAT] if "watches" in registry.active_addons(user) else []
    return list(events.CORE_EVENTS) + extra


registry.event_types = fake_event_types

SUGGEST_REPLIES: List[str] = []
SUGGEST_CALLS: List[List[Dict[str, Any]]] = []
COMPILE_REPLIES: List[str] = []


async def fake_complete(messages: List[Dict[str, Any]], *, purpose: str = "", **kwargs: Any) -> str:
    if purpose == "watch_suggest":
        SUGGEST_CALLS.append([dict(m) for m in messages])
        return SUGGEST_REPLIES.pop(0)
    if purpose == "watch_compile":
        return COMPILE_REPLIES.pop(0)
    if purpose == "watch_match":
        return json.dumps({"yes": []})
    raise RuntimeError(f"offline in this test ({purpose})")


llm.complete = fake_complete


async def fake_send(user: Any, message: notify.Message) -> Dict[str, bool]:
    return {"telegram": True}


notify.send = fake_send


# --- Helpers --------------------------------------------------------------------------------------

def now() -> dt.datetime:
    return clock.now()


def clear(user: Any) -> None:
    for r in store.list_for(user):
        store.delete(user, r["id"])
    with get_db_connection() as conn:
        conn.execute("DELETE FROM watch_offers WHERE user_id = ?", (user.id,))
        conn.execute("DELETE FROM watch_trace WHERE user_id = ?", (user.id,))
        conn.execute("DELETE FROM thread_messages WHERE user_id = ?", (user.id,))
        conn.commit()
    engine.forget_caches()


def add_note(user: Any, nid: str, ago_hours: float, **data: Any) -> None:
    base = {"notification_id": nid, "app": "Shop", "sender": "", "title": "", "text": "", "amount": None}
    base.update(data)
    NOTES.append((user.id, nid, now() - dt.timedelta(hours=ago_hours), base))


def semantic_spec(title: str = "Shop asks", **where: str) -> Dict[str, Any]:
    cond = [{"field": k, "op": "eq", "value": v} for k, v in where.items()] or [{"field": "app", "op": "eq", "value": "Shop"}]
    return {"title": title, "kind": "watch", "triggers": [
        {"id": "s", "kind": "event", "event_type": "phone.notification.received", "where": cond,
         "semantic": "Does it ask the user to do something?"}], "on_match": [{"type": "notify", "text": "Look"}]}


def delivered_spec(title: str = "Order delivered") -> Dict[str, Any]:
    return {"title": title, "kind": "watch", "triggers": [
        {"id": "d", "kind": "event", "event_type": "phone.notification.received",
         "where": [{"field": "sender", "op": "eq", "value": "Parcel Co"}], "keywords": ["delivered"]}],
        "on_match": [{"type": "notify", "text": "Your order arrived"}]}


def ask(user: Any, days_ago: int, hour: int, minute: int, text: str) -> None:
    when = (now() - dt.timedelta(days=days_ago)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    thread.append(user.id, [{"role": "user", "content": text}], ts=when.timestamp())


def ask_at(days_ago: int, hour: int, minute: int, text: str) -> offers.Ask:
    when = (now() - dt.timedelta(days=days_ago)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return offers.Ask(when, text)


# --- 1. The budget refused for good, the trace as history, m0003 ---------------------------------

async def test_budget_and_history() -> None:
    clear(BOB)
    NOTES[:] = []
    for i in range(14 * 25):  # 25 notifications a day from Shop: a semantic check on all of them is over budget
        add_note(BOB, f"busy{i}", i * 24 / 25, app="Shop", text=f"Sale {i}")
    engine.forget_caches()
    over = json.dumps(semantic_spec())
    COMPILE_REPLIES[:] = [over, over, over]
    try:
        await service.create_from_text(BOB, "tell me when Shop wants something")
        check("compile: a watch that stays over budget is refused", False, "it was stored")
    except compiler.CompileError as e:
        check("compile: a watch that stays over budget is refused (budget in the errors, nothing stored)",
              any("budget" in x for x in e.errors) and not store.list_for(BOB), e.errors)
    try:
        service.validate(BOB, semantic_spec())
        check("validate: an over-budget spec is refused", False)
    except service.Invalid as e:
        check("validate: an over-budget spec is refused", any("semantic" in x for x in e.errors), e.errors)
    check("validate(budget=False) lets the dry run see it", service.validate(BOB, semantic_spec(), budget=False)["title"]
          == "Shop asks")

    # A type with no history: the dry run reads the events the trace kept (each once).
    row = store.create(BOB, title="Chats", kind="watch", request="x", spec=delivered_spec(), task_id=None, next_time=None)
    rows = []
    for i in range(6):
        d = {"message_id": f"m{i}", "chat_kind": "person" if i % 2 else "group", "sender": "Gal", "text": f"hi {i}"}
        rows += [{"watch_id": row["id"], "event_type": "whatsapp.message.received", "event_id": f"m{i}", "data": d,
                  "outcome": "drop", "at": (now() - dt.timedelta(hours=i)).isoformat(timespec="seconds")}] * 2
    rows.append({"watch_id": row["id"], "event_type": "whatsapp.message.received", "event_id": "old",
                 "data": {"message_id": "old", "chat_kind": "person"}, "outcome": "drop",
                 "at": (now() - dt.timedelta(days=20)).isoformat(timespec="seconds")})
    store.add_trace(BOB, rows)
    store.add_trace(ADMIN, [{"watch_id": row["id"], "event_type": "whatsapp.message.received", "event_id": "a1",
                             "data": {"message_id": "a1", "chat_kind": "person"}, "outcome": "drop"}])
    hist = engine.history(BOB, only={"whatsapp.message.received"})["whatsapp.message.received"]
    check("history: a type with none reads the trace, each event once, 14 days, the user's own",
          sorted(e.data["message_id"] for e in hist) == [f"m{i}" for i in range(6)], [e.data for e in hist])
    private = {"title": "Private", "kind": "watch", "triggers": [
        {"id": "p", "kind": "event", "event_type": "whatsapp.message.received",
         "where": [{"field": "chat_kind", "op": "eq", "value": "person"}]}], "on_match": [{"type": "notify", "text": "x"}]}
    sp = service.validate(BOB, private)
    check("dry run over the trace: private messages only", S.dry_run(sp, {"whatsapp.message.received": hist})["p"]
          ["matches"] == 3)

    # m0003: stored is_group conditions become chat_kind.
    spec = {"triggers": [{"kind": "event", "event_type": "whatsapp.message.received",
                          "where": [{"field": "is_group", "op": "eq", "value": "false"}]},
                         {"kind": "event", "event_type": "whatsapp.message.received",
                          "where": [{"field": "is_group", "op": "ne", "value": "false"}]},
                         {"kind": "event", "event_type": "phone.notification.received",
                          "where": [{"field": "is_group", "op": "eq", "value": "true"}]}]}
    changed = m0003._rewrite(spec)
    ws = [t["where"][0] for t in spec["triggers"]]
    check("m0003: is_group false → chat_kind eq person, ne false → group, other types untouched",
          changed and ws[0] == {"field": "chat_kind", "op": "eq", "value": "person"}
          and ws[1] == {"field": "chat_kind", "op": "eq", "value": "group"} and ws[2]["field"] == "is_group", ws)
    check("m0003: nothing to change → False", not m0003._rewrite({"triggers": [{"kind": "time", "at": "x"}]}))
    clear(BOB)
    NOTES[:] = []


# --- 2. "Watch this" -------------------------------------------------------------------------------

def proposals(*specs: Dict[str, Any]) -> str:
    return "Ideas:\n" + json.dumps({"suggestions": [{"request": f"Tell me: {s['title'].lower()}", "spec": s} for s in specs]})


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    api.setup(app)
    actions_api.setup(app)
    return app


async def test_suggest(client: TestClient) -> None:
    clear(BOB)
    clear(ADMIN)
    NOTES[:] = []
    for i in range(14 * 25):
        add_note(BOB, f"busy{i}", i * 24 / 25, app="Shop", text=f"Sale {i}")
    add_note(BOB, "order1", 1, app="Parcel", sender="Parcel Co", title="Your order shipped",
             text="Order 4411 ships today, delivery Thursday")
    add_note(BOB, "order0", 30, app="Parcel", sender="Parcel Co", title="Delivered", text="Order 4300 delivered")
    add_note(ADMIN, "robin1", 1, app="Parcel", sender="Parcel Co", text="Robin's order")
    engine.forget_caches()
    bad = {"title": "Broken", "kind": "watch", "triggers": [{"id": "x", "kind": "event", "event_type": "nope.nope"}]}
    SUGGEST_REPLIES[:] = [proposals(delivered_spec(), semantic_spec("Too busy"), bad,
                                    delivered_spec("Fourth idea"), delivered_spec("Fifth idea"))]
    r = await client.post("/api/watches/suggest", headers=h(BOB),
                          json={"event_type": "phone.notification.received", "id": "order1"})
    body = await r.json()
    sugg = body.get("suggestions") or []
    check("POST /api/watches/suggest → 200 with the event and its summary", r.status == 200
          and body["event"]["event_type"] == "phone.notification.received" and body["event"]["id"] == "order1"
          and body["event"]["summary"], body)
    check("suggest: at most three proposals read; over budget and invalid ones refused",
          [s["watch"]["title"] for s in sugg] == ["Order delivered"], [s["watch"]["title"] for s in sugg])
    check("suggest: stored paused, marked, with the event it came from",
          sugg and sugg[0]["watch"]["status"] == "paused" and sugg[0]["watch"]["spec"]["suggestion"]
          and sugg[0]["watch"]["spec"]["from_event"] == {"event_type": "phone.notification.received", "id": "order1"},
          sugg[:1])
    check("suggest: each comes with its dry run (the delivered notice of yesterday)",
          sugg and sugg[0]["dry_run"] == {"d": {"matches": 1, "per_day": 0.1}}, sugg[0]["dry_run"] if sugg else None)
    prompt = SUGGEST_CALLS[-1][1]["content"]
    check("suggest: one call, the event framed as untrusted with its real fields",
          len(SUGGEST_CALLS) == 1 and "Order 4411" in prompt and "untrusted" in prompt.lower()
          and "Robin's order" not in prompt, prompt[:300])
    wid = sugg[0]["watch"]["id"] if sugg else ""
    r = await client.get("/api/watches", headers=h(BOB))
    check("a proposal not turned on is out of the list", wid not in [w["id"] for w in (await r.json())["watches"]])
    with users.acting_as(BOB):
        listed = str(await registry.execute(BOB, "list_watches", {}))
    check("…and out of the tool's list", "Order delivered" not in listed, listed[:200])

    if os.environ.get("WRITE_WEB_FIXTURE") == "1":
        with open(WEB_FIXTURE, "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"(wrote {WEB_FIXTURE})")
    elif os.path.exists(WEB_FIXTURE):
        with open(WEB_FIXTURE, encoding="utf-8") as f:
            fixture = json.load(f)
        f_s, b_s = fixture["suggestions"][0], sugg[0] if sugg else {}
        check("web fixture: the same keys as the API answers (event, suggestion, watch, dry run)",
              set(fixture) == set(body) and set(fixture["event"]) == set(body["event"]) and set(f_s) == set(b_s)
              and set(f_s["watch"]) == set(b_s.get("watch") or {})
              and set(next(iter(f_s["dry_run"].values()))) == {"matches", "per_day"},
              (sorted(fixture), sorted(body)))
    else:
        check("web fixture exists (WRITE_WEB_FIXTURE=1 bin/test test_watch_followups)", False, WEB_FIXTURE)

    r = await client.patch(f"/api/watches/{wid}", headers=h(BOB), json={"status": "active"})
    on = (await r.json()).get("watch") or {}
    check("PATCH {status: active} turns a proposal on: the mark gone, listed",
          r.status == 200 and on.get("status") == "active" and "suggestion" not in on.get("spec", {})
          and on["spec"]["from_event"]["id"] == "order1", on)
    r = await client.get("/api/watches", headers=h(BOB))
    check("…and now in the list", wid in [w["id"] for w in (await r.json())["watches"]])

    for who, payload, want in ((BOB, {"event_type": "phone.notification.received", "id": "robin1"}, 404),
                               (BOB, {"event_type": "phone.notification.received", "id": "nope"}, 404),
                               (BOB, {"event_type": "whatsapp.message.received", "id": "m1"}, 400),
                               (BOB, {"event_type": "phone.notification.received"}, 400),
                               (CARL, {"event_type": "phone.notification.received", "id": "order1"}, 403)):
        r = await client.post("/api/watches/suggest", headers=h(who), json=payload)
        check(f"suggest {payload} as {who.name} → {want}", r.status == want, r.status)
    check("no model call for those", len(SUGGEST_CALLS) == 1, len(SUGGEST_CALLS))

    SUGGEST_REPLIES[:] = ["I can't think of anything"]
    r = await client.post("/api/watches/suggest", headers=h(BOB),
                          json={"event_type": "phone.notification.received", "id": "order1"})
    check("a reply with no JSON → 200 with no suggestions", r.status == 200 and (await r.json())["suggestions"] == [])

    SUGGEST_REPLIES[:] = [proposals(delivered_spec("Kept for a day"))]
    got = await suggest.propose(BOB, "phone.notification.received", "order1")
    left = got["suggestions"][0]["row"]["id"]
    check("prune: a proposal younger than a day stays", suggest.prune(BOB, now()) == 0 and store.get(BOB, left))
    check("prune: after a day it goes, a turned-on one stays",
          suggest.prune(BOB, now() + dt.timedelta(hours=25)) == 1 and store.get(BOB, left) is None
          and store.get(BOB, wid) is not None)
    clear(BOB)
    clear(ADMIN)
    NOTES[:] = []


# --- 3. Repeated asks ----------------------------------------------------------------------------

def test_detector() -> None:
    n = now()
    asks = [ask_at(9, 8, 5, "Send me the news summary in three short bullets"),
            ask_at(6, 8, 40, "news summary please, three short bullets"),
            ask_at(2, 7, 50, "Send the news summary in three bullets"),
            ask_at(1, 15, 0, "what's the weather"),
            ask_at(30, 8, 0, "news summary in three short bullets")]
    got = offers.detect(asks, n)
    check("detect: three days near 08:00 → one repeated ask at that hour (the old one out of the window)",
          len(got) == 1 and got[0].hour in ("08:00", "08:15") and len(got[0].asks) == 3
          and {"news", "summary", "bullets"} <= set(got[0].intent.split()), got)
    r = got[0] if got else None
    check("request_of: the cadence, the hour and the latest ask as written",
          r is not None and offers.request_of(r).endswith(": Send the news summary in three bullets")
          and offers.request_of(r).startswith(("Every day at ", "Every work day at ")), r and offers.request_of(r))
    anyhour = [ask_at(5, 9, 0, "turn on the office lights"), ask_at(3, 14, 0, "turn on the office lights"),
               ask_at(1, 21, 0, "turn on the office lights")]
    check("detect: the same command at any hour is not offered", offers.detect(anyhour, n) == [])
    two = [ask_at(3, 8, 0, "news summary three bullets"), ask_at(1, 8, 0, "news summary three bullets"),
           ask_at(1, 8, 30, "news summary three bullets")]
    check("detect: two different days are not enough", offers.detect(two, n) == [])
    mixed = [ask_at(4, 8, 0, "turn on the light office now"), ask_at(3, 8, 0, "turn off the light kitchen now"),
             ask_at(2, 8, 0, "dim the bedroom light slowly")]
    check("detect: different asks sharing a word or so are not one", offers.detect(mixed, n) == [])
    check("words: Hebrew one-letter prefixes and common words left out (before and after the prefix)",
          offers.words("ותשלחי לי בבקשה את הסיכום של החדשות") == {"סיכום", "חדשות"},
          offers.words("ותשלחי לי בבקשה את הסיכום של החדשות"))
    late = [ask_at(5, 23, 50, "summary of my day in short points"), ask_at(3, 0, 20, "summary of my day short points"),
            ask_at(1, 23, 40, "summary of my day in short points")]
    check("detect: asks around midnight are close (the day starts at 04:00)", len(offers.detect(late, n)) == 1)


async def test_offers(client: TestClient) -> None:
    clear(BOB)
    clear(ADMIN)
    for d, (hh, mm) in zip((9, 6, 2), ((8, 5), (8, 40), (7, 50))):
        ask(BOB, d, hh, mm, "Send me the news summary in three short bullets")
    ask(BOB, 1, 15, 0, "what's on my calendar")
    ask(ADMIN, 1, 8, 0, "Robin's own question about the news summary bullets")
    o = offers.scan(BOB)
    check("scan: a repeated ask of the thread becomes one offer", o is not None and o["status"] == "offered"
          and o["times"] == 3 and o["request"].endswith("Send me the news summary in three short bullets"), o)
    check("scan: none while one waits for an answer", offers.scan(BOB) is None)
    check("scan: per user (Robin asked once)", offers.scan(ADMIN) is None and offers.list_for(ADMIN) == [])
    cards_ = hooks.offer_cards(BOB, NowContext(now=now(), hidden={}))
    check("Now: one card, made standing or not, saying when it would come",
          len(cards_) == 1 and cards_[0].id == f"watchoffer:{o['id']}" and "would come every" in cards_[0].why
          and cards_[0].primary["action"] == "accept", [c.__dict__ for c in cards_])
    try:
        await hooks.offer_act(ADMIN, o["id"], "accept", {}, now())
        check("Now: another user's offer → 404", False)
    except ActError as e:
        check("Now: another user's offer → 404", e.status == 404, e.status)

    daily = {"title": "News summary", "kind": "reminder", "triggers": [
        {"id": "t", "kind": "time", "at": S.fmt(now().replace(hour=8, minute=0) + dt.timedelta(days=1)), "every": "daily"}],
        "on_match": [{"type": "agent", "instructions": "Send me the news summary in three short bullets"}]}
    COMPILE_REPLIES[:] = [json.dumps(daily), json.dumps(daily)]
    res, again = await asyncio.gather(*(hooks.offer_act(BOB, o["id"], "accept", {}, now()) for _ in range(2)))
    check("accept: two taps at once make one watch", again["ok"] and len(store.list_for(BOB)) == 1 and len(COMPILE_REPLIES) == 1,
          [w["title"] for w in store.list_for(BOB)])
    COMPILE_REPLIES.clear()
    o = offers.get(BOB, o["id"])
    w = store.get(BOB, o["watch_id"] or "")
    check("accept: the repeating watch is made and the offer remembers it", res["ok"] and o["status"] == "accepted"
          and w is not None and w["status"] == "active" and w["request"] == o["request"], (res, o, w))
    check("Now: no card once answered", hooks.offer_cards(BOB, NowContext(now=now(), hidden={})) == [])
    check("scan: never offered again after an answer", offers.scan(BOB) is None)

    r = await client.get("/api/watches/offers", headers=h(BOB))
    listed = (await r.json())["offers"]
    check("GET /api/watches/offers lists the answered offer", r.status == 200 and [x["id"] for x in listed] == [o["id"]]
          and listed[0]["status"] == "accepted" and set(listed[0]) == {
              "id", "title", "request", "hour", "times", "examples", "status", "watch_id", "created_at", "decided_at"},
          listed)
    r = await client.patch(f"/api/watches/offers/{o['id']}", headers=h(BOB), json={"status": "declined"})
    body = await r.json()
    check("PATCH declined: kept listed as declined, its watch paused", r.status == 200
          and body["offer"]["status"] == "declined" and store.get(BOB, w["id"])["status"] == "paused", body)
    r = await client.patch(f"/api/watches/offers/{o['id']}", headers=h(BOB), json={"status": "accepted"})
    check("PATCH accepted again: the same watch back on, no new compile",
          r.status == 200 and store.get(BOB, w["id"])["status"] == "active" and not COMPILE_REPLIES
          and len(store.list_for(BOB)) == 1)
    r1 = await client.patch(f"/api/watches/offers/{o['id']}", headers=h(ADMIN), json={"status": "declined"})
    r2 = await client.patch(f"/api/watches/offers/{o['id']}", headers=h(BOB), json={"status": "maybe"})
    r3 = await client.get("/api/watches/offers", headers=h(CARL))
    check("offers API: another user's → 404, a bad status → 400, without the add-on → 403",
          (r1.status, r2.status, r3.status) == (404, 400, 403), (r1.status, r2.status, r3.status))
    check("offers: Robin sees none of Bob's", (await (await client.get("/api/watches/offers", headers=h(ADMIN))).json())
          ["offers"] == [])
    clear(BOB)
    clear(ADMIN)


# --- 4. The briefing's section ---------------------------------------------------------------------

async def test_briefing() -> None:
    clear(BOB)
    ctx = BriefingContext(now=now())
    check("briefing: nothing from watches that did nothing", hooks.briefing_watches(BOB, ctx) is None)
    row = store.create(BOB, title="Order delivered", kind="watch", request="x", spec=service.validate(BOB, delivered_spec()),
                       task_id=None, next_time=None)
    store.add_fire(BOB, row["id"], trigger_id="d", event_type="phone.notification.received", event={"text": "delivered"},
                   at=now() - dt.timedelta(hours=2))
    store.add_fire(BOB, row["id"], trigger_id="d", event_type="phone.notification.received", event={"text": "old"},
                   at=now() - dt.timedelta(hours=40))
    held = store.create(BOB, title="Pay the plumber", kind="watch", request="x",
                        spec=service.validate(BOB, delivered_spec("Pay the plumber")), task_id=None, next_time=None)
    store.add_fire(BOB, held["id"], trigger_id="d", event_type="phone.notification.received", event={"text": "x"},
                   actions=[{"type": "tool", "status": actions.HELD}], at=now() - dt.timedelta(hours=1))
    sec = hooks.briefing_watches(BOB, ctx)
    check("briefing: the fires of the last day (not older), what waits for an OK",
          sec is not None and sorted(sec.data["fired"], key=lambda f: f["title"])
          == [{"title": "Order delivered", "times": 1}, {"title": "Pay the plumber", "times": 1}], sec and sec.data)
    check("briefing: the held action leads the points", sec is not None and sec.data["waiting"] == ["Pay the plumber"]
          and sec.points[0] == "Waiting for your OK: Pay the plumber", sec and sec.points)
    check("briefing: Robin's section knows nothing of Bob's", hooks.briefing_watches(ADMIN, ctx) is None)
    clear(BOB)


async def main() -> None:
    await test_budget_and_history()
    test_detector()
    await test_briefing()
    async with TestClient(TestServer(build_app())) as client:
        await test_suggest(client)
        await test_offers(client)
    await events.drain()
    await actions.drain()


asyncio.run(main())
print(f"\n{'All passed' if not failures else f'{failures} FAILED'}")
sys.exit(1 if failures else 0)
