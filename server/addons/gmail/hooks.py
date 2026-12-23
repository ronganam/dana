"""The gmail addon's jobs: ``inbox`` (``gmail.email.received`` for new mail,
about every minute: event_types.py) and its daily prune; the ``money_evidence``
provider (an announced email naming a charge's amount: docs/money.md,
"Explaining a charge"), ``mail_text`` (one email's whole text: docs/matters.md), ``answer_address``, and ``style_source``,
``chat_thread`` and ``send_text`` (docs/style.md)."""

import datetime
import json
from typing import Any, Dict, List, Optional

from core import clock
from core.addons import StyleSource, store
from core.db import get_db_connection
from core.text import mentions_amount
from core.users import User
from addons.gmail import client, content, event_types, style
from addons.gmail.addon import addon
from addons.gmail.config import ADDON

# How much of a mail's text ``mail_text`` gives.
MAIL_TEXT_CHARS = 8000


@addon.job(every=datetime.timedelta(minutes=1), delay=60, timeout=50.0)
async def inbox(user: User) -> int:
    """Announce the messages added to the user's Gmail inbox since the last poll."""
    return await event_types.poll(user)


@addon.job(daily="03:55")
async def prune_received(user: User) -> int:
    """Forget announced emails older than 30 days."""
    return event_types.prune(user)


@addon.provide("money_evidence")
def money_evidence(user: User, amount: float, start: datetime.datetime, end: datetime.datetime) -> List[Dict[str, Any]]:
    """The emails announced between ``start`` and ``end`` whose subject or snippet names ``amount``."""
    utc = datetime.timezone.utc
    with get_db_connection() as conn:
        rows = conn.execute("SELECT emitted_at, data FROM gmail_received WHERE user_id = ? AND emitted_at >= ? "
                            "AND emitted_at < ?", (user.id, start.astimezone(utc).isoformat(timespec="seconds"),
                                                   end.astimezone(utc).isoformat(timespec="seconds"))).fetchall()
    out = []
    for r in rows:
        try:
            d = json.loads(r["data"] or "{}")
        except ValueError:
            continue
        subject, snippet = str(d.get("subject") or ""), str(d.get("snippet") or "")
        if not d.get("message_id") or not mentions_amount(f"{subject}\n{snippet}", amount):
            continue
        who = d.get("from_name") or d.get("from_email") or "someone"
        out.append({"source": "email", "title": f"the email from {who}" + (f" (“{subject[:60]}”)" if subject else ""),
                    "detail": snippet or subject, "at": r["emitted_at"],
                    "ref": {"type": "email", "id": d["message_id"]}})
    return out


@addon.provide("mail_text")
async def mail_text(user: User, message_id: str) -> Optional[Dict[str, Any]]:
    """One email in full: ``{subject, text, from_name, from_email, thread_id, at}`` (``text``: its own words, a
    quoted chain cut; ``at``: when it came, ISO). None: it is gone. Raises when Gmail could not be read.
    Everything in it was written by someone else."""
    conn = store.get(user, ADDON)
    if conn is None:
        return None
    try:
        message = await client.run(lambda: client.service(conn).users().messages().get(
            userId=client.ME, id=message_id, format="full").execute())
    except Exception as e:
        if client.missing(e):
            return None
        raise
    payload = message.get("payload")
    sender = content.addresses(content.raw_header(payload, "From"))
    text, _ = content.cut_quoted(content.body_text(payload))
    return {"subject": content.header(payload, "Subject"), "text": text[:MAIL_TEXT_CHARS],
            "from_name": sender[0][0] if sender else "", "from_email": sender[0][1].lower() if sender else "",
            "thread_id": str(message.get("threadId") or ""),
            "at": clock.from_timestamp(int(message.get("internalDate") or 0) / 1000).isoformat(timespec="seconds")}


@addon.provide("style_source", source="gmail")
def style_source(user: User) -> List[StyleSource]:
    """The mail the user sent for How you write (docs/style.md)."""
    return style.sources(user)


@addon.provide("chat_thread", source="gmail")
async def chat_thread(user: User, to: str, limit: int) -> Dict[str, Any]:
    """The latest messages of the chat ``to`` names (a name or a ``to_key``), for a draft: ``{to_key, name, messages}`` (``messages``:
    ``{id, at, from_me, sender, text}``, oldest first; None: they could not be read). ValueError: none or several match."""
    return await style.thread(user, to, limit)


@addon.provide("answer_address")
async def answer_address(user: User, message_id: str) -> str:
    """The one address ``send_text`` answers the mail ``message_id`` at, for a screen to show before the tap; "" when there
    is none. Raises when Gmail could not be read (docs/gmail.md)."""
    return await style.address(user, message_id)


@addon.provide("send_text", source="gmail")
async def send_text(user: User, to_key: str, text: str, *, reply_to: str = "") -> str:
    """Send ``text`` the user just tapped Send on to ``to_key`` (the mail it answers, never a name): the sent message's id;
    ValueError in plain words when it cannot (docs/style.md, "Sending")."""
    return await style.send(user, to_key, text, reply_to)
