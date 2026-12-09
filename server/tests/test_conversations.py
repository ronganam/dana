"""The conversation list every client reads (core/conversations.py, ``GET /api/conversations``): the shared thread first, then every session from any device newest first, empty ones hidden, what each waits for, where it came from, paging, and the wire fixture (tests/fixtures/conversations_web.json).

Run: bin/test test_conversations  (WRITE_WEB_FIXTURE=1 rewrites the fixture from the code)

Robin has the thread and sessions from the web, Telegram, the app, a chat opened from a call,
a watch rule's agent run and an unused "New Chat"; Gal has one session of her own.
"""

import asyncio
import json
import os
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("conversations")

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import conversations, db, sessions_api, thread, users  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402

db.migrate()
users.bootstrap()

FIXTURE = testenv.FIXTURES / "conversations_web.json"
results: List[Tuple[str, bool]] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
assert ROBIN is not None
GAL = users.create("Gal")
AUTH = {u.id: {"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ROBIN, GAL)}


def put_session(user: users.User, sid: str, *, title: str = "", history: Any = (), status: str = "idle",
                pending: Any = None, context: Any = None, updated: str = "2026-12-01 09:00:00") -> None:
    with get_db_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO sessions (user_id, session_id, history, pending_approval, status, title, "
            "debug_info, context, updated_at) VALUES (?, ?, ?, ?, ?, ?, '{}', ?, ?)",
            (user.id, sid, json.dumps(list(history)), json.dumps(pending) if pending is not None else None, status,
             title, json.dumps(context) if context is not None else None, updated))
        conn.commit()


def seed() -> None:
    # The thread: Robin asked from the watch, Dana answered; a later spoken aside Dana ignored.
    thread.append(ROBIN.id, [{"role": "user", "content": "What's on tomorrow?"}], device="watch", ts=1796374800.0)
    thread.append(ROBIN.id, [{"role": "assistant", "content": "Dentist at 9:30 and   lunch with Maya."}],
                  device="watch", ts=1796374805.0)
    thread.append(ROBIN.id, [{"role": "user", "content": "turn it down", "ignored": True}], device="phone",
                  ts=1796374900.0)
    put_session(ROBIN, "main", title="Dana", updated="2026-12-04 09:00:00")
    # A long web chat that got stuck: its last reply cut, its first question the title.
    put_session(ROBIN, "web_k3j9x2qa", title="New Chat", updated="2026-12-05 18:20:00", history=[
        {"role": "user", "content": "Plan the trip to the north for the weekend"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "web_search", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "[]"},
        {"role": "assistant", "content": "Here is a plan: " + "drive up early, " * 12},
    ], status="iterations_exceeded", pending={"status": "iterations_exceeded", "messages": []})
    # A Telegram chat waiting for an approval.
    put_session(ROBIN, "tg_4242", title="", updated="2026-12-06 08:00:00", history=[
        {"role": "user", "content": "Tell Gal I'm late"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c2", "type": "function", "function": {"name": "send_whatsapp_message",
                                                          "arguments": "{\"chat\": \"Gal\", \"text\": \"Running late\"}"}}]},
    ], status="waiting_approval", pending={"status": "pending_approval", "tool_name": "send_whatsapp_message",
                                           "tool_args": {"chat": "Gal", "text": "Running late"},
                                           "tool_call_id": "c2"})
    # A chat opened from a call, left "running" by a restart.
    put_session(ROBIN, "6f1c2b9e-1111-4222-8333-944455556666", title="Call with Maya", updated="2026-12-03 12:00:00",
                history=[{"role": "user", "content": "What did Maya ask for?"}], status="running",
                context={"kind": "call", "ref_id": "call-1", "title": "Call with Maya"})
    # A watch rule's agent run asking which list.
    put_session(ROBIN, "watch-7", title="👀 Rent reminders", updated="2026-12-02 07:00:00",
                history=[{"role": "user", "content": "The landlord wrote about the rent"}],
                status="awaiting_selection", pending={"prompt": "Which list?", "options": [{"label": "Home"}]})
    # Raycast, an older one.
    put_session(ROBIN, "raycast-mx1-abc", title="Regex help", updated="2026-11-20 10:00:00",
                history=[{"role": "user", "content": "A regex for dates"}, {"role": "assistant", "content": "\\d{4}-\\d{2}"}])
    # Unused: nothing to read or continue.
    put_session(ROBIN, "0a0a0a0a-0000-4000-8000-000000000000", title="New Chat", updated="2026-12-07 10:00:00")
    put_session(ROBIN, "web_empty", title="", updated="2026-12-07 11:00:00", history=[])
    # Gal's own.
    put_session(GAL, "web_gal1", title="Gal's plans", updated="2026-12-08 10:00:00",
                history=[{"role": "user", "content": "Gift ideas"}])


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    sessions_api.setup(app)
    return app


def test_list() -> None:
    data = conversations.list_conversations(ROBIN)
    items = data["conversations"]
    ids = [c["session_id"] for c in items]
    check("the thread first, then the sessions newest first; empty ones and Gal's not listed",
          ids == ["main", "tg_4242", "web_k3j9x2qa", "6f1c2b9e-1111-4222-8333-944455556666", "watch-7",
                  "raycast-mx1-abc"] and not data["has_more"], ids)
    by = {c["session_id"]: c for c in items}
    main, web_chat, tg = by["main"], by["web_k3j9x2qa"], by["tg_4242"]
    check("thread: its latest words (the ignored aside skipped), updated at the last message",
          main["thread"] and main["snippet"] == "Dentist at 9:30 and lunch with Maya." and main["last_from"] == "dana"
          and main["updated_at"] == "2026-12-04T09:01:40Z", main)
    check("an untitled chat takes its first question; what each waits for; a stale 'running' reads idle",
          web_chat["title"] == "Plan the trip to the north for the weekend" and web_chat["waiting"]["kind"] == "steps"
          and tg["needs_you"] and tg["waiting"]["kind"] == "approval" and tg["waiting"]["title"]
          and by["watch-7"]["waiting"] == {"kind": "selection", "title": "Which list?"}
          and by["6f1c2b9e-1111-4222-8333-944455556666"]["status"] == "idle", items)
    check("sources by id", [by[i]["source"] for i in ids] == ["thread", "telegram", "web", "context", "watches", "raycast"]
          and conversations.source_of("1b2c") == "app")
    page2 = conversations.list_conversations(ROBIN, limit=2, offset=2)
    check("paging: the thread only on the first page",
          [c["session_id"] for c in page2["conversations"]] == ["6f1c2b9e-1111-4222-8333-944455556666", "watch-7"]
          and page2["has_more"])


def test_fixture() -> None:
    data = conversations.list_conversations(ROBIN)
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    on_disk = json.loads(FIXTURE.read_text(encoding="utf-8"))
    check("fixture: tests/fixtures/conversations_web.json is what the list gives (WRITE_WEB_FIXTURE=1 rewrites it)",
          on_disk == data)


async def test_api() -> None:
    async with TestClient(TestServer(build_app())) as c:
        r = await c.get("/api/conversations", headers=AUTH[GAL.id])
        check("GET /api/conversations: the caller's own list",
              r.status == 200 and [x["session_id"] for x in (await r.json())["conversations"]] == ["main", "web_gal1"])
        r = await c.get("/api/conversations?limit=x", headers=AUTH[ROBIN.id])
        check("GET /api/conversations: a bad limit → 400", r.status == 400)
        r = await c.get("/api/sessions", headers=AUTH[ROBIN.id])
        old = await r.json()
        check("GET /api/sessions: unchanged, a bare list (empty ones too)",
              isinstance(old, list) and "web_empty" in {s["session_id"] for s in old})


seed()
test_list()
test_fixture()
asyncio.run(test_api())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
raise SystemExit(1 if failed else 0)
