"""What Dana did (core/action_log.py, GET /api/actions/log): write tools run outside a chat turn and every approval, per user.

Run: bin/test test_action_log  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/action_log_web.json)

Robin (admin) and Gal have the tasks addon, Maya does not. Checked on the real
registry, runs and session runner (the model's resume is stubbed): a write tool
run outside a turn is logged with its words, why ``background``, outcome and
undo (collected by an outer ``undo.collect`` too), a read-only one and one in a
chat turn (``turn``, a run) are not, ``because`` names the why (innermost
wins, a run started inside one keeps it), a raising call is logged failed and
re-raised, the undo leaves the row once used; approvals asked in a chat turn
(``handle_agent_result``) and answered (approve with the result and undo,
deny, dropped) with where; answering twice or another user's row does
nothing; the API's filters, search and cursor, each user sees only their own,
400 for unknown filters; the retention (admin only, range, env fixed) prunes
old rows; the wire fixture for the Android app.
"""

import asyncio
import datetime
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("action_log_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"  # the wire's offsets are the server zone's
os.environ["API_TOKEN"] = "action-log-test-env-token"  # a test value: a headless install
os.environ.pop("ACTION_LOG_DAYS", None)
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import db, users  # noqa: E402

db.migrate()
users.bootstrap()

from core import access, action_log, actions_api, devices, runs, session, session_runner, undo  # noqa: E402
from core.agent import AgentOrchestrator  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from core.addons import registry, store  # noqa: E402
from addons.tasks.groups import ensure_default_groups_for_everyone  # noqa: E402
import addons.tasks.titles as task_titles  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "action_log_web.json"
results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


async def _emoji(title):
    return "📝"


async def _group(title, groups):
    return "General"


task_titles.get_fitting_emoji_ai = _emoji
task_titles.get_fitting_group_ai = _group

ROBIN = users.create("Robin", access.ADMIN)
GAL = users.create("Gal")
MAYA = users.create("Maya")
for _u in (ROBIN, GAL):
    store.connect(_u, "tasks")
ensure_default_groups_for_everyone()
TOKENS = {u.id: devices.create(u, "phone")[0] for u in (ROBIN, GAL, MAYA)}


def auth(user) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[user.id]}"}


async def tool(user, name: str, args: Dict[str, Any]) -> Any:
    """Run a tool as its callers do: with the user current."""
    with users.acting_as(user):
        return await registry.execute(user, name, args)


def rows(user) -> List[Dict[str, Any]]:
    return action_log.entries(user, limit=200)[0]


def wipe() -> None:
    with get_db_connection() as conn:
        conn.execute("DELETE FROM action_log")
        conn.commit()


async def test_logged() -> None:
    wipe()
    with undo.collect() as outer:
        out = await tool(ROBIN, "add_task", {"title": "Water the plants"})
    log = rows(ROBIN)
    e = log[0] if log else {}
    check("outside a turn: a write tool is logged with its words, why background, done and its undo",
          len(log) == 1 and e["kind"] == "action" and e["tool"] == "add_task"
          and e["title"] == "Add the reminder \u2018\u2068Water the plants\u2069\u2019" and e["why"] == {"kind": "background"}
          and e["outcome"] == "done" and e["result"] == str(out)[:300] and e.get("undo", {}).get("id")
          and e["at"].endswith("+02:00"), log)
    check("an outer undo.collect still gets the undo", [u["id"] for u in outer] == [e.get("undo", {}).get("id")],
          (outer, e))

    await tool(ROBIN, "list_tasks", {})
    check("a read-only tool is not logged", len(rows(ROBIN)) == 1)

    with action_log.turn():
        await tool(ROBIN, "add_task", {"title": "Asked in chat"})
    check("in a chat turn: not logged", len(rows(ROBIN)) == 1)

    with action_log.because("watch", "w-1", "Plants"):
        await tool(ROBIN, "add_task", {"title": "From a watch"})
        with action_log.turn():  # a run the watch starts keeps the watch's why
            await tool(ROBIN, "add_task", {"title": "From the watch's run"})
    with action_log.turn():
        with action_log.because("shortcut", "sc-1", "lights off"):
            await tool(ROBIN, "add_task", {"title": "From a phrase"})
    log = rows(ROBIN)
    check("because: the why with its ref and label; a turn inside keeps it; inside a turn it wins",
          [(x["why"].get("kind"), x["why"].get("ref"), x["why"].get("label")) for x in log[:3]]
          == [("shortcut", "sc-1", "lights off"), ("watch", "w-1", "Plants"), ("watch", "w-1", "Plants")], log[:3])

    async def body() -> None:
        await tool(ROBIN, "add_task", {"title": "In a chat run"})

    run = runs.runs.start(ROBIN, "s-chat", "message", body)
    await run.task
    check("a run is a chat turn: its writes are not logged", len(rows(ROBIN)) == 4)
    with action_log.because("watch", "w-2", "Bins"):
        run = runs.runs.start(ROBIN, "s-watch", "message", body)
    await run.task
    check("a run a watch started keeps the watch's why", rows(ROBIN)[0]["why"].get("ref") == "w-2", rows(ROBIN)[0])

    try:
        await tool(ROBIN, "add_task", {"nope": 1})
        raised = False
    except TypeError:
        raised = True
    e = rows(ROBIN)[0]
    check("a raising call: re-raised and logged failed with the error", raised and e["outcome"] == "failed"
          and e["result"].startswith("Error:"), e)

    first = next(x for x in rows(ROBIN) if x["title"] == "Add the reminder \u2018\u2068Water the plants\u2069\u2019")
    with users.acting_as(ROBIN):
        await undo.run(first["undo"]["id"])
    again = action_log.get(ROBIN, first["id"])
    check("once undone the row stays, without its undo", again is not None and "undo" not in again, again)
    check("rows are each user's own: Gal sees none, nor Robin's row by id", rows(GAL) == []
          and action_log.get(GAL, first["id"]) is None)


class StubAgent(AgentOrchestrator):
    async def resume_run(self, **kwargs):
        return "Done.", [{"role": "assistant", "content": "Done."}]


async def test_approvals() -> None:
    wipe()
    session_runner.set_agent(StubAgent(model="gemini/server-default"))
    sid = "s-approve"
    session.create_new_session_db(ROBIN.id, sid)

    def suspended(title: str) -> Dict[str, Any]:
        return {"status": "pending_approval", "messages": [{"role": "user", "content": "x"}], "new_entries": [],
                "iteration": 1, "pending_tool_calls": [], "tool_name": "add_task", "tool_args": {"title": title},
                "tool_call_id": "c1"}

    with action_log.turn():
        await session_runner.handle_agent_result(ROBIN, sid, suspended("Call the plumber"), False, "x")
    pending = session.get_pending(ROBIN.id, sid)
    e = action_log.get(ROBIN, pending.get("log_id", "")) or {}
    check("asked in a chat turn: an approval row, asked, why chat with the session",
          e.get("kind") == "approval" and e.get("outcome") == "asked" and e.get("tool") == "add_task"
          and e.get("title") == "Add the reminder \u2018\u2068Call the plumber\u2069\u2019"
          and e.get("why") == {"kind": "chat", "ref": sid, "label": "Chat"} and "answered_at" not in e, e)
    check("another user cannot answer it", not action_log.approval_answered(GAL, e.get("id"), "approved"))

    with users.acting_as(ROBIN), action_log.turn():  # as its run does
        await session_runner.resume_agent_background(ROBIN, sid, "approve", device="web")
    e = action_log.get(ROBIN, e["id"])
    check("approved: when, where, what it returned and its undo; the call is not logged again",
          e["outcome"] == "approved" and e["surface"] == "web" and e.get("answered_at")
          and "Call the plumber" in e.get("result", "") and e.get("undo", {}).get("id")
          and len(rows(ROBIN)) == 1, (e, rows(ROBIN)))
    check("answering twice does nothing", not action_log.approval_answered(ROBIN, e["id"], "denied")
          and action_log.get(ROBIN, e["id"])["outcome"] == "approved")

    with action_log.turn():
        await session_runner.handle_agent_result(ROBIN, sid, suspended("Fix the gate"), False, "x")
        await session_runner.resume_agent_background(ROBIN, sid, "deny", device="telegram")
    e = rows(ROBIN)[0]
    check("denied: no result, nothing done", e["outcome"] == "denied" and e["surface"] == "telegram"
          and "result" not in e and "undo" not in e, e)

    with action_log.because("watch", "w-3", "Rent"):
        await session_runner.handle_agent_result(ROBIN, sid, suspended("Pay the rent"), False, "x")
    session_runner._drop_unanswered_prompt(ROBIN, sid, "phone")
    e = rows(ROBIN)[0]
    check("asked in a watch's run: why watch; dropped by a new message: no answer",
          e["why"] == {"kind": "watch", "ref": "w-3", "label": "Rent"} and e["outcome"] == "no_answer"
          and e["surface"] == "phone", e)


async def test_api(client) -> None:
    wipe()
    with action_log.because("watch", "w-1", "Plants"):
        for i in range(5):
            await tool(ROBIN, "add_task", {"title": f"Plant {i}"})
    with action_log.because("job", "tasks.triggers", "tasks.triggers"):
        await tool(ROBIN, "add_task", {"title": "Bins out"})
    action_log.approval_asked(ROBIN, "add_task", {"title": "Asked"}, action_log.Why("chat", "main", "Chat"))
    await tool(GAL, "add_task", {"title": "Gal's own"})

    r = await client.get("/api/actions/log", headers=auth(ROBIN))
    body = await r.json()
    check("GET: the caller's rows newest first, the retention, the admin may change it",
          r.status == 200 and [x["title"] for x in body["entries"]][:2] == ["Add the reminder \u2018\u2068Asked\u2069\u2019",
                                                                           "Add the reminder \u2018\u2068Bins out\u2069\u2019"]
          and len(body["entries"]) == 7 and body["next"] is None and body["retention_days"] == 180
          and body["can_change_retention"] is True, body)
    r = await client.get("/api/actions/log", headers=auth(GAL))
    body = await r.json()
    check("GET: Gal sees only hers, and may not change the retention",
          [x["title"] for x in body["entries"]] == ["Add the reminder \u2018\u2068Gal's own\u2069\u2019"]
          and body["can_change_retention"] is False, body)
    r = await client.get("/api/actions/log", headers=auth(MAYA))
    check("GET: a user without the tasks addon sees an empty log", (await r.json())["entries"] == [])

    async def titles(**q) -> Tuple[List[str], Any]:
        r = await client.get("/api/actions/log", headers=auth(ROBIN), params=q)
        b = await r.json()
        return [x["title"] for x in b["entries"]], b["next"]

    got, _ = await titles(kind="approval")
    check("filter kind", got == ["Add the reminder \u2018\u2068Asked\u2069\u2019"], got)
    got, _ = await titles(why="job")
    check("filter why", got == ["Add the reminder \u2018\u2068Bins out\u2069\u2019"], got)
    got, _ = await titles(outcome="asked")
    check("filter outcome", got == ["Add the reminder \u2018\u2068Asked\u2069\u2019"], got)
    got, _ = await titles(q="plants")
    check("search: the why's label too", len(got) == 5, got)
    got, _ = await titles(q="Plant 3")
    check("search: words in the title", got == ["Add the reminder \u2018\u2068Plant 3\u2069\u2019"], got)
    got, _ = await titles(q="100%_")
    check("search: % and _ are plain characters", got == [], got)
    page1, cursor = await titles(limit=4)
    page2, end = await titles(limit=4, before=cursor)
    check("cursor: pages of 4 cover every row once", len(page1) == 4 and len(page2) == 3 and end is None
          and not set(page1) & set(page2), (page1, page2))
    for q in ({"kind": "nope"}, {"why": "nope"}, {"outcome": "nope"}, {"before": "garbage"}, {"limit": "x"}):
        r = await client.get("/api/actions/log", headers=auth(ROBIN), params=q)
        check(f"400 for a bad filter {q}", r.status == 400 and "error" in await r.json())

    r = await client.put("/api/actions/log/settings", headers=auth(GAL), json={"retention_days": 30})
    check("retention: a member gets 403", r.status == 403)
    for bad in (3, 99999, "30", True, None):
        r = await client.put("/api/actions/log/settings", headers=auth(ROBIN), json={"retention_days": bad})
        check(f"retention: {bad!r} refused", r.status == 400)
    old = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=40)).isoformat(timespec="microseconds")
    with get_db_connection() as conn:
        conn.execute("UPDATE action_log SET at = ? WHERE title LIKE '%Plant 0%' OR title LIKE '%Gal%'", (old,))
        conn.commit()
    r = await client.put("/api/actions/log/settings", headers=auth(ROBIN), json={"retention_days": 30})
    check("retention: the admin sets 30 days, older rows of everyone go at once",
          r.status == 200 and (await r.json())["retention_days"] == 30 and action_log.retention_days() == 30
          and len(rows(ROBIN)) == 6 and rows(GAL) == [], rows(GAL))
    os.environ["ACTION_LOG_DAYS"] = "90"
    r = await client.get("/api/actions/log", headers=auth(ROBIN))
    b = await r.json()
    r2 = await client.put("/api/actions/log/settings", headers=auth(ROBIN), json={"retention_days": 60})
    check("retention: ACTION_LOG_DAYS wins and fixes it", b["retention_days"] == 90
          and b["can_change_retention"] is False and r2.status == 400)
    os.environ.pop("ACTION_LOG_DAYS")
    r = await client.get("/api/actions/log")
    check("no token → 401", r.status == 401)


def fixture_payload() -> Dict[str, Any]:
    """Three hand-made rows of a made-up user, as GET /api/actions/log sends them."""
    user = users.create("Fixture")
    base = datetime.datetime(2026, 12, 5, 7, 30, 0, tzinfo=datetime.timezone.utc)
    with users.acting_as(user):
        live_undo = undo.record("Added “Take the bins out”", lambda: None, source="fixture")
    made = [
        ("a" * 32, base, "action", "add_task", "Add the reminder “Take the bins out”", "Due: 2026-12-05",
         ("watch", "w-7", "Bins on Thursday"), "done", "Added “Take the bins out” (ID: t-1).", "", None,
         [live_undo]),
        ("b" * 32, base + datetime.timedelta(minutes=5), "approval", "send_whatsapp_message",
         "Send a WhatsApp message to Gal", "Message: On my way", ("chat", "main", "Chat"), "denied", "", "web",
         base + datetime.timedelta(minutes=6), []),
        ("c" * 32, base + datetime.timedelta(minutes=9), "approval", "Bash", "Bash: bin/test --changed",
         "Bash: bin/test --changed\nIn /home/robin/projects/site", ("agent", "claude:s-1", "Claude Code · site"),
         "approved", "", "live", base + datetime.timedelta(minutes=10), []),
    ]
    with get_db_connection() as conn:
        conn.execute("DELETE FROM action_log WHERE user_id = ?", (user.id,))
        for (eid, at, kind, tool, title, detail, why, outcome, result, surface, answered, undos) in made:
            conn.execute("INSERT INTO action_log (id, user_id, at, kind, tool, title, detail, why_kind, why_ref, "
                         "why_label, outcome, result, surface, answered_at, undo) VALUES "
                         "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (eid, user.id, at.isoformat(timespec="microseconds"), kind, tool, title, detail, *why, outcome,
                          result, surface, answered.isoformat(timespec="microseconds") if answered else None,
                          json.dumps(undos)))
        conn.commit()
    entries, cursor = action_log.entries(user)
    for e in entries:  # the undo id is random: a fixed one stands for it
        if "undo" in e:
            e["undo"]["id"] = "0123456789ab"
    return {"entries": entries, "next": cursor, "retention_days": 180, "can_change_retention": True}


def test_fixture() -> None:
    data = fixture_payload()
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    on_disk = json.loads(FIXTURE.read_text(encoding="utf-8"))
    check("fixture: tests/fixtures/action_log_web.json is what the API gives (WRITE_WEB_FIXTURE=1 rewrites it)",
          on_disk == data, data)
    a, b, c = data["entries"][::-1]
    check("wire: times in the server's zone, the undo while it is valid, no empty fields or nulls",
          a["at"] == "2026-12-05T09:30:00+02:00" and a["undo"] == {"id": "0123456789ab",
                                                                   "label": "Added “Take the bins out”"}
          and "surface" not in a and "answered_at" not in a and b["answered_at"] == "2026-12-05T09:36:00+02:00"
          and "result" not in b and c["why"] == {"kind": "agent", "ref": "claude:s-1", "label": "Claude Code · site"}
          and all(v is not None for e in data["entries"] for v in e.values()), data)


async def main() -> None:
    await test_logged()
    await test_approvals()
    app = web.Application()
    setup_auth(app)
    actions_api.setup(app)
    async with TestClient(TestServer(app)) as client:
        await test_api(client)
    test_fixture()


asyncio.run(main())
passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
