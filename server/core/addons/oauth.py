"""Signing in at a service for a connection: OAuth 2 authorization code with
PKCE, token refresh and encrypted token storage (docs/writing-an-addon.md,
"Sign-in with OAuth").

An addon registers a :class:`Provider` once (at import)::

    oauth.register(oauth.Provider("github", addon="github", authorize_url=..., token_url=...,
                                  scopes=("repo",), client=lambda: (addon.server_value("client_id"),
                                                                    addon.server_value("client_secret"))))

and sets ``Addon(connect_url=oauth.connect_path("github"), credentials=(Field(oauth.CREDENTIAL, required=False), …))``.
Then:

- ``GET /api/oauth/<name>/connect`` (the caller's own; their cookie or token)
  → 302 to the service's consent page with a one-time ``state`` bound to the
  user and a PKCE challenge (503 ``oauth_not_configured`` while the
  provider's client id is empty);
- the service comes back to ``GET /api/oauth/<name>/callback?code=&state=``
  → the code is exchanged (with the PKCE verifier) for tokens, which
  ``on_grant`` stores (default: the addon's connection, credential
  :data:`CREDENTIAL`, as JSON, encrypted like every credential), then 302 to
  the Addons page with ``?oauth=connected|denied|expired|failed&provider=<name>``.

The redirect URI to register at the service is the server's public address +
the callback path (:func:`redirect_uri`). A provider may keep paths already
registered at its service (``connect_path=`` / ``callback_path=``: the Google
sign-in's ``/api/google/*``). ``await access_token(conn, name)`` gives a tool
a current access token, refreshing (and storing) it when it is about to expire.
"""

import asyncio
import base64
import hashlib
import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urlencode

import httpx
from aiohttp import web

from core import public_url, users
from core.auth import request_user
from core.users import User
from core.addons import crypto, store

logger = logging.getLogger(__name__)

PREFIX = "/api/oauth/"
# The credential the default storage keeps a connection's tokens in (JSON).
CREDENTIAL = "oauth_token"
STATE_TTL_SECONDS = 600
TOKEN_TIMEOUT_SECONDS = 20.0
# An access token this close to its expiry is refreshed before use.
REFRESH_MARGIN_SECONDS = 60
CONNECTED, DENIED, EXPIRED, FAILED = "connected", "denied", "expired", "failed"
DONE_PAGE = "/?oauth={result}&provider={provider}#addons"


@dataclass(frozen=True)
class Grant:
    """What the token endpoint gave: the tokens, when the access token
    expires (epoch seconds; 0: unknown), the scopes granted and the whole
    answer (``raw``: an id token, provider-specific fields)."""
    access_token: str
    refresh_token: str = ""
    expires_at: float = 0.0
    scopes: Tuple[str, ...] = ()
    raw: Mapping[str, Any] = field(default_factory=dict)

    def to_json(self) -> Dict[str, Any]:
        return {"access_token": self.access_token, "refresh_token": self.refresh_token,
                "expires_at": self.expires_at, "scopes": list(self.scopes)}


class OAuthError(Exception):
    """The service refused (the message names no secret)."""


class OAuthUnavailable(OAuthError):
    """The service could not be reached or could not answer now (a timeout, HTTP 429 or 5xx): worth a
    retry, and no reason to sign in again."""


# The scopes to ask a user for (a list, or a function of the user).
Scopes = Union[Sequence[str], Callable[[User], Sequence[str]]]
# What a grant becomes: store it for the user (raise OAuthError to refuse);
# returns whether something was connected / updated.
GrantHandler = Callable[[User, Grant], Union[bool, Awaitable[bool]]]


@dataclass(frozen=True)
class Provider:
    """A service users sign in at. ``client``: the server's OAuth client
    ``(id, secret)`` ("" secret for a public client; both usually server
    settings of the addon). ``addon``: whose connection the default storage
    fills. ``params``: extra query parameters of the consent page
    (``access_type=offline``…). ``on_grant``: stores a grant instead of the
    default. ``done_page``: where the browser goes after the callback
    (``{result}``, ``{provider}`` filled in)."""
    name: str
    authorize_url: str
    token_url: str
    client: Callable[[], Tuple[str, str]]
    addon: str = ""
    scopes: Scopes = ()
    pkce: bool = True
    params: Mapping[str, str] = field(default_factory=dict)
    on_grant: Optional[GrantHandler] = None
    connect_path: str = ""
    callback_path: str = ""
    done_page: str = DONE_PAGE

    def scopes_for(self, user: User) -> Tuple[str, ...]:
        return tuple(self.scopes(user) if callable(self.scopes) else self.scopes)

    def configured(self) -> bool:
        return bool(self.client()[0])


_providers: Dict[str, Provider] = {}


def register(provider: Provider) -> Provider:
    """Make ``provider`` known (its name once).

    Raises:
        ValueError: the name is taken, or neither ``addon`` nor ``on_grant`` says where grants go.
    """
    if provider.name in _providers and _providers[provider.name] is not provider:
        raise ValueError(f"The OAuth provider {provider.name!r} is registered twice")
    if not provider.addon and provider.on_grant is None:
        raise ValueError(f"The OAuth provider {provider.name!r} needs addon= or on_grant=")
    _providers[provider.name] = provider
    return provider


def provider(name: str) -> Provider:
    """The provider called ``name``.

    Raises:
        KeyError: no such provider.
    """
    return _providers[name]


def connect_path(name: str) -> str:
    """Where a client sends the user to sign in (``Addon(connect_url=)``)."""
    found = _providers.get(name)
    return (found.connect_path if found is not None and found.connect_path else f"{PREFIX}{name}/connect")


def callback_path(name: str) -> str:
    found = _providers.get(name)
    return (found.callback_path if found is not None and found.callback_path else f"{PREFIX}{name}/callback")


def redirect_uri(request: web.Request, name: str) -> str:
    """The redirect URI of provider ``name`` to register at its service:
    the server's public address (core/public_url.py) + its callback path."""
    return public_url.base_url(request) + callback_path(name)


# --- The consent flow -----------------------------------------------------------------

@dataclass(frozen=True)
class _Pending:
    provider: str
    user_id: str
    redirect_uri: str
    verifier: str
    expires: float


_states: Dict[str, _Pending] = {}
_lock = threading.Lock()


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def authorize_url(prov: Provider, user: User, redirect: str) -> str:
    """The service's consent page for ``user``, coming back to ``redirect``
    with a one-time state (good for :data:`STATE_TTL_SECONDS`) and, with
    ``pkce``, an S256 code challenge.

    Raises:
        OAuthError: the provider has no client id.
    """
    client_id, _ = prov.client()
    if not client_id:
        raise OAuthError(f"The server has no OAuth client for {prov.name}.")
    now = time.monotonic()
    verifier = secrets.token_urlsafe(48) if prov.pkce else ""
    with _lock:
        for old in [s for s, p in _states.items() if p.expires < now]:
            _states.pop(old, None)
        state = secrets.token_urlsafe(32)
        _states[state] = _Pending(prov.name, user.id, redirect, verifier, now + STATE_TTL_SECONDS)
    query: Dict[str, str] = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code",
                             "state": state, **prov.params}
    scopes = prov.scopes_for(user)
    if scopes:
        query["scope"] = " ".join(scopes)
    if verifier:
        query.update({"code_challenge": _challenge(verifier), "code_challenge_method": "S256"})
    return prov.authorize_url + ("&" if "?" in prov.authorize_url else "?") + urlencode(query)


def take_state(name: str, state: str) -> Optional[_Pending]:
    """The pending sign-in a state of provider ``name`` stands for, once; None when unknown, used or expired."""
    with _lock:
        pending = _states.pop(state or "", None)
    if pending is None or pending.provider != name or pending.expires < time.monotonic():
        return None
    return pending


async def _post_token(prov: Provider, data: Dict[str, str]) -> Grant:
    client_id, client_secret = prov.client()
    form = {**data, "client_id": client_id}
    if client_secret:
        form["client_secret"] = client_secret
    try:
        async with httpx.AsyncClient(timeout=TOKEN_TIMEOUT_SECONDS) as client:
            resp = await client.post(prov.token_url, data=form, headers={"Accept": "application/json"})
    except httpx.HTTPError as e:
        raise OAuthUnavailable(f"Could not reach {prov.name}'s token endpoint ({type(e).__name__}).") from None
    if resp.status_code == 429 or resp.status_code >= 500:
        raise OAuthUnavailable(f"{prov.name}'s token endpoint could not answer (HTTP {resp.status_code}).")
    try:
        body = resp.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    token = str(body.get("access_token") or "").strip()
    if resp.status_code != 200 or not token:
        raise OAuthError(f"{prov.name} refused (HTTP {resp.status_code}, {body.get('error') or 'no token'}).")
    try:
        expires_in = float(body.get("expires_in") or 0)
    except (TypeError, ValueError):
        expires_in = 0.0
    return Grant(access_token=token, refresh_token=str(body.get("refresh_token") or "").strip(),
                 expires_at=time.time() + expires_in if expires_in > 0 else 0.0,
                 scopes=tuple(str(body.get("scope") or "").split()), raw=body)


async def exchange(prov: Provider, code: str, pending: _Pending) -> Grant:
    """Turn the ``code`` the service sent to the callback into a :class:`Grant`.

    Raises:
        OAuthError: the service refused the code (:class:`OAuthUnavailable`: it could not answer).
    """
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": pending.redirect_uri}
    if pending.verifier:
        data["code_verifier"] = pending.verifier
    return await _post_token(prov, data)


async def refresh(prov: Provider, refresh_token: str) -> Grant:
    """A new access token for ``refresh_token`` (the grant keeps the old
    refresh token when the service sends none).

    Raises:
        OAuthError: the service refused it (revoked, expired; :class:`OAuthUnavailable`: it could not answer).
    """
    grant = await _post_token(prov, {"grant_type": "refresh_token", "refresh_token": refresh_token})
    if not grant.refresh_token:
        grant = Grant(grant.access_token, refresh_token, grant.expires_at, grant.scopes, grant.raw)
    return grant


# --- Storage on a connection ------------------------------------------------------------

def stored(conn: store.Connection) -> Optional[Grant]:
    """The grant stored on ``conn`` by the default storage, or None."""
    raw = conn.credentials.get(CREDENTIAL)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return Grant(str(data["access_token"]), str(data.get("refresh_token") or ""),
                     float(data.get("expires_at") or 0), tuple(data.get("scopes") or ()))
    except (ValueError, KeyError, TypeError):
        return None


def store_grant(prov: Provider, user: User, grant: Grant) -> bool:
    """The default storage: connect ``prov.addon`` for ``user`` with the
    grant (credential :data:`CREDENTIAL`), or replace the one stored."""
    creds = {CREDENTIAL: json.dumps(grant.to_json())}
    if store.is_connected(user, prov.addon):
        store.update(user, prov.addon, credentials=creds, by=user)
    else:
        store.connect(user, prov.addon, credentials=creds, by=user)
    return True


_refreshing: Dict[Tuple[str, str], "asyncio.Task[str]"] = {}  # (user id, addon) -> the refresh under way


async def access_token(conn: store.Connection, name: str) -> str:
    """A current access token of ``conn`` signed in at provider ``name``,
    refreshed (and stored again) when it expires within
    :data:`REFRESH_MARGIN_SECONDS`; calls at the same time share one refresh.
    When the service refuses the refresh, the connection is marked for
    reconnecting (``store.needs_reconnect``); not when it could not answer.

    Raises:
        OAuthError: no stored sign-in, or the refresh was refused
            (:class:`OAuthUnavailable`: the service could not answer now).
    """
    prov = provider(name)
    grant = stored(conn)
    if grant is not None and _current(grant):
        return grant.access_token
    key = (conn.user.id, conn.addon)
    task = _refreshing.get(key)
    if task is None or task.done():
        task = _refreshing[key] = asyncio.create_task(_refresh_stored(conn, prov), name=f"oauth:{conn.addon}")
        task.add_done_callback(lambda t: t.cancelled() or t.exception())  # heard also when every caller left
    # A caller that is stopped must not stop it: the service may have replaced the refresh token already.
    return await asyncio.shield(task)


async def _refresh_stored(conn: store.Connection, prov: Provider) -> str:
    """:func:`access_token`'s refresh: the connection as stored now, its new grant stored."""
    now = store.get(conn.user, conn.addon)  # the caller's copy may be older than the last refresh
    grant = stored(now) if now is not None else None
    if grant is None:
        raise OAuthError(f"The {conn.addon} connection has no {prov.name} sign-in; connect it again.")
    if _current(grant):
        return grant.access_token
    if not grant.refresh_token:
        store.needs_reconnect(conn.user, conn.addon, f"The {prov.name} sign-in expired; sign in again.")
        raise OAuthError(f"The {prov.name} sign-in expired and cannot be refreshed; connect it again.")
    try:
        fresh = await refresh(prov, grant.refresh_token)
    except OAuthUnavailable:
        raise
    except OAuthError as e:
        store.needs_reconnect(conn.user, conn.addon, str(e))
        raise
    store.update(conn.user, conn.addon, credentials={CREDENTIAL: json.dumps(fresh.to_json())})
    return fresh.access_token


def _current(grant: Grant) -> bool:
    return grant.expires_at == 0 or grant.expires_at - time.time() > REFRESH_MARGIN_SECONDS


# --- Routes -------------------------------------------------------------------------------

def _back(prov: Provider, result: str) -> web.HTTPFound:
    return web.HTTPFound(prov.done_page.format(result=result, provider=prov.name))


def _named(request: web.Request) -> Optional[Provider]:
    name = request.match_info.get("provider") or next(
        (p.name for p in _providers.values() if request.path in (p.connect_path, p.callback_path)), "")
    return _providers.get(name)


async def connect_api(request: web.Request) -> web.StreamResponse:
    """GET /api/oauth/{provider}/connect"""
    user = request_user(request)
    prov = _named(request)
    if prov is None:
        return web.json_response({"error": "not_found"}, status=404)
    if not prov.configured():
        return web.json_response({"error": "oauth_not_configured", "provider": prov.name,
                                  "message": f"The server has no OAuth client for {prov.name}."}, status=503)
    raise web.HTTPFound(authorize_url(prov, user, redirect_uri(request, prov.name)))


async def callback_api(request: web.Request) -> web.StreamResponse:
    """GET /api/oauth/{provider}/callback"""
    user = request_user(request)
    prov = _named(request)
    if prov is None:
        return web.json_response({"error": "not_found"}, status=404)
    pending = take_state(prov.name, request.query.get("state") or "")
    if pending is None or pending.user_id != user.id:
        raise _back(prov, EXPIRED)
    code = request.query.get("code") or ""
    if request.query.get("error") or not code:
        raise _back(prov, DENIED)
    try:
        grant = await exchange(prov, code, pending)
        with users.acting_as(user):
            if prov.on_grant is not None:
                done = prov.on_grant(user, grant)
                if not isinstance(done, bool):
                    done = await done
            else:
                done = store_grant(prov, user, grant)
    except OAuthError as e:
        logger.warning(f"The {prov.name} sign-in of user {user.id} failed: {e}")
        raise _back(prov, FAILED)
    except crypto.CredentialsKeyError as e:
        logger.error(f"Storing the {prov.name} sign-in of user {user.id} failed: {e}")
        raise _back(prov, FAILED)
    raise _back(prov, CONNECTED if done else DENIED)


def setup(app: web.Application) -> None:
    """The generic routes, and the paths a provider kept (``connect_path`` / ``callback_path``)."""
    app.router.add_get(PREFIX + "{provider}/connect", connect_api)
    app.router.add_get(PREFIX + "{provider}/callback", callback_api)
    for prov in _providers.values():
        if prov.connect_path:
            app.router.add_get(prov.connect_path, connect_api)
        if prov.callback_path:
            app.router.add_get(prov.callback_path, callback_api)
