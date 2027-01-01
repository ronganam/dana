"""One user's WAHA (WhatsApp HTTP API), over that user's own connection:
address, API key and session from the connection's credentials, the
session's own identifiers ("me"), the chat-id → name map, media downloads.

Every function takes the user's :class:`~core.addons.Connection`;
nothing is shared between connections, caches included (keyed by
:func:`signature`).
"""
import datetime
import logging
import re
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

import httpx

from core import user_locale
from core.addons import Connection, addresses, store
from addons.whatsapp.config import ADDON, DEFAULT_SESSION

logger = logging.getLogger(__name__)

Signature = Tuple[str, str, str, str]


# ---------------------------------------------------------------------------
# Connection details
# ---------------------------------------------------------------------------

def base_url(conn: Connection) -> str:
    """The WAHA API base (e.g. ``http://waha:3000/api``, no trailing slash).

    The address is asked as the one WAHA's dashboard opens on (``http://waha:3000``),
    while its API lives under ``/api``: an address with no path gets ``/api``
    (without it every call reaches the dashboard and is refused with 401)."""
    url = (conn.credentials.get("url") or "").strip().rstrip("/")
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if parts.scheme and parts.netloc and not parts.path and not parts.query:
        return url + "/api"
    return url


def api_url(conn: Connection, *parts: object) -> str:
    """The URL of an API path on the connection's WAHA: the base URL joined
    with ``parts``, each one path segment, percent-encoded (a chat id or a
    message id can never add a segment, a query or another host;
    docs/access.md, "Security rules").

    Raises:
        ValueError: the stored base URL is not a valid address.
    """
    return addresses.join(base_url(conn), "/" + "/".join(addresses.segment(p) for p in parts))


def api_key(conn: Connection) -> str:
    return conn.credentials.get("api_key") or ""


def session(conn: Connection) -> str:
    return conn.credentials.get("session") or DEFAULT_SESSION


def headers(conn: Connection) -> Dict[str, str]:
    """Request headers for the connection's WAHA (no ``X-Api-Key`` when it has no key)."""
    out = {"Content-Type": "application/json"}
    key = api_key(conn)
    if key:
        out["X-Api-Key"] = key
    return out


def config(conn: Connection) -> Tuple[str, Dict[str, str], str]:
    """``(base url, headers, session)`` of the connection."""
    return base_url(conn), headers(conn), session(conn)


def signature(conn: Connection) -> Signature:
    """What identifies one connection's WAHA session (caches key on it)."""
    return (conn.user.id, base_url(conn), api_key(conn), session(conn))


def normalize_to_international(phone: str) -> str:
    """The number's digits in international form (core/user_locale.py: ``DEFAULT_COUNTRY_CODE``
    replaces a leading 0 when set; unset, the number stays as given)."""
    return user_locale.international_digits(phone)


async def check_number(conn: Connection, phone: str) -> Optional[str]:
    """The chat id WhatsApp has for a phone number (international digits), None when it is not on WhatsApp.

    Raises:
        httpx.HTTPError: WAHA could not be asked, or answered with an error.
    """
    _, hdrs, sess = config(conn)
    async with httpx.AsyncClient() as client:
        r = await client.get(api_url(conn, "contacts", "check-exists"), headers=hdrs,
                             params={"phone": phone, "session": sess}, timeout=20.0)
    r.raise_for_status()
    res = r.json()
    # WAHA answers numberExists/chatId (v2+) or exists/id (v1)
    if not res.get("numberExists", res.get("exists", False)):
        return None
    return str(res.get("chatId") or res.get("id") or f"{phone}@c.us")


async def number_behind(conn: Connection, lid: str) -> str:
    """The digits of the phone number behind a linked id (``…@lid``), "" when WhatsApp does not say."""
    _, hdrs, sess = config(conn)
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(api_url(conn, sess, "lids", lid), headers=hdrs, timeout=10.0)
        r.raise_for_status()
        return str(r.json().get("pn") or "").split("@")[0]
    except Exception as e:
        logger.info(f"No number known for a linked id: {type(e).__name__}")
        return ""


# ---------------------------------------------------------------------------
# The session's own identifiers ("me")
# ---------------------------------------------------------------------------

_me_cache: Dict[Signature, Tuple[str, str]] = {}
# user id -> the HTTP status (401 / 403) of WAHA's last refusal of :func:`fetch_me`.
_refused: Dict[str, int] = {}


def refused_status(conn: Connection) -> Optional[int]:
    """401 / 403 when WAHA refused the connection's last :func:`fetch_me`, else None."""
    return _refused.get(conn.user.id)


async def fetch_me(conn: Connection, client: Optional[httpx.AsyncClient] = None) -> Optional[Dict[str, Any]]:
    """The session's ``me`` object from WAHA (``GET {url}/sessions``, the
    entry whose ``name`` is the connection's session): ``{"id":
    "<number>@c.us", "lid": "...@lid", "pushName": ...}``; None when WAHA
    cannot be reached, answers with an error or the session has no ``me``
    (not logged in)."""
    url, hdrs, sess = config(conn)
    try:
        if client is None:
            async with httpx.AsyncClient() as own:
                r = await own.get(api_url(conn, "sessions"), headers=hdrs, timeout=10.0)
        else:
            r = await client.get(api_url(conn, "sessions"), headers=hdrs, timeout=10.0)
    except Exception as e:
        _refused.pop(conn.user.id, None)
        logger.warning(f"Error fetching WAHA session details for user {conn.user.id}: {e}")
        return None
    if r.status_code in (401, 403):
        _refused[conn.user.id] = r.status_code
        logger.warning(f"WAHA session details for user {conn.user.id} returned {r.status_code}: WAHA refused the "
                       f"API key (or {base_url(conn)} is not WAHA's API)")
        return None
    _refused.pop(conn.user.id, None)
    if r.status_code != 200:
        logger.warning(f"WAHA session details for user {conn.user.id} returned {r.status_code}")
        return None
    try:
        for s in r.json():
            if s.get("name") == sess:
                me = s.get("me") or None
                return me if isinstance(me, dict) else None
    except Exception as e:
        logger.warning(f"Unexpected WAHA sessions payload for user {conn.user.id}: {e}")
    return None


async def get_my_identifiers(conn: Connection, client: httpx.AsyncClient) -> Tuple[Optional[str], Optional[str]]:
    """``(jid, lid)`` of the connection's own WhatsApp account (kept once both are known)."""
    key = signature(conn)
    if key in _me_cache:
        return _me_cache[key]
    me = await fetch_me(conn, client) or {}
    jid, lid = me.get("id"), me.get("lid")
    if jid and lid:
        _me_cache[key] = (jid, lid)
    return jid, lid


# ---------------------------------------------------------------------------
# The connected account's own chat id
# ---------------------------------------------------------------------------
#
# A plain fact about the connection (the watches' identity context lists it
# among the user's own addresses); no tool treats it specially. Its id is the
# account the connection holds (accounts.py learns and claims it), else the
# session's ``me.id`` asked from WAHA, kept per connection for OWN_TTL_SECONDS.

OWN_TTL_SECONDS = 3600.0
_own_cache: Dict[Signature, Tuple[float, str]] = {}


def own_jid(account: Any) -> Optional[str]:
    """``<number>@c.us`` of an account as WAHA reports it (a ``:device``
    suffix or another domain dropped); None when it has no number."""
    local = str(account or "").strip().split("@", 1)[0].split(":", 1)[0]
    return f"{local}@c.us" if re.fullmatch(r"\d{5,20}", local) else None


async def own_chat_id(conn: Connection) -> Optional[str]:
    """The chat id of the connected account itself (``<number>@c.us``):
    the connection's claimed account, else the session's ``me.id`` from WAHA
    (cached per connection for :data:`OWN_TTL_SECONDS`; a failure is not
    cached). None when WAHA does not say (down, not logged in) or another
    user's connection holds the account."""
    if conn.account_conflict:
        return None
    own = own_jid(conn.account)
    if own:
        return own
    key = signature(conn)
    hit = _own_cache.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < OWN_TTL_SECONDS:
        return hit[1]
    own = own_jid((await fetch_me(conn) or {}).get("id"))
    if own:
        _own_cache[key] = (now, own)
    return own


# ---------------------------------------------------------------------------
# Chat id -> name map
# ---------------------------------------------------------------------------

NAME_MAP_TTL_SECONDS = 300
# After a failed read: what is known stands in for this long, so a burst of messages does not ask a WAHA that is down each time.
NAME_MAP_RETRY_SECONDS = 15
_name_maps: Dict[Signature, Tuple[datetime.datetime, Dict[str, str]]] = {}


def push_name_of(chat: Dict[str, Any]) -> Optional[str]:
    """The name the sender of a chat's last message chose (a push name, a business's verified name); None when
    the user sent it: that name is theirs, not the chat's."""
    last = chat.get("lastMessage") or {}
    data = last.get("_data") or {}
    if last.get("fromMe") or (data.get("key") or {}).get("fromMe"):
        return None
    return (data.get("pushName") or "").lstrip("~").strip() or data.get("verifiedBizName") or None


async def get_chat_id_to_name_map(conn: Connection) -> Dict[str, str]:
    """Retrieves all contacts and active chats to build a mapping from IDs/LIDs to friendly names.
    Results are cached per connection for 5 minutes to reduce WAHA API calls; when WAHA did not answer
    both requests, what was known stays and is asked again after :data:`NAME_MAP_RETRY_SECONDS`.
    """
    key = signature(conn)
    now = datetime.datetime.now()
    hit = _name_maps.get(key)
    if hit is not None and (now - hit[0]).total_seconds() < NAME_MAP_TTL_SECONDS:
        return hit[1]

    mapping: Dict[str, str] = {}
    nameless: Dict[str, str] = {}  # chats nobody named: shown by their id
    answered = 0
    url, hdrs, sess = config(conn)

    # 1. Fetch contacts
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(api_url(conn, "contacts", "all"), headers=hdrs, params={"session": sess}, timeout=10.0)
            if r.status_code == 200:
                contacts = r.json()
                for c in contacts:
                    c_id = c.get("id")
                    c_name = c.get("name")
                    if c_id and c_name:
                        mapping[c_id] = c_name
                        c_id_clean = c_id.split("@")[0]
                        mapping[c_id_clean] = c_name
                answered += 1
    except Exception as e:
        logger.warning(f"Error building contact name mapping: {e}")

    # 2. Fetch chats overview
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(api_url(conn, sess, "chats", "overview"), headers=hdrs, params={"limit": 100}, timeout=10.0)
            if r.status_code == 200:
                chats = r.json()
                for chat in chats:
                    chat_id = chat.get("id") or ""
                    chat_name = chat.get("name")
                    group = chat_id.endswith("@g.us")
                    push_name = push_name_of(chat)
                    if push_name:
                        # The sender's own ids; the chat's are the sender's only when it is one person. A name known stays.
                        sent_by = ((chat.get("lastMessage") or {}).get("_data") or {}).get("key") or {}
                        for field in ("participant", "participantAlt") + (() if group else ("remoteJid", "remoteJidAlt")):
                            if sent_by.get(field):
                                mapping.setdefault(sent_by[field], push_name)
                    if chat_id and chat_name:
                        mapping[chat_id] = mapping[chat_id.split("@")[0]] = chat_name
                    elif chat_id and push_name and not group:
                        mapping.setdefault(chat_id, push_name)
                        mapping.setdefault(chat_id.split("@")[0], push_name)
                    elif chat_id:
                        nameless[chat_id] = nameless[chat_id.split("@")[0]] = chat_id
                answered += 1
    except Exception as e:
        logger.warning(f"Error building chat name mapping from overview: {e}")

    read_at = datetime.datetime.now()
    if answered < 2:
        mapping = {**(hit[1] if hit is not None else {}), **mapping}
        read_at -= datetime.timedelta(seconds=NAME_MAP_TTL_SECONDS - NAME_MAP_RETRY_SECONDS)
    mapping = {**nameless, **mapping}
    _name_maps[key] = (read_at, mapping)
    return mapping


def cached_name(conn: Connection, chat_id: str) -> Optional[str]:
    """The chat's name from the last name map read for this connection (no network: an approval card
    is made without it), or None."""
    hit = _name_maps.get(signature(conn))
    return hit[1].get(chat_id) if hit is not None else None


def get_message_sender_name(msg: dict, chat_id_to_name: dict) -> str:
    """Helper to cleanly resolve message senders using pushName or contact map."""
    if msg.get("fromMe"):
        return "Me"

    _d = msg.get("_data") or {}
    push_name = _d.get("pushName")
    if push_name:
        return push_name.lstrip("~").strip()

    biz_name = _d.get("verifiedBizName")
    if biz_name:
        return biz_name.strip()

    part_id = msg.get("participant")
    if part_id and part_id in chat_id_to_name:
        return chat_id_to_name[part_id]

    part_alt = (_d.get("key") or {}).get("participantAlt")
    if part_alt and part_alt in chat_id_to_name:
        return chat_id_to_name[part_alt]

    from_id = msg.get("from")
    if from_id and from_id in chat_id_to_name:
        return chat_id_to_name[from_id]

    if from_id:
        return from_id.split("@")[0]

    return "Them"


# ---------------------------------------------------------------------------
# Media
# ---------------------------------------------------------------------------

def media_url_on_connection(conn: Connection, media_url: str) -> Optional[str]:
    """Where to fetch a media URL from a WAHA event: always the connection's
    own WAHA (its scheme, host and port) with only the path and query taken
    from ``media_url`` — WAHA reports files under its own public address,
    which the server may not reach, and an event's URL must never send the
    API key anywhere else (docs/access.md, "Security rules"). None when
    ``media_url`` is not an http(s) URL or an absolute path, or the
    connection's address is not valid."""
    try:
        own = urlsplit(addresses.normalize(base_url(conn)))
        parts = urlsplit(str(media_url or "").strip())
    except ValueError:
        return None
    if parts.scheme not in ("", "http", "https") or not parts.path.startswith("/"):
        return None
    try:
        path = addresses.join(urlunsplit((own.scheme, own.netloc, "", "", "")), parts.path)
    except ValueError:
        return None
    return path + (f"?{parts.query}" if parts.query else "")


async def download_media_bytes(conn: Connection, media_url: str) -> Optional[bytes]:
    """Download an event's media from the connection's own WAHA, with its API
    key (:func:`media_url_on_connection`); None when it cannot be fetched or
    the URL is refused."""
    _, hdrs, _ = config(conn)
    target = media_url_on_connection(conn, media_url)
    if target is None:
        logger.warning(f"WAHA media URL refused for user {conn.user.id} (not a path on their WAHA)")
        return None
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(target, headers=hdrs, timeout=20.0)
            if r.status_code == 200:
                return r.content
            logger.error(f"Failed to download media from {target}: status {r.status_code} - {r.text[:200]}")
    except Exception as e:
        logger.error(f"Exception downloading media from {target}: {e}")
    return None


# ---------------------------------------------------------------------------
# The session's state, and reconnecting (docs/whatsapp.md)
# ---------------------------------------------------------------------------

# WAHA session states that only the user can fix: the WhatsApp account signed this session out (a new QR
# code to scan) or WAHA gave up on it.
LOGGED_OUT = {"SCAN_QR_CODE": "WhatsApp signed this session out: scan its QR code again in WAHA",
              "FAILED": "The WhatsApp session failed in WAHA: restart it and scan its QR code again"}


def session_status(conn: Connection, status: str) -> None:
    """What WAHA reports about the connection's session (the ``session.status``
    event, the connection check): signed out or failed marks the connection for
    reconnecting; working clears that."""
    status = (status or "").strip().upper()
    if status in LOGGED_OUT:
        store.needs_reconnect(conn.user, ADDON, f"{LOGGED_OUT[status]}.")
    elif status == "WORKING":
        store.reconnected(conn.user, ADDON)


# ---------------------------------------------------------------------------
# Connection check (Addon(check=): POST /api/addons/whatsapp/test)
# ---------------------------------------------------------------------------

async def check(conn: Connection) -> Optional[str]:
    """One cheap request (``GET {url}/sessions``): None when WAHA answers with
    the key and the connection's session is there and working, else a short
    reason (never the key)."""
    url, hdrs, sess = config(conn)
    if not url:
        return "No WAHA address is set."
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(api_url(conn, "sessions"), headers=hdrs, timeout=10.0)
    except Exception as e:
        return f"Could not reach WAHA at {url} ({type(e).__name__})."
    if r.status_code in (401, 403):
        store.needs_reconnect(conn.user, ADDON, f"WAHA refused the API key (HTTP {r.status_code}).")
        return f"WAHA refused the API key (HTTP {r.status_code})."
    if r.status_code != 200:
        return f"WAHA answered HTTP {r.status_code}."
    try:
        found = next((s for s in r.json() if isinstance(s, dict) and s.get("name") == sess), None)
    except ValueError:
        return "WAHA's answer was not JSON."
    if found is None:
        return f"WAHA has no session named {sess!r}."
    status = str(found.get("status") or "")
    session_status(conn, status)
    if status and status != "WORKING":
        return f"The WAHA session {sess!r} is {status}, not WORKING."
    return None
