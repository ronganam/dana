"""Web Push: Dana's messages on a browser (an iPhone's home-screen web app,
a desktop browser), for whoever has no phone app or chooses it
(docs/access.md, "Delivery channels").

**Keys.** The server's VAPID key pair (RFC 8292) is made once and stored in
``server_settings`` (``webpush_vapid``: the private key encrypted with the
credentials key like an addon's credentials, the public key as the browser
wants it, base64url of the uncompressed point). :func:`public_key` is what
``PushManager.subscribe`` takes as ``applicationServerKey``.

**Subscriptions** (``webpush_subscriptions``): one per browser that turned it
on (:func:`subscribe`, :func:`unsubscribe`); the push service's endpoint must
be https (http only with ``DANA_INSECURE_DEV=1``) without a user name or
password, and the browser's ``p256dh`` / ``auth`` keys must be a P-256 point
and 16 bytes. An endpoint is held by one browser: subscribing it again (as
anyone) replaces its row. It names the token the browser signed in with, so
removing that device or revoking its token removes the subscription. A push
service answering 404 / 410 drops it.

**Sending** (:func:`send`): each message is encrypted for each of the user's
subscriptions (RFC 8291, ``aes128gcm``: :func:`encrypt`) and POSTed with a
VAPID ``Authorization`` (an ES256 JWT, :func:`vapid_jwt`) through aiohttp,
with ``TTL``, ``Urgency`` and a ``Topic`` (a newer push of the same topic
replaces one not yet delivered). Everything is done with ``cryptography``.

**What it shows** (:func:`render`): the service worker (static/sw.js) gets
``{title, body, tag, url, kind, actions, data}``. Only kinds a person reads
are rendered (``notify``, ``reminder``, ``briefing``,
``context_card``, ``dana_reply``); the others (``live``, ``shopping``, …) are
for the phone app alone. A ``dana_reply`` approval carries Approve / Deny
(the worker posts them with the push's action token: core/followup_api.py)
only when the push offers it and the notification shows its whole card
(``approval_text.approve_outside``, the phone's rule: never a connected app's
request, which is approved on its card); otherwise Deny and Open (a click, which
opens the card whole).
"""

import asyncio
import base64
import datetime
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import struct
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import aiohttp
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core import approval_text, public_url, same_origin, server_settings
from core.addons import crypto
from core.db import connection
from core.users import INSECURE_DEV_ENV, User

logger = logging.getLogger(__name__)

SETTING = "webpush_vapid"
RECORD_SIZE = 4096
MAX_ENDPOINT = 2048
MAX_PAYLOAD = 3000
JWT_HOURS = 12
TIMEOUT = aiohttp.ClientTimeout(total=10, sock_connect=5)
# How long a push service keeps a message for a browser that is offline, per kind.
TTL = {"dana_reply": 12 * 3600, "reminder": 12 * 3600, "notify": 24 * 3600, "briefing": 14 * 3600,
       "context_card": 20 * 60}
URGENT = ("dana_reply", "reminder")
RENDERED = tuple(TTL)


class Refused(ValueError):
    """A subscription the server will not store (why, never the endpoint itself)."""


def b64u(data: bytes) -> str:
    """base64url without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    """Bytes of base64url text (padding optional)."""
    s = str(text or "").strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# --- Keys ----------------------------------------------------------------------

_keys: Optional[Tuple[ec.EllipticCurvePrivateKey, str]] = None


def _vapid() -> Tuple[ec.EllipticCurvePrivateKey, str]:
    """The server's VAPID private key and its public key (base64url), made and stored on first use."""
    global _keys
    if _keys is not None:
        return _keys
    stored = server_settings.get(SETTING)
    if isinstance(stored, dict) and stored.get("private"):
        pem = crypto.decrypt(stored["private"])["pem"].encode()
        key = serialization.load_pem_private_key(pem, password=None)
        assert isinstance(key, ec.EllipticCurvePrivateKey)
    else:
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        server_settings.put(SETTING, {"private": crypto.encrypt({"pem": pem}), "public": b64u(_point(key.public_key()))})
        logger.info("Web push: made the server's VAPID key")
    _keys = (key, b64u(_point(key.public_key())))
    return _keys


def forget_keys() -> None:
    """Drop the cached key (tests; a restored database)."""
    global _keys
    _keys = None


def public_key() -> str:
    """The server's VAPID public key, base64url (``applicationServerKey``)."""
    return _vapid()[1]


# --- RFC 8291 / RFC 8292 -------------------------------------------------------

def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def encrypt(plaintext: bytes, p256dh: str, auth: str, *, salt: Optional[bytes] = None,
            sender_key: Optional[ec.EllipticCurvePrivateKey] = None, record_size: int = RECORD_SIZE) -> bytes:
    """``plaintext`` encrypted for a browser (RFC 8291, ``aes128gcm``, one record): the body to POST.
    ``salt`` and ``sender_key`` are random unless given (the RFC's test vector gives them)."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    receiver = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    sender = sender_key or ec.generate_private_key(ec.SECP256R1())
    as_public = _point(sender.public_key())
    salt = salt if salt is not None else secrets.token_bytes(16)
    shared = sender.exchange(ec.ECDH(), receiver)
    prk_key = _hmac(auth_secret, shared)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    if len(plaintext) + 1 + 16 > record_size:
        raise ValueError("the message is too long for one record")
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + struct.pack("!IB", record_size, len(as_public)) + as_public
    return header + ciphertext


def decrypt(body: bytes, receiver: ec.EllipticCurvePrivateKey, auth: str) -> bytes:
    """The plaintext of an ``aes128gcm`` body made by :func:`encrypt` for ``receiver`` (tests)."""
    salt, (rs, idlen) = body[:16], struct.unpack("!IB", body[16:21])
    as_public = body[21:21 + idlen]
    ua_public = _point(receiver.public_key())
    shared = receiver.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    prk_key = _hmac(unb64u(auth), shared)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    record = AESGCM(cek).decrypt(nonce, body[21 + idlen:], None)
    return record.rstrip(b"\x00")[:-1]


def vapid_jwt(audience: str, subject: str, key: Optional[ec.EllipticCurvePrivateKey] = None,
              now: Optional[float] = None) -> str:
    """The VAPID JWT (ES256, RFC 8292) for a push service at ``audience`` (its origin)."""
    key = key or _vapid()[0]
    header = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = {"aud": audience, "exp": int((now or time.time()) + JWT_HOURS * 3600), "sub": subject}
    body = b64u(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{body}".encode()
    r, s = decode_dss_signature(key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
    return f"{header}.{body}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def subject_for(origin: str) -> str:
    """The VAPID ``sub``: the server's https address (``PUBLIC_URL``, else the page the browser subscribed
    from), else a mailto address (push services refuse anything else)."""
    for base in (public_url.configured(), origin):
        if base.startswith("https://"):
            return base
    return "mailto:dana@localhost.localdomain"


# --- Subscriptions -------------------------------------------------------------

def _insecure_dev() -> bool:
    return os.getenv(INSECURE_DEV_ENV, "").strip() == "1"


_INTERNAL_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".arpa", ".localdomain")
_NUMERIC_LABEL = re.compile(r"^(0x[0-9a-f]+|[0-9]+)$")


def _check_public_host(host: str) -> None:
    """Refuse private, loopback, link-local, non-canonical IP, or internal hostnames (by the name alone)."""
    h = host.lower().rstrip(".")
    if not h or "." not in h or h == "localhost" or h.endswith(_INTERNAL_SUFFIXES):
        raise Refused("The endpoint must be a public https host.")
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        if all(_NUMERIC_LABEL.match(p) for p in h.split(".")):
            raise Refused("The endpoint must be a public https host.")
    else:
        if not ip.is_global:
            raise Refused("The endpoint must be a public https host.")


def _check_resolves_public(endpoint: str) -> None:
    """Refuse a host whose address is the server's own network's (one that does not resolve now is checked again
    at each push). Waits for the lookup: never on the event loop."""
    parts = urlsplit(endpoint)
    try:
        infos = socket.getaddrinfo(parts.hostname or "", parts.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        return
    if any(not ipaddress.ip_address(info[4][0]).is_global for info in infos):
        raise Refused("The endpoint resolves to a non-public address.")


def check_endpoint(endpoint: Any) -> str:
    """The endpoint cleaned, if it may be one (https, a public host's name, no credentials, not too long); where the
    name leads is looked up apart.

    Raises:
        Refused: why.
    """
    endpoint = str(endpoint or "").strip()
    if not endpoint or len(endpoint) > MAX_ENDPOINT or any(c.isspace() for c in endpoint):
        raise Refused("The endpoint is missing or not a URL.")
    try:
        parts = urlsplit(endpoint)
        parts.port
    except ValueError:
        raise Refused("The endpoint is not a valid URL.") from None
    if parts.scheme != "https" and not (parts.scheme == "http" and _insecure_dev()):
        raise Refused("The endpoint must be an https URL.")
    if not parts.hostname or parts.username is not None or parts.password is not None:
        raise Refused("The endpoint has no host, or carries a user name or password.")
    if not _insecure_dev():
        _check_public_host(parts.hostname)
    return endpoint


def _check_keys(p256dh: Any, auth: Any) -> Tuple[str, str]:
    try:
        point, secret = unb64u(p256dh), unb64u(auth)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except (ValueError, TypeError):
        raise Refused("The subscription's keys are not valid.") from None
    if len(point) != 65 or len(secret) != 16:
        raise Refused("The subscription's keys are not valid.")
    return b64u(point), b64u(secret)


def subscribe(user: User, subscription: Any, origin: str = "", browser: str = "",
              token_id: Optional[str] = None) -> Dict[str, Any]:
    """Store ``subscription`` (``PushSubscription.toJSON()``: ``{endpoint, keys: {p256dh, auth}}``) for ``user``,
    until the stored token ``token_id`` the browser signed in with is gone (None: it used no stored token).
    Looks the endpoint's host up: call it in a thread.

    Raises:
        Refused: an endpoint or keys the server will not use.
    """
    if not isinstance(subscription, dict) or not isinstance(subscription.get("keys"), dict):
        raise Refused("Send the browser's subscription: {endpoint, keys: {p256dh, auth}}.")
    endpoint = check_endpoint(subscription.get("endpoint"))
    if not _insecure_dev():
        _check_resolves_public(endpoint)
    p256dh, auth = _check_keys(subscription["keys"].get("p256dh"), subscription["keys"].get("auth"))
    with connection() as conn:
        # A browser sends its subscription on every load: the same row, so its id and dates stay.
        kept = conn.execute("UPDATE webpush_subscriptions SET p256dh = ?, auth = ?, origin = ?, browser = ?, token_id = ? "
                            "WHERE endpoint = ? AND user_id = ? RETURNING id",
                            (p256dh, auth, origin[:200], browser[:80], token_id, endpoint, user.id)).fetchone()
        sub_id = kept["id"] if kept else uuid.uuid4().hex[:16]
        if kept is None:
            # scoped: one row per endpoint, whoever's: only the browser holding it can subscribe it
            conn.execute("DELETE FROM webpush_subscriptions WHERE endpoint = ?", (endpoint,))
            conn.execute("INSERT INTO webpush_subscriptions (id, user_id, endpoint, p256dh, auth, origin, browser, "
                         "created_at, token_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (sub_id, user.id, endpoint, p256dh, auth, origin[:200], browser[:80], _utc(), token_id))
        conn.commit()
    logger.info(f"Web push: user {user.id} subscribed a browser ({browser or '?'}, via {urlsplit(endpoint).hostname})")
    return {"id": sub_id, "browser": browser[:80]}


def unsubscribe(user: User, endpoint: str = "", sub_id: str = "") -> bool:
    """Remove ``user``'s subscription by its endpoint or id. False: none of theirs."""
    with connection() as conn:
        cur = conn.execute("DELETE FROM webpush_subscriptions WHERE user_id = ? AND (endpoint = ? OR id = ?)",
                           (user.id, endpoint or "\x00", sub_id or "\x00"))
        conn.commit()
    return cur.rowcount > 0


def subscriptions(user: User) -> List[Dict[str, Any]]:
    """``user``'s browsers (never an endpoint or a key): id, browser, created_at, last_ok_at, last_error."""
    with connection() as conn:
        rows = conn.execute("SELECT id, browser, created_at, last_ok_at, last_error FROM webpush_subscriptions "
                            "WHERE user_id = ? ORDER BY created_at DESC", (user.id,)).fetchall()
    return [dict(r) for r in rows]


def has_subscription(user: User) -> bool:
    """Whether ``user`` has a browser to push to."""
    with connection() as conn:
        return conn.execute("SELECT 1 FROM webpush_subscriptions WHERE user_id = ? LIMIT 1",
                            (user.id,)).fetchone() is not None


def subscribed(user: User, endpoint: str) -> bool:
    """Whether this ``endpoint`` (the browser asking) is one of ``user``'s subscriptions."""
    with connection() as conn:
        return conn.execute("SELECT 1 FROM webpush_subscriptions WHERE user_id = ? AND endpoint = ?",
                            (user.id, endpoint)).fetchone() is not None


# --- What a browser shows ------------------------------------------------------

def _clip(value: Any, n: int) -> str:
    s = " ".join(str(value or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def dana_path(value: Any) -> Optional[str]:
    """``value`` when it is a safe path inside Dana (``/jobs/12``; ``same_origin.local_path``, the one rule, at most
    300 characters, and no ``:`` before its query); else None."""
    s = same_origin.local_path(value, 300)
    if s is None or ":" in s.split("?", 1)[0]:
        return None
    return s


def render(kind: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What the service worker shows for a message of ``kind`` (None: not for browsers)."""
    d = data or {}
    if kind == "notify":
        title, body, tag = d.get("title") or "Dana", d.get("text") or "", d.get("tag") or ""
        # A message that names a Dana path opens it (a job's nudge).
        url = dana_path(d.get("open")) or "/"
    elif kind == "reminder":
        several = [r for r in d.get("reminders") or [] if isinstance(r, dict)]
        tag, url = f"reminder-{d.get('task_id') or ''}", "/"
        if len(several) > 1:
            title, body = f"{len(several)} reminders", " · ".join(str(r.get("task_title") or "") for r in several)
        else:
            title, body = "Reminder", d.get("task_title") or ""
    elif kind == "briefing":
        title, body, tag, url = d.get("headline") or "Your briefing", "\n".join((d.get("points") or [])[:6]), \
            "briefing", "/#briefing"
    elif kind == "context_card":
        title = d.get("event_title") or "Coming up"
        body = f"Starts in {d['minutes']} min" if d.get("minutes") is not None else ""
        tag, url = f"card-{d.get('starts_at') or ''}", "/"
    elif kind == "dana_reply":
        title, body = d.get("title") or "Dana", d.get("text") or ""
        sid = str(d.get("session_id") or "main")
        opens = str(d.get("open") or "")
        # A job's push opens the job (an addon's session says where: core/followup.py), a connected app's
        # held call Now ("/", where it waits); a chat's opens the chat.
        tag, url = f"dana-{sid}", (opens if opens == "/" or (opens.startswith("/jobs/") and "//" not in opens)
                                   else "/#chat")
    else:
        return None
    if not str(title).strip() and not str(body).strip():
        return None
    out: Dict[str, Any] = {"kind": kind, "title": _clip(title, 120), "body": _clip(body, 400), "tag": tag[:64],
                           "url": url, "actions": [], "data": {}}
    say = d.get("say")
    if isinstance(say, dict) and say.get("id"):
        # A browser shows at most two buttons: the first answer and the last (docs/speak.md).
        offered = [a for a in say.get("answers") or [] if isinstance(a, dict) and a.get("answer") and a.get("label")]
        out["data"] = {"say": {"id": say["id"]}}
        out["actions"] = [{"action": f"say:{a['answer']}", "title": a["label"]}
                          for a in (offered[:1] + offered[1:][-1:])]
    if kind == "dana_reply":
        out["data"] = {k: d[k] for k in ("session_id", "run_id", "call_id", "action_token", "kind") if d.get(k)}
        if d.get("kind") == "approval" and d.get("action_token"):
            # Approve only when the push offers it (never for a connected app's request: core/followup.py) and
            # the notification shows the whole card (approval_text.approve_outside, the phone's rule);
            # otherwise Deny, and Open (a click) lands where the card opens whole.
            out["actions"] = ([{"action": "approve", "title": "Approve"}, {"action": "deny", "title": "Deny"}]
                              if "approve" in (d.get("actions") or []) and approval_text.approve_outside(d.get("card"))
                              else
                              [{"action": "deny", "title": "Deny"}, {"action": "open", "title": "Open"}])
    return out


# --- Sending -------------------------------------------------------------------

def _topic(tag: str) -> str:
    return b64u(hashlib.sha256(tag.encode()).digest())[:32] if tag else ""


def _mark(sub_id: str, error: Optional[str]) -> None:
    with connection() as conn:
        if error is None:
            # scoped: the subscription row the push just went to (its id is unique)
            conn.execute("UPDATE webpush_subscriptions SET last_ok_at = ?, last_error = NULL WHERE id = ?",
                         (_utc(), sub_id))
        else:
            # scoped: as above
            conn.execute("UPDATE webpush_subscriptions SET last_error = ? WHERE id = ?", (error[:200], sub_id))
        conn.commit()


def _drop(sub_id: str) -> None:
    with connection() as conn:
        # scoped: the push service said this subscription is gone
        conn.execute("DELETE FROM webpush_subscriptions WHERE id = ?", (sub_id,))
        conn.commit()


async def _post(session: aiohttp.ClientSession, sub: Dict[str, Any], body: bytes, ttl: int, urgency: str,
                topic: str) -> bool:
    endpoint = sub["endpoint"]
    host = urlsplit(endpoint).hostname or "?"
    try:
        check_endpoint(endpoint)
    except Refused as e:
        logger.warning(f"Web push: endpoint on {host} refused: {e}")
        return False
    parts = urlsplit(endpoint)
    if not _insecure_dev():
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                parts.hostname or "", parts.port or 443, type=socket.SOCK_STREAM)
            if not infos or any(not ipaddress.ip_address(info[4][0]).is_global for info in infos):
                logger.warning(f"Web push: endpoint on {host} resolved to a non-public address")
                return False
        except OSError:
            logger.warning(f"Web push: endpoint on {host} failed DNS lookup")
            return False
    jwt = vapid_jwt(f"{parts.scheme}://{parts.netloc}", subject_for(sub.get("origin") or ""))
    headers = {"Authorization": f"vapid t={jwt}, k={public_key()}", "Content-Encoding": "aes128gcm",
               "Content-Type": "application/octet-stream", "TTL": str(ttl), "Urgency": urgency}
    if topic:
        headers["Topic"] = topic
    try:
        async with session.post(endpoint, data=body, headers=headers, allow_redirects=False) as r:
            status = r.status
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        _mark(sub["id"], type(e).__name__)
        logger.warning(f"Web push: request to {host} failed ({type(e).__name__})")
        return False
    if status < 300:
        _mark(sub["id"], None)
        return True
    if status in (404, 410):
        logger.info(f"Web push: subscription on {host} is gone ({status}), removing it")
        _drop(sub["id"])
        return False
    _mark(sub["id"], f"HTTP {status}")
    logger.error(f"Web push: {status} from {host}")
    return False


async def send(user: User, kind: str, data: Dict[str, Any]) -> bool:
    """Show a message of ``kind`` on ``user``'s browsers. True when a push service accepted it for one."""
    shown = render(kind, data)
    if shown is None:
        return False
    with connection() as conn:
        subs = [dict(r) for r in conn.execute("SELECT id, endpoint, p256dh, auth, origin FROM webpush_subscriptions "
                                              "WHERE user_id = ?", (user.id,)).fetchall()]
    if not subs:
        return False
    plaintext = json.dumps(shown, ensure_ascii=False, separators=(",", ":")).encode()
    if len(plaintext) > MAX_PAYLOAD:
        shown["body"] = shown["body"][:200]
        plaintext = json.dumps(shown, ensure_ascii=False, separators=(",", ":")).encode()[:MAX_PAYLOAD]
    ttl, urgency, topic = TTL.get(kind, 3600), "high" if kind in URGENT else "normal", _topic(shown["tag"])
    async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
        results = await asyncio.gather(*(_post(session, s, encrypt(plaintext, s["p256dh"], s["auth"]), ttl, urgency,
                                               topic) for s in subs))
    logger.info(f"Web push: {kind} → {sum(results)}/{len(subs)} browser(s) of user {user.id}")
    return any(results)
