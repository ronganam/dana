"""Add-on screens over HTTP (docs/screens.md; core/screens.py).

    GET  /api/screens                         → {version, screens: [{addon, id, title, icon, text, order, web}]}
    GET  /api/screens/{addon}/{id}?<params>   → the screen's wire form (core.screens.render)
    POST /api/screens/{addon}/act {action | tool, args?, confirmed?}
                                              → {ok, message, undo_id?, open?}

Every signed-in user, for the addons active for them: an addon they do not
have answers 403 ``not_connected`` (the middleware), an unknown addon, screen,
action or tool 404 ``not_found``. A screen the addon cannot draw: 502
``{"error": "screen_invalid"}`` (logged). A refused action: its status with
``{"error": "refused", "message"}``. A tool that needs the person's OK called
without ``confirmed: true``: 409 ``{"error": "needs_confirmation", "confirm":
<question>}``; the client asks and sends it again with ``confirmed``.
"""

import asyncio
import json
import logging
from typing import Any, Dict

from aiohttp import web

from core import screens
from core.auth import request_user
from core.same_origin import json_body

logger = logging.getLogger(__name__)
NOT_FOUND = {"error": "not_found"}


async def list_api(request: web.Request) -> web.Response:
    """GET /api/screens"""
    return web.json_response({"version": screens.VERSION, "screens": screens.listed(request_user(request))})


async def screen_api(request: web.Request) -> web.Response:
    """GET /api/screens/{addon}/{id}"""
    user = request_user(request)
    try:
        wire = await screens.render(user, request.match_info["addon"], request.match_info["id"],
                                    dict(request.query))
    except LookupError:
        return web.json_response(NOT_FOUND, status=404)
    except screens.Refused as e:
        return web.json_response({"error": "refused", "message": str(e)}, status=e.status)
    except screens.ScreenError:
        return web.json_response({"error": "screen_invalid"}, status=502)
    except asyncio.TimeoutError:
        return web.json_response({"error": "timeout"}, status=504)
    return web.json_response(wire)


async def act_api(request: web.Request) -> web.Response:
    """POST /api/screens/{addon}/act"""
    try:
        body: Any = await json_body(request)
    except (json.JSONDecodeError, ValueError):
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid", "detail": "a JSON object is expected"}, status=400)
    action, tool = body.get("action") or "", body.get("tool") or ""
    args: Dict[str, Any] = body.get("args") if isinstance(body.get("args"), dict) else {}
    if not isinstance(action, str) or not isinstance(tool, str):
        return web.json_response({"error": "invalid"}, status=400)
    try:
        out = await screens.act(request_user(request), request.match_info["addon"], action=action, tool=tool,
                                args=args, confirmed=body.get("confirmed") is True)
    except LookupError:
        return web.json_response(NOT_FOUND, status=404)
    except screens.NeedsConfirmation as e:
        return web.json_response({"error": "needs_confirmation", "confirm": e.question}, status=409)
    except screens.Refused as e:
        return web.json_response({"error": "refused", "message": str(e)}, status=e.status)
    except screens.ScreenError:
        return web.json_response({"error": "screen_invalid"}, status=502)
    except asyncio.TimeoutError:
        return web.json_response({"error": "timeout"}, status=504)
    return web.json_response(out)


def setup(app: web.Application) -> None:
    app.router.add_get("/api/screens", list_api)
    app.router.add_post("/api/screens/{addon}/act", act_api)
    app.router.add_get("/api/screens/{addon}/{id}", screen_api)
