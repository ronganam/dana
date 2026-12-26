"""Suggested replies to a notification (addons/phone/replies.py): written when asked for, from what the phone showed; one
at a time and kept; auto for one person who waits, on a tap for a group; none without a Reply button, with the setting
off, or for somebody else. Replied: the notification and its question are settled and the writer learns. One message
is one card; dismissing it takes its question along, and Undo brings both back.

The writer is a fake. Every name is made up.

Run: bin/test test_replies  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/notification_web.json)
"""
import asyncio
import datetime
import json
import os
import sys
from typing import Any, List

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("replies_test")
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()

from unittest.mock import patch  # noqa: E402

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import budget, clock, db, events, now_api, undo, users  # noqa: E402
from core.addons import Draft, DraftOption, NowContext, store  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
import addons  # noqa: E402,F401 — registers every addon
from addons.phone import drafts, loops, loops_hooks, now_cards, push, replies  # noqa: E402
from addons.phone.notifications import actions, api as notifications_api  # noqa: E402
from addons.style import compose, store as style_store  # noqa: E402

db.migrate()
users.bootstrap()
ROBIN = users.first_admin()
GAL = users.create("Gal", telegram_ids=[222])
TOKENS = {u.id: users.issue_token(u.id, "test")[0] for u in (ROBIN, GAL)}
for u in (ROBIN, GAL):
    store.connect(u, "phone")
    store.connect(u, "style")
ASKS = {"bucket": "needs_you", "signals": {"needs_action": 0.95, "from_person": 0.95, "addressed_to_owner": 0.9,
                                           "owner_wrote_it": 0.02, "promotional": 0.02, "tracked_elsewhere": 0.05}}
REPLY = [{"title": "Like", "reply": False}, {"title": "Reply", "reply": True}]
FIXTURE = testenv.FIXTURES / "notification_web.json"
results: List[bool] = []
asked: List[Any] = []
told: List[tuple] = []
options = ["Sure, at eight", "Not today, sorry"]


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


async def writer(user, ask):
    asked.append((ask, budget.started_by_user()))
    await asyncio.sleep(0.01)
    return Draft(f"d{len(asked)}", tuple(DraftOption(l, t) for l, t in zip(("Yes", "No"), options)), ()) if options else None


def add(nid: str, text: str, *, user=ROBIN, sender="Maya", conversation="", group=0, bucket="needs_you", acts=REPLY, hours=3.0, removed=None) -> str:
    at = (clock.now() - datetime.timedelta(hours=hours)).isoformat(timespec="seconds")
    with get_db_connection() as conn:
        conn.execute("INSERT INTO notifications (id, user_id, device_key, package, app_name, title, text, sender, conversation, is_group, posted_at, "
                     "status, bucket, priority, triage_status, triage, actions, removed_at, content_hash) VALUES (?, ?, ?, 'com.example.pics', 'Pics', ?, ?, ?, ?, ?, ?, "
                     "'active', ?, 'important', 'done', ?, ?, ?, ?)",
                     (nid, user.id, f"key-{nid}", sender, text, sender, conversation, group, at, bucket, json.dumps(ASKS["signals"]), json.dumps(acts), removed, nid))
        conn.commit()
        n = dict(conn.execute("SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone())
    if bucket == "needs_you" and not group:
        loops.on_notification(user, n, ASKS)
    return nid


def one(table: str, where: str, value: str) -> dict:
    with get_db_connection() as conn:
        r = conn.execute(f"SELECT * FROM {table} WHERE {where} = ?", (value,)).fetchone()
    return dict(r) if r else {}


async def main() -> None:
    app = web.Application()
    setup_auth(app)
    now_api.setup(app)
    notifications_api.setup(app)
    note = style_store.note_sent

    def learned(user, draft_id, text):
        told.append((user.id, draft_id, text))
        return note(user, draft_id, text)

    with patch.object(compose, "write", writer), patch.object(style_store, "note_sent", learned):
        async with TestClient(TestServer(app)) as client:
            async def call(method: str, path: str, body=None, user=ROBIN):
                r = await client.request(method, path, json=body, headers={"Authorization": f"Bearer {TOKENS[user.id]}"})
                return r.status, await r.json()

            def day():
                ctx = NowContext(now=clock.now(), hidden={}, since=None)
                return {c.id: c.to_json() for c in now_cards.notification_cards(ROBIN, ctx)}, loops_hooks.section_card(ROBIN, ctx)

            async def take_back(out) -> None:
                with users.acting_as(ROBIN):
                    await undo.run(out["undo_id"])

            # --- Suggested ----------------------------------------------------------------
            add("n0", "I have two tickets", hours=3.2)
            nid = add("n1", "Are you coming tonight?")
            await loops.tick(ROBIN)
            status, n = await call("GET", f"/api/notifications/{nid}")
            check("one person who waits, with a Reply button: a client asks for a reply as it opens it", status == 200 and n["suggest"] == "auto" and n["draft"] is None, n)
            check("it comes with why it needs them, and the messages around it", n["why"] and [m["text"] for m in n["chat"]] == ["I have two tickets", "Are you coming tonight?"], n)
            both = await asyncio.gather(*(call("POST", f"/api/notifications/{nid}/reply-draft", {}) for _ in range(2)))
            block = both[0][1].get("block") or {}
            check("written once, whoever asks, by a call of the user's own", len(asked) == 1 and asked[0][1] and [s for s, _ in both] == [200, 200] and both[1][1]["block"] == block, both)
            ask = asked[0][0]
            check("from what the phone showed, for that app, and nothing looked up by the name they chose", ask.channel == "Pics" and ask.to == "Maya" and ask.register == "chat"
                  and ask.thread == (("Maya", "I have two tickets"), ("Maya", "Are you coming tonight?")) and not ask.facts and not ask.own, ask)
            check("the block names the notification, not a question", block["notification_id"] == nid and "loop_id" not in block and block["to"] == "Maya" and block["app"] == "Pics"
                  and [o["label"] for o in block["options"]] == ["Yes", "No"], block)
            status, n = await call("GET", f"/api/notifications/{nid}")
            check("it is there the next time", n["draft"] == block)
            page = json.loads(json.dumps(n))
            fresh = {"notification": {**page, "posted_at": "2026-12-26T09:00:00+00:00", "draft": {**page["draft"], "made_at": "2026-12-26T12:00:00.000+00:00"}}}
            if os.environ.get("WRITE_WEB_FIXTURE"):
                FIXTURE.write_text(json.dumps(fresh, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            check("fixture: tests/fixtures/notification_web.json is this page (WRITE_WEB_FIXTURE=1 rewrites it)", json.loads(FIXTURE.read_text(encoding="utf-8")) == fresh, fresh)
            shown, waiting = day()
            check("the day's card has it too", shown[f"notif:{nid}"]["notification"]["draft"] == block and shown[f"notif:{nid}"]["notification"]["suggest"] == "auto", shown)
            options[:] = ["See you there"]
            status, out = await call("POST", f"/api/notifications/{nid}/reply-draft", {"another": True})
            check("another one takes its place", out["block"]["options"] == [{"label": "Yes", "text": "See you there"}] and len(asked) == 2 and asked[1][0].intent == drafts.ANOTHER, out)
            options.clear()
            status, out = await call("POST", f"/api/notifications/{nid}/reply-draft", {"another": True})
            check("none came out: said, and the one there is stays", status == 503 and out["error"] and (await call("GET", f"/api/notifications/{nid}"))[1]["draft"], out)
            options[:] = ["Sure, at eight", "Not today, sorry"]

            # --- One message, one card ----------------------------------------------------
            check("a message with a card of its own is not in Waiting on you as well", waiting is None and loops.counts(ROBIN)["waiting_on_me"] == 1, waiting)
            status, out = await call("POST", "/api/now/act", {"id": f"notif:{nid}", "action": "snooze", "args": {"minutes": 60}})
            check("put off, it does not come back as a question", day()[1] is None and status == 200, out)
            await take_back(out)
            status, out = await call("POST", "/api/now/act", {"id": f"notif:{nid}", "action": "dismiss", "args": {}})
            loop = one("phone_loops", "source_id", "n1")
            check("dismissed, its question goes with it", loop["state"] == "dismissed" and day()[1] is None, loop)
            await take_back(out)
            check("Undo brings both back", one("phone_loops", "source_id", "n1")["state"] == "open" and one("notifications", "id", nid)["status"] == "active")
            status, out = await call("POST", "/api/notifications/status", {"ids": [nid], "status": "dismissed"})
            gone = one("phone_loops", "source_id", "n1")["state"]
            await take_back(out)
            check("so from the Inbox", gone == "dismissed" and one("phone_loops", "source_id", "n1")["state"] == "open")

            # --- Replied ------------------------------------------------------------------
            check("another user's: 404, nothing changes", (await call("POST", f"/api/notifications/{nid}/replied", {"text": "x"}, GAL))[0] == 404
                  and (await call("POST", f"/api/notifications/{nid}/reply-draft", {}, GAL))[0] == 404 and one("notifications", "id", nid)["status"] == "active")
            status, out = await call("POST", f"/api/notifications/{nid}/replied", {"text": "See you there!"})
            loop = one("phone_loops", "source_id", "n1")
            check("replied with its own button: it leaves the list and its question is answered", status == 200 and out["device_keys"] == [f"key-{nid}"]
                  and one("notifications", "id", nid)["status"] == "dismissed" and (loop["state"], loop["closed_by"]) == ("done", "reply"), (out, loop))
            check("the writer learns what was sent", told == [(ROBIN.id, "d2", "See you there!")], told)
            check("nothing is suggested to it any more", (await call("GET", f"/api/notifications/{nid}"))[1]["suggest"] == ""
                  and (await call("POST", f"/api/notifications/{nid}/reply-draft", {}))[0] == 409)

            nid = add("n2", "Did you get it?", sender="Tom")
            with patch.object(push, "send", lambda *a, **k: asyncio.sleep(0, True)):
                req = await actions.request_action(ROBIN, nid, "Reply", "Yes, thanks")
                like = await actions.request_action(ROBIN, add("n3", "Look at this", sender="Noa"), "Like")
            actions.finish_request(ROBIN, req["id"], True)
            actions.finish_request(ROBIN, like["id"], True)
            check("a reply sent from the web settles it too; another button does not", one("notifications", "id", nid)["status"] == "dismissed"
                  and not one("phone_loops", "source_id", nid).get("state") in ("open", "snoozed") and one("notifications", "id", "n3")["status"] == "active")

            # --- When there is none ---------------------------------------------------------
            async def offered(n: str) -> str:
                return (await call("GET", f"/api/notifications/{n}"))[1]["suggest"]
            check("a group, and what does not need them: when they tap for one", await offered(add("g", "Maya: who is in?", conversation="Trip", group=1)) == "ask"
                  and await offered(add("c", "nice one", bucket="normal")) == "ask")
            await call("POST", "/api/notifications/g/reply-draft", {})
            check("a group is written to as a group", asked[-1][0].register == "group" and asked[-1][0].to == "Trip" and asked[-1][0].thread == (("Maya", "who is in?"),), asked[-1])
            check("its app takes no reply: none", await offered(add("b", "Hi", acts=[{"title": "Open", "reply": False}])) == "")
            check("swiped off the phone, still waiting: suggested, for the client to copy", await offered(add("r", "Hi", removed=clock.now().isoformat())) == "auto")
            store.update(ROBIN, "phone", settings={**store.get(ROBIN, "phone").settings, "prepare_answers": False})
            check("with Prepare answers off: none", await offered("g") == "" and (await call("POST", "/api/notifications/g/reply-draft", {}))[0] == 409)
            await events.drain()

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


asyncio.run(main())
