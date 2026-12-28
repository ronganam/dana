"""Routes of the looks add-on (docs/looks.md, "The API"). An idea is acted on through ``POST /api/now/act`` (``idea:<id>``)."""
from aiohttp import web

from core import clock, pages_api
from core.addons import store as addon_store
from core.auth import request_user
from core.same_origin import json_body
from addons.looks import ideas, look, store


async def list_api(request: web.Request) -> web.Response:
    """GET /api/ideas: ``{ideas, later, before, running, last}``: those shown, put off, and what became of the last ones."""
    user = request_user(request)
    addon_store.require(user, store.ADDON)
    now = clock.now()
    last = store.last_whole(user)
    return web.json_response({
        **ideas.on_the_day(user, now), "put_off": [ideas.to_wire(i, now) for i in store.ideas(user, (store.LATER,))],
        "before": [ideas.to_wire(i, now) for i in store.ideas(user, (store.DONE, store.NO, store.OVER, store.EXPIRED), limit=30)],
        "running": look.running(user), "last": last.isoformat(timespec="seconds") if last else None})


async def one_api(request: web.Request) -> web.Response:
    """GET /api/ideas/{id}."""
    user = request_user(request)
    addon_store.require(user, store.ADDON)
    i = store.idea(user, request.match_info["id"])
    if i is None:
        return web.json_response({"error": "not_found"}, status=404)
    return web.json_response({"idea": ideas.to_wire(i)})


async def seen_api(request: web.Request) -> web.Response:
    """POST /api/ideas/seen {ids}: the user looked at them."""
    user = request_user(request)
    addon_store.require(user, store.ADDON)
    ids = (await json_body(request) or {}).get("ids")
    ids = [i for i in ids if isinstance(i, str)][:50] if isinstance(ids, list) else []
    return web.json_response({"seen": store.seen(user, ids) if ids else 0})


async def look_api(request: web.Request) -> web.Response:
    """POST /api/looks: go over everything now; ``{running}`` (false: one was running already)."""
    user = request_user(request)
    addon_store.require(user, store.ADDON)
    return web.json_response({"started": look.begin(user, store.ASKED), "running": True})


def setup(app: web.Application) -> None:
    r = app.router
    r.add_get("/api/ideas", list_api)
    r.add_post("/api/ideas/seen", seen_api)
    r.add_get("/api/ideas/{id}", one_api)
    r.add_post("/api/looks", look_api)
    r.add_get("/ideas", pages_api.index_handler)
    r.add_get("/ideas/{id}", pages_api.index_handler)
