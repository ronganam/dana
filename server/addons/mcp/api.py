"""The MCP servers of the caller (docs/mcp.md); every route needs the ``mcp``
addon connected (403 ``not_connected``), and a server id of someone else
answers 404 like a missing one.

    GET    /api/mcp/servers                 → {servers: [<server>], can_run_commands}
    POST   /api/mcp/servers                 {name, url, headers?: {name: value}, token?} or (admins)
                                            {name, command: [program, args…], env?: {name: value}}
                                            → 201 <server> (its tools read at once: ``status`` ok / error)
    POST   /api/mcp/servers/{id}/reconnect  → <server> (the tool list read again)
    DELETE /api/mcp/servers/{id}            → {removed: true}

``<server>`` = ``{id, key, name, transport, url, command, headers, status,
error, refreshed_at, tools: [{name, tool, description, read_only}]}``:
``headers`` are the names only, ``command`` only for admins, never a secret.
"""

import asyncio
import logging

from aiohttp import web

from core.auth import request_user
from core.addons import crypto, store
from core.same_origin import json_body
from addons.mcp import client, servers, tools
from addons.mcp.addon import ADDON

logger = logging.getLogger(__name__)


def _refused(e: servers.Refused) -> web.Response:
    return web.json_response({"error": "invalid", "field": e.field, "message": str(e)}, status=400)


async def list_api(request: web.Request) -> web.Response:
    """GET /api/mcp/servers"""
    user = request_user(request)
    store.require(user, ADDON)
    return web.json_response({"servers": [tools.payload(s, user) for s in servers.list_for(user)],
                              "can_run_commands": user.level.allows(servers.COMMAND_CAPABILITY)})


async def add_api(request: web.Request) -> web.Response:
    """POST /api/mcp/servers"""
    user = request_user(request)
    store.require(user, ADDON)
    try:
        body = await json_body(request)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid", "field": "body", "message": "The body must be a JSON object."},
                                 status=400)
    command = body.get("command") or ()
    if isinstance(command, str) or not isinstance(command, (list, tuple)):
        return _refused(servers.Refused("command", "The command is a list: the program, then its arguments."))
    try:
        server = await asyncio.to_thread(
            servers.add, user, str(body.get("name") or ""), url=str(body.get("url") or ""),
            headers=body.get("headers") if isinstance(body.get("headers"), dict) else None,
            token=str(body.get("token") or ""), command=command,
            env=body.get("env") if isinstance(body.get("env"), dict) else None)
    except servers.Refused as e:
        return _refused(e)
    except crypto.CredentialsKeyError as e:
        logger.error(f"Storing an MCP server of user {user.id} failed: {e}")
        return web.json_response({"error": "credentials_key", "message": "The server cannot store secrets now."},
                                 status=503)
    server = await tools.refresh(user, server)
    logger.info(f"MCP server {server.key} added for user {user.id} ({server.transport}, {server.status})")
    return web.json_response(tools.payload(server, user), status=201)


async def reconnect_api(request: web.Request) -> web.Response:
    """POST /api/mcp/servers/{id}/reconnect"""
    user = request_user(request)
    store.require(user, ADDON)
    server = servers.get(user, request.match_info["id"])
    if server is None:
        return web.json_response({"error": "not_found"}, status=404)
    return web.json_response(tools.payload(await tools.refresh(user, server), user))


async def remove_api(request: web.Request) -> web.Response:
    """DELETE /api/mcp/servers/{id}"""
    user = request_user(request)
    store.require(user, ADDON)
    server = servers.get(user, request.match_info["id"])
    if server is None or not servers.remove(user, server.id):
        return web.json_response({"error": "not_found"}, status=404)
    tools.unregister(server)
    await client.close(server.id)
    logger.info(f"MCP server {server.key} removed by user {user.id}")
    return web.json_response({"removed": True})


def setup(app: web.Application) -> None:
    app.router.add_get("/api/mcp/servers", list_api)
    app.router.add_post("/api/mcp/servers", add_api)
    app.router.add_post("/api/mcp/servers/{id}/reconnect", reconnect_api)
    app.router.add_delete("/api/mcp/servers/{id}", remove_api)
