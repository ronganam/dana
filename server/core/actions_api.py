"""HTTP routes for agent actions (docs/agent-actions.md).

Loaded by core/server.py through ``setup(app)``.

    GET    /api/shortcuts        the caller's learned phrases: [{id, phrase, does, active, times_used, last_used, ...}]
    DELETE /api/shortcuts/{id}   forget one of the caller's → {ok: true} | 404
    POST   /api/shortcuts/{id}/run  run an active phrase's stored call now, without the model (the car's
                                 Home buttons) → {ok, reply, result, undos: [{id, label}]} | 404 {ok: false, error}
    GET    /api/car/home         the car's Home screen (Android Auto): {phrases: [{id, phrase, does, tool,
                                 reply, times_used}]}, the most used active phrases
    POST   /api/undo/{id}        reverse one of the caller's changes (core/undo.py) → {ok, label} | 404
                                 | 409 {ok: false, error} when it is refused (changed since, no longer allowed)
    GET    /api/actions/log      "What Dana did" (core/action_log.py): the caller's log, newest first
                                 ?kind=action|approval&why=<why kind>&outcome=&q=&before=<cursor>&limit=
                                 → {entries, next, retention_days, can_change_retention} | 400 {error}
    PUT    /api/actions/log/settings {retention_days} (manage_server) → {retention_days} | 400 {error}

The thread (``session_id: "main"``) uses the ordinary assistant and session
routes.
"""
import logging

from aiohttp import web

from core import action_log, shortcuts, undo
from core.auth import request_user, requires
from core.undoable import UndoConflict
from core.addons.store import NotConnected
from core.same_origin import json_body

logger = logging.getLogger(__name__)


async def list_shortcuts_api(request: web.Request) -> web.Response:
    """GET /api/shortcuts → {enabled, learn_after, shortcuts: [...]}"""
    user = request_user(request)
    try:
        return web.json_response({
            "enabled": shortcuts.enabled(),
            "learn_after": shortcuts.LEARN_AFTER,
            "shortcuts": shortcuts.list_all(user.id),
        })
    except Exception as e:
        logger.error(f"Listing shortcuts failed: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


async def delete_shortcut_api(request: web.Request) -> web.Response:
    """DELETE /api/shortcuts/{id} → {ok: true} | 404"""
    if not shortcuts.delete(request_user(request).id, request.match_info["id"]):
        return web.json_response({"ok": False, "error": "No such shortcut."}, status=404)
    return web.json_response({"ok": True})


async def run_shortcut_api(request: web.Request) -> web.Response:
    """POST /api/shortcuts/{id}/run → {ok, reply, result, undos} | 404 {ok: false, error}"""
    try:
        return web.json_response(await shortcuts.run(request_user(request), request.match_info["id"]))
    except shortcuts.NotRunnable as e:
        return web.json_response({"ok": False, "error": str(e)}, status=404)


async def car_home_api(request: web.Request) -> web.Response:
    """GET /api/car/home → {phrases: [...]}"""
    return web.json_response(shortcuts.car_home(request_user(request)))


async def undo_api(request: web.Request) -> web.Response:
    """POST /api/undo/{id} → {ok, label} | 404 when expired, already used or
    another user's (the auth middleware made the request's user current)."""
    undo_id = request.match_info["id"]
    try:
        label = await undo.run(undo_id)
    except KeyError:
        return web.json_response({"ok": False, "error": "This can no longer be undone."}, status=404)
    except NotConnected:
        raise  # answered by core.auth.addon_middleware
    except UndoConflict as e:
        logger.info(f"Undo {undo_id} refused: {e}")
        return web.json_response({"ok": False, "error": str(e)}, status=409)
    except Exception as e:
        logger.error(f"Undo {undo_id} failed: {e}", exc_info=True)
        return web.json_response({"ok": False, "error": f"Undo failed: {e}"}, status=500)
    return web.json_response({"ok": True, "label": label})


async def action_log_api(request: web.Request) -> web.Response:
    """GET /api/actions/log → {entries: [...], next: cursor | null, retention_days, can_change_retention}"""
    user = request_user(request)
    q = request.query
    try:
        rows, cursor = action_log.entries(user, kind=q.get("kind") or None, why=q.get("why") or None,
                                          outcome=q.get("outcome") or None, query=q.get("q", ""),
                                          before=q.get("before", ""), limit=int(q.get("limit") or 50))
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    return web.json_response({"entries": rows, "next": cursor, "retention_days": action_log.retention_days(),
                              "can_change_retention": user.level.allows("manage_server")
                              and not action_log.retention_fixed()})


@requires("manage_server")
async def action_log_settings_api(request: web.Request) -> web.Response:
    """PUT /api/actions/log/settings {retention_days} → {retention_days} (server-wide)"""
    try:
        data = await json_body(request)
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)
    if not isinstance(data, dict):
        return web.json_response({"error": "Expected a JSON object"}, status=400)
    try:
        days = action_log.set_retention_days(data.get("retention_days"), by=request_user(request).id)
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    return web.json_response({"retention_days": days})


def setup(app: web.Application) -> None:
    app.router.add_get("/api/shortcuts", list_shortcuts_api)
    app.router.add_delete("/api/shortcuts/{id}", delete_shortcut_api)
    app.router.add_post("/api/shortcuts/{id}/run", run_shortcut_api)
    app.router.add_get("/api/car/home", car_home_api)
    app.router.add_post("/api/undo/{id}", undo_api)
    app.router.add_get("/api/actions/log", action_log_api)
    app.router.add_put("/api/actions/log/settings", action_log_settings_api)
