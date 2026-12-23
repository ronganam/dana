"""Dana's client of a Bitwarden server (Bitwarden or Vaultwarden): the one sign-in with the master password,
which is not kept, and reading the vault afterwards (docs/bitwarden.md)."""

import asyncio
import base64
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple

import httpx

from core.addons import Connection, InvalidValue, LoginError, SiteLogin, addresses, store
from core.users import User
from addons.bitwarden import crypto, sites
from addons.bitwarden.config import ADDON, CODE, EMAIL, PASSWORD, URL

logger = logging.getLogger(__name__)

TIMEOUT = 20.0
# The vault as the server sends it (still encrypted) is read again after this long.
KEEP_SECONDS = 5 * 60
LOGIN = 1  # an item's type
REPROMPT = 1
_DEVICE = {"deviceType": "8", "deviceName": "Dana"}  # 8: Linux desktop
_HEADERS = {"Device-Type": "8", "Bitwarden-Client-Name": "desktop", "Bitwarden-Client-Version": "2026.10.0"}


@dataclass
class _Vault:
    key: crypto.Key
    orgs: Dict[str, crypto.Key]
    ciphers: List[Dict[str, Any]]
    groups: List[FrozenSet[str]]
    at: float = field(default_factory=time.monotonic)


_vaults: Dict[str, Tuple[str, _Vault]] = {}  # user id → (what identifies the connection, the vault)


def _get(data: Any, name: str) -> Any:
    """A field of an answer, whichever way the server spells it (``kdfIterations`` / ``KdfIterations``)."""
    if not isinstance(data, Mapping):
        return None
    return data[name] if name in data else data.get(name[:1].upper() + name[1:])


async def _send(method: str, base: str, path: str, **kwargs: Any) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            return await client.request(method, addresses.join(base, path),
                                        headers={**_HEADERS, **kwargs.pop("headers", {})}, **kwargs)
    except httpx.HTTPError as e:
        raise LoginError(f"Bitwarden did not answer at {base} ({type(e).__name__}).") from e


def _json(r: httpx.Response) -> Dict[str, Any]:
    try:
        data = r.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise LoginError(f"That address did not answer like a Bitwarden server (HTTP {r.status_code}).")
    return data


def _subject(token: str) -> str:
    """The user id a sign-in's token is for (read, not verified: it came straight from the server)."""
    try:
        body = token.split(".")[1]
        return str(json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["sub"])
    except (IndexError, ValueError, KeyError, TypeError) as e:
        raise LoginError("Bitwarden's sign-in answered something unexpected.") from e


# --- Signing in (once) ----------------------------------------------------------------------------

async def sign_in(user: User, given: Mapping[str, Any], stored: Mapping[str, str]) -> Dict[str, Optional[str]]:
    """What is kept of the values typed on the Addons page: the account's API key, which signs Dana in from now
    on, and the vault's own key, in place of the master password and the two-step code, which are forgotten.

    Raises:
        InvalidValue: a value the server refused, naming the field.
    """
    base, email = given.get(URL) or stored.get(URL), given.get(EMAIL) or stored.get(EMAIL)
    password = given.get(PASSWORD)
    if not password:
        raise InvalidValue(PASSWORD, "Type your master password again to change this.")
    base, email = str(base or ""), str(email or "").strip().lower()
    try:
        kdf = _json(await _send("POST", base, "/identity/accounts/prelogin", json={"email": email}))
        master = await asyncio.to_thread(crypto.master_key, password, email, {
            "kind": _get(kdf, "kdf"), "rounds": _get(kdf, "kdfIterations"), "memory": _get(kdf, "kdfMemory"),
            "lanes": _get(kdf, "kdfParallelism")})
        proof = crypto.password_hash(master, password)
        device = str(uuid.uuid4())
        form = {"grant_type": "password", "username": email, "password": proof, "scope": "api offline_access",
                "client_id": "desktop", "deviceIdentifier": device, **_DEVICE}
        if given.get(CODE):
            form.update(twoFactorToken="".join(str(given[CODE]).split()), twoFactorProvider="0")
        r = await _send("POST", base, "/identity/connect/token", data=form,
                        headers={"Auth-Email": base64.urlsafe_b64encode(email.encode()).decode().rstrip("=")})
        answer = _json(r)
        if r.status_code != 200:
            raise _refused(answer, bool(given.get(CODE)))
        key = crypto.Key.of(crypto.decrypt(_get(answer, "key"), crypto.stretch(master)))
        token = str(answer.get("access_token") or "")
        r = await _send("POST", base, "/api/accounts/api-key", json={"masterPasswordHash": proof},
                        headers={"Authorization": f"Bearer {token}"})
        secret = _get(_json(r), "apiKey") if r.status_code == 200 else None
        if not secret:
            raise LoginError(f"Bitwarden did not give Dana an API key (HTTP {r.status_code}).")
        kept = {"client_id": f"user.{_subject(token)}", "client_secret": secret, "device": device,
                "key": base64.b64encode(key.raw).decode()}
    except (LoginError, crypto.CryptoError) as e:
        raise InvalidValue(URL, str(e)) from e
    return {URL: base, EMAIL: email, PASSWORD: json.dumps(kept), CODE: None}


def _refused(answer: Mapping[str, Any], with_code: bool) -> InvalidValue:
    providers = answer.get("TwoFactorProviders2") or answer.get("TwoFactorProviders")
    if providers:
        if "0" in [str(p) for p in providers]:
            return InvalidValue(CODE, "Bitwarden refused that two-step code." if with_code else
                                "This account has two-step login: type the code your authenticator app shows now.")
        return InvalidValue(CODE, "This account's two-step login has no authenticator app; Dana can only use that kind.")
    model = _get(answer, "errorModel")
    said = str(_get(model, "message") or answer.get("error_description") or "")[:200]
    if with_code and any(w in said.lower() for w in ("totp", "two-step", "two factor", "code")):
        return InvalidValue(CODE, "Bitwarden refused that two-step code.")
    return InvalidValue(PASSWORD, said or "Bitwarden refused the email or the master password.")


# --- The vault --------------------------------------------------------------------------------------

def _reconnect(conn: Connection, why: str) -> LoginError:
    store.needs_reconnect(conn.user, ADDON, why)
    return LoginError(f"{why} Connect Bitwarden again on the Addons page.")


def forget(user: User) -> None:
    """Drop what is in memory of the user's vault (their connection changed)."""
    _vaults.pop(user.id, None)


async def _vault(conn: Connection, *, fresh: bool = False) -> _Vault:
    blob = conn.credentials.get(PASSWORD) or ""
    held = _vaults.get(conn.user.id)
    if held and held[0] == blob and not fresh and time.monotonic() - held[1].at < KEEP_SECONDS:
        return held[1]
    try:
        kept = json.loads(blob)
        key = crypto.Key.of(base64.b64decode(kept["key"]))
    except (ValueError, KeyError, TypeError) as e:
        raise _reconnect(conn, "The stored sign-in cannot be read.") from e
    base = str(conn.credentials.get(URL) or "")
    r = await _send("POST", base, "/identity/connect/token", data={
        "grant_type": "client_credentials", "scope": "api", "client_id": kept["client_id"],
        "client_secret": kept["client_secret"], "deviceIdentifier": kept["device"], **_DEVICE})
    if r.status_code in (400, 401, 403):
        raise _reconnect(conn, "Bitwarden refused Dana's API key.")
    token = str(_json(r).get("access_token") or "") if r.status_code == 200 else ""
    if not token:
        raise LoginError(f"Bitwarden did not let Dana in just now (HTTP {r.status_code}).")
    r = await _send("GET", base, "/api/sync", headers={"Authorization": f"Bearer {token}"})
    if r.status_code != 200:
        raise LoginError(f"Bitwarden did not send the vault (HTTP {r.status_code}).")
    data = _json(r)
    profile = _get(data, "profile")
    if _get(profile, "privateKey"):
        try:
            crypto.decrypt(_get(profile, "privateKey"), key)
        except crypto.CryptoError as e:
            raise _reconnect(conn, "The vault's key was changed.") from e
    vault = _Vault(key, _org_keys(profile, key), [], _groups(_get(data, "domains")))
    vault.ciphers = [c for c in _get(data, "ciphers") or [] if isinstance(c, dict)
                     and _get(c, "type") == LOGIN and not _get(c, "deletedDate") and _get(c, "login")]
    _vaults[conn.user.id] = (blob, vault)
    return vault


def _org_keys(profile: Any, key: crypto.Key) -> Dict[str, crypto.Key]:
    out: Dict[str, crypto.Key] = {}
    orgs = _get(profile, "organizations") or []
    if not orgs:
        return out
    private = crypto.decrypt(_get(profile, "privateKey"), key)
    for org in orgs:
        try:
            out[str(_get(org, "id"))] = crypto.Key.of(crypto.decrypt_rsa(_get(org, "key"), private))
        except crypto.CryptoError:
            logger.warning("bitwarden: an organization's key does not open; its logins are left out")
    return out


def _groups(domains: Any) -> List[FrozenSet[str]]:
    """The domains the server counts as one site: the user's own, and the global ones they did not exclude."""
    mine = _get(domains, "equivalentDomains") or []
    shared = [_get(g, "domains") or [] for g in _get(domains, "globalEquivalentDomains") or [] if not _get(g, "excluded")]
    return [frozenset(str(d).lower() for d in group) for group in [*mine, *shared]]


def _key_of(vault: _Vault, cipher: Mapping[str, Any]) -> crypto.Key:
    org = _get(cipher, "organizationId")
    key = vault.orgs.get(str(org)) if org else vault.key
    if key is None:
        raise crypto.CryptoError("That login's organization key is not readable.")
    own = _get(cipher, "key")
    return crypto.Key.of(crypto.decrypt(own, key)) if own else key


def _covers(vault: _Vault, login: Mapping[str, Any], key: crypto.Key, origin: str) -> bool:
    uris = _get(login, "uris") or ([{"uri": _get(login, "uri")}] if _get(login, "uri") else [])
    return any(sites.matches(crypto.text(_get(u, "uri"), key), _get(u, "match"), origin, vault.groups) for u in uris)


async def find(conn: Connection, origin: str) -> List[SiteLogin]:
    """The logins saved for the page at ``origin``, and nothing about any other. The vault is read again when none
    is found (it may just have been saved)."""
    found: List[SiteLogin] = []
    for fresh in (False, True):
        before = _vaults.get(conn.user.id)
        vault = await _vault(conn, fresh=fresh)
        if fresh and before and before[1] is vault:
            break
        for cipher in vault.ciphers:
            try:
                key, login = _key_of(vault, cipher), _get(cipher, "login")
                if not _covers(vault, login, key, origin):
                    continue
                found.append(SiteLogin(str(_get(cipher, "id")), crypto.text(_get(cipher, "name"), key),
                                   crypto.text(_get(login, "username"), key), bool(_get(login, "password")),
                                   bool(_get(login, "totp")), bool(_get(login, "fido2Credentials")),
                                   _get(cipher, "reprompt") == REPROMPT))
            except crypto.CryptoError:
                continue  # one unreadable item never hides the others
        if found:
            break
    return found


async def _open(conn: Connection, login_id: str, origin: str) -> Tuple[Mapping[str, Any], crypto.Key]:
    """The login ``login_id`` and its key, matched against the page again."""
    vault = await _vault(conn)
    cipher = next((c for c in vault.ciphers if str(_get(c, "id")) == login_id), None)
    if cipher is None:
        raise LoginError("That login is not there any more.")
    if _get(cipher, "reprompt") == REPROMPT:
        raise LoginError("That login asks for your master password each time, so Dana does not use it.")
    try:
        key, login = _key_of(vault, cipher), _get(cipher, "login")
        if not _covers(vault, login, key, origin):
            raise LoginError("That login is saved for another site.")
    except crypto.CryptoError as e:
        raise LoginError(str(e)) from e
    return login, key


async def secret(conn: Connection, login_id: str, what: str, origin: str) -> str:
    """``username``, ``password`` or ``code`` of a login for the page at ``origin``: asked only once the user said
    yes to it (docs/bitwarden.md)."""
    login, key = await _open(conn, login_id, origin)
    try:
        value = crypto.text(_get(login, "totp" if what == "code" else what), key)
        if not value:
            raise LoginError(f"That login has no {what}.")
        return crypto.one_time_code(value, time.time()) if what == "code" else value
    except crypto.CryptoError as e:
        raise LoginError(str(e)) from e


def _credential_id(value: str) -> bytes:
    """A passkey's id: Bitwarden keeps its own as a UUID, an imported one as ``b64.<base64url>``."""
    if value.startswith("b64."):
        return _b64url(value[4:])
    return uuid.UUID(value).bytes


def _b64url(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


async def passkey(conn: Connection, login_id: str, origin: str) -> Dict[str, Any]:
    """A login's passkey as the browser takes it (base64 parts)."""
    login, key = await _open(conn, login_id, origin)
    try:
        saved = (_get(login, "fido2Credentials") or [None])[0]
        if saved is None:
            raise LoginError("That login has no passkey.")

        def part(name: str) -> str:
            return crypto.text(_get(saved, name), key)
        if int(part("counter") or 0):
            # Each use must count up in the vault too, or the site refuses the user's own next sign-in.
            raise LoginError("That passkey counts its uses, so only your own Bitwarden may use it.")
        return {"id": base64.b64encode(_credential_id(part("credentialId"))).decode(), "rp_id": part("rpId"),
                "key": base64.b64encode(_b64url(part("keyValue"))).decode(),
                "user_handle": base64.b64encode(_b64url(part("userHandle"))).decode()}
    except (crypto.CryptoError, ValueError) as e:
        raise LoginError("That passkey is kept in a way Dana cannot use.") from e


async def check(conn: Connection) -> Optional[str]:
    """The connection check: reads the vault. None when it works."""
    try:
        await _vault(conn, fresh=True)
        return None
    except LoginError as e:
        return str(e)
