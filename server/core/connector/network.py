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
  ceiling on requests without a cloud app's key, overall (50; 1 to 1000) and per source address
  (20; 1 to the overall one).
- ``CONNECTOR_APP_REQUESTS_PER_SECOND``: each cloud app's own requests a second, every method
  (10; 1 to 100; its bucket holds twice that), never counted against the ceiling.
- Any other ``CONNECTOR_*`` name (:data:`SETTINGS` lists them all): a misspelled setting, which would be
  ignored without a word, so the listener does not start; with no listener wanted it is logged at start.
  Except the names a Kubernetes service link or a Docker link injected (:func:`service_link`): ignored.

The tests start the listener on loopback by passing a :class:`Config` of their own
(``dataclasses.replace``) to ``door.runner``: no setting lets a production listener admit a
private or loopback source.
"""

import difflib
import ipaddress
import logging
import math
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

from core import special_addresses, users

logger = logging.getLogger(__name__)

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

# Anthropic's published source ranges for connectors (https://platform.claude.com/docs/en/api/ip-addresses).
DEFAULT_ALLOWED = "160.79.104.0/21,153.61.216.0/21"
# CONNECTOR_ALLOWED_CIDRS's one word instead of ranges: every source address (the key and the edge's secret only).
ANY_SOURCE = "any"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_DEADLINE = 30.0
MIN_DEADLINE, MAX_DEADLINE = 5.0, 90.0
DEFAULT_HOLD_SECONDS = 25.0  # core/connector/held.py's default for CONNECTOR_HOLD_SECONDS
DEFAULT_PER_SECOND, MAX_PER_SECOND = 50, 1000
DEFAULT_PER_ADDRESS = 20
# Each cloud app's own requests a second (its bucket holds twice as many: a conversation's first burst).
DEFAULT_PER_APP, MAX_PER_APP = 10, 100
PATH = "/mcp"
# The headers an edge sets to the one client address and overwrites when a client sent one (lower case -> as
# written). A standard request header, or one a proxy only appends to, never names the client.
CLIENT_IP_HEADERS = {"cf-connecting-ip": "CF-Connecting-IP"}
# The most addresses the allowed ranges may hold together, per IP version: a /16's worth of IPv4 addresses
# (Anthropic's published ranges are two /21s) and a /40's worth of IPv6 ones (256 /48s).
MAX_ALLOWED = {4: 2 ** 16, 6: 2 ** 88}


# Where a trusted proxy may be, and never an allowed source: one list with the restricted download's gate
# (core/special_addresses.py: the private ranges and IANA's special-purpose prefixes; IPv6 must also be global
# unicast; an IPv4-mapped address is compared as its IPv4 one, :func:`address`, never allowed as such).
PROXY_RANGES = special_addresses.PRIVATE_RANGES
SPECIAL_V4 = special_addresses.SPECIAL_V4
SPECIAL_V6 = special_addresses.SPECIAL_V6
NOT_PUBLIC = special_addresses.NOT_PUBLIC
GLOBAL_V6 = special_addresses.GLOBAL_V6
MAX_PROXY_PREFIX = {4: 16, 6: 48}
# The most addresses the trusted proxies may hold together: two /16s of IPv4, two /48s of IPv6 (a gateway's network
# and loopback fit; 256 private /16s do not).
MAX_PROXIES = {4: 2 ** 17, 6: 2 ** 81}
# The most entries a list of ranges may have (Anthropic publishes two): parsing and every lookup stay small.
MAX_ENTRIES = 32
# The edge secret: the header the edge adds to every request, and the shortest value taken.
EDGE_HEADER = "X-Dana-Edge-Secret"
MIN_EDGE_SECRET = 32
# The Unix socket's file mode: only Dana's own user (cloudflared run as the same user), or its group too.
SOCKET_MODES = {"600": 0o600, "660": 0o660}
# How the mode may be written: 600 or 660, with a leading 0 or 0o.
SOCKET_MODE_SPELLINGS = {f"{p}{m}": m for m in SOCKET_MODES for p in ("", "0", "0o")}
# How strong an edge secret must be (:func:`edge_secret_weakness`): its length times log2 of the smallest usual
# alphabet holding all its characters (digits, hex, letters, letters and digits, base64, visible ASCII) at least
# EDGE_BITS bits (``openssl rand -hex 32``: 256; 32 hex characters: 128); at least EDGE_PIECES of its
# 4-character pieces different from each other (a random one's nearly all are: a word or a block written again is
# not); and at most EDGE_RUNS of its neighbours next to each other in order (``abcd``, ``1234``, ``aabb``).
EDGE_BITS = 128
EDGE_PIECES = 0.8
EDGE_RUNS = 0.5
_ALPHABETS = ("0123456789", "0123456789abcdef", "0123456789ABCDEF", "abcdefghijklmnopqrstuvwxyz",
              "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "0123456789abcdefghijklmnopqrstuvwxyz",
              "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ",
              "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
              "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ+/=",
              "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_=",
              "".join(chr(c) for c in range(33, 127)))
# Every ``CONNECTOR_*`` setting there is: the door's (this module), the connected apps' limits
# (core/connector/limits.py), held calls (core/connector/held.py), the record (core/connector/record.py), and
# the tunnel's token Compose's connector-tunnel service reads from the same .env. Any other ``CONNECTOR_*`` name
# in the environment is a mistake (``CONNECTOR_EDGE_SECRT`` would leave the secret unrequired without a word):
# the listener does not start (:func:`config`), and without a listener it is logged (:func:`unknown`).
# server/docs/configuration.md's table and .env.example name exactly these (tests/test_connector_door.py).
SETTINGS = (
    "CONNECTOR_SOCKET", "CONNECTOR_SOCKET_MODE", "CONNECTOR_PORT", "CONNECTOR_HOST", "CONNECTOR_PUBLIC_URL",
    "CONNECTOR_ALLOWED_CIDRS", "CONNECTOR_CLIENT_IP_HEADER", "CONNECTOR_TRUSTED_PROXIES", "CONNECTOR_EDGE_SECRET",
    "CONNECTOR_TLS_CERT", "CONNECTOR_TLS_KEY", "CONNECTOR_DEADLINE_SECONDS", "CONNECTOR_REQUESTS_PER_SECOND",
    "CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS", "CONNECTOR_APP_REQUESTS_PER_SECOND", "CONNECTOR_TUNNEL_TOKEN",
    "CONNECTOR_HOLD_SECONDS", "CONNECTOR_HOLD_MINUTES", "CONNECTOR_LOG_DAYS",
    "CONNECTOR_CALLS_PER_MINUTE", "CONNECTOR_RESULT_CHARS_PER_DAY", "CONNECTOR_HELD_PER_DAY",
    "CONNECTOR_CLOUD_HELD_PER_DAY", "CONNECTOR_SENDS_PER_DAY", "CONNECTOR_ASKS_PER_DAY",
    "CONNECTOR_MODEL_CALLS_PER_DAY", "CONNECTOR_MODEL_STEPS_PER_DAY", "CONNECTOR_USER_LIMIT_TIMES",
    "CONNECTOR_MAX_APPS", "CONNECTOR_CLOUD_ACTS", "CONNECTOR_OPEN_HOST", "CONNECTOR_OPEN_APP_IDS",
)


class ConfigError(Exception):
    """A connector setting that does not hold: one sentence that says which and why."""


@dataclass(frozen=True)
class Config:
    """The connector listener's settings, parsed and checked (``port`` or ``socket``, never both)."""
    port: Optional[int]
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
    per_app: int = DEFAULT_PER_APP
    socket: Optional[str] = None
    socket_mode: int = 0o600
    # The value the edge adds in EDGE_HEADER (None: not required); never shown (repr) nor logged.
    edge_secret: Optional[str] = field(default=None, repr=False)
    # A second hostname whose requests skip the source-range check (``CONNECTOR_OPEN_HOST``), for an app whose
    # servers publish no addresses; only the cloud apps in ``open_apps`` (their ids) are served there, and it
    # needs the edge's secret. None: every request is held to ``allowed``.
    open_host: Optional[str] = None
    open_apps: Tuple[str, ...] = ()
    # ``CONNECTOR_ALLOWED_CIDRS=any``: no source ranges at all, on every hostname, for every cloud app (needs the
    # edge's secret); ``allowed`` is then empty.
    any_source: bool = False

    @property
    def where(self) -> str:
        """Where it listens, as the log says it."""
        return f"unix:{self.socket}" if self.socket else f"{self.host}:{self.port}"


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def networks(text: str, setting: str) -> Tuple[Network, ...]:
    """The CIDRs of a comma-separated setting (an address alone is its own /32 or /128).

    Raises:
        ConfigError: an entry that is not a network, one with host bits set, or the whole internet.
    """
    out: List[Network] = []
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) > MAX_ENTRIES:
        raise ConfigError(f"{setting}: {len(parts):,} entries; at most {MAX_ENTRIES} (Anthropic publishes two ranges).")
    for part in parts:
        try:
            net = ipaddress.ip_network(part, strict=True)
        except ValueError:
            raise ConfigError(f"{setting}: {part!r} is not a network in CIDR form (like 203.0.113.0/24).") from None
        if net.prefixlen == 0:
            raise ConfigError(f"{setting}: {part} is the whole internet, not a range.")
        out.append(net)
    return tuple(out)


def configured() -> bool:
    """``CONNECTOR_PORT`` or ``CONNECTOR_SOCKET`` is set: the listener is wanted (whether its settings hold is
    :func:`config`'s)."""
    return bool(_env("CONNECTOR_PORT") or _env("CONNECTOR_SOCKET"))


def config() -> Config:
    """The connector listener's settings.

    Raises:
        ConfigError: unset (``CONNECTOR_PORT``), or a setting that does not hold.
    """
    raw_port, sock = _env("CONNECTOR_PORT"), _env("CONNECTOR_SOCKET") or None
    if not raw_port and not sock:
        raise ConfigError("This Dana has no public address for connected apps: CONNECTOR_SOCKET (or CONNECTOR_PORT) "
                          "and CONNECTOR_PUBLIC_URL are not set (server/docs/operations.md, \"Putting the connector on "
                          "the internet\").")
    mistakes = unknown()
    if mistakes:
        raise ConfigError(f"{_unknown_sentence(mistakes[0])} A misspelled setting would be ignored without a word, so "
                          f"the listener does not start{f' ({len(mistakes) - 1} more such names)' if len(mistakes) > 1 else ''}.")
    if raw_port and sock:
        raise ConfigError("CONNECTOR_PORT and CONNECTOR_SOCKET: set one, not both (the socket for a tunnel client "
                          "beside Dana, the port otherwise).")
    port: Optional[int] = None
    if raw_port:
        try:
            port = int(raw_port)
        except ValueError:
            raise ConfigError(f"CONNECTOR_PORT: {raw_port[:32]!r} is not a port number.") from None
        if not 1 <= port <= 65535:
            raise ConfigError(f"CONNECTOR_PORT: {port} is not a port number.")
        if port == _main_port():
            raise ConfigError(f"CONNECTOR_PORT: {port} is the main listener's port; the connector needs its own.")
    if sock is not None:
        _check_socket_path(sock)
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
    any_source = (_env("CONNECTOR_ALLOWED_CIDRS") or "").strip().lower() == ANY_SOURCE
    if any_source:
        if _edge_secret() is None:
            raise ConfigError("CONNECTOR_ALLOWED_CIDRS=any needs CONNECTOR_EDGE_SECRET: with no source ranges, the "
                              "edge's secret is what says a request came through your own edge.")
        allowed: Tuple[Network, ...] = ()
    else:
        allowed = networks(_env("CONNECTOR_ALLOWED_CIDRS") or DEFAULT_ALLOWED, "CONNECTOR_ALLOWED_CIDRS")
        _check_allowed(allowed)
        allowed = _collapsed(allowed)
    header = _env("CONNECTOR_CLIENT_IP_HEADER") or None
    trusted: Tuple[Network, ...] = ()
    if header is not None:
        known = CLIENT_IP_HEADERS.get(header.lower())
        if known is None:
            raise ConfigError(f"CONNECTOR_CLIENT_IP_HEADER: {header[:64]!r} is not a header an edge sets to the one "
                              f"client address and overwrites; Dana takes only {', '.join(CLIENT_IP_HEADERS.values())}"
                              " (server/docs/operations.md, \"Putting the connector on the internet\").")
        header = known
    if sock is not None:
        # The socket's peer is the tunnel client itself: its header is the client, and it must be there.
        if header is None:
            raise ConfigError("CONNECTOR_SOCKET needs CONNECTOR_CLIENT_IP_HEADER=CF-Connecting-IP: the tunnel client "
                              "on the socket says who the client is.")
        for setting in ("CONNECTOR_TRUSTED_PROXIES", "CONNECTOR_HOST", "CONNECTOR_TLS_CERT", "CONNECTOR_TLS_KEY"):
            if _env(setting):
                raise ConfigError(f"{setting} does not apply to CONNECTOR_SOCKET (its peer is the tunnel client beside "
                                  "Dana, over plain HTTP): leave it unset.")
    elif header is not None:
        trusted = networks(_env("CONNECTOR_TRUSTED_PROXIES"), "CONNECTOR_TRUSTED_PROXIES")
        if not trusted:
            raise ConfigError("CONNECTOR_CLIENT_IP_HEADER is set but CONNECTOR_TRUSTED_PROXIES is not: name the "
                              "proxies whose header Dana may believe.")
        _check_trusted(trusted, allowed)
        trusted = _collapsed(trusted)
    elif _env("CONNECTOR_TRUSTED_PROXIES"):
        raise ConfigError("CONNECTOR_TRUSTED_PROXIES is set without CONNECTOR_CLIENT_IP_HEADER: name the header "
                          "those proxies put the client's address in.")
    cert, key = _env("CONNECTOR_TLS_CERT") or None, _env("CONNECTOR_TLS_KEY") or None
    if bool(cert) != bool(key):
        raise ConfigError("CONNECTOR_TLS_CERT and CONNECTOR_TLS_KEY go together: set both or neither.")
    for setting, path in (("CONNECTOR_TLS_CERT", cert), ("CONNECTOR_TLS_KEY", key)):
        if path and not os.path.isfile(path):
            raise ConfigError(f"{setting}: no file at {path}.")
    host = _host(sock is not None, bool(cert), header is not None)
    deadline = _seconds("CONNECTOR_DEADLINE_SECONDS", DEFAULT_DEADLINE)
    if not MIN_DEADLINE <= deadline <= MAX_DEADLINE:
        raise ConfigError(f"CONNECTOR_DEADLINE_SECONDS must be at least {MIN_DEADLINE:g} and at most {MAX_DEADLINE:g}.")
    hold = _seconds("CONNECTOR_HOLD_SECONDS", DEFAULT_HOLD_SECONDS)
    if not 0 < hold < deadline:
        raise ConfigError(f"CONNECTOR_HOLD_SECONDS ({hold:g}) must be more than 0 and less than "
                          f"CONNECTOR_DEADLINE_SECONDS ({deadline:g}): a held call answers before the deadline.")
    overall = _count("CONNECTOR_REQUESTS_PER_SECOND", DEFAULT_PER_SECOND, MAX_PER_SECOND)
    per_address = _count("CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS", min(DEFAULT_PER_ADDRESS, overall), overall)
    per_app = _count("CONNECTOR_APP_REQUESTS_PER_SECOND", DEFAULT_PER_APP, MAX_PER_APP)
    raw_mode = _env("CONNECTOR_SOCKET_MODE")
    if raw_mode and sock is None:
        raise ConfigError("CONNECTOR_SOCKET_MODE is set without CONNECTOR_SOCKET.")
    if raw_mode and raw_mode not in SOCKET_MODE_SPELLINGS:
        raise ConfigError(f"CONNECTOR_SOCKET_MODE: {raw_mode[:8]!r} is not 600 (Dana's user only: the tunnel client "
                          "runs as the same user) or 660 (its group too).")
    open_host, open_apps = _open_door(public, _edge_secret())
    return Config(port=port, host=host, public_url=public, allowed=allowed,
                  header=header, trusted=trusted, tls_cert=cert, tls_key=key, deadline=deadline,
                  per_second=overall, per_address=per_address, per_app=per_app, socket=sock,
                  socket_mode=SOCKET_MODES[SOCKET_MODE_SPELLINGS[raw_mode] if raw_mode else "600"],
                  edge_secret=_edge_secret(), open_host=open_host, open_apps=open_apps, any_source=any_source)


_HOSTNAME = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_APP_ID = re.compile(r"[0-9a-f]{12}")


def _open_door(public: str, edge: Optional[str]) -> Tuple[Optional[str], Tuple[str, ...]]:
    """``CONNECTOR_OPEN_HOST`` and ``CONNECTOR_OPEN_APP_IDS``: a hostname whose requests are not held to the source
    ranges, and the cloud apps (ids) served there; both or neither. It needs the edge's secret (a request must have
    come through the owner's edge, which is the only thing left to say so) and is not the public address's host.

    Raises:
        ConfigError: one without the other, a name that is no hostname, the same host as the public address, an
            id that is no app id, or no edge secret."""
    host = (_env("CONNECTOR_OPEN_HOST") or "").strip().lower()
    ids = [i.strip().lower() for i in (_env("CONNECTOR_OPEN_APP_IDS") or "").split(",") if i.strip()]
    if not host and not ids:
        return None, ()
    if not host or not ids:
        raise ConfigError("CONNECTOR_OPEN_HOST and CONNECTOR_OPEN_APP_IDS go together: set both or neither.")
    if not _HOSTNAME.fullmatch(host):
        raise ConfigError(f"CONNECTOR_OPEN_HOST: {host[:64]!r} is not a hostname (like open.example.com).")
    if host == (urlsplit(public).hostname or "").lower():
        raise ConfigError("CONNECTOR_OPEN_HOST must be another hostname than CONNECTOR_PUBLIC_URL's: that one stays "
                          "held to the source ranges.")
    bad = next((i for i in ids if not _APP_ID.fullmatch(i)), None)
    if bad is not None:
        raise ConfigError(f"CONNECTOR_OPEN_APP_IDS: {bad[:32]!r} is not a connected app's id (12 hex characters, "
                          "as `dana connector list` shows).")
    if edge is None:
        raise ConfigError("CONNECTOR_OPEN_HOST needs CONNECTOR_EDGE_SECRET: with no source ranges, the edge's secret "
                          "is what says a request came through your own edge.")
    return host, tuple(dict.fromkeys(ids))


# The suffixes of the names Kubernetes' service links (a Service ``connector-tunnel`` in Dana's namespace gives
# ``CONNECTOR_TUNNEL_SERVICE_HOST``, ``CONNECTOR_TUNNEL_PORT_443_TCP_ADDR``…) and Docker's container links inject.
_LINK_SUFFIX = re.compile(r"SERVICE_HOST|SERVICE_PORT(?:_[A-Z0-9_]+)?|PORT(?:_(\d{1,5})_(TCP|UDP|SCTP)(?:_(PROTO|PORT|ADDR))?)?")
_LINK_URL = re.compile(r"(tcp|udp|sctp)://(\[[0-9A-Fa-f:.]+\]|[0-9.]+):(\d{1,5})")


def _ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text.strip("[]"))
        return True
    except ValueError:
        return False


def service_link(name: str, env: Optional[dict] = None) -> bool:
    """``name`` is one a Kubernetes service link or a Docker link injected, not a setting nor a typo of one: its form
    (``<SERVICE>_SERVICE_HOST``, ``_SERVICE_PORT``, ``_SERVICE_PORT_<NAME>``, ``_PORT``, ``_PORT_<n>_<TCP|UDP|SCTP>``
    and that with ``_PROTO``, ``_PORT`` or ``_ADDR``) with the evidence those inject beside it: the service's
    ``<SERVICE>_SERVICE_HOST`` holding an IP address, or the value itself the shape a link writes (``tcp://<ip>:<port>``
    for ``_PORT`` and ``_PORT_<n>_TCP`` with the same port, an IP address for ``_ADDR``, ``<n>`` for ``_PORT``, the
    protocol for ``_PROTO``). A setting's name (:data:`SETTINGS`) never is one, and a typo with a value a person would
    write (``CONNECTOR_TUNNEL_PORT=8443``) is not either: it still stops the listener."""
    env = os.environ if env is None else env
    upper = name.upper()
    if upper in SETTINGS or not upper.startswith("CONNECTOR"):
        return False
    value = str(env.get(name, "")).strip()
    for at in [i for i, c in enumerate(upper) if c == "_"]:
        service, suffix = upper[:at], upper[at + 1:]
        found = _LINK_SUFFIX.fullmatch(suffix)
        if found is None:
            continue
        if _ip(str(env.get(service + "_SERVICE_HOST", "")).strip()):
            return True  # a Kubernetes service: every one of its names comes with its host
        port, proto, part = found.groups()
        if suffix == "PORT" or (port and not part):
            link = _LINK_URL.fullmatch(value)
            if link and _ip(link.group(2)) and (not port or (link.group(3) == port and link.group(1) == proto.lower())):
                return True
        elif part == "ADDR" and _ip(value):
            return True
        elif part == "PORT" and value == port:
            return True
        elif part == "PROTO" and value.lower() == proto.lower():
            return True
    return False


def unknown() -> List[str]:
    """The ``CONNECTOR_*`` names in the environment that are no setting (:data:`SETTINGS`), sorted. Names a service
    link injected (:func:`service_link`) are not settings and not typos: left out, with one debug line."""
    names = [name for name in os.environ if name.upper().startswith("CONNECTOR_") and name not in SETTINGS]
    links = sorted(name for name in names if service_link(name))
    if links:
        logger.debug(f"Connector settings: ignored {len(links)} names a service link injected ({', '.join(links[:8])}"
                     f"{', …' if len(links) > 8 else ''})")
    return sorted(set(names) - set(links))


def nearest(name: str) -> Optional[str]:
    """The known setting ``name`` most likely meant (a typo, another case), or None."""
    found = difflib.get_close_matches(name.upper(), SETTINGS, n=1, cutoff=0.6)
    return found[0] if found else None


def _unknown_sentence(name: str) -> str:
    near = nearest(name)
    return f"{name[:64]} is not a setting Dana knows" + (f" (did you mean {near}?)." if near else
                                                         " (server/docs/configuration.md lists them).")


def unknown_sentences() -> List[str]:
    """One sentence per ``CONNECTOR_*`` name in the environment that is no setting, naming the nearest one."""
    return [_unknown_sentence(name) for name in unknown()]


def protections(cfg: Config) -> Tuple[List[str], List[str]]:
    """What guards the listener with ``cfg``, in words: (what is on, what is off), for its start line, so a
    deployer reading the log sees what is missing."""
    on: List[str] = []
    off: List[str] = []
    if cfg.socket:
        on.append(f"a Unix socket ({cfg.socket}, mode {cfg.socket_mode:o}: "
                  + ("Dana's user only" if cfg.socket_mode == 0o600 else "Dana's user and the folder's group") + ")")
        on.append(f"the client's address from the tunnel client's {cfg.header}, required on every request")
    else:
        found = ipaddress.ip_address(cfg.host)
        where = "loopback" if found.is_loopback else ("every interface" if found.is_unspecified else "this address")
        off.append(f"a Unix socket: a TCP port ({cfg.host}:{cfg.port}, {where}), which every process sharing Dana's "
                   "network can reach")
        if cfg.header:
            on.append(f"the client's address from {cfg.header}, believed only from "
                      + ", ".join(str(n) for n in cfg.trusted))
        else:
            on.append("the client's address: the socket's peer (no proxy header believed)")
    (on if cfg.tls_cert else off).append("its own TLS" if cfg.tls_cert else
                                         "its own TLS (plain HTTP: whatever is in front ends TLS)")
    if cfg.edge_secret:
        on.append(f"the edge's secret, required in {EDGE_HEADER}")
    else:
        off.append("the edge's secret (CONNECTOR_EDGE_SECRET unset: a request need not come through your edge, "
                   "only name an address in the ranges)")
    if cfg.open_host:
        off.append(f"the source ranges on {cfg.open_host}: its requests may come from any address; only the cloud "
                   f"apps {', '.join(cfg.open_apps)} are served there, by their keys and the edge's secret")
    defaults = _collapsed(networks(DEFAULT_ALLOWED, "default"))
    if cfg.any_source:
        off.append("source ranges (CONNECTOR_ALLOWED_CIDRS=any): requests may come from any address on every hostname; "
                   "every cloud app's key works from anywhere, with the edge's secret")
    else:
        on.append("sources: " + ", ".join(str(n) for n in cfg.allowed)
                  + (" (Anthropic's published ranges)" if tuple(cfg.allowed) == defaults else " (not the default ranges)"))
    on.append(f"without a cloud app's key at most {cfg.per_address} requests a second per address, {cfg.per_second} "
              f"in all; {cfg.per_app} a second per cloud app")
    on.append(f"every call answered within {cfg.deadline:g} s")
    return on, off


def _main_port() -> int:
    try:
        return int(_env("PORT") or "8080")
    except ValueError:
        return 8080


def _check_socket_path(path: str) -> None:
    """``CONNECTOR_SOCKET`` names a socket file in a folder of its own (its folder's checks: door.py at start).

    Raises:
        ConfigError: a relative path, one too long for a socket, or one at the file system's root.
    """
    if not os.path.isabs(path) or os.path.normpath(path) != path:
        raise ConfigError(f"CONNECTOR_SOCKET: {path[:120]!r} is not an absolute path (like "
                          "/run/dana/connector/door.sock).")
    if len(os.fsencode(path)) > 100:
        raise ConfigError("CONNECTOR_SOCKET: the path is longer than a Unix socket's (100 bytes).")
    if os.path.dirname(path) == "/":
        raise ConfigError("CONNECTOR_SOCKET: the socket needs a folder of its own (like "
                          "/run/dana/connector/door.sock, the volume at /run/dana).")


def _host(socket_: bool, tls: bool, proxied: bool) -> str:
    """``CONNECTOR_HOST`` checked: an address (not a name), and loopback unless something on the way can be
    trusted: the listener's own TLS, or a trusted proxy that names the client.

    Raises:
        ConfigError: a name or garbage; a non-loopback address with plain HTTP and no trusted proxy.
    """
    raw = _env("CONNECTOR_HOST")
    if socket_:
        return ""
    if not raw:
        return DEFAULT_HOST
    try:
        found = ipaddress.ip_address(raw)
    except ValueError:
        raise ConfigError(f"CONNECTOR_HOST: {raw[:64]!r} is not an IP address (like 127.0.0.1, or 0.0.0.0 for every "
                          "interface).") from None
    if not found.is_loopback and not tls and not proxied:
        raise ConfigError(f"CONNECTOR_HOST: {raw} listens beyond this machine with plain HTTP and no trusted proxy. "
                          "Claude calls over https, so whatever ends TLS in front is a proxy Dana must know "
                          "(CONNECTOR_CLIENT_IP_HEADER, CONNECTOR_TRUSTED_PROXIES); or give the listener its own TLS "
                          "(CONNECTOR_TLS_CERT), or use 127.0.0.1 or CONNECTOR_SOCKET.")
    return raw


def _edge_secret() -> Optional[str]:
    """``CONNECTOR_EDGE_SECRET`` checked (None: not set).

    Raises:
        ConfigError: shorter than :data:`MIN_EDGE_SECRET` characters, or not a header value (visible ASCII only).
    """
    raw = os.getenv("CONNECTOR_EDGE_SECRET") or ""
    if not raw:
        return None
    if not all(33 <= ord(c) <= 126 for c in raw):
        raise ConfigError("CONNECTOR_EDGE_SECRET: only visible ASCII characters, no spaces (it travels in a header; "
                          "make one with: openssl rand -hex 32).")
    if len(raw) < MIN_EDGE_SECRET:
        raise ConfigError(f"CONNECTOR_EDGE_SECRET: {len(raw)} characters; at least {MIN_EDGE_SECRET} (make one with: "
                          "openssl rand -hex 32).")
    weakness = edge_secret_weakness(raw)
    if weakness:
        raise ConfigError(f"CONNECTOR_EDGE_SECRET: too easy to guess ({weakness}). A secret is taken when its length "
                          f"times log2 of its alphabet (digits 10, hex 16, letters and digits 62, base64 64, any "
                          f"visible character 94) is at least {EDGE_BITS} bits, at least {EDGE_PIECES:.0%} of its "
                          f"4-character pieces differ, and at most {EDGE_RUNS:.0%} of its neighbours are next in order "
                          "(abcd, 1234, aabb). Make one with: openssl rand -hex 32 (a random one passes).")
    return raw


def edge_secret_weakness(text: str) -> str:
    """Why ``text`` (visible ASCII) is too easy to guess as an edge secret, in a few words; "" when it is not. Three
    rules a random secret passes and a patterned one does not (see :data:`EDGE_BITS`)."""
    alphabet = min((len(a) for a in _ALPHABETS if set(text) <= set(a)), default=94)
    if len(text) * math.log2(alphabet) < EDGE_BITS:
        return f"about {len(text) * math.log2(alphabet):.0f} bits, at least {EDGE_BITS}"
    pieces = [text[i:i + 4] for i in range(len(text) - 3)]
    if pieces and len(set(pieces)) < EDGE_PIECES * len(pieces):
        return f"a piece written again: {len(set(pieces))} of its {len(pieces)} 4-character pieces differ"
    near = sum(1 for a, b in zip(text, text[1:]) if abs(ord(a) - ord(b)) <= 1)
    if near > EDGE_RUNS * (len(text) - 1):
        return f"runs: {near} of its {len(text) - 1} neighbours are next in order or the same"
    return ""


def _collapsed(nets: Sequence[Network]) -> Tuple[Network, ...]:
    """``nets`` collapsed per version (overlaps and neighbours merged): what every lookup scans."""
    out: List[Network] = []
    for version in (4, 6):
        out.extend(ipaddress.collapse_addresses([n for n in nets if n.version == version]))  # type: ignore[type-var]
    return tuple(out)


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
        if bad is None and net.version == 6 and not net.subnet_of(GLOBAL_V6):  # type: ignore[arg-type]
            bad = GLOBAL_V6
        if bad is not None:
            raise ConfigError(f"CONNECTOR_ALLOWED_CIDRS: {net} reaches {bad}, which is not a host on the internet "
                              "(private, loopback, link-local, CGNAT, documentation, translation or tunnelling, "
                              "multicast or reserved: IANA's special-purpose registries); the allowed ranges are "
                              "Anthropic's published ones.")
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
    for version, most in MAX_PROXIES.items():
        total = sum(n.num_addresses for n in ipaddress.collapse_addresses(  # type: ignore[type-var]
            [n for n in trusted if n.version == version]))
        if total > most:
            size = "two /16s" if version == 4 else "two /48s"
            raise ConfigError(f"CONNECTOR_TRUSTED_PROXIES: the IPv{version} ranges hold {total:,} addresses together, "
                              f"more than {size}' worth; name the proxy's own address or its small network.")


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
    """``text`` as exactly one IP address literal (an IPv4-mapped IPv6 address as its IPv4 one); None for
    anything else: a list, a port, a name, brackets, garbage, and a zone id (``%eth0``) of either family, which
    no address on the internet has (a header holding one did not come from the edge)."""
    text = (text or "").strip()
    if not text or len(text) > 64 or any(c in text for c in ", \t;\"'[]/%"):
        return None
    try:
        found = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(found, ipaddress.IPv6Address) and found.ipv4_mapped is not None:
        return found.ipv4_mapped
    return found


def _peer(text: str) -> Optional[Address]:
    """The socket's peer as an address: the kernel names an IPv6 link-local peer with its interface
    (``fe80::1%eth0``), the only place a zone id is taken (a proxy beside Dana on a link-local address)."""
    head, sep, zone = text.partition("%")
    if sep and zone and zone.isprintable() and len(zone) <= 16:
        found = address(head)
        return found if isinstance(found, ipaddress.IPv6Address) and found.is_link_local else None
    return address(text)


def within(found: Optional[Address], nets: Sequence[Network]) -> bool:
    """``found`` is in one of ``nets`` (never for no address). ``nets`` is collapsed and at most
    :data:`MAX_ENTRIES` long, so the scan is short."""
    return found is not None and any(found.version == n.version and found in n for n in nets)


def client(peer: Optional[str], header_values: Sequence[str], cfg: Config) -> Optional[Address]:
    """The client's address by the rules (None: refuse). On a Unix socket (``CONNECTOR_SOCKET``) the peer is
    the tunnel client: the header must be there, once, holding exactly one address. Without a configured
    header, the socket's peer. With one, the header is believed only from a trusted proxy, and then it must
    be there, once, holding exactly one address; from any other peer the header is ignored and the peer
    decides."""
    if cfg.socket:
        return address(header_values[0]) if len(header_values) == 1 else None
    found = _peer(peer or "")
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
