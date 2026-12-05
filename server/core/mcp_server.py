"""Dana as an MCP server (docs/mcp.md, "Dana as an MCP server"): ``POST /mcp``,
the streamable HTTP transport answered with plain JSON (no session, no SSE
stream: ``GET /mcp`` is 405), for other apps (Claude Desktop, Claude Code).

Authentication: a Bearer token labelled ``mcp`` (core/auth.py: such a token
opens only ``/mcp``, and ``/mcp`` takes no other credential), issued with
``POST /api/mcp/tokens`` or ``bin/dana users tokens issue USER --label mcp``.
Everything runs as the token's user (``users.acting_as``), with only what
they have: a task tool of an addon they have not connected answers like one
that does not exist.

The tools (a curated set, :data:`TOOLS`): ``search``, ``now``, ``list_tasks``,
``add_task``, ``complete_task``, ``ask`` (a turn of the agent in the user's
main thread, as if typed in the app; a call that needs their Approve waits in
the app) and ``live_activities``. Methods: ``initialize``, ``ping``,
``tools/list``, ``tools/call``; notifications are accepted (202); anything
else is -32601. Token management (the caller's own):

    GET    /api/mcp/tokens          → {tokens: [{id, label, created_at, last_used_at}], path}
    POST   /api/mcp/tokens          → 201 {token, id, path} (the token is shown once)
    DELETE /api/mcp/tokens/{id}     → {revoked: true} (404 for another user's)
"""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from aiohttp import web

from core import live, now as now_screen, search as search_mod, session_runner, thread, users
from core.auth import MCP_LABEL, MCP_PATH, request_user
from core.runs import SessionBusyError
from core.users import User
from core.addons import registry

logger = logging.getLogger(__name__)

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_NAME = "dana"
VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"
ASK_TIMEOUT_SECONDS = 240.0
DEVICE = "mcp"
INSTRUCTIONS = ("Dana is the user's personal assistant. Use search and now to see what is going on, the task tools "
                "for their tasks, and ask to have Dana do anything else (she has their home, messages and more).")

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603


class ToolError(Exception):
    """A tool call that failed in a way the caller should read (an ``isError`` result)."""


def _version() -> str:
    try:
        return VERSION_FILE.read_text().strip() or "0"
    except OSError:
        return "0"


def _schema(properties: Dict[str, Any], required: Tuple[str, ...] = ()) -> Dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(required)}


async def _search(user: User, args: Dict[str, Any]) -> str:
    hits = await asyncio.to_thread(search_mod.search, user, str(args.get("query") or ""), int(args.get("limit") or 8))
    return json.dumps(hits, ensure_ascii=False, default=str)


async def _now(user: User, args: Dict[str, Any]) -> str:
    screen = await now_screen.build(user)
    items = [{k: i.get(k) for k in ("id", "title", "body", "kind", "when") if i.get(k) is not None}
             for i in screen.get("items", [])]
    return json.dumps({"now": screen.get("now"), "lede": screen.get("lede"), "items": items,
                       "notifications": screen.get("notifications")}, ensure_ascii=False, default=str)


async def _tool(user: User, name: str, arguments: Dict[str, Any]) -> str:
    try:
        with users.acting_as(user):
            result = await registry.execute(user, name, arguments)
    except registry.ToolNotAvailable:
        raise ToolError("Tasks are not turned on for you in Dana (the Tasks add-on).") from None
    return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)


async def _list_tasks(user: User, args: Dict[str, Any]) -> str:
    call: Dict[str, Any] = {"completed": bool(args.get("completed") or False)}
    if args.get("group"):
        call["group"] = str(args["group"])
    return await _tool(user, "list_tasks", call)


async def _add_task(user: User, args: Dict[str, Any]) -> str:
    title = str(args.get("title") or "").strip()
    if not title:
        raise ToolError("A task needs a title.")
    call: Dict[str, Any] = {"title": title}
    for key in ("due_date", "group", "time_trigger", "description"):
        if args.get(key):
            call[key] = str(args[key])
    return await _tool(user, "add_task", call)


async def _complete_task(user: User, args: Dict[str, Any]) -> str:
    item = str(args.get("task") or "").strip()
    if not item:
        raise ToolError("Name the task (its title or id).")
    return await _tool(user, "update_task", {"item": item, "status": "completed"})


def _reply_of(events: List[Dict[str, Any]]) -> str:
    """What a finished run said: its reply, or why it stopped."""
    for event in reversed(events):
        kind = event.get("type")
        if kind == "final":
            return str(event.get("content") or "")
        if kind == "approval_required":
            card = event.get("card") or {}
            return (f"Dana is waiting for the user's approval in the Dana app: {card.get('title') or event.get('name')}. "
                    "Ask them to approve or deny it there.")
        if kind == "selection_required":
            return f"Dana asks the user to choose, in the Dana app: {event.get('prompt') or ''}"
        if kind == "iterations_exceeded":
            return "Dana stopped after many steps; the user can continue in the app."
        if kind == "error":
            raise ToolError(str(event.get("message") or "Dana failed to answer."))
        if kind == "cancelled":
            raise ToolError("The turn was cancelled.")
    raise ToolError("Dana did not answer.")


async def _ask(user: User, args: Dict[str, Any]) -> str:
    message = str(args.get("message") or "").strip()
    if not message:
        raise ToolError("Say what to ask Dana.")
    try:
        run = session_runner.start_agent_task(user, thread.THREAD_ID, message, device=DEVICE)
    except SessionBusyError:
        raise ToolError("Dana is busy with another message in the user's chat; try again in a moment.") from None
    if run.task is not None:
        try:
            await asyncio.wait_for(asyncio.shield(run.task), ASK_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            raise ToolError("Dana is still working; the answer will be in the user's chat.") from None
    return _reply_of(run.events)


async def _live(user: User, args: Dict[str, Any]) -> str:
    return json.dumps(await asyncio.to_thread(live.payload, user), ensure_ascii=False, default=str)


ToolFunc = Callable[[User, Dict[str, Any]], Awaitable[str]]
READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}

# name → (description, input schema, annotations, function)
TOOLS: Dict[str, Tuple[str, Dict[str, Any], Dict[str, Any], ToolFunc]] = {
    "search": ("Search the user's things in Dana (tasks, notes, people, messages… from their add-ons).",
               _schema({"query": {"type": "string", "description": "What to look for"},
                        "limit": {"type": "integer", "description": "At most this many results per kind (1-20)"}},
                       ("query",)), READ_ONLY, _search),
    "now": ("What is going on for the user now: Dana's Now screen (the cards that need them, the day's summary).",
            _schema({}), READ_ONLY, _now),
    "list_tasks": ("The user's open tasks (or completed ones), optionally of one group.",
                   _schema({"completed": {"type": "boolean"}, "group": {"type": "string"}}), READ_ONLY, _list_tasks),
    "add_task": ("Add a task to the user's list (a time_trigger 'YYYY-MM-DD HH:MM' makes it a reminder).",
                 _schema({"title": {"type": "string"}, "due_date": {"type": "string", "description": "YYYY-MM-DD"},
                          "group": {"type": "string"}, "time_trigger": {"type": "string"},
                          "description": {"type": "string"}}, ("title",)),
                 {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}, _add_task),
    "complete_task": ("Mark one of the user's tasks done, by its title or id.",
                      _schema({"task": {"type": "string"}}, ("task",)),
                      {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False}, _complete_task),
    "ask": ("Ask Dana anything, as the user would in her app (it runs in their main chat and can use everything "
            "Dana can: their home, calendar, messages…; actions that need the user's approval wait for it in the app).",
            _schema({"message": {"type": "string"}}, ("message",)),
            {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}, _ask),
    "live_activities": ("The user's live activities now (timers, trains, agent sessions…).", _schema({}),
                        READ_ONLY, _live),
}


def tool_list() -> List[Dict[str, Any]]:
    return [{"name": name, "description": desc, "inputSchema": schema, "annotations": notes}
            for name, (desc, schema, notes, _) in TOOLS.items()]


def _result(id_: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _error(id_: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


async def answer(user: User, message: Any) -> Optional[Dict[str, Any]]:
    """The JSON-RPC answer to one message from ``user``'s app (None for a notification)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST, "Not a JSON-RPC 2.0 request")
    method, id_ = message["method"], message.get("id")
    if "id" not in message:
        return None
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if method == "initialize":
        wanted = str(params.get("protocolVersion") or "")
        return _result(id_, {"protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                             "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": {"name": SERVER_NAME, "version": _version()},
                             "instructions": INSTRUCTIONS})
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": tool_list()})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        found = TOOLS.get(name) if isinstance(name, str) else None
        if found is None:
            return _error(id_, INVALID_PARAMS, f"Unknown tool: {name}")
        try:
            with users.acting_as(user):
                text = await found[3](user, arguments)
        except ToolError as e:
            return _result(id_, {"content": [{"type": "text", "text": str(e)}], "isError": True})
        except Exception as e:
            logger.error(f"MCP tool {name} failed for user {user.id}: {e}", exc_info=True)
            return _result(id_, {"content": [{"type": "text", "text": f"Dana failed: {type(e).__name__}"}],
                                 "isError": True})
        return _result(id_, {"content": [{"type": "text", "text": text}], "isError": False})
    return _error(id_, METHOD_NOT_FOUND, f"Method not found: {method}")


async def mcp_api(request: web.Request) -> web.StreamResponse:
    """POST /mcp"""
    user = request_user(request)
    try:
        message = json.loads(await request.read())
    except ValueError:
        return web.json_response(_error(None, PARSE_ERROR, "Parse error"), status=400)
    if isinstance(message, list):
        return web.json_response(_error(None, INVALID_REQUEST, "Batches are not supported"), status=400)
    reply = await answer(user, message)
    if reply is None:
        return web.Response(status=202)
    return web.json_response(reply)


async def mcp_get(request: web.Request) -> web.StreamResponse:
    """GET / DELETE /mcp: no server stream and no session here."""
    return web.Response(status=405, headers={"Allow": "POST"})


# --- Tokens -----------------------------------------------------------------------------

async def list_tokens_api(request: web.Request) -> web.Response:
    """GET /api/mcp/tokens"""
    user = request_user(request)
    tokens = [{"id": t.id, "label": t.label, "created_at": t.created_at, "last_used_at": t.last_used_at}
              for t in users.list_tokens(user.id) if t.label == MCP_LABEL]
    return web.json_response({"tokens": tokens, "path": MCP_PATH})


async def issue_token_api(request: web.Request) -> web.Response:
    """POST /api/mcp/tokens"""
    user = request_user(request)
    raw, token = users.issue_token(user.id, MCP_LABEL)
    logger.info(f"MCP token {token.id} issued for user {user.id}")
    return web.json_response({"token": raw, "id": token.id, "path": MCP_PATH}, status=201)


async def revoke_token_api(request: web.Request) -> web.Response:
    """DELETE /api/mcp/tokens/{id}"""
    user = request_user(request)
    token_id = request.match_info["id"]
    if not any(t.id == token_id and t.label == MCP_LABEL for t in users.list_tokens(user.id)):
        return web.json_response({"error": "not_found"}, status=404)
    users.revoke_token(token_id)
    return web.json_response({"revoked": True})


def setup(app: web.Application) -> None:
    app.router.add_post(MCP_PATH, mcp_api)
    app.router.add_get(MCP_PATH, mcp_get)
    app.router.add_delete(MCP_PATH, mcp_get)
    app.router.add_get("/api/mcp/tokens", list_tokens_api)
    app.router.add_post("/api/mcp/tokens", issue_token_api)
    app.router.add_delete("/api/mcp/tokens/{id}", revoke_token_api)
