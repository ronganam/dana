"""When Dana says something nobody asked for (docs/speak.md): the one place that decides, for every such
message, whether it is said now, waits for a good moment, is only shown quietly, or is left out.

An add-on declares what it may say (``Addon(says=(SayKind("late", "A refund or delivery is late",
level="moment"),))``) and says it::

    await speak.say(user, speak.Say("money.late", key="refund:812", title="A refund is late",
                                    text="Expected 3 December", why="It was promised in 14 days",
                                    link="/money", data={"id": 812}))

- :func:`decide` is the rules, pure: the first that matches wins. The user chooses a level per kind and how many
  messages a day (core/speak_choices.py).
- What waits (``held``) is said at a **moment**: in the morning's briefing after waking, on getting home, at the
  end of a drive, else at 12:30 and 18:30. Everything waiting that is still true (``@addon.still_true``) goes out
  as one message. :func:`tick` runs every minute and at the end of a drive; :func:`for_briefing` gives the
  briefing its lines.
- Written down first, then sent (one transaction decides and stores), so two events at once never say a thing
  twice or pass the day's number, and a crash in between loses a message instead of repeating it. What no channel
  delivered is shown quietly.
"""

import asyncio
import datetime
import json
import logging
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core import briefing, clock, notify, routine, shade, signal_history, speak_store, users, wake, wake_window, webpush, wrist, zones
from core.addons import registry
from core.addons.hooks import MOMENT, NEVER, NOW, QUIET as LEVEL_QUIET, SayKind, one_line
from core.cards import clip
from core.db import connection
from core.speak_store import BRIEFING, DEADLINE, DROPPED, HELD, MESSAGES, PER_DAY, QUIET, SAID, URGENT, URGENT_PER_DAY, Row
from core.users import User

logger = logging.getLogger(__name__)

TITLE_MAX, TEXT_MAX, WHY_MAX, KEY_MAX, DATA_MAX = 120, 300, 200, 200, 12000
# While driving only what helps for less than this is said.
DRIVING_URGENT = datetime.timedelta(minutes=20)
# A car that was entered this long ago and never left is a lost signal, not a drive.
DRIVE_MAX = datetime.timedelta(hours=3)
# How long after getting home a message comes, and how late it still counts as getting home / as a drive's end.
HOME_AFTER, ARRIVED_MAX = datetime.timedelta(minutes=5), datetime.timedelta(minutes=30)
# The moments that come on any day, and how long after its time each still counts.
MIDDAY, EVENING = datetime.time(12, 30), datetime.time(18, 30)
FIXED = (("midday", MIDDAY), ("evening", EVENING))
FIXED_FOR = datetime.timedelta(hours=2)
# Without any sign of the user, they are taken to be up between these hours.
UP_FROM, UP_UNTIL = 8, 22
# With a wake signal: when the morning's briefing is expected, after the wake window opens.
WAKE_AFTER_START = datetime.timedelta(hours=2)
STILL_TRUE_SECONDS = 20.0
# A briefing says at most this many waiting things; quiet ones share one line of this length.
BRIEFING_ITEMS, LINE_MAX, UNSEEN_DAYS = 6, 140, 2
# What a held thing waits for (``says.moment``); ``LAST``: it was passed over at one moment already.
MORNING, DRIVE, NEXT, LAST, LATER = "morning", "drive", "next", "last", "later"
# The answers a message offers (the page and the day's line also offer "Later").
ANSWERS = ({"answer": "useful", "label": "Useful"}, {"answer": "knew", "label": "I knew"},
           {"answer": "less", "label": "Less like this"})
SHOWN = "Shown quietly, as you like it for these"


@dataclass(frozen=True)
class Say:
    """One thing to tell ``user`` unasked. ``kind``: ``<addon>.<name>`` of a declared
    :class:`~core.addons.hooks.SayKind`. ``key``: what it is about; the same kind and key is said once.
    ``title`` and ``text``: what they read (others' words in it are shown as plain text, cleaned and cut);
    ``why``: how Dana knows, for the page. ``by``: the last moment it still helps; ``until``: when it stops being
    worth anything (both aware). ``link``: a path inside Dana it opens. ``data``: what the kind's
    ``@addon.still_true`` needs. ``message``: a ready message for a kind with a push of its own; without one it is
    a plain notification. ``card``: the id of the Now card that is about the same thing (docs/shade.md)."""
    kind: str
    key: str
    title: str
    text: str = ""
    why: str = ""
    by: Optional[datetime.datetime] = None
    until: Optional[datetime.datetime] = None
    link: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    message: Optional[notify.Message] = None
    card: str = ""


@dataclass(frozen=True)
class Decision:
    """What became of it: ``state`` (``said`` | ``held`` | ``quiet`` | ``dropped``) and ``reason``, a sentence the
    page shows. ``moment``: what a held thing waits for, or when it was said. ``id``: its row ("" when it was
    left out as already told)."""
    state: str
    reason: str
    moment: str = ""
    id: str = ""


@dataclass(frozen=True)
class Facts:
    """What :func:`decide` goes by: the kind's ``level`` for the user, whether this was told before (``known``),
    how many messages they want a day and got (``said_today``; ``hard_today``: those that could not wait, said after the number was used up), whether
    they sleep or drive, and ``next_moment``: when something held now is said at the latest."""
    now: datetime.datetime
    level: str
    next_moment: datetime.datetime
    known: bool = False
    per_day: int = PER_DAY
    said_today: int = 0
    hard_today: int = 0
    asleep: bool = False
    driving: bool = False
    urgent: int = URGENT_PER_DAY


def decide(say: Say, f: Facts) -> Decision:
    """What to do with ``say``: the first rule that matches (docs/speak.md, "The rules")."""
    if f.level == NEVER:
        return Decision(DROPPED, "You asked not to hear about this")
    if f.known:
        return Decision(DROPPED, "Already told you")
    if say.until is not None and say.until <= f.now:
        return Decision(DROPPED, "It came too late to matter")
    if f.level == LEVEL_QUIET:
        return Decision(QUIET, SHOWN)
    if f.per_day <= 0:
        return Decision(QUIET, "Shown quietly: you asked for no messages")
    if say.by is not None and say.by <= f.now:
        return Decision(QUIET, "It came too late to help")
    before_next = say.by is not None and say.by < f.next_moment
    if f.asleep:
        if before_next:
            return Decision(QUIET, "You were asleep, and it could not wait for the morning")
        return Decision(HELD, "You were asleep, so it waits for the morning", MORNING)
    if f.driving and not (say.by is not None and say.by - f.now <= DRIVING_URGENT):
        return Decision(HELD, "You were driving, so it waits until you stop", DRIVE)
    if before_next:
        if f.said_today < f.per_day:
            return Decision(SAID, "It could not wait", NOW)
        if f.hard_today < f.urgent:
            return Decision(SAID, "It could not wait", DEADLINE)
        return Decision(QUIET, "Too many things could not wait today")
    if f.level == NOW and f.said_today < f.per_day:
        return Decision(SAID, "Said as it happened", NOW)
    if f.level == MOMENT:
        return Decision(HELD, "Waits for a good moment", NEXT)
    if say.by is not None:  # it helps only until then: held, it is one of the few that cannot wait when the time comes
        return Decision(HELD, "You had enough messages, so it waits until it can't", NEXT)
    return Decision(QUIET, "You had enough messages today")


# --- What a thing says -------------------------------------------------------------------

def kinds(user: User) -> Dict[str, SayKind]:
    """Every kind the add-ons active for ``user`` may say, by its full name, in add-on order."""
    return {f"{name}.{k.name}": k for name in registry.active_addons(user) for k in registry.get_addon(name).says}


def levels(conn: Any, user: User) -> Dict[str, str]:
    """Each of :func:`kinds` with the level it has for ``user``: their own, else where it starts."""
    own = speak_store.chosen(conn, user)
    return {name: own.get(name, {}).get("level") or k.level for name, k in kinds(user).items()}


def apart() -> Tuple[str, ...]:
    """The kinds counted by themselves (``SayKind(per_day=)``)."""
    return tuple(f"{a.name}.{k.name}" for a in registry.all_addons() for k in a.says if k.per_day)


def number(conn: Any, user: User, name: str) -> int:
    """The daily number ``name`` has for ``user``: ``messages``, ``urgent`` or a kind counted by itself."""
    if name == MESSAGES:
        return speak_store.per_day(conn, user)
    own = speak_store.number(conn, user, name)
    return own if own is not None else URGENT_PER_DAY if name == URGENT else _declared(name).per_day


def per_day(user: User, kind: str) -> int:
    """How many of ``kind``, one counted by itself, ``user`` wants a day."""
    with connection() as conn:
        return number(conn, user, kind)


def _today(conn: Any, user: User, kind: str, now: datetime.datetime) -> Tuple[int, int, int, int]:
    """What bounds ``kind`` today: ``(per_day, said_today, urgent, hard_today)``; of one counted by itself, only its own."""
    if kind in apart():
        return number(conn, user, kind), speak_store.counts(conn, user, _day_start(now), kind=kind)[0], 0, 0
    said, hard = speak_store.counts(conn, user, _day_start(now), apart=apart())
    return number(conn, user, MESSAGES), said, number(conn, user, URGENT), hard


def _declared(kind: str) -> SayKind:
    addon, _, name = str(kind).partition(".")
    found = next((k for a in registry.all_addons() if a.name == addon for k in a.says if k.name == name), None)
    if found is None:
        raise ValueError(f"{kind!r} is not declared: add SayKind({name!r}, …) to the {addon} addon's says=")
    return found


def _aware(what: str, at: Optional[datetime.datetime]) -> None:
    if at is not None and at.tzinfo is None:
        raise ValueError(f"Say {what}= must be an aware time")


def _clean(s: Say) -> Say:
    """``s`` as it is kept: words on one line without control and invisible characters, cut; the rest checked."""
    if not isinstance(s.key, str) or not s.key.strip() or len(s.key) > KEY_MAX:
        raise ValueError(f"Say key= must be 1 to {KEY_MAX} characters")
    title = clip(one_line(s.title), TITLE_MAX)
    if not title:
        raise ValueError("Say title= must be words")
    _aware("by", s.by)
    _aware("until", s.until)
    if s.link and webpush.dana_path(s.link) is None:
        raise ValueError("Say link= must be a path inside Dana (/money)")
    if s.message is not None and not isinstance(s.message, notify.Message):
        raise ValueError("Say message= takes a core.notify.Message")
    for what, value in (("data", s.data), ("message", asdict(s.message) if s.message else {})):
        try:
            size = len(json.dumps(value, ensure_ascii=False).encode())
        except (TypeError, ValueError) as e:
            raise ValueError(f"Say {what}= must be plain JSON: {e}") from None
        if not isinstance(value, dict) or size > DATA_MAX or speak_store.MESSAGE in value:
            raise ValueError(f"Say {what}= must be a mapping of at most {DATA_MAX} bytes")
    return replace(s, title=title, text=clip(one_line(s.text), TEXT_MAX), why=clip(one_line(s.why), WHY_MAX))


async def say(user: User, s: Say) -> Decision:
    """Tell ``user`` something unasked, or not: decided by :func:`decide`, kept, and sent when it is said now.

    Raises:
        ValueError: a kind no add-on declares, a link outside Dana, a naive time, no title or key.
    """
    default = _declared(s.kind).level
    s = _clean(s)
    if s.kind not in kinds(user):
        return Decision(DROPPED, "The add-on it comes from is off")
    now = clock.now()
    asleep, driving = await _asleep(user, now), _driving(user, now)
    upcoming = _next_moment(user, now)
    with speak_store.write() as conn:
        told, dropped = speak_store.known(conn, user, s.kind, s.key)
        most, said, urgent, hard = _today(conn, user, s.kind, now)
        level = speak_store.chosen(conn, user).get(s.kind, {}).get("level") or default
        d = decide(s, Facts(now, level, upcoming, told, most, said, hard, asleep, driving, urgent=urgent))
        if d.state == DROPPED and (told or dropped):
            return d
        now = speak_store.stamp(conn, user, now)
        say_id = speak_store.add(
            conn, user, kind=s.kind, key=s.key, title=s.title, text=s.text, why=s.why, link=s.link,
            data={**s.data, **({CARD: s.card} if s.card else {})},
            message=asdict(s.message if d.state == SAID and not driving else _calm(s.message)) if s.message is not None and d.state != DROPPED else None, state=d.state,
            reason=d.reason, moment=d.moment, by=s.by, until=s.until, now=now, replace=dropped)
        row = speak_store.get(conn, user, say_id)
    logger.info(f"{s.kind} for user {user.id}: {d.state} ({d.reason})")
    if d.state == SAID and row is not None and not await _deliver(user, [row], now):
        d = Decision(QUIET, UNREACHED)
    return replace(d, id=say_id)


def _calm(m: notify.Message) -> notify.Message:
    """``m`` without what lights a screen (``full``): it was for the minute it was made, and nothing opens in front of who drives."""
    card = m.data.get(wrist.KEY)
    data = {k: v for k, v in m.data.items() if k != "full"}
    return replace(m, data={**data, **({wrist.KEY: {k: v for k, v in card.items() if k != "full"}} if isinstance(card, dict) else {})})


def told(user: User, kind: str, about: str) -> bool:
    """Whether something of ``kind`` whose key starts with ``about`` + ":" went out to ``user`` (kept 60 days)."""
    with connection() as conn:
        return speak_store.said_about(conn, user, kind, f"{about}:")


# --- Sending ----------------------------------------------------------------------------

UNREACHED = "Dana could not reach you, so it is only shown"


# Where a thing's Now card is kept with it (``says.data``).
CARD = "now_card"


def _lane(row: Row) -> Dict[str, Any]:
    """Where a thing shows (core/shade.py): its kind, the kind's words, and whether it asks for the user."""
    k = _declared(row["kind"])
    if k.own_place:
        return {}
    return {"about": row["kind"], "label": k.label, "lane": shade.NEED if k.needs else shade.KNOW}


def message_of(row: Row) -> notify.Message:
    """The message of one thing: its own when the kind made one, else a plain notification; with ``say``, the
    answers it offers, in its data."""
    offer = {"id": row["id"], "answers": [dict(a) for a in ANSWERS]}
    if row["message"]:
        ready = notify.Message(**row["message"])
        # What has a place of its own has its own answers there.
        return replace(ready, data={**ready.data, **({} if _declared(row["kind"]).own_place else {"say": offer})}, **_lane(row))
    data = {"title": row["title"], "text": row["text"], "tag": f"say-{row['id']}", "channel": "messages", "say": offer}
    if row["link"]:
        data["open"] = row["link"]
    return notify.Message(text="\n".join(x for x in (row["title"], row["text"]) if x), kind="notify", data=data,
                          card=str(row["data"].get(CARD) or ""), **_lane(row))


def bundle_of(user: User, rows: Sequence[Row]) -> Optional[notify.Message]:
    """One message for several things (opened, it shows the day, where each has its answers). ``items``: each as its own
    notification, in its lane: an app that knows lanes shows those, with one sound. None when the user keeps all of
    them off their notifications."""
    items = []
    for m in (message_of(r) for r in rows):
        to = shade.route(user, about=m.about, label=m.label, lane=m.lane, data=m.data, card=m.card)
        if to.lane != shade.OFF:
            items.append({**m.data, **to.mark()})
    if not items:
        return None
    title, text = f"{len(rows)} things", "\n".join(f"• {r['title']}" for r in rows)
    return notify.Message(text=f"{title}:\n{text}", kind="notify",
                          data={"title": title, "text": text, "tag": f"say-{rows[0]['id']}", "channel": "messages",
                                "lane": shade.NEED if any(i["lane"] == shade.NEED for i in items) else shade.KNOW, "items": items})


async def _deliver(user: User, rows: Sequence[Row], now: datetime.datetime) -> bool:
    """Send what was just marked as said, as one message; what reached nobody is only shown."""
    try:
        message = message_of(rows[0]) if len(rows) == 1 else bundle_of(user, rows)
        reached = message is None or any((await notify.send(user, message)).values())
    except Exception as e:
        logger.error(f"Saying {len(rows)} thing(s) to user {user.id} failed: {e}", exc_info=True)
        reached = False
    if not reached:
        with speak_store.write() as conn:
            speak_store.move(conn, user, [r["id"] for r in rows], QUIET, UNREACHED, "", now, only=SAID)
    return reached


# --- The user's day ----------------------------------------------------------------------

def _day_start(now: datetime.datetime) -> datetime.datetime:
    """When the day that ``now`` belongs to began (``routine.DAY_START``)."""
    return datetime.datetime.combine(routine.day_of(now), datetime.time(routine.DAY_START), tzinfo=clock.get_timezone())


async def _asleep(user: User, now: datetime.datetime) -> bool:
    """Whether ``user`` sleeps, as far as Dana can tell: no sign of them at all counts as sleep at night."""
    try:
        p = await wake.presence(user, now.astimezone(datetime.timezone.utc))
    except Exception as e:
        logger.warning(f"Presence of user {user.id} failed: {e}")
        p = None
    if p is not None and p.known:
        return p.asleep
    return not (UP_FROM <= now.hour < UP_UNTIL or (now.hour < UP_UNTIL and wake.done_today(user, now.date().isoformat())))


def _last(user: User, signal: str, now: datetime.datetime, back: datetime.timedelta) -> Optional[Any]:
    rows = signal_history.transitions(user, [signal], now - back, now)
    return rows[-1] if rows else None


def _driving(user: User, now: datetime.datetime) -> bool:
    last = _last(user, "car", now, DRIVE_MAX)
    return last is not None and last.action == "enter"


def _at(day: datetime.date, time: datetime.time) -> datetime.datetime:
    return datetime.datetime.combine(day, time, tzinfo=clock.get_timezone())


def _next_moment(user: User, now: datetime.datetime) -> datetime.datetime:
    """The next moment that comes by itself (getting home or parking may come before it): the wake, where the user
    has a wake signal, 12:30 or 18:30."""
    today, wakes = now.date(), wake.available(user)

    def morning(day: datetime.date) -> datetime.datetime:
        start = datetime.time.fromisoformat(wake_window.get(user).start)
        return min(_at(day, start) + WAKE_AFTER_START, _at(day, MIDDAY)) if wakes else _at(day, MIDDAY)

    coming = [_at(today, t) for _, t in FIXED]
    if not wake.done_today(user, today.isoformat()):
        coming.append(morning(today))
    return min((t for t in coming if t > now), default=morning(today + datetime.timedelta(days=1)))


def _due(user: User, now: datetime.datetime) -> List[str]:
    """The moments that came and were not used yet, each taken here (once, also across a restart)."""
    found: List[Tuple[str, str]] = []
    car = _last(user, "car", now, ARRIVED_MAX)
    if car is not None and car.action == "leave" and not car.late:
        found.append(("drive", speak_store.utc(car.at) or ""))
    place = _last(user, "location", now, datetime.timedelta(hours=12))
    if place is not None and place.action == "arrive" and not place.late and HOME_AFTER <= now - place.at <= ARRIVED_MAX \
            and place.zone.casefold() in ("home", zones.home_name(user).casefold()):
        found.append(("home", speak_store.utc(place.at) or ""))
    found += [(name, now.date().isoformat()) for name, t in FIXED
              if _at(now.date(), t) <= now < _at(now.date(), t) + FIXED_FOR]
    return [name for name, stamp in found if speak_store.claim(user, name, stamp)]


# --- Saying what waited -------------------------------------------------------------------

async def _still_true(user: User, row: Row) -> Optional[bool]:
    """Whether ``row`` still holds, as its add-on says; None when it did not answer."""
    addon, _, name = row["kind"].partition(".")
    hook = registry.addon_hook_keyed("still_true", addon, name, user)
    if hook is None:
        return None
    try:
        with users.acting_as(user):
            answer = await asyncio.wait_for(hook.func(user, row["key"], dict(row["data"])), STILL_TRUE_SECONDS)
        return None if answer is None else bool(answer)
    except Exception as e:
        logger.warning(f"Whether {row['kind']} still holds for user {user.id}: {type(e).__name__}: {e}")
        return None


def _held(user: User) -> List[Row]:
    with connection() as conn:
        return speak_store.held(conn, user)


def _expire(user: User, now: datetime.datetime) -> None:
    """What waits past its time: left out when it is worth nothing any more, only shown when it no longer helps."""
    rows = _held(user)
    gone = [r["id"] for r in rows if r["until_at"] and speak_store.when(r["until_at"]) <= now]
    late = [r["id"] for r in rows if r["by_at"] and speak_store.when(r["by_at"]) <= now and r["id"] not in gone]
    if not gone and not late:
        return
    with speak_store.write() as conn:
        speak_store.move(conn, user, gone, DROPPED, "It waited too long to matter", "", now)
        speak_store.move(conn, user, late, QUIET, "No good moment came in time", "", now)


def _settle(user: User, now: datetime.datetime) -> None:
    """What a delivered briefing said was told: the things that waited are said, the quiet ones seen."""
    open_ids = {r["id"] for r in _held(user)} | {r["id"] for r in speak_store.listed(user, states=(QUIET,), unseen=True)}
    if not open_ids:
        return
    b = briefing.get_today(user)
    at = speak_store.when((b or {}).get("delivered_at"))
    told = [i["id"] for i in _told(b) if i["id"] in open_ids]
    if at is None or not told:
        return
    with speak_store.write() as conn:
        speak_store.move(conn, user, told, SAID, "It was in your briefing", BRIEFING, at)
        speak_store.seen(conn, user, told, at)


def _told(b: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The things a stored briefing says."""
    section = ((b or {}).get("data") or {}).get(SECTION)
    return [i for i in (section or {}).get("items") or [] if isinstance(i, dict) and i.get("id")]


def _hard(row: Row, now: datetime.datetime, upcoming: datetime.datetime, driving: bool) -> bool:
    """Whether a thing that waits cannot wait for the next moment."""
    by = speak_store.when(row["by_at"])
    return by is not None and (by - now <= DRIVING_URGENT or (not driving and by < upcoming))


def _by_night(row: Row, now: datetime.datetime) -> bool:
    """What waits for the morning is not said in the night it came."""
    return row["moment"] == MORNING and not routine.DAY_START <= now.hour < UP_UNTIL


async def tick(user: User, now: Optional[datetime.datetime] = None) -> int:
    """Say what waited, when a good moment has come (every minute, and as a drive ends). Returns how many things
    were said."""
    now = now or clock.now()
    if briefing.composing(user):  # it is saying what waited right now
        return 0
    _settle(user, now)
    _expire(user, now)
    if await _asleep(user, now):
        return 0
    driving = _driving(user, now)
    due = [] if driving else _due(user, now)
    rows = [r for r in _held(user) if not _by_night(r, now)]
    upcoming = _next_moment(user, now)
    hard = {r["id"] for r in rows if _hard(r, now, upcoming, driving)}
    if due:
        return await _release(user, rows, due[0], hard, now)
    # What is counted by itself waited only for the user to be up or parked: no moment gathers it.
    free = {r["id"] for r in rows if not driving and r["kind"] in apart() and r["moment"] in (MORNING, DRIVE)} - hard
    n = await _release(user, [r for r in rows if r["id"] in free], "wake", hard, now) if free else 0
    return n + (await _release(user, [r for r in rows if r["id"] in hard], DEADLINE, hard, now) if hard else 0)


async def woke(user: User) -> int:
    """``user`` is up. Their briefing says what waited; without one it is said now."""
    if briefing.reachable(user):
        return 0
    now = clock.now()
    _expire(user, now)
    return await _release(user, _held(user), "wake", set(), now)


async def _sift(user: User, rows: Sequence[Row], now: datetime.datetime) -> List[str]:
    """The ids of ``rows`` that may still be said: the others are left out (no longer true, a kind the user turned
    off) or only shown (nobody could tell, a kind that became quiet)."""
    true = dict(zip((r["id"] for r in rows), await asyncio.gather(*(_still_true(user, r) for r in rows))))
    with speak_store.write() as conn:
        now_levels, by_kind = levels(conn, user), {k: number(conn, user, k) <= 0 for k in (MESSAGES, *apart())}
        good: List[str] = []
        for r in rows:
            level = now_levels.get(r["kind"], NEVER)
            none = by_kind.get(r["kind"], by_kind[MESSAGES])
            asked = r["moment"] == LATER  # the user asked to hear this one again
            if true[r["id"]] is False:
                to = (DROPPED, "No longer true")
            elif r["kind"] not in now_levels:
                to = (DROPPED, "The add-on it comes from is off")
            elif level == NEVER:
                to = (DROPPED, "You asked not to hear about this")
            elif true[r["id"]] is None:
                to = (QUIET, "Dana could not check that it still holds, so it is only shown")
            elif (level == LEVEL_QUIET or none) and not asked:
                to = (QUIET, SHOWN)
            else:
                good.append(r["id"])
                continue
            speak_store.move(conn, user, [r["id"]], *to, "", now)
    return good


async def _release(user: User, rows: Sequence[Row], moment: str, hard: set, now: datetime.datetime) -> int:
    """Say ``rows`` together at ``moment``: all of them while the day's number allows one more message, else only
    what cannot wait (marked :data:`DEADLINE`, one of the day's few extra) and what the user asked for again. The rest gets one more moment, then is only shown; what helps only
    until some time (``by``) goes on waiting instead: it is said when it cannot wait any more. What is counted by itself
    goes out one by one, each with its buttons, while its own number allows."""
    alone = [r for r in rows if r["kind"] in apart()]
    said = 0
    for r in alone:
        said += await _release_some(user, [r], SAID_WHEN.get(r["moment"], moment), hard, now)
    rest = [r for r in rows if r not in alone]
    return said + (await _release_some(user, rest, moment, hard, now) if rest else 0)


async def _release_some(user: User, rows: Sequence[Row], moment: str, hard: set, now: datetime.datetime) -> int:
    """:func:`_release` for things told in one message, all bounded by the same number."""
    good = await _sift(user, rows, now) if rows else []
    if not good or briefing.composing(user):  # one began meanwhile: it says what waited
        return 0
    _settle(user, now)
    with speak_store.write() as conn:
        waiting = {r["id"]: r for r in speak_store.held(conn, user)}  # as it is now: another event may have said it
        fresh = [waiting[i] for i in good if i in waiting]
        most, said, urgent, hard_said = _today(conn, user, rows[0]["kind"], now)
        may_hard, room = hard_said < urgent, said < most
        go = [r for r in fresh if room or r["moment"] == LATER or (r["id"] in hard and may_hard)]
        stay = [r for r in fresh if r not in go]
        ends = [r for r in stay if r["id"] in hard or r["moment"] == LAST and not r["by_at"]]
        now = speak_store.stamp(conn, user, now)
        speak_store.move(conn, user, [r["id"] for r in stay if r["moment"] != LAST and r not in ends], HELD,
                         "You had enough messages, so it waits for one more moment", LAST, now)
        speak_store.move(conn, user, [r["id"] for r in ends], QUIET, "You had enough messages today", "", now)
        extra = [r["id"] for r in go if not room and r["id"] in hard and r["moment"] != LATER]
        speak_store.move(conn, user, extra, SAID, SAID_AT[DEADLINE], DEADLINE, now)
        speak_store.move(conn, user, [r["id"] for r in go if r["id"] not in extra], SAID, SAID_AT.get(moment, ""),
                         NOW if moment == DEADLINE else moment, now)
    if not go:
        return 0
    logger.info(f"{len(go)} thing(s) for user {user.id} said at {moment}")
    return len(go) if await _deliver(user, go, now) else 0


# A thing counted by itself that waited for the user to be up, or parked, says so whichever moment it goes out at.
SAID_WHEN = {MORNING: "wake", DRIVE: "drive"}
SAID_AT = {"wake": "Waited until you were up", "home": "Waited until you were home", "drive": "Waited until you parked",
           "midday": "Waited for a good moment", "evening": "Waited for a good moment", DEADLINE: "It could not wait"}


# --- The briefing -------------------------------------------------------------------------

# The briefing section's key (addons/essentials declares it).
SECTION = "noticed"


async def for_briefing(user: User) -> Optional[Dict[str, Any]]:
    """What ``user``'s briefing says word for word: ``{items: [{id, title, waited}], first: [line], last: [line]}``.
    After waking: each thing that waited (``first``); always: the quiet ones not seen yet, on one
    line (``last``). One that was delivered keeps saying what it said. None for nothing."""
    before = briefing.get_today(user)
    if before and before.get("delivered_at"):
        return _lines(_told(before))
    now = clock.now()
    waited: List[Row] = []
    if wake.done_today(user, now.date().isoformat()):
        _expire(user, now)
        rows = [r for r in _held(user) if r["kind"] not in apart()]  # those come right after, each with its buttons
        good = await _sift(user, rows, now) if rows else []
        waited = [r for r in rows if r["id"] in good][:BRIEFING_ITEMS]
    unseen = speak_store.listed(user, states=(QUIET,), unseen=True, since=now - datetime.timedelta(days=UNSEEN_DAYS),
                                limit=BRIEFING_ITEMS)
    with connection() as conn:
        now_levels = levels(conn, user)
    unseen = [r for r in unseen if now_levels.get(r["kind"], NEVER) != NEVER
              and not (r["until_at"] and speak_store.when(r["until_at"]) <= now)]
    true = await asyncio.gather(*(_still_true(user, r) for r in unseen))
    quiet: List[Row] = []
    for r in (r for r, t in zip(unseen, true) if t):
        if len(_also([*quiet, r])) > LINE_MAX:
            break  # it stays unseen, for the next one
        quiet.append(r)
    return _lines([{"id": r["id"], "title": r["title"], "waited": True} for r in waited]
                  + [{"id": r["id"], "title": r["title"], "waited": False} for r in quiet])


def _also(items: Sequence[Dict[str, Any]]) -> str:
    return "Also noticed: " + "; ".join(i["title"] for i in items)


def _lines(items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    quiet = [i for i in items if not i.get("waited")]
    return {"items": items, "first": [i["title"] for i in items if i.get("waited")],
            "last": [_also(quiet)] if quiet else []} if items else None
