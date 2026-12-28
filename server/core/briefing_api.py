"""REST routes for the morning briefing (docs/people.md); ``setup(app)`` registers them. The people routes are the
people addon's (addons/people/api.py); the wake signal comes with the phone's other signals (``POST /api/signals``,
docs/signals.md).

Every route answers for the request's user. The read path the clients poll (``GET /api/briefing/today``) answers null
for a user who gets no briefing; the other routes answer 403 ``not_connected`` (``phone``).
"""
from __future__ import annotations

import logging

from aiohttp import web

from core import briefing
from core.auth import request_user
from core.same_origin import json_body

logger = logging.getLogger(__name__)


async def _json(request: web.Request) -> dict:
    try:
        data = await json_body(request)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# --- Briefing ----------------------------------------------------------------

async def briefing_today_api(request: web.Request) -> web.Response:
    """GET /api/briefing/today?generate=1&live=1 — the caller's briefing of today, with ``ideas`` (what Dana suggests now);
    with generate=1 it is made now if missing (null for a user who gets none); with live=1 its sections are read
    again (what is done since is gone, ``briefing.refreshed``)."""
    user = request_user(request)
    if not briefing.available(user):
        return web.json_response({"briefing": None})
    b = briefing.get_today(user)
    if not b and request.query.get("generate") in ("1", "true"):
        try:
            b = await briefing.ensure_today(user, trigger="app_open")
        except Exception as e:
            logger.warning(f"Briefing on demand failed: {e}")
    if b and request.query.get("live") in ("1", "true"):
        b = await briefing.refreshed(user, b)
    return web.json_response({"briefing": await briefing.with_ideas(user, b) if b else None})


async def briefing_generate_api(request: web.Request) -> web.Response:
    """POST /api/briefing/generate {deliver?: bool} — rebuild today's briefing (and push it)."""
    user = request_user(request)
    briefing.require(user)
    d = await _json(request)
    b = await briefing.build_and_store(user, trigger="manual")
    if d.get("deliver"):
        await briefing.deliver(b, user)
    return web.json_response({"briefing": await briefing.with_ideas(user, b)})


def setup(app: web.Application) -> None:
    r = app.router
    r.add_get("/api/briefing/today", briefing_today_api)
    r.add_post("/api/briefing/generate", briefing_generate_api)
