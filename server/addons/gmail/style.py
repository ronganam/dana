"""The user's own mail for How you write (docs/style.md; docs/gmail.md): what they sent in the last year,
without the quoted chain, forwards, calendar answers and their signature. Read only when the user turned the
source on. And :func:`thread`, the latest conversation with an address (or the one a mail is in) for a draft, and
:func:`send`, the answer the user sent with a tap."""
from __future__ import annotations

import datetime
import logging
import re
import time
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from core import action_log
from core.addons import Connection, MaybeSent, StyleItem, StyleSource, store
from core.users import User
from addons.gmail import client, compose, content, seen
from addons.gmail.client import ME
from addons.gmail.config import ADDON

logger = logging.getLogger(__name__)

SOURCE = "gmail"
QUERY = "in:sent newer_than:1y"
BATCH = 50
PAUSE_SECONDS = 1.0             # between batches: Gmail counts requests per second
READ_SECONDS = 120.0
CHATS = 40
THREAD_CHARS = 1500             # of one mail in a conversation
MESSAGE_ID = re.compile(r"[0-9a-f]{12,20}")  # Gmail's own id of a mail (its conversation's is the first one's)

_FORWARD_BODY = re.compile(r"^-{3,}\s*(?:forwarded message|הודעה שהועברה)|^begin forwarded message", re.I | re.M)
_CALENDAR = re.compile(r"\s*(?:accepted|declined|tentative|tentatively accepted|invitation|updated invitation|canceled event|"
                       r"cancelled event|אושר|נדחה|הזמנה)\s*:", re.I)
_SENT_FROM = re.compile(r"^(?:sent from my .{1,40}|get outlook for .{1,20}|נשלח מה.{1,40}|נשלח מ-.{1,40}|נשלח באמצעות .{1,40})$",
                        re.I)
_CONTACT = re.compile(r"@|https?://|www\.|\+?\d[\d\-() ]{6,}\d")
_SIGN_OFF = re.compile(r"^(?:kind regards|best regards|warm regards|regards|best|thanks|many thanks|thank you|cheers|yours|love|"
                       r"בברכה|תודה|תודה רבה|המון תודה|יום טוב|בתודה)\b.{0,20}$", re.I)


def _conn(user: User) -> Connection:
    conn = store.get(user, ADDON)
    if conn is None:
        raise RuntimeError("Gmail is not connected")
    return conn


def _listed(svc: Any, query: str, limit: int) -> List[str]:
    found = svc.users().messages().list(userId=ME, q=query, maxResults=min(limit, 500)).execute()
    return [str(m["id"]) for m in found.get("messages") or [] if m.get("id")][:limit]


def _fetched(svc: Any, ids: Sequence[str]) -> List[Dict[str, Any]]:
    """The messages in full, in batches, as many as :data:`READ_SECONDS` allow."""
    out: List[Dict[str, Any]] = []
    stop = time.monotonic() + READ_SECONDS
    for start in range(0, len(ids), BATCH):
        if start:
            time.sleep(PAUSE_SECONDS)
        if time.monotonic() > stop:
            break
        part = ids[start:start + BATCH]
        got, failed = client.batch(svc, {i: svc.users().messages().get(userId=ME, id=i, format="full") for i in part})
        if failed and not got:
            if not out:
                raise next(iter(failed.values()))
            break
        out += [got[i] for i in part if i in got]
    return out


def _has_calendar(part: Any) -> bool:
    return isinstance(part, dict) and (str(part.get("mimeType") or "").lower() == "text/calendar"
                                       or any(_has_calendar(p) for p in part.get("parts") or []))


def own_text(message: Dict[str, Any]) -> str:
    """What the user wrote in a mail they sent ("" for a forward or a calendar answer): the quoted chain and
    everything from the signature mark on is cut."""
    payload = message.get("payload") or {}
    subject = content.decoded(content.raw_header(payload, "Subject"))
    if content.FORWARD.match(subject) or _CALENDAR.match(subject) or _has_calendar(payload):
        return ""
    text = content.body_text(payload)
    if not text or _FORWARD_BODY.search(text):
        return ""
    own, _ = content.cut_quoted(text)
    lines: List[str] = []
    for line in own.split("\n"):
        if line.strip() in ("--", "—"):  # the signature mark
            break
        if not line.lstrip().startswith(">") and not _SENT_FROM.match(line.strip()):
            lines.append(line)
    return "\n".join(lines).strip()


def cut_signature(texts: Sequence[str]) -> List[str]:
    """``texts`` without the block of lines many of them end with (a signature no mark announces): at least
    three lines, or fewer when they hold contact details. How the user closes ("Thanks, Robin") stays."""
    def tail(text: str, n: int) -> Tuple[str, ...]:
        return tuple(x.strip() for x in text.split("\n") if x.strip())[-n:]

    least = max(3, len(texts) // 5)
    counts: Counter = Counter()
    for text in texts:
        lines = tail(text, 12)
        counts.update({lines[-n:] for n in range(1, len(lines) + 1)})
    blocks = sorted((b for b, n in counts.items() if n >= least and (len(b) >= 3 or any(_CONTACT.search(x) for x in b))),
                    key=len, reverse=True)
    out = []
    for text in texts:
        block = next((b for b in blocks if tail(text, len(b)) == b), ())
        lines = text.split("\n")
        # What the user says goodbye with is theirs, also when it is the same every time.
        keep = next((i for i, x in enumerate(block) if not _SIGN_OFF.match(x)), len(block))
        drop = len(block) - keep - (1 if keep and keep < len(block) and not _CONTACT.search(block[keep])
                                    and len(block[keep].split()) <= 3 else 0)
        while drop > 0 and lines:
            drop -= bool(lines.pop().strip())
        out.append("\n".join(lines).strip())
    return out


def _to(message: Dict[str, Any]) -> Tuple[str, str]:
    """(address, name) of the first recipient."""
    found = content.addresses(content.raw_header(message.get("payload"), "To"))
    return (found[0][1].lower(), found[0][0] or found[0][1]) if found else ("", "")


def _items(user: User, skip: Set[str], limit: int) -> List[StyleItem]:
    conn = _conn(user)
    svc = client.service(conn)
    kept = [(m, own_text(m)) for m in _fetched(svc, _listed(svc, QUERY, limit))]
    kept = [(m, t) for m, t in kept if t]
    out = []
    for (m, _), text in zip(kept, cut_signature([t for _, t in kept])):
        address, name = _to(m)
        if not text or not address or address in skip:
            continue
        at = datetime.datetime.fromtimestamp(int(m.get("internalDate") or 0) / 1000, datetime.timezone.utc)
        out.append(StyleItem(str(m.get("id")), at.isoformat(timespec="seconds"), text, name, address, "mail"))
    return out


def _recipients(user: User) -> List[Tuple[str, str]]:
    """The addresses the user wrote to lately, the latest first."""
    conn = _conn(user)
    svc = client.service(conn)
    ids = _listed(svc, QUERY, 100)
    got: Dict[str, Any] = {}
    for start in range(0, len(ids), BATCH):
        found, _ = client.batch(svc, {i: svc.users().messages().get(userId=ME, id=i, format="metadata", metadataHeaders=["To"])
                                      for i in ids[start:start + BATCH]})
        got.update(found)
    out: Dict[str, str] = {}
    for i in ids:
        address, name = _to(got.get(i) or {})
        if address:
            out.setdefault(address, name)
    return list(out.items())[:CHATS]


def sources(user: User) -> List[StyleSource]:
    async def items(skip: Set[str], limit: int) -> List[StyleItem]:
        return await client.run(_items, user, skip, limit)

    async def chats() -> List[Tuple[str, str]]:
        return await client.run(_recipients, user)

    async def count() -> int:
        return await client.run(lambda: len(_listed(client.service(_conn(user)), QUERY, 400)))

    return [StyleSource(SOURCE, "Mail you sent", "Without quoted text, forwards and your signature.", items, chats, count)]


def _messages(user: User, svc: Any, me: str, thread_id: str, limit: int) -> List[Dict[str, Any]]:
    """The latest mails of a conversation, oldest first, without what they quote."""
    whole = svc.users().threads().get(userId=ME, id=thread_id, format="full").execute()
    out = []
    for m in sorted(whole.get("messages") or [], key=lambda m: int(m.get("internalDate") or 0))[-min(limit, 6):]:
        seen.remember(user, m)
        payload = m.get("payload")
        sender = content.addresses(content.raw_header(payload, "From"))
        text, _ = content.cut_quoted(content.body_text(payload))
        at = datetime.datetime.fromtimestamp(int(m.get("internalDate") or 0) / 1000, datetime.timezone.utc)
        out.append({"id": str(m.get("id")), "at": at.isoformat(timespec="seconds"),
                    "from_me": bool(sender) and sender[0][1].lower() == me,
                    "sender": (sender[0][0] or sender[0][1]) if sender else "",
                    "text": text[:THREAD_CHARS] or "[a mail without text]"})
    return out


NOBODY = "That mail has no one address an answer can go to."


def _answered(svc: Any, message_id: str) -> Dict[str, str]:
    """The reply headers of a mail. compose.Refused: it is gone."""
    try:
        return seen.reply_headers(svc.users().messages().get(userId=ME, id=message_id, format="metadata",
                                                             metadataHeaders=list(content.REPLY_HEADERS)).execute())
    except Exception as e:
        if client.missing(e):
            raise compose.Refused("That mail is no longer in your Gmail.") from e
        raise


def _by_id(user: User, conn: Connection, svc: Any, message_id: str, limit: int) -> Dict[str, Any]:
    """The conversation the mail ``message_id`` is in; ``name``: whom an answer to that mail goes to."""
    headers = _answered(svc, message_id)
    me = client.own_address(conn, svc).lower()
    to = compose.one_address(headers, me)
    if to is None:
        raise compose.Refused(NOBODY)
    return {"to_key": message_id, "name": content.show(to), "address": to[1],
            "messages": _messages(user, svc, me, headers["thread_id"] or message_id, limit)}


async def address(user: User, message_id: str) -> str:
    """The one address an answer to the mail ``message_id`` goes to (:func:`compose.one_address`), "" for nobody.
    Raises when Gmail could not be read."""
    conn = _conn(user)

    def read() -> str:
        svc = client.service(conn)
        to = compose.one_address(_answered(svc, message_id), client.own_address(conn, svc))
        return to[1] if to else ""
    return await client.run(read) if MESSAGE_ID.fullmatch(message_id) else ""


def _thread(user: User, to: str, limit: int) -> Dict[str, Any]:
    conn = _conn(user)
    svc = client.service(conn)
    if MESSAGE_ID.fullmatch(to):
        return _by_id(user, conn, svc, to, limit)
    to = " ".join(to.split()).strip("<>")
    given = content.addresses(to)
    # A name may hold search words ("in:anywhere"): only its letters are asked for.
    wanted = given[0][1] if given else " ".join(re.findall(r"[^\W_]+", to))
    if not wanted:
        raise ValueError("Say whom the mail is to: a name or an address.")
    query = f'{{from:"{wanted}" to:"{wanted}"}}'
    listed = svc.users().messages().list(userId=ME, q=query, maxResults=20).execute().get("messages") or []
    got, _ = client.batch(svc, {str(m["id"]): svc.users().messages().get(
        userId=ME, id=str(m["id"]), format="metadata", metadataHeaders=["From", "To"]) for m in listed})
    me = client.own_address(conn, svc).lower()
    people: Dict[str, str] = {}
    for m in got.values():
        for header in ("From", "To"):
            for name, address in content.addresses(content.raw_header(m.get("payload"), header)):
                known = f"{name} {address}".casefold()
                if address.lower() != me and all(w in known for w in wanted.casefold().split()):
                    people.setdefault(address.lower(), name or address)
    if given:
        people = {given[0][1].lower(): people.get(given[0][1].lower()) or given[0][0] or given[0][1]}
    if len(people) != 1:
        raise ValueError(f"Several addresses match '{to}': " + ", ".join(list(people)[:8]) if people
                         else f"No mail with '{to}'; give the address.")
    address, name = next(iter(people.items()))
    newest = next((m for m in listed if _with(got.get(str(m["id"])), address)), None)
    return {"to_key": address, "name": name,
            "messages": _messages(user, svc, me, str(newest.get("threadId")), limit) if newest else []}


def _with(message: Optional[Dict[str, Any]], address: str) -> bool:
    payload = (message or {}).get("payload")
    return any(a.lower() == address for h in ("From", "To") for _, a in content.addresses(content.raw_header(payload, h)))


async def thread(user: User, to: str, limit: int) -> Dict[str, Any]:
    """The address ``to`` (an address, or a name that means one) and the latest conversation with it; or, for
    the id of a mail, the conversation it is in and whom an answer to it goes to.

    Raises:
        ValueError: no address, or several, match, or the mail is gone (a sentence).
    """
    return await client.run(_thread, user, to, limit)


def _send(conn: Connection, message_id: str, text: str) -> Tuple[str, content.Recipient]:
    svc = client.service(conn)
    headers, me = _answered(svc, message_id), client.own_address(conn, svc)
    to = compose.one_address(headers, me)
    if to is None:
        raise compose.Refused(NOBODY)
    message = compose.reply(headers, me, text, to=to[1])
    try:
        sent = svc.users().messages().send(userId=ME, body=compose.body_for(message)).execute()
    except Exception as e:
        status = client.status_of(e)
        if status is not None and 400 <= int(status) < 500:
            raise       # Gmail said no
        logger.warning(f"Mail of user {conn.user.id}: no word of it: {type(e).__name__}: {e}")
        raise MaybeSent("It may have been sent. Look in your sent mail first.") from e
    return str(sent.get("id") or ""), to


async def send(user: User, message_id: str, text: str, reply_to: str = "") -> str:
    """Answer the mail ``message_id`` with ``text``, in its conversation, to the one address :func:`thread` and
    :func:`address` give for it. ``reply_to``: another mail to answer instead. The sent mail's id.

    Raises:
        ValueError: it is not a mail's id, the mail is gone or has nobody to answer, or Gmail did not take it (a sentence).
        MaybeSent: Gmail did not say whether it left.
    """
    conn = _conn(user)
    answered = reply_to or message_id
    if not MESSAGE_ID.fullmatch(answered):
        raise ValueError("That is not a mail that can be answered. Nothing was sent.")

    went: List[content.Recipient] = []

    async def call() -> str:
        try:
            sent_id, to = await client.run(_send, conn, answered, text)
            went.append(to)
            return sent_id
        except compose.Refused as e:
            raise ValueError(f"{e} Nothing was sent.") from e
        except MaybeSent:
            raise
        except Exception as e:
            raise ValueError(f"{client.failure(conn, e)} Nothing was sent.") from e
    return await action_log.tapped(user, "reply_to_email", {"message_id": answered, "body": text}, call,
                                   said=lambda: f"You sent a mail to {content.show(went[0])}")
