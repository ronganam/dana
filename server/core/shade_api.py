"""The state of the user's notifications (core/shade.py, docs/shade.md):

- ``GET /api/shade`` → ``{at, count, needs, know, more?, partial?}``: what the ``shade`` event carries
- ``POST /api/shade/seen {ids}`` → ``{ok, count}``: the caller saw these good-to-know things
"""

from aiohttp import web

from core import shade
from core.auth import request_user
from core.same_origin import json_body


async def state_api(request: web.Request) -> web.Response:
    """GET /api/shade — what needs the caller and what is good to know."""
    return web.json_response(await shade.state(request_user(request)))


async def seen_api(request: web.Request) -> web.Response:
    """POST /api/shade/seen — the caller saw these good-to-know things."""
    try:
        data = await json_body(request) if request.can_read_body else {}
    except Exception:
        raise web.HTTPBadRequest(text='{"error": "Invalid JSON"}', content_type="application/json")
    ids = data.get("ids") if isinstance(data, dict) else None
    if not isinstance(ids, list):
        return web.json_response({"ok": False, "error": "ids must be a list"}, status=400)
    return web.json_response({"ok": True, "count": shade.seen(request_user(request), ids)})


def setup(app: web.Application) -> None:
    app.router.add_get("/api/shade", state_api)
    app.router.add_post("/api/shade/seen", seen_api)
