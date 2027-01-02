"""The connector listener: Dana's public door for cloud connected apps (server/docs/connector.md, "The
public door"; docs/connector.md, "The network").

Its own low-level aiohttp server, on a Unix socket (``CONNECTOR_SOCKET``: the tunnel client beside Dana,
the recommended way) or a port (``CONNECTOR_PORT``; core/connector/network.py), not an
``Application`` and not the main one with routes removed: nothing of the rest of Dana is reached
from here (no static files, no ``/api``, no ``/login``, no webhooks, no health page, no cookie is
read, no CORS header is ever sent). One handler (:func:`handle`) sees every request, ``CONNECT``
and ``OPTIONS *`` included. Its own protocol (:class:`_Protocol`) answers a request aiohttp cannot
parse with an empty 400 and counts it (a sample in the log, never a byte of it); no answer carries a
``Server`` header (:class:`_Request`); there is no access log; a connection waits :data:`HEAD_SECONDS` from
its start and from the end of each answer for the next request's headers and no longer (idle: closed without a
word; partway through them: ``408``, ``Connection: close``), never while a request is answered; a connection
serves at most :data:`MAX_REQUESTS` requests and is retired after :data:`MAX_AGE_SECONDS` (its next answer says
``Connection: close``: an idle connection is never closed under a client that may be sending on it, see
:data:`CLIENT_KEEPALIVE_SECONDS`); an answer given before its request's body came whole says ``Connection:
close`` too. Dana closes a connection in no other way (a client that sends what cannot be parsed gets a ``400``
that says so). With its own TLS a handshake must finish within :data:`HEAD_SECONDS` too.

In this order, each refusal costing as little as it can:

1. **The source address**, except on ``CONNECTOR_OPEN_HOST`` (see below) (``network.client``: the socket's peer; the trusted proxy's header; on a
   Unix socket, the tunnel client's header, required) outside ``CONNECTOR_ALLOWED_CIDRS``, or, when
   ``CONNECTOR_EDGE_SECRET`` is set, without that secret in ``X-Dana-Edge-Secret`` (once, compared in
   constant time) → 404, empty. Arithmetic only: no database, no file.
2. **The switch**: every connected app paused (core/connector/state.py, read from memory) → 404, empty.
3. **Whose request**: the key (``Authorization: Bearer``, or the same key alone in ``Authorization``,
   ``X-Api-Key`` or ``X-Auth-Token``; two different keys are none) looked up, by its hash, in the
   in-memory copy of every cloud app's key (:class:`Keys`: no database).
4. **The rate**: a cloud app's key → its own bucket, every method counting (``CONNECTOR_APP_REQUESTS_PER_
   SECOND`` a second, twice that at once); anything else → the ceiling (``CONNECTOR_REQUESTS_PER_SECOND_
   PER_ADDRESS`` from this address, ``CONNECTOR_REQUESTS_PER_SECOND`` in all, in this second). Past
   either → 429, empty, ``Retry-After: 1``. Requests without a cloud app's key never count against an
   app, so strangers cannot hold the owner's Claude at 429.
5. **The path**: anything but ``/mcp`` → 404, empty.
6. **Method and shape**: not POST → 405 (``Allow: POST``: the transport's answer for a server that
   keeps no stream and no session); a browser's ``Origin`` → 403; not ``application/json`` → 415;
   a declared length over 256 KB → 413. All empty.
7. **The key**: no cloud app's (none, unknown, a device's, a local app's) → 401 without a lookup,
   counted against :data:`TOKEN_FAILURES` per address and overall (past it the answer stays the same
   401 and a right key is still served: see :func:`_failed`). A cloud app's → checked against the
   database every time (the token table, then one indexed lookup of its app; the app's row says it is a
   cloud app, never the token's label): on, not paused, not expired, its user still there, else the
   same 401; a paused or expired key of the user's own app is counted apart (``inactive``) and is not a
   wrong key. Every 401 is the main listener's ``{"error": "Unauthorized"}``, whatever was wrong.
8. Then ``Expect: 100-continue`` is answered, the body read (capped, within ``api.BODY_SECONDS``),
   one JSON-RPC message (a method that takes no arguments in at most ``api.SMALL_BODY``), answered by
   the same protocol, policy, held calls and record as the main listener's ``/mcp`` (``api.serve``),
   within ``CONNECTOR_DEADLINE_SECONDS`` (core/connector/slow.py). If the switch was turned on while it
   ran, its answer is not given: the caller gets the paused door's 404.

Refusals before an app are counted per hour and reason (``state.count``), never stored one by
one, never logged one by one. :func:`start` starts it when ``CONNECTOR_SOCKET`` or ``CONNECTOR_PORT``
is set and its settings hold (else it says why in the log and starts nothing: no public surface, and
cloud apps cannot be made).
"""

import asyncio
import fcntl
import hashlib
import hmac
import json
import logging
import os
import socket
import ssl
import stat
import time
from typing import Any, Dict, Optional, Tuple

from aiohttp import web
from aiohttp.http import HttpVersion11
from aiohttp.web_protocol import RequestHandler

from core import lifecycle, ratelimit, users
from core.auth import UNAUTHORIZED
from core.db import ChangeWatch
from core.connector import api, apps, network, notices, state

logger = logging.getLogger(__name__)

TOKEN_HEADERS = ("X-Api-Key", "X-Auth-Token")
# Wrong keys on the connector listener: per source address and overall, in ten minutes. Past either the
# answer stays the same 401 and the admins are told; a right key is still served.
TOKEN_FAILURES = ratelimit.FailureLimit(per_client=20, overall=200, window=600.0)
TLS_CHECK_SECONDS = 3600.0
# A connection must deliver a request's headers within this many seconds of its start or of the end of the answer
# before; that is also how long it waits idle between requests: aiohttp's parser does not say whether it holds the
# start of a request that came in the same packet as the end of the one before, so the two cannot differ. It never
# runs while a request is answered (:meth:`_Protocol._head_late`).
HEAD_SECONDS = 10.0
# The answer to a request whose line and headers did not come within HEAD_SECONDS (a refusal: the client is told,
# and the connection closes after it).
LATE_HEADERS = b"HTTP/1.1 408 Request Timeout\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
# A connection serves at most this many requests and is retired after this long: the answer that reaches either
# says ``Connection: close``. An idle connection past either is only marked, never closed then: the client (the
# tunnel client's pool) may be sending its next request on it at that very moment, and Go does not retry a POST
# on a connection the server closed (a 502 for one of the owner's calls). It closes when that answer is written,
# or after the idle wait, whichever comes first.
MAX_REQUESTS = 100
MAX_AGE_SECONDS = 300.0
# The tunnel client's keep-alive (cloudflared's ``keepAliveTimeout``, server/docs/operations.md): how long it keeps
# an idle connection to Dana in its pool. It must be shorter than Dana's idle wait between requests (HEAD_SECONDS,
# which cannot be longer than the header deadline: the parser does not say whether it holds the start of a
# request), so the client always closes an idle connection first and never sends on one Dana closed. Three
# numbers: a started request's headers within 10 s; Dana waits 10 s between requests; cloudflared 5 s.
CLIENT_KEEPALIVE_SECONDS = 5.0
assert CLIENT_KEEPALIVE_SECONDS < HEAD_SECONDS
# Requests that could not be read: the first of a burst is logged, then one line a minute with the count.
UNREADABLE_LOG_SECONDS = 60.0
# The most cloud apps' buckets kept (one per app whose key was used).
MAX_BUCKETS = 1000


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
        # traceback holding them: here, a sample naming only the kind of error, and an empty answer.
        UNREADABLE.seen(status, type(exc).__name__ if exc is not None else "error")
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

    _age_timer: Optional[asyncio.TimerHandle] = None
    _old = False
    answered = 0

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        super().connection_made(transport)
        self._arm_head()
        self._age_timer = self._loop.call_later(MAX_AGE_SECONDS, self._aged)

    def connection_lost(self, exc: Optional[BaseException]) -> None:
        self._disarm_head()
        if self._age_timer is not None:
            self._age_timer.cancel()
            self._age_timer = None
        super().connection_lost(exc)

    def spent(self) -> bool:
        """True when this connection's next answer is its last: :data:`MAX_REQUESTS` or :data:`MAX_AGE_SECONDS`."""
        return self._old or self.answered >= MAX_REQUESTS

    def _aged(self) -> None:
        # Only marked: the next answer says Connection: close. Closing an idle connection here would race the
        # client picking it from its pool for a request (the idle wait, longer than the client's, closes it).
        self._age_timer = None
        self._old = True

    # The header timer (:meth:`_arm_head`) measures two things and nothing else: the idle wait between requests
    # (from the connection's start, and from the end of each answer), and the deadline of a request's line and
    # headers, which is the same wait (their first byte cannot be told from the end of the request before it when
    # both came in one packet: aiohttp's parser does not say). It never runs while a request is being answered,
    # and bytes of a body whose headers were whole never start it (the body has its own limit, api.BODY_SECONDS):
    # Go's HTTP client (cloudflared) sends a body in a later packet than its headers, so a call slower than the
    # deadline would otherwise have been closed right after its answer, without Connection: close (a 502).
    _early = False  # bytes of a request whose headers are not whole yet came (closing it is a refusal: 408)
    _body: Any = None  # the payload of the newest request whose headers were whole

    def data_received(self, data: bytes) -> None:
        body = self._body
        in_body = body is not None and not body.is_eof()
        before = self._request_count
        super().data_received(data)
        if self._request_count != before:
            self._disarm_head()
            self._early = False
            self._body = self._messages[-1][1] if self._messages else None
        elif data and not in_body:
            self._early = True

    async def finish_response(self, request: web.BaseRequest, resp: web.StreamResponse,
                              start_time: Optional[float]) -> Tuple[web.StreamResponse, bool]:
        done = await super().finish_response(request, resp, start_time)
        # The idle wait starts when the answer is written; not while the next request, whole, is queued (its own
        # answer starts it), and not on a connection that closes now (its answer said so).
        if not done[1] and resp.keep_alive and not self._messages and not (self._close or self._force_close):
            self._arm_head()
        return done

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
        if self._request_count != self._head_count:
            return
        if self._waiter is not None and not self._waiter.done() and not self._messages:
            # No request is being answered: idle (closed without a word: no byte of a request came, and the
            # tunnel client's own keep-alive is shorter, so it never sends on it), or partway through a request's
            # line and headers (a refusal, which says so: 408 with Connection: close).
            if self._early and self.transport is not None:
                self.transport.write(LATE_HEADERS)
            self.force_close()
        else:
            # A request is being answered (unreachable as the timer is armed; kept as the rule): never closed
            # under it, its answer says Connection: close.
            self._old = True


class _Unreadable:
    """The log of requests the door could not read: the first of a burst, then one line a minute with the
    count while they keep coming (a flood of malformed requests writes a line a minute, not one each)."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        self.clock = clock
        self.since: Optional[float] = None  # the start of this minute of the burst
        self.count = 0  # not logged yet
        self.last = ""
        self.timer: Optional[asyncio.TimerHandle] = None

    def seen(self, status: int, kind: str) -> None:
        now = self.clock()
        self.last = f"{status}, {kind}"
        if self.since is None or (now - self.since >= UNREADABLE_LOG_SECONDS and self.timer is None):
            logger.info(f"Connector listener: refused a request it could not read ({self.last})")
            self.since, self.count = now, 0
            return
        self.count += 1
        if self.timer is None:
            self.timer = asyncio.get_running_loop().call_later(
                max(0.0, self.since + UNREADABLE_LOG_SECONDS - now), self.flush)

    def flush(self) -> None:
        self.timer = None
        if not self.count:
            self.since = None
            return
        logger.info(f"Connector listener: refused {self.count} more requests it could not read in the last "
                    f"minute (the last: {self.last})")
        self.since, self.count = self.clock(), 0

    def reset(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
        self.__init__(self.clock)  # type: ignore[misc]


UNREADABLE = _Unreadable()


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


def edge_passed(request: web.BaseRequest, cfg: network.Config) -> bool:
    """The request carries the edge's secret (``CONNECTOR_EDGE_SECRET`` in :data:`network.EDGE_HEADER`, once),
    compared in constant time; True when none is required. Proof that it came through the owner's own edge
    configuration (and its allow-list rule), not merely from something that can reach the listener."""
    if cfg.edge_secret is None:
        return True
    values = request.headers.getall(network.EDGE_HEADER, [])
    if len(values) != 1:
        return False
    return hmac.compare_digest(values[0].encode("utf-8", "surrogateescape"), cfg.edge_secret.encode())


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


# --- The cloud apps' keys -----------------------------------------------------------------------

KEYS_SECONDS = 1.0


class Keys:
    """Every cloud app's key, as the hash the database keeps (SHA-256, hex) → its app's id, in memory: what
    tells a request that may be the owner's Claude (its app's own bucket, then the full check against the
    database) from one that cannot be (the shared ceiling, the wrong-key count, 401, and no database read).

    It is a filter, never the authority: a key found here is still checked against the database on every
    request (removed, paused, expired, another kind: refused at once), and the copy holds every cloud app's key
    whatever its state, so a paused or expired key of the owner's stays the owner's (``inactive``). Read again
    when this process made, changed or removed an app (``apps.generation``), and when the database changed
    (another process: ``bin/dana``), looked at no more than once in :data:`KEYS_SECONDS`.

    Looking a key up is hashing it and one dictionary lookup of the hash, as ``users.identify_token`` does
    for every request on the main listener: how long it takes depends on the SHA-256 of what was sent, which
    tells nothing about any stored key (finding a key from its hash, or a hash from timing, means inverting
    SHA-256), so the lookup needs no constant-time comparison."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        self._clock = clock
        self._watch = ChangeWatch()
        self._by_hash: Dict[str, str] = {}
        self._generation: Optional[int] = None
        self._looked = 0.0

    def _fresh(self) -> Dict[str, str]:
        generation, now = apps.generation(), self._clock()
        if generation == self._generation and now - self._looked < KEYS_SECONDS:
            return self._by_hash
        self._looked = now
        if self._watch.changed() or generation != self._generation:
            self._generation = None  # a read that fails is tried again at the next look
            self._by_hash, self._generation = apps.cloud_keys(), generation
        return self._by_hash

    def app_of(self, token: str) -> Optional[str]:
        """The id of the cloud app whose key ``token`` is (None: no cloud app's, or nothing that could be a key)."""
        if not token or not token.isascii():
            return None
        return self._fresh().get(hashlib.sha256(token.encode()).hexdigest())

    def forget(self) -> None:
        """Read the keys again at the next look (tests)."""
        self._generation = None


KEYS = Keys()


def is_open_host(request: web.BaseRequest, cfg: network.Config) -> bool:
    """The request is for ``CONNECTOR_OPEN_HOST`` (its one ``Host`` header, port ignored): the one hostname whose
    requests are not held to the source ranges."""
    if cfg.open_host is None:
        return False
    values = request.headers.getall("Host", [])
    return len(values) == 1 and values[0].strip().lower().rsplit(":", 1)[0] == cfg.open_host


class Door:
    """The connector listener's request handler for one :class:`network.Config`."""

    def __init__(self, cfg: network.Config) -> None:
        self.cfg = cfg
        self.ceiling = ratelimit.Ceiling(per_client=cfg.per_address, overall=cfg.per_second)
        self.buckets: Dict[str, ratelimit.Bucket] = {}

    def bucket(self, app_id: str) -> ratelimit.Bucket:
        """``app_id``'s own bucket (every method counts): ``per_app`` a second, twice that at once."""
        found = self.buckets.get(app_id)
        if found is None:
            if len(self.buckets) >= MAX_BUCKETS:
                self.buckets.clear()  # only after that many apps' keys were used: a fresh start is fair
            found = self.buckets[app_id] = ratelimit.Bucket(self.cfg.per_app, 2 * self.cfg.per_app)
        return found

    async def __call__(self, request: web.BaseRequest) -> web.StreamResponse:
        try:
            response = await self.handle(request)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # Never a stack trace or a framework's page, never the request's bytes: one line, an empty answer.
            tb = e.__traceback__
            while tb is not None and tb.tb_next is not None:
                tb = tb.tb_next
            where = f"{os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno}" if tb is not None else "?"
            logger.error(f"Connector listener: a request failed ({type(e).__name__} at {where})")
            response = nothing(500)
        protocol = request.protocol
        if isinstance(protocol, _Protocol):
            protocol.answered += 1
            if protocol.spent():
                response.force_close()  # Connection: close, and nothing more is read on this connection
        if not request.content.is_eof():
            # Answered before its body came whole (a refusal, a body too slow): the connection cannot be used again
            # until the rest is read, which may never come, so the answer says Connection: close.
            response.force_close()
        return response

    async def handle(self, request: web.BaseRequest) -> web.StreamResponse:
        """One request (the checks in this module's docstring, in order)."""
        cfg = self.cfg
        found = client_of(request, cfg)
        # The open host (CONNECTOR_OPEN_HOST) is held to the edge's secret and to its own apps' keys, not to ranges.
        opened = is_open_host(request, cfg)
        if found is None or not (cfg.any_source or opened or network.within(found, cfg.allowed)) \
                or not edge_passed(request, cfg):
            state.count(state.ADDRESS)
            return nothing()
        assert found is not None
        if state.paused():
            state.count(state.PAUSED)
            return nothing()
        client = str(found)
        token = presented_token(request)
        app_id = KEYS.app_of(token) if token else None
        if opened and app_id not in cfg.open_apps:
            app_id = None  # on the open host only its own apps' keys count: any other is a wrong key
        # A cloud app's key is held to its own bucket and never to the ceiling, so requests without one (anyone
        # Anthropic's servers call for) cannot hold the owner's Claude at 429.
        if not (self.bucket(app_id).take() if app_id is not None else self.ceiling.admit(client)):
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
        # No key, or one no cloud app has: refused without a lookup. A cloud app's: checked against the database
        # (its token, then its app's row: one indexed lookup), so a removed, paused or expired app is refused at once.
        identity = users.identify_token(token) if app_id is not None else None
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
    # aiohttp's own idle wait is only a backstop, a second later than the protocol's (:meth:`_Protocol._head_late`).
    return _Server(Door(cfg), request_factory=_make_request, access_log=None, logger=logger,
                   keepalive_timeout=HEAD_SECONDS + 1.0, lingering_time=api.BODY_SECONDS)


def runner(cfg: network.Config) -> web.ServerRunner:
    """A runner for the connector listener (``await runner.setup()``, then a site on it)."""
    return web.ServerRunner(server(cfg), shutdown_timeout=lifecycle.SHUTDOWN_SECONDS)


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


class _TCPSite(web.TCPSite):
    """aiohttp's TCP site with a TLS handshake deadline of :data:`HEAD_SECONDS` (asyncio's default is 60)."""

    async def start(self) -> None:
        await web.BaseSite.start(self)
        server = self._runner.server
        assert server is not None
        self._server = await asyncio.get_running_loop().create_server(
            server, self._host, self._port, ssl=self._ssl_context, backlog=self._backlog,
            reuse_address=self._reuse_address, reuse_port=self._reuse_port,
            ssl_handshake_timeout=HEAD_SECONDS if self._ssl_context is not None else None)
        self._bound_port = self._server.sockets[0].getsockname()[1] if self._server.sockets else self._port


class _UnixSite(web.UnixSite):
    """aiohttp's Unix site, its socket file given ``mode`` and removed when it stops (only while it is still the
    one it made: a socket another start put there stays), and the socket's lock (:func:`prepare_socket`) held
    until then."""

    def __init__(self, runner: web.BaseRunner, path: str, mode: int, lock: Optional[int] = None) -> None:
        super().__init__(runner, path)
        self._mode = mode
        self._lock = lock
        self._inode: Optional[Tuple[int, int]] = None

    async def start(self) -> None:
        await super().start()
        os.chmod(self._path, self._mode)
        os.chown(self._path, -1, os.stat(os.path.dirname(str(self._path))).st_gid)  # the folder's group decides
        st = os.lstat(self._path)
        self._inode = (st.st_dev, st.st_ino)

    async def stop(self) -> None:
        try:
            await super().stop()
            try:
                st = os.lstat(self._path)
                if self._inode == (st.st_dev, st.st_ino) and stat.S_ISSOCK(st.st_mode):
                    os.unlink(self._path)
            except FileNotFoundError:
                pass
        finally:
            self.let_go()

    def let_go(self) -> None:
        """Let go of the socket's lock, once (a second call does nothing: the descriptor is never closed twice)."""
        lock, self._lock = self._lock, None
        release_socket(lock)


class SocketError(Exception):
    """The socket's folder or file is not safe to listen in, or another listener has it: one sentence that says
    why."""


# How long a start waits for an answer on a socket already there before it calls it stale.
PROBE_SECONDS = 1.0


def _answers(path: str) -> bool:
    """Something accepts connections on the Unix socket at ``path`` (a running listener), as opposed to a socket
    file nothing listens on (left by a stop that did not run: the connection is refused)."""
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(PROBE_SECONDS)
    try:
        probe.connect(path)
        return True
    except (ConnectionRefusedError, FileNotFoundError):
        return False
    except OSError:
        return True  # cannot tell (no permission, a full backlog): never taken for stale
    finally:
        probe.close()


def release_socket(lock: Optional[int]) -> None:
    """Let go of the socket's lock (:func:`prepare_socket`); None: nothing held."""
    if lock is not None:
        try:
            os.close(lock)
        except OSError:
            pass


def prepare_socket(cfg: network.Config) -> int:
    """Make ``CONNECTOR_SOCKET``'s folder safe to listen in and take the socket for this process, or refuse:
    the folder created when missing (mode 0700, or 0750 with ``CONNECTOR_SOCKET_MODE=660``), a real folder (not a
    link) owned by Dana's user that no one else may write to; then the lock beside the socket (``<socket>.lock``,
    an exclusive ``flock`` held until the listener stops), so two starts never both take it; then a socket file
    already there is removed only when nothing answers on it (a stale one, left by a stop that did not run). A
    listener that answers, or a lock another process holds, refuses this start: the running one stays reachable.

    Returns the lock's file descriptor, for :class:`_UnixSite` to hold (:func:`release_socket` lets go).

    Raises:
        SocketError: why the socket cannot be taken safely.
    """
    assert cfg.socket
    folder = os.path.dirname(cfg.socket)
    if not os.path.isdir(os.path.dirname(folder)):
        raise SocketError(f"CONNECTOR_SOCKET: {os.path.dirname(folder)} does not exist (the volume shared with the "
                          "tunnel client is mounted there).")
    wanted = 0o750 if cfg.socket_mode & 0o070 else 0o700
    try:
        os.mkdir(folder, wanted)
    except FileExistsError:
        pass
    st = os.lstat(folder)
    if not stat.S_ISDIR(st.st_mode):
        raise SocketError(f"CONNECTOR_SOCKET: {folder} is not a folder (a link or a file).")
    if st.st_uid != os.geteuid():
        raise SocketError(f"CONNECTOR_SOCKET: {folder} belongs to another user ({st.st_uid}); Dana makes that folder "
                          "itself: remove it, or name a folder that does not exist yet.")
    if st.st_mode & 0o022:
        raise SocketError(f"CONNECTOR_SOCKET: {folder} can be written by others (mode {stat.S_IMODE(st.st_mode):o}); "
                          "only Dana's user may write to it.")
    os.chmod(folder, wanted)  # its own folder: entered by its group only with CONNECTOR_SOCKET_MODE=660
    busy = (f"CONNECTOR_SOCKET: another connector listener is running on {cfg.socket} (another Dana on the same "
            "volume, or this one started twice); stop it first. Its socket was left as it is.")
    lock = os.open(cfg.socket + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SocketError(busy) from None
        try:
            found = os.lstat(cfg.socket)
        except FileNotFoundError:
            return lock
        if not stat.S_ISSOCK(found.st_mode):
            raise SocketError(f"CONNECTOR_SOCKET: {cfg.socket} exists and is not a socket.")
        if _answers(cfg.socket):
            raise SocketError(busy)
        os.unlink(cfg.socket)  # a stale one: nothing answers on it, and no start holds the lock
        return lock
    except BaseException:
        os.close(lock)
        raise


async def start() -> Optional[web.BaseRunner]:
    """Start the connector listener when ``CONNECTOR_SOCKET`` or ``CONNECTOR_PORT`` is set and every setting holds;
    None (and one line in the log saying why) otherwise."""
    if not network.configured():
        logger.info("Connector listener: off (neither CONNECTOR_SOCKET nor CONNECTOR_PORT is set; cloud connected "
                    "apps cannot be made)")
        # No public door to keep shut, but a misspelled limit of the connected apps is ignored: said loudly.
        for sentence in network.unknown_sentences():
            logger.error(f"!!! {sentence} It is ignored: fix or remove it. !!!")
        return None
    lock: Optional[int] = None
    try:
        cfg = network.config()
        context = tls_context(cfg)
        if cfg.socket:
            lock = prepare_socket(cfg)
    except (network.ConfigError, SocketError, OSError, ssl.SSLError) as e:
        logger.error(f"Connector listener NOT started, and cloud connected apps cannot be made: {e}")
        return None
    started = runner(cfg)
    site: Optional[web.BaseSite] = None
    try:
        await started.setup()
        site = (_UnixSite(started, cfg.socket, cfg.socket_mode, lock) if cfg.socket
                else _TCPSite(started, cfg.host, cfg.port, ssl_context=context))
        lock = None  # the site holds it now, and lets go of it when it stops
        await site.start()
    except BaseException as e:
        # Whatever failed, the socket's lock is let go (else no later start in this process could take the socket).
        try:
            await started.cleanup()  # stops a site that started: it lets go of its lock
        except Exception:
            pass
        if isinstance(site, _UnixSite):
            site.let_go()  # a site that never got as far as stopping
        release_socket(lock)
        if not isinstance(e, Exception):
            raise
        logger.error(f"Connector listener NOT started, and cloud connected apps cannot be made: "
                     f"{e if isinstance(e, OSError) else type(e).__name__}")
        return None
    if context is not None:
        _background["tls"] = asyncio.create_task(_reload_tls(cfg, context))
    on, off = network.protections(cfg)
    logger.info(f"Connector listener on {'https' if context else 'http'}://{cfg.where}{network.PATH} for "
                f"{cfg.public_url}. On: {'; '.join(on)}. Off: {'; '.join(off) if off else 'nothing'}.")
    for item in off:
        logger.warning(f"Connector listener: without {item}")
    return started
