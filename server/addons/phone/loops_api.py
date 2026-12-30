"""HTTP routes of open loops (addons/phone/loops.py; docs/notifications.md, "Open loops"):

- ``GET /api/loops?state=open|snoozed|done|dismissed|all&direction=waiting_on_me|waiting_on_them&person_id=&source=&limit=``
  → ``{loops: [Loop], counts: {waiting_on_me, waiting_on_them, proposals, snoozed, done, dismissed}}``
- ``POST /api/loops/{id}/act {action: done|dismiss|snooze|restore|reopen|keep, minutes?, until?}``
  → ``{ok, loop, message, undo_id}``

The shapes are in tests/fixtures/loops_web.json. Everything answers for the
caller, who must have ``phone`` (403 ``not_connected``); another user's loop is 404.
"""
from __future__ import annotations

from aiohttp import web
from core import pages_api
from core.same_origin import json_body

from addons.phone import loops
from addons.phone.access import phone_user


async def list_loops_api(request: web.Request) -> web.Response:
    """GET /api/loops — the caller's loops that have shown, with the counts."""
    user = phone_user(request)
    q = request.query
    state = q.get("state", "open")
    if state not in (*loops.STATES, "all"):
        return web.json_response({"error": f"state must be one of {', '.join(loops.STATES)}, all"}, status=400)
    direction = q.get("direction") or None
    if direction and direction not in loops.DIRECTIONS:
        return web.json_response({"error": f"direction must be one of {', '.join(loops.DIRECTIONS)}"}, status=400)
    source = q.get("source") or None
    if source and source not in loops.SOURCES:
        return web.json_response({"error": f"source must be one of {', '.join(loops.SOURCES)}"}, status=400)
    try:
        limit = int(q.get("limit", "100") or 100)
    except ValueError:
        return web.json_response({"error": "limit must be a number"}, status=400)
    items = loops.list_loops(user, None if state == "all" else state, direction, q.get("person_id") or None,
                             source, limit)
    return web.json_response({"loops": items, "counts": loops.counts(user)})


async def act_loop_api(request: web.Request) -> web.Response:
    """POST /api/loops/{id}/act — done, dismiss, snooze, restore / reopen, keep (with Undo)."""
    user = phone_user(request)
    try:
        body = await json_body(request)
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "Invalid JSON"}, status=400)
    try:
        res = loops.act(user, request.match_info["id"], str(body.get("action") or ""), body)
    except LookupError as e:
        return web.json_response({"error": str(e)}, status=404)
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    return web.json_response({"ok": True, **res})


def setup(app: web.Application) -> None:
    """Register the loops routes."""
    app.router.add_get("/loops", pages_api.index_handler)
    app.router.add_get("/loops/{id}", pages_api.index_handler)
    app.router.add_get("/api/loops", list_loops_api)
    app.router.add_post("/api/loops/{id}/act", act_loop_api)
