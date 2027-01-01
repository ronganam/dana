"""Repeated asks become standing ones (docs/watches.md, "Repeated asks").

A cheap detector, no model: the user's own messages in their chats with Dana
(``thread_messages`` and their sessions' histories) of the last
:data:`WINDOW_DAYS`, reduced to their content words (:func:`words`: case,
punctuation, numbers, common words and Hebrew one-letter prefixes left out),
grouped by word overlap (at least :data:`MIN_SHARED` words and :data:`SIMILAR`
of the shorter ask's). A group asked on at least :data:`MIN_TIMES` different
days, within :data:`HOUR_SPREAD` minutes of its usual time of day, is a
repeated ask (one asked at any hour is a command, not something that comes at
a time). The user is offered it once, as a Now card: a repeating watch at the
usual hour (the median; weekly when every ask fell on one weekday, work days
when all on work days, else daily) whose request is their latest ask itself,
so the format they dictated is kept. Each offer is one ``watch_offers`` row
per user and intent (its words), kept with the answer: accepted (the watch
made from it), declined, or offered; declined and accepted offers stay listed
on the Watches page and can be changed (``GET`` / ``PATCH /api/watches/offers``).
"""

import asyncio
import datetime as dt
import json
import logging
import re
import statistics
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from core import clock, session
from core.db import connection
from core.users import User
from addons.watches import service, store
from addons.watches import spec as S

logger = logging.getLogger(__name__)

WINDOW_DAYS = 14
MIN_TIMES = 3
SIMILAR = 0.5
MIN_WORDS = 3
# Words every ask of a group shares (fewer: "turn on the light" and "turn off the light" are not one ask).
MIN_SHARED = 2
# The asks counted come within this many minutes of the group's median time of day.
HOUR_SPREAD = 120
# The hour a day of asks starts at (a late-night ask belongs with the evening's).
DAY_STARTS = 4 * 60
MAX_TEXT = 600
OFFERED, ACCEPTED, DECLINED = "offered", "accepted", "declined"
STATUSES = (OFFERED, ACCEPTED, DECLINED)
# Words that say nothing about what is asked (English and Hebrew).
STOP = frozenset("""
a an the and or but to of in on at for from with by is are was were be been it this that these those me my you your
please can could would will do does did i we us our what when where which who how hi hey thanks thank ok okay dana
just also again now today tomorrow yesterday some any all get give tell show send make let about up out
את של על עם אל זה זאת זו הוא היא הם הן אני אתה את אנחנו לי לך לו לה לנו שלי שלך מה מתי איפה איך למה כל גם רק עוד
יש אין היום מחר אתמול בבקשה תודה דנה אפשר תן תני תגיד תגידי תשלח תשלחי תעשה תעשי שוב עכשיו כמו או אם כי
""".split())
_HEB_PREFIX = re.compile(r"^[והבלמשכ](?=[֐-׿]{3,})")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass(frozen=True)
class Ask:
    """One of the user's messages: when (aware, local) and its text."""
    at: dt.datetime
    text: str


@dataclass(frozen=True)
class Repeated:
    """A repeated ask: its intent (sorted shared words), the asks (oldest first), the hour and cadence."""
    intent: str
    asks: Tuple[Ask, ...]
    hour: str
    every: str


def words(text: str) -> Set[str]:
    """The content words of an ask."""
    out = set()
    for w in _WORD.findall((text or "").casefold()):
        if w in STOP:
            continue
        w = _HEB_PREFIX.sub("", w)
        if len(w) > 1 and w not in STOP:
            out.add(w)
    return out


def _similar(a: Set[str], b: Set[str]) -> bool:
    """Two asks are one when they share :data:`MIN_SHARED` words and most of the shorter one's."""
    common = len(a & b)
    return common >= MIN_SHARED and common / min(len(a), len(b)) >= SIMILAR


def _minute(a: Ask) -> int:
    """Minutes into the day counted from :data:`DAY_STARTS` (so 23:50 and 00:20 are close)."""
    return (a.at.hour * 60 + a.at.minute - DAY_STARTS) % 1440


def _cadence(asks: Sequence[Ask]) -> str:
    days = {a.at.weekday() for a in asks}
    if len(days) == 1:
        return "weekly"
    return "weekdays" if days <= S.workweek() else "daily"


def detect(asks: Iterable[Ask], now: dt.datetime) -> List[Repeated]:
    """The repeated asks among ``asks`` of the last :data:`WINDOW_DAYS` (newest group first)."""
    since = now - dt.timedelta(days=WINDOW_DAYS)
    recent = sorted((a for a in asks if a.at >= since), key=lambda a: a.at, reverse=True)
    sets = [words(a.text) for a in recent]
    used: Set[int] = set()
    out: List[Repeated] = []
    for i, a in enumerate(recent):
        if i in used or len(sets[i]) < MIN_WORDS:
            continue
        group = [j for j in range(len(recent)) if j not in used and len(sets[j]) >= MIN_WORDS
                 and _similar(sets[i], sets[j])]
        one_per_day: Dict[dt.date, Ask] = {}
        for j in sorted(group, key=lambda j: recent[j].at):
            one_per_day.setdefault(recent[j].at.date(), recent[j])
        if len(one_per_day) < MIN_TIMES:
            continue
        counts: Dict[str, int] = {}
        for x in one_per_day.values():
            for w in words(x.text):
                counts[w] = counts.get(w, 0) + 1
        shared = {w for w, n in counts.items() if n >= MIN_TIMES}
        if len(shared) < MIN_SHARED:
            continue
        median = statistics.median(_minute(x) for x in one_per_day.values())
        picked = tuple(x for x in one_per_day.values() if abs(_minute(x) - median) <= HOUR_SPREAD)
        if len(picked) < MIN_TIMES:
            continue  # asked at any hour: a command, not something that comes at a time
        used.update(group)
        minute = ((int(statistics.median(_minute(x) for x in picked)) // 15) * 15 + DAY_STARTS) % 1440
        out.append(Repeated(" ".join(sorted(shared))[:200], picked, f"{minute // 60:02d}:{minute % 60:02d}",
                            _cadence(picked)))
    return out


def _text(message: Dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, list):
        content = " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
    return str(content or "").strip()[:MAX_TEXT]


def recent_asks(user: User, now: dt.datetime) -> List[Ask]:
    """``user``'s own messages to Dana of the last :data:`WINDOW_DAYS` (the shared thread and their sessions)."""
    since = now - dt.timedelta(days=WINDOW_DAYS)
    tz = clock.get_timezone()
    out: List[Ask] = []
    with connection() as conn:
        rows = conn.execute("SELECT ts, message FROM thread_messages WHERE user_id = ? AND ts >= ?",
                            (user.id, since.timestamp())).fetchall()
    for ts, raw in rows:
        try:
            m = json.loads(raw)
        except ValueError:
            continue
        if isinstance(m, dict) and m.get("role") == "user" and _text(m):
            out.append(Ask(dt.datetime.fromtimestamp(ts, tz), _text(m)))
    # Only sessions of the user's and Dana's own words: never a connected app's (docs/connector.md, "Whose words").
    sessions = session.owner_histories(user.id, "session_id != 'main' AND session_id NOT LIKE 'watch-%' AND updated_at >= ?",
                                       (since.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),))
    for row in sessions:
        msgs, updated = row["history"], row["updated_at"]
        try:
            when = dt.datetime.fromisoformat(str(updated)).replace(tzinfo=dt.timezone.utc).astimezone(tz)
        except ValueError:
            continue
        # A session keeps no time per message: its user messages are dated when it was last used (a group
        # counts one ask per day, so a session counts once).
        out += [Ask(when, _text(m)) for m in msgs if isinstance(m, dict) and m.get("role") == "user" and _text(m)]
    return out


# --- Offers (watch_offers) ----------------------------------------------------------------------


def _row(r: Any) -> Dict[str, Any]:
    d = dict(r)
    d["examples"] = json.loads(d.get("examples") or "[]")
    return d


def list_for(user: User, statuses: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """``user``'s offers, newest first (``statuses``: only those)."""
    sql = "SELECT * FROM watch_offers WHERE user_id = ?"
    args: List[Any] = [user.id]
    if statuses:
        sql += f" AND status IN ({','.join('?' * len(statuses))})"
        args += list(statuses)
    with connection() as conn:
        return [_row(r) for r in conn.execute(sql + " ORDER BY created_at DESC", args).fetchall()]


def get(user: User, offer_id: str) -> Optional[Dict[str, Any]]:
    """``user``'s offer ``offer_id`` (None: not theirs)."""
    with connection() as conn:
        r = conn.execute("SELECT * FROM watch_offers WHERE id = ? AND user_id = ?", (offer_id, user.id)).fetchone()
    return _row(r) if r else None


def set_status(user: User, offer_id: str, status: str, watch_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Record the user's answer to an offer (``watch_id``: the watch made from it); None when not theirs."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    with connection() as conn:
        conn.execute("UPDATE watch_offers SET status = ?, watch_id = COALESCE(?, watch_id), decided_at = ? "
                     "WHERE id = ? AND user_id = ?",
                     (status, watch_id, None if status == OFFERED else clock.now().isoformat(timespec="seconds"),
                      offer_id, user.id))
        conn.commit()
    return get(user, offer_id)


def request_of(r: Repeated) -> str:
    """The standing watch's request: the cadence and hour, then the user's latest ask as they wrote it."""
    when = {"daily": "Every day", "weekdays": "Every work day",
            "weekly": f"Every {r.asks[-1].at.strftime('%A')}"}[r.every]
    return f"{when} at {r.hour}: {r.asks[-1].text}"


def _title(text: str) -> str:
    one = re.sub(r"\s+", " ", text).strip()
    return one if len(one) <= 60 else one[:59].rstrip() + "…"


def _covered(intent: str, existing: Iterable[str]) -> bool:
    mine = set(intent.split())
    return any(_similar(mine, set(other.split())) for other in existing)


def scan(user: User, now: Optional[dt.datetime] = None) -> Optional[Dict[str, Any]]:
    """Look for a repeated ask of ``user``'s not offered before (whatever the answer was) and store at most one
    new offer, none while one waits for an answer; returns it (None: nothing new)."""
    now = now or clock.now()
    mine = list_for(user)
    if any(o["status"] == OFFERED for o in mine):
        return None  # one question at a time
    known = [o["intent"] for o in mine]
    for r in detect(recent_asks(user, now), now):
        if _covered(r.intent, known):
            continue
        oid = uuid.uuid4().hex[:12]
        with connection() as conn:
            conn.execute("INSERT OR IGNORE INTO watch_offers (id, user_id, intent, title, request, hour, times, "
                         "examples, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'offered', ?)",
                         (oid, user.id, r.intent, _title(r.asks[-1].text), request_of(r), r.hour, len(r.asks),
                          json.dumps([{"at": a.at.isoformat(timespec="minutes"), "text": a.text[:200]}
                                      for a in r.asks[-5:]], ensure_ascii=False),
                          now.isoformat(timespec="seconds")))
            conn.commit()
        logger.info(f"Watch offers: a repeated ask of user {user.id} ({len(r.asks)} times) offered as {oid}")
        return get(user, oid)
    return None


# One answer at a time per offer: making its watch takes a model call.
_answering: Dict[str, asyncio.Lock] = {}


async def answer(user: User, offer: Dict[str, Any], status: str) -> Dict[str, Any]:
    """The user's answer to an offer: ``accepted`` makes the repeating watch (compiled from the offer's request;
    an earlier one made from it is turned back on, unless its time is over), ``declined`` pauses a watch made
    from it, ``offered`` asks again on Now. The answers to one offer go one after another, so two taps make one
    watch. Returns the offer.

    Raises:
        compiler.CompileError: no watch could be built from the request.
        service.Invalid: the watch can not run.
    """
    async with _answering.setdefault(offer["id"], asyncio.Lock()):
        offer = get(user, offer["id"]) or offer
        watch_id = offer.get("watch_id")
        row = store.get(user, watch_id) if watch_id else None
        if status == ACCEPTED:
            if row is not None and not service.over(row):
                await service.resume(user, row)
            else:
                row, _ = await service.create_from_text(user, offer["request"])
                watch_id = row["id"]
        elif row is not None and row["status"] == store.ACTIVE:
            service.set_status(user, row, store.PAUSED)
        return set_status(user, offer["id"], status, watch_id) or offer
