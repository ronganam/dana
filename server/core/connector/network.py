"""The connector listener's settings and the source-address rules (server/docs/connector.md, "The
public door"; server/docs/operations.md, "Putting the connector on the internet").

Read from env each time (:func:`config`): nothing here is cached, so a setting that does not
parse refuses everything rather than falling back to an older value. Every problem is one
sentence (:class:`ConfigError`) the log, the API and the CLI show as it is.

- ``CONNECTOR_PORT``: the connector listener's port (unset: no listener, no public surface, and
  cloud apps cannot be made).
- ``CONNECTOR_HOST``: the address it listens on (``0.0.0.0``).
- ``CONNECTOR_PUBLIC_URL``: the address Claude is given (``https://connect.example.com/mcp``):
  required, ``https``, path ``/mcp``.
- ``CONNECTOR_ALLOWED_CIDRS``: the source ranges admitted (:data:`DEFAULT_ALLOWED`, Anthropic's
  published ranges for connectors); IPv4 and IPv6 CIDRs, comma-separated.
- ``CONNECTOR_CLIENT_IP_HEADER``: the header a trusted proxy puts the client's address in
  (``CF-Connecting-IP``); unset, the socket's peer is the client. ``X-Forwarded-For`` is
  refused: it is a list anyone can start.
- ``CONNECTOR_TRUSTED_PROXIES``: the proxies whose header is believed (CIDRs); required with
  the header.
- ``CONNECTOR_TLS_CERT`` / ``CONNECTOR_TLS_KEY``: the listener's own certificate and key (PEM
  files; both or neither), for a port forwarded straight to it; read again when they change.
- ``CONNECTOR_DEADLINE_SECONDS``: every call on the listener answers within this (30; at most 90,
  under a proxy's 100-second cap).
"""

import ipaddress
import os
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

from core import users

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

# Anthropic's published source ranges for connectors (https://platform.claude.com/docs/en/api/ip-addresses).
DEFAULT_ALLOWED = "160.79.104.0/21,153.61.216.0/21"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_DEADLINE = 30.0
MAX_DEADLINE = 90.0
PATH = "/mcp"
_HEADER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")
# Headers that carry a list (or a list's worth of syntax): never a client's one address.
_LIST_HEADERS = frozenset({"x-forwarded-for", "forwarded", "via"})


class ConfigError(Exception):
    """A connector setting that does not hold: one sentence that says which and why."""


@dataclass(frozen=True)
class Config:
    """The connector listener's settings, parsed and checked."""
    port: int
    host: str
    public_url: str
    allowed: Tuple[Network, ...]
    header: Optional[str]
    trusted: Tuple[Network, ...]
    tls_cert: Optional[str]
    tls_key: Optional[str]
    deadline: float


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def networks(text: str, setting: str) -> Tuple[Network, ...]:
    """The CIDRs of a comma-separated setting (an address alone is its own /32 or /128).

    Raises:
        ConfigError: an entry that is not a network, one with host bits set, or the whole internet.
    """
    out: List[Network] = []
    for part in (p.strip() for p in text.split(",")):
        if not part:
            continue
        try:
            net = ipaddress.ip_network(part, strict=True)
        except ValueError:
            raise ConfigError(f"{setting}: {part!r} is not a network in CIDR form (like 203.0.113.0/24).") from None
        if net.prefixlen == 0:
            raise ConfigError(f"{setting}: {part} is the whole internet, not a range.")
        out.append(net)
    return tuple(out)


def configured() -> bool:
    """``CONNECTOR_PORT`` is set: the listener is wanted (whether its settings hold is :func:`config`'s)."""
    return bool(_env("CONNECTOR_PORT"))


def config() -> Config:
    """The connector listener's settings.

    Raises:
        ConfigError: unset (``CONNECTOR_PORT``), or a setting that does not hold.
    """
    raw_port = _env("CONNECTOR_PORT")
    if not raw_port:
        raise ConfigError("This Dana has no public address for connected apps: CONNECTOR_PORT and "
                          "CONNECTOR_PUBLIC_URL are not set (server/docs/operations.md, \"Putting the connector on "
                          "the internet\").")
    try:
        port = int(raw_port)
    except ValueError:
        raise ConfigError(f"CONNECTOR_PORT: {raw_port!r} is not a port number.") from None
    if not 1 <= port <= 65535:
        raise ConfigError(f"CONNECTOR_PORT: {port} is not a port number.")
    if str(port) == (_env("PORT") or "8080"):
        raise ConfigError(f"CONNECTOR_PORT: {port} is the main listener's port; the connector needs its own.")
    if users.insecure_dev():
        raise ConfigError("The connector listener does not start with DANA_INSECURE_DEV=1 (local development).")
    public = _env("CONNECTOR_PUBLIC_URL")
    parts = urlsplit(public)
    if not public:
        raise ConfigError("CONNECTOR_PUBLIC_URL is not set: the https address Claude is given, like "
                          "https://connect.example.com/mcp.")
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query \
            or parts.fragment:
        raise ConfigError(f"CONNECTOR_PUBLIC_URL: {public!r} is not an https address (like "
                          "https://connect.example.com/mcp).")
    if parts.path != PATH:
        raise ConfigError(f"CONNECTOR_PUBLIC_URL: the address must end in {PATH} (like https://connect.example.com/mcp).")
    allowed = networks(_env("CONNECTOR_ALLOWED_CIDRS") or DEFAULT_ALLOWED, "CONNECTOR_ALLOWED_CIDRS")
    if not allowed:
        raise ConfigError("CONNECTOR_ALLOWED_CIDRS names no range.")
    header = _env("CONNECTOR_CLIENT_IP_HEADER") or None
    trusted: Tuple[Network, ...] = ()
    if header is not None:
        if not _HEADER_NAME.match(header):
            raise ConfigError(f"CONNECTOR_CLIENT_IP_HEADER: {header!r} is not a header name.")
        if header.lower() in _LIST_HEADERS:
            raise ConfigError(f"CONNECTOR_CLIENT_IP_HEADER: {header} carries a list anyone can start; name the "
                              "header your proxy sets to the one client address (like CF-Connecting-IP).")
        trusted = networks(_env("CONNECTOR_TRUSTED_PROXIES"), "CONNECTOR_TRUSTED_PROXIES")
        if not trusted:
            raise ConfigError("CONNECTOR_CLIENT_IP_HEADER is set but CONNECTOR_TRUSTED_PROXIES is not: name the "
                              "proxies whose header Dana may believe.")
    elif _env("CONNECTOR_TRUSTED_PROXIES"):
        raise ConfigError("CONNECTOR_TRUSTED_PROXIES is set without CONNECTOR_CLIENT_IP_HEADER: name the header "
                          "those proxies put the client's address in.")
    cert, key = _env("CONNECTOR_TLS_CERT") or None, _env("CONNECTOR_TLS_KEY") or None
    if bool(cert) != bool(key):
        raise ConfigError("CONNECTOR_TLS_CERT and CONNECTOR_TLS_KEY go together: set both or neither.")
    for setting, path in (("CONNECTOR_TLS_CERT", cert), ("CONNECTOR_TLS_KEY", key)):
        if path and not os.path.isfile(path):
            raise ConfigError(f"{setting}: no file at {path}.")
    raw_deadline = _env("CONNECTOR_DEADLINE_SECONDS")
    try:
        deadline = float(raw_deadline) if raw_deadline else DEFAULT_DEADLINE
    except ValueError:
        raise ConfigError(f"CONNECTOR_DEADLINE_SECONDS: {raw_deadline!r} is not a number of seconds.") from None
    if not 0 < deadline <= MAX_DEADLINE:
        raise ConfigError(f"CONNECTOR_DEADLINE_SECONDS must be more than 0 and at most {MAX_DEADLINE:g}.")
    return Config(port=port, host=_env("CONNECTOR_HOST") or DEFAULT_HOST, public_url=public, allowed=allowed,
                  header=header, trusted=trusted, tls_cert=cert, tls_key=key, deadline=deadline)


def unavailable() -> Optional[str]:
    """Why a cloud app cannot be made now (None: it can): the listener's settings do not hold."""
    try:
        config()
    except ConfigError as e:
        return str(e)
    return None


def public_url() -> Optional[str]:
    """The address a cloud app is given to Claude with (None: no listener)."""
    try:
        return config().public_url
    except ConfigError:
        return None


def address(text: str) -> Optional[Address]:
    """``text`` as one IP address (an IPv4-mapped IPv6 address as its IPv4 one); None for anything else
    (a list, a port, a name, garbage)."""
    text = (text or "").strip()
    if not text or len(text) > 64 or any(c in text for c in ", \t;\"'[]/"):
        return None
    try:
        found = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return None
    if isinstance(found, ipaddress.IPv6Address) and found.ipv4_mapped is not None:
        return found.ipv4_mapped
    return found


def within(found: Optional[Address], nets: Sequence[Network]) -> bool:
    """``found`` is in one of ``nets`` (never for no address)."""
    return found is not None and any(found.version == n.version and found in n for n in nets)


def client(peer: Optional[str], header_values: Sequence[str], cfg: Config) -> Optional[Address]:
    """The client's address by the rules (None: refuse). Without a configured header, the socket's
    peer. With one, the header is believed only from a trusted proxy, and then it must be there,
    once, holding exactly one address; from any other peer the header is ignored and the peer
    decides."""
    found = address(peer or "")
    if found is None:
        return None
    if cfg.header is None or not within(found, cfg.trusted):
        return found
    if len(header_values) != 1:
        return None
    return address(header_values[0])


def range_of(found: Address) -> str:
    """The range an address is told by (its /24, or /48 for IPv6): what "a new place" means for a cloud app."""
    prefix = 24 if found.version == 4 else 48
    return str(ipaddress.ip_network(f"{found}/{prefix}", strict=False))
