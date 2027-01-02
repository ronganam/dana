"""Authentication for the web server: every request resolves to a user (and,
when its token is a device's, to that device).

Trust model
-----------
* **Apps / scripts** send ``Authorization: Bearer <token>``: a user's token,
  looked up hashed in the DB (core/users.py): each app instance has its own,
  made by pairing (core/devices.py), and a script may have one issued with
  ``bin/dana users tokens issue``. ``API_TOKEN`` (env), when set, is the first
  admin's (a headless install).
* **Browsers** sign in once at ``/login`` with a pairing code (the browser
  becomes a device) or any valid token; a long-lived HttpOnly cookie
  (``dana_session``) holding an HMAC of the token (never the token itself) is
  set.
* **Inbound webhooks** (``/webhook/<addon>/<path>``, declared with
  ``@addon.webhook``: core/addons/webhooks.py) are reached without
  credentials and without a user; the webhook route verifies the sender
  (an HMAC signature, a shared secret or a per-connection URL token) before
  the addon's handler runs. Every other path needs credentials.
* **Connected apps' tokens** (core/connector/apps.py) are given to other
  apps. A token is an app's because a ``connected_apps`` row names it (its
  ``kind``: ``Identity.app_kind``), never because of its label: no device
  or script token may take an app's label (``users.reserved_label``), and a
  token with such a label but no app opens nothing (401 everywhere). A
  **local** app's token opens ``/mcp`` and nothing else (403 elsewhere),
  and ``/mcp`` takes no other credential; ``/mcp`` itself answers a token of
  no usable connected app (paused, expired) with 401. A **cloud** app's
  token opens nothing on this listener: every path answers it as a wrong
  token (401, never 403, never a redirect), whether it came as a Bearer
  token or as a cookie made from it; it is served only by the connector
  listener (core/connector/door.py).
* **Setup mode** (core/setup.py): no users and no ``API_TOKEN``: only the
  setup page, its API, ``/api/health`` and static files answer; everything
  else is 503 ``setup_required``.

An authenticated request carries its :class:`core.users.User` in
``request["user"]`` (handlers read it with :func:`request_user`) and its
:class:`core.devices.Device` in ``request["device"]`` (None for a token of no
device: :func:`request_device`); the device's ``last_seen_at`` is refreshed.
The id of the stored token it was made with is in ``request["token_id"]``
(:func:`request_token_id`; None for ``API_TOKEN``, local development or a
demo view).
An admin viewing the demo household (core/demo.py) has the demo user as
``request["user"]`` and themselves as ``request["viewer"]``
(:func:`viewed_demo_user`).
The handler runs with that user current (:func:`core.users.acting_as`), so
undo entries, usage records and tools inside the request know whose they
are. ``DANA_INSECURE_DEV=1`` without ``API_TOKEN`` (local development): a
request without credentials is the first admin. That mode listens on 127.0.0.1
only (:func:`bind_host`; ``core.server`` refuses any other address) and answers
only a request whose ``Host`` is this machine by a name no other site can take
(``localhost``, ``127.0.0.1``, ``[::1]``, any port, and the IP addresses in
``DANA_DEV_HOSTS``: ``10.0.2.2`` for the Android emulator): any other ``Host``,
every method, is refused with 421 before anything else, so a page that
rebinds its own name to 127.0.0.1 (DNS rebinding) can neither act as the
admin nor read an answer (:func:`dev_host_refused`).

Access (docs/access.md, "Enforcement"): endpoints about the whole server are
wrapped in :func:`requires` (403 ``{"error": "forbidden", "needs": <capability>}``
for a level without it), and :func:`addon_middleware` answers a handler
that needed an addon the user has not connected
(``core.addons.store.NotConnected``) with 403
``{"error": "not_connected", "addon": <name>}``.
"""

import functools
import ipaddress
import logging
import os
from pathlib import Path
from typing import Awaitable, Callable, Optional, Tuple

from aiohttp import web
from yarl import URL

from core import devices, proxies, ratelimit, same_origin, setup, users
from core.access import CAPABILITIES
from core.devices import Device, PairingError
from core.users import Identity, User
from core.addons import webhooks
from core.addons.store import NotConnected

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]

logger = logging.getLogger(__name__)

SESSION_COOKIE = "dana_session"
# An admin viewing the app as a demo user (core/demo_api.py): that user's id.
DEMO_VIEW_COOKIE = "dana_demo_view"
# Browsers cap cookie lifetime at 400 days.
SESSION_MAX_AGE = 400 * 24 * 3600

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

# Reachable without credentials. The app-update endpoints stay public so an
# installed app can always fetch an update (the APK holds no secrets);
# /api/app/upload is guarded by its own APP_PUBLISH_TOKEN. /api/pair and the
# setup API prove themselves with a code (rate-limited).
_PUBLIC_PATHS = frozenset({
    "/login",
    "/login/device",
    "/api/health",
    "/api/app/version",
    "/api/app/upload",
    "/api/pair",
    "/api/setup",
    "/api/setup/admin",
    "/sw.js",
    "/manifest.json",
})
_PUBLIC_PREFIXES = ("/static/", "/api/app/download/")

# What answers while the server waits for its first admin (core/setup.py).
_SETUP_PATHS = frozenset({"/setup", "/api/setup", "/api/setup/admin", "/api/health", "/sw.js", "/manifest.json"})

# The path of Dana's MCP endpoint and the label of the connected apps' tokens (core/connector/).
MCP_PATH = "/mcp"
MCP_LABEL = "mcp"
# The label of a cloud connected app's token: served only by the connector listener (core/connector/door.py).
CLOUD_LABEL = "mcp-cloud"
# Labels no device or script token may take (bin/dana users tokens issue, a device's name): connected apps'.
APP_LABELS = users.APP_LABELS
assert APP_LABELS == frozenset({MCP_LABEL, CLOUD_LABEL})
# What every refusal of a credential says (on /mcp too, whatever the token was).
UNAUTHORIZED = {"error": "Unauthorized"}

# Answers to a follow-up push: without credentials they prove themselves with the push's action token
# (core/followup_api.py); with credentials they are the caller's like any route.
ACTION_TOKEN_PATHS = frozenset({"/api/followup/reply", "/api/followup/answer"})

# Paths answered with 401 rather than a redirect to the login page.
_API_PREFIXES = ("/api/", "/webhook", "/media/")


# Local development's credential-less admin answers only requests addressed to these (any port): a page on
# another name that resolves to 127.0.0.1 (DNS rebinding) is same-origin with itself, not with Dana.
DEV_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# More addresses local development answers on, IP literals only (a name could be rebound): ``10.0.2.2``, the
# Android emulator's address for this machine.
DEV_HOSTS_ENV = "DANA_DEV_HOSTS"
MISDIRECTED = {"error": "misdirected", "detail": "DANA_INSECURE_DEV answers only localhost, 127.0.0.1, [::1] and "
                                                 "DANA_DEV_HOSTS."}


def dev_hosts() -> frozenset:
    """The hosts local development's credential-less admin answers (:data:`DEV_HOSTS` and ``DANA_DEV_HOSTS``).

    Raises:
        ValueError: ``DANA_DEV_HOSTS`` names something that is not an IP address (a name could be rebound to
            127.0.0.1 by anyone who controls its DNS, which is the attack this guards against).
    """
    extra = set()
    for part in (p.strip() for p in os.getenv(DEV_HOSTS_ENV, "").split(",")):
        if not part:
            continue
        try:
            extra.add(str(ipaddress.ip_address(part.strip("[]"))))
        except ValueError:
            raise ValueError(f"{DEV_HOSTS_ENV}: {part[:64]!r} is not an IP address; only addresses are taken (a name "
                             "could be pointed at this machine by another site: DNS rebinding).") from None
    return DEV_HOSTS | extra


def dev_host_refused(request: web.BaseRequest) -> Optional[web.Response]:
    """In local development (``DANA_INSECURE_DEV``, where a request without credentials is the first admin), the
    refusal of a request whose ``Host`` is not one of :func:`dev_hosts`; None otherwise. Every method: a GET's
    answer is readable by a page that rebound its own name to this machine."""
    if not users.insecure_dev():
        return None
    found = same_origin.host_port(request.headers.get("Host", ""))
    try:
        allowed = dev_hosts()
    except ValueError:
        allowed = DEV_HOSTS
    if found is not None and found[0] in allowed:
        return None
    logger.warning(f"Refused {request.method} {request.path}: DANA_INSECURE_DEV answers only this machine's own names "
                   f"(localhost, 127.0.0.1, [::1], {DEV_HOSTS_ENV}), not the Host this request named")
    return web.json_response(MISDIRECTED, status=421)


def bind_host() -> str:
    """Where the web server listens: 127.0.0.1 in insecure local development
    (``DANA_INSECURE_DEV=1`` without ``API_TOKEN``), every interface otherwise."""
    return "127.0.0.1" if users.insecure_dev() else "0.0.0.0"


def _is_public(path: str) -> bool:
    return path in _PUBLIC_PATHS or path.startswith(_PUBLIC_PREFIXES)


def _request_identity(request: web.Request) -> Tuple[Optional[Identity], bool]:
    """Who the request's credentials (Bearer token or session cookie; only
    the token on ``/mcp``) belong to, and whether it was the Bearer token
    (not a browser's ambient credential: core/same_origin.py)."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        found = users.identify_token(auth[7:])
        if found:
            return found, True
    if request.path == MCP_PATH:
        return None, False
    return users.identify_session_cookie(request.cookies.get(SESSION_COOKIE, "")), False


def _safe_next(target: str) -> str:
    """``target`` when it is a path on this server (``same_origin.local_path``: the one rule), else ``/``."""
    return same_origin.local_path(target) or "/"


def request_user(request: web.Request) -> User:
    """The user an authenticated request belongs to.

    Raises:
        web.HTTPUnauthorized: the request has no user (a public or inbound path).
    """
    user = request.get("user")
    if user is None:
        raise web.HTTPUnauthorized(text='{"error": "Unauthorized"}', content_type="application/json")
    return user


def request_device(request: web.Request) -> Optional[Device]:
    """The device an authenticated request was made from (its own token), or
    None (a token of no device, ``API_TOKEN``, local development)."""
    return request.get("device")


def request_token_id(request: web.Request) -> Optional[str]:
    """The id of the stored token an authenticated request was made with
    (never the token), or None (``API_TOKEN``, local development, a demo view)."""
    return request.get("token_id")


def still_signed_in(request: web.Request) -> bool:
    """Whether the token an open stream was let in with still exists. A stream
    (SSE, WebSocket) asks before each thing it sends or takes, and at each
    heartbeat, and ends when the answer is no: a removed device gets nothing
    more on a connection it already had. Always true without a stored token."""
    token_id = request_token_id(request)
    return token_id is None or users.token_exists(token_id)


def requires(capability: str) -> Callable[[Handler], Handler]:
    """Wrap a handler so only users whose access level has ``capability``
    (core/access.py) reach it; anyone else gets 403
    ``{"error": "forbidden", "needs": capability}``.

    Raises:
        ValueError: (at decoration) no such capability.
    """
    if capability not in CAPABILITIES:
        raise ValueError(f"Unknown capability {capability!r} (known: {', '.join(CAPABILITIES)})")

    def decorator(handler: Handler) -> Handler:
        @functools.wraps(handler)
        async def wrapped(request: web.Request) -> web.StreamResponse:
            user = request_user(request)
            if not user.level.allows(capability):
                logger.info(f"Refused {request.method} {request.path} for user {user.id}: needs {capability}")
                return web.json_response({"error": "forbidden", "needs": capability}, status=403)
            return await handler(request)
        return wrapped
    return decorator


def not_connected_response(error: NotConnected) -> web.Response:
    """The answer to a request that needed an addon the user has not connected."""
    return web.json_response({"error": "not_connected", "addon": error.addon}, status=403)


@web.middleware
async def addon_middleware(request: web.Request, handler: Handler) -> web.StreamResponse:
    """Turn a :class:`NotConnected` raised by a handler (a direct call of a
    tool function with ``store.require``) into :func:`not_connected_response`.
    Handlers with a catch-all ``except`` re-raise it so it gets here."""
    try:
        return await handler(request)
    except NotConnected as e:
        logger.info(f"{request.method} {request.path}: {e}")
        return not_connected_response(e)


def viewed_demo_user(request: web.Request, user: User) -> Optional[User]:
    """The demo user ``user`` is viewing the app as (the ``dana_demo_view``
    cookie; core/demo_api.py), or None: only for a caller who may manage users,
    only a demo user, never on ``/api/demo*`` (the admin's own way back)."""
    wanted = request.cookies.get(DEMO_VIEW_COOKIE, "")
    if not wanted or request.path.startswith("/api/demo") or not user.level.allows("manage_users"):
        return None
    found = users.get(wanted)
    return found if found is not None and found.demo else None


async def _as(identity: Identity, request: web.Request, handler: Handler) -> web.StreamResponse:
    user = identity.user
    device = devices.by_token_id(identity.token_id)
    if device is not None and device.user_id != user.id:
        device = None
    if device is not None:
        devices.touch(device)
    token_id = identity.token_id
    viewed = viewed_demo_user(request, user)
    if viewed is not None:
        request["viewer"] = user
        user, device, token_id = viewed, None, None
    request["user"] = user
    request["device"] = device
    request["token_id"] = token_id
    with users.acting_as(user):
        return await handler(request)


_SETUP_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport"
content="width=device-width, initial-scale=1.0"><title>Dana · Set up</title><style>body{margin:0;min-height:100vh;
display:grid;place-items:center;padding:16px;background:#2b2521;color:#f7f5f0;font:15px/1.5 Inter,system-ui,sans-serif}
p{max-width:420px;color:#c9c0ad}</style></head><body><main><h1>Dana is not set up yet</h1><p>Open the setup link
the server wrote to its log when it started (it ends in <code>/setup?code=…</code>).</p></main></body></html>"""


def setup_required_response(request: web.Request) -> web.Response:
    """503 while the server waits for its first admin: ``setup_required`` (a
    page saying where the setup link is, for a browser opening a page)."""
    if request.method == "GET" and not request.path.startswith(_API_PREFIXES):
        return web.Response(text=_SETUP_PAGE, content_type="text/html", status=503)
    return web.json_response({"error": "setup_required"}, status=503)


# Device kinds whose app signs a WebView in (the wall tablet's and the TV's dashboards).
WEBVIEW_KINDS = devices.ROLE_KINDS


def legacy_webview_login(request: web.BaseRequest) -> bool:
    """``request`` has the shape of an installed tablet's or TV's app signing its WebView in with ``postUrl`` on
    plain HTTP: ``POST /login``, ``Origin: null`` and no ``Sec-Fetch-Site`` (a browser sends no fetch metadata to
    an origin that is not potentially trustworthy, and a ``postUrl`` has no origin). The same shape is what a
    sandboxed frame on another plain-HTTP page can send, so :func:`login_submit` then takes only a paired tablet's
    or TV's own token (docs/access.md, "Security rules"). Over HTTPS the WebView says ``Sec-Fetch-Site: none``."""
    return (request.method == "POST" and request.path == "/login" and "Sec-Fetch-Site" not in request.headers
            and request.headers.get("Origin", "").strip() == "null" and proxies.plain_http(request))


def _cross_origin(request: web.Request) -> Optional[web.Response]:
    """The refusal of a request another origin's page made a browser send (core/same_origin.py), or None. Only
    a request that could change something, and never one a Bearer token authenticated (``/mcp`` takes nothing
    else: no cookie, no credential-less admin, so a page can make a browser send it nothing that counts). An older
    tablet's or TV's sign-in on plain HTTP is let through to :func:`login_submit`, marked, for its own check."""
    if request.path == MCP_PATH or not same_origin.guarded(request) or _request_identity(request)[1]:
        return None
    if legacy_webview_login(request):
        request["webview_login"] = True
        return None
    why = same_origin.foreign(request)
    return same_origin.refused(request, why) if why else None


@web.middleware
async def auth_middleware(request: web.Request, handler: Handler) -> web.StreamResponse:
    misdirected = dev_host_refused(request)  # local development only: no other name reaches its credential-less admin
    if misdirected is not None:
        return misdirected
    if webhooks.is_inbound(request.path) and not setup.required():
        return await handler(request)  # the sender proves itself (core/addons/webhooks.py)
    # Another origin's page: refused before anything, the login and setup forms included (no login CSRF).
    foreign = _cross_origin(request)
    if foreign is not None:
        return foreign
    if setup.required():
        if request.path in _SETUP_PATHS or request.path.startswith("/static/"):
            return await handler(request)
        return setup_required_response(request)
    if _is_public(request.path):
        return await handler(request)
    identity, _ = _request_identity(request)
    # A cloud app's token (and an app-labelled token of no app) is a wrong token here, on every path.
    if identity and identity.app_kind not in ("", "local"):
        return web.json_response(UNAUTHORIZED, status=401)
    if identity and (identity.app_kind == "local") != (request.path == MCP_PATH):
        if request.path == MCP_PATH:  # the same 401 as a wrong token: a valid one of another kind is not told apart
            return web.json_response(UNAUTHORIZED, status=401)
        return web.json_response({"error": "forbidden", "detail": "an mcp token opens only /mcp"}, status=403)
    if identity:
        return await _as(identity, request, handler)
    if request.path == MCP_PATH:  # every method, never a redirect to /login (docs/connector.md)
        return web.json_response(UNAUTHORIZED, status=401)
    if users.insecure_dev():
        admin = users.first_admin()
        if admin:
            return await _as(Identity(admin, None), request, handler)
        return await handler(request)
    if request.path in ACTION_TOKEN_PATHS:
        return await handler(request)

    if request.method == "GET" and not request.path.startswith(_API_PREFIXES):
        raise web.HTTPFound(URL("/login").with_query(next=request.path_qs))
    return web.json_response(UNAUTHORIZED, status=401)


async def login_page(request: web.Request) -> web.StreamResponse:
    """GET /login"""
    return web.FileResponse(_STATIC_DIR / "login.html")


def set_session_cookie(request: web.Request, response: web.StreamResponse, token: str) -> None:
    """Sign the browser in with ``token``: the ``dana_session`` cookie (an HMAC of it)."""
    response.set_cookie(
        SESSION_COOKIE,
        users.session_cookie_value(token),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="Lax",
        secure=proxies.https(request),
        path="/",
    )


async def login_submit(request: web.Request) -> web.StreamResponse:
    """POST /login — a pairing code (this browser becomes a device of the
    code's user) or a valid token, exchanged for a session cookie. Without an
    origin on plain HTTP (:func:`legacy_webview_login`: an installed tablet's or
    TV's app before ``/login/device``), only a paired tablet's or TV's own token."""
    form = await request.post()
    next_url = _safe_next(str(form.get("next") or request.query.get("next") or "/"))
    submitted = str(form.get("token") or "").strip()

    def refused(error: str) -> web.HTTPFound:
        return web.HTTPFound(URL("/login").with_query(error=error, next=next_url))

    token = submitted
    if request.get("webview_login"):
        # No origin to check (an older tablet's or TV's postUrl on plain HTTP): only that device's own token.
        # A token that opens nothing gets the usual answer (the app reads it as unpaired); a valid one of anything
        # but a tablet or a TV is refused as another origin's request (login CSRF needs such a token).
        found = users.identify_token(submitted)
        if found is None or found.app_kind:
            logger.warning(f"Failed web login from {request.remote}")
            raise refused("1")
        device = devices.by_token_id(found.token_id)
        if device is None or device.kind not in WEBVIEW_KINDS or device.user_id != found.user.id:
            return same_origin.refused(request, "Origin null: not a paired tablet's or TV's own token")
    elif devices.looks_like_code(submitted):
        key = ratelimit.client_key(request)
        if ratelimit.PAIRING_FAILURES.retry_after(key):
            raise refused("limited")
        try:
            token, _, _ = devices.redeem(submitted, kind="browser",
                                         name=devices.browser_name(request.headers.get("User-Agent", "")))
        except PairingError as e:
            if e.error == "wrong_kind":
                raise refused("kind")
            ratelimit.PAIRING_FAILURES.fail(key)
            logger.warning(f"Failed web login (pairing code) from {key}")
            raise refused("1")
    else:
        found = users.identify_token(submitted)
        if found is None or found.app_kind:
            logger.warning(f"Failed web login from {request.remote}")
            raise refused("1")

    response = web.HTTPFound(next_url)
    set_session_cookie(request, response, token)
    raise response


def _bearer(request: web.BaseRequest) -> str:
    auth = request.headers.get("Authorization", "")
    return auth[7:].strip() if auth[:7].lower() == "bearer " else ""


async def device_login(request: web.Request) -> web.StreamResponse:
    """GET /login/device?next=<path> with ``Authorization: Bearer <token>``: an app's WebView (the tablet's and
    the TV's dashboards) signed in with its own token, sent as a header (``WebView.loadUrl`` with headers), never
    in a URL, a form or a page. The session cookie is set and the WebView sent on to ``next``. No other origin's
    page can make a browser send that header, so there is nothing to forge (no form, no ``Origin`` to judge).
    A token that opens nothing here: back to ``/login?error=1`` (what the apps read as "unpaired")."""
    next_url = _safe_next(str(request.query.get("next") or "/"))
    token = _bearer(request)
    found = users.identify_token(token) if token else None
    if found is None or found.app_kind:
        logger.warning(f"Failed device sign-in from {request.remote}")
        raise web.HTTPFound(URL("/login").with_query(error="1", next=next_url), headers={"Cache-Control": "no-store"})
    response = web.HTTPFound(next_url, headers={"Cache-Control": "no-store"})
    set_session_cookie(request, response, token)
    raise response


def setup_auth(app: web.Application) -> None:
    """Install the auth middleware (then the addon middleware, inside
    it) and the login routes on ``app``."""
    app.middlewares.append(auth_middleware)
    app.middlewares.append(addon_middleware)
    app.router.add_get("/login", login_page)
    app.router.add_post("/login", login_submit)
    app.router.add_get("/login/device", device_login)
    if users.insecure_dev():
        hosts = dev_hosts()  # a DANA_DEV_HOSTS that is not addresses stops the start (ValueError)
        logger.warning("!!! DANA_INSECURE_DEV=1 without API_TOKEN: every request without credentials is the "
                       "first admin. Local development only (listening on 127.0.0.1, answering only Host "
                       f"{', '.join(sorted(hosts))}). !!!")
