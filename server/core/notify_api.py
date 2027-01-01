"""Where Dana's messages reach the caller: Settings → Notifications (docs/access.md, "Delivery channels").

- ``GET /api/notify`` → ``{public_key, kinds: [{kind, label}], prefs: {webpush_kinds, glance_kinds}, browsers:
  [{id, browser, created_at, last_ok_at, last_error}], phone: bool, telegram: bool, has_channel: bool}``
- ``PUT /api/notify/prefs {webpush_kinds?, glance_kinds?}`` → the prefs
- ``POST /api/notify/webpush {subscription}`` → ``{id, browser}``: this browser's ``PushSubscription.toJSON()``
  (sent again whenever the page loads with one, so the server keeps it), until the browser's device is removed or its
  token revoked; 400 ``invalid_subscription``
- ``DELETE /api/notify/webpush {endpoint? , id?}`` → ``{ok}``
- ``POST /api/notify/test`` → ``{ok}``: a test message on the caller's browsers

Every route is the caller's own.
"""

import asyncio
from typing import Any, Dict

from aiohttp import web

from core import devices, notify, public_url, webpush
from core.auth import request_token_id, request_user
from core.same_origin import json_body


async def _json(request: web.Request) -> Dict[str, Any]:
    try:
        body = await json_body(request) if request.can_read_body else {}
    except Exception:
        body = {}
    return body if isinstance(body, dict) else {}


async def notify_api(request: web.Request) -> web.Response:
    """GET /api/notify — the caller's delivery choices and channels."""
    user = request_user(request)
    return web.json_response({
        "public_key": webpush.public_key(),
        "kinds": [{"kind": k, "label": label} for k, label in notify.KINDS],
        "prefs": notify.prefs(user),
        "browsers": webpush.subscriptions(user),
        "phone": notify.device_reaches(user),
        "telegram": user.telegram_chat_id is not None,
        "has_channel": notify.has_channel(user),
    })


async def prefs_api(request: web.Request) -> web.Response:
    """PUT /api/notify/prefs — the kinds that also go to browsers, and those shown on room screens."""
    body = await _json(request)
    lists = {k: body.get(k) for k in ("webpush_kinds", "glance_kinds")}
    if any(v is not None and not isinstance(v, list) for v in lists.values()):
        return web.json_response({"error": "invalid", "message": "Kinds are lists."}, status=400)
    return web.json_response(notify.set_prefs(request_user(request), **lists))


async def subscribe_api(request: web.Request) -> web.Response:
    """POST /api/notify/webpush — keep this browser's subscription."""
    user = request_user(request)
    body = await _json(request)
    try:
        out = await asyncio.to_thread(webpush.subscribe, user, body.get("subscription"),
                                      origin=public_url.base_url(request),
                                      browser=devices.browser_name(request.headers.get("User-Agent", "")),
                                      token_id=request_token_id(request))
    except webpush.Refused as e:
        return web.json_response({"error": "invalid_subscription", "message": str(e)}, status=400)
    return web.json_response(out)


async def unsubscribe_api(request: web.Request) -> web.Response:
    """DELETE /api/notify/webpush — forget a browser of the caller's."""
    body = await _json(request)
    ok = webpush.unsubscribe(request_user(request), str(body.get("endpoint") or ""), str(body.get("id") or ""))
    return web.json_response({"ok": ok})


async def test_api(request: web.Request) -> web.Response:
    """POST /api/notify/test — a test message on the caller's browsers."""
    user = request_user(request)
    ok = await webpush.send(user, "notify", {"title": "Dana", "text": "Notifications work on this browser.",
                                             "tag": "test"})
    return web.json_response({"ok": ok})


def setup(app: web.Application) -> None:
    """Register the delivery routes."""
    app.router.add_get("/api/notify", notify_api)
    app.router.add_put("/api/notify/prefs", prefs_api)
    app.router.add_post("/api/notify/webpush", subscribe_api)
    app.router.add_delete("/api/notify/webpush", unsubscribe_api)
    app.router.add_post("/api/notify/test", test_api)
