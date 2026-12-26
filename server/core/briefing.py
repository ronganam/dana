"""Wake briefing (and its optional evening edition) + meeting context cards, per user.

A user's briefing is built once a day when they are confirmed awake (the wake
signal in core/wake.py), from their active addons' ``@addon.briefing`` sections
(calendar events, tasks, pending suggestions, Inbox, calls, watches, money,
weather, people nudges, and any installed addon's section); an addon they have
not connected adds nothing. It leads with what changed since yesterday: a
section's plain line that was in yesterday's briefing word for word ("3
notifications need you" again) is left out, and a section whose lines are all
yesterday's is passed to the model only by name, so standing lines come back
only when their number changes (``section_points`` keeps each day's lines). Two
lines of its own are said word for word: "Your calendar could not be read" (a
section that raised ``Unread``), once until it is read again, and "2 answers are
ready" (a ``ready_answers`` provider: loops with a draft), when the number
changed. The
model turns that into a headline + a few points, written for them
(``core/user_profile.for_user``); if it fails, a plain version is written from
the same data. One row per user, local date and edition in ``briefings``;
delivered through ``core.notify.send`` (``briefing``), read by the phone's
widgets from ``GET /api/briefing/today`` and shown by the dashboards' Reminders
widget in the morning (addons/tasks/hooks.py).

The **evening edition** (off unless the user sets a time: ``briefing_settings``,
``GET`` / ``PUT /api/briefing/settings``) is made at that time from the same
sections asked for tomorrow (``BriefingContext.edition`` ``evening``, ``now``
tomorrow morning): tomorrow's first event, what is due, the open loops count
(an ``open_loops`` provider, when an addon has one); delivered as a plain
notification.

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
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from core import authorship, budget, clock, composers, llm, notify as notify_mod, signals, user_locale, user_profile, users, webpush
from core.addons import BriefingContext, Section, Unread, marks, registry, store
from core.addons.addon import get_addon
from core.db import get_db_connection
from core.notify import notify
from core.users import User

logger = logging.getLogger(__name__)

FALLBACK_TIME = os.getenv("BRIEFING_FALLBACK_TIME", "10:00")
BRIEFING_TELEGRAM = os.getenv("BRIEFING_TELEGRAM", "0") == "1"
MEETING_CARD_MINUTES = int(os.getenv("MEETING_CARD_MINUTES", "10"))
MEETING_CARDS = os.getenv("MEETING_CARDS", "1") != "0"
MEETING_BACKOFF_SECONDS = 900

# Where gather() keeps the addons' sections (key → Section: their plain points,
# headline and counts) until the briefing is written; never stored or shown to the model.
SECTIONS = "_sections"
# The sections whose lines are all yesterday's (only named to the model; never stored).
UNCHANGED = "_unchanged"
# The sections said word for word ([(key, Section)]): never shown to the model, never stored; and their keys, stored,
# so that tomorrow's prompt does not quote them as what today's briefing said.
VERBATIM, VERBATIM_KEYS = "_verbatim", "verbatim"
# What each point is about ({section, id} per point, "" when unknown), stored with the data, given as `about`.
ABOUT = "_about"
# How long a live re-read of the sections may take before the stored ones are shown.
LIVE_SECONDS = float(os.getenv("BRIEFING_LIVE_SECONDS", "6"))
MORNING, EVENING = "morning", "evening"
EDITIONS = (MORNING, EVENING)
# The moment an evening edition's sections speak for: the next morning at this hour.
EVENING_FOR_HOUR = 8
# The keys of the briefing's own metadata: an addon section under one of these is left out.
CORE_KEYS = frozenset({"date", "weekday", "edition", "for_date", "calendar_ok", "changed", "yesterday",
                       "section_points", "open_loops", "ready_answers", "unread", SECTIONS, UNCHANGED, ABOUT, VERBATIM,
                       VERBATIM_KEYS})
# The most points a briefing has with those said word for word.
POINTS_MAX = 10

# user id → the lock that keeps one build of their briefing at a time.
_build_locks: Dict[str, asyncio.Lock] = {}
# "<user id>:<event id>@<start>" → the local date the card was sent.
_sent_meeting_cards: Dict[str, str] = {}
# user id → monotonic time before which their meeting cards are not checked again (after a failure).
_meeting_backoff: Dict[str, float] = {}


def pushable(user: User) -> bool:
    """Whether a card can reach ``user`` (their registered phone or a subscribed browser; Telegram shows text only)."""
    return notify_mod.device_reaches(user) or webpush.has_subscription(user)


def reachable(user: Optional[User]) -> bool:
    """Whether ``user``'s briefings are composed on their own (at the wake, the fallback time, the evening): a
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
    return {"date": r["date"], "edition": r["edition"], "headline": r["headline"],
            "points": points, "about": about, "data": data, "trigger": r["trigger"],
            "created_at": r["created_at"], "delivered_at": r["delivered_at"]}


def get_day(user: User, date: str, edition: str = MORNING) -> Optional[Dict[str, Any]]:
    """``user``'s briefing of ``date`` (YYYY-MM-DD) and ``edition`` (None when there is none)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM briefings WHERE user_id = ? AND date = ? AND edition = ?",
                         (user.id, date, edition)).fetchone()
    return _row_to_api(r) if r else None


def get_today(user: User, edition: str = MORNING) -> Optional[Dict[str, Any]]:
    """``user``'s briefing of today (None when not made yet)."""
    return get_day(user, _today(), edition)


def evening_time(user: User) -> str:
    """When ``user``'s evening edition is made ("HH:MM"; "" = off, the default)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT evening FROM briefing_settings WHERE user_id = ?", (user.id,)).fetchone()
    return str(r["evening"]) if r else ""


def set_evening_time(user: User, value: str) -> str:
    """Set (``"HH:MM"``) or turn off (``""``) ``user``'s evening edition; returns the stored value.

    Raises:
        ValueError: not a time of day.
    """
    value = (value or "").strip()
    if value and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("evening must be HH:MM or empty")
    with get_db_connection() as conn:
        conn.execute("INSERT INTO briefing_settings (user_id, evening) VALUES (?, ?) "
                     "ON CONFLICT(user_id) DO UPDATE SET evening = excluded.evening", (user.id, value))
        conn.commit()
    return value


# ---------------------------------------------------------------------------
# Gathering
# ---------------------------------------------------------------------------

def _trim_counts(kind: str, hook: Any, section: Section) -> Section:
    declared = hook.option("counts", ())
    extra = sorted(set(section.counts) - set(declared))
    if extra:
        logger.warning(f"The {kind} section of {hook.addon} gave undeclared counts {extra}; left out")
        section.counts = {k: v for k, v in section.counts.items() if k in declared}
    return section


def collect(kind: str, user: User, now: datetime.datetime,
            reserved: FrozenSet[str] = frozenset(), edition: str = MORNING) -> Dict[str, Section]:
    """Section key → section of every synchronous ``@addon.<kind>`` hook
    (``briefing`` or ``review``) of the addons active for ``user``, in rank /
    addon order; one that fails or returns None is left out (logged), so is one
    under a ``reserved`` key. A briefing section keeps only its declared ``counts``."""
    out: Dict[str, Section] = {}
    ctx = BriefingContext(now=now, edition=edition)
    hooks = sorted(registry.hooks(kind, user), key=lambda h: h.option("rank", 50))
    for hook in hooks:
        if hook.key in reserved:
            logger.warning(f"The {kind} section {hook.key!r} of {hook.addon} is one of core's keys; left out")
            continue
        if inspect.iscoroutinefunction(hook.func):
            continue
        try:
            with marks.watching() as read:
                section = hook.func(user, ctx)
        except Unread as e:
            logger.info(f"The {kind} section of {hook.addon} for user {user.id}: {e}")
            continue
        except Exception as e:
            logger.warning(f"The {kind} section of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
            continue
        if section is None:
            continue
        # A connected app's words in an installed add-on's section are marked, so the prompt frames them.
        out[hook.key] = _trim_counts(kind, hook, marks.mark_section(hook.addon, user, section, read))
    return out


async def collect_async(kind: str, user: User, now: datetime.datetime,
                        reserved: FrozenSet[str] = frozenset(), edition: str = MORNING,
                        failed: Optional[Dict[str, str]] = None) -> Dict[str, Section]:
    """Async counterpart to :func:`collect`: runs both sync (in a thread) and
    async ``@addon.<kind>`` hooks for ``user`` in rank / addon order. ``failed``
    collects the keys of the sections that raised, each with what could not be read (``Unread``; "" for a bug)."""
    out: Dict[str, Section] = {}
    ctx = BriefingContext(now=now, edition=edition)
    hooks = sorted(registry.hooks(kind, user), key=lambda h: h.option("rank", 50))
    for hook in hooks:
        if hook.key in reserved:
            logger.warning(f"The {kind} section {hook.key!r} of {hook.addon} is one of core's keys; left out")
            continue
        try:
            with marks.watching() as read:
                if inspect.iscoroutinefunction(hook.func):
                    section = await hook.func(user, ctx)
                else:
                    section = await asyncio.to_thread(hook.func, user, ctx)
        except Exception as e:
            what = e.what if isinstance(e, Unread) else ""
            if what:
                logger.info(f"The {kind} section of {hook.addon} for user {user.id}: {e}")
            else:
                logger.warning(f"The {kind} section of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
            if failed is not None:
                failed[hook.key] = what
            continue
        if section is None:
            continue
        # A connected app's words in an installed add-on's section are marked, so the prompt frames them.
        out[hook.key] = _trim_counts(kind, hook, marks.mark_section(hook.addon, user, section, read))
    return out


def sections(user: User, now: datetime.datetime) -> Dict[str, Section]:
    """The addons' synchronous parts of ``user``'s briefing (``@addon.briefing``), by section key."""
    return collect("briefing", user, now, CORE_KEYS)


async def weather(user: User) -> Optional[Dict[str, Any]]:
    """``user``'s weather from the highest-ranked ``weather`` provider that
    answers (Open-Meteo for their Home zone; recorded as the ``weather``
    signal's source); None when none does."""
    hook, value = await registry.answer("weather", user)
    if hook is None:
        return None
    signals.record(user, "weather", registry.source_of(hook), str(value.get("condition") or ""))
    return value


def speaks_for(now: datetime.datetime, edition: str) -> datetime.datetime:
    """The moment an edition's sections speak for: now (morning), or the next morning (evening)."""
    if edition != EVENING:
        return now
    return (now + datetime.timedelta(days=1)).replace(hour=EVENING_FOR_HOUR, minute=0, second=0, microsecond=0)


def since_yesterday(parts: Dict[str, Section], before: Optional[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    """What changed since ``before`` (yesterday's briefing of the same edition): the sections' plain lines that
    were not among that section's lines then (all of them without one), in section order, and the keys of the
    sections whose lines all were."""
    old = ((before or {}).get("data") or {}).get("section_points") or {}
    changed: List[str] = []
    unchanged: List[str] = []
    for key, section in parts.items():
        then = set(old.get(key) or [])
        fresh = [p for p in section.points if p not in then]
        changed += fresh
        if section.points and not fresh:
            unchanged.append(key)
    return changed, unchanged


async def _count(user: User, provider: str) -> Optional[int]:
    """The number a provider of an addon of ``user``'s gives (``open_loops``: how many loops wait on them;
    ``ready_answers``: how many have a draft ready to send); None without one."""
    hook, value = await registry.answer(provider, user)
    if hook is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _unread_line(what: str) -> str:
    return str(Unread(what))


def _ready_line(n: int) -> str:
    return f"{n} answers are ready" if n != 1 else "1 answer is ready"


def _before(user: User, d: Dict[str, Any]) -> Dict[str, Any]:
    """The data of ``user``'s last briefing before ``d``'s, of either edition ({} without one)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT data FROM briefings WHERE user_id = ? AND (date < ? OR (date = ? AND edition = ? "
                         "AND edition != ?)) ORDER BY date DESC, edition = ? DESC LIMIT 1",
                         (user.id, d["date"], d["date"], MORNING, d["edition"], EVENING)).fetchone()
    return json.loads(r["data"] or "{}") if r else {}


def own_lines(user: User, d: Dict[str, Any]) -> List[Tuple[str, Section]]:
    """The lines ``user``'s briefing ``d`` says of its own, as sections said word for word: what could not be read,
    unless their last briefing could not read it either, and how many answers are ready, when that changed."""
    last = _before(user, d)
    out = [(key, Section(first=[_unread_line(what)])) for key, what in d["unread"].items()
           if key not in (last.get("unread") or {})]
    if d["ready_answers"] and d["ready_answers"] != last.get("ready_answers"):
        out.append(("loops", Section(last=[_ready_line(d["ready_answers"])])))
    return out


def _written(b: Optional[Dict[str, Any]]) -> List[str]:
    """The points of a stored briefing without those said word for word."""
    points, about = (b or {}).get("points") or [], (b or {}).get("about") or []
    data = (b or {}).get("data") or {}
    own = set(data.get(VERBATIM_KEYS) or [])
    lines = {_unread_line(w) for w in (data.get("unread") or {}).values()} | {_ready_line(data.get("ready_answers") or 0)}
    return [p for i, p in enumerate(points)
            if p not in lines and not (i < len(about) and about[i].get("section") in own)]


async def gather(user: User, edition: str = MORNING) -> Dict[str, Any]:
    """What ``user``'s briefing of today (``edition``) is made of, from their own active addons."""
    now = clock.now()
    today = now.date().isoformat()
    when = speaks_for(now, edition)
    defaults: Dict[str, Any] = {}
    for hook in sorted(registry.hooks("briefing", None), key=lambda h: h.option("rank", 50)):
        if hook.key not in CORE_KEYS and hook.option("has_default", False):
            defaults[hook.key] = copy.deepcopy(hook.option("default"))
    failed: Dict[str, str] = {}
    parts = await collect_async("briefing", user, when, CORE_KEYS, edition, failed)
    yesterday = get_day(user, (now.date() - datetime.timedelta(days=1)).isoformat(), edition)
    changed, unchanged = since_yesterday(parts, yesterday)
    data: Dict[str, Any] = {"date": today, "edition": edition, "for_date": when.date().isoformat(),
                            "weekday": when.strftime("%A"), "calendar_ok": "events" in parts}
    data.update(defaults)
    for key, section in parts.items():
        data[key] = section.data
    data["changed"] = changed
    data["yesterday"] = _written(yesterday)
    data["section_points"] = {key: list(section.points) for key, section in parts.items()}
    data["unread"] = {key: what for key, what in failed.items() if what}
    data["ready_answers"] = await _count(user, "ready_answers")
    if edition == EVENING:
        data["open_loops"] = await _count(user, "open_loops")
    data[SECTIONS] = parts
    data[UNCHANGED] = unchanged
    data[VERBATIM] = [(key, section) for key, section in parts.items() if section.verbatim]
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
    says when, and an ``about`` whose item is dealt with since gets ``gone``. A section that fails, and a calendar that can't be read, keep what was stored; so does everything
    when the read takes longer than :data:`LIVE_SECONDS`."""
    now = clock.now()
    failed: Dict[str, str] = {}
    try:
        parts = await asyncio.wait_for(
            collect_async("briefing", user, speaks_for(now, b["edition"]), CORE_KEYS, b["edition"], failed), LIVE_SECONDS)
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

def plain_briefing(d: Dict[str, Any]) -> Dict[str, Any]:
    """The no-model version: always works, says the same things more plainly (only what changed since
    yesterday's)."""
    parts: List[Section] = list((d.get(SECTIONS) or {}).values())
    pts: List[str] = []
    if parts:
        pts = list(d.get("changed") or [])
        if d.get("edition") == EVENING and d.get("open_loops"):
            pts.append(f"{d['open_loops']} open loop(s)")
    else:
        w = d.get("weather")
        if w and w.get("temperature") is not None:
            hi = f", high {w['high']}°" if w.get("high") is not None else ""
            pts.append(f"{w['condition'].capitalize()}, {w['temperature']}°{hi}")
        evs = d.get("events") or []
        if evs:
            first = evs[0]
            more = f" + {len(evs) - 1} more" if len(evs) > 1 else ""
            pts.append(f"{first['time']} {first['title']}{more}")
        if (d.get("inbox") or {}).get("needs_you"):
            pts.append(f"{d['inbox']['needs_you']} notification(s) need you")
        if (d.get("suggestions") or {}).get("count"):
            pts.append(f"{d['suggestions']['count']} suggestion(s) waiting")
        for b in (d.get("people") or {}).get("birthdays", [])[:1]:
            pts.append(f"{b['name']}'s birthday " + ("today" if b["in_days"] == 0 else f"in {b['in_days']} days"))
        for r in (d.get("people") or {}).get("reach_out", [])[:1]:
            pts.append(f"Haven't talked to {r['name']} in {r['days_since']} days")
    evs = d.get("events") or []
    n = len(evs)
    head = "Tomorrow" if d.get("edition") == EVENING else d["weekday"]
    if n:
        headline = f"{head}: {n} event{'s' if n != 1 else ''}"
    else:
        headline = head if "events" in (d.get("unread") or {}) else f"{head}: a clear calendar"
    headline += "".join(p.headline for p in parts)
    return {"headline": headline, "points": pts[:6] or [NOTHING_NEW]}


_HIDDEN = ("calendar_ok", "unread", "ready_answers", ABOUT, "section_points", "changed", "yesterday", SECTIONS, UNCHANGED, VERBATIM,
           VERBATIM_KEYS)


def briefing_prompt(d: Dict[str, Any], user: Optional[User]) -> str:
    """The model prompt for ``user``'s briefing, written for them (their name, pronoun and context): the
    sections that changed since yesterday as data, the others by name only."""
    who = user_profile.for_user(user)
    his = who.possessive
    language = user_locale.language_name(user_locale.languages(user)[0], native=False)
    unchanged = list(d.get(UNCHANGED) or [])
    own = {key for key, _ in d.get(VERBATIM) or []}
    shown = {k: v for k, v in d.items() if k not in _HIDDEN and k not in unchanged and k not in own}
    # Text a connected app wrote (a task's title) follows the data, framed, naming the app; so does each line
    # that repeats it (core/authorship.py).
    lifted, apps_wrote = authorship.lift(shown)
    apps_wrote = f"{apps_wrote}\n" if apps_wrote else ""
    calendar = '' if d.get('calendar_ok', True) else '(The calendar could not be read today — say nothing about meetings.)'
    same = (f"Unchanged since yesterday's briefing (do not mention them): {', '.join(unchanged)}.\n"
            if unchanged else "")
    yesterday = (f"Yesterday's briefing said: {json.dumps(d['yesterday'], ensure_ascii=False)}\n"
                 if d.get("yesterday") else "")
    if d.get("yesterday") and authorship.lift(shown)[1]:
        said = d["yesterday"]
        said_lines = [str(said.get("headline") or ""), *[str(p) for p in said.get("points") or []]] \
            if isinstance(said, dict) else [json.dumps(said, ensure_ascii=False)]
        yesterday = "Yesterday's briefing said:\n" + "\n".join(authorship.frame_lines(said_lines, shown)) + "\n"
    keys = ", ".join(k for k in shown if k not in CORE_KEYS)
    changed = f"New since yesterday, most useful first: {json.dumps(d['changed'], ensure_ascii=False)}\n" \
        if d.get("changed") else ""
    if d.get("changed") and apps_wrote:
        changed = ("New since yesterday, most useful first:\n"
                   + "\n".join(authorship.frame_lines(d["changed"], shown)) + "\n")
    if d.get("edition") == EVENING:
        return f"""Write {who.name}'s evening note for tomorrow ({d['weekday']} {d['for_date']}). {who.pronoun.capitalize()} will glance at it on {his} phone before bed.

{who.about()}Now: {clock.describe_now()}

Tomorrow's data (JSON):
{json.dumps(lifted, ensure_ascii=False, indent=1)}
{apps_wrote}{calendar}
{same}{changed}
Return:
- `headline`: 3–8 words on the shape of tomorrow ("Early start, dentist at 8", "Quiet day, one bill due"). Any time in it must match the events.
- `points`: 2–4 short fragments (4–12 words): tomorrow's first event and when to leave if it matters, what is due tomorrow, how many loops are open (open_loops) when there are any, a bill due. Skip empty categories; never pad.
- `about`: one entry per point, in the same order, naming what it comes from: the key of the data above ({keys}), then "/" and that item's `id` (its exact title or name when it has no id) when the point is about one item, e.g. "tasks/4f2c", "events/Dentist", "weather"; "" when none fits.
Fragments, not sentences; no trailing periods; no emoji; no advice beyond the facts. Use 24h times. Write in {language}; keep names, event titles and task titles as written, in their own language."""
    return f"""Write {who.name}'s morning briefing. {who.pronoun.capitalize()} just woke up and will glance at it on {his} phone, watch and bedroom tablet.

{who.about()}Now: {clock.describe_now()}

Today's data (JSON):
{json.dumps(lifted, ensure_ascii=False, indent=1)}
{apps_wrote}{calendar}
{same}{yesterday}{changed}
Return:
- `headline`: 3–8 words capturing the shape of the day ("Busy morning, free after 2", "Quiet Friday, two things due"). Any time in it must match the events ("free after" only when nothing follows).
- `points`: 3–6 short fragments (4–12 words), leading with what changed since yesterday: the first event and anything time-critical, what's newly due, what a watch did or waits for, what needs {who.obj} in the Inbox, a bill due today, weather only if it matters (rain, heat, cold), birthdays, one person to reach out to. Never repeat a line of yesterday's briefing unless its number changed. Skip empty categories; never pad (fewer points is fine).
- `about`: one entry per point, in the same order, naming what it comes from: the key of the data above ({keys}), then "/" and that item's `id` (its exact title or name when it has no id) when the point is about one item, e.g. "tasks/4f2c", "events/Dentist", "weather"; "" when none fits.
Fragments, not sentences; no trailing periods; no emoji; no advice beyond the facts. Use 24h times. Write in {language}; keep names, event titles and task titles as written, in their own language."""


_SCHEMA = {"type": "object", "properties": {"headline": {"type": "string"},
                                            "points": {"type": "array", "items": {"type": "string"}},
                                            "about": {"type": "array", "items": {"type": "string"}}},
           "required": ["headline", "points", "about"]}


def _items(value: Any) -> List[Dict[str, Any]]:
    """The items a section's data lists: a list's own, or those of a mapping's lists."""
    lists = [value] if isinstance(value, list) else list(value.values()) if isinstance(value, dict) else []
    return [i for x in lists if isinstance(x, list) for i in x if isinstance(i, dict)]


def item_id(item: Dict[str, Any]) -> str:
    """What names an item of a section: its id, else its title / name / label."""
    return str(next((item[k] for k in ("id", "transaction_id", "title", "name", "label") if item.get(k)), ""))


def point_source(raw: Any, d: Dict[str, Any]) -> Dict[str, str]:
    """The model's "section/item" as {section, id}; an unknown section gives both empty, an unknown item no id."""
    key, _, ref = str(raw or "").strip().partition("/")
    if key not in d or key in CORE_KEYS:
        return {"section": "", "id": ""}
    ref = ref.strip()
    found = next((item_id(i) for i in _items(d[key])
                  if ref and ref in (item_id(i), i.get("title"), i.get("name"), i.get("label"))), "")
    return {"section": key, "id": found}


def sourced_points(raw_points: Any, raw_about: Any, d: Dict[str, Any]) -> Tuple[List[str], List[Dict[str, str]]]:
    """The model's points cleaned, and beside each what it is about (:func:`point_source`)."""
    raw_points = raw_points if isinstance(raw_points, list) else [raw_points]
    raw_about = raw_about if isinstance(raw_about, list) else []
    points: List[str] = []
    about: List[Dict[str, str]] = []
    for i, raw in enumerate(raw_points):
        clean = llm.clean_points([raw] if raw else [], 1, chars=140)
        if clean and len(points) < 6:
            points.append(clean[0])
            about.append(point_source(raw_about[i] if i < len(raw_about) else "", d))
    return points, about


async def compose(d: Dict[str, Any], user: User) -> Dict[str, Any]:
    """Headline + points for ``user``'s briefing data (the plain version when the
    model fails, and while the monthly budget holds background work)."""
    if llm.configured("briefs") and not budget.holds("wake_briefing"):
        try:
            with users.acting_as(user):  # usage is theirs
                raw = await llm.complete_json(briefing_prompt(d, user), _SCHEMA, job="briefs", temperature=0.3,
                                              purpose="wake_briefing")
            points, about = sourced_points(raw.get("points"), raw.get("about"), d)
            headline = re.sub(r"\s+", " ", str(raw.get("headline") or "")).strip().rstrip(".")[:80]
            if headline and points:
                return {"headline": headline, "points": points, "about": about, "model": True}
        except Exception as e:
            logger.warning(f"Briefing: the model failed, using the plain version ({e})")
    plain = plain_briefing(d)
    said = {p: key for key, lines in (d.get("section_points") or {}).items() for p in lines}
    return {**plain, "about": [{"section": said.get(p, ""), "id": ""} for p in plain["points"]], "model": False}


NOTHING_NEW = "Nothing new since yesterday"


def with_verbatim(text: Dict[str, Any], verbatim: List[Tuple[str, Section]]) -> Dict[str, Any]:
    """The written briefing ``text`` with the lines sections say word for word around its points (each about the
    item of the section whose title it is)."""
    def lines(name: str) -> List[Tuple[str, Dict[str, str]]]:
        return [(line, {"section": key, "id": next((item_id(i) for i in _items(section.data) if i.get("title") == line), "")})
                for key, section in verbatim for line in getattr(section, name)]

    first, last = lines("first"), lines("last")
    if not first and not last:
        return text
    written = [p for p in zip(text["points"], text["about"]) if p[0] != NOTHING_NEW]
    said = first + written[:max(0, POINTS_MAX - len(first) - len(last))] + last
    return {**text, "points": [p for p, _ in said], "about": [a for _, a in said]}


async def build_and_store(user: User, trigger: str, edition: str = MORNING) -> Dict[str, Any]:
    """Build ``user``'s briefing of today (``edition``) and store it (replacing one made earlier today)."""
    async with _build_locks.setdefault(user.id, asyncio.Lock()):
        d = await gather(user, edition)
        verbatim = d.pop(VERBATIM)
        text = with_verbatim(await compose({**d, VERBATIM: verbatim}, user), [*own_lines(user, d), *verbatim])
        d[VERBATIM_KEYS] = [key for key, _ in verbatim]
        d.pop(SECTIONS, None)
        d.pop(UNCHANGED, None)
        d["model"] = text.pop("model", False)
        d[ABOUT] = text.pop("about", [])
        with get_db_connection() as conn:
            prev = conn.execute("SELECT delivered_at FROM briefings WHERE user_id = ? AND date = ? AND edition = ?",
                                (user.id, d["date"], edition)).fetchone()
            conn.execute(
                "INSERT OR REPLACE INTO briefings (user_id, date, edition, headline, points, data, trigger, "
                "created_at, delivered_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user.id, d["date"], edition, text["headline"], json.dumps(text["points"], ensure_ascii=False),
                 json.dumps(d, ensure_ascii=False), trigger, _now_iso(), prev["delivered_at"] if prev else None))
            conn.commit()
        logger.info(f"Briefing ({edition}) of user {user.id} for {d['date']} built ({trigger}, model={d['model']}): "
                    f"{text['headline']}")
        return get_today(user, edition) or {}


def composing(user: User) -> bool:
    """Whether a briefing of ``user`` is being written right now."""
    lock = _build_locks.get(user.id)
    return lock is not None and lock.locked()


async def ensure_today(user: User, trigger: str, edition: str = MORNING) -> Dict[str, Any]:
    return get_today(user, edition) or await build_and_store(user, trigger, edition)


def push_payload(b: Dict[str, Any], counts: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """The phone's ``briefing`` event: the stored briefing ``b`` plus the
    addons' ``counts`` (e.g. ``due`` from tasks, ``needs_you`` from inbox)."""
    d = b.get("data") or {}
    evs = d.get("events") or []
    return {"date": b["date"], "edition": b.get("edition", MORNING), "headline": b["headline"], "points": b["points"],
            "next_event": (f"{evs[0]['time']} {evs[0]['title']}" if evs else None),
            "due": (counts or {}).get("due", 0),
            "needs_you": (d.get("inbox") or {}).get("needs_you", (counts or {}).get("needs_you", 0))}


def counts(user: User) -> Dict[str, int]:
    """The addons' counts for the briefing's push (their sections' ``counts``, now)."""
    out: Dict[str, int] = {}
    for p in sections(user, clock.now()).values():
        for k, v in p.counts.items():
            out[k] = out.get(k, 0) + v
    return out


def _mark_delivered(b: Dict[str, Any], user: User, at: Optional[str]) -> None:
    with get_db_connection() as conn:
        conn.execute("UPDATE briefings SET delivered_at = ? WHERE user_id = ? AND date = ? AND edition = ?",
                     (at, user.id, b["date"], b.get("edition", MORNING)))
        conn.commit()


async def deliver(b: Dict[str, Any], user: User) -> bool:
    """Push the briefing to ``user``'s channels (the morning's as the ``briefing`` event, the evening's as a
    plain notification) and, with ``BRIEFING_TELEGRAM``, to them on Telegram. Marked delivered before it is sent
    (what it says is then told: core/speak.py), and not delivered after all when it reached nobody."""
    edition = b.get("edition", MORNING)
    _mark_delivered(b, user, _now_iso())
    if edition == EVENING:
        ok = await notify_mod.push_notify(user, b["headline"], "\n".join("• " + p for p in b["points"]),
                                          tag="briefing-evening", about="briefing", label="Your briefing", hours=10)
    else:
        payload = push_payload(b, await asyncio.to_thread(counts, user))
        res = await notify_mod.send(user, notify_mod.Message(kind="briefing", data=payload, about="briefing",
                                                             label="Your briefing", hours=6))
        ok = any(res.values())
    if BRIEFING_TELEGRAM:
        ok = await notify(user, "☀️ " + b["headline"] + "\n\n" + "\n".join("• " + p for p in b["points"])) or ok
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


def _evening_due(user: User, now: datetime.datetime) -> bool:
    at = evening_time(user)
    return bool(at) and now.strftime("%H:%M") >= at and get_today(user, EVENING) is None


async def _evening_for(user: User) -> bool:
    b = await build_and_store(user, "evening", EVENING)
    await deliver(b, user)
    return True


async def evening_once(now: Optional[datetime.datetime] = None) -> Dict[str, bool]:
    """Build and deliver the evening edition of every user who gets briefings, set a time for it, and has
    none today once that time has come (each as that user). user id → whether one was made."""
    now = now or clock.now()
    return await composers.for_each("Evening briefing", lambda u: reachable(u) and _evening_due(u, now),
                                    _evening_for)


async def fallback_loop(interval_seconds: int = 60) -> None:
    """Build each user's briefing at ``BRIEFING_FALLBACK_TIME`` when no wake came, and evening editions when
    due."""
    while True:
        await fallback_once()
        await evening_once()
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
        await meetings_once()
        await asyncio.sleep(interval_seconds)
