"""A reply to a notification, suggested while the user looks at it (docs/notifications.md, "Suggested replies").

- :func:`offer`: what a client shows under a notification: whether a reply can be suggested, and the one there is.
- :func:`suggest` writes one, in the user's own style, when a client asks for it (``POST /api/notifications/{id}/reply-draft``).
  Where Dana can write in the message's chat (an open loop with ``channel`` and ``chat_id``) it is that loop's prepared
  answer (addons/phone/drafts.py), sent by its own ``send_draft``. For every other app it is made of the messages the
  phone showed, kept in memory, and sent by the notification's own Reply button: it can go nowhere but to that chat
  (gone from the shade, the client offers it to copy).
- :func:`replied`: the user answered with that button. The notification and the question it opened are settled, and the
  writer learns what was sent.

Nothing here sends anything.
"""
from __future__ import annotations

import asyncio
import datetime
import logging
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Tuple

from core import budget, cards, clock
from core.addons import DraftAsk, registry
from core.db import get_db_connection
from core.users import User
from addons.phone import draft_block, drafts, loops
from addons.phone.event_types import EMAIL_APPS
from addons.phone.notifications import format as notif_format, shade, store as notification_store

logger = logging.getLogger(__name__)

AUTO, ASK, NONE = "auto", "ask", ""
KEPT = 300
FAILED = "No reply came out now. Try again in a minute."


class Written(NamedTuple):
    """A suggested reply: the notification's text it answers, the block, and the writer's id of it."""
    text: str
    block: Dict[str, Any]
    draft_id: str


# (user id, notification id) → the reply suggested to it, the latest last. A restart forgets them: they are written again.
_written: "OrderedDict[Tuple[str, str], Written]" = OrderedDict()
# (user id, notification id) → the one being written: two screens that ask at once get the same.
_writing: Dict[Tuple[str, str], "asyncio.Task[Dict[str, Any]]"] = {}


def _row(user: User, nid: str) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM notifications WHERE id = ? AND user_id = ?", (nid, user.id)).fetchone()
    return dict(r) if r else None


def _loop(user: User, nid: str) -> Optional[Dict[str, Any]]:
    """The user's open question that came with the notification ``nid`` and whose chat Dana can write in."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM phone_loops WHERE user_id = ? AND source_id = ? AND state IN ('open', 'snoozed') "
                         "AND direction = 'waiting_on_me' AND channel != '' AND chat_id != '' ORDER BY opened_at DESC LIMIT 1",
                         (user.id, nid)).fetchone()
    return dict(r) if r and not draft_block.is_group(r["channel"], r["chat_id"]) else None


def _has_reply_button(row: Mapping[str, Any]) -> bool:
    """Whether its app takes a reply. One already swiped off the phone's shade still gets a suggestion: a client that has
    no button to send it with offers it to copy into the app."""
    return any(a.get("reply") for a in notification_store.to_api(row)["actions"])


def offer(user: User, row: Mapping[str, Any]) -> Dict[str, Any]:
    """``{suggest, draft}`` of the notification ``row``: ``auto`` (a client asks for a reply as it opens it: one person
    waits for the user), ``ask`` (when the user taps for one) or "" (none can be written or sent), and the reply that is there."""
    nothing = {"suggest": NONE, "draft": None}
    if row["status"] != "active" or not (row["text"] or row["transcript"]) or not (row["sender"] or row["conversation"]) or not drafts.enabled(user):
        return nothing
    loop = _loop(user, row["id"])
    if loop is None and not _has_reply_button(row):
        return nothing
    return {"suggest": AUTO if row["bucket"] == "needs_you" and row["sender"] and not row["is_group"] else ASK,
            "draft": _ready(user, row, loop)}


def _ready(user: User, row: Mapping[str, Any], loop: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if loop is not None and draft_block.ready(loop):
        return draft_block.block(loop)
    kept = _written.get((user.id, row["id"]))
    return kept.block if kept is not None and kept.text == _text(row) else None


def _text(row: Mapping[str, Any]) -> str:
    return str(row["transcript"] or row["text"] or "")


async def suggest(user: User, nid: str, another: bool = False) -> Dict[str, Any]:
    """The ``draft`` block of a reply to ``user``'s notification ``nid``: the one there is, or (``another``, or none yet) a
    new one.

    Raises:
        cards.ActError: 404 not theirs; 409 when prepared answers are off, nothing can be sent, or (``answered``) they
            answered already; 503 when none came out.
    """
    row = _row(user, nid)
    if row is None:
        raise cards.ActError("Notification not found", 404)
    if not drafts.enabled(user):
        raise cards.ActError("Prepared answers are off. Turn them on in Add-ons, under Phone.", 409)
    if offer(user, row)["suggest"] == NONE:
        raise cards.ActError("This one can't be answered from here any more.", 409)
    ready = None if another else _ready(user, row, _loop(user, nid))
    if ready is not None:
        return ready
    key = (user.id, nid)
    task = _writing.get(key)
    if task is None:
        with budget.user_started():
            task = asyncio.create_task(_write(user, row, another))
        _writing[key] = task
        task.add_done_callback(lambda t: _writing.pop(key, None))
        task.add_done_callback(lambda t: t.cancelled() or t.exception())  # nobody may be waiting for it any more
    return await asyncio.shield(task)


async def _write(user: User, row: Mapping[str, Any], another: bool) -> Dict[str, Any]:
    loop = _loop(user, row["id"])
    if loop is not None:
        try:
            return await drafts.write_now(user, loop, another)
        except cards.ActError:
            # Answered there, or nothing else to send it with; a chat that can't be read still has the phone's own button.
            now = _loop(user, row["id"])
            if now is None or not _has_reply_button(row):
                raise
    return await _from_phone(user, row, another)


def _thread(row: Mapping[str, Any], who: str) -> List[Tuple[str, str]]:
    if row["transcript"]:
        return [(who, str(row["transcript"]))]
    with get_db_connection() as conn:
        chat = notif_format.chat_block(conn, dict(row))
    return [(m.get("who") or who, m["text"]) for m in (chat or {}).get("messages", [])] or [(who, _text(row))]


def _register(row: Mapping[str, Any]) -> str:
    return "group" if row["is_group"] else "mail" if row["package"] in EMAIL_APPS else "chat"


async def _from_phone(user: User, row: Mapping[str, Any], another: bool) -> Dict[str, Any]:
    app = row["app_name"] or "the app"
    who = str(row["sender"] or row["conversation"])
    to = str(row["conversation"] or who) if row["is_group"] else who
    # Who it is comes from the name they gave themselves in that app: nothing of the user's is looked up for it.
    try:
        draft = await asyncio.wait_for(registry.provider(drafts.WRITER, user).func(user, DraftAsk(
            app, to, "", drafts.ANOTHER if another else drafts.INTENT, thread=tuple(_thread(row, who)), register=_register(row))),
            drafts.WRITE_SECONDS)
    except Exception as e:
        logger.warning(f"Suggested replies: one for user {user.id} failed: {type(e).__name__}: {e}")
        draft = None
    if draft is None or not draft.options:
        raise cards.ActError(FAILED, 503)
    block = {"type": "draft", "notification_id": row["id"], "to": to, "app": app, "made_at": clock.now().isoformat(timespec="milliseconds"),
             "options": [{"label": o.label, "text": o.text} for o in draft.options], "missing": list(draft.missing), "note": ""}
    key = (user.id, row["id"])
    _written[key] = Written(_text(row), block, draft.id)
    _written.move_to_end(key)
    while len(_written) > KEPT:
        _written.popitem(last=False)
    return block


def replied(user: User, nid: str, text: str, now: Optional[datetime.datetime] = None) -> List[str]:
    """``user`` sent ``text`` with the notification's own button: it leaves their list, what it asked is answered, and the
    writer learns from it. Returns the shade keys to cancel. Raises LookupError when it is not theirs."""
    row = _row(user, nid)
    if row is None:
        raise LookupError("notification not found")
    keys = shade.set_status(user, [nid], "dismissed")["device_keys"]
    loops.answered(user, row, now)
    kept = _written.pop((user.id, nid), None)
    hook = registry.provider(drafts.SENT, user)
    if kept is not None and hook is not None and text.strip():
        try:
            hook.func(user, kept.draft_id, text)
        except Exception:
            logger.exception(f"Suggested replies: after one of user {user.id}")
    return keys
