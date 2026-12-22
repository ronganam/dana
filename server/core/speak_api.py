"""The answers to what Dana says unasked (core/speak_choices.py, docs/speak.md):

- ``POST /api/says/{id} {answer}`` (``useful`` | ``knew`` | ``later`` | ``less`` | ``open``) → ``{ok, message,
  undo_id?}``; a refusal ``{ok: false, error}`` (404 when it is not the caller's)
"""

from aiohttp import web

from core import speak_choices
from core.auth import request_user
from core.same_origin import json_body


async def answer_api(request: web.Request) -> web.Response:
    """POST /api/says/{id} — the caller's answer to one thing Dana told them."""
    try:
        data = await json_body(request) if request.can_read_body else {}
    except Exception:
        raise web.HTTPBadRequest(text='{"error": "Invalid JSON"}', content_type="application/json")
    given = str(data.get("answer") or "") if isinstance(data, dict) else ""
    try:
        return web.json_response(speak_choices.answer(request_user(request), request.match_info["id"], given))
    except speak_choices.Refused as e:
        return web.json_response({"ok": False, "error": str(e)}, status=e.status)


def setup(app: web.Application) -> None:
    app.router.add_post("/api/says/{id}", answer_api)
