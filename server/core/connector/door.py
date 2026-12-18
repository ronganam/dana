"""The connector listener: Dana's public door for cloud connected apps (server/docs/connector.md, "The
public door"; docs/connector.md, "The network").

Its own low-level aiohttp server on ``CONNECTOR_PORT`` (core/connector/network.py), not an
``Application`` and not the main one with routes removed: nothing of the rest of Dana is reached
from here (no static files, no ``/api``, no ``/login``, no webhooks, no health page, no cookie is
read, no CORS header is ever sent). One handler (:func:`handle`) sees every request, ``CONNECT``
and ``OPTIONS *`` included. Its own protocol (:class:`_Protocol`) answers a request aiohttp cannot
parse with an empty 400 and logs one line without a byte of it; no answer carries a ``Server``
header (:class:`_Request`); there is no access log; a connection must deliver each request's
headers within :data:`HEAD_SECONDS` and is closed after :data:`IDLE_SECONDS` idle.

In this order, each refusal costing as little as it can:

1. **The source address** (``network.client``: the socket's peer, or the trusted proxy's header)
   outside ``CONNECTOR_ALLOWED_CIDRS`` → 404, empty. Arithmetic only: no database, no file.
2. **The switch**: every connected app paused (core/connector/state.py, read from memory) → 404, empty.
3. **The ceiling**: more than ``CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS`` from this address or
   ``CONNECTOR_REQUESTS_PER_SECOND`` in all in this second → 429, empty, ``Retry-After: 1``.
4. **The path**: anything but ``/mcp`` → 404, empty.
5. **Method and shape**: not POST → 405 (``Allow: POST``: the transport's answer for a server that
   keeps no stream and no session); a browser's ``Origin`` → 403; not ``application/json`` → 415;
   a declared length over 256 KB → 413. All empty.
6. **The key** (``Authorization: Bearer``, or the same key alone in ``Authorization``,
   ``X-Api-Key`` or ``X-Auth-Token``; two different keys are none): only a cloud app's, on, not
   paused, not expired → else the main listener's 401 ``{"error": "Unauthorized"}``, whatever was
   wrong. No key: no lookup at all. A key: the in-memory token table, then (only for a stored
   token) one indexed lookup of its connected app; the app's row says it is a cloud app, never the
   token's label. Unknown keys count against :data:`TOKEN_FAILURES` per address and overall (past
   it the answer stays the same 401 and a right key is still served: see :func:`_failed`); a key
   of the user's own app that is paused or expired is counted apart (``inactive``) and is not a
   wrong key.
7. Then ``Expect: 100-continue`` is answered, the body read (capped, within ``api.BODY_SECONDS``),
   one JSON-RPC message, answered by the same protocol, policy, held calls and record as the main
   listener's ``/mcp`` (``api.serve``), within ``CONNECTOR_DEADLINE_SECONDS`` (core/connector/slow.py).
   If the switch was turned on while it ran, its answer is not given: the caller gets the paused
   door's 404.

Refusals before an app are counted per hour and reason (``state.count``), never stored one by
one, never logged one by one. :func:`start` starts it when ``CONNECTOR_PORT`` is set and its
settings hold (else it says why in the log and starts nothing: no public surface, and cloud apps
cannot be made).
"""

import asyncio
import json
import logging
import os
import ssl
import time
from typing import Any, Dict, Optional

from aiohttp import web
from aiohttp.http import HttpVersion11
from aiohttp.web_protocol import RequestHandler

from core import ratelimit, users
from core.auth import UNAUTHORIZED
from core.connector import api, apps, network, notices, state

logger = logging.getLogger(__name__)

TOKEN_HEADERS = ("X-Api-Key", "X-Auth-Token")
# Wrong keys on the connector listener: per source address and overall, in ten minutes. Past either the
# answer stays the same 401 and the admins are told; a right key is still served.
TOKEN_FAILURES = ratelimit.FailureLimit(per_client=20, overall=200, window=600.0)
TLS_CHECK_SECONDS = 3600.0
# A connection must deliver a request's headers within this many seconds of their first byte (or of the
# connection's start), and is closed after this many seconds idle between requests.
HEAD_SECONDS = 10.0
IDLE_SECONDS = 75.0


# --- The transport ------------------------------------------------------------------------------

class _Request(web.BaseRequest):
    """A request on the connector listener: no answer to it names the server (aiohttp sets ``Server``
    before this hook and writes the headers after it)."""

    async def _prepare_hook(self, response: web.StreamResponse) -> None:
        response.headers.popall("Server", None)


class _Protocol(RequestHandler):
    """aiohttp's connection handler with what the door needs: an empty answer to what cannot be parsed,
    one line in the log without a byte of the request, and a deadline for a request's headers."""

    _head_timer: Optional[asyncio.TimerHandle] = None
    _head_count = 0

    def handle_error(self, request: web.BaseRequest, status: int = 500, exc: Optional[BaseException] = None,
                     message: Optional[str] = None) -> web.StreamResponse:
        # aiohttp's own answer echoes the offending bytes (a key in a folded header among them) and logs a
        # traceback holding them: here, one line naming only the kind of error, and an empty answer.
        logger.info(f"Connector listener: refused a request it could not read ({status}, "
                    f"{type(exc).__name__ if exc is not None else 'error'})")
        state.count(state.SHAPE)
        if request.writer.output_size > 0:
            raise ConnectionError("the answer had started")
        response = web.Response(status=status if 400 <= status < 600 else 400)
        response.force_close()
        return response

    def log_exception(self, *args: Any, **kw: Any) -> None:
        exc = kw.get("exc_info")
        logger.warning(f"Connector listener: {args[0] if args else 'an error'}"
                       f"{f' ({type(exc).__name__})' if isinstance(exc, BaseException) else ''}")

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        super().connection_made(transport)
        self._arm_head()

    def connection_lost(self, exc: Optional[BaseException]) -> None:
        self._disarm_head()
        super().connection_lost(exc)

    def data_received(self, data: bytes) -> None:
        before = self._request_count
        super().data_received(data)
        if self._request_count != before:
            self._disarm_head()
        elif data and self._head_timer is None:
            self._arm_head()

    def _arm_head(self) -> None:
        self._disarm_head()
        self._head_count = self._request_count
        self._head_timer = self._loop.call_later(HEAD_SECONDS, self._head_late)

    def _disarm_head(self) -> None:
        if self._head_timer is not None:
            self._head_timer.cancel()
            self._head_timer = None

    def _head_late(self) -> None:
        self._head_timer = None
        waiting = self._waiter is not None and not self._waiter.done() and not self._messages
        if self._request_count == self._head_count and waiting:
            self.force_close()  # still no whole request line and headers: a slow sender is not waited for


class _Server(web.Server):
    def __call__(self) -> RequestHandler:
        return _Protocol(self, loop=self._loop, **self._kwargs)


def _make_request(message: Any, payload: Any, protocol: Any, writer: Any, task: Any) -> web.BaseRequest:
    return _Request(message, payload, protocol, writer, task, protocol._loop)


# --- Answers ------------------------------------------------------------------------------------

def _dumps(value: Any) -> str:
    """JSON as the standard has it: never NaN or Infinity (refused rather than written)."""
    return json.dumps(value, allow_nan=False)


def nothing(status: int = 404, headers: Optional[Dict[str, str]] = None) -> web.Response:
    """An empty answer: the same bytes for every refusal of a status."""
    return web.Response(status=status, headers=headers)


def unauthorized() -> web.Response:
    """The 401 of every wrong, unknown, paused, expired or other-kind key: the main listener's body."""
    return web.json_response(UNAUTHORIZED, status=401)


def presented_token(request: web.BaseRequest) -> str:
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


def client_of(request: web.BaseRequest, cfg: network.Config) -> Optional[network.Address]:
    """The client's address by the rules (``network.client``), None: refuse."""
    peer = request.transport.get_extra_info("peername") if request.transport is not None else None
    host = peer[0] if isinstance(peer, (tuple, list)) and peer else None
    values = request.headers.getall(cfg.header, []) if cfg.header else []
    return network.client(host, values, cfg)


def _failed(client: str) -> None:
    """Count an unknown key from ``client``. Every key is 256 random bits, so guessing is pointless at any
    rate; refusing a right key after a stranger's failures would only let any of Anthropic's customers
    (who share these source addresses) lock the owner's Claude out. So the limit never refuses a right
    key: past it the same 401 goes on, the log goes quiet and the admins are told (core/connector/notices.py)."""
    over = TOKEN_FAILURES.retry_after(client) is not None
    TOKEN_FAILURES.fail(client)
    notices.wrong_key()
    if not over:
        logger.info(f"Connector listener: a wrong key from {client}")
    if TOKEN_FAILURES.retry_after(client) is not None:
        notices.token_burst()  # tells only when a burst starts (and its total an hour later)


class Door:
    """The connector listener's request handler for one :class:`network.Config`."""

    def __init__(self, cfg: network.Config) -> None:
        self.cfg = cfg
        self.ceiling = ratelimit.Ceiling(per_client=cfg.per_address, overall=cfg.per_second)

    async def __call__(self, request: web.BaseRequest) -> web.StreamResponse:
        try:
            return await self.handle(request)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # Never a stack trace or a framework's page, never the request's bytes: one line, an empty answer.
            tb = e.__traceback__
            while tb is not None and tb.tb_next is not None:
                tb = tb.tb_next
            where = f"{os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno}" if tb is not None else "?"
            logger.error(f"Connector listener: a request failed ({type(e).__name__} at {where})")
            return nothing(500)

    async def handle(self, request: web.BaseRequest) -> web.StreamResponse:
        """One request (the checks in this module's docstring, in order)."""
        cfg = self.cfg
        found = client_of(request, cfg)
        if not network.within(found, cfg.allowed):
            state.count(state.ADDRESS)
            return nothing()
        assert found is not None
        if state.paused():
            state.count(state.PAUSED)
            return nothing()
        client = str(found)
        if not self.ceiling.admit(client):
            state.count(state.BUSY)
            return nothing(429, {"Retry-After": "1"})
        if request.path != network.PATH or request.raw_path.split("?", 1)[0] != network.PATH:
            state.count(state.PATH)
            return nothing()
        if request.method != "POST":
            state.count(state.SHAPE)
            return nothing(405, {"Allow": "POST"})
        if "Origin" in request.headers:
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
        # Only a stored token can be a cloud app's: its app's row (one indexed lookup) says what it is.
        app = apps.by_token(identity.token_id) if identity is not None and identity.token_id else None
        user = users.get(app.user_id) if app is not None else None
        if app is None or user is None or app.kind != apps.CLOUD or app.user_id != identity.user.id:
            state.count(state.TOKEN)
            _failed(client)
            return unauthorized()
        if not app.usable:
            state.count(state.PAUSED if state.paused() else state.INACTIVE)
            return unauthorized()
        if request.headers.get("Expect", "").lower() == "100-continue" and request.version == HttpVersion11:
            await request.writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        started = time.monotonic()
        with users.acting_as(user):
            status, body, headers = await api.serve(request, app, user, client,  # type: ignore[arg-type]
                                                    deadline=cfg.deadline)
        if state.paused():
            # The switch was turned on while the call ran: what it did stays done (and recorded), its answer
            # is not given.
            state.count(state.PAUSED)
            return nothing()
        logger.info(f"Connector listener: a call of connected app {app.id} answered {status} "
                    f"in {(time.monotonic() - started) * 1000:.0f} ms")
        if status in (400, 408, 413):
            state.count(state.SHAPE)
        if body is None:
            return nothing(status, headers)
        return web.json_response(body, status=status, headers=headers, dumps=_dumps)


def server(cfg: network.Config) -> web.Server:
    """The connector listener's server for ``cfg`` (needs a running loop): one handler for every request,
    its own protocol, no access log."""
    return _Server(Door(cfg), request_factory=_make_request, access_log=None, logger=logger,
                   keepalive_timeout=IDLE_SECONDS, lingering_time=api.BODY_SECONDS)


def runner(cfg: network.Config) -> web.ServerRunner:
    """A runner for the connector listener (``await runner.setup()``, then a site on it)."""
    return web.ServerRunner(server(cfg))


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


async def start() -> Optional[web.BaseRunner]:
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
    started = runner(cfg)
    await started.setup()
    await web.TCPSite(started, cfg.host, cfg.port, ssl_context=context).start()
    if context is not None:
        _background["tls"] = asyncio.create_task(_reload_tls(cfg, context))
    logger.info(f"Connector listener on {'https' if context else 'http'}://{cfg.host}:{cfg.port}{network.PATH} "
                f"for {cfg.public_url}; sources: {', '.join(str(n) for n in cfg.allowed)}"
                + (f"; client address from {cfg.header} of {', '.join(str(n) for n in cfg.trusted)}"
                   if cfg.header else "; client address: the socket's peer")
                + f"; at most {cfg.per_address} requests a second per address, {cfg.per_second} in all")
    return started
