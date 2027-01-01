"""Wake briefing + meeting context cards, per user.

A user's briefing is built once a day when they are confirmed awake (the wake
signal in core/wake.py): a headline on the shape of the day, and at most
:data:`FACTS_MAX` **facts** that change what they do today. The facts come
from the ``@addon.briefing`` sections of their active addons (:func:`facts`):

- a section's plain lines (``points``), but those it gave yesterday word for word;
- what is dated soon (``Section.soon``), once when it is 3 days away and once the
  day before (:func:`reach`; the marks of those said are stored under ``soon``).

A model writes the headline and picks and words the facts, naming those each
point says, for the user (``core/user_profile.for_user``); a point that names
none is dropped. If it fails, the first facts are said as they are. Around them, word for word:
"Your calendar could not be read" (a section that raised ``Unread``), once until
it is read again, and the lines of a section that has its own (``first`` / ``last``).
Nothing here counts what waits (notifications, questions, suggestions): the day shows it.

What Dana suggests (the ``day_ideas`` provider, docs/looks.md) is attached when the
briefing is read and sent (:func:`with_ideas`), never stored nor reworded.

One row per user and local date in ``briefings``; delivered through
``core.notify.send`` (``briefing``), read by the phone's widgets from ``GET
/api/briefing/today`` and shown by the dashboards' Reminders widget in the
morning (addons/tasks/hooks.py).

Who gets one made (:func:`reachable`): a user a device channel reaches
(``core.notify.has_device_channel``: a registered phone, or a browser
subscribed to web push), or, with ``BRIEFING_TELEGRAM``, a Telegram chat and at least one
briefing hook; nothing is composed on its own for anyone else (a user with a
channel or a Telegram chat may still ask for one: :func:`available`). If no
wake is seen by ``BRIEFING_FALLBACK_TIME`` (10:00) each reachable user's
briefing is made anyway (not pushed) so the app and widgets have it.

Meeting cards: ``MEETING_CARD_MINUTES`` (10) before an upcoming calendar event
whose title or attendees name a person, that person's card is delivered as a
``context_card`` notification.
"""
from __future__ import annotations

import asyncio
import copy
import datetime
import inspect
import json
import logging
import os
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from core import authorship, budget, clock, composers, llm, notify as notify_mod, signals, user_locale, user_profile, users, webpush
from core.addons import BriefingContext, Section, Unread, marks, registry, store
from core.addons.addon import get_addon
from core.db import connection
from core.notify import notify
from core.users import User

logger = logging.getLogger(__name__)

FALLBACK_TIME = os.getenv("BRIEFING_FALLBACK_TIME", "10:00")
BRIEFING_TELEGRAM = os.getenv("BRIEFING_TELEGRAM", "0") == "1"
MEETING_CARD_MINUTES = int(os.getenv("MEETING_CARD_MINUTES", "10"))
MEETING_CARDS = os.getenv("MEETING_CARDS", "1") != "0"
MEETING_BACKOFF_SECONDS = 900

# Where gather() keeps the addons' sections (key → Section) and the facts until the briefing is written; never stored.
SECTIONS, FACTS = "_sections", "_facts"
# What each point is about ({section, id} per point, "" when unknown), stored with the data, given as `about`.
ABOUT = "_about"
# How long a live re-read of the sections may take before the stored ones are shown.
LIVE_SECONDS = float(os.getenv("BRIEFING_LIVE_SECONDS", "6"))
# The most facts a briefing says, and how many the model picks from.
FACTS_MAX, OFFERED_MAX = 3, 12
# What is dated soon is said once at each of these many days before it, or when it is first seen past one.
REACH = (1, 3)
# How far back the stored briefings are asked what they said of it.
SOON_DAYS = 7
# The keys of the briefing's own metadata: an addon section under one of these is left out.
CORE_KEYS = frozenset({"date", "weekday", "for_date", "calendar_ok", "section_points", "soon", "unread", SECTIONS, FACTS, ABOUT})

# user id → the lock that keeps one build of their briefing at a time.
_build_locks: Dict[str, asyncio.Lock] = {}
_delivering: Set[str] = set()  # the users whose briefing is on its way
# "<user id>:<event id>@<start>" → the local date the card was sent.
_sent_meeting_cards: Dict[str, str] = {}
# user id → monotonic time before which their meeting cards are not checked again (after a failure).
_meeting_backoff: Dict[str, float] = {}


def pushable(user: User) -> bool:
    """Whether a card can reach ``user`` (their registered phone or a subscribed browser; Telegram shows text only)."""
    return notify_mod.device_reaches(user) or webpush.has_subscription(user)


def reachable(user: Optional[User]) -> bool:
    """Whether ``user``'s briefings are composed on their own (at the wake, the fallback time): a
    device a channel reaches (a phone, not just a browser), or, with ``BRIEFING_TELEGRAM``, a Telegram chat and a
    briefing section of an addon they turned on. Nothing is composed for anyone else."""
    if user is None:
        return False
    if notify_mod.has_device_channel(user):
        return True
    return BRIEFING_TELEGRAM and _telegram_worth_it(user)


def _telegram_worth_it(user: User) -> bool:
    """A Telegram chat and a briefing section of an addon the user turned on (what every user has, the weather,
    is not reason enough)."""
    return user.telegram_chat_id is not None and any(not get_addon(h.addon).everyone
                                                     for h in registry.hooks("briefing", user))


def available(user: Optional[User]) -> bool:
    """Whether ``user`` may read or ask for a briefing (the API, the dashboards): a delivery channel, or a
    Telegram chat with something to say; it is made on its own only when :func:`reachable`."""
    if user is None:
        return False
    return reachable(user) or bool(registry.channels(user)) or _telegram_worth_it(user)


def require(user: User) -> None:
    """Raise ``NotConnected`` (403 ``not_connected``) when ``user`` gets no briefing."""
    if not available(user):
        ch = next((c.addon for a in registry.all_addons() for c in a.channels), "phone")
        raise store.NotConnected(user, ch)


def _today() -> str:
    return clock.now().date().isoformat()


def _now_iso() -> str:
    return clock.now().isoformat(timespec="seconds")


def _row_to_api(r) -> Dict[str, Any]:
    data = json.loads(r["data"] or "{}")
    points = json.loads(r["points"] or "[]")
    about = list(data.pop(ABOUT, None) or [])[:len(points)]
    about += [{"section": "", "id": ""} for _ in points[len(about):]]
    return {"date": r["date"], "headline": r["headline"],
            "points": points, "about": about, "data": data, "trigger": r["trigger"],
            "created_at": r["created_at"], "delivered_at": r["delivered_at"]}


def get_day(user: User, date: str) -> Optional[Dict[str, Any]]:
    """``user``'s briefing of ``date`` (YYYY-MM-DD; None when there is none)."""
    with connection() as conn:  # the evening edition there once was left rows of its own
        r = conn.execute("SELECT * FROM briefings WHERE user_id = ? AND edition = 'morning' AND date = ?", (user.id, date)).fetchone()
    return _row_to_api(r) if r else None


def get_today(user: User) -> Optional[Dict[str, Any]]:
    """``user``'s briefing of today (None when not made yet)."""
    return get_day(user, _today())


def day_ideas(user: User, now: datetime.datetime) -> Optional[Dict[str, Any]]:
    """What Dana suggests now (provider ``day_ideas``, docs/looks.md); None when there is nothing."""
    hook = registry.provider("day_ideas", user)
    try:
        found = hook.func(user, now) if hook is not None else None
    except Exception as e:
        logger.warning(f"The ideas for user {user.id} failed: {e}", exc_info=True)
        return None
    return found if found and found["count"] else None


async def with_ideas(user: User, b: Dict[str, Any]) -> Dict[str, Any]:
    """The briefing ``b`` with what Dana suggests now (``ideas``: docs/looks.md, "An idea")."""
    found = await asyncio.to_thread(day_ideas, user, clock.now())
    return {**b, "ideas": found["items"] if found else []}


# ---------------------------------------------------------------------------
# Gathering
# ---------------------------------------------------------------------------

def _trim_counts(hook: Any, section: Section) -> Section:
    declared = hook.option("counts", ())
    extra = sorted(set(section.counts) - set(declared))
    if extra:
        logger.warning(f"The briefing section of {hook.addon} gave undeclared counts {extra}; left out")
        section.counts = {k: v for k, v in section.counts.items() if k in declared}
    return section


def _ranked(user: User) -> List[Any]:
    """``user``'s ``@addon.briefing`` hooks in rank / addon order, without one under a key of core's (logged)."""
    out = []
    for hook in sorted(registry.hooks("briefing", user), key=lambda h: h.option("rank", 50)):
        if hook.key in CORE_KEYS:
            logger.warning(f"The briefing section {hook.key!r} of {hook.addon} is one of core's keys; left out")
        else:
            out.append(hook)
    return out


def sections(user: User, now: datetime.datetime) -> Dict[str, Section]:
    """The addons' synchronous parts of ``user``'s briefing (``@addon.briefing``), by section key; one that
    fails or returns None is left out (logged). A section keeps only its declared ``counts``."""
    out: Dict[str, Section] = {}
    ctx = BriefingContext(now=now)
    for hook in _ranked(user):
        if inspect.iscoroutinefunction(hook.func):
            continue
        try:
            with marks.watching() as read:
                section = hook.func(user, ctx)
        except Unread as e:
            logger.info(f"The briefing section of {hook.addon} for user {user.id}: {e}")
            continue
        except Exception as e:
            logger.warning(f"The briefing section of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
            continue
        if section is None:
            continue
        # A connected app's words in an installed add-on's section are marked, so the prompt frames them.
        out[hook.key] = _trim_counts(hook, marks.mark_section(hook.addon, user, section, read))
    return out


async def collect(user: User, now: datetime.datetime,
                  failed: Optional[Dict[str, str]] = None) -> Dict[str, Section]:
    """Like :func:`sections`, with the async hooks too (the sync ones in a thread). ``failed``
    collects the keys of the sections that raised, each with what could not be read (``Unread``; "" for a bug)."""
    out: Dict[str, Section] = {}
    ctx = BriefingContext(now=now)
    for hook in _ranked(user):
        try:
            with marks.watching() as read:
                if inspect.iscoroutinefunction(hook.func):
                    section = await hook.func(user, ctx)
                else:
                    section = await asyncio.to_thread(hook.func, user, ctx)
        except Exception as e:
            what = e.what if isinstance(e, Unread) else ""
            if what:
                logger.info(f"The briefing section of {hook.addon} for user {user.id}: {e}")
            else:
                logger.warning(f"The briefing section of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
            if failed is not None:
                failed[hook.key] = what
            continue
        if section is None:
            continue
        # A connected app's words in an installed add-on's section are marked, so the prompt frames them.
        out[hook.key] = _trim_counts(hook, marks.mark_section(hook.addon, user, section, read))
    return out


async def weather(user: User) -> Optional[Dict[str, Any]]:
    """``user``'s weather from the highest-ranked ``weather`` provider that
    answers (Open-Meteo for their Home zone; recorded as the ``weather``
    signal's source); None when none does."""
    hook, value = await registry.answer("weather", user)
    if hook is None:
        return None
    signals.record(user, "weather", registry.source_of(hook), str(value.get("condition") or ""))
    return value


def reach(date: Any, today: datetime.date) -> Optional[int]:
    """Which of :data:`REACH` a ``date`` (YYYY-MM-DD…) is within (None: today, past, or further away)."""
    try:
        days = (datetime.date.fromisoformat(str(date)[:10]) - today).days
    except ValueError:
        return None
    return next((n for n in REACH if 1 <= days <= n), None)


def _when(date: str, today: datetime.date) -> str:
    d = datetime.date.fromisoformat(str(date)[:10])
    days = (d - today).days
    return "tomorrow" if days == 1 else f"in {days} days, on {d:%A}"


def _about(key: str, line: str, section: Section) -> Dict[str, str]:
    """What a plain line of a section is about: the one item of its data it names."""
    named = {item_id(i) for i in _items(section.data)
             if any(i.get(k) and str(i[k]) in line for k in ("title", "name", "label"))}
    return {"section": key, "id": named.pop() if len(named) == 1 else ""}


def facts(parts: Dict[str, Section], yesterday: Dict[str, List[str]], said: Iterable[str],
          today: datetime.date) -> List[Dict[str, Any]]:
    """What the sections have to say, in their order, each ``{text, about: {section, id}, mark}``: their plain lines but
    those they gave ``yesterday`` (section key → lines), and what is dated soon and was not ``said`` at this distance
    (``mark``: what to remember once it is; "" for a plain line)."""
    said = set(said)
    out: List[Dict[str, Any]] = []
    for key, section in parts.items():
        if section.verbatim:
            continue
        old = set(yesterday.get(key) or [])
        out += [{"text": p, "about": _about(key, p, section), "mark": ""} for p in section.points if p not in old]
        for s in section.soon:
            near = reach(s.date, today)
            mark = f"{key}/{s.id}@{str(s.date)[:10]}/{near}"
            if near is not None and mark not in said:
                out.append({"text": f"{s.title}, {_when(s.date, today)}", "about": {"section": key, "id": str(s.id)}, "mark": mark})
    return out


def _unread_line(what: str) -> str:
    return str(Unread(what))


def _stored(user: User, before: datetime.date, days: int) -> List[Dict[str, Any]]:
    """The data of ``user``'s briefings of the ``days`` days before ``before``, newest first."""
    with connection() as conn:
        rows = conn.execute("SELECT data FROM briefings WHERE user_id = ? AND edition = 'morning' AND date < ? AND date >= ? ORDER BY date DESC",
                            (user.id, before.isoformat(), (before - datetime.timedelta(days=days)).isoformat())).fetchall()
    return [json.loads(r["data"] or "{}") for r in rows]


def own_lines(d: Dict[str, Any], last: Dict[str, Any]) -> List[Tuple[str, Section]]:
    """What briefing ``d`` could not read, as sections said word for word, unless the ``last`` one could not either."""
    return [(key, Section(first=[_unread_line(what)])) for key, what in d["unread"].items() if key not in (last.get("unread") or {})]


async def gather(user: User) -> Dict[str, Any]:
    """What ``user``'s briefing of today is made of, from their own active addons."""
    now = clock.now()
    today = now.date()
    data: Dict[str, Any] = {"date": today.isoformat(), "for_date": today.isoformat(), "weekday": now.strftime("%A")}
    for hook in sorted(registry.hooks("briefing", None), key=lambda h: h.option("rank", 50)):
        if hook.key not in CORE_KEYS and hook.option("has_default", False):
            data[hook.key] = copy.deepcopy(hook.option("default"))
    failed: Dict[str, str] = {}
    parts = await collect(user, now, failed)
    data.update({key: section.data for key, section in parts.items()})
    before = _stored(user, today, SOON_DAYS)
    yesterday = (get_day(user, (today - datetime.timedelta(days=1)).isoformat()) or {}).get("data") or {}
    data["calendar_ok"] = "events" in parts
    data["section_points"] = {key: list(section.points) for key, section in parts.items()}
    data["unread"] = {key: what for key, what in failed.items() if what}
    data[SECTIONS] = parts
    # What an idea is about is said by the idea, with its step, right below. The look may have cut the id short.
    suggested = {i["about"] for i in ((await asyncio.to_thread(day_ideas, user, now)) or {}).get("items", []) if i.get("about")}
    data[FACTS] = [f for f in facts(parts, yesterday.get("section_points") or {}, [m for b in before for m in b.get("soon") or []], today)
                   if not any(f["about"]["id"].startswith(i) for i in suggested)]
    return data


def _gone(source: Dict[str, Any], stored: Dict[str, Any], fresh: Dict[str, Any]) -> bool:
    """Whether the item a point names left its section since the briefing was written. Sections list only their
    first items, so one that left a list as long as before may just have been pushed off: not known, False."""
    key, ref = source.get("section") or "", source.get("id") or ""
    if not ref or key == "events":  # a past event leaves the calendar read without being dealt with
        return False
    before, after = _items(stored.get(key)), _items(fresh.get(key))
    ids = {item_id(i) for i in after}
    return ref in {item_id(i) for i in before} and ref not in ids and len(after) < len(before)


async def refreshed(user: User, b: Dict[str, Any]) -> Dict[str, Any]:
    """Today's stored briefing ``b`` with its sections as they are now (no model call, nothing stored): the
    headline and points stay as written, ``data`` and ``section_points`` are read again, ``refreshed_at``
    says when, and an ``about`` whose item is dealt with since gets ``gone``. A section that fails, and a
    calendar that can't be read, keep what was stored; so does everything when the read takes longer than :data:`LIVE_SECONDS`."""
    now = clock.now()
    failed: Dict[str, str] = {}
    try:
        parts = await asyncio.wait_for(
            collect(user, now, failed), LIVE_SECONDS)
    except asyncio.TimeoutError:
        logger.info(f"Briefing of user {user.id}: the live read took too long, showing the stored one")
        return b
    stored = b["data"]
    points = dict(stored.get("section_points") or {})
    data = dict(stored)
    for hook in registry.hooks("briefing", user):
        key = hook.key
        if key in parts:
            data[key] = parts[key].data
            points[key] = list(parts[key].points)
        elif key not in failed and key != "events" and key not in CORE_KEYS:  # nothing to say any more
            points.pop(key, None)
            data.pop(key, None)
            if hook.option("has_default", False):
                data[key] = copy.deepcopy(hook.option("default"))
    data["section_points"] = points
    data["calendar_ok"] = bool(stored.get("calendar_ok")) or "events" in parts
    about = [{**a, "gone": True} if _gone(a, stored, data) else a for a in b.get("about") or []]
    return {**b, "about": about, "data": data, "refreshed_at": now.isoformat(timespec="seconds")}


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _choose(offered: List[Dict[str, Any]], said: List[Tuple[str, List[int]]], room: int) -> Dict[str, Any]:
    """``{points, about, marks}`` of the points ``said`` (each with the numbers, from 1, of the facts it says)."""
    points: List[str] = []
    about: List[Dict[str, str]] = []
    marks_said: List[str] = []
    for text, numbers in said:
        of = [offered[n - 1] for n in numbers if isinstance(n, int) and 1 <= n <= len(offered)]
        if text and of and len(points) < room:
            points.append(text)
            about.append(next((f["about"] for f in of if f["about"]["id"]), of[0]["about"]))
            marks_said += [f["mark"] for f in of if f["mark"]]
    return {"points": points, "about": about, "marks": marks_said}


def plain_briefing(d: Dict[str, Any], room: int = FACTS_MAX) -> Dict[str, Any]:
    """The no-model version: always works, says the first facts as they are."""
    n = len(d.get("events") or [])
    if n:
        headline = f"{d['weekday']}: {n} event{'s' if n != 1 else ''}"
    else:
        headline = d["weekday"] if "events" in (d.get("unread") or {}) else f"{d['weekday']}: a clear calendar"
    headline += "".join(p.headline for p in (d.get(SECTIONS) or {}).values())
    offered = d.get(FACTS) or []
    return {"headline": headline, **_choose(offered, [(f["text"], [i]) for i, f in enumerate(offered, 1)], room)}


def briefing_prompt(d: Dict[str, Any], user: Optional[User], room: int = FACTS_MAX) -> str:
    """The model prompt for ``user``'s briefing, written for them (their name, pronoun and context): the day's
    events and weather, and the facts it may say, numbered."""
    who = user_profile.for_user(user)
    language = user_locale.language_name(user_locale.languages(user)[0], native=False)
    # Text a connected app wrote is framed, naming the app: after the data, and around a fact that repeats it
    # (core/authorship.py).
    day, apps_wrote = authorship.lift({k: d.get(k) for k in ("events", "weather") if d.get(k)})
    offered = authorship.frame_lines([f["text"] for f in (d.get(FACTS) or [])[:OFFERED_MAX]], d)
    listed = "\n".join(f"{i}. {text}" for i, text in enumerate(offered, 1)) or "(none)"
    calendar = "" if d.get("calendar_ok", True) else "(The calendar could not be read today: say nothing about meetings.)\n"
    return f"""Write {who.name}'s morning briefing. {who.pronoun.capitalize()} just woke up and will glance at it on {who.possessive} phone, watch and bedroom tablet.

{who.about()}Now: {clock.describe_now()}

The day (JSON):
{json.dumps(day, ensure_ascii=False, indent=1)}
{apps_wrote}
{calendar}Facts:
{listed}

Return:
- `headline`: 3–8 words capturing the shape of the day ("Busy morning, free after 2", "Quiet Friday, two things due"). Any time in it must match the events ("free after" only when nothing follows). A day is "free" or "quiet" only with no event at a set time in it, and on a working day it is the calendar that is clear, not the day.
- `points`: the facts that change what {who.pronoun} {who.agree('does', 'do')} today, the one that matters most first: at most {room}, fewer is better, none when none does. Each has `text`, a short fragment (4–12 words), and `facts`, the numbers of the facts it says (two about the same thing become one). What is dated in the coming days is said only now, so leave it out only for something bigger. Rain only when the day takes {who.obj} out. Not what the headline says already.
Fragments, not sentences; no trailing periods; no emoji; nothing beyond the facts, no advice, no counts of what waits. Use 24h times. Write in {language}; keep names, event titles and task titles as written, in their own language."""


_SCHEMA = {"type": "object", "properties": {
    "headline": {"type": "string"},
    "points": {"type": "array", "items": {"type": "object", "properties": {
        "text": {"type": "string"}, "facts": {"type": "array", "items": {"type": "integer"}}}, "required": ["text", "facts"]}}},
    "required": ["headline", "points"]}


def _items(value: Any) -> List[Dict[str, Any]]:
    """The items a section's data lists: a list's own, or those of a mapping's lists."""
    lists = [value] if isinstance(value, list) else list(value.values()) if isinstance(value, dict) else []
    return [i for x in lists if isinstance(x, list) for i in x if isinstance(i, dict)]


def item_id(item: Dict[str, Any]) -> str:
    """What names an item of a section: its id, else its title / name / label."""
    return str(next((item[k] for k in ("id", "transaction_id", "title", "name", "label") if item.get(k)), ""))


async def compose(d: Dict[str, Any], user: User, room: int = FACTS_MAX) -> Dict[str, Any]:
    """Headline + at most ``room`` points for ``user``'s briefing data (the plain version when the
    model fails, and while the monthly budget holds background work)."""
    if llm.configured("briefs") and not budget.holds("wake_briefing"):
        try:
            with users.acting_as(user):  # usage is theirs
                raw = await llm.complete_json(briefing_prompt(d, user, room), _SCHEMA, job="briefs", temperature=0.3,
                                              purpose="wake_briefing")
            headline = re.sub(r"\s+", " ", str(raw.get("headline") or "")).strip().rstrip(".")[:80]
            said = [(next(iter(llm.clean_points([p.get("text") or ""], 1, chars=140)), ""), p.get("facts") or [])
                    for p in raw.get("points") or [] if isinstance(p, dict)]
            if headline:
                return {"headline": headline, **_choose((d.get(FACTS) or [])[:OFFERED_MAX], said, room), "model": True}
        except Exception as e:
            logger.warning(f"Briefing: the model failed, using the plain version ({e})")
    return {**plain_briefing(d, room), "model": False}


def _word_for_word(verbatim: List[Tuple[str, Section]], name: str) -> List[Tuple[str, Dict[str, str]]]:
    """The ``first`` / ``last`` lines of ``verbatim``, each about the item of its section whose title it is."""
    return [(line, {"section": key, "id": next((item_id(i) for i in _items(section.data) if i.get("title") == line), "")})
            for key, section in verbatim for line in getattr(section, name)]


async def build_and_store(user: User, trigger: str) -> Dict[str, Any]:
    """Build ``user``'s briefing of today and store it (replacing one made earlier today)."""
    async with _build_locks.setdefault(user.id, asyncio.Lock()):
        d = await gather(user)
        last = next(iter(_stored(user, clock.now().date(), SOON_DAYS)), {})
        verbatim = [*own_lines(d, last), *((key, s) for key, s in d[SECTIONS].items() if s.verbatim)]
        first, after = _word_for_word(verbatim, "first"), _word_for_word(verbatim, "last")
        # What waited to be told takes a fact's place; there is always room for one.
        text = await compose(d, user, max(1, FACTS_MAX - len(first)))
        lines = [*first, *zip(text["points"], text["about"]), *after]
        d.pop(SECTIONS)
        d.pop(FACTS)
        d.update({"soon": text["marks"], "model": text["model"], ABOUT: [a for _, a in lines]})
        with connection() as conn:
            prev = conn.execute("SELECT delivered_at FROM briefings WHERE user_id = ? AND edition = 'morning' AND date = ?", (user.id, d["date"])).fetchone()
            conn.execute(
                "INSERT OR REPLACE INTO briefings (user_id, date, headline, points, data, trigger, created_at, delivered_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user.id, d["date"], text["headline"], json.dumps([p for p, _ in lines], ensure_ascii=False),
                 json.dumps(d, ensure_ascii=False), trigger, _now_iso(), prev["delivered_at"] if prev else None))
            conn.commit()
        logger.info(f"Briefing of user {user.id} for {d['date']} built ({trigger}, model={d['model']}): {text['headline']}")
        return get_today(user) or {}


def composing(user: User) -> bool:
    """Whether a briefing of ``user`` is being written or sent right now."""
    lock = _build_locks.get(user.id)
    return user.id in _delivering or (lock is not None and lock.locked())


async def ensure_today(user: User, trigger: str) -> Dict[str, Any]:
    return get_today(user) or await build_and_store(user, trigger)


def push_payload(b: Dict[str, Any], counts: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """The phone's ``briefing`` event: the stored briefing ``b``, its ideas (``{id, title, why}``; each title is also the
    last of the ``points``, a line of its own) and the addons' ``counts`` (``due`` from tasks)."""
    ideas = [{k: i.get(k) or "" for k in ("id", "title", "why")} for i in b.get("ideas") or []]
    evs = (b.get("data") or {}).get("events") or []
    return {"date": b["date"], "headline": b["headline"], "open": "/briefing", "points": [*b["points"], *(i["title"] for i in ideas)], "ideas": ideas,
            "next_event": (f"{evs[0]['time']} {evs[0]['title']}" if evs else None),
            "due": (counts or {}).get("due", 0)}


def counts(user: User) -> Dict[str, int]:
    """The addons' counts for the briefing's push (their sections' ``counts``, now)."""
    out: Dict[str, int] = {}
    for p in sections(user, clock.now()).values():
        for k, v in p.counts.items():
            out[k] = out.get(k, 0) + v
    return out


def _mark_delivered(b: Dict[str, Any], user: User, at: Optional[str]) -> None:
    with connection() as conn:
        conn.execute("UPDATE briefings SET delivered_at = ? WHERE user_id = ? AND edition = 'morning' AND date = ?", (at, user.id, b["date"]))
        conn.commit()


async def deliver(b: Dict[str, Any], user: User) -> bool:
    """Push the briefing to ``user``'s channels and, with ``BRIEFING_TELEGRAM``, to them on Telegram, with what Dana
    suggests now. Marked delivered before it is sent (what it says is then told: core/speak.py), and not delivered after
    all when it reached nobody: until that is known nothing takes it as said (:func:`composing`)."""
    _delivering.add(user.id)
    try:
        return await _deliver(b, user)
    finally:
        _delivering.discard(user.id)


async def _deliver(b: Dict[str, Any], user: User) -> bool:
    _mark_delivered(b, user, _now_iso())
    payload = push_payload(await with_ideas(user, b), await asyncio.to_thread(counts, user))
    res = await notify_mod.send(user, notify_mod.Message(kind="briefing", data=payload, about="briefing",
                                                         label="Your briefing", hours=6))
    ok = any(res.values())
    if BRIEFING_TELEGRAM:
        ok = await notify(user, "\n\n".join(x for x in ("☀️ " + b["headline"], "\n".join("• " + p for p in payload["points"])) if x)) or ok
    if not ok:
        _mark_delivered(b, user, b.get("delivered_at"))
    return ok


async def on_wake(user: User) -> Optional[Dict[str, Any]]:
    """``user`` is confirmed awake: build (if needed) and push their briefing of today once."""
    if not reachable(user):
        return None
    try:
        b = get_today(user)
        if b and b.get("delivered_at"):
            return b
        if not b or b.get("trigger") == "fallback":
            b = await build_and_store(user, "wake")
        await deliver(b, user)
        return b
    except Exception as e:
        logger.error(f"Wake briefing of user {user.id} failed: {e}", exc_info=True)
        return None


def _fallback_due(now: datetime.datetime) -> bool:
    try:
        hh, mm = (int(x) for x in FALLBACK_TIME.split(":"))
    except ValueError:
        hh, mm = 10, 0
    return (now.hour, now.minute) >= (hh, mm) and now.hour < 23


async def _fallback_for(user: User) -> bool:
    if get_today(user):
        return False
    await build_and_store(user, "fallback")
    return True


async def fallback_once(now: Optional[datetime.datetime] = None) -> Dict[str, bool]:
    """At ``BRIEFING_FALLBACK_TIME``: build today's briefing of every user who
    gets one and has none yet (each as that user, a failing one not stopping
    the next). user id → whether one was built."""
    if not _fallback_due(now or clock.now()):
        return {}
    return await composers.for_each("Briefing fallback", reachable, _fallback_for)


async def fallback_loop(interval_seconds: int = 60) -> None:
    """Build each user's briefing at ``BRIEFING_FALLBACK_TIME`` when no wake came."""
    while True:
        try:
            await fallback_once()
        except Exception:
            logger.exception("Briefing fallback: a pass failed; the loop goes on")
        await asyncio.sleep(interval_seconds)


# ---------------------------------------------------------------------------
# Meeting cards
# ---------------------------------------------------------------------------

def meetings_available(user: Optional[User]) -> bool:
    """Whether meeting cards are checked for ``user`` (calendar + a phone or browser to show them: :func:`pushable`)."""
    return user is not None and registry.provider("events_between", user) is not None and pushable(user)


async def check_meetings(user: User, now: Optional[datetime.datetime] = None) -> int:
    """Push the card of anyone named in an upcoming event of ``user``'s calendar
    starting within MEETING_CARD_MINUTES."""
    ev_hook = registry.provider("events_between", user)
    if ev_hook is None or not pushable(user):
        return 0
    now = now or clock.now()
    evs = await ev_hook.func(user, now, now + datetime.timedelta(minutes=MEETING_CARD_MINUTES + 1)) or []
    card_hook = registry.provider("person_cards_for_text", user)
    sent = 0
    for e in evs:
        if e["all_day"] or not e["start"]:
            continue
        try:
            start = datetime.datetime.fromisoformat(e["start"].replace("Z", "+00:00"))
        except ValueError:
            continue
        mins = (start - now).total_seconds() / 60
        if not (0 <= mins <= MEETING_CARD_MINUTES):
            continue
        key = f"{user.id}:{e['id']}@{e['start']}"
        if key in _sent_meeting_cards:
            continue
        _sent_meeting_cards[key] = now.date().isoformat()
        cards_out = card_hook.func(user, [e["title"], *e["attendees"]], 2) if card_hook is not None else []
        for c in cards_out:
            await notify_mod.send(user, notify_mod.Message(
                kind="context_card", about="meeting", label="Before a meeting", hours=(MEETING_CARD_MINUTES + 30) / 60,
                data={"reason": "meeting", "event_title": e["title"], "starts_at": e["start"],
                      "minutes": round(mins), "card": c},
            ))
            sent += 1
    today = now.date().isoformat()
    for k in [k for k, d in _sent_meeting_cards.items() if d != today]:
        _sent_meeting_cards.pop(k, None)
    return sent


async def _meetings_for(user: User) -> int:
    if time.monotonic() < _meeting_backoff.get(user.id, 0.0):
        return 0
    try:
        return await check_meetings(user)
    except Exception as e:
        logger.warning(f"Meeting cards check for user {user.id} failed: {e}")
        _meeting_backoff[user.id] = time.monotonic() + MEETING_BACKOFF_SECONDS
        raise


async def meetings_once() -> Dict[str, int]:
    """One meeting-card check for every user with a calendar and delivery channel
    (each as that user; one failing backs off for 15 min, the next still runs)."""
    return await composers.for_each("Meeting cards", meetings_available, _meetings_for)


async def meeting_cards_loop(interval_seconds: int = 120) -> None:
    if not MEETING_CARDS:
        return
    await asyncio.sleep(45)
    while True:
        try:
            await meetings_once()
        except Exception:
            logger.exception("Meeting cards: a pass failed; the loop goes on")
        await asyncio.sleep(interval_seconds)
