"""Answers kept on the home screen (core/kept.py, docs/kept.md), each user's own:

- ``POST /api/kept {ask}`` → 201 and the new answer, ``working``; 400 ``invalid``; 409 ``limit``
- ``GET /api/kept`` → ``{items: [...]}``, as they are
- ``GET /api/kept/{id}`` → one, brought up to date first when it is older than 5 minutes (``?fresh=1``: whatever its age)
- ``DELETE /api/kept/{id}`` → ``{ok: true}``

Another user's, or none: 404 ``not_found``."""

from aiohttp import web

from core import kept
from core.auth import request_user
from core.same_origin import json_body

NOT_FOUND = {"error": "not_found"}


async def add_api(request: web.Request) -> web.Response:
    """POST /api/kept"""
    try:
        data = await json_body(request)
    except ValueError:
        data = None
    ask = data.get("ask") if isinstance(data, dict) else None
    ask = " ".join(ask.split()) if isinstance(ask, str) else ""
    if not 1 <= len(ask) <= kept.ASK_CHARS:
        return web.json_response({"error": "invalid", "message": f"Ask something in up to {kept.ASK_CHARS} characters."}, status=400)
    try:
        return web.json_response(kept.add(request_user(request), ask), status=201)
    except kept.TooMany as e:
        return web.json_response({"error": "limit", "message": str(e)}, status=409)


async def list_api(request: web.Request) -> web.Response:
    """GET /api/kept"""
    return web.json_response({"items": kept.listed(request_user(request))})


async def one_api(request: web.Request) -> web.Response:
    """GET /api/kept/{id}"""
    found = await kept.current(request_user(request), request.match_info["id"], fresh=request.query.get("fresh") == "1")
    return web.json_response(found or NOT_FOUND, status=200 if found else 404)


async def delete_api(request: web.Request) -> web.Response:
    """DELETE /api/kept/{id}"""
    gone = kept.remove(request_user(request), request.match_info["id"])
    return web.json_response({"ok": True} if gone else NOT_FOUND, status=200 if gone else 404)


def setup(app: web.Application) -> None:
    app.router.add_post("/api/kept", add_api)
    app.router.add_get("/api/kept", list_api)
    app.router.add_get("/api/kept/{id}", one_api)
    app.router.add_delete("/api/kept/{id}", delete_api)
