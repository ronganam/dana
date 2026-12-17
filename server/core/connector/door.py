"""The connector listener: Dana's public door for cloud connected apps (server/docs/connector.md, "The
public door"; docs/connector.md, "The network").

Its own aiohttp application on ``CONNECTOR_PORT`` (core/connector/network.py), not the main one
with routes removed: nothing of the rest of Dana is routed here (no static files, no ``/api``,
no ``/login``, no webhooks, no health page, no cookie is read, no CORS header is ever sent, no
``Server`` header). It knows ``/mcp``; every other path, every method, gets 404 with an empty
body, the same bytes whatever the path. On ``/mcp``, in this order, each refusal costing as little
as it can:

1. **The switch**: every connected app paused (core/connector/state.py) → 404, empty.
2. **The source address** (``network.client``: the socket's peer, or the trusted proxy's header)
   outside ``CONNECTOR_ALLOWED_CIDRS`` → 404, empty, before the body or a token is read.
3. **Method and shape**: not POST → 405 (``Allow: POST``: the transport's answer for a server that
   keeps no stream and no session); a browser's ``Origin`` → 403; not ``application/json`` → 415;
   a declared length over 256 KB → 413. All empty.
4. **The token** (``Authorization: Bearer``, or the same key alone in ``Authorization``,
   ``X-Api-Key`` or ``X-Auth-Token``; two different keys are none): only a cloud app's, on, not
   paused, not expired (``apps.cloud_for_token``) → else the main listener's 401
   ``{"error": "Unauthorized"}``, whatever was wrong. Wrong keys count against
   :data:`TOKEN_FAILURES` per address and overall; past it the answer stays the same 401 and a
   right key is still served (see :func:`_failed`).
5. Then the body (capped, read within ``api.BODY_SECONDS``), one JSON-RPC message, answered by
   the same protocol, policy, held calls and record as the main listener's ``/mcp``
   (``api.serve``), within ``CONNECTOR_DEADLINE_SECONDS`` (core/connector/slow.py).

Refusals before an app are counted per hour and reason (``state.count``), never stored one by
one. :func:`start` starts it when ``CONNECTOR_PORT`` is set and its settings hold (else it says
why in the log and starts nothing: no public surface, and cloud apps cannot be made).
"""

import asyncio
import logging
import os
import ssl
from typing import Any, Dict, Optional

from aiohttp import web

from core import ratelimit, users
from core.auth import CLOUD_LABEL, UNAUTHORIZED
from core.connector import api, apps, network, notices, state

logger = logging.getLogger(__name__)

CONFIG = web.AppKey("connector_config", network.Config)
TOKEN_HEADERS = ("X-Api-Key", "X-Auth-Token")
# Wrong keys on the connector listener: per source address and overall, in ten minutes. Past either the
# answer stays the same 401 and the admins are told (at most hourly); a right key is still served.
TOKEN_FAILURES = ratelimit.FailureLimit(per_client=20, overall=200, window=600.0)
TLS_CHECK_SECONDS = 3600.0


async def _no_server_header(request: web.Request, response: web.StreamResponse) -> None:
    # aiohttp names itself and its version in Server; this listener says nothing about what it is.
    response.headers.popall("Server", None)


def nothing(status: int = 404, headers: Optional[Dict[str, str]] = None) -> web.Response:
    """An empty answer: the same bytes for every refusal of a status."""
    return web.Response(status=status, headers=headers)


def unauthorized() -> web.Response:
    """The 401 of every wrong, unknown, paused, expired or other-kind key: the main listener's body."""
    return web.json_response(UNAUTHORIZED, status=401)


def presented_token(request: web.Request) -> str:
    """The key the request carries ("" for none, or for two that differ)."""
    found = set()
    for value in request.headers.getall("Authorization", []):
        value = value.strip()
        if value.lower() == "bearer":
            continue
        if value[:7].lower() == "bearer ":
            value = value[7:].strip()
        if value:
            found.add(value)
    for name in TOKEN_HEADERS:
        found.update(v.strip() for v in request.headers.getall(name, []) if v.strip())
    return found.pop() if len(found) == 1 else ""


def client_of(request: web.Request, cfg: network.Config) -> Optional[network.Address]:
    """The client's address by the rules (``network.client``), None: refuse."""
    peer = request.transport.get_extra_info("peername") if request.transport is not None else None
    host = peer[0] if isinstance(peer, (tuple, list)) and peer else None
    values = request.headers.getall(cfg.header, []) if cfg.header else []
    return network.client(host, values, cfg)


def _failed(client: str) -> None:
    """Count a wrong key from ``client``. Every key is 256 random bits, so guessing is pointless at any
    rate; refusing a right key after a stranger's failures would only let any of Anthropic's customers
    (who share these source addresses) lock the owner's Claude out. So the limit never refuses a right
    key: past it the same 401 goes on, the log goes quiet and the admins are told."""
    over = TOKEN_FAILURES.retry_after(client) is not None
    TOKEN_FAILURES.fail(client)
    if not over:
        logger.info(f"Connector listener: a wrong key from {client}")
        if TOKEN_FAILURES.retry_after(client) is not None:
            notices.token_burst(TOKEN_FAILURES.overall_count())


async def mcp(request: web.Request) -> web.StreamResponse:
    """``/mcp`` on the connector listener (the checks in this module's docstring, in order)."""
    cfg = request.app[CONFIG]
    if state.paused():
        state.count(state.PAUSED)
        return nothing()
    found = client_of(request, cfg)
    if not network.within(found, cfg.allowed):
        state.count(state.ADDRESS)
        return nothing()
    assert found is not None
    client = str(found)
    if request.method != "POST":
        state.count(state.SHAPE)
        return nothing(405, {"Allow": "POST"})
    if "Origin" in request.headers:
        logger.info(f"Connector listener: refused a request from {client} with a browser's Origin "
                    f"({request.headers.get('Origin', '')[:80]!r})")
        state.count(state.SHAPE)
        return nothing(403)
    if request.content_type != "application/json":
        state.count(state.SHAPE)
        return nothing(415)
    if request.content_length is not None and request.content_length > api.MAX_BODY:
        state.count(state.SHAPE)
        return nothing(413)
    token = presented_token(request)
    identity = users.identify_token(token) if token else None
    token_id = identity.token_id if identity is not None and identity.label == CLOUD_LABEL else ""
    owned = apps.cloud_for_token(token_id or "")  # looked up whatever the key, so every refusal costs the same
    if owned is None:
        state.count(state.TOKEN)
        _failed(client)
        return unauthorized()
    app, user = owned
    with users.acting_as(user):
        status, body, headers = await api.serve(request, app, user, client, deadline=cfg.deadline)
    if status in (400, 408, 413):
        state.count(state.SHAPE)
    if body is None:
        return nothing(status, headers)
    return web.json_response(body, status=status, headers=headers)


async def elsewhere(request: web.Request) -> web.StreamResponse:
    """Every other path, every method: 404, empty (counted as outside the ranges or a wrong path)."""
    found = client_of(request, request.app[CONFIG])
    state.count(state.PATH if network.within(found, request.app[CONFIG].allowed) else state.ADDRESS)
    return nothing()


async def _guarded(request: web.Request) -> web.StreamResponse:
    try:
        if request.path == network.PATH:
            return await mcp(request)
        return await elsewhere(request)
    except asyncio.CancelledError:
        raise
    except Exception:
        # Never a stack trace or a framework's page: one line in the log, an empty answer.
        logger.exception("Connector listener: a request failed")
        return nothing(500)


def build(cfg: network.Config) -> web.Application:
    """The connector listener's application: one handler for every path and method."""
    app = web.Application(client_max_size=api.MAX_BODY + 1)
    app[CONFIG] = cfg
    app.router.add_route("*", "/{tail:.*}", _guarded)
    app.on_response_prepare.append(_no_server_header)
    return app


def tls_context(cfg: network.Config) -> Optional[ssl.SSLContext]:
    """The listener's own TLS (``CONNECTOR_TLS_CERT`` / ``CONNECTOR_TLS_KEY``), or None (a proxy or tunnel
    terminates it). TLS 1.2 at least."""
    if not cfg.tls_cert or not cfg.tls_key:
        return None
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cfg.tls_cert, cfg.tls_key)
    return context


async def _reload_tls(cfg: network.Config, context: ssl.SSLContext) -> None:
    """Load the certificate again when its files change (a renewal), for the connections that follow."""
    assert cfg.tls_cert and cfg.tls_key
    seen = (os.path.getmtime(cfg.tls_cert), os.path.getmtime(cfg.tls_key))
    while True:
        await asyncio.sleep(TLS_CHECK_SECONDS)
        try:
            now = (os.path.getmtime(cfg.tls_cert), os.path.getmtime(cfg.tls_key))
            if now != seen:
                context.load_cert_chain(cfg.tls_cert, cfg.tls_key)
                seen = now
                logger.info("Connector listener: its TLS certificate was read again")
        except Exception as e:
            logger.error(f"Connector listener: the TLS certificate could not be read again (the old one stays): {e}")


_background: Dict[str, "asyncio.Task[Any]"] = {}


async def start() -> Optional[web.AppRunner]:
    """Start the connector listener when ``CONNECTOR_PORT`` is set and every setting holds; None (and one
    line in the log saying why) otherwise."""
    if not network.configured():
        logger.info("Connector listener: off (CONNECTOR_PORT is not set; cloud connected apps cannot be made)")
        return None
    try:
        cfg = network.config()
        context = tls_context(cfg)
    except (network.ConfigError, OSError, ssl.SSLError) as e:
        logger.error(f"Connector listener NOT started, and cloud connected apps cannot be made: {e}")
        return None
    runner = web.AppRunner(build(cfg))
    await runner.setup()
    await web.TCPSite(runner, cfg.host, cfg.port, ssl_context=context).start()
    if context is not None:
        _background["tls"] = asyncio.create_task(_reload_tls(cfg, context))
    logger.info(f"Connector listener on {'https' if context else 'http'}://{cfg.host}:{cfg.port}{network.PATH} "
                f"for {cfg.public_url}; sources: {', '.join(str(n) for n in cfg.allowed)}"
                + (f"; client address from {cfg.header} of {', '.join(str(n) for n in cfg.trusted)}"
                   if cfg.header else "; client address: the socket's peer"))
    return runner
