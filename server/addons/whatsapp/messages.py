"""One WhatsApp message as a line of a tool result, shared by
``read_chat_messages`` and ``get_latest_messages``.

Every line ends with the message's id (`id: …`), the handle the model passes
to ``forward_whatsapp_message``, ``edit_whatsapp_message``,
``delete_whatsapp_message`` and ``send_whatsapp_message(reply_to=)``. A
message with media says what it is (voice note transcribed, any other file by
name and type: ``read_whatsapp_file`` reads it) and keeps its caption.

Only voice notes are downloaded by WAHA (:func:`message_query`): any other file
is listed by the name and type WAHA reports without downloading it, so reading
a chat with photos, PDFs or videos stays cheap.

:func:`history` reads a chat in pages (WAHA's ``limit`` / ``offset``, newest
first) within a time range (``filter.timestamp.gte`` / ``lte``, applied again
here for an engine that ignores them) and, for a text search WAHA does not
offer, filters the pages here."""

import datetime
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Collection, Dict, List, Optional, Tuple

import httpx

from core import clock, llm
from core.addons import Connection, MaybeSent, shown_to_app
from addons.whatsapp import client as waha, event_types

logger = logging.getLogger(__name__)

# The media WAHA downloads when listing messages (prefixes of the mimetype);
# every other file keeps its name and type, without a URL.
DOWNLOADED_MEDIA = ("audio/",)
# Voice notes transcribed lately ((user id, message id) → (transcript, when it was sent, Unix time)):
# reading a chat again does not transcribe them again.
_transcripts: "OrderedDict[Tuple[str, str], Tuple[str, float]]" = OrderedDict()


def remember_transcript(conn: Connection, message_id: str, transcript: str, at: float = 0.0) -> None:
    """Keep a voice note's transcript (``at``: when it was sent; 0 = just now), so reading the chat does not
    transcribe it again."""
    if not message_id or not transcript:
        return
    _transcripts[(conn.user.id if conn.user else "", message_id)] = (transcript, at or time.time())
    while len(_transcripts) > 256:
        _transcripts.popitem(last=False)


def _said(conn: Connection, message_id: str) -> str:
    """The transcript kept of a voice note ("" when none is)."""
    return _transcripts.get((conn.user.id if conn.user else "", message_id), ("", 0.0))[0]


def own_transcripts(user_id: str) -> List[Tuple[str, str, float]]:
    """(chat id, transcript, when it was sent) of the voice notes ``user_id`` recorded themselves and Dana
    transcribed lately (memory only: since the server started)."""
    out = []
    for (uid, message_id), (said, at) in list(_transcripts.items()):
        parts = message_id.split("_")  # "true_<chat>_<id>[_<participant>]"
        if uid == user_id and len(parts) >= 3 and parts[0] == "true":
            out.append((parts[1], said, at))
    return out


def message_query(limit: int) -> Dict[str, Any]:
    """Query parameters for WAHA's chat messages endpoint."""
    return {"limit": limit, "downloadMedia": "true", "downloadMediaMimetypes": list(DOWNLOADED_MEDIA)}


PAGE = 100          # messages asked of WAHA per request
MAX_SCAN = 2000     # messages a text search looks through at most


def parse_moment(text: Optional[str]) -> Optional[float]:
    """'YYYY-MM-DD' (its start) or 'YYYY-MM-DD HH:MM[:SS]' in the user's zone as a Unix time; None for ''.

    Raises:
        ValueError: it is neither.
    """
    text = (text or "").strip().replace("T", " ")
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(text, fmt).replace(tzinfo=clock.get_timezone()).timestamp()
        except ValueError:
            continue
    raise ValueError(f"'{text}' is not a date ('YYYY-MM-DD' or 'YYYY-MM-DD HH:MM').")


def _id_of(msg: Dict[str, Any]) -> str:
    mid = msg.get("id")
    if isinstance(mid, dict):  # some engines nest it
        mid = mid.get("_serialized") or mid.get("id")
    return str(mid or "")


def _ts(msg: Dict[str, Any]) -> float:
    try:
        return float(msg.get("timestamp") or 0)
    except (TypeError, ValueError):
        return 0.0


def matches(conn: Connection, msg: Dict[str, Any], query: str) -> bool:
    """Whether ``msg``'s text, caption, file name or known voice-note transcript contains ``query`` (any case)."""
    media = msg.get("media") or {}
    said = _said(conn, _id_of(msg))
    text = " ".join(str(x or "") for x in (msg.get("body"), media.get("filename"), said))
    return query.casefold() in text.casefold()


@dataclass
class History:
    """Messages read from a chat (oldest first) and whether older ones remain unread."""
    messages: List[Dict[str, Any]]
    more: bool
    scanned: int


async def history(conn: Connection, chat_id: str, *, limit: int, after: Optional[float] = None,
                  before: Optional[float] = None, query: str = "", media: bool = True) -> History:
    """Up to ``limit`` messages of ``chat_id`` (a WhatsApp id) at or after ``after`` and before
    ``before`` (Unix times), the newest of them, matching ``query`` when given (looking through at
    most :data:`MAX_SCAN` messages). A search downloads nothing, nor does ``media=False``.

    Raises:
        httpx.HTTPError: WAHA could not be read.
    """
    _, headers, session = waha.config(conn)
    endpoint = waha.api_url(conn, session, "chats", chat_id, "messages")
    kept: List[Dict[str, Any]] = []
    seen: set = set()
    offset, scanned, more = 0, 0, False
    async with httpx.AsyncClient() as client:
        while True:
            size = PAGE if query else min(PAGE, limit - len(kept))
            params: Dict[str, Any] = ({"limit": size, "downloadMedia": "false"} if query or not media
                                      else message_query(size))
            params.update({"offset": offset, "sortBy": "timestamp", "sortOrder": "desc"})
            if after is not None:
                params["filter.timestamp.gte"] = int(after)
            if before is not None:
                params["filter.timestamp.lte"] = int(before) - 1
            r = await client.get(endpoint, headers=headers, params=params, timeout=30.0)
            r.raise_for_status()
            page = [m for m in (r.json() or []) if isinstance(m, dict)]
            offset += len(page)
            scanned += len(page)
            fresh = [m for m in page if _id_of(m) not in seen]
            seen.update(_id_of(m) for m in fresh)
            in_range = [m for m in fresh if (after is None or _ts(m) >= after) and (before is None or _ts(m) < before)]
            kept += [m for m in in_range if not query or matches(conn, m, query)]
            if len(page) < size or not fresh:
                break  # the chat (or the range) has no more
            if after is not None and min(_ts(m) for m in page) < after:
                break  # an engine that ignored the filter went past the range
            if len(kept) >= limit or (query and scanned >= MAX_SCAN):
                more = True
                break
    kept.sort(key=_ts, reverse=True)
    if len(kept) > limit:
        kept, more = kept[:limit], True
    return History(sorted(kept, key=_ts), more, scanned)


def _time(msg: Dict[str, Any]) -> str:
    ts = msg.get("timestamp")
    if not ts:
        return ""
    try:
        return clock.from_timestamp(ts).strftime("[%Y-%m-%d %H:%M:%S] ")
    except Exception:
        return ""


def _kind_of(mimetype: str) -> str:
    major = mimetype.split("/", 1)[0]
    return {"video": "Video", "audio": "Audio", "image": "Image"}.get(major, "File")


async def transcript(conn: Connection, msg: Dict[str, Any]) -> str:
    """The words of a voice note WAHA downloaded (transcribed once, then remembered); "" when there are none.

    Raises:
        llm.TranscriptionUnavailable: the server has no transcription model.
    """
    media = msg.get("media") or {}
    mimetype, url = str(media.get("mimetype") or ""), media.get("url")
    if not mimetype.startswith("audio/") or not url:
        return ""
    mid = _id_of(msg) or str(url)
    said = _said(conn, mid)
    if not said:
        audio = await waha.download_media_bytes(conn, url)
        said = (await llm.transcribe(audio, mimetype, source="whatsapp") if audio else "") or ""
        remember_transcript(conn, mid, said, _ts(msg))
    return said


async def _media(conn: Connection, msg: Dict[str, Any]) -> str:
    """What a media message carries, in words (downloads voice notes to
    transcribe them)."""
    media = msg.get("media") or {}
    mimetype = str(media.get("mimetype") or "")
    filename = str(media.get("filename") or "").strip()
    if mimetype.startswith("audio/") and media.get("url"):
        try:
            said = await transcript(conn, msg)
            if said:
                return f'[Voice message transcript]: "{said}"'
        except llm.TranscriptionUnavailable:
            return f"[Voice message ({mimetype}); not transcribed: the server needs a transcription model]"
        except Exception as e:
            logger.error(f"Failed transcribing a WhatsApp voice message: {e}")
        return f"[Voice message ({mimetype})]"
    if not mimetype:
        return f"[File: {filename}]" if filename else "[Media]"
    label = _kind_of(mimetype)
    return f"[{label}: {filename} ({mimetype})]" if filename else f"[{label} ({mimetype})]"


async def format_message(conn: Connection, msg: Dict[str, Any], names: Dict[str, str]) -> str:
    """``[time] **sender**: content (id: `…`)`` for one WAHA message."""
    sender = waha.get_message_sender_name(msg, names)
    body = msg.get("body")
    if msg.get("hasMedia"):
        content = await _media(conn, msg)
        if body:
            content += f" {body}"
    elif body:
        content = body
    else:
        content = "[Empty or system message]"
    mid = msg.get("id")
    if isinstance(mid, dict):  # some engines nest it
        mid = mid.get("_serialized") or mid.get("id")
    suffix = f" (id: `{mid}`)" if mid else ""
    return f"{_time(msg)}**{sender}**: {shown_to_app(content)}{suffix}"


def _plain_media(conn: Connection, msg: Dict[str, Any], mid: str) -> str:
    """What a media message carries, without downloading anything (a voice note's
    transcript only when one was already made)."""
    media = msg.get("media") or {}
    mimetype = str(media.get("mimetype") or "")
    filename = str(media.get("filename") or "").strip()
    if mimetype.startswith("audio/"):
        said = _said(conn, mid)
        return f'[Voice message]: "{said}"' if said else "[Voice message]"
    if not mimetype:
        return f"[File: {filename}]" if filename else "[Media]"
    label = _kind_of(mimetype)
    return f"[{label}: {filename}]" if filename else f"[{label}]"


class NotSent(ValueError):
    """WhatsApp did not take a message: the reason in plain words; ``detail`` names WAHA's own answer, ``status`` its
    HTTP status (None: it was not reached)."""

    def __init__(self, plain: str, detail: str, status: Optional[int] = None) -> None:
        super().__init__(plain)
        self.detail = detail
        self.status = status


class NoAnswer(MaybeSent):
    """The message reached WAHA, and what became of it is not known; ``detail`` as :class:`NotSent`'s."""

    def __init__(self, detail: str) -> None:
        super().__init__()
        self.detail = f"{detail}. It may have been sent: look in the chat before sending again"


async def post_send(conn: Connection, path: str, payload: Dict[str, Any], *, timeout: float, doing: str) -> str:
    """Give WAHA something to send (``payload``, to its ``path``) once; the sent message's id ("" when WAHA names
    none). ``doing`` is what :attr:`NotSent.detail` says failed.

    Raises:
        NotSent: WAHA refused it or was not reached.
        NoAnswer: WAHA did not answer in time, or failed on its side: it may have been sent.
    """
    _, headers, session = waha.config(conn)
    try:
        url = waha.api_url(conn, path)
    except ValueError as e:
        raise NotSent("WAHA's address is not valid. Nothing was sent.", f"{doing}: WAHA's address is not valid") from e
    logger.info(f"WhatsApp: {doing} to {payload.get('chatId')} via WAHA session {session}")
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(url, headers=headers, json={"session": session, **payload}, timeout=timeout)
    except Exception as e:
        logger.error(f"Exception {doing} via WAHA: {e}", exc_info=True)
        detail = f"connecting to WAHA API: {str(e).strip() or type(e).__name__}"
        if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)):
            raise NotSent("WhatsApp could not be reached. Nothing was sent.", detail) from e
        raise NoAnswer(detail) from e
    if r.status_code not in (200, 201):
        logger.error(f"Failed {doing} via WAHA to {payload.get('chatId')}: {r.status_code} - {r.text}")
        detail = f"{doing} via WAHA: {r.text}"
        if r.status_code >= 500 and r.status_code != 503:      # 503: it says itself that it did nothing
            raise NoAnswer(detail)
        raise NotSent("WhatsApp did not take the message. Nothing was sent.", detail, r.status_code)
    try:
        sent = r.json()
        return str((sent.get("key") or {}).get("id") or "") or _id_of(sent)
    except Exception:  # it was sent; only its id is unknown
        return ""


async def send_text(conn: Connection, chat_id: str, text: str, reply_to: str = "") -> str:
    """Send ``text`` to the chat ``chat_id`` (a WhatsApp id) once; returns and raises as :func:`post_send`."""
    payload = {"chatId": chat_id, "text": text, **({"reply_to": reply_to} if reply_to else {})}
    return await post_send(conn, "sendText", payload, timeout=20.0, doing="sending message")


async def recent(conn: Connection, chat_id: str, limit: int = 12) -> List[Dict[str, Any]]:
    """The last ``limit`` messages of the chat ``chat_id`` (a WhatsApp id), oldest first, as
    ``{id, at, time, sender, from_me, text}`` (``at``: UTC ISO, ``time``: the user's zone); nothing is downloaded or transcribed. Raises on a
    WAHA error (the caller decides what to do without them)."""
    url, headers, session = waha.config(conn)
    async with httpx.AsyncClient() as client:
        r = await client.get(waha.api_url(conn, session, "chats", chat_id, "messages"), headers=headers,
                             params={"limit": max(1, min(limit, 50)), "downloadMedia": "false"}, timeout=15.0)
    r.raise_for_status()
    rows = r.json() or []
    names = await waha.get_chat_id_to_name_map(conn)
    out: List[Dict[str, Any]] = []
    for msg in sorted((m for m in rows if isinstance(m, dict)), key=lambda m: m.get("timestamp") or 0):
        mid = msg.get("id")
        if isinstance(mid, dict):  # some engines nest it
            mid = mid.get("_serialized") or mid.get("id")
        mid = str(mid or "")
        body = str(msg.get("body") or "").strip()
        text = _plain_media(conn, msg, mid) + (f" {body}" if body else "") if msg.get("hasMedia") else body
        if not text:
            continue
        ts = msg.get("timestamp")
        try:
            when = clock.from_timestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""
        except Exception:
            when = ""
        at = datetime.datetime.fromtimestamp(_ts(msg), datetime.timezone.utc).isoformat(timespec="seconds") if ts else ""
        out.append({"id": mid, "at": at, "time": when, "from_me": bool(msg.get("fromMe")),
                    "sender": waha.get_message_sender_name(msg, names) or "", "text": text})
    return out


SINCE_CHATS = 50     # chats looked at, those with the newest messages
SINCE_MESSAGES = 50  # the newest messages read of each


def _bare(message_id: str) -> str:
    """The message's own id in ``false_<chat>_<id>[_<who wrote it in a group>]``: one chat can be written in two ways."""
    parts = message_id.split("_")
    return parts[2] if len(parts) >= 3 else message_id


async def since(conn: Connection, after: float, known: Collection[str] = ()) -> List[List[Dict[str, Any]]]:
    """What was written in the user's one-to-one and group chats at or after ``after`` (a Unix time), a list per chat,
    oldest first, each message as ``whatsapp.message.received``'s data (incoming one-to-one voice notes transcribed).
    ``known``: message ids; a chat's messages up to its last known one are left out.

    Raises:
        httpx.HTTPError: WAHA could not be read.
    """
    _, headers, session = waha.config(conn)
    async with httpx.AsyncClient() as client:
        r = await client.get(waha.api_url(conn, session, "chats", "overview"), headers=headers,
                             params={"limit": SINCE_CHATS}, timeout=20.0)
    r.raise_for_status()
    names = await waha.get_chat_id_to_name_map(conn)
    seen = {_bare(i) for i in known} - {""}
    out = []
    for chat in r.json() or []:
        jid = _id_of(chat)
        kind = event_types.chat_kind(jid)
        if kind not in ("person", "group") or _ts(chat.get("lastMessage") or {}) < after:
            continue
        rows = (await history(conn, jid, limit=SINCE_MESSAGES, after=after, media=kind == "person")).messages
        last = max((i for i, m in enumerate(rows) if _bare(_id_of(m)) in seen), default=-1)
        found = []
        for m in rows[last + 1:]:
            said = ""
            if kind == "person" and not m.get("fromMe"):
                try:
                    said = await transcript(conn, m)
                except Exception as e:
                    logger.warning(f"A WhatsApp voice message was not transcribed: {e}")
            # A chat's list names no recipient of the user's own messages: it is the chat.
            found.append(event_types.message_data({**m, "to": m.get("to") or jid}, names, said))
        if found:
            out.append(found)
    return out
