"""Open loops (table ``phone_loops``, phone migration m0006): one self-clearing
list of what is waiting on the user and what they are waiting on (docs/notifications.md,
"Open loops").

Where loops come from (no model call of their own):

- **a question in a one-to-one chat** the triage judged as something to do,
  written by a person to the user (``needs_action``, ``from_person``,
  ``addressed_to_owner``; not their own, not marketing, not a work tool's
  queue): ``waiting_on_me`` (:func:`on_notification`, after triage). While the
  user's WhatsApp reaches Dana through WAHA, only its bursts open these: the
  phone's own WhatsApp notification of the same message opens none
  (``notifications.whatsapp.suppresses``);
- **a missed call** (Android's ``missed_call`` category): ``waiting_on_me``
  "Call back …" (a second one from the same caller is folded in: ``count``);
- **something the user owes someone** that the call analysis returned as a
  ``reply`` item (get back to them, send them what they asked for):
  ``waiting_on_me`` instead of a task suggestion (:func:`from_call`);
- **what the other side of a call took on** (action items owned by ``them`` or
  ``both``): ``waiting_on_them`` (:func:`from_call`).

A chat keeps one open ``waiting_on_me`` loop per person: a newer question or
a reply item updates it. The same words arriving twice within
:data:`SAME_TEXT_MINUTES` minutes are one loop when both are of the same party, or when
neither has a chat and nothing says they are two (:func:`_may_be_one`). A loop from a chat Dana can write in keeps
which chat that is (``channel``, ``chat_id``, ``message_id``), where its prepared answer
goes (addons/phone/drafts.py): once set it is never another chat, so a question from
another chat of someone with the same name is a loop of its own. A question in such a chat shows (and gets its answer
prepared) :data:`ASK_AFTER` after it was asked, :data:`ASK_SOON` when it can't wait, and never when the user wrote in the
chat meanwhile (:func:`on_own_message`). Nothing else shows before ``show_at`` (``LOOPS_SHOW_AFTER_HOURS``,
2 h after the source): most questions are answered in minutes.

What closes them (the counter-events):

- the user's own message in a one-to-one chat with that person (WhatsApp through
  WAHA: :func:`on_own_message`; a phone notification the triage judged as the
  user's own) closes their ``waiting_on_me`` loops (``closed_by='reply'``);
- a call with that person closes ``waiting_on_me`` (``'call'``)
  (:func:`on_call`);
- something the user did that shows a promise made on a call was kept, whoever it was about ("I'll write to Avi", then a
  message to Avi): the add-on that notices reminders done compares it (:func:`promises`, :func:`promise_kept`);
- for ``waiting_on_them``, a later call or message from that person only
  proposes "done?" (``proposal``), never closes it silently.

A loop closed before it was shown is deleted (the user never saw it). Every
other change is kept: done, dismissed and snoozed loops stay listed and can be
restored (:func:`act`). The tick (:func:`tick`, every minute) brings back
snoozed loops, emits ``phone.loop.opened`` when one shows, says once that a loop
is due (``phone.loop_due``, docs/speak.md; ``LOOPS_NUDGE=0``: never) and moves loops left open past
``LOOPS_EXPIRE_DAYS`` (7; with a deadline, 3 days after it) to the dismissed
list (``closed_by='expired'``). Every read and write is the given user's;
another user's loop answers like one that does not exist.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import uuid
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from core import clock, events, speak, undo
from core.db import connection
from core.text import norm_name, norm_phone, shown_phone
from core.users import User
from addons.people import store as people_store
from addons.phone import draft_block, parties
from addons.phone.notifications import whatsapp as notif_whatsapp
from addons.phone.parties import Party

logger = logging.getLogger(__name__)

DIRECTIONS = ("waiting_on_me", "waiting_on_them")
SOURCES = ("notification", "chat", "call", "missed_call")
STATES = ("open", "done", "dismissed", "snoozed")
ACTIONS = ("done", "dismiss", "snooze", "restore", "reopen", "keep")
# Sources a chat's one open waiting_on_me loop is shared by.
CHAT_SOURCES = ("notification", "chat")

YES = 0.7  # the triage's Noul bands (notifications/triage.py)


def _hours(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.getenv(name, "") or default))
    except ValueError:
        return default


SHOW_AFTER_HOURS = _hours("LOOPS_SHOW_AFTER_HOURS", 2)
# A question in a chat Dana can answer in: what is answered at all is mostly answered in this long, the rest takes hours.
ASK_AFTER = datetime.timedelta(minutes=_hours("LOOPS_ASK_AFTER_MINUTES", 15))
ASK_SOON = min(ASK_AFTER, datetime.timedelta(minutes=5))
# (user id, chat id) → when the user last wrote there, as far as Dana heard, and (user id, a message they reacted to) → when;
# for a question whose judging ends after its answer.
_wrote: Dict[Tuple[str, str], datetime.datetime] = {}
WROTE_KEPT = 500
EXPIRE_DAYS = _hours("LOOPS_EXPIRE_DAYS", 7)
DEADLINE_GRACE_DAYS = 3
# How long after a deadline with a time a word about it still helps.
DUE_HELPS = datetime.timedelta(hours=2)
NUDGE = os.getenv("LOOPS_NUDGE", "1").strip().lower() not in ("0", "false", "no", "off")
# A source older than this when it arrives (a phone's first sync, a recording uploaded late) opens no loop.
MAX_SOURCE_AGE_HOURS = _hours("LOOPS_MAX_SOURCE_AGE_HOURS", 12)
DETAIL_CHARS = 400
# The same detail from two sources within this long is one waiting_on_me loop, whoever each says wrote it.
SAME_TEXT_MINUTES = 15
NO_CHAT: Mapping[str, str] = {"channel": "", "chat_id": "", "message_id": ""}


# --- Times ------------------------------------------------------------------------------

def _utc(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def _parse(value: Any) -> Optional[datetime.datetime]:
    if isinstance(value, datetime.datetime):
        dt = value
    else:
        try:
            dt = datetime.datetime.fromisoformat(str(value or "").strip().replace("Z", "+00:00").replace(" ", "T", 1))
        except ValueError:
            return None
    return dt.replace(tzinfo=clock.get_timezone()) if dt.tzinfo is None else dt


def _local(value: Any) -> Optional[str]:
    dt = _parse(value) if value else None
    return dt.astimezone(clock.get_timezone()).isoformat(timespec="seconds") if dt else None


def deadline_moment(deadline: Optional[str]) -> Optional[datetime.datetime]:
    """When a deadline falls due: its time, or 09:00 on a date-only one."""
    if not deadline:
        return None
    dt = _parse(deadline if len(deadline) > 10 else f"{deadline}T09:00:00")
    return dt


def last_moment(deadline: str) -> Optional[datetime.datetime]:
    """Until when saying that ``deadline`` is here helps: the end of a date without a time, else
    :data:`DUE_HELPS` after its time."""
    if len(deadline) > 10:
        dt = _parse(deadline)
        return dt + DUE_HELPS if dt else None
    return _parse(f"{datetime.date.fromisoformat(deadline) + datetime.timedelta(days=1)}T00:00:00")


def _now(now: Optional[datetime.datetime]) -> datetime.datetime:
    return now or clock.now()


# --- Reads ------------------------------------------------------------------------------

def number_of(row: Mapping[str, Any], phones: Mapping[str, List[str]]) -> Optional[str]:
    """The number to call the loop's person back on: the call's, the WhatsApp chat's, else the person's own
    (``phones``: ``people_store.phones_by_person``). None: not known."""
    chat = row["chat_id"] or ""
    digits = norm_phone(row["phone"]) or (norm_phone(chat) if chat.endswith(("@c.us", "@s.whatsapp.net")) else "")
    if not digits:
        digits = next(iter(phones.get(row["person_id"] or "", ())), "")
    return shown_phone(digits) or None


def to_api(row: Mapping[str, Any], phones: Optional[Mapping[str, List[str]]] = None) -> Dict[str, Any]:
    """A loop as the API, the web panel and the apps read it (tests/fixtures/loops_web.json)."""
    r = dict(row)
    return {
        "id": r["id"], "direction": r["direction"], "state": r["state"], "source": r["source"],
        "source_id": r["source_id"] or None, "who": r["who"], "person_id": r["person_id"] or None,
        "app": r["app"], "title": r["title"], "detail": r["detail"], "deadline": r["deadline"],
        "count": int(r["count"] or 1), "proposal": r["proposal"] or None, "closed_by": r["closed_by"] or None,
        "opened_at": _local(r["opened_at"]), "closed_at": _local(r["closed_at"]),
        "snoozed_until": _local(r["snoozed_until"]), "nudged": bool(r["nudged_at"]),
        "phone": number_of(r, phones or {}), "draft": draft_block.block(r),
    }


def _row(conn, user: User, loop_id: str) -> Optional[Dict[str, Any]]:
    r = conn.execute("SELECT * FROM phone_loops WHERE id = ? AND user_id = ?", (loop_id, user.id)).fetchone()
    return dict(r) if r else None


def path(loop_id: str) -> str:
    """Where one loop opens inside Dana: the Waiting page, at it."""
    return f"/loops/{loop_id}"


def get_loop(user: User, loop_id: str, now: Optional[datetime.datetime] = None) -> Optional[Dict[str, Any]]:
    """``user``'s loop (None: unknown, another user's, or not shown yet)."""
    with connection() as conn:
        r = _row(conn, user, loop_id)
    return to_api(r) if r and r["show_at"] <= _utc(_now(now)) else None


def list_loops(user: User, state: Optional[str] = "open", direction: Optional[str] = None,
               person_id: Optional[str] = None, source: Optional[str] = None, limit: int = 100,
               now: Optional[datetime.datetime] = None) -> List[Dict[str, Any]]:
    """``user``'s loops that have shown (``state`` None: every state), proposals and the
    oldest open first, closed ones newest first."""
    where, args = ["user_id = ?", "show_at <= ?"], [user.id, _utc(_now(now))]
    for col, val in (("state", state), ("direction", direction), ("person_id", person_id), ("source", source)):
        if val:
            where.append(f"{col} = ?")
            args.append(val)
    order = ("(proposal != '') DESC, opened_at" if state in ("open", "snoozed")
             else "COALESCE(closed_at, opened_at) DESC")
    with connection() as conn:
        # scoped: ``where`` starts with user_id = ?
        rows = conn.execute(f"SELECT * FROM phone_loops WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ?",
                            (*args, max(1, min(int(limit), 500)))).fetchall()
        phones = people_store.phones_by_person(conn, user) if any(r["person_id"] for r in rows) else {}
    return [to_api(r, phones) for r in rows]


def counts(user: User, now: Optional[datetime.datetime] = None) -> Dict[str, int]:
    """How many of ``user``'s shown loops are open per direction, look done (a proposal), snoozed, done, dismissed."""
    out = {"waiting_on_me": 0, "waiting_on_them": 0, "proposals": 0, "snoozed": 0, "done": 0, "dismissed": 0}
    with connection() as conn:
        for r in conn.execute("SELECT state, direction, proposal != '' AS p, COUNT(*) AS n FROM phone_loops "
                              "WHERE user_id = ? AND show_at <= ? GROUP BY 1, 2, 3", (user.id, _utc(_now(now)))):
            if r["state"] == "open":
                out[r["direction"]] += r["n"]
                out["proposals"] += r["n"] if r["p"] else 0
            elif r["state"] in out:
                out[r["state"]] += r["n"]
    return out


# --- Opening ----------------------------------------------------------------------------

def _clip(text: Any, n: int = DETAIL_CHARS) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _fresh(when: datetime.datetime, now: datetime.datetime) -> bool:
    return now - when <= datetime.timedelta(hours=MAX_SOURCE_AGE_HOURS)


def _other_chat(row: Mapping[str, Any], chat_id: str) -> bool:
    """The loop ``row`` is of another chat than ``chat_id`` (both known)."""
    return bool(chat_id and row["chat_id"] and row["chat_id"] != chat_id)


def _open_like(conn, user: User, direction: str, sources: Sequence[str], who: Party,
               chat_id: str = "") -> Optional[Dict[str, Any]]:
    marks = ",".join("?" * len(sources))
    rows = conn.execute(f"SELECT * FROM phone_loops WHERE user_id = ? AND direction = ? AND source IN ({marks}) "
                        "AND state IN ('open', 'snoozed') ORDER BY opened_at", (user.id, direction, *sources)).fetchall()
    return next((dict(r) for r in rows if parties.same(dict(r), who) and not _other_chat(r, chat_id)), None)


def _may_be_one(user: User, row: Mapping[str, Any], who: Party, chat_id: str) -> bool:
    """Whether the same words may make the loop ``row`` and a message of ``who`` one: they are the same party, or neither
    is of a chat Dana can answer in and nothing says they are two (a number there, a name here). Two people can write
    the same words, and an answer goes to a chat: a loop with one never takes anything of somebody else."""
    if _other_chat(row, chat_id):
        return False
    if parties.same(row, who):
        return True
    if row["chat_id"] or chat_id:
        return False
    differ = any(row[k] and v and row[k] != v for k, v in (("person_id", who.person_id), ("phone", who.phone), ("who_key", who.who_key)))
    return not differ and not any(pid and parties.not_theirs(user, pid, digits)
                                  for pid, digits in ((row["person_id"], who.phone), (who.person_id, row["phone"])))


def _same_text(conn, user: User, detail: str, opened_at: datetime.datetime, who: Party, chat_id: str = "") -> Optional[Dict[str, Any]]:
    """``user``'s open waiting_on_me loop opened within :data:`SAME_TEXT_MINUTES` of ``opened_at`` whose detail
    is ``detail`` (case and spacing aside), and which may be of ``who`` too (:func:`_may_be_one`); None for an empty detail."""
    text = _clip(detail).casefold()
    if not text:
        return None
    span = datetime.timedelta(minutes=SAME_TEXT_MINUTES)
    rows = conn.execute("SELECT * FROM phone_loops WHERE user_id = ? AND direction = 'waiting_on_me' "
                        "AND state IN ('open', 'snoozed') AND opened_at BETWEEN ? AND ? ORDER BY opened_at",
                        (user.id, _utc(opened_at - span), _utc(opened_at + span))).fetchall()
    return next((dict(r) for r in rows if (r["detail"] or "").casefold() == text and _may_be_one(user, dict(r), who, chat_id)), None)


def _fold_same_text(conn, same: Mapping[str, Any], who: Party, title: str, generic: bool, stamp: str,
                    chat: Mapping[str, str]) -> None:
    """The loop ``same`` got the same words again from another source: keep the title that says more (what is
    owed over "Reply to …", a name over a number), the person / number either side knows and the chat."""
    named = bool(who.who_key) and not same["who_key"]
    better = (same["generic"] and not generic) or (bool(same["generic"]) == generic and named)
    if chat["chat_id"] and not same["chat_id"]:
        # scoped: same came from _same_text (user_id = ?)
        conn.execute("UPDATE phone_loops SET channel = ?, chat_id = ?, message_id = ? WHERE id = ?",
                     (chat["channel"], chat["chat_id"], chat["message_id"], same["id"]))
    # scoped: same came from _same_text (user_id = ?)
    conn.execute("UPDATE phone_loops SET title = ?, generic = ?, who = ?, who_key = ?, phone = ?, person_id = ?, "
                 "updated_at = ? WHERE id = ?",
                 (_clip(title, 200) if better else same["title"], (1 if generic else 0) if better else same["generic"],
                  who.who if named else same["who"], same["who_key"] or who.who_key, same["phone"] or who.phone,
                  same["person_id"] or who.person_id, stamp, same["id"]))


def open_loop(user: User, *, direction: str, source: str, source_id: str, source_key: str, who: Party,
              title: str, opened_at: datetime.datetime, detail: str = "", deadline: Optional[str] = None,
              app: str = "", merge: Sequence[str] = (), fold: bool = False, generic: bool = False,
              chat: Mapping[str, str] = NO_CHAT, show_after: Optional[datetime.timedelta] = None,
              now: Optional[datetime.datetime] = None) -> Optional[str]:
    """Open a loop for ``user`` (or update the open one of the same party among
    the ``merge`` sources: a newer detail / deadline, and the title unless it is
    ``generic`` ("Reply to …") while the open one says what is owed; ``fold``: count it).
    A waiting_on_me loop whose detail an open one opened within :data:`SAME_TEXT_MINUTES`
    minutes already has is that loop when it may be the same party (two apps naming one person
    differently: :func:`_may_be_one`). ``chat`` (:func:`draft_block.chat_of`): where an answer to it goes; a newer question that
    came from no known chat leaves the loop without one. ``show_after``: how long after ``opened_at`` it shows. Returns
    its id; None when ``source_key`` was seen before, or the user already wrote in the chat after ``opened_at`` (or reacted)."""
    if direction not in DIRECTIONS or source not in SOURCES or not title.strip():
        raise ValueError("bad loop")
    if chat["chat_id"] and (_wrote.get((user.id, chat["chat_id"]), opened_at) > opened_at or (user.id, chat["message_id"]) in _wrote):
        return None
    stamp = _utc(_now(now))
    with connection() as conn:
        same = _open_like(conn, user, direction, merge, who, chat["chat_id"]) if merge and who else None
        if same:
            if generic and not same["generic"]:
                title = same["title"]
            # scoped: same came from _open_like (user_id = ?)
            conn.execute("UPDATE phone_loops SET title = ?, generic = ?, detail = ?, source_id = ?, deadline = COALESCE(?, deadline), "
                         "count = count + ?, channel = ?, chat_id = COALESCE(NULLIF(?, ''), chat_id), "
                         "sent_at = CASE WHEN message_id = ? THEN sent_at END, message_id = ?, updated_at = ? WHERE id = ?",
                         (_clip(title, 200), 1 if generic and same["generic"] else 0, _clip(detail) or same["detail"],
                          source_id if source == same["source"] else same["source_id"], deadline, 1 if fold else 0, chat["channel"], chat["chat_id"], chat["message_id"],
                          chat["message_id"], stamp, same["id"]))
            conn.commit()
            return same["id"]
        twin = _same_text(conn, user, detail, opened_at, who, chat["chat_id"]) if direction == "waiting_on_me" else None
        if twin:
            _fold_same_text(conn, twin, who, title, generic, stamp, chat)
            conn.commit()
            return twin["id"]
        loop_id = str(uuid.uuid4())
        cur = conn.execute(
            "INSERT OR IGNORE INTO phone_loops (id, user_id, direction, source, source_id, source_key, person_id, who, "
            "who_key, phone, app, title, generic, detail, deadline, opened_at, show_at, created_at, updated_at, "
            "channel, chat_id, message_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (loop_id, user.id, direction, source, source_id, source_key, who.person_id, who.who, who.who_key,
             who.phone, app, _clip(title, 200), 1 if generic else 0, _clip(detail), deadline, _utc(opened_at),
             _utc(opened_at + (datetime.timedelta(hours=SHOW_AFTER_HOURS) if show_after is None else show_after)), stamp, stamp,
             chat["channel"], chat["chat_id"], chat["message_id"]))
        conn.commit()
    return loop_id if cur.rowcount else None


def _new_messages(n: Mapping[str, Any]) -> str:
    """The new messages of a notification (a WhatsApp burst's context left out)."""
    return str(n.get("text") or "").split("\n\n--- Earlier in this chat", 1)[0]


def _chat_party(user: User, n: Mapping[str, Any]) -> Party:
    chat = draft_block.chat_of(n)
    if chat["chat_id"]:
        return parties.of_chat(user, chat["channel"], chat["chat_id"], (n.get("sender") or n.get("title") or "").strip())
    return parties.party(user, (n.get("sender") or n.get("title") or "").strip(), person_id=n.get("person_id") or "")


def is_question(n: Mapping[str, Any], decision: Mapping[str, Any], person: bool = False, in_chat: bool = False) -> bool:
    """A person asking the user for something in a one-to-one chat (from the triage's answers). In a chat Dana knows to
    be one person's, what is written is to the user, whoever it names. ``person``: it is the chat of one of the user's
    people, who wrote it also when it carries a shop's message they passed on. ``in_chat``: take it to be such a chat."""
    s = decision.get("signals") or {}

    def v(name: str) -> float:
        try:
            return float(s.get(name))
        except (TypeError, ValueError):
            return 0.5
    return (not n.get("is_group") and bool((n.get("sender") or "").strip()) and decision.get("bucket") != "dismiss"
            and v("needs_action") >= YES and (person or v("from_person") >= YES)
            and (in_chat or bool(draft_block.chat_of(n)["chat_id"]) or v("addressed_to_owner") >= YES)
            and v("owner_wrote_it") < YES and v("promotional") < YES and v("tracked_elsewhere") < YES)


def has_other_source(user: User, n: Mapping[str, Any]) -> bool:
    """The message of the phone's notification ``n`` reaches Dana another way, which opens its loop."""
    return notif_whatsapp.suppresses(user, n)


def _show_after(n: Mapping[str, Any]) -> Optional[datetime.timedelta]:
    """How soon the question of the (judged) notification ``n`` shows; None: like any other loop (no chat to answer in)."""
    if not draft_block.chat_of(n)["chat_id"]:
        return None
    try:
        return ASK_SOON if float(json.loads(n.get("triage") or "{}")["time_sensitive"]) >= YES else ASK_AFTER
    except (KeyError, TypeError, ValueError):
        return ASK_AFTER


def on_notification(user: User, n: Mapping[str, Any], decision: Mapping[str, Any],
                    now: Optional[datetime.datetime] = None) -> Optional[str]:
    """A notification of ``user``'s was triaged: open a missed-call or question loop,
    close their loops with that person on their own message, propose "done?" on what
    they wait for from a person who writes. The phone's own WhatsApp notification opens
    no question loop while WAHA covers the user's WhatsApp. Returns the loop opened or updated."""
    now = _now(now)
    when = _parse(n.get("posted_at")) or now
    if parties.is_missed_call(n):
        if decision.get("bucket") == "dismiss" or not _fresh(when, now):
            return None
        opened = [open_loop(user, direction="waiting_on_me", source="missed_call", source_id=n["id"],
                            source_key=f"missed:{n['id']}" + (f":{i}" if i else ""), who=who, title=f"Call back {who.who}",
                            app=n.get("app_name") or "", detail="", opened_at=when, merge=("missed_call",), fold=True, now=now)
                  for i, who in enumerate(parties.missed_callers(user, n))]
        return next((x for x in opened if x), None)
    if n.get("is_group") or not (n.get("sender") or "").strip():
        return None
    s = decision.get("signals") or {}
    who = _chat_party(user, n)
    try:
        own = float(s.get("owner_wrote_it"))
    except (TypeError, ValueError):
        own = 0.5
    if own >= YES:
        close_matching(user, who, direction="waiting_on_me", closed_by="reply", after=when, now=now)
        return None
    try:
        person = float(s.get("from_person"))
    except (TypeError, ValueError):
        person = 0.5
    if person >= YES:
        propose_matching(user, who, f"{who.who} wrote after this", after=when, now=now)
    if not is_question(n, decision, bool(who.chat_id and who.person_id)) or not _fresh(when, now):
        return None
    if n.get("from_dana"):
        return None  # Dana's own bot passing on somebody's message
    if has_other_source(user, n):
        return None  # WAHA's burst of the same message opens the loop
    source = "chat" if (n.get("source") or "phone") != "phone" else "notification"
    return open_loop(user, direction="waiting_on_me", source=source, source_id=n["id"], source_key=f"notification:{n['id']}",
                     who=who, title=f"Reply to {who.who}", detail=_new_messages(n), app=n.get("app_name") or "",
                     opened_at=when, merge=CHAT_SOURCES, generic=True, chat=draft_block.chat_of(n),
                     show_after=_show_after(n), now=now)


def _item_key(call_id: str, text: str) -> str:
    return f"call:{call_id}:{hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}"


def from_call(user: User, call: Mapping[str, Any], analysis: Mapping[str, Any], min_confidence: float,
              now: Optional[datetime.datetime] = None) -> List[str]:
    """Loops from ``user``'s analysed call: action items owned by the other side (or
    both) → waiting_on_them; ``reply`` items of the user's → waiting_on_me. A
    reanalysis replaces the call's loops still open."""
    now = _now(now)
    when = call.get("when") if isinstance(call.get("when"), datetime.datetime) else None
    when = when or _parse(call.get("call_timestamp")) or now
    if when.tzinfo is None:
        when = when.replace(tzinfo=clock.get_timezone())
    who = parties.party(user, call.get("contact") or "", call.get("phone_number") or "", call.get("person_id") or "")
    with connection() as conn:
        conn.execute("DELETE FROM phone_loops WHERE user_id = ? AND source = 'call' AND source_id = ? "
                     "AND state IN ('open', 'snoozed')", (user.id, call["id"]))
        conn.commit()
    out = []
    for it in analysis.get("action_items") or []:
        text = str(it.get("text") or "").strip()
        if not text or float(it.get("confidence") or 0) < min_confidence or it.get("kind") == "event":
            continue
        if it.get("owner") in ("them", "both"):
            direction = "waiting_on_them"
        elif it.get("kind") == "reply":
            direction = "waiting_on_me"
        else:
            continue
        loop_id = open_loop(user, direction=direction, source="call", source_id=call["id"],
                            source_key=_item_key(call["id"], text), who=who, title=text,
                            detail=it.get("evidence") or "", deadline=it.get("due_date"), app="Phone",
                            opened_at=when, now=now)
        if loop_id:
            out.append(loop_id)
    return out


# --- Closing ----------------------------------------------------------------------------

def _emit(user: User, name: str, row: Mapping[str, Any]) -> None:
    events.emit(name, user, **event_data(row))


def event_data(row: Mapping[str, Any]) -> Dict[str, Any]:
    """``phone.loop.opened`` / ``phone.loop.closed``'s data of a loop row."""
    return {"loop_id": row["id"], "direction": row["direction"], "source": row["source"],
            "person": row["who"], "person_id": row["person_id"] or "", "title": row["title"],
            "deadline": row["deadline"] or "", "state": row["state"], "closed_by": row["closed_by"] or ""}


def _candidates(conn, user: User, direction: str, after: datetime.datetime,
                exclude_source_id: str) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM phone_loops WHERE user_id = ? AND direction = ? AND state IN ('open', 'snoozed') "
        "AND opened_at <= ? AND source_id != ?", (user.id, direction, _utc(after), exclude_source_id)).fetchall()]


def _under_name(user: User, row: Mapping[str, Any], who: Party, name: str) -> bool:
    """A loop of no known chat that only its name (the phone's notification has no more) ties to the chat of ``who``,
    which is called ``name``: enough to close it, not to answer in it."""
    return bool(name) and not row["chat_id"] and parties.same(row, Party(who_key=norm_name(name))) \
        and not (row["person_id"] and parties.not_theirs(user, row["person_id"], who.phone))


def close_matching(user: User, who: Party, *, direction: str, closed_by: str, after: datetime.datetime,
                   exclude_source_id: str = "", name: str = "", sources: Sequence[str] = SOURCES,
                   now: Optional[datetime.datetime] = None) -> int:
    """Close ``user``'s open loops with ``who`` in ``direction`` (of these ``sources``) opened before ``after``
    (deleted when they never showed); with ``name``, also those :func:`_under_name`. Returns how many."""
    if not who:
        return 0
    stamp = _utc(_now(now))
    closed: List[Dict[str, Any]] = []
    with connection() as conn:
        for r in _candidates(conn, user, direction, after, exclude_source_id):
            if r["source"] not in sources or not parties.same(r, who) and not _under_name(user, r, who, name):
                continue
            if r["show_at"] > stamp:
                # scoped: r came from _candidates (user_id = ?)
                conn.execute("DELETE FROM phone_loops WHERE id = ?", (r["id"],))
                continue
            # scoped: r came from _candidates (user_id = ?)
            conn.execute("UPDATE phone_loops SET state = 'done', closed_by = ?, closed_at = ?, proposal = '', "
                         "snoozed_until = NULL, updated_at = ? WHERE id = ?", (closed_by, stamp, stamp, r["id"]))
            closed.append({**r, "state": "done", "closed_by": closed_by})
        conn.commit()
    for r in closed:
        if r.get("shown_at"):
            _emit(user, "phone.loop.closed", r)
    return len(closed)


def close_one(user: User, loop_id: str, closed_by: str, now: Optional[datetime.datetime] = None) -> bool:
    """Close ``user``'s loop ``loop_id`` as answered; False when it was closed already (nothing is announced twice)."""
    stamp = _utc(_now(now))
    with connection() as conn:
        done = conn.execute("UPDATE phone_loops SET state = 'done', closed_by = ?, closed_at = ?, proposal = '', "
                            "snoozed_until = NULL, updated_at = ? WHERE id = ? AND user_id = ? "
                            "AND state IN ('open', 'snoozed')", (closed_by, stamp, stamp, loop_id, user.id)).rowcount
        conn.commit()
        row = _row(conn, user, loop_id)
    if done and row and row["shown_at"]:
        _emit(user, "phone.loop.closed", row)
    return bool(done)


def promises(user: User) -> List[Dict[str, Any]]:
    """What ``user`` said on a call they would do and is still open, as the add-on that notices things done
    (``task_evidence``) compares it with what happens: who it is about is in its words, often not the one on the call."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM phone_loops WHERE user_id = ? AND source = 'call' AND direction = 'waiting_on_me' "
                            "AND state IN ('open', 'snoozed') ORDER BY opened_at DESC LIMIT 30", (user.id,)).fetchall()
    return [{"id": r["id"], "title": r["title"], "due_date": r["deadline"], "created_at": r["opened_at"],
             "description": f"Said on a call with {r['who']}" + (f": {r['detail']}" if r["detail"] else "")} for r in rows]


def promise_kept(user: User, loop_id: str, sure: bool, why: str, now: Optional[datetime.datetime] = None) -> bool:
    """Something ``user`` did shows a promise of :func:`promises` kept: it closes, or (not ``sure``) asks "done?"."""
    now = _now(now)
    if sure:
        return close_one(user, loop_id, "reply", now)
    with connection() as conn:
        n = conn.execute("UPDATE phone_loops SET proposal = ?, updated_at = ? WHERE id = ? AND user_id = ? AND proposal = '' "
                         "AND state IN ('open', 'snoozed')", (_clip(why, 120), _utc(now), loop_id, user.id)).rowcount
        conn.commit()
    return bool(n)


def answered(user: User, n: Mapping[str, Any], now: Optional[datetime.datetime] = None) -> None:
    """``user`` answered the notification ``n`` with its own button: the questions of that person's chat close."""
    now = _now(now)
    if not n["is_group"] and n["sender"]:
        close_matching(user, _chat_party(user, n), direction="waiting_on_me", closed_by="reply", after=now, sources=CHAT_SOURCES, now=now)
    for row in _of_notifications(user, [n["id"]]):
        close_one(user, row["id"], "reply", now)


def _of_notifications(user: User, ids: Sequence[str]) -> List[Dict[str, Any]]:
    """``user``'s open (or snoozed) questions that came with these notifications."""
    if not ids:
        return []
    with connection() as conn:
        rows = conn.execute(f"SELECT * FROM phone_loops WHERE user_id = ? AND direction = 'waiting_on_me' AND state IN ('open', 'snoozed') "
                            f"AND source IN ({','.join('?' * len(CHAT_SOURCES))}) AND source_id IN (SELECT value FROM json_each(?))",
                            (user.id, *CHAT_SOURCES, json.dumps(list(ids)))).fetchall()
    return [dict(r) for r in rows]


def dismiss_with(user: User, ids: Sequence[str], now: Optional[datetime.datetime] = None) -> Callable[[], None]:
    """``user`` dismissed these notifications: the questions they opened go with them. Returns what brings those back."""
    stamp, rows = _utc(_now(now)), _of_notifications(user, ids)
    with connection() as conn:
        for r in rows:
            conn.execute("UPDATE phone_loops SET state = 'dismissed', closed_by = 'you', closed_at = ?, snoozed_until = NULL, "
                         "proposal = '', updated_at = ? WHERE id = ? AND user_id = ?", (stamp, stamp, r["id"], user.id))
        conn.commit()
    for r in rows:
        if r["shown_at"]:
            _emit(user, "phone.loop.closed", {**r, "state": "dismissed", "closed_by": "you"})

    def back() -> None:
        for r in rows:
            _restore_fields(user, r["id"], r)
    return back


def propose_matching(user: User, who: Party, reason: str, *, after: datetime.datetime, direction: str = "waiting_on_them",
                     exclude_source_id: str = "", now: Optional[datetime.datetime] = None) -> int:
    """Ask "done?" on ``user``'s loops with ``who`` in ``direction`` opened before ``after``."""
    if not who:
        return 0
    stamp = _utc(_now(now))
    n = 0
    with connection() as conn:
        for r in _candidates(conn, user, direction, after, exclude_source_id):
            if parties.same(r, who) and not r["proposal"]:
                # scoped: r came from _candidates (user_id = ?)
                conn.execute("UPDATE phone_loops SET proposal = ?, updated_at = ? WHERE id = ?",
                             (_clip(reason, 120), stamp, r["id"]))
                n += 1
        conn.commit()
    return n


def _remember(key: Tuple[str, str], at: datetime.datetime) -> None:
    at = max(at, _wrote.pop(key, at))
    _wrote[key] = at  # the newest last, so the oldest is the one forgotten
    while len(_wrote) > WROTE_KEPT:
        del _wrote[next(iter(_wrote))]


def on_own_message(user: User, chat: str, chat_id: str, is_group: bool, at: Optional[str] = None,
                   now: Optional[datetime.datetime] = None) -> int:
    """The user wrote in a chat (WhatsApp through WAHA) ``at`` a time (default now): what was asked there before it is
    answered, so their waiting_on_me loops with that person close, and a question still being judged opens none. A
    promise made on a call is not kept by any message: it only gets "done?". Group chats close nothing (who the answer
    is for is unknown)."""
    if is_group:
        return 0
    now = _now(now)
    wrote = min(_parse(at) or now, now)  # not when Dana heard: they may have asked in between
    if chat_id:
        _remember((user.id, chat_id), wrote)
    who = parties.of_chat(user, "whatsapp", chat_id, chat)
    propose_matching(user, who, f"You wrote to {who.who or chat} after this", after=wrote, direction="waiting_on_me", now=now)
    return close_matching(user, who, direction="waiting_on_me", closed_by="reply", after=wrote, name=chat,
                          sources=(*CHAT_SOURCES, "missed_call"), now=now)


def reacted(user: User, message_id: Any) -> bool:
    """Whether the user put a reaction on the message, as far as Dana heard since it started."""
    return (user.id, draft_block.message_key(message_id)) in _wrote


def on_own_reaction(user: User, message_id: str, now: Optional[datetime.datetime] = None) -> int:
    """The user put a reaction on a WhatsApp message: the question it asked is answered, and nothing else of that person's."""
    key, now = draft_block.message_key(message_id), _now(now)
    if not key:
        return 0
    _remember((user.id, key), now)
    with connection() as conn:
        rows = [dict(r) for r in conn.execute("SELECT id, show_at FROM phone_loops WHERE user_id = ? AND channel = 'whatsapp' AND message_id = ? "
                                              "AND direction = 'waiting_on_me' AND state IN ('open', 'snoozed')", (user.id, key)).fetchall()]
        for r in rows:
            if r["show_at"] > _utc(now):  # it never showed
                # scoped: r is the user's (user_id = ? above)
                conn.execute("DELETE FROM phone_loops WHERE id = ?", (r["id"],))
        conn.commit()
    return sum(1 for r in rows if r["show_at"] <= _utc(now) and close_one(user, r["id"], "reply", now)) \
        + sum(1 for r in rows if r["show_at"] > _utc(now))


def on_call(user: User, call: Mapping[str, Any], now: Optional[datetime.datetime] = None) -> Dict[str, int]:
    """A call with someone was analysed: the user's waiting_on_me loops with them close,
    what the user waits for from them is proposed as done (not from this call itself)."""
    now = _now(now)
    when = call.get("when") if isinstance(call.get("when"), datetime.datetime) else _parse(call.get("call_timestamp"))
    when = (when or now)
    if when.tzinfo is None:
        when = when.replace(tzinfo=clock.get_timezone())
    who = parties.party(user, call.get("contact") or "", call.get("phone_number") or "", call.get("person_id") or "")
    closed = close_matching(user, who, direction="waiting_on_me", closed_by="call", after=when,
                            exclude_source_id=call["id"], now=now)
    proposed = propose_matching(user, who, f"You spoke with {who.who} on {when.strftime('%d/%m')}", after=when,
                                exclude_source_id=call["id"], now=now)
    return {"closed": closed, "proposed": proposed}


# --- Acting -----------------------------------------------------------------------------

_SAVED = ("state", "closed_by", "closed_at", "snoozed_until", "fresh_from", "proposal", "updated_at")


def _restore_fields(user: User, loop_id: str, before: Dict[str, Any]) -> None:
    with connection() as conn:
        conn.execute(f"UPDATE phone_loops SET {', '.join(f'{c} = ?' for c in _SAVED)} WHERE id = ? AND user_id = ?",
                     (*(before[c] for c in _SAVED), loop_id, user.id))
        conn.commit()


def _snooze_until(args: Mapping[str, Any], now: datetime.datetime) -> datetime.datetime:
    if args.get("minutes") is not None:
        try:
            m = float(args["minutes"])
        except (TypeError, ValueError):
            raise ValueError("minutes must be a number")
        if m <= 0:
            raise ValueError("minutes must be positive")
        return now + datetime.timedelta(minutes=m)
    if args.get("until"):
        until = _parse(args["until"])
        if not until or until <= now:
            raise ValueError("until must be a time in the future")
        return until
    return (now + datetime.timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)


def act(user: User, loop_id: str, action: str, args: Optional[Mapping[str, Any]] = None,
        now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
    """Act on ``user``'s loop: ``done``, ``dismiss``, ``snooze`` (``minutes`` / ``until``;
    default tomorrow 08:00), ``restore`` / ``reopen`` (back to open), ``keep`` (not done:
    clears a "done?"). Returns ``{loop, message, undo_id}``.

    Raises:
        LookupError: not their loop (or not shown yet).
        ValueError: an unknown action or bad time.
    """
    args = args or {}
    now = _now(now)
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
    stamp = _utc(now)
    with connection() as conn:
        r = _row(conn, user, loop_id)
        if not r or r["show_at"] > stamp:
            raise LookupError("Loop not found")
        before = {c: r[c] for c in _SAVED}
        if action in ("done", "dismiss"):
            sets = {"state": "done" if action == "done" else "dismissed", "closed_by": "you", "closed_at": stamp,
                    "snoozed_until": None, "proposal": ""}
            message = "Done" if action == "done" else "Dismissed"
        elif action == "snooze":
            until = _snooze_until(args, now)
            sets = {"state": "snoozed", "snoozed_until": _utc(until), "closed_by": "", "closed_at": None}
            message = f"Snoozed until {until.astimezone(clock.get_timezone()).strftime('%a %H:%M')}"
        elif action == "keep":
            sets = {"proposal": ""}
            message = "Kept open"
        else:
            sets = {"state": "open", "closed_by": "", "closed_at": None, "snoozed_until": None, "proposal": "", "fresh_from": stamp}
            message = "Back in your loops"
            if r["closed_by"] == "reply":  # answered already: no answer is prepared (nor the loop closed) for it again
                sets.update(draft="", draft_for=r["message_id"])
        sets["updated_at"] = stamp
        conn.execute(f"UPDATE phone_loops SET {', '.join(f'{c} = ?' for c in sets)} WHERE id = ? AND user_id = ?",
                     (*sets.values(), loop_id, user.id))
        conn.commit()
        after = _row(conn, user, loop_id) or r
    if before["state"] in ("open", "snoozed") and after["state"] in ("done", "dismissed") and after["shown_at"]:
        _emit(user, "phone.loop.closed", after)
    undo_id = undo.record(f"{message}: {r['title']}", lambda: _restore_fields(user, loop_id, before),
                          source="loops.act")
    return {"loop": to_api(after), "message": message, "undo_id": undo_id}


# --- The tick ---------------------------------------------------------------------------

async def tick(user: User, now: Optional[datetime.datetime] = None,
               nudge: Optional[Any] = None) -> Dict[str, int]:
    """``user``'s loops over time: snoozed ones back, ``phone.loop.opened`` for those that
    showed, the one word at a deadline (``nudge(user, row)``, awaited; default :func:`_say_due`),
    old open ones to the dismissed list. Returns what it did."""
    now = _now(now)
    stamp = _utc(now)
    out = {"woke": 0, "shown": 0, "nudged": 0, "expired": 0}
    with connection() as conn:
        out["woke"] = conn.execute(
            "UPDATE phone_loops SET state = 'open', snoozed_until = NULL, fresh_from = ?, updated_at = ? WHERE user_id = ? "
            "AND state = 'snoozed' AND snoozed_until <= ?", (stamp, stamp, user.id, stamp)).rowcount
        shown = [dict(r) for r in conn.execute(
            "SELECT * FROM phone_loops WHERE user_id = ? AND state = 'open' AND shown_at IS NULL AND show_at <= ?",
            (user.id, stamp)).fetchall()]
        for r in shown:
            # scoped: r is the user's (user_id = ? above)
            conn.execute("UPDATE phone_loops SET shown_at = ? WHERE id = ?", (stamp, r["id"]))
        open_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM phone_loops WHERE user_id = ? AND state = 'open' AND show_at <= ?",
            (user.id, stamp)).fetchall()]
        conn.commit()
    for r in shown:
        _emit(user, "phone.loop.opened", r)
    out["shown"] = len(shown)
    expired: List[Dict[str, Any]] = []
    due: List[Dict[str, Any]] = []
    for r in open_rows:
        dl = deadline_moment(r["deadline"])
        # Brought back, or back from a snooze: its days count from then.
        opened = _parse(r["fresh_from"] or r["opened_at"]) or now
        if dl is not None:
            stale = now - dl > datetime.timedelta(days=DEADLINE_GRACE_DAYS) and now - opened > datetime.timedelta(days=EXPIRE_DAYS)
        else:
            stale = now - opened > datetime.timedelta(days=EXPIRE_DAYS)
        if stale:
            expired.append(r)
        elif dl is not None and dl <= now and not r["nudged_at"]:
            due.append(r)
    with connection() as conn:
        for r in expired:
            # scoped: r is the user's (user_id = ? above)
            conn.execute("UPDATE phone_loops SET state = 'dismissed', closed_by = 'expired', closed_at = ?, "
                         "updated_at = ? WHERE id = ?", (stamp, stamp, r["id"]))
        for r in due:
            # scoped: r is the user's (user_id = ? above); marked first: never a second nudge
            conn.execute("UPDATE phone_loops SET nudged_at = ? WHERE id = ?", (stamp, r["id"]))
        conn.commit()
    for r in expired:
        _emit(user, "phone.loop.closed", {**r, "state": "dismissed", "closed_by": "expired"})
    out["expired"] = len(expired)
    if NUDGE:
        for r in due:
            try:
                await (nudge or _say_due)(user, r)
                out["nudged"] += 1
            except Exception as e:
                logger.warning(f"Loop nudge failed for user {user.id}: {e}")
    return out


FROM = {"notification": "From a message", "chat": "From a message", "call": "From a call", "missed_call": "A missed call"}


async def _say_due(user: User, row: Mapping[str, Any]) -> None:
    head = "Waiting on you" if row["direction"] == "waiting_on_me" else f"Waiting on {row['who']}"
    due = "due now" if len(row["deadline"]) > 10 else "due today"
    await speak.say(user, speak.Say(
        "phone.loop_due", card=f"loop:{row['id']}", key=f"{row['id']}:{row['deadline']}", title=row["title"], text=f"{head}, {due}",
        why=FROM.get(row["source"], ""), by=last_moment(row["deadline"]), link=path(row["id"]), data={"id": row["id"]}))


def still_open(user: User, loop_id: str) -> bool:
    """Whether ``user``'s loop is open now (not answered, done, put off or gone)."""
    with connection() as conn:
        row = _row(conn, user, loop_id)
    return row is not None and row["state"] == "open"
