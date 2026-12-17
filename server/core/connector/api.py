"""The connector's routes (docs/connector.md; server/docs/connector.md).

    POST   /mcp                         MCP from a connected app (its token; core/connector/protocol.py)
    any other method on /mcp             405 for a usable app's token (no server stream, no session), else
                                           the same 401 as POST

    GET    /api/connector/apps          → {apps: [app], choices: [{addon, title, about, tools: [{name, tool,
                                           title, class, allowable}]}], levels, path}; the first choice is
                                           core's own tools (``core: true``, ``addon: ""``), every app has them
    POST   /api/connector/apps {name, addons, level?, allowed?, expires_at?}
                                        → 201 {app, token, path} (the token is shown once)
    PATCH  /api/connector/apps/{id} {name?, addons?, level?, allowed?, state?, expires_at?} → {app}
    DELETE /api/connector/apps/{id}     → {ok}: its token stops working at once
    GET    /api/connector/apps/{id}/calls?before=&limit= → {calls: [call], next}: each call with the tool's
                                           ``title`` ("" for a tool no longer offered)
    GET    /api/connector/held          → {held: [held call]}: the caller's waiting ones, with their cards
    POST   /api/connector/held/{id} {action: approve | deny} → {held}; 409 {error: "decided", held} when it
                                           was decided or expired already

An app is ``{id, name, addons, level, allowed, state, expired, expires_at, created_at, last_used_at,
last_client, calls_today, calls_7d}``. A user sees and changes only their own apps and held
calls (another user's answers 404 like an unknown one). A field that is not valid: 400
``{"error": "invalid", "field", "detail"}``. ``/mcp`` answers a token that is not a usable
app's (paused, expired, unknown) with 401, as a wrong token.
"""

import asyncio
import json
import logging
from typing import Any, Dict, Optional, Set, Union

from aiohttp import web

from core import notify, ratelimit
from core.auth import MCP_PATH, UNAUTHORIZED, request_device, request_token_id, request_user
from core.connector import apps, catalog, held as held_calls, protocol, record, tools
from core.connector.catalog import Invalid
from core.users import User

logger = logging.getLogger(__name__)

_notices: Set["asyncio.Task[Any]"] = set()
# The most a POST /mcp body may hold, and how deeply its JSON may nest.
MAX_BODY = 256 * 1024
MAX_DEPTH = 64


def first_use_notice(app: apps.App) -> str:
    """What Dana tells the user when ``app`` calls for the first time."""
    return (f"{app.name} just used Dana for the first time. Every call it makes is listed under Connected apps, "
            "where you can pause or remove it.")


def _notice_first_use(user: User, app: apps.App) -> None:
    text = first_use_notice(app)
    message = notify.Message(text=text, kind="notify", data={"title": "Dana", "text": text,
                                                             "tag": f"connector-{app.id}", "channel": "messages"})
    task = asyncio.get_running_loop().create_task(notify.send(user, message))
    _notices.add(task)
    task.add_done_callback(_notices.discard)


def _invalid(error: Invalid) -> web.Response:
    return web.json_response({"error": "invalid", "field": error.field, "detail": error.detail}, status=400)


def _not_found() -> web.Response:
    return web.json_response({"error": "not_found"}, status=404)


async def _body(request: web.Request) -> Union[Dict[str, Any], web.Response]:
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid", "detail": "a JSON object is expected"}, status=400)
    return body


def app_payload(app: apps.App, counts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One connected app as the API gives it."""
    today, week = (counts or {}).get(app.id, (0, 0))
    return {"id": app.id, "name": app.name, "addons": list(app.addons), "level": app.level,
            "allowed": list(app.allowed), "state": app.state, "expired": app.expired(),
            "expires_at": record.wire_time(app.expires_at), "created_at": record.wire_time(app.created_at),
            "last_used_at": record.wire_time(app.last_used_at), "last_client": app.last_client,
            "calls_today": today, "calls_7d": week}


def _one(user: User, app: apps.App) -> Dict[str, Any]:
    return app_payload(app, record.counts(user, [app.id]))


# --- MCP -----------------------------------------------------------------------------------

def _too_deep(value: Any, limit: int = MAX_DEPTH) -> bool:
    """``value`` (parsed JSON) nests lists and objects more than ``limit`` deep (walked without recursion)."""
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, (dict, list)):
            if depth > limit:
                return True
            stack.extend((v, depth + 1) for v in (item.values() if isinstance(item, dict) else item))
    return False


async def _read_at_most(request: web.Request, limit: int) -> Optional[bytes]:
    """The request's body, or None when it is longer than ``limit`` bytes (read no further)."""
    if request.content_length is not None and request.content_length > limit:
        return None
    body = bytearray()
    while True:
        chunk = await request.content.read(64 * 1024)
        if not chunk:
            return bytes(body)
        body += chunk
        if len(body) > limit:
            return None


async def mcp_api(request: web.Request) -> web.StreamResponse:
    """POST /mcp: one JSON-RPC message of at most :data:`MAX_BODY` bytes. The app's last use (and its
    first-use notice) is recorded only for a well-formed message."""
    user = request_user(request)
    app = apps.for_token(user, request_token_id(request))
    if app is None:
        return web.json_response(UNAUTHORIZED, status=401)
    raw = await _read_at_most(request, MAX_BODY)
    if raw is None:
        return web.json_response(protocol.error(None, protocol.INVALID_REQUEST, "The request is too large"),
                                 status=413)
    try:
        message = json.loads(raw)
        deep = _too_deep(message)
    except (ValueError, RecursionError):  # RecursionError: JSON nested deeper than Python parses
        message, deep = None, True
    if deep:
        logger.info(f"POST /mcp from connected app {app.id}: a body that does not parse as JSON (or nests too deep)")
        return web.json_response(protocol.error(None, protocol.PARSE_ERROR, "Parse error"), status=400)
    if isinstance(message, list):
        return web.json_response(protocol.error(None, protocol.INVALID_REQUEST, "Batches are not supported"),
                                 status=400)
    client = ratelimit.client_key(request)
    if protocol.well_formed(message) and apps.touch(app, client):
        _notice_first_use(user, app)
    reply = await protocol.answer(app, user, message, client=client)
    if reply is None:
        return web.Response(status=202)
    return web.json_response(reply)


async def mcp_other(request: web.Request) -> web.StreamResponse:
    """GET, DELETE or any other method on /mcp: no server stream and no session here (405), told only
    to a usable app's token; any other credential gets POST's 401, so the methods tell nothing apart."""
    if apps.for_token(request_user(request), request_token_id(request)) is None:
        return web.json_response(UNAUTHORIZED, status=401)
    return web.Response(status=405, headers={"Allow": "POST"})


# --- Connected apps --------------------------------------------------------------------------

async def list_apps_api(request: web.Request) -> web.Response:
    """GET /api/connector/apps"""
    user = request_user(request)
    found = apps.list_for(user)
    counts = record.counts(user, [a.id for a in found])
    return web.json_response({"apps": [app_payload(a, counts) for a in found],
                              "choices": [tools.choice(), *catalog.choices(user)],
                              "levels": list(catalog.LEVELS), "path": MCP_PATH})


async def create_app_api(request: web.Request) -> web.Response:
    """POST /api/connector/apps"""
    user = request_user(request)
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    try:
        token, app = apps.create(user, body.get("name"), body.get("addons", []), level=body.get("level", "act"),
                                 allowed=body.get("allowed", []), expires_at=body.get("expires_at"))
    except Invalid as e:
        return _invalid(e)
    return web.json_response({"app": _one(user, app), "token": token, "path": MCP_PATH}, status=201)


async def update_app_api(request: web.Request) -> web.Response:
    """PATCH /api/connector/apps/{id}"""
    user = request_user(request)
    app = apps.get(user, request.match_info["id"])
    if app is None:
        return _not_found()
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    fields = {k: body[k] for k in ("name", "addons", "level", "allowed", "state", "expires_at") if k in body}
    try:
        updated = apps.update(user, app, **fields)
    except Invalid as e:
        return _invalid(e)
    return web.json_response({"app": _one(user, updated)})


async def delete_app_api(request: web.Request) -> web.Response:
    """DELETE /api/connector/apps/{id}"""
    user = request_user(request)
    app = apps.get(user, request.match_info["id"])
    if app is None:
        return _not_found()
    held_calls.close_app(user, app)
    apps.remove(user, app)
    return web.json_response({"ok": True})


async def app_calls_api(request: web.Request) -> web.Response:
    """GET /api/connector/apps/{id}/calls"""
    user = request_user(request)
    app = apps.get(user, request.match_info["id"])
    if app is None:
        return _not_found()
    try:
        limit = int(request.query.get("limit") or 50)
        found, cursor = record.calls(user, app.id, before=request.query.get("before", ""), limit=limit)
    except ValueError as e:
        return web.json_response({"error": "invalid", "field": "before", "detail": str(e)}, status=400)
    return web.json_response({"calls": [{**c, "title": tools.title_of(c["tool"])} for c in found], "next": cursor})


# --- Held calls --------------------------------------------------------------------------------

async def list_held_api(request: web.Request) -> web.Response:
    """GET /api/connector/held"""
    user = request_user(request)
    return web.json_response({"held": [held_calls.to_wire(user, h) for h in held_calls.open_for(user)]})


async def answer_held_api(request: web.Request) -> web.Response:
    """POST /api/connector/held/{id}"""
    user = request_user(request)
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    action = body.get("action")
    if action not in held_calls.ACTIONS:
        return web.json_response({"error": "invalid", "field": "action",
                                  "detail": f"action must be one of {', '.join(held_calls.ACTIONS)}"}, status=400)
    device = request_device(request)
    found, decided = await held_calls.answer(user, request.match_info["id"], action,
                                             surface=device.kind if device is not None else "api")
    if found is None:
        return _not_found()
    payload = held_calls.to_wire(user, found)
    if not decided:
        return web.json_response({"error": "decided", "held": payload}, status=409)
    return web.json_response({"held": payload})


def setup(app: web.Application) -> None:
    """Register ``/mcp`` and the connector's routes."""
    app.router.add_post(MCP_PATH, mcp_api)
    app.router.add_route("*", MCP_PATH, mcp_other)
    app.router.add_get("/api/connector/apps", list_apps_api)
    app.router.add_post("/api/connector/apps", create_app_api)
    app.router.add_patch("/api/connector/apps/{id}", update_app_api)
    app.router.add_delete("/api/connector/apps/{id}", delete_app_api)
    app.router.add_get("/api/connector/apps/{id}/calls", app_calls_api)
    app.router.add_get("/api/connector/held", list_held_api)
    app.router.add_post("/api/connector/held/{id}", answer_held_api)
