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
  published ranges for connectors); IPv4 and IPv6 CIDRs, comma-separated. Together at most a /16's
  worth of IPv4 addresses and a /40's worth of IPv6 ones (:data:`MAX_ALLOWED`), and none of them
  private, loopback, link-local, CGNAT, multicast or reserved (:data:`NOT_PUBLIC`).
- ``CONNECTOR_CLIENT_IP_HEADER``: the header a trusted proxy puts the client's address in; only
  one of :data:`CLIENT_IP_HEADERS` (``CF-Connecting-IP``: Cloudflare sets it on every request
  through its edge and overwrites one the client sent); unset, the socket's peer is the client.
- ``CONNECTOR_TRUSTED_PROXIES``: the proxies whose header is believed (CIDRs); required with
  the header; each inside a loopback, private (RFC 1918), CGNAT, link-local or IPv6 unique-local
  range (:data:`PROXY_RANGES`), at most a /16 (IPv6: a /48), none overlapping the allowed ranges.
- ``CONNECTOR_TLS_CERT`` / ``CONNECTOR_TLS_KEY``: the listener's own certificate and key (PEM
  files; both or neither), for a port forwarded straight to it; read again when they change.
- ``CONNECTOR_DEADLINE_SECONDS``: every call on the listener answers within this (30; at least 5,
  at most 90, under a proxy's 100-second cap, and more than ``CONNECTOR_HOLD_SECONDS``).
- ``CONNECTOR_REQUESTS_PER_SECOND`` / ``CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS``: the door's
  ceiling, overall (50; 1 to 1000) and per source address (20; 1 to the overall one).

The tests start the listener on loopback by passing a :class:`Config` of their own
(``dataclasses.replace``) to ``door.runner``: no setting lets a production listener admit a
private or loopback source.
"""

import ipaddress
import math
import os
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
MIN_DEADLINE, MAX_DEADLINE = 5.0, 90.0
DEFAULT_HOLD_SECONDS = 25.0  # core/connector/held.py's default for CONNECTOR_HOLD_SECONDS
DEFAULT_PER_SECOND, MAX_PER_SECOND = 50, 1000
DEFAULT_PER_ADDRESS = 20
PATH = "/mcp"
# The headers an edge sets to the one client address and overwrites when a client sent one (lower case -> as
# written). A standard request header, or one a proxy only appends to, never names the client.
CLIENT_IP_HEADERS = {"cf-connecting-ip": "CF-Connecting-IP"}
# The most addresses the allowed ranges may hold together, per IP version: a /16's worth of IPv4 addresses
# (Anthropic's published ranges are two /21s) and a /40's worth of IPv6 ones (256 /48s).
MAX_ALLOWED = {4: 2 ** 16, 6: 2 ** 88}


def _nets(*texts: str) -> Tuple["Network", ...]:
    return tuple(ipaddress.ip_network(t) for t in texts)


# Where a trusted proxy may be: loopback, RFC 1918, CGNAT, link-local, IPv6 loopback, unique-local, link-local.
PROXY_RANGES = _nets("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
                     "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10")
# Never an allowed source: the proxy ranges, and what is not a host on the internet (this network, multicast,
# reserved, IPv4-mapped IPv6).
NOT_PUBLIC = PROXY_RANGES + _nets("0.0.0.0/8", "224.0.0.0/4", "240.0.0.0/4", "::/128", "::ffff:0:0/96",
                                  "ff00::/8")
MAX_PROXY_PREFIX = {4: 16, 6: 48}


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
    per_second: int = DEFAULT_PER_SECOND
    per_address: int = DEFAULT_PER_ADDRESS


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
    _check_allowed(allowed)
    header = _env("CONNECTOR_CLIENT_IP_HEADER") or None
    trusted: Tuple[Network, ...] = ()
    if header is not None:
        known = CLIENT_IP_HEADERS.get(header.lower())
        if known is None:
            raise ConfigError(f"CONNECTOR_CLIENT_IP_HEADER: {header[:64]!r} is not a header an edge sets to the one "
                              f"client address and overwrites; Dana takes only {', '.join(CLIENT_IP_HEADERS.values())}"
                              " (server/docs/operations.md, \"Putting the connector on the internet\").")
        header = known
        trusted = networks(_env("CONNECTOR_TRUSTED_PROXIES"), "CONNECTOR_TRUSTED_PROXIES")
        if not trusted:
            raise ConfigError("CONNECTOR_CLIENT_IP_HEADER is set but CONNECTOR_TRUSTED_PROXIES is not: name the "
                              "proxies whose header Dana may believe.")
        _check_trusted(trusted, allowed)
    elif _env("CONNECTOR_TRUSTED_PROXIES"):
        raise ConfigError("CONNECTOR_TRUSTED_PROXIES is set without CONNECTOR_CLIENT_IP_HEADER: name the header "
                          "those proxies put the client's address in.")
    cert, key = _env("CONNECTOR_TLS_CERT") or None, _env("CONNECTOR_TLS_KEY") or None
    if bool(cert) != bool(key):
        raise ConfigError("CONNECTOR_TLS_CERT and CONNECTOR_TLS_KEY go together: set both or neither.")
    for setting, path in (("CONNECTOR_TLS_CERT", cert), ("CONNECTOR_TLS_KEY", key)):
        if path and not os.path.isfile(path):
            raise ConfigError(f"{setting}: no file at {path}.")
    deadline = _seconds("CONNECTOR_DEADLINE_SECONDS", DEFAULT_DEADLINE)
    if not MIN_DEADLINE <= deadline <= MAX_DEADLINE:
        raise ConfigError(f"CONNECTOR_DEADLINE_SECONDS must be at least {MIN_DEADLINE:g} and at most {MAX_DEADLINE:g}.")
    hold = _seconds("CONNECTOR_HOLD_SECONDS", DEFAULT_HOLD_SECONDS)
    if hold >= deadline:
        raise ConfigError(f"CONNECTOR_DEADLINE_SECONDS ({deadline:g}) must be more than CONNECTOR_HOLD_SECONDS "
                          f"({hold:g}): a held call answers before the deadline.")
    overall = _count("CONNECTOR_REQUESTS_PER_SECOND", DEFAULT_PER_SECOND, MAX_PER_SECOND)
    per_address = _count("CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS", min(DEFAULT_PER_ADDRESS, overall), overall)
    return Config(port=port, host=_env("CONNECTOR_HOST") or DEFAULT_HOST, public_url=public, allowed=allowed,
                  header=header, trusted=trusted, tls_cert=cert, tls_key=key, deadline=deadline,
                  per_second=overall, per_address=per_address)


def _seconds(setting: str, default: float) -> float:
    raw = _env(setting)
    try:
        value = float(raw) if raw else default
    except ValueError:
        raise ConfigError(f"{setting}: {raw[:32]!r} is not a number of seconds.") from None
    if not math.isfinite(value):
        raise ConfigError(f"{setting}: {raw[:32]!r} is not a number of seconds.")
    return value


def _count(setting: str, default: int, most: int) -> int:
    raw = _env(setting)
    try:
        value = int(raw) if raw else default
    except ValueError:
        raise ConfigError(f"{setting}: {raw[:32]!r} is not a whole number.") from None
    if not 1 <= value <= most:
        raise ConfigError(f"{setting} must be at least 1 and at most {most}.")
    return value


def _check_allowed(allowed: Sequence[Network]) -> None:
    """The allowed ranges are a few public ones: no address that is not on the internet, and few in all.

    Raises:
        ConfigError: one that is private, loopback, link-local, CGNAT, multicast or reserved, or too many in all.
    """
    if not allowed:
        raise ConfigError("CONNECTOR_ALLOWED_CIDRS names no range.")
    for net in allowed:
        bad = next((n for n in NOT_PUBLIC if n.version == net.version and net.overlaps(n)), None)  # type: ignore[arg-type]
        if bad is not None:
            raise ConfigError(f"CONNECTOR_ALLOWED_CIDRS: {net} reaches {bad}, which is not on the internet (private, "
                              "loopback, link-local, CGNAT or reserved); the allowed ranges are Anthropic's published "
                              "ones.")
    for version, most in MAX_ALLOWED.items():
        total = sum(n.num_addresses for n in ipaddress.collapse_addresses(  # type: ignore[type-var]
            [n for n in allowed if n.version == version]))
        if total > most:
            size = "a /16" if version == 4 else "a /40"
            raise ConfigError(f"CONNECTOR_ALLOWED_CIDRS: the IPv{version} ranges hold {total:,} addresses together, "
                              f"more than {size}'s worth; name Anthropic's published ranges, not a part of the "
                              "internet.")


def _check_trusted(trusted: Sequence[Network], allowed: Sequence[Network]) -> None:
    """Each trusted proxy range is a small private one, apart from the allowed ranges.

    Raises:
        ConfigError: one that is public, larger than a /16 (IPv6: a /48), or overlaps an allowed range.
    """
    for net in trusted:
        if not any(n.version == net.version and net.subnet_of(n) for n in PROXY_RANGES):  # type: ignore[arg-type]
            raise ConfigError(f"CONNECTOR_TRUSTED_PROXIES: {net} is not a loopback, private (RFC 1918), CGNAT, "
                              "link-local or unique-local range; a trusted proxy is the one next to Dana.")
        if net.prefixlen < MAX_PROXY_PREFIX[net.version]:
            raise ConfigError(f"CONNECTOR_TRUSTED_PROXIES: {net} is larger than a /{MAX_PROXY_PREFIX[net.version]}; "
                              "name the proxy's own address or its small network.")
        hit = next((a for a in allowed if a.version == net.version and net.overlaps(a)), None)  # type: ignore[arg-type]
        if hit is not None:
            raise ConfigError(f"CONNECTOR_TRUSTED_PROXIES: {net} overlaps the allowed range {hit}.")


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
