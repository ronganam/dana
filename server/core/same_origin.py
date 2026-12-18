"""Requests a browser was made to send from another origin (cross-site request forgery), refused once for
every route (core/auth.py ``auth_middleware``; docs/access.md, "Enforcement"; SECURITY.md).

A browser attaches Dana's session cookie to any request to Dana's address, whoever's page started it:
``SameSite=Lax`` keeps it off a request another *site* starts, not one from another origin of the same
site (another subdomain of the owner's domain, another port on the same LAN address). So a request that
the cookie authenticates, or that needs no credential from a browser (the login and setup forms, local
development's credential-less admin), and that could change something (any method but GET, HEAD and
OPTIONS, and every WebSocket handshake, which is a GET that opens a two-way channel) must come from
Dana's own pages:

- ``Sec-Fetch-Site`` (every current browser sends it, a page cannot change it) decides when present:
  ``same-origin`` or ``none`` (the user's own navigation: an app's WebView signing in with ``postUrl``)
  pass; ``same-site`` and ``cross-site`` are refused.
- Without it, ``Origin`` decides: absent passes; present, its host and port must be the request's own
  (``Host``, which a proxy in front keeps) or ``PUBLIC_URL``'s. Its scheme is compared when the server
  knows the browser used HTTPS (core/proxies.py ``https``: TLS on this socket, a trusted proxy's
  ``X-Forwarded-Proto``, or ``PUBLIC_URL``'s scheme for its own host): an ``http`` origin is then foreign.
  ``X-Forwarded-Host`` is never believed. ``Origin: null`` (a sandboxed frame, a redirect across origins) is
  foreign.

What passes without either header: a client that is not a browser (it holds the cookie itself, so
there is nothing to forge), or a browser too old to send ``Origin`` on a POST, which cannot send a
cross-origin request with ``Content-Type: application/json`` either, and every JSON route requires that
type (:func:`json_body`).

A request authenticated by a Bearer token is not a browser's ambient authority (no page can make a
browser add the header to a request to another origin without a CORS preflight Dana never grants) and
is not checked; nor are inbound webhooks, which prove their sender themselves.
"""

import json
import logging
import unicodedata
from typing import Any, Optional, Tuple

from aiohttp import web
from yarl import URL

from core import proxies, public_url

logger = logging.getLogger(__name__)

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
SAME = frozenset({"same-origin", "none"})
REFUSED = {"error": "cross_origin", "detail": "This request came from another site's page; Dana's own pages "
                                              "only."}
JSON_TYPES = ("application/json",)
ORIGIN_REFUSED = "Origin of another host"


def guarded(request: web.BaseRequest) -> bool:
    """``request`` could change something: an unsafe method, or a WebSocket handshake."""
    if request.method not in SAFE_METHODS:
        return True
    return request.method == "GET" and request.headers.get("Upgrade", "").strip().lower() == "websocket"


def host_port(host: str) -> Optional[Tuple[str, Optional[int]]]:
    """``Host`` as (host in lower case, port or None)."""
    host = host.strip().lower()
    if not host:
        return None
    try:
        url = URL(f"http://{host}")
    except ValueError:
        return None
    if url.host is None or url.raw_path not in ("", "/") or url.user or url.query_string:
        return None
    return url.host, url.explicit_port


def _origin(text: str) -> Optional[Tuple[str, str, int]]:
    """An ``Origin`` value as (scheme, host, port), None when it names no origin (``null``, garbage)."""
    text = text.strip()
    if not text or text == "null":
        return None
    try:
        url = URL(text)
    except ValueError:
        return None
    if url.scheme not in ("http", "https") or not url.host or url.port is None or url.raw_path not in ("", "/") \
            or url.user or url.query_string or url.fragment:
        return None
    return url.scheme, url.host.lower(), url.port


def _default_port(scheme: str) -> int:
    return 443 if scheme == "https" else 80


def own_origin(request: web.BaseRequest, origin: str) -> bool:
    """``origin`` is the request's own: the host and port the browser addressed (``Host``), or ``PUBLIC_URL``'s;
    the scheme too when the browser used HTTPS (core/proxies.py ``https``)."""
    found = _origin(origin)
    if found is None:
        return False
    scheme, host, port = found
    configured = public_url.configured()
    if configured:
        mine = _origin(configured)
        if mine is not None and mine == found:
            return True
    hp = host_port(request.headers.get("Host", ""))
    if hp is None or hp[0] != host:
        return False
    if proxies.https(request) and scheme != "https":
        return False
    # A browser leaves the port out of both when it is its scheme's default.
    return (hp[1] if hp[1] is not None else _default_port(scheme)) == port


def foreign(request: web.BaseRequest) -> Optional[str]:
    """Why ``request`` (one :func:`guarded`) is refused as another origin's, or None: it is Dana's own page's,
    or a client that is not a browser."""
    site = request.headers.get("Sec-Fetch-Site")
    if site is not None:
        return None if site.strip().lower() in SAME else f"Sec-Fetch-Site {site.strip().lower()[:20]}"
    origin = request.headers.get("Origin")
    if origin is None:
        return None
    return None if own_origin(request, origin) else ORIGIN_REFUSED


# What the refusal's log line adds when ``Origin`` decided and ``PUBLIC_URL`` is unset: the usual cause of Dana's own
# pages being refused is a reverse proxy that rewrites ``Host`` (nginx's ``proxy_pass`` does by default).
PROXY_HINT = ("; if this was Dana's own page behind a reverse proxy that rewrites Host (nginx's proxy_pass does), set "
              "PUBLIC_URL to the address browsers use, or make the proxy keep Host (proxy_set_header Host $host): "
              "server/docs/operations.md, \"Behind a reverse proxy\"")


def refused(request: web.BaseRequest, why: str) -> web.Response:
    """The answer to a request refused as another origin's (one line in the log, never the header's value)."""
    hint = PROXY_HINT if why == ORIGIN_REFUSED and not public_url.configured() else ""
    logger.warning(f"Refused {request.method} {request.path} from another origin ({why}){hint}")
    return web.json_response(REFUSED, status=403)


# The longest path :func:`local_path` takes.
LOCAL_PATH_MAX = 2048


def local_path(value: Any, limit: int = LOCAL_PATH_MAX) -> Optional[str]:
    """``value`` when it is a path on this server (``/money``, ``/dashboard?zoom=98``), else None: the one rule for
    every target a caller gives Dana to send a browser or an app to (``next`` of ``/login`` and ``/login/device``,
    a live activity's or an answer's ``open``, a push message's link). Refused:

    - anything but a string of at most ``limit`` characters starting with one ``/`` (``//host`` is another site);
    - any character at or below the space, DEL, a backslash (browsers read ``\\`` as ``/``), and any Unicode space,
      control or format character: URL parsers drop a tab, CR or LF, so ``/\\t/evil.example`` would leave as
      ``//evil.example``;
    - a ``.`` or ``..`` segment, spelt out or percent-encoded (``%2e``: a browser reads it as a dot);
    - what the check cannot vouch for as written: parsed the way a ``Location`` header is written (yarl), it must
      have no scheme, no host and no user, and what it writes must start with ``/`` and not ``//``.

    Percent-encoded characters stay encoded (``/%2F/x`` is one path segment to a browser), and other Unicode
    letters are kept (written percent-encoded)."""
    if not isinstance(value, str) or not value or len(value) > limit:
        return None
    if not value.startswith("/") or value.startswith("//"):
        return None
    for c in value:
        if ord(c) <= 0x20 or ord(c) == 0x7F or c == "\\" or (
                ord(c) > 0x7F and unicodedata.category(c)[0] in ("Z", "C")):
            return None
    path = value.split("?", 1)[0].split("#", 1)[0]
    if any(segment.lower().replace("%2e", ".") in (".", "..") for segment in path.split("/")):
        return None
    try:
        url = URL(value)
        written = str(url)
    except (ValueError, TypeError):
        return None
    if url.scheme or url.host or url.user or url.is_absolute() or not written.startswith("/") \
            or written.startswith("//"):
        return None
    return value


class NotJSON(json.JSONDecodeError):
    """A body read as JSON whose ``Content-Type`` is not JSON: refused like a body that does not parse."""

    def __init__(self, content_type: str) -> None:
        super().__init__(f"Content-Type {content_type[:60]} is not application/json", "", 0)


def is_json(request: web.BaseRequest) -> bool:
    """The request says its body is JSON (``application/json``, or a ``+json`` type)."""
    kind = request.content_type.lower()
    return kind in JSON_TYPES or (kind.startswith("application/") and kind.endswith("+json"))


async def json_body(request: web.BaseRequest) -> Any:
    """The request's body as JSON, only when it says it is JSON (what ``request.json()`` does, without trusting
    any type): a form or a ``text/plain`` body is what another site's page can send without asking, so a JSON
    route never reads one.

    Raises:
        NotJSON: (a ``json.JSONDecodeError``, so every route's bad-JSON answer covers it) another type.
        json.JSONDecodeError: a body that does not parse.
    """
    if not is_json(request):
        raise NotJSON(request.content_type)
    return await request.json()
