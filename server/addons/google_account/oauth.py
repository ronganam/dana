"""Google OAuth shared by the addons that use a Google account (``calendar``,
``contacts``, ``gmail``): which scopes each needs, the consent flow that
connects them in one go, and the credentials their clients are built with.

The OAuth client (``GOOGLE_CLIENT_ID`` / ``GOOGLE_CLIENT_SECRET``) is the
server's and stays in env. A user's refresh token is the credential
``refresh_token`` of each Google addon they have: one consent stores the same
token on every addon whose scopes Google granted (:func:`store_grant`), and each
addon is still disconnected on its own.

Flow: the generic OAuth helper (core/addons/oauth.py, provider ``google``,
kept at the paths registered at Google): ``GET /api/google/connect`` → Google's
consent page (one-time state, PKCE) → ``GET /api/google/callback`` → the code
exchanged → :func:`store_grant`.
"""

import base64
import json
import logging
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

from google.oauth2.credentials import Credentials

from core.users import User
from core.addons import Connection, oauth, store
from core.addons.addon import get_addon, all_addons

logger = logging.getLogger(__name__)

AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
CONNECT_PATH = "/api/google/connect"
CALLBACK_PATH = "/api/google/callback"
# Asked with every consent: tells which Google account was connected (the addons' ``account``).
IDENTITY_SCOPES = ("openid", "email")
CREDENTIAL = "refresh_token"
# The step outside Dana before a Google addon can connect (``Addon(setup=)``), and its credential's words.
SETUP = ("An admin sets up the Google sign-in for this server once (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET; "
         "docs/configuration.md). Then Connect with Google below.",)
TOKEN_LABEL = "Google sign-in"
TOKEN_HELP = "Filled in by Connect with Google; you never type it."

# addon → the scopes its tools need (:func:`register`).
_scopes: Dict[str, Tuple[str, ...]] = {}


def register(addon: str, scopes: Tuple[str, ...]) -> None:
    """Declare that ``addon`` uses the user's Google account with ``scopes``
    (its credential is ``refresh_token``)."""
    _scopes[addon] = tuple(scopes)


def google_addons() -> List[str]:
    """The addons that use a Google account, in the fixed addon order."""
    return [k.name for k in all_addons() if k.name in _scopes]


def scopes_of(addon: str) -> Tuple[str, ...]:
    return _scopes.get(addon, ())


def oauth_client() -> Tuple[str, str]:
    """The server's OAuth client id and secret ("" when not set)."""
    return os.getenv("GOOGLE_CLIENT_ID") or "", os.getenv("GOOGLE_CLIENT_SECRET") or ""


def configured() -> bool:
    return all(oauth_client())


# --- Credentials for a connection -----------------------------------------------------------------

Signature = Tuple[str, str, str]  # user id, addon, refresh token

_credentials: Dict[Signature, Credentials] = {}
_lock = threading.Lock()


def refresh_token(conn: Connection) -> str:
    return (conn.credentials.get(CREDENTIAL) or "").strip()


def credentials(conn: Connection) -> Credentials:
    """The connection's OAuth credentials (cached per connection, so the access
    token is reused until it expires; a new refresh token starts over).

    Raises:
        ValueError: the server has no OAuth client or the connection no refresh token.
    """
    client_id, client_secret = oauth_client()
    token = refresh_token(conn)
    if not client_id or not client_secret or not token:
        raise ValueError(f"Missing Google credentials (the server's GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET, "
                         f"or the {conn.addon} connection's refresh token).")
    sig = (conn.user.id, conn.addon, token)
    with _lock:
        creds = _credentials.get(sig)
        if creds is None:
            for old in [s for s in _credentials if s[:2] == sig[:2]]:
                _credentials.pop(old, None)  # the connection's previous refresh token
            creds = _credentials[sig] = Credentials(token=None, refresh_token=token, token_uri=TOKEN_URI,
                                                    client_id=client_id, client_secret=client_secret)
    return creds


def refused(error: Exception) -> bool:
    """Google refused the connection's sign-in itself: the refresh token was
    revoked or expired, the access token was not accepted (HTTP 401), or the
    sign-in lacks a scope this request needs (HTTP 403 "insufficient"): only
    signing in again fixes it."""
    if type(error).__name__ == "RefreshError":
        return True
    status = getattr(getattr(error, "resp", None), "status", None)
    if status == 401:
        return True
    if status == 403:
        content = getattr(error, "content", b"") or b""
        text = (content.decode("utf-8", "replace") if isinstance(content, bytes) else str(content)).lower()
        return "insufficient" in text or "insufficient" in str(error).lower()
    return False


def failed(conn: Connection, error: Exception, service: str) -> str:
    """A short reason (never a token) for a failed request of ``conn`` to
    ``service`` ("Google Calendar"); when Google refused the sign-in
    (:func:`refused`), the connection is marked for reconnecting
    (``store.needs_reconnect``: a Reconnect card until the user signs in again)."""
    reason = failure_reason(error, service)
    if refused(error):
        store.needs_reconnect(conn.user, conn.addon, reason)
    return reason


def failure_reason(error: Exception, service: str) -> str:
    """A short reason (never a token) for a failed request to ``service``."""
    if isinstance(error, ValueError):  # no OAuth client / no refresh token (names no secret)
        return str(error)
    status = getattr(getattr(error, "resp", None), "status", None)
    if status == 403:
        return f"{service} refused the request (HTTP 403): connect Google again to grant this access."
    if status == 401:
        return f"{service} refused the sign-in (HTTP 401); connect Google again."
    if status:
        return f"{service} answered HTTP {status}."
    if type(error).__name__ == "RefreshError":
        return "Google refused the refresh token (revoked or expired); connect Google again."
    return f"Could not reach {service} ({type(error).__name__})."


# --- The consent flow (core/addons/oauth.py) ------------------------------------------------------

def wanted_scopes(user: User) -> List[str]:
    """Every scope to ask ``user`` for: those of each Google addon their access
    level allows, plus who they are."""
    out: List[str] = []
    for addon in google_addons():
        if get_addon(addon).allowed_for(user):
            out.extend(s for s in _scopes[addon] if s not in out)
    return [*out, *IDENTITY_SCOPES]


def _email_of(id_token: Any) -> Optional[str]:
    """The email in an id token that came straight from Google's token
    endpoint (so its signature is not checked)."""
    try:
        payload = str(id_token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        email = claims.get("email")
        return str(email) if email else None
    except Exception:
        return None


def store_grant(user: User, grant: oauth.Grant) -> Dict[str, str]:
    """Give ``grant``'s refresh token to every Google addon whose scopes were
    all granted: connect it, or replace the token of one already connected
    (``account``: the email of the grant's id token). An addon whose scopes
    were not granted is left as it is.

    Returns:
        addon → ``connected`` | ``updated`` | ``not_granted`` | ``not_allowed``.

    Raises:
        OAuthError: Google returned no refresh token.
    """
    if not grant.refresh_token:
        raise oauth.OAuthError("Google returned no refresh token.")
    email = _email_of(grant.raw.get("id_token"))
    granted = set(grant.scopes)
    out: Dict[str, str] = {}
    for addon in google_addons():
        if not get_addon(addon).allowed_for(user):
            out[addon] = "not_allowed"
        elif not set(_scopes[addon]) <= granted:
            out[addon] = "not_granted"
        elif store.is_connected(user, addon):
            store.update(user, addon, credentials={CREDENTIAL: grant.refresh_token}, account=email, by=user)
            out[addon] = "updated"
        else:
            store.connect(user, addon, credentials={CREDENTIAL: grant.refresh_token}, account=email, by=user)
            out[addon] = "connected"
    logger.info(f"Google consent stored for user {user.id}: {out}")
    return out


def _granted_any(user: User, grant: oauth.Grant) -> bool:
    return any(v in ("connected", "updated") for v in store_grant(user, grant).values())


PROVIDER = oauth.register(oauth.Provider(
    "google", authorize_url=AUTH_URI, token_url=TOKEN_URI, client=oauth_client,
    scopes=wanted_scopes,
    # offline + consent: Google returns a refresh token every time, not only on the first consent.
    params={"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"},
    on_grant=_granted_any, connect_path=CONNECT_PATH, callback_path=CALLBACK_PATH))
