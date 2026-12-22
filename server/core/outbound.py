"""Fetches the server makes because a user asked for them (docs/access.md,
"Security rules").

A user without ``manage_server``, and any work done for a connected app or in a
turn that reads others' words (:func:`untrusted_work`, whoever the user is), may
make the server download only from the public internet: :func:`check_public_url` refuses any scheme but http(s) and
any host that is, or resolves to, a loopback, private, link-local, carrier-
grade NAT, reserved or otherwise non-global address — which covers the pod
network, Kubernetes services, the node, cloud metadata (169.254.169.254) and
the home LAN. A name that does not resolve is refused too.

The check runs where the connection is made, not only before: a restricted download goes through
:class:`Gate`, a forward proxy on loopback that resolves each host itself, refuses it unless every
address is public, and connects to the address it checked. Every connection the downloader opens
(yt-dlp's requests, each redirect, the media's own CDN, ffmpeg's fetches) passes it, so neither a
redirect nor a second lookup of the name (DNS rebinding) reaches the home network. The downloader
also runs with site extractors only (``--use-extractors default,-generic``, addons/knowledge/media.py).
"""

import asyncio
import ipaddress
import logging
import socket
from typing import List, Optional, Set, Tuple
from urllib.parse import urlsplit

from core import special_addresses
from core.users import User

SCHEMES = ("http", "https")
logger = logging.getLogger(__name__)


class Refused(ValueError):
    """The URL is not one this user may make the server fetch."""


class NoSuchHost(Refused):
    """The host's name does not resolve (a wrong address, or its name server is down)."""


def untrusted_work() -> bool:
    """The current work may be steered by words the user did not write: work done for a connected app
    (``registry.acting_for``), or a turn of Dana's own agent that reads others' words anywhere in its
    conversation (``core.authorship``'s turn: core/trust.py). A link chosen there is never fetched freely."""
    from core.addons import registry  # read at call time: core.addons imports this module's neighbours
    if registry.acting_for() is not None:
        return True
    from core import authorship
    current = authorship._turn.get()
    return current is not None and current.carries_others()


def trusted(user: User) -> bool:
    """Fetches the current work asks for on behalf of ``user`` are not restricted: ``user`` has
    ``manage_server`` and the work is the user's own (:func:`untrusted_work` is false). Every caller asks
    here, so work done for an app or steered by others' words is restricted whoever the user is."""
    return user.level.allows("manage_server") and not untrusted_work()


def _public(ip: ipaddress._BaseAddress) -> bool:
    """The connector's list (core/special_addresses.py): no private range, no IANA special-purpose prefix (NAT64,
    IPv4-compatible, 6to4, Teredo…), IPv6 global unicast; an IPv4-mapped address read as its IPv4 one first."""
    return special_addresses.public(ip)  # type: ignore[arg-type]


async def _resolve(host: str, port: int) -> List[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


def _split(url: str) -> Tuple[str, int, Optional[str]]:
    """``(host, port, literal address or None)`` of a URL a user may make the
    server fetch, after the checks that need no lookup.

    Raises:
        Refused: not http(s), no host, a literal address or a name that is not public.
    """
    try:
        parts = urlsplit(str(url or "").strip())
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise Refused("That link is not a valid URL.") from None
    if parts.scheme.lower() not in SCHEMES:
        raise Refused("Only http and https links can be downloaded.")
    host = (parts.hostname or "").strip()
    if not host:
        raise Refused("That link has no host.")
    try:
        literal: Optional[str] = str(ipaddress.ip_address(host))
    except ValueError:
        literal = None
    if literal is not None:
        if not _public(ipaddress.ip_address(literal.split("%")[0])):
            raise Refused(f"{host} is not a public internet address.")
    elif host.lower().rstrip(".") == "localhost" or host.lower().rstrip(".").endswith(".localhost"):
        raise Refused(f"{host} is not a public internet address.")
    return host, port, literal


def check_url_form(url: str) -> None:
    """The checks of :func:`check_public_url` that need no network: for a
    link at the moment a user without ``manage_server`` sets it (the full
    check runs again before any download).

    Raises:
        Refused: why.
    """
    _split(url)


async def check_public_url(url: str) -> None:
    """Refuse ``url`` unless it is http(s) on a host whose every address is public.

    Raises:
        Refused: why (no secret, no resolved address).
    """
    host, port, literal = _split(url)
    if literal is None:
        await public_address(host, port)


async def public_address(host: str, port: int) -> str:
    """The address to connect to for ``host``: the host itself when it is a public literal address, else the
    first of its addresses when every one is public (one lookup: the caller connects to what was checked).

    Raises:
        Refused: not public, ``localhost``, or it does not resolve.
    """
    host = host.strip().strip("[]")
    try:
        literal = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        literal = None
    if literal is not None:
        if not _public(literal):
            raise Refused(f"{host} is not a public internet address.")
        return str(literal)
    name = host.lower().rstrip(".")
    if not name or name == "localhost" or name.endswith(".localhost"):
        raise Refused(f"{host} is not a public internet address.")
    try:
        addresses = await _resolve(host, port)
    except (OSError, UnicodeError):
        raise NoSuchHost(f"{host} could not be resolved.") from None
    if not addresses or not all(_public(ipaddress.ip_address(a.split("%")[0])) for a in addresses):
        raise Refused(f"{host} is not a public internet address.")
    return addresses[0]


# --- The gate: the check at connect time ---------------------------------------------------------------------

MAX_HEAD = 64 * 1024
HEAD_TIMEOUT = 30.0
CONNECT_TIMEOUT = 15.0
IDLE_TIMEOUT = 120.0
_HOP = (b"proxy-connection", b"proxy-authorization", b"connection", b"keep-alive")


class Gate:
    """A forward proxy on 127.0.0.1 (an ephemeral port) for a restricted download: ``async with Gate() as gate``,
    then point the downloader at ``gate.url`` (yt-dlp ``--proxy``, ``http_proxy`` for ffmpeg). Each connection
    asks for one host (``CONNECT host:port``, or an ``http://`` request in absolute form); the gate resolves it
    once (:func:`public_address`), refuses it with 403 unless every address is public, and connects to the
    address it checked, so all of that connection's bytes reach that address and nothing else. A redirect is a
    new request, so a new check. The gate lives as long as the ``with``; it serves only loopback."""

    def __init__(self) -> None:
        self.url = ""
        self.refused: List[str] = []
        self._server: Optional[asyncio.base_events.Server] = None
        self._open: Set["asyncio.Task[None]"] = set()

    async def __aenter__(self) -> "Gate":
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._server is not None:
            self._server.close()
        for task in list(self._open):
            task.cancel()
        if self._open:
            await asyncio.gather(*self._open, return_exceptions=True)
        if self._server is not None:
            await self._server.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._open.add(task)
        try:
            await self._handle(reader, writer)
        except (asyncio.CancelledError, ConnectionError, asyncio.TimeoutError, asyncio.IncompleteReadError,
                asyncio.LimitOverrunError):
            pass
        except Exception:
            logger.warning("Download gate: a connection failed", exc_info=True)
        finally:
            writer.close()
            if task is not None:
                self._open.discard(task)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_TIMEOUT)
        if len(head) > MAX_HEAD:
            return await _answer(writer, 431, "Request header too large")
        line, _, rest = head.partition(b"\r\n")
        parts = line.split(b" ")
        if len(parts) != 3:
            return await _answer(writer, 400, "Bad request")
        method, target, version = parts
        tunnel = method.upper() == b"CONNECT"
        try:
            if tunnel:
                parsed = urlsplit("//" + target.decode("ascii"))
                host, port = parsed.hostname or "", parsed.port or 443
                forward = b""
            else:
                parsed = urlsplit(target.decode("ascii"))
                if parsed.scheme.lower() != "http" or not parsed.hostname:
                    return await _answer(writer, 400, "Only CONNECT and http:// requests")
                host, port = parsed.hostname, parsed.port or 80
                path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
                headers = [h for h in rest.split(b"\r\n") if h and h.split(b":", 1)[0].strip().lower() not in _HOP]
                forward = b"\r\n".join([method + b" " + path.encode("ascii") + b" " + version, *headers,
                                         b"Connection: close", b"", b""])
        except (UnicodeError, ValueError):
            return await _answer(writer, 400, "Bad request")
        try:
            address = await public_address(host, port)
        except Refused as e:
            self.refused.append(f"{host}:{port}")
            logger.info(f"Download gate refused {host}:{port}: {e}")
            return await _answer(writer, 403, "Not a public internet address")
        try:
            up_reader, up_writer = await asyncio.wait_for(asyncio.open_connection(address, port), CONNECT_TIMEOUT)
        except (OSError, asyncio.TimeoutError):
            return await _answer(writer, 502, "Could not connect")
        try:
            if tunnel:
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                await writer.drain()
            else:
                up_writer.write(forward)
                await up_writer.drain()
            await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))
        finally:
            up_writer.close()


async def _answer(writer: asyncio.StreamWriter, status: int, reason: str) -> None:
    body = reason.encode()
    writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
                 f"Connection: close\r\n\r\n".encode() + body)
    await writer.drain()


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await asyncio.wait_for(reader.read(65536), IDLE_TIMEOUT)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (ConnectionError, asyncio.TimeoutError):
        pass
    finally:
        try:
            if writer.can_write_eof():
                writer.write_eof()
        except (OSError, RuntimeError):
            pass
