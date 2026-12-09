"""The browser add-on (docs/browser.md) against a fake worker and a scripted model: tasks
and the sub-agent loop, the ask modes (never / auto / always, lowered while waiting),
approvals from the API, the chat (browser_continue's card rule) and the live activity,
handing the browser to the user and back, the live view proxy (frames, Dana's messages,
input only while the user has control), profiles and settings, isolation between users
(another user's ids 404, no addon 403), turning it off, and the wire fixture's shape
(tests/fixtures/browser_web.json).

Run: bin/test test_browser
"""

import asyncio
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
DB_PATH = testenv.isolate("browser_test")
os.environ["API_TOKEN"] = "browser-test-env-token"  # a test value: the first admin's token
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, str(testenv.SERVER))

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, live, paths, runs, usage, users
db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap
addons_bootstrap.bootstrap()

from core.auth import setup_auth
from core.addons import registry, store as addon_store
from addons.browser import agent, api, sessions, store, worker

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


ADMIN = users.first_admin()
BOB = users.create("Robin", telegram_ids=[222])
CARL = users.create("Gal", telegram_ids=[333])  # no browser
for who in (ADMIN, BOB):
    addon_store.connect(who, "browser")
TOKENS = {u.id: users.issue_token(u.id, f"test {u.name}")[0] for u in (ADMIN, BOB, CARL)}


def h(user) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[user.id]}"}


# --- The fake worker --------------------------------------------------------------------------

class FakeWorker:
    """The worker's HTTP + WS contract (docs/browser.md, "The worker"), recording what it was asked."""

    def __init__(self) -> None:
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.acts: List[Tuple[str, Dict[str, Any]]] = []
        self.inputs: List[Dict[str, Any]] = []
        self.created: List[Dict[str, Any]] = []
        self.bad_keys = 0
        self.slow_snapshots = 0  # the next n snapshots answer only after Dana stopped waiting
        self.runner: Optional[web.AppRunner] = None

    def _ok(self, request: web.Request) -> bool:
        good = request.headers.get(worker.KEY_HEADER) == worker.key()
        self.bad_keys += 0 if good else 1
        return good

    def page(self, sid: str) -> Dict[str, Any]:
        url = self.sessions[sid]["url"]
        return {"url": url, "title": f"Title of {url}", "loading": False,
                "tabs": [{"id": "t1", "url": url, "title": f"Title of {url}", "active": True}]}

    async def start(self) -> str:
        app = web.Application()
        app.router.add_get("/sessions", self.list)
        app.router.add_post("/sessions", self.create)
        app.router.add_delete("/sessions/{id}", self.delete)
        app.router.add_get("/sessions/{id}/snapshot", self.snapshot)
        app.router.add_get("/sessions/{id}/text", self.text)
        app.router.add_get("/sessions/{id}/screenshot", self.screenshot)
        app.router.add_post("/sessions/{id}/act", self.act)
        app.router.add_get("/sessions/{id}/view", self.view)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{port}"

    def info(self, sid: str) -> Dict[str, Any]:
        s = self.sessions[sid]
        return {"id": sid, "owner": s["owner"], "profile_dir": s["profile_dir"], "lan": s["lan"],
                "viewport": s["viewport"], "page": self.page(sid), "created_at": "2026-12-08T09:00:00+02:00"}

    async def list(self, request):
        if not self._ok(request):
            return web.json_response({"error": "bad_key"}, status=401)
        return web.json_response({"sessions": [self.info(i) for i in self.sessions]})

    async def create(self, request):
        if not self._ok(request):
            return web.json_response({"error": "bad_key"}, status=401)
        body = await request.json()
        self.created.append(body)
        self.sessions[body["id"]] = {**body, "url": "about:blank"}
        return web.json_response(self.info(body["id"]))

    async def delete(self, request):
        self.sessions.pop(request.match_info["id"], None)
        return web.json_response({"ok": True})

    async def snapshot(self, request):
        sid = request.match_info["id"]
        if self.slow_snapshots:
            self.slow_snapshots -= 1
            await asyncio.sleep(worker.READ_TIMEOUT + 1)
        return web.json_response({"page": self.page(sid), "dialog": None,
                                  "snapshot": f"- heading \"{self.sessions[sid]['url']}\" [ref=e1]\n"
                                              "- button \"Place order\" [ref=e2]\n- textbox \"Search\" [ref=e3]"})

    async def text(self, request):
        return web.json_response({"page": self.page(request.match_info["id"]), "text": "Open 06:00-21:00"})

    async def screenshot(self, request):
        return web.Response(body=b"\xff\xd8fakejpeg", content_type="image/jpeg")

    async def act(self, request):
        sid = request.match_info["id"]
        body = await request.json()
        self.acts.append((sid, body))
        if body.get("action") == "navigate":
            self.sessions[sid]["url"] = body["url"]
        if body.get("ref") == "e99":
            return web.json_response({"ok": False, "message": "No element e99: take a new snapshot",
                                      "page": self.page(sid)})
        return web.json_response({"ok": True, "page": self.page(sid)})

    async def view(self, request):
        sid = request.match_info["id"]
        if not self._ok(request) or sid not in self.sessions:
            return web.json_response({"error": "not_found"}, status=404)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "viewport", "width": 1280, "height": 800})
        await ws.send_bytes(b"\xff\xd8frame-1")
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                self.inputs.append(json.loads(msg.data))
        return ws


FAKE = FakeWorker()


# --- The scripted model -------------------------------------------------------------------------

class Msg:
    def __init__(self, content: str = "", calls: Optional[List[Tuple[str, Dict[str, Any]]]] = None) -> None:
        self.data: Dict[str, Any] = {"role": "assistant", "content": content}
        if calls:
            self.data["tool_calls"] = [{"id": f"c{i}-{name}", "type": "function",
                                        "function": {"name": name, "arguments": json.dumps(args)}}
                                       for i, (name, args) in enumerate(calls)]

    def model_dump(self, exclude_none: bool = False) -> Dict[str, Any]:
        return dict(self.data)


SCRIPT: List[Msg] = []
SEEN: List[List[Dict[str, Any]]] = []
# The conversation each sub-agent call counted for (usage.conversation()).
COUNTED: List[str] = []


async def scripted(messages, tools, *, purpose, ref="", source="", **kwargs):
    assert purpose == "browser_agent"
    SEEN.append(messages)
    COUNTED.append(usage.conversation())
    if not SCRIPT:
        return Msg(calls=[("finish", {"result": "Nothing more to do."})])
    return SCRIPT.pop(0)


agent.llm.complete_tools = scripted


def say(*steps: Msg) -> None:
    SCRIPT.clear()
    SCRIPT.extend(steps)


def call(name: str, **args: Any) -> Msg:
    return Msg(calls=[(name, args)])


async def until(cond, timeout: float = 10.0) -> bool:
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if cond():
            return True
        await asyncio.sleep(0.01)
    return bool(cond())


async def tool(who, name: str, **args) -> str:
    with users.acting_as(who):
        return str(await registry.execute(who, name, args))


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    api.setup(app)
    from core import live_api
    live_api.setup(app)
    return app


# --- Tests --------------------------------------------------------------------------------------

async def test_never(client: TestClient) -> None:
    say(call("navigate", url="https://pool.example", what="Open pool.example", commits=False),
        call("read_text"),
        call("finish", result="Open 06:00-21:00."))
    out = await tool(ADMIN, "browse", task="Opening hours of the pool", ask="never")
    check("browse (never): finishes and returns the result", "done" in out and "Open 06:00-21:00." in out, out)
    acts = [b for _, b in FAKE.acts]
    check("the worker was asked to navigate", {"action": "navigate", "url": "https://pool.example"} in acts, acts)
    created = FAKE.created[-1]
    check("a persistent session in the user's first profile, with LAN on by default",
          created["profile_dir"].startswith(f"profiles/{ADMIN.id}/") and created["lan"] is True
          and created["owner"]["user"] == ADMIN.id, created)
    check("the worker key is the one Dana wrote (mode 600)", FAKE.bad_keys == 0
          and oct(worker.key_file().stat().st_mode & 0o777) == "0o600")
    first = SEEN[0]
    check("the sub-agent reads the page framed as untrusted, with refs",
          "UNTRUSTED_TEXT" in first[1]["content"] and "[ref=e2]" in first[1]["content"])
    later = SEEN[-1]
    framed = [m for m in later if m.get("role") == "tool" and "UNTRUSTED_TEXT" in str(m.get("content"))]
    removed = [m for m in later if "older page content removed" in str(m.get("content"))]
    check("older page snapshots are cut from the context, the newest stays", len(framed) == 1 and removed,
          [str(m.get("content"))[:60] for m in later])
    rows = store.recent_tasks(ADMIN)
    check("the task is stored done with its steps", rows and rows[0]["status"] == "done"
          and any(s["text"] == "Open pool.example" for s in rows[0]["steps"]), rows[:1])
    key = f"task-{rows[0]['id']}"
    check("its live activity ended (with a final)", live.get(ADMIN, agent.addon, key) is None)
    check("the prompt section names the task without page text",
          rows[0]["id"] in agent.prompt_lines(ADMIN) and "06:00" not in agent.prompt_lines(ADMIN))


async def test_counts_for_chat(client: TestClient) -> None:
    COUNTED.clear()
    say(call("finish", result="Done here."))
    await tool(ADMIN, "browse", task="Opening hours of the library", ask="never")
    check("a task started outside a chat counts for no conversation", COUNTED == [""], COUNTED)
    COUNTED.clear()
    say(call("read_text"), call("finish", result="Done there."))
    token = runs._current_run.set(runs.Run(ADMIN, "web_cost", "message"))
    try:
        await tool(ADMIN, "browse", task="Opening hours of the museum", ask="never")
    finally:
        runs._current_run.reset(token)
    check("a task a chat started counts for that chat, though it runs outside the run",
          COUNTED == ["web_cost", "web_cost"], COUNTED)


async def test_auto_and_chat(client: TestClient) -> None:
    say(call("click", ref="e3", what="Click “Search”", commits=False),
        call("click", ref="e2", what="Click “Place order”", commits=True),
        call("finish", result="Ordered."))
    out = await tool(ADMIN, "browse", task="Order AA batteries")
    t = next(iter(x for x in agent._tasks.values() if x.text == "Order AA batteries"))
    check("auto: a committing step waits for approval; browse says so and how to go on",
          t.status == agent.NEEDS_APPROVAL and "browser_continue" in out and "Place order" in out, out)
    check("auto: the step before it (not committing) ran without asking",
          ("action", "Click “Search”") in [(s["kind"], s["text"]) for s in t.steps])
    check("the waiting step did not run", not any(b.get("ref") == "e2" for _, b in FAKE.acts))
    with users.acting_as(ADMIN):
        asks = registry.needs_confirmation("browser_continue", {"task_id": t.id, "approve": True})
        refusing = registry.needs_confirmation("browser_continue", {"task_id": t.id, "approve": False})
    with users.acting_as(BOB):
        bobs = registry.needs_confirmation("browser_continue", {"task_id": t.id, "approve": True})
    check("browser_continue(approve=true) asks with the card; approve=false and another user's id do not",
          asks and not refusing and not bobs)
    card = registry.find_tool("browser_continue").describe(ADMIN, {"task_id": t.id, "approve": True})
    check("the card names the step", "Place order" in card.title and card.yes == "Allow", card)
    current = live.get(ADMIN, agent.addon, f"task-{t.id}")
    acts = [a.id for a in current.activity.actions] if current else []
    check("the live activity asks with Allow / Deny bound to the question", current is not None
          and f"allow.{t.pending['id']}" in acts and current.activity.alert.startswith("approval:"), acts)
    out = await tool(ADMIN, "browser_continue", task_id=t.id, approve=True)
    check("approving runs the step and the task finishes", t.status == agent.DONE and "Ordered." in out
          and any(b.get("ref") == "e2" for _, b in FAKE.acts), out)


async def test_deny_api_and_live(client: TestClient) -> None:
    say(call("click", ref="e2", what="Click “Delete account”", commits=True),
        call("finish", result="Left as it is."))
    resp = await client.post("/api/browser/tasks", headers=h(ADMIN), json={"text": "Delete my account", "fresh": True})
    body = await resp.json()
    tid = body["task"]["id"]
    t = agent._tasks[tid]
    check("a task started from the screen runs in a fresh sandbox", resp.status == 201
          and FAKE.created[-1]["profile_dir"] is None, body)
    await until(lambda: t.status == agent.NEEDS_APPROVAL)
    stale = await client.post(f"/api/browser/tasks/{tid}/answer", headers=h(ADMIN),
                              json={"approval_id": "a00000000", "approve": True})
    check("an answer to another question is refused", stale.status == 409)
    other = await client.post(f"/api/browser/tasks/{tid}/answer", headers=h(BOB),
                              json={"approval_id": t.pending["id"], "approve": True})
    check("another user cannot answer (404)", other.status == 404)
    resp = await client.post(f"/api/live/browser:task-{tid}/act", headers=h(ADMIN),
                             json={"action": f"deny.{t.pending['id']}"})
    check("Deny on the live activity is taken", resp.status == 200, await resp.text())
    await until(lambda: t.status == agent.DONE)
    said_no = any("said no" in str(m.get("content")) for m in t.messages)
    check("deny: the step never ran, the sub-agent was told, the task went on", said_no
          and not any(b.get("ref") == "e2" and s == t.session_id for s, b in FAKE.acts) and t.result == "Left as it is.")


async def test_always_and_lowering(client: TestClient) -> None:
    say(call("navigate", url="https://a.example", what="Open a.example", commits=False),
        call("finish", result="Opened."))
    resp = await client.post("/api/browser/tasks", headers=h(ADMIN),
                             json={"text": "Open a.example", "fresh": True, "ask": "always"})
    t = agent._tasks[(await resp.json())["task"]["id"]]
    await until(lambda: t.status == agent.NEEDS_APPROVAL)
    check("always: even opening a page asks", t.status == agent.NEEDS_APPROVAL and t.pending["action"] == "Open a.example")
    resp = await client.post(f"/api/browser/tasks/{t.id}/ask", headers=h(ADMIN), json={"ask": "never"})
    await until(lambda: t.status == agent.DONE)
    check("lowering the mode while it waits lets the step run", resp.status == 200 and t.status == agent.DONE
          and any(b.get("url") == "https://a.example" for _, b in FAKE.acts))
    bad = await client.post(f"/api/browser/tasks/{t.id}/ask", headers=h(ADMIN), json={"ask": "sometimes"})
    check("an unknown mode is refused", bad.status == 400)


async def test_needs_user_and_view(client: TestClient) -> None:
    say(call("ask_user", reason="Sign in to the library"),
        call("finish", result="Renewed 3 books."))
    profiles = (await (await client.get("/api/browser", headers=h(ADMIN))).json())["profiles"]
    resp = await client.post("/api/browser/tasks", headers=h(ADMIN),
                             json={"text": "Renew my books", "profile_id": profiles[0]["id"]})
    t = agent._tasks[(await resp.json())["task"]["id"]]
    s = sessions.get(ADMIN, t.session_id)

    def handed_over() -> bool:
        a = live.get(ADMIN, agent.addon, f"task-{t.id}")
        return t.status == agent.NEEDS_USER and s.control == sessions.USER and a is not None \
            and "Sign in" in a.activity.title

    check("needs the user: the browser goes to the user, the live activity says so",
          await until(handed_over))
    resp = await client.get(f"/api/browser/sessions/{s.id}/view", headers=h(BOB))
    check("another user's live view is 404", resp.status == 404)
    ws = await client.ws_connect(f"/api/browser/sessions/{s.id}/view", headers=h(ADMIN))
    got: List[Any] = []

    async def read(n: int) -> None:
        while len(got) < n:
            msg = await ws.receive(timeout=3)
            got.append(msg.data if msg.type == aiohttp.WSMsgType.BINARY else json.loads(msg.data))

    await read(4)
    kinds = [m["type"] if isinstance(m, dict) else "frame" for m in got]
    check("the view sends the session, the task, the viewport and a frame",
          {"session", "task", "viewport", "frame"} <= set(kinds), kinds)
    check("viewers are counted", s.viewers == 1)
    await ws.send_json({"type": "text", "text": "robin@example.com"})
    await ws.send_json({"type": "nonsense"})
    await until(lambda: FAKE.inputs)
    check("input reaches the browser while the user has control; unknown messages do not",
          FAKE.inputs == [{"type": "text", "text": "robin@example.com"}], FAKE.inputs)
    resp = await client.post(f"/api/browser/tasks/{t.id}/resume", headers=h(ADMIN), json={})
    await until(lambda: t.status == agent.DONE)
    check("Continue hands the browser back and the task finishes", resp.status == 200 and t.status == agent.DONE
          and s.control == sessions.AGENT and t.result == "Renewed 3 books.")
    await ws.send_json({"type": "text", "text": "typed while Dana drives"})
    await asyncio.sleep(0.1)
    check("input while Dana has control is dropped", len(FAKE.inputs) == 1, FAKE.inputs)
    def done_seen() -> bool:
        return any(isinstance(m, dict) and m.get("type") == "task" and m["task"]["status"] == "done" for m in got)

    try:
        while not done_seen():
            await read(len(got) + 1)
    except asyncio.TimeoutError:
        pass
    check("viewers get task updates as they happen", done_seen())
    await ws.close()
    await until(lambda: s.viewers == 0)
    check("a viewer leaving is counted", s.viewers == 0)


async def test_take_over_pauses(client: TestClient) -> None:
    gate = asyncio.Event()
    original = agent.llm.complete_tools

    async def slow(messages, tools, **kw):
        await gate.wait()
        return await original(messages, tools, **kw)

    say(call("click", ref="e3", what="Click “Search”", commits=False), call("finish", result="Searched."))
    agent.llm.complete_tools = slow
    resp = await client.post("/api/browser/tasks", headers=h(ADMIN), json={"text": "Search", "fresh": True,
                                                                           "ask": "never"})
    t = agent._tasks[(await resp.json())["task"]["id"]]
    s = sessions.get(ADMIN, t.session_id)
    await client.post(f"/api/browser/sessions/{s.id}/control", headers=h(ADMIN), json={"control": "user"})
    before = len(FAKE.acts)
    gate.set()
    await asyncio.sleep(0.2)
    check("taking over: the step is not done while the user drives", len(FAKE.acts) == before
          and t.status == agent.RUNNING, t.steps[-2:])
    await client.post(f"/api/browser/sessions/{s.id}/control", headers=h(ADMIN), json={"control": "agent"})
    await until(lambda: t.status == agent.DONE)
    agent.llm.complete_tools = original
    check("handing back: it looks again and goes on", t.status == agent.DONE
          and any("had the browser" in str(m.get("content")) for m in t.messages))


async def test_continue_note_and_stop(client: TestClient) -> None:
    done = next(x for x in agent._tasks.values() if x.text == "Opening hours of the pool")
    say(call("navigate", url="https://pool.example/prices", what="Open the prices", commits=False),
        call("finish", result="Entry 30."))
    out = await tool(ADMIN, "browser_continue", task_id=done.id, note="and the prices")
    check("a note gives a finished task more to do in the same browser", done.status == agent.DONE
          and "Entry 30." in out and any("The user adds: and the prices" in str(m.get("content"))
                                         for m in done.messages), out)
    gate = asyncio.Event()
    original = agent.llm.complete_tools

    async def hang(messages, tools, **kw):
        await gate.wait()
        return Msg(calls=[("finish", {"result": "late"})])

    agent.llm.complete_tools = hang
    resp = await client.post("/api/browser/tasks", headers=h(ADMIN), json={"text": "Long", "fresh": True})
    tid = (await resp.json())["task"]["id"]
    resp = await client.post(f"/api/browser/tasks/{tid}/stop", headers=h(ADMIN))
    body = await resp.json()
    agent.llm.complete_tools = original
    check("stop ends a running task at once", body["task"]["status"] == "stopped", body)


def test_compact_thinking() -> None:
    snap = lambda n: {"role": "tool", "tool_call_id": f"c{n}", "content": f"Page {n}\n<<<UNTRUSTED_TEXT page {n}>>>"}
    think = lambda n: {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{n}"}],
                       "thinking_blocks": [{"type": "thinking", "thinking": "…", "signature": f"s{n}"}]}
    sent = agent._compact([{"role": "user", "content": "Task"}, think(1), snap(1), think(2), snap(2), think(3), snap(3)])
    check("compact: older snapshots cut, the newest whole",
          "removed" in sent[2]["content"] and "removed" in sent[4]["content"] and "UNTRUSTED_TEXT" in sent[6]["content"])
    check("compact: thinking before the first cut kept, after it dropped (Claude binds a block to what came before)",
          "thinking_blocks" in sent[1] and "thinking_blocks" not in sent[3] and "thinking_blocks" not in sent[5])
    whole = agent._compact([{"role": "user", "content": "Task"}, think(1), snap(1)])
    check("compact: nothing cut, every thinking block kept", "thinking_blocks" in whole[1])


async def test_slow_page(client: TestClient) -> None:
    say(call("navigate", url="https://slow.example", what="Open slow.example", commits=False),
        call("finish", result="Opened on the second try."))
    FAKE.slow_snapshots = 1
    saved = worker.READ_TIMEOUT
    worker.READ_TIMEOUT = 0.3
    try:
        resp = await client.post("/api/browser/tasks", headers=h(ADMIN), json={"text": "Open slow.example", "fresh": True})
        t = agent._tasks[(await resp.json())["task"]["id"]]
        await until(lambda: t.status in agent.ENDED)
    finally:
        worker.READ_TIMEOUT = saved
        FAKE.slow_snapshots = 0
    check("a page that does not answer in time is told to the sub-agent, not the end of the task",
          t.status == agent.DONE and t.result == "Opened on the second try."
          and any("did not answer in time" in str(m.get("content")) for m in t.messages), (t.status, t.result))


async def test_profiles_settings_isolation(client: TestClient) -> None:
    resp = await client.post("/api/browser/profiles", headers=h(BOB), json={"name": "Shopping"})
    prof = (await resp.json())["profile"]
    dup = await client.post("/api/browser/profiles", headers=h(BOB), json={"name": "shopping"})
    check("profiles: added; the same name again is refused", resp.status == 201 and dup.status == 409)
    other = await client.patch(f"/api/browser/profiles/{prof['id']}", headers=h(ADMIN), json={"name": "Mine"})
    check("another user's profile is 404", other.status == 404)
    resp = await client.post("/api/browser/sessions", headers=h(BOB), json={"profile_id": prof["id"]})
    sess = (await resp.json())["session"]
    check("opening a profile's session gives it to the user", resp.status == 201 and sess["control"] == "user"
          and sess["profile"]["name"] == "Shopping", sess)
    again = await client.post("/api/browser/sessions", headers=h(BOB), json={"profile_id": prof["id"]})
    check("the profile's open session is reused", (await again.json())["session"]["id"] == sess["id"])
    folder = store.profile_dir(BOB, prof["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Cookies").write_text("x")
    resp = await client.delete(f"/api/browser/profiles/{prof['id']}", headers=h(BOB))
    check("deleting a profile closes its session and removes its folder", resp.status == 200
          and not folder.exists() and sessions.get(BOB, sess["id"]) is None)
    resp = await client.put("/api/browser/settings", headers=h(BOB), json={"ask": "always", "lan": False})
    body = await resp.json()
    bad = await client.put("/api/browser/settings", headers=h(BOB), json={"ask": "maybe"})
    check("settings: saved and validated", body["settings"]["ask"] == "always" and body["settings"]["lan"] is False
          and bad.status == 400, body)
    resp = await client.post("/api/browser/sessions", headers=h(BOB), json={"fresh": True})
    check("LAN off reaches the worker for new sessions", FAKE.created[-1]["lan"] is False)
    view = (await (await client.get("/api/browser", headers=h(BOB))).json())
    admin_ids = {s.id for s in sessions.for_user(ADMIN)}
    check("Bob's overview has none of the admin's sessions or tasks",
          not admin_ids & {s["id"] for s in view["sessions"]} and not view["tasks"], view["tasks"][:1])
    resp = await client.get("/api/browser", headers=h(CARL))
    check("a user without the addon gets 403 not_connected", resp.status == 403
          and (await resp.json()).get("error") == "not_connected")
    out = await tool(BOB, "browse", task="x", session="Nope")
    check("browse with an unknown profile says which exist", out.startswith("Error") and "Default" in out, out)


async def test_turn_off(client: TestClient) -> None:
    bob_sessions = [s.id for s in sessions.for_user(BOB)]
    folder = paths.BROWSER_DIR / "profiles" / BOB.id / "keep"
    folder.mkdir(parents=True, exist_ok=True)
    addon_store.disconnect(BOB, "browser")
    await until(lambda: not sessions.for_user(BOB))
    check("turning it off closes the user's sessions and deletes their profiles",
          bob_sessions and not sessions.for_user(BOB) and not folder.parent.exists()
          and not store.list_profiles(BOB) and all(i not in FAKE.sessions for i in bob_sessions))


async def test_adopt(client: TestClient) -> None:
    mine = {s.id for s in sessions.for_user(ADMIN)}
    sessions._sessions.clear()
    n = await sessions.adopt()
    check("after a restart Dana adopts the worker's sessions of users who still have the addon",
          {s.id for s in sessions.for_user(ADMIN)} == mine and n == len(mine), (n, mine))


def keys(value: Any) -> Any:
    """The keys of a payload, recursively (lists merged into one item; values dropped)."""
    if isinstance(value, dict):
        return {k: keys(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        merged: Dict[str, Any] = {}
        for item in value:
            k = keys(item)
            if isinstance(k, dict):
                merged.update(k)
        return [merged] if merged else []
    return None


async def test_fixture(client: TestClient) -> None:
    body = await (await client.get("/api/browser", headers=h(ADMIN))).json()
    with open(testenv.FIXTURES / "browser_web.json", encoding="utf-8") as f:
        fixture = json.load(f)["overview"]
    for part in ("settings", "profiles", "sessions", "tasks"):
        mine = keys(body[part])
        theirs = keys(fixture[part])
        if part == "tasks":  # pending differs per status; compare the rest
            mine = [{k: v for k, v in mine[0].items() if k != "pending"}] if mine else []
            theirs = [{k: v for k, v in theirs[0].items() if k != "pending"}]
        check(f"fixture: {part} have the payload's keys", mine == theirs, (mine, theirs))
    pendings = [t["pending"] for t in fixture["tasks"] if t["pending"]]
    check("fixture: pending objects as the code makes them",
          {tuple(sorted(p)) for p in pendings} == {("action", "detail", "id", "kind"), ("kind", "reason")})


async def main() -> None:
    url = await FAKE.start()
    os.environ["BROWSER_WORKER_URL"] = url
    agent.BROWSE_WAIT = 3.0
    async with TestClient(TestServer(build_app())) as client:
        await test_never(client)
        await test_counts_for_chat(client)
        await test_auto_and_chat(client)
        await test_deny_api_and_live(client)
        await test_always_and_lowering(client)
        await test_needs_user_and_view(client)
        await test_take_over_pauses(client)
        await test_continue_note_and_stop(client)
        test_compact_thinking()
        await test_slow_page(client)
        await test_profiles_settings_isolation(client)
        await test_turn_off(client)
        await test_adopt(client)
        await test_fixture(client)
    await worker.close()
    await FAKE.runner.cleanup()


asyncio.run(main())

passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} passed")
if passed != len(results):
    sys.exit(1)
