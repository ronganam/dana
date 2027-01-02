"""The mcp addon (docs/mcp.md): a user's MCP servers' tools as theirs,
namespaced, offered to them only, untrusted results, asking first for every
tool not annotated read-only, the tool list refreshed on reconnect; streamable
HTTP and, for admins, stdio. Robin (admin) and Gal (member) have the addon,
Maya has not. The HTTP server is Dana's own /mcp in this process, reached as a
connected app of each user (Dana's side: tests/test_connector.py); the stdio
one is tests/stdio_server.py.
Run: bin/test test_mcp
"""

import asyncio
import os
import signal
import socket
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("mcp_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the test's secrets

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core.connector import api as connector_api, apps as connected_apps, tools as connector_tools  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.addons import registry, store  # noqa: E402
from addons.mcp import api as mcp_api, client as mcp_client, servers, tools as mcp_tools  # noqa: E402

results: List[Tuple[str, bool]] = []
HERE = Path(__file__).resolve().parent
NOTES_LOG = Path(testenv.scratch_path("notes.log"))


def check(name: str, cond: bool, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
assert ROBIN is not None
GAL = users.create("Gal")
MAYA = users.create("Maya")
for u in (ROBIN, GAL):
    store.connect(u, "mcp")
    store.connect(u, "tasks") if not store.is_connected(u, "tasks") else None
ROBIN_TOKEN, _ = users.issue_token(ROBIN.id, "app")
GAL_TOKEN, _ = users.issue_token(GAL.id, "app")
MAYA_TOKEN, _ = users.issue_token(MAYA.id, "app")


def h(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    connector_api.setup(app)
    mcp_api.setup(app)
    app.router.add_get("/api/whoami", lambda r: web.json_response({"user": r["user"].id}))
    return app


async def test_mcp_addon(client: TestClient, base: str) -> None:
    token, _ = connected_apps.create(ROBIN, "Dana itself", ["tasks"])
    await registry.execute(ROBIN, "add_task", {"title": "Repot the fern", "remind": False})
    r = await client.get("/api/mcp/servers", headers=h(MAYA_TOKEN))
    check("Maya without the addon: 403 not_connected", r.status == 403 and (await r.json())["addon"] == "mcp")
    r = await client.post("/api/mcp/servers", headers=h(GAL_TOKEN), json={"name": "Local", "url": base + "/mcp"})
    check("Gal (member) may not add a server on the server's own network (400 url)",
          r.status == 400 and (await r.json())["field"] == "url")
    r = await client.post("/api/mcp/servers", headers=h(GAL_TOKEN), json={"name": "ShortIP", "url": "https://127.1/mcp"})
    check("Gal (member) may not bypass IP checks with non-canonical IPv4 (400 url)",
          r.status == 400 and (await r.json())["field"] == "url")
    # Where a member's host leads is looked up away from the event loop: a slow DNS holds nobody up.
    real, lookups = socket.getaddrinfo, []

    def lookup(host: Any, *args: Any, **kw: Any) -> Any:
        if host != "tools.example.com":
            return real(host, *args, **kw)
        lookups.append(threading.current_thread() is threading.main_thread())
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 443))]

    with patch.object(socket, "getaddrinfo", new=lookup):
        r = await client.post("/api/mcp/servers", headers=h(GAL_TOKEN),
                              json={"name": "Inside", "url": "https://tools.example.com/mcp"})
    check("Gal (member): a public name that leads to the server's own network is refused (400 url)",
          r.status == 400 and (await r.json())["field"] == "url")
    check("…and was never looked up on the event loop", lookups and not any(lookups), lookups)
    r = await client.post("/api/mcp/servers", headers=h(GAL_TOKEN), json={"name": "X", "command": ["true"]})
    check("Gal (member) may not run a command (400 command)", r.status == 400 and (await r.json())["field"] == "command")

    r = await client.post("/api/mcp/servers", headers=h(ROBIN_TOKEN),
                          json={"name": "Dana", "url": base + "/mcp", "token": token})
    body = await r.json()
    check("Robin adds Dana's own /mcp: 201, status ok, its tools read (core's 6, the tasks add-on's 6)",
          r.status == 201 and body["status"] == "ok" and len(body["tools"]) == 12, body)
    check("the payload never carries the token (header names only)", body["headers"] == ["Authorization"]
          and token not in str(body))
    server_id = body["id"]
    names = {t["tool"]: t["name"] for t in body["tools"]}
    search, add = names["search"], names["add_task"]
    check("tools are namespaced mcp_<key>_<tool>", search == "mcp_dana_search" and add == "mcp_dana_add_task", names)
    check("Robin has the tools, Gal and Maya do not",
          registry.has_tool(ROBIN, search) and not registry.has_tool(GAL, search) and not registry.has_tool(MAYA, search))
    check("in Robin's tool schemas", any(s["function"]["name"] == add for s in registry.tool_schemas(ROBIN))
          and not any(s["function"]["name"] == add for s in registry.tool_schemas(GAL)))
    check("a read-only tool runs at once; one not read-only asks first",
          not registry.needs_confirmation(search, {}) and registry.needs_confirmation(add, {"title": "x"}))
    check("external MCP tools always act outside (ask when turn is untrusted)",
          registry.acts_outside(search) and registry.acts_outside(add))
    check("every MCP result is untrusted", registry.returns_untrusted(search) and registry.returns_untrusted(add))
    result = await registry.execute(ROBIN, names["list_tasks"], {})
    check("running an MCP tool goes to the server (Robin's task comes back)", "Repot the fern" in result, result)
    try:
        await registry.execute(GAL, search, {"query": "fern"})
        check("Gal cannot run Robin's MCP tool", False)
    except registry.ToolNotAvailable:
        check("Gal cannot run Robin's MCP tool", True)
    r = await client.get("/api/mcp/servers", headers=h(GAL_TOKEN))
    check("Gal's list does not show Robin's server", (await r.json())["servers"] == [])
    r = await client.delete(f"/api/mcp/servers/{server_id}", headers=h(GAL_TOKEN))
    check("Gal removing Robin's server: 404", r.status == 404)

    # Reconnect refreshes the tool list: a tool gone from the server is gone here too.
    core_live = connector_tools.CORE["list_live_activities"]
    connector_tools.CORE["extra_lookup"] = connector_tools.CoreTool("extra_lookup", "Extra", "Extra.", core_live.schema,
                                                                    core_live.cls, core_live.run)
    r = await client.post(f"/api/mcp/servers/{server_id}/reconnect", headers=h(ROBIN_TOKEN))
    check("reconnect reads the new tool", r.status == 200 and registry.has_tool(ROBIN, "mcp_dana_extra_lookup"))
    del connector_tools.CORE["extra_lookup"]
    await client.post(f"/api/mcp/servers/{server_id}/reconnect", headers=h(ROBIN_TOKEN))
    check("…and drops it once the server does", not registry.has_tool(ROBIN, "mcp_dana_extra_lookup"))

    # Another user's server named the same gets its own namespace.
    os.environ["MEMBER_ALLOWED_ORIGINS"] = f"mcp={base}"
    gal_token, _ = connected_apps.create(GAL, "Dana itself", ["tasks"])
    r = await client.post("/api/mcp/servers", headers=h(GAL_TOKEN),
                          json={"name": "Dana", "url": base + "/mcp", "headers": {"Authorization": f"Bearer {gal_token}"}})
    body = await r.json()
    os.environ.pop("MEMBER_ALLOWED_ORIGINS")
    check("an origin an admin allowed for mcp: Gal may add it; its key is not Robin's",
          r.status == 201 and body["key"] == "dana2", body)
    gal_result = await registry.execute(GAL, "mcp_dana2_list_tasks", {})
    check("Gal's server runs with Gal's token (not Robin's tasks)", "Repot the fern" not in gal_result, gal_result)

    # stdio (admins): a command run on the server.
    r = await client.post("/api/mcp/servers", headers=h(ROBIN_TOKEN),
                          json={"name": "Notes", "command": [sys.executable, str(HERE / "stdio_server.py")],
                                "env": {"NOTES_LOG": str(NOTES_LOG)}})
    body = await r.json()
    check("Robin adds a stdio server: its tools read", r.status == 201 and body["status"] == "ok"
          and {t["tool"] for t in body["tools"]} == {"find_note", "delete_note", "send_note", "count_notes"}, body)
    check("annotations: find_note read-only, delete_note asks",
          not registry.needs_confirmation("mcp_notes_find_note", {})
          and registry.needs_confirmation("mcp_notes_delete_note", {"title": "a"}))
    text = await registry.execute(ROBIN, "mcp_notes_find_note", {"query": "ferns"})
    check("calling a stdio tool returns its text", "water the ferns" in text, text)
    text2 = await registry.execute(ROBIN, "mcp_notes_find_note", {"query": "basil"})
    check("the session is reused for a second call", "basil" in text2 and len(mcp_client._links) >= 1)

    # An admin made a member runs no command on the server any more, not even on the session already open.
    users.update(GAL.id, access_level="admin")
    users.update(ROBIN.id, access_level="member")
    try:
        after = await registry.execute(ROBIN, "mcp_notes_find_note", {"query": "ferns"})
    except Exception as e:
        after = str(e)
    check("Robin made a member: his stdio server is not run", "water the ferns" not in after
          and "Only an admin" in after, after)
    users.update(ROBIN.id, access_level="admin")
    users.update(GAL.id, access_level="member")
    text = await registry.execute(ROBIN, "mcp_notes_find_note", {"query": "ferns"})
    check("an admin again: it runs again", "water the ferns" in text, text)

    r = await client.delete(f"/api/mcp/servers/{server_id}", headers=h(ROBIN_TOKEN))
    check("Robin removes his server: its tools are gone", r.status == 200 and not registry.has_tool(ROBIN, search))

    await test_broken_and_queued(client)

    # Turning the addon off removes the user's servers and tools.
    store.disconnect(ROBIN, "mcp")
    check("disconnecting mcp removes Robin's servers and tools",
          servers.list_for(ROBIN) == [] and not any(t.name.startswith("mcp_notes_") for t in registry.tools_for(ROBIN)))
    check("…and leaves Gal's", len(servers.list_for(GAL)) == 1)


def sent(title: str) -> int:
    return NOTES_LOG.read_text().split("\n").count(f"sent {title}")


def starts() -> int:
    return NOTES_LOG.read_text().count("start ")


async def until(what: Any) -> None:
    for _ in range(200):
        if what():
            return
        await asyncio.sleep(0.05)


async def test_broken_and_queued(client: TestClient) -> None:
    """What happens to a call when its session ends, or its caller stops waiting: nothing that changes things runs twice."""
    r = await client.post("/api/mcp/servers", headers=h(ROBIN_TOKEN),
                          json={"name": "Letters", "command": [sys.executable, str(HERE / "stdio_server.py")],
                                "env": {"NOTES_LOG": str(NOTES_LOG)}})
    server_id = (await r.json())["id"]
    text = await registry.execute(ROBIN, "mcp_letters_count_notes", {"conn": "the kitchen"})
    check("a tool with a parameter named conn can be called", "3 notes in the kitchen" in text, text)

    def send(title: str, **arguments: Any) -> "asyncio.Task[str]":
        return asyncio.create_task(registry.execute(ROBIN, "mcp_letters_send_note", {"title": title, **arguments}))

    before = starts()  # a server's own errors may carry the code the client library uses for a closed connection
    text = await send("to nobody")
    check("a write the server refused says the server's reason, not that it may have run",
          "Recipient unknown" in text and "may have run" not in text, text)
    text = await registry.execute(ROBIN, "mcp_letters_find_note", {"query": "too much"})
    check("…and a refused read-only call its own, asked once, on the same session",
          "Rate limit" in text and NOTES_LOG.read_text().count("refused find") == 1 and starts() == before, text)
    text = await send("crash", crash=True)
    check("the server died during a call that changes something: an error, and the call is not made again",
          "may have run" in text and sent("crash") == 1, f"{text} {sent('crash')}")
    text = await send("after")
    check("…and the next call starts the server again", "sent after" in text and starts() == before + 1, text)
    os.kill(int(NOTES_LOG.read_text().split("start ")[-1].split()[0]), signal.SIGKILL)
    await asyncio.sleep(0.2)
    text = await registry.execute(ROBIN, "mcp_letters_find_note", {"query": "ferns"})
    check("the server died between two calls: a read-only one goes to a new one by itself", "water the ferns" in text, text)

    slow = send("slow", seconds=1)
    await until(lambda: sent("slow"))
    stopped = send("stopped")
    await asyncio.sleep(0.1)
    stopped.cancel()
    await asyncio.gather(stopped, return_exceptions=True)
    check("the slow call answers", "sent slow" in await slow)
    await send("last")
    check("a call whose caller stopped waiting before its turn is never made", sent("stopped") == 0 and sent("last") == 1)

    before = starts()
    running = send("running", seconds=60)
    await until(lambda: sent("running"))
    waiting = send("waiting")
    await asyncio.sleep(0.1)
    with patch.object(mcp_client, "CLOSE_TIMEOUT_SECONDS", 0.3):
        r = await client.delete(f"/api/mcp/servers/{server_id}", headers=h(ROBIN_TOKEN))
    done, _ = await asyncio.wait({running, waiting}, timeout=5)
    answers = [t.result() if t in done else "still waiting" for t in (running, waiting)]
    check("removing the server ends the running call at once, saying it may have run",
          r.status == 200 and "may have run" in answers[0], answers)
    check("…and the one waiting behind it, which is never made", "removed" in answers[1] and sent("waiting") == 0, answers)
    check("…and nothing starts the removed server again", starts() == before and sent("running") == 1, starts() - before)


async def main() -> None:
    server = TestServer(make_app())
    client = TestClient(server)
    await client.start_server()
    try:
        base = str(server.make_url("")).rstrip("/")
        await test_mcp_addon(client, base)
    finally:
        for sid in list(mcp_client._links):
            await mcp_client.close(sid)
        await client.close()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
