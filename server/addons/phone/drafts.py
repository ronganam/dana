"""Prepared answers (docs/notifications.md, "Prepared answers"): a question the user did not answer in a quarter of an
hour gets an answer in their own style, which they can change and send with one tap.

- :func:`prepare` (a job of its own, so the loops' tick never waits for it) writes them, one at a time, at most
  :data:`PER_DAY` a day: for an open loop of one person's chat that Dana can write in (``channel``, ``chat_id``), once
  for each newest message. It reads the chat first; the user answered there → the loop closes instead; they are still
  writing → later. An answer about a plan, a favour or a fact is told once (``phone.answer_ready``, :func:`_tell`), with
  the texts in the message, so it can be sent from the notification; the notification goes when the question closes.
- :func:`send` is the only way one leaves: the recipient is the loop's own chat and nothing else, the text is the one
  the user tapped Send on, and the chat is read again right before: an answer of theirs, a newer message, or (of a
  mail) another address than the one shown with it stops it.
  ``sent_at`` is set before anything leaves, so a second tap sends nothing, and cleared when it was surely not sent: when
  nobody knows (``MaybeSent``) it stays for :data:`STUCK`.
- :func:`redraft` writes another one.

The texts come from the add-on that knows how the user writes (``write_as_user``); without one, or with "Prepare
answers" off, nothing is read and nothing is written. The messaging add-ons read and send (``chat_thread``,
``send_text``), each for its own channel."""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from core import budget, cards, clock, notify, routine, signal_history, speak
from core.addons import DraftAsk, MaybeSent, helpers, registry, store
from core.db import get_db_connection
from core.users import User
from addons.people import store as people_store
from addons.phone import draft_block, loops, parties, push
from addons.phone.config import PREPARE_ANSWERS

logger = logging.getLogger(__name__)

WRITER, THREAD, SENDER, SENT, BUSY = "write_as_user", "chat_thread", "send_text", "draft_sent", "busy_between"
ACTIONS = ("send_draft", "redraft")
PER_DAY = 6
READ = 40                       # the latest messages read of a chat
READ_SECONDS = 25.0
WRITE_SECONDS = 60.0
SHOWN, OWN = 12, 16             # messages of the chat, and the user's own of those read, the writer gets
MAX_TEXT = 4000
STUCK = datetime.timedelta(minutes=10)  # a send nobody knows the end of (no answer in time, a restart): after this it can be sent again
MAX_DAYS = 3                    # dates of a message looked up in the calendar
NOTE_SPANS = 3                  # busy times of one day shown next to an answer
READY = "phone.answer_ready"
TOLD = ("plan", "favour", "fact")  # what an answer has to be about to be told; an opinion or a chat waits on the day
READ_TRIES = 2
INTENT = "Answer their last message."
ANOTHER = "Answer their last message, in other words than the obvious ones."
ME = "Me"

# (user id, loop id, message) → how often its chat could not be read
_unread: Dict[Tuple[str, str, str], int] = {}
# Answers being written after a notification's button (kept, or the loop would drop them)
_writing: Set[asyncio.Task] = set()
# (user id, loop id) → when its chat is read again: they wrote a moment ago
_later: Dict[Tuple[str, str], datetime.datetime] = {}


# --- What a message names ---------------------------------------------------------------------

_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
             "יום שני": 0, "ביום שני": 0, "יום שלישי": 1, "ביום שלישי": 1, "יום רביעי": 2, "ביום רביעי": 2, "יום חמישי": 3, "חמישי": 3,
             "בחמישי": 3, "יום שישי": 4, "שישי": 4, "בשישי": 4, "שבת": 5, "בשבת": 5, "יום ראשון": 6, "ביום ראשון": 6}
_NEAR = {"today": 0, "tonight": 0, "this evening": 0, "היום": 0, "הערב": 0, "הלילה": 0, "tomorrow": 1, "מחר": 1, "למחר": 1,
         "day after tomorrow": 2, "מחרתיים": 2}
_MONTHS = {name: n for n, names in enumerate((
    "january jan ינואר", "february feb פברואר", "march mar מרץ", "april apr אפריל", "may מאי", "june jun יוני", "july jul יולי",
    "august aug אוגוסט", "september sep ספטמבר", "october oct אוקטובר", "november nov נובמבר", "december dec דצמבר"), 1)
    for name in names.split()}
_WORDS = re.compile(r"(?<!\w)(" + "|".join(sorted((*_WEEKDAYS, *_NEAR), key=len, reverse=True)) + r")(?!\w)", re.I)
_DIGITS = re.compile(r"(?<![\d./:])(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?(?![\d:])")
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_NAMED = re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?[בל]?({_MONTH})(?!\w)|(?<!\w)({_MONTH})\s+(\d{{1,2}})(?!\d)", re.I)


def named_days(text: str, base: datetime.date) -> List[datetime.date]:
    """The days ``text``, written on ``base``, names ("tomorrow", "Friday", "25/12", "3 May"; Hebrew too), in order."""
    out: List[datetime.date] = []

    def add(day: int, month: int, year: int = 0) -> None:
        try:
            found = datetime.date(year + 2000 if 0 < year < 100 else year or base.year, month, day)
            if not year and found < base:
                found = found.replace(year=base.year + 1)
        except ValueError:
            return
        out.append(found)

    for m in _WORDS.finditer(text):
        word = " ".join(m.group(1).lower().split())
        ahead = _NEAR[word] if word in _NEAR else (_WEEKDAYS[word] - base.weekday()) % 7
        out.append(base + datetime.timedelta(days=ahead))
    for m in _DIGITS.finditer(text):
        add(int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    for m in _NAMED.finditer(text):
        day, month = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        add(int(day), _MONTHS[month.lower()])
    return sorted(dict.fromkeys(out))


Span = Tuple[datetime.datetime, datetime.datetime]
# "Where are you", "are you home", "are you coming": then where the user is answers it.
_WHERE = re.compile(r"(?<!\w)(where|home|office|at work|coming|arriv\w*|on (?:the|your) way|left|איפה|[בה]?בית|הביתה|[במ]?משרד|[בם]?עבודה|"
                    r"מגיע\w*|הגעת\w*|יצאת\w*|בדרך)(?!\w)", re.I)


def _days(asked: Sequence[Mapping[str, Any]], now: datetime.datetime) -> List[datetime.date]:
    """The days ahead the messages name, at most :data:`MAX_DAYS`."""
    days: List[datetime.date] = []
    for m in asked:
        at = loops._parse(m.get("at")) or now
        days += named_days(str(m.get("text") or ""), at.astimezone(now.tzinfo).date())
    return [d for d in dict.fromkeys(days) if d >= now.date()][:MAX_DAYS]


def _bounds(day: datetime.date, now: datetime.datetime) -> Span:
    """``day`` as two moments, today's from now on."""
    start = datetime.datetime.combine(day, datetime.time(), tzinfo=now.tzinfo)
    return max(start, now), start + datetime.timedelta(days=1)


async def _busy(user: User, days: Sequence[datetime.date], now: datetime.datetime) -> Dict[datetime.date, List[Span]]:
    """When the calendar says ``user`` is busy on each of ``days``; a day it could not tell is left out."""
    out: Dict[datetime.date, List[Span]] = {}
    for day in days:
        _, spans = await registry.answer(BUSY, user, *_bounds(day, now))
        if spans is not None:
            out[day] = list(spans)
    return out


def _span(a: datetime.datetime, b: datetime.datetime, day: datetime.date, now: datetime.datetime) -> Tuple[str, str]:
    start, end = _bounds(day, now)
    return max(a, start).strftime("%H:%M"), "midnight" if b >= end else b.strftime("%H:%M")


def _busy_words(day: datetime.date, spans: Sequence[Span], now: datetime.datetime) -> str:
    """One sentence for the writer on when they are busy on ``day``; times only."""
    name = f"{day.strftime('%A')} {day.day} {day.strftime('%B')}"
    start, end = _bounds(day, now)
    if not spans:
        return f"{name}: nothing in the calendar{' for the rest of the day' if day == now.date() else ''}."
    if spans[0][0] <= start and spans[-1][1] >= end and len(spans) == 1:
        return f"{name}: busy all day by the calendar."
    said = ", ".join(" to ".join(_span(a, b, day, now)) for a, b in spans)
    return f"{name}: busy {said} by the calendar, nothing else in it."


async def _note(user: User, busy: Mapping[datetime.date, Sequence[Span]], now: datetime.datetime) -> str:
    """What the user sees next to the answer: what they have on the days asked about, by name. The writer never gets it."""
    lines = []
    for day, spans in busy.items():
        name = {0: "Today", 1: "Tomorrow"}.get((day - now.date()).days, f"{day.strftime('%a')} {day.day} {day.strftime('%b')}")
        if not spans:
            lines.append(f"{name}: nothing in your calendar" + (" from now on" if day == now.date() else ""))
            continue
        hook = registry.provider("events_between", user)
        try:
            found = (await hook.func(user, *_bounds(day, now)) or []) if hook is not None else []
        except Exception as e:  # the times are known without the names
            logger.info(f"Prepared answers: events of user {user.id} not read: {type(e).__name__}")
            found = []
        parts = []
        for a, b in spans[:NOTE_SPANS]:
            named = [e["title"] for e in found if not e["all_day"] and not e.get("free")
                     and (loops._parse(e["start"]) or b) < b and (loops._parse(e["end"]) or a) > a]
            names, times = ", ".join(helpers.one_line(t) for t in dict.fromkeys(named)), "–".join(_span(a, b, day, now))
            parts.append(f"{times} {names}" if names else f"busy {times}")
        more = f" and {len(spans) - NOTE_SPANS} more" if len(spans) > NOTE_SPANS else ""
        lines.append(f"{name}: {'; '.join(parts)}{more}")
    return "\n".join(cards.clip(x, 200) for x in lines)


def _place(user: User, now: datetime.datetime) -> str:
    """Where ``user`` is by their phone's last sign of it today, as a fact; "" when it says nothing."""
    seen = signal_history.transitions(user, ["location"], now - datetime.timedelta(hours=16), now)
    if not seen or not seen[-1].zone:
        return ""
    last, at = seen[-1], seen[-1].at.astimezone(now.tzinfo).strftime("%H:%M")
    return f"They are at {last.zone} (a place of theirs), since {at}." if last.action == "arrive" else f"They left {last.zone} (a place of theirs) at {at}."


def facts(user: User, contact: parties.Contact, asked: Sequence[Mapping[str, Any]], busy: Mapping[datetime.date, Sequence[Span]],
          now: datetime.datetime) -> List[str]:
    """What the writer may use besides the chat: when the user is ``busy`` (never with what), where they are when that is
    asked, and who the person is to them. Nothing of it for somebody the user does not know: they only say who they are."""
    out: List[str] = []
    if not contact.known:
        return out
    if contact.person_id:
        with get_db_connection() as conn:
            person = people_store.row(conn, user, contact.person_id)
        if person is not None and person["relation"]:
            out.append(f"Who {contact.who} is to them: {person['relation']}.")
    times = [_busy_words(day, spans, now) for day, spans in busy.items()]
    if any(_WHERE.search(str(m.get("text") or "")) for m in asked):
        times.append(_place(user, now))
    times = [t for t in times if t]
    if times:
        out += [f"It is {now.strftime('%A')} {now.day} {now.strftime('%B')}, {now.strftime('%H:%M')} now.", *times]
    return out


# --- The chat ---------------------------------------------------------------------------------

def _of_channel(key: str, user: User, channel: str) -> Optional[Any]:
    return next((h.func for h in registry.providers(key, user) if registry.source_of(h) == channel), None)


async def _read(user: User, row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The loop's own chat now: ``{name, messages}``, or None when it could not be read (or another one was)."""
    read = _of_channel(THREAD, user, row["channel"])
    if read is None:
        return None
    try:
        found = await asyncio.wait_for(read(user, row["chat_id"], READ), READ_SECONDS)
    except Exception as e:
        logger.info(f"Prepared answers: a {row['channel']} chat of user {user.id} not read: {type(e).__name__}")
        return None
    if not found or str(found.get("to_key")) != row["chat_id"] or not found.get("messages"):
        return None
    return found


def _after(messages: Sequence[Mapping[str, Any]], message_id: str, at: Any) -> List[Mapping[str, Any]]:
    """The messages after ``message_id``; when it is not among them, those after the time ``at``."""
    for i in range(len(messages) - 1, -1, -1):
        if message_id and draft_block.message_key(messages[i]["id"]) == message_id:
            return list(messages[i + 1:])
    since = loops._parse(at)
    return [m for m in messages if since is None or (loops._parse(m.get("at")) or since) > since]


def _answered(messages: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]) -> bool:
    """The user wrote in the chat after what they were asked (or nobody wrote after them)."""
    return bool(messages[-1]["from_me"] or any(m["from_me"] for m in after))


def _asked(messages: Sequence[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """What they wrote since the user last did."""
    out: List[Mapping[str, Any]] = []
    for m in reversed(messages):
        if m["from_me"]:
            break
        out.append(m)
    return out[::-1]


def _contact(user: User, row: Mapping[str, Any], found: Mapping[str, Any]) -> parties.Contact:
    return parties.contact(user, row["channel"], row["chat_id"], str(found.get("name") or ""))


def _to(user: User, row: Mapping[str, Any], found: Mapping[str, Any]) -> str:
    """Whom an answer goes to: a mail's address with its name; the chat's other side as the user knows them, else by the
    name they chose, said to be that (:attr:`parties.Contact.who`)."""
    if found.get("address"):
        return str(found.get("name") or found["address"])
    c = _contact(user, row, found)
    if c.own or c.called or not row["who"]:
        return c.who
    return row["who"] if c.number in row["who"] else f"{row['who']} (+{c.number})"


# --- Rows -------------------------------------------------------------------------------------

def enabled(user: User) -> bool:
    """``user`` has "Prepare answers" on, and an add-on that writes as them."""
    conn = store.get(user, "phone")
    return bool(conn is not None and conn.settings.get(PREPARE_ANSWERS) is not False and registry.provider(WRITER, user))


def _day(at: Any) -> Optional[datetime.date]:
    when = loops._parse(at)
    return routine.day_of(when.astimezone(clock.get_timezone())) if when else None


def made_today(user: User, now: datetime.datetime) -> int:
    """How many answers Dana wrote by herself for ``user`` today (the day turns at 04:00)."""
    since = loops._utc(now - datetime.timedelta(days=2))
    with get_db_connection() as conn:
        rows = conn.execute("SELECT draft_at, draft_count FROM phone_loops WHERE user_id = ? AND draft_at > ?",
                            (user.id, since)).fetchall()
    return sum(r["draft_count"] for r in rows if _day(r["draft_at"]) == routine.day_of(now))


def _waiting(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    """``user``'s shown, open loops with a chat to answer in and no answer tried for their newest message."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM phone_loops WHERE user_id = ? AND state = 'open' AND direction = 'waiting_on_me' "
                            "AND shown_at IS NOT NULL AND show_at <= ? AND channel != '' AND chat_id != '' AND sent_at IS NULL "
                            "AND (draft_for IS NULL OR draft_for != message_id) ORDER BY opened_at DESC",
                            (user.id, loops._utc(now))).fetchall()
    return [dict(r) for r in rows if not draft_block.is_group(r["channel"], r["chat_id"])]


def ready(user: User) -> int:
    """How many of ``user``'s open questions have an answer ready to send."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM phone_loops WHERE user_id = ? AND state = 'open' "
                            "AND COALESCE(draft, '') != ''",
                            (user.id,)).fetchall()
    return sum(1 for r in rows if draft_block.ready(r))


def _set(user: User, loop_id: str, **values: Any) -> None:
    with get_db_connection() as conn:
        # scoped: the user's own loop
        conn.execute(f"UPDATE phone_loops SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ? AND user_id = ?",
                     (*values.values(), loop_id, user.id))
        conn.commit()


def _loop(user: User, loop_id: str, now: datetime.datetime) -> Dict[str, Any]:
    """``user``'s shown loop with a chat to answer in. Raises ActError when there is none, or it is closed."""
    with get_db_connection() as conn:
        row = loops._row(conn, user, loop_id)
    if row is None or row["show_at"] > loops._utc(now):
        raise cards.ActError("This question is gone.", 404)
    if row["state"] == "done" and row["closed_by"] == "reply":
        raise cards.ActError(f"You already answered {row['who']}.", 409, "answered")
    if row["state"] not in ("open", "snoozed"):
        raise cards.ActError("This question is closed.", 409)
    if not row["channel"] or not row["chat_id"] or draft_block.is_group(row["channel"], row["chat_id"]):
        raise cards.ActError("There is no chat to send this answer in.", 409)
    return row


# --- Writing ---------------------------------------------------------------------------------

async def _write(user: User, row: Mapping[str, Any], found: Mapping[str, Any], now: datetime.datetime,
                 intent: str, by_itself: int = 0) -> Optional[Dict[str, Any]]:
    """An answer to what the chat says now, stored on the loop; None (what was there stays) when none came out.
    ``by_itself``: 1 for one Dana writes unasked, which counts in the day's :data:`PER_DAY`."""
    messages = found["messages"]
    asked = _asked(messages)
    to = _to(user, row, found)
    newest = draft_block.message_key(messages[-1]["id"])
    contact, named = _contact(user, row, found), _days(asked, now)
    # A question that names no day ("are you coming?", "when can we talk?") is mostly about today.
    busy = await _busy(user, named or ([now.date()] if any("?" in str(m.get("text") or "") for m in asked) else []), now)
    draft = await registry.provider(WRITER, user).func(user, DraftAsk(
        row["channel"], to, row["chat_id"], intent,
        thread=tuple((ME if m["from_me"] else m["sender"] or to, m["text"]) for m in messages[-SHOWN:]),
        own=tuple(m["text"] for m in messages if m["from_me"])[-OWN:], facts=tuple(facts(user, contact, asked, busy, now))))
    if draft is None or not draft.options:
        return None
    text = json.dumps({"id": draft.id, "to": to, "address": found.get("address") or "", "options": [{"label": o.label, "text": o.text} for o in draft.options],
                       "missing": list(draft.missing), "about": draft.about, "days": [d.isoformat() for d in named],
                       "note": await _note(user, busy, now) if named or draft.about == "plan" else ""}, ensure_ascii=False)
    # Only while the loop is as it was when this began: a newer question gets an answer of its own.
    with get_db_connection() as conn:
        kept = conn.execute("UPDATE phone_loops SET draft = ?, draft_at = ?, draft_count = ?, draft_for = ?, message_id = ?, "
                            "detail = ? "
                            "WHERE id = ? AND user_id = ? AND message_id = ? AND chat_id = ? AND sent_at IS NULL "
                            "AND state IN ('open', 'snoozed')",
                            (text, loops._utc(now), _count(row, now) + by_itself, newest, newest, _detail(row, newest, asked), row["id"], user.id,
                             row["message_id"], row["chat_id"])).rowcount
        conn.commit()
        return draft_block.block(loops._row(conn, user, row["id"])) if kept else None


def _count(row: Mapping[str, Any], now: datetime.datetime) -> int:
    """How many answers of the loop ``row`` were written unasked today."""
    return row["draft_count"] if _day(row["draft_at"]) == routine.day_of(now) else 0


def _detail(row: Mapping[str, Any], newest: str, asked: Sequence[Mapping[str, Any]]) -> str:
    """What the loop shows as their message: as it was, or everything unanswered once they wrote more."""
    return row["detail"] if newest == row["message_id"] or not asked else loops._clip("\n".join(m["text"] for m in asked))


async def prepare(user: User, now: Optional[datetime.datetime] = None) -> int:
    """Write the answers that are due for ``user`` (module docstring); how many were written."""
    now = now or clock.now()
    with get_db_connection() as conn:
        # Interrupted between marking and sending: whether it left is told by the chat, read before every send.
        conn.execute("UPDATE phone_loops SET sent_at = NULL WHERE user_id = ? AND state IN ('open', 'snoozed') AND sent_at < ? "
                     "AND closed_at IS NULL", (user.id, loops._utc(now - STUCK)))
        conn.commit()
    if not enabled(user):
        draft_block.forget_all(user)
        return 0
    made = 0
    for key in [k for k, at in _later.items() if at <= now]:
        del _later[key]
    for row in _waiting(user, now):
        if (user.id, row["id"]) in _later:
            continue
        if budget.paused() or made_today(user, now) >= PER_DAY:
            break
        try:
            made += await _prepare_one(user, row, now)
        except Exception:
            logger.exception(f"Prepared answers: one of user {user.id} failed")
            _set(user, row["id"], draft="", draft_for=row["message_id"])
    return made


async def _prepare_one(user: User, row: Mapping[str, Any], now: datetime.datetime) -> bool:
    found = await _read(user, row)
    if found is None:
        key = (user.id, row["id"], row["message_id"])
        _unread[key] = _unread.get(key, 0) + 1
        if _unread[key] >= READ_TRIES:
            del _unread[key]
            _set(user, row["id"], draft="", draft_for=row["message_id"])
        return False
    if _answered(found["messages"], _after(found["messages"], row["message_id"], row["opened_at"])):
        loops.close_one(user, row["id"], "reply", now)
        _set(user, row["id"], draft="", draft_for=row["message_id"])
        return False
    newest = loops._parse(found["messages"][-1].get("at"))
    wait = min(loops.ASK_AFTER, loops._parse(row["show_at"]) - loops._parse(row["opened_at"]))
    if newest is not None and newest + wait > now:  # they wrote again: the user may be answering right now
        _later[(user.id, row["id"])] = newest + wait
        return False
    # Counted before it is asked for: what never comes back is not asked for again and again.
    _set(user, row["id"], draft="", draft_at=loops._utc(now), draft_count=_count(row, now) + 1)
    if await asyncio.wait_for(_write(user, row, found, now, INTENT, by_itself=1), WRITE_SECONDS) is not None:
        try:
            if any(loops.reacted(user, m["id"]) for m in _asked(found["messages"])):
                return True  # they saw it: the answer waits on the day, a word about it would only repeat what they know
            await _tell(user, row["id"], now)
        except Exception:
            logger.exception(f"Prepared answers: telling user {user.id} failed")
        return True
    _set(user, row["id"], draft_for=row["message_id"])  # tried for this message; a newer one is tried again
    if _told_with_answer(row):
        await loops._say_due(user, row)
    return False


def tag(loop_id: str) -> str:
    """The notification of the loop's answer."""
    return f"answer-{loop_id}"


async def _tell(user: User, loop_id: str, now: datetime.datetime) -> None:
    """Tell the user that somebody waits and what they could answer, once for each question (core/speak.py decides when)."""
    with get_db_connection() as conn:
        row = loops._row(conn, user, loop_id)
    block = draft_block.block(row) if row else None
    if block is None:
        return
    d = cards.loads(row["draft"], {})
    if speak.told(user, READY, loop_id):  # told about their earlier message: that notification has an old answer
        await clear(user, loop_id)
        return
    if d.get("about") not in TOLD and not _told_with_answer(row):
        return
    title = f"{helpers.one_line(block['to'])} is waiting for your answer"
    ready = [f"{o['label'] if o['label'] != 'Reply' else 'Answer'}: {o['text']}" for o in block["options"]]
    lines = [cards.clip(helpers.one_line(row["detail"]), 120), block["note"], *ready, *([f"You need to add: {', '.join(block['missing'])}"] if block["missing"] else [])]
    text = "\n".join(x for x in lines if x)
    data = {"title": title, "text": text, "tag": tag(loop_id), "channel": "messages", "open": "/loops"}
    # With something missing there is nothing to send by a tap; the user can still write their own from it.
    data["answer"] = {"loop_id": loop_id, "to": block["to"], "made_at": block["made_at"], "options": [] if block["missing"] else block["options"]}
    days = [x for x in d.get("days") or []]
    asked = loops._parse(row["opened_at"]) or now
    await speak.say(user, speak.Say(
        READY, key=f"{loop_id}:{row['message_id']}", title=title, text=row["detail"],
        why=f"Asked on {block['app']} at {asked.astimezone(clock.get_timezone()).strftime('%H:%M')}, not answered since",
        by=loops.last_moment(min(days)) if days else None, link="/loops", data={"id": loop_id, "made_at": block["made_at"]},
        message=notify.Message(text=f"{title}\n{text}", kind="notify", data=data)))


async def still_waits(user: User, loop_id: str, made_at: str) -> bool:
    """Whether the answer about to be told is still the one there, not sent, and the chat ends as it did ("never mind")."""
    with get_db_connection() as conn:
        row = loops._row(conn, user, loop_id)
    block = draft_block.block(row) if row and row["state"] == "open" else None
    if block is None or block["made_at"] != made_at:
        return False
    found = await _read(user, row)
    return found is None or not _after(found["messages"], row["draft_for"], row["draft_at"])


async def say_due(user: User, row: Mapping[str, Any]) -> None:
    """The word at a deadline; not for a question that shows with its deadline there already while its answer is being
    prepared: that is told with the answer (:func:`_tell`), or by :func:`_prepare_one` when none comes out."""
    if _told_with_answer(row) and row["draft_for"] != row["message_id"] and enabled(user):
        return
    await loops._say_due(user, row)


def _told_with_answer(row: Mapping[str, Any]) -> bool:
    due = loops.deadline_moment(row["deadline"])
    return bool(row["chat_id"] and row["direction"] == "waiting_on_me" and due and due <= loops._parse(row["show_at"]))


async def clear(user: User, loop_id: str) -> None:
    """The question is settled or changed: its notification goes from the user's phone."""
    if speak.told(user, READY, loop_id) and push.devices(user):
        await push.send(user, "notify_clear", {"tag": tag(loop_id)})


async def _again(user: User, row: Mapping[str, Any], found: Mapping[str, Any], now: datetime.datetime,
                 intent: str) -> Optional[Dict[str, Any]]:
    """An answer the user waits for (the monthly budget never holds it); None when none came in time."""
    try:
        with budget.user_started():
            return await asyncio.wait_for(_write(user, row, found, now, intent), WRITE_SECONDS)
    except Exception as e:
        logger.warning(f"Prepared answers: another one for user {user.id} failed: {type(e).__name__}: {e}")
        return None


# --- Acting ----------------------------------------------------------------------------------

async def act(user: User, action: str, args: Mapping[str, Any], now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
    """``send_draft {loop_id, text, made_at, brief?}`` / ``redraft {loop_id}`` of ``POST /api/now/act`` (docs/now.md)."""
    loop_id = str(args.get("loop_id") or "")
    if action == "redraft":
        return await redraft(user, loop_id, now)
    return await send(user, loop_id, args.get("text"), made_at=str(args.get("made_at") or ""), brief=args.get("brief") is True, now=now)


async def redraft(user: User, loop_id: str, now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
    """Write another answer for ``user``'s loop: ``{ok, message, block}``. Raises ActError; the one there stays then."""
    now = now or clock.now()
    row = _loop(user, loop_id, now)
    if not enabled(user):
        raise cards.ActError("Prepared answers are off. Turn them on in Add-ons, under Phone.", 409)
    found = await _checked(user, row, now)
    block = await _again(user, row, found, now, ANOTHER)
    if block is None:
        raise cards.ActError("No other answer came out now. Try again in a minute.", 503)
    return cards.result("Here is another one", block=block)


async def _checked(user: User, row: Mapping[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    """The loop's chat, when it could be read and the user has not answered in it (else the loop closes). Raises ActError."""
    found = await _read(user, row)
    if found is None:
        raise cards.ActError("The chat can't be read right now. Nothing was sent; try again in a minute.", 503)
    if _answered(found["messages"], _after(found["messages"], row["draft_for"] or row["message_id"],
                                           row["draft_at"] or row["opened_at"])):
        loops.close_one(user, row["id"], "reply", now)
        raise cards.ActError(f"You already answered {row['who']}.", 409, "answered")
    return found


async def _moved_on(user: User, row: Mapping[str, Any], found: Mapping[str, Any], now: datetime.datetime) -> cards.ActError:
    """They wrote more than the answer answers: a new one, or the same one again when none comes out, now that the user
    is told to read what is new."""
    to = _to(user, row, found)
    block = await _again(user, row, found, now, INTENT) if enabled(user) else None
    if block is None:
        newest = draft_block.message_key(found["messages"][-1]["id"])
        _set(user, row["id"], message_id=newest, draft_for=newest, draft_at=loops._utc(now), draft_count=_count(row, now),
             detail=_detail(row, newest, _asked(found["messages"])))
        with get_db_connection() as conn:
            block = draft_block.block(loops._row(conn, user, row["id"]))
    return cards.ActError(f"{to} wrote more. Read it before you send.", 409, "moved_on", block=block)


def _elsewhere(user: User, row: Mapping[str, Any], found: Mapping[str, Any], now: datetime.datetime) -> cards.ActError:
    """The answer would go to another address than the one shown with it: the same answer again, with the one it goes to."""
    draft = {**cards.loads(row["draft"], {}), "to": _to(user, row, found), "address": found.get("address") or ""}
    _set(user, row["id"], draft=json.dumps(draft, ensure_ascii=False), draft_at=loops._utc(now), draft_count=_count(row, now))
    with get_db_connection() as conn:
        block = draft_block.block(loops._row(conn, user, row["id"]))
    return cards.ActError(f"Nothing was sent: the answer goes to {draft['to']} now. Look, then send.", 409, "moved_on", block=block)


async def send(user: User, loop_id: str, text: Any, *, made_at: str = "", brief: bool = False,
               now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
    """Send ``text``, which the user read whole and tapped Send on, to the chat of their loop (module docstring).
    ``made_at``: the block's, which says which answer was on screen: without it, or with an older one's, nothing is sent.
    ``brief``: from a notification, which waits for a word and shows no new answer: that one is written afterwards.

    Raises:
        cards.ActError: nothing was sent, or it is not known to be, and why (409 ``answered`` / ``moved_on`` with the
            new ``block``; 503 when the chat or the app does not answer: the answer stays; 503 ``maybe_sent`` when nobody
            knows: the next tap does not send it either, for :data:`STUCK`).
    """
    now = now or clock.now()
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        raise cards.ActError("Write the answer first.")
    if len(text) > MAX_TEXT:
        raise cards.ActError(f"That is too long to send ({len(text):,} characters; at most {MAX_TEXT:,}).")
    row = _loop(user, loop_id, now)
    deliver = _of_channel(SENDER, user, row["channel"])
    if deliver is None:
        raise cards.ActError(f"{draft_block.CHANNELS[row['channel']]} is not connected, so nothing was sent.", 409)
    if not row["draft"]:
        raise cards.ActError("There is no prepared answer here any more.", 409)
    if not _claim(user, loop_id, now):
        raise cards.ActError("This is being sent, or it may have been. Look in the chat first.", 409)
    sending = False
    try:
        found = await _checked(user, row, now)
        moved = row["draft_for"] != row["message_id"] or bool(_after(found["messages"], row["draft_for"], row["draft_at"]))
        current = draft_block.block(row)
        other = current is not None and helpers.parse_time(made_at) != helpers.parse_time(current["made_at"])
        elsewhere = cards.loads(row["draft"], {}).get("address", "") != (found.get("address") or "")
        if not (moved or other or elsewhere):
            sending = True
            await deliver(user, row["chat_id"], text, reply_to="")
    except cards.ActError:
        _release(user, loop_id)
        raise
    except MaybeSent as e:
        raise cards.ActError(str(e), 503, "maybe_sent") from e
    except ValueError as e:
        _release(user, loop_id)
        raise cards.ActError(str(e), 503)
    except Exception as e:
        logger.exception(f"Prepared answers: one of user {user.id} not sent, as far as Dana knows")
        if sending:
            raise cards.ActError(str(MaybeSent()), 503, "maybe_sent") from e
        _release(user, loop_id)
        raise cards.ActError("It could not be sent. Try again in a minute.", 503) from e
    if moved or other or elsewhere:
        _release(user, loop_id)
        if moved:
            if brief:
                task = asyncio.create_task(_moved_on(user, row, found, now))
                _writing.add(task)
                task.add_done_callback(_writing.discard)
                raise cards.ActError(f"{_to(user, row, found)} wrote more. Read it before you send.", 409, "moved_on")
            raise await _moved_on(user, row, found, now)
        if elsewhere:
            raise _elsewhere(user, row, found, now)
        raise cards.ActError("There is a newer answer here. Read it before you send.", 409, "moved_on", block=current)
    return _done(user, row, text, now)


def _done(user: User, row: Mapping[str, Any], text: str, now: datetime.datetime) -> Dict[str, Any]:
    """The answer left: the loop closes (WhatsApp's own word of it may have closed it first) and the writer learns what
    was really sent. Nothing here may say it was not sent."""
    draft = cards.loads(row["draft"], {})
    try:
        loops.close_one(user, row["id"], "reply", now)
        _set(user, row["id"], draft="")  # sent: opened again, the question does not offer it again
        hook = registry.provider(SENT, user)
        if hook is not None and draft.get("id"):
            hook.func(user, draft["id"], text)
    except Exception:
        logger.exception(f"Prepared answers: after sending one of user {user.id}")
    return cards.result(f"Sent to {draft.get('to') or row['who']}", loop=loops.get_loop(user, row["id"], now))


def _claim(user: User, loop_id: str, now: datetime.datetime) -> bool:
    """Mark the answer as being sent; False when it is (or was) already."""
    with get_db_connection() as conn:
        mine = conn.execute("UPDATE phone_loops SET sent_at = ? WHERE id = ? AND user_id = ? AND sent_at IS NULL "
                            "AND state IN ('open', 'snoozed')", (loops._utc(now), loop_id, user.id)).rowcount
        conn.commit()
    return bool(mine)


def _release(user: User, loop_id: str) -> None:
    _set(user, loop_id, sent_at=None)
