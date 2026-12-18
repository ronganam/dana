"""The reverse proxy in front of the main listener (server/docs/operations.md, "Behind a reverse proxy"): whose
``X-Forwarded-For`` and ``X-Forwarded-Proto`` Dana believes, and the two answers it takes from them.

A proxy's headers are believed only from a peer in ``TRUSTED_PROXIES`` (comma-separated IP addresses or CIDRs;
``none``: no one). Unset, that is loopback and the private ranges (127.0.0.0/8, ::1, 10/8, 172.16/12, 192.168/16,
100.64/10 (CGNAT), fc00::/7, fe80::/10): where Caddy, Traefik and nginx reach Dana from on the same machine, in
Compose's network or in a cluster. A client that reaches Dana straight from such an address (a LAN, a VPN) can
then name itself as it likes for counting (:func:`client`): it escapes its own count of wrong codes, never the
server's overall one (core/ratelimit.py); a deployment reached without a proxy sets ``TRUSTED_PROXIES=none``.
A value that does not parse trusts no one (and says so in the log).

- :func:`client`: who is asking, for counting wrong codes and for the record: from a trusted peer, the last
  ``X-Forwarded-For`` entry (the address that proxy saw), else the peer's address.
- :func:`https`: the browser used HTTPS. The socket's own TLS; else, from a trusted peer, ``X-Forwarded-Proto``'s
  first value (the client-facing hop of a chain); else ``PUBLIC_URL``'s scheme when the request addressed
  ``PUBLIC_URL``'s host. The one answer for the session cookie's ``Secure`` flag, the same-origin scheme check
  (core/same_origin.py) and the older tablet's sign-in exception (core/auth.py).
"""

import ipaddress
import logging
import os
from typing import List, Optional, Tuple, Union

from aiohttp import web
from yarl import URL

from core import public_url

logger = logging.getLogger(__name__)

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

ENV = "TRUSTED_PROXIES"
DEFAULT_RANGES = ("127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
                  "fc00::/7", "fe80::/10")

_UNREAD = object()
_parsed: Tuple[object, Tuple[Network, ...]] = (_UNREAD, ())


def ranges() -> Tuple[Network, ...]:
    """The trusted proxies' ranges (``TRUSTED_PROXIES``; unset: :data:`DEFAULT_RANGES`; ``none`` or a value that does
    not parse: none)."""
    global _parsed
    raw = os.getenv(ENV)
    if _parsed[0] is not _UNREAD and _parsed[0] == raw:
        return _parsed[1]
    text = DEFAULT_RANGES if raw is None or not raw.strip() else tuple(raw.split(","))
    found: List[Network] = []
    if raw is None or raw.strip().lower() != "none":
        try:
            found = [ipaddress.ip_network(part.strip(), strict=False) for part in text if part.strip()]
        except ValueError:
            logger.error(f"{ENV}: {(raw or '')[:80]!r} is not a list of IP addresses or CIDRs (or none): no proxy's "
                         "X-Forwarded-For or X-Forwarded-Proto is believed")
            found = []
    _parsed = (raw, tuple(found))
    return _parsed[1]


def address(text: str) -> Optional[Address]:
    """``text`` as one IP address (an IPv4-mapped IPv6 one as its IPv4 address), None for anything else (a port, a
    zone, garbage)."""
    text = (text or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if "%" in text:
        return None
    try:
        found = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(found, ipaddress.IPv6Address) and found.ipv4_mapped is not None:
        return found.ipv4_mapped
    return found


def _in(found: Optional[Address], nets: Tuple[Network, ...]) -> bool:
    return found is not None and any(found.version == n.version and found in n for n in nets)


def trusted(request: web.BaseRequest) -> bool:
    """The request's peer (the socket's, never a header) is a trusted proxy."""
    return _in(address(request.remote or ""), ranges())


def client(request: web.BaseRequest) -> str:
    """Who is asking (an address as text, at most 64 characters): from a trusted proxy, the last
    ``X-Forwarded-For`` entry (the address that proxy saw: every documented proxy writes it there), else the
    peer's address. Entries further left are never read: any client can write them, and walking past "private"
    entries would let a client on the LAN behind the proxy name itself."""
    peer = request.remote or "unknown"
    if not trusted(request):
        return peer[:64]
    values = request.headers.getall("X-Forwarded-For", [])
    last = values[-1].split(",")[-1] if values else ""
    found = address(last)
    return str(found)[:64] if found is not None else peer[:64]


def https(request: web.BaseRequest) -> bool:
    """The browser used HTTPS to reach Dana (see the module's docstring for the order)."""
    if request.secure:
        return True
    if trusted(request):
        proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
        if proto:
            return proto == "https"
    configured = public_url.configured()
    if configured:
        try:
            url = URL(configured)
            host = (request.headers.get("Host") or "").strip().lower()
            asked = URL(f"http://{host}").host if host else None
        except ValueError:
            return False
        return url.scheme == "https" and bool(url.host) and asked == url.host.lower()
    return False
