"""Inbound webhooks of addons (docs/writing-an-addon.md, "Webhooks"; docs/access.md, "Security rules").

An addon declares a webhook with how its sender proves itself::

    @addon.webhook("events", verify=hmac_signature("X-Hub-Signature-256", server_setting("webhook_secret"),
                                                   prefix="sha256="))
    async def events(call: WebhookCall) -> dict | None: ...

It answers at ``/webhook/<addon>/<path>``; a webhook verified by a
per-connection token (:func:`url_token`) at ``/webhook/<addon>/<path>/<token>``,
the token naming the user's connection (:func:`url_for` gives a user theirs).
The auth middleware lets these paths through without a Dana token
(:func:`is_inbound`); every request must pass every check of ``verify``
before the handler runs, else 403. A webhook cannot be declared without a
check. Secrets come from the addon's server settings
(``Addon(server_settings=)``, :func:`server_setting`) or from the
connection's encrypted credentials (:func:`credential`, only with
:func:`url_token`: the connection must be known before its secret is).

The handler runs with the connection's user current (``users.acting_as``)
when the webhook is per connection; otherwise without a user, and it finds the
user from the payload itself (``whatsapp``: the account WAHA names). It
returns a JSON-able dict (sent with 200), an aiohttp response, or None
(``{"status": "accepted"}``). Bodies over :data:`MAX_BODY` bytes get 413;
an unknown path, an addon that is not loaded or disabled, or a token that
names no current connection all answer 404 alike.
"""

import hashlib
import hmac
import json
import logging
import secrets
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Mapping, Optional, Tuple

from aiohttp import web

from core import server_settings, users
from core.users import User
from core.addons import crypto, state, store
from core.addons.addon import Addon, get_addon
from core.addons.hooks import CREDENTIAL, SERVER, WebhookCheck, HmacSignature, Hook, SecretRef, SharedSecret, UrlToken, signature

logger = logging.getLogger(__name__)

PREFIX = "/webhook/"
MAX_BODY = 1024 * 1024
# server_settings keys of the per-connection tokens: the hash → the user id, the user → the token (encrypted).
TOKEN_USER_KEY = "webhook_token.{addon}.{digest}"
USER_TOKEN_KEY = "webhook_url_token.{addon}.{user_id}"
def per_connection(hook: Hook) -> bool:
    """The webhook is verified by a per-connection URL token."""
    return any(isinstance(c, UrlToken) for c in hook.option("verify", ()))


@dataclass
class WebhookCall:
    """One verified request to a webhook: its raw body, headers and query,
    and the connection its URL token named (None for a webhook of the server)."""
    addon: str
    path: str
    body: bytes
    headers: Mapping[str, str]
    query: Mapping[str, str]
    conn: Optional[store.Connection] = None
    remote: str = ""
    _parsed: Any = field(default=None, repr=False)

    @property
    def user(self) -> Optional[User]:
        return self.conn.user if self.conn is not None else None

    def json(self) -> Any:
        """The body parsed as JSON.

        Raises:
            ValueError: not JSON.
        """
        if self._parsed is None:
            self._parsed = json.loads(self.body or b"null")
        return self._parsed


WebhookHandler = Callable[[WebhookCall], Awaitable[Any]]


# --- Per-connection tokens ---------------------------------------------------------

def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def connection_token(conn: store.Connection, *, rotate: bool = False) -> str:
    """The random token of ``conn``'s webhook URLs (made on first use; ``rotate``: a new one, the old stops working).

    Raises:
        CredentialsKeyError: no usable credentials key.
    """
    mine = USER_TOKEN_KEY.format(addon=conn.addon, user_id=conn.user.id)
    stored = server_settings.get(mine)
    if isinstance(stored, str) and stored and not rotate:
        token = str(crypto.decrypt(stored).get("token") or "")
        if token:
            return token
    if isinstance(stored, str) and stored:
        old = str(crypto.decrypt(stored).get("token") or "")
        if old:
            server_settings.delete(TOKEN_USER_KEY.format(addon=conn.addon, digest=_digest(old)))
    token = secrets.token_urlsafe(24)
    server_settings.put(TOKEN_USER_KEY.format(addon=conn.addon, digest=_digest(token)), conn.user.id)
    server_settings.put(mine, crypto.encrypt({"token": token}))
    return token


def connection_for(addon: str, token: str) -> Optional[store.Connection]:
    """The current connection of ``addon`` whose URL token is ``token`` (None: unknown, or no longer connected)."""
    if not token:
        return None
    user_id = server_settings.get(TOKEN_USER_KEY.format(addon=addon, digest=_digest(token)))
    user = users.get(user_id) if isinstance(user_id, str) else None
    if user is None:
        return None
    return store.get(user, addon)


def url_for(conn: store.Connection, path: str) -> str:
    """The path (from the server's root) ``conn``'s user gives the sender of the webhook ``path``."""
    hook = _hook(get_addon(conn.addon), path)
    if hook is None:
        raise KeyError(f"The {conn.addon} addon has no webhook {path!r}")
    url = f"{PREFIX}{conn.addon}/{path}"
    return f"{url}/{connection_token(conn)}" if per_connection(hook) else url


# --- Dispatch ---------------------------------------------------------------------------

def _hook(addon: Addon, path: str) -> Optional[Hook]:
    return next((h for h in addon.hooks if h.kind == "webhook" and h.key == path), None)


def webhooks(addon: Addon) -> Tuple[Hook, ...]:
    """The webhooks ``addon`` declares."""
    return tuple(h for h in addon.hooks if h.kind == "webhook")


def resolve(path: str) -> Optional[Tuple[Addon, Hook, str]]:
    """(addon, webhook, URL token or "") a request path is for, or None."""
    if not path.startswith(PREFIX):
        return None
    name, _, rest = path[len(PREFIX):].partition("/")
    try:
        addon = get_addon(name)
    except KeyError:
        return None
    hook = _hook(addon, rest)
    if hook is not None and not per_connection(hook):
        return addon, hook, ""
    head, _, token = rest.rpartition("/")
    hook = _hook(addon, head) if head else None
    if hook is not None and per_connection(hook) and token:
        return addon, hook, token
    return None


def is_inbound(path: str) -> bool:
    """``path`` is a declared webhook (reachable without a Dana token; the handler verifies the sender)."""
    return resolve(path) is not None


def _secret(addon: Addon, ref: SecretRef, conn: Optional[store.Connection]) -> str:
    if ref.kind == SERVER:
        return addon.server_value(ref.name)
    return str((conn.credentials if conn is not None else {}).get(ref.name) or "").strip()


def _passes(check: WebhookCheck, addon: Addon, request: web.Request, body: bytes, conn: Optional[store.Connection]) -> bool:
    if isinstance(check, UrlToken):
        return conn is not None
    secret = _secret(addon, check.secret, conn)
    sent = request.headers.get(check.header, "").strip()
    if not secret or not sent:
        return False
    if isinstance(check, SharedSecret):
        return hmac.compare_digest(sent.encode(), secret.encode())
    if check.prefix:
        if not sent.lower().startswith(check.prefix.lower()):
            return False
        sent = sent[len(check.prefix):]
    expected = signature(secret, body, check.algorithm, check.encoding)
    if check.encoding == "hex":
        sent, expected = sent.lower(), expected.lower()
    return hmac.compare_digest(sent.encode(), expected.encode())


async def _read_body(request: web.Request) -> Optional[bytes]:
    """The raw body, or None once it is over :data:`MAX_BODY` bytes."""
    if (request.content_length or 0) > MAX_BODY:
        return None
    chunks, size = [], 0
    while True:
        chunk = await request.content.readany()
        if not chunk:
            return b"".join(chunks)
        size += len(chunk)
        if size > MAX_BODY:
            return None
        chunks.append(chunk)


def _not_found() -> web.Response:
    return web.json_response({"error": "not_found"}, status=404)


async def handle(request: web.Request) -> web.StreamResponse:
    """POST /webhook/{addon}/{path} (and /{token}): verify, then run the addon's handler."""
    found = resolve(request.path)
    if found is None:
        return _not_found()
    addon, hook, token = found
    if not state.is_enabled(addon.name):
        return _not_found()
    body = await _read_body(request)
    if body is None:
        return web.json_response({"error": "too_large"}, status=413)
    conn = connection_for(addon.name, token) if token else None
    if token and conn is None:
        logger.warning(f"Webhook {request.path.rsplit('/', 1)[0]}/… refused from {request.remote}: unknown token")
        return _not_found()
    for check in hook.option("verify", ()):
        if not _passes(check, addon, request, body, conn):
            logger.warning(f"Webhook {addon.name}/{hook.key} refused from {request.remote}: "
                           f"{type(check).__name__} failed")
            return web.json_response({"error": "forbidden", "detail": "unverified webhook"}, status=403)
    call = WebhookCall(addon.name, hook.key, body, request.headers, request.query, conn, request.remote or "")
    if conn is not None:
        with users.acting_as(conn.user):
            result = await hook.func(call)
    else:
        result = await hook.func(call)
    if isinstance(result, web.StreamResponse):
        return result
    return web.json_response(result if result is not None else {"status": "accepted"})


def described(addon: Addon, user: User) -> list:
    """``addon``'s webhooks for ``user``'s Addons page: ``[{path, url}]`` (``url`` null for a
    per-connection one while they are not connected)."""
    out = []
    conn = store.get(user, addon.name)
    for hook in webhooks(addon):
        url: Optional[str] = f"{PREFIX}{addon.name}/{hook.key}"
        if per_connection(hook):
            try:
                url = url_for(conn, hook.key) if conn is not None else None
            except crypto.CredentialsKeyError:
                url = None
        out.append({"path": hook.key, "url": url, "per_connection": per_connection(hook)})
    return out


def setup(app: web.Application) -> None:
    """The one route of every addon's webhooks."""
    app.router.add_post(PREFIX + "{addon}/{rest:.+}", handle)

