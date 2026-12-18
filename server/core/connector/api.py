"""The connector's routes (docs/connector.md; server/docs/connector.md).

    POST   /mcp                         MCP from a connected app (its token; core/connector/protocol.py)
    any other method on /mcp             405 for a usable app's token (no server stream, no session), else
                                           the same 401 as POST

    GET    /api/connector/apps          → {apps: [app], choices: [{addon, title, about, tools: [{name, tool,
                                           title, class, allowable}]}], levels, path, kinds, cloud, paused};
                                           the first choice is core's own tools (``core: true``, ``addon: ""``),
                                           every app has them; ``cloud``: whether cloud apps can be made, the
                                           address one is given with, its end-date rules
    POST   /api/connector/apps {name, addons, kind?, level?, allowed?, expires_at?}
                                        → 201 {app, token, path, url} (the token is shown once)
    PATCH  /api/connector/apps/{id} {name?, addons?, level?, allowed?, state?, expires_at?} → {app}
                                           (``kind`` never changes: 400)
    DELETE /api/connector/apps/{id}     → {ok}: its token stops working at once
    GET    /api/connector/apps/{id}/calls?before=&limit= → {calls: [call], next}: each call with the tool's
                                           ``title`` ("" for a tool no longer offered)
    GET    /api/connector/held          → {held: [held call], paused}: the caller's waiting ones, with their cards
    POST   /api/connector/held/{id} {action: approve | deny, read?} → {held}; 409 {error: "decided", held}
                                           when it was decided or expired already; 409 {error: "read_first",
                                           detail, held} for an approve without ``read: true`` (only a card
                                           that showed the whole text sends it; the call still waits); 409
                                           {error: "paused", detail, held} when approving while every
                                           connected app is paused
    GET    /api/connector/state         (admins) → {paused, changed_at, changed_by, changed_by_name, cloud,
                                           refused}
    PUT    /api/connector/state {paused} (admins) → the same

An app is ``{id, name, kind, addons, level, allowed, state, expired, expires_at, ends_soon, created_at,
last_used_at, last_client, calls_today, calls_7d, limits, used}``. A user sees and changes only their own apps and held
calls (another user's answers 404 like an unknown one). A field that is not valid: 400
``{"error": "invalid", "field", "detail"}``. ``/mcp`` answers a token that is not a usable
app's (paused, expired, unknown) with 401, as a wrong token.
"""

import asyncio
import json
import logging
import math
import re
from typing import Any, Dict, Optional, Tuple, Union

from aiohttp import web

from core import followup, ratelimit, users
from core.auth import MCP_PATH, UNAUTHORIZED, request_device, request_token_id, request_user, requires
from core.connector import (apps, catalog, held as held_calls, limits, network, notices, protocol, record, slow, state,
                            tools)
from core.connector.catalog import Invalid
from core.users import User
from core.same_origin import json_body

logger = logging.getLogger(__name__)

# The most a POST /mcp body may hold, and how deeply its JSON may nest.
MAX_BODY = 256 * 1024
# The most the body of any method but tools/call may hold (ping, initialize, tools/list, notifications: a few
# hundred bytes in practice).
SMALL_BODY = 16 * 1024
MAX_DEPTH = 64
# How long reading a body may take on the connector listener.
BODY_SECONDS = 10.0
# What serve() answers: the HTTP status, the JSON body (None: none) and extra headers.
Answer = Tuple[int, Optional[Dict[str, Any]], Dict[str, str]]


def _invalid(error: Invalid) -> web.Response:
    return web.json_response({"error": "invalid", "field": error.field, "detail": error.detail}, status=400)


def _not_found() -> web.Response:
    return web.json_response({"error": "not_found"}, status=404)


async def _body(request: web.Request) -> Union[Dict[str, Any], web.Response]:
    try:
        body = await json_body(request)
    except (json.JSONDecodeError, ValueError):
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid", "detail": "a JSON object is expected"}, status=400)
    return body


def app_payload(app: apps.App, counts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One connected app as the API gives it: with its kind, its limits and what it used of them."""
    today, week = (counts or {}).get(app.id, (0, 0))
    # level: what it may do now; stored_level: what the user chose (they differ for an app over the internet
    # while such apps only read: level_note says so). allowed: what runs without asking now; may_allow: whether
    # tools may be allowed for it now (a cloud app only while cloud apps may act: apps.may_allow).
    return {"id": app.id, "name": app.name, "addons": list(app.addons), "level": app.level,
            "stored_level": app.own_level, "level_note": app.level_note,
            "allowed": list(app.allowed), "may_allow": apps.may_allow(app.kind), "state": app.state, "expired": app.expired(),
            "expires_at": record.wire_time(app.expires_at), "created_at": record.wire_time(app.created_at),
            "last_used_at": record.wire_time(app.last_used_at), "last_client": app.last_client,
            "calls_today": today, "calls_7d": week, "kind": app.kind, "ends_soon": app.ends_soon(),
            "limits": limits.all_most(app.kind), "used": limits.used(app.user_id, app.id, catalog.model_names())}


def cloud_payload() -> Dict[str, Any]:
    """What the Add dialog needs to offer a cloud app: whether one can be made (``available``; else
    ``why``, one sentence; ``set_up``: whether the listener is wanted at all, so a page can tell "not set up" from
    "a setting is wrong"), the address Claude is given (``url``) and the end-date rules (days)."""
    why = network.unavailable()
    # set_up: the listener is wanted (CONNECTOR_SOCKET or CONNECTOR_PORT): unavailable then means a setting is wrong, not "not set up".
    # levels: what a cloud app may be given now; levels_why: the page's sentence when that is reads only.
    # may_allow: whether a cloud app may have tools that run without asking now (allowed_why: else why).
    levels = list(apps.cloud_levels())
    may_allow = apps.may_allow(apps.CLOUD)
    return {"available": why is None, "why": why, "set_up": network.configured(), "url": network.public_url(),
            "levels": levels, "levels_why": None if "act" in levels else apps.CLOUD_READS_ONLY,
            "may_allow": may_allow, "allowed_why": None if may_allow else apps.NO_ALLOWED,
            "default_days": apps.CLOUD_DAYS, "max_days": apps.CLOUD_MAX_DAYS,
            "default_expires_at": record.wire_time(apps.default_cloud_expiry())}


def _one(user: User, app: apps.App) -> Dict[str, Any]:
    return app_payload(app, record.counts(user, [app.id]))


# --- MCP -----------------------------------------------------------------------------------

def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):  # 1e999999
        raise ValueError("a number too large for JSON")
    return value


_SURROGATE = re.compile("[\ud800-\udfff]")


def _unfit(value: Any, limit: int = MAX_DEPTH) -> Optional[str]:
    """Why ``value`` (parsed JSON) cannot be taken, or None: it nests lists and objects more than ``limit`` deep,
    or a text in it (a key or a value) holds a lone surrogate (``"\\ud800"`` parses, but it is not Unicode text:
    no tool, record or database can keep it). Walked without recursion."""
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, str):
            if _SURROGATE.search(item):
                return "a lone surrogate"
        elif isinstance(item, (dict, list)):
            if depth > limit:
                return "nesting too deep"
            if isinstance(item, dict):
                stack.extend((k, depth) for k in item)
                stack.extend((v, depth + 1) for v in item.values())
            else:
                stack.extend((v, depth + 1) for v in item)
    return None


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


async def serve(request: web.Request, app: apps.App, user: User, client: str, *,
                deadline: Optional[float] = None) -> Answer:
    """One ``POST /mcp`` of ``app`` of ``user`` from ``client``, at either door (this module's
    :func:`mcp_api` for local apps, core/connector/door.py for cloud apps): the body, of at most
    :data:`MAX_BODY` bytes, one JSON-RPC message (no batch), answered by core/connector/protocol.py. The
    app's last use (with its first-use and new-range notices) is recorded only for a well-formed
    message. With ``deadline``, the answer comes within it (core/connector/slow.py)."""
    try:
        raw = (await asyncio.wait_for(_read_at_most(request, MAX_BODY), BODY_SECONDS) if deadline is not None
               else await _read_at_most(request, MAX_BODY))
    except asyncio.TimeoutError:
        return 408, None, {}
    if raw is None:
        return 413, protocol.error(None, protocol.INVALID_REQUEST, "The request is too large"), {}
    try:
        message = json.loads(raw, parse_constant=_no_constant, parse_float=_finite)  # NaN, Infinity: not JSON
    except (ValueError, RecursionError):  # RecursionError: JSON nested deeper than Python parses
        message, unfit = None, "not JSON"
    else:
        # Before the size for its method: where the machine's stack lets Python parse a very deep body, it is
        # still a parse error, on every machine the same answer.
        unfit = _unfit(message)
        if not unfit and len(raw) > SMALL_BODY and not (isinstance(message, dict)
                                                        and message.get("method") == "tools/call"):
            return 413, protocol.error(None, protocol.INVALID_REQUEST, "The request is too large for its method"), {}
    if unfit:
        logger.info(f"POST /mcp from connected app {app.id}: a body that does not parse ({unfit})")
        return 400, protocol.error(None, protocol.PARSE_ERROR, "Parse error"), {}
    if isinstance(message, list):
        return 400, protocol.error(None, protocol.INVALID_REQUEST, "Batches are not supported"), {}
    if protocol.well_formed(message):
        if apps.touch(app, client):
            notices.first_use(user, app, client)
        else:
            notices.new_range(user, app, client)
    if deadline is None:
        reply = await protocol.answer(app, user, message, client=client)
    else:
        reply = await slow.within(lambda: protocol.answer(app, user, message, client=client), message, app.id,
                                  deadline)
    if reply is None:
        return 202, None, {}
    return 200, reply, {}


async def mcp_api(request: web.Request) -> web.StreamResponse:
    """POST /mcp on the main listener: a local app's call (:func:`serve`)."""
    user = request_user(request)
    app = apps.for_token(user, request_token_id(request))
    if app is None:
        return web.json_response(UNAUTHORIZED, status=401)
    status, body, headers = await serve(request, app, user, ratelimit.client_key(request))
    if state.paused():  # every app was paused while it ran: what it did stays done, its answer is not given
        return web.json_response(UNAUTHORIZED, status=401)
    if body is None:
        return web.Response(status=status, headers=headers)
    return web.json_response(body, status=status, headers=headers)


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
                              "levels": list(catalog.LEVELS), "path": MCP_PATH, "kinds": list(apps.KINDS),
                              "cloud": cloud_payload(), "paused": state.paused()})


async def create_app_api(request: web.Request) -> web.Response:
    """POST /api/connector/apps"""
    user = request_user(request)
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    try:
        token, app = apps.create(user, body.get("name"), body.get("addons", []), level=body.get("level"),
                                 allowed=body.get("allowed", []), expires_at=body.get("expires_at"),
                                 kind=body.get("kind", apps.LOCAL))
    except Invalid as e:
        return _invalid(e)
    # url: the whole address a cloud app is given to Claude with (a local app's is this server's own + path).
    return web.json_response({"app": _one(user, app), "token": token, "path": MCP_PATH,
                              "url": network.public_url() if app.kind == apps.CLOUD else None}, status=201)


async def update_app_api(request: web.Request) -> web.Response:
    """PATCH /api/connector/apps/{id}"""
    user = request_user(request)
    app = apps.get(user, request.match_info["id"])
    if app is None:
        return _not_found()
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    if "kind" in body and body["kind"] != app.kind:
        return _invalid(Invalid("kind", "An app's kind never changes: make a new one (and remove this one) instead."))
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
    limits.forget(app.id)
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
    return web.json_response({"held": [held_calls.to_wire(user, h) for h in held_calls.open_for(user)],
                              "paused": state.paused()})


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
    if action == "approve" and body.get("read") is not True:
        # Approved only from a card that showed the whole text and says so: the server cannot tell the card from
        # another screen of the same signed-in app (an older phone build's car or watch screen), so the card tells it.
        waiting = held_calls.get(user, request.match_info["id"])
        if waiting is None:
            return _not_found()
        if waiting.status == "waiting":
            logger.warning(f"Held call {waiting.id}: approve without read refused (an older client, or not the card)")
            return web.json_response({"error": "read_first", "detail": followup.READ_FIRST,
                                      "held": held_calls.to_wire(user, waiting)}, status=409)
    device = request_device(request)
    found, decided = await held_calls.answer(user, request.match_info["id"], action,
                                             surface=device.kind if device is not None else "api")
    if found is None:
        return _not_found()
    payload = held_calls.to_wire(user, found)
    stop = held_calls.blocked(user, found) if not decided and found.status == "waiting" and action == "approve" else None
    if stop is not None:
        return web.json_response({"error": stop[0], "detail": stop[1], "held": payload}, status=409)
    if not decided:
        return web.json_response({"error": "decided", "held": payload}, status=409)
    return web.json_response({"held": payload})


# --- The switch ------------------------------------------------------------------------------

def state_payload() -> Dict[str, Any]:
    """The connector's server-wide state: the switch, the public door, the requests it refused."""
    switch = state.switch()
    by = users.get(switch["changed_by"]) if switch.get("changed_by") else None
    # changed_by_name: who turned it on or off, as the page says it ("" when unknown or gone).
    return {**switch, "changed_by_name": by.name if by else "", "cloud": cloud_payload(), "refused": state.refused()}


@requires("manage_server")
async def state_api(request: web.Request) -> web.Response:
    """GET /api/connector/state"""
    return web.json_response(state_payload())


@requires("manage_server")
async def set_state_api(request: web.Request) -> web.Response:
    """PUT /api/connector/state {paused}"""
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    if not isinstance(body.get("paused"), bool):
        return _invalid(Invalid("paused", "paused must be true or false"))
    state.set_paused(body["paused"], by=request_user(request).id)
    return web.json_response(state_payload())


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
    app.router.add_get("/api/connector/state", state_api)
    app.router.add_put("/api/connector/state", set_state_api)
