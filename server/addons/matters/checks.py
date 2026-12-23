"""What does not add up (docs/matters.md, "The checks"): pure functions on plain values.

Each compares only what both sides really have and answers a :class:`Found`, or nothing when it is not certain. A
:class:`Found`'s ``key`` holds the matter, the check and the values that made it: the same finding has the same key,
a changed date makes a new one. Its sentences are made here, from the type, the party and the values.
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from core import cards, clock, user_locale
from addons.matters import moments, records
from addons.matters.moments import DAY, Moment
from addons.matters.records import CANCELLED, DELIVERED, PAID, READY, REFUNDED, Claim, Matter, family, label

# The kinds these are said as (``Addon(says=)``).
MISMATCH, CANCEL_BY, LATE, EXPIRES = "mismatch", "cancel_by", "late", "expires"
ADD, MOVE, REMOVE, APPLY = "add", "move", "remove", "apply"

MINUTE = datetime.timedelta(minutes=1)
# Two starts this close are one thing told a little differently.
CLOSE = datetime.timedelta(minutes=15)
# An event that starts this close may be the same thing under another name.
MAYBE = datetime.timedelta(minutes=30)
BEFORE_START = datetime.timedelta(hours=2)
CANCEL_AHEAD = datetime.timedelta(hours=24)
# Without a promise: how long a refund / a delivery takes at most.
REFUND_DAYS, DELIVERY_DAYS = 14, 10
# A refund is on the statement some days after it was sent; a parcel's message may come the day after.
GRACE = {"refund": 2, "parcel": 1}
# How long before it runs out each is worth knowing.
EXPIRES_AHEAD = {"document": 30, "warranty": 30, "renewal": 7}
QUOTE_DAYS = 120
# An invoice above its quote by a share like these may only have the tax added.
TAX = (1.15, 1.28)
TWICE_DAYS = 3


@dataclass(frozen=True)
class Event:
    """A calendar event. ``start`` / ``end`` aware; an all-day one from midnight to midnight. ``there``: its start on
    the clock of its own time zone. ``ref``: what the calendar needs to change it."""
    id: str
    title: str
    start: datetime.datetime
    end: datetime.datetime
    all_day: bool = False
    there: Optional[Moment] = None
    text: str = ""
    repeats: bool = False
    shown: bool = True
    declined: bool = False
    free: bool = False
    editable: bool = True
    ref: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Known:
    """Something Dana already keeps or offered: a task, or a suggestion that waits or was dismissed."""
    text: str
    due: Optional[Moment] = None


@dataclass(frozen=True)
class Move:
    """A transaction of a matter's amount."""
    id: str
    day: datetime.date
    money_in: bool
    names: str
    settled: bool = True
    part: bool = False
    currency: str = ""


@dataclass(frozen=True)
class Found:
    """Something to say: ``name`` the check, ``kind`` what it is said as. ``fix``: the one change that mends it
    (``{"do": add | move | remove, "label", …}`` on the calendar, ``{"do": apply, "claim"}`` on the matter itself).
    ``write``: writing to them helps. ``why``: how Dana knows, when it is not from the matter's own messages."""
    name: str
    key: str
    kind: str
    title: str
    text: str
    by: Optional[datetime.datetime] = None
    until: Optional[datetime.datetime] = None
    fix: Optional[Dict[str, Any]] = None
    write: bool = False
    why: str = ""


def _found(m: Matter, name: str, kind: str, values: Sequence[Any], title: str, text: str, **more: Any) -> Found:
    return Found(name, ":".join([m.id, name, *(str(v) for v in values)])[:200], kind, title, text, **more)


def money(amount: int, currency: str) -> str:
    return user_locale.format_money(amount, currency) if currency else f"{amount / 100:,.2f}"


def live(m: Matter) -> bool:
    return m.state == "open" and m.status != CANCELLED


def dated(m: Matter) -> bool:
    return family(m.type) == "date" and m.starts_at is not None


# --- What a message only says -------------------------------------------------------------------------

def open_claims(m: Matter, now: datetime.datetime) -> List[Claim]:
    """What was said of ``m`` that still waits for the user's word: not left, not over, and not what it says already."""
    ahead = m.starts_at is None or family(m.type) != "date" or m.starts_at.passes > now
    return [c for c in m.claims if not c.left and m.status != CANCELLED
            and (m.state == "open" and ahead if c.record.status == CANCELLED else
                 c.to is not None and c.to.passes > now and c.to != (m.starts_at if dated(m) else m.due_at)
                 and (m.state == "open" or dated(m)))]


_WHERE = {"gmail": "Mail", "whatsapp": "WhatsApp", "phone": "Message on your phone", "call": "Call"}


def only_said(m: Matter, now: datetime.datetime) -> List[Found]:
    """A message says it was cancelled or moved, and anybody could have written it: the user says whether it is so."""
    found = []
    for c in open_claims(m, now):
        name, day = label(m.type, m.party), Moment(c.at.astimezone(clock.get_timezone()).date()).words(now)
        if c.record.status == CANCELLED:
            check, title, button = "told_cancelled", f"A message says it was cancelled: {name}", "It's cancelled"
        else:
            assert c.to is not None
            moved = f"it moved to {c.to.words(now)}" if dated(m) else f"another day, {c.to.words(now)}"
            check, title, button = "told_moved", f"A message says {moved}: {name}", "Use the new time" if dated(m) else "Use the new day"
        where = f"{_WHERE.get(c.source, 'Message')} from {cards.clip(c.sender, 40)}, {day}"
        why = ("A message on your phone can be faked" if c.own else "It came from another sender than the messages before") + ", so Dana asks you first"
        times = [at for at in (m.starts_at, c.to) if at is not None and at.passes > now] if dated(m) else []
        found.append(_found(m, check, MISMATCH, [c.key], title, f"{where}: “{c.record.evidence}”", why=why,
                            by=min(at.begins for at in times) - BEFORE_START if times else None,
                            until=max(at.passes for at in times) if times else None,
                            fix={"do": APPLY, "label": button, "claim": c.key}))
    return found


# --- The calendar -----------------------------------------------------------------------------------

def _about(m: Matter, e: Event) -> bool:
    """Whether the event names the matter: its party, or what it is ("yoga class"), or the message has all of its title."""
    return records.named_in(m.party, f"{e.title}\n{e.text}") or records.named_in(m.what, e.title) or records.told_of(e.title, m.evidence)


def _at(e: Event, at: Moment) -> bool:
    """Whether the event starts at ``at`` (a day alone: takes part of it), here or on its own clock."""
    if at.time is None or e.all_day:
        return e.start < at.passes and e.end > datetime.datetime.combine(at.day, datetime.time(), tzinfo=e.start.tzinfo) \
            if at.time is None else e.start <= at.begins < e.end
    return abs(e.start - at.begins) < CLOSE or (e.there is not None and e.there.time is not None
                                               and abs(e.there.begins - at.begins) < CLOSE)


def _covers(e: Event, at: Moment) -> bool:
    """Whether the event is going on at ``at``."""
    return _at(e, at) or (at.time is not None and e.start <= at.begins < e.end)


def _end(m: Matter) -> Optional[datetime.datetime]:
    """When it is over, when the message says so."""
    if m.ends_at is not None:
        return m.ends_at.passes
    return None


def _until(m: Matter) -> Dict[str, Any]:
    """A finding about something that is ahead: it helps until two hours before, and is worth nothing after."""
    assert m.starts_at is not None
    start = m.starts_at.begins
    return {"by": start - BEFORE_START, "until": m.starts_at.passes}


def against_calendar(m: Matter, events: Sequence[Event], known: Sequence[Known], now: datetime.datetime) -> Optional[Found]:
    """How ``m`` and the calendar differ. ``events``: every event around its day (and around the day it was moved
    from), of every calendar."""
    at = m.starts_at
    if not dated(m) or at is None or at.passes <= now:
        return None
    if open_claims(m, now):
        return None     # first whether it is so, then the calendar
    name = label(m.type, m.party)
    about = [e for e in events if _about(m, e)]
    if m.status == CANCELLED:
        there = [e for e in about if _at(e, at) and not e.declined]
        if len(there) != 1:
            return None
        e = there[0]
        unsure = any(c.record.status == CANCELLED for c in m.claims)     # all Dana ever had of it is one phone message
        return _found(m, "cancelled", MISMATCH, [e.id, at], f"{'A message says it was cancelled' if unsure else 'Cancelled'}, "
                      f"but {'it is ' if unsure else ''}still in your calendar: {name}",
                      f"{at.words(now)}: “{e.title}”", fix=_fix(REMOVE, "Remove from calendar", e), **_until(m))
    if m.state != "open":
        return None
    old = [e for e in about if m.was is not None and m.was != at and m.was.time is not None and _at(e, m.was)
           and not e.all_day and not _at(e, at)]
    if any(_at(e, at) for e in about) or (not old and any(_covers(e, at) for e in about)):
        return _clash(m, events, now) if any(_at(e, at) for e in about) else None
    wrong = old or [e for e in about if at.time is not None and not e.all_day and not e.declined
                    and e.start.astimezone(at.begins.tzinfo).date() == at.day]
    if wrong:
        return _differs(m, wrong[0], now) if len(wrong) == 1 and not wrong[0].declined else None
    if about:       # it is there on another day: another one of the same place, or this one; nobody can tell
        near = [e for e in about if abs(e.start - at.begins) < 2 * DAY]
        if near:
            return None
    if any(_maybe(e, at) for e in events):
        return None
    clash = _clash(m, events, now)
    if clash is not None:
        return clash
    if any(_offered(m, k) for k in known):
        return None
    return _found(m, "missing", MISMATCH, [at], f"Not in your calendar: {name}", at.words(now),
                  fix={"do": ADD, "label": "Add to calendar"}, **_until(m))


def _maybe(e: Event, at: Moment) -> bool:
    """Whether the event may be the same thing under a name that shares no word ("Dentist")."""
    if e.repeats and e.all_day:
        return False
    if at.time is None or e.all_day:
        return _at(e, at) if at.time is None else e.start <= at.begins < e.end
    return abs(e.start - at.begins) <= MAYBE or (e.there is not None and e.there.time is not None
                                                 and abs(e.there.begins - at.begins) <= MAYBE)


def _offered(m: Matter, k: Known) -> bool:
    at = m.starts_at
    assert at is not None
    if records.named_in(m.party, k.text) and (k.due is None or k.due.day == at.day):
        return True
    return k.due is not None and at.time is not None and k.due.day == at.day and k.due.time == at.time


def _fix(do: str, words: str, e: Event, **more: Any) -> Optional[Dict[str, Any]]:
    return {"do": do, "label": words, "event": dict(e.ref), **more} if e.editable else None


def _differs(m: Matter, e: Event, now: datetime.datetime) -> Found:
    at = m.starts_at
    assert at is not None
    here = e.start.astimezone(at.begins.tzinfo)
    planned = Moment(here.date(), here.time().replace(second=0, microsecond=0))
    to = at if at.time else Moment(at.day, planned.time)
    goes = f"{to.time.strftime('%H:%M')}" if to.day == planned.day and to.time else f"{to.words(now)}"
    return _found(m, "differs", MISMATCH, [e.id, at, planned], f"{label(m.type, m.party)}: another time in your calendar",
                  f"The message says {at.words(now)}. Your calendar says {planned.words(now)}: “{e.title}”",
                  fix=_fix(MOVE, f"Move it to {goes}", e, to=str(to)), **_until(m))


def _clash(m: Matter, events: Sequence[Event], now: datetime.datetime) -> Optional[Found]:
    """Another event that is surely something else and takes the same time."""
    at = m.starts_at
    assert at is not None
    if at.time is None:
        return None
    start, end = at.begins, _end(m) or at.begins + MINUTE
    others = [e for e in events if not e.all_day and not e.free and not e.declined and e.shown and not _about(m, e)
              and not _maybe(e, at) and e.start < end and e.end > start]
    if len(others) != 1:
        return None
    e = others[0]
    other = e.start.astimezone(start.tzinfo)
    return _found(m, "clash", MISMATCH, [at, e.id, other.strftime("%Y-%m-%dT%H:%M")],
                  f"{label(m.type, m.party)} clashes with your calendar",
                  f"{at.words(now)}, and “{e.title}” is from {other.strftime('%H:%M')} to "
                  f"{e.end.astimezone(start.tzinfo).strftime('%H:%M')}", **_until(m))


# --- Matters against each other --------------------------------------------------------------------

def booked_twice(m: Matter, others: Sequence[Matter], now: datetime.datetime) -> Optional[Found]:
    """Two bookings at one place for one time, each with a number of its own. Said once, on the later one."""
    if not (live(m) and dated(m) and m.reference and m.starts_at and m.starts_at.time) or m.starts_at.passes <= now:
        return None
    for o in others:
        if (o.id != m.id and live(o) and dated(o) and o.starts_at == m.starts_at and o.reference
                and records.reference_key(o.reference) != records.reference_key(m.reference)
                and records.alike(o.party, m.party) and _older(o, m)):
            return _found(m, "twice", MISMATCH, [o.id, m.starts_at], f"Booked twice? {label(m.type, m.party)}",
                          f"{m.starts_at.words(now)}, under {o.reference} and {m.reference}", write=True, **_until(m))
    return None


def _older(a: Matter, b: Matter) -> bool:
    return (a.first or datetime.datetime.max.replace(tzinfo=datetime.timezone.utc), a.id) \
        < (b.first or datetime.datetime.max.replace(tzinfo=datetime.timezone.utc), b.id)


def over_quote(m: Matter, others: Sequence[Matter]) -> Optional[Found]:
    """An invoice above the one quote the same business gave before it."""
    if m.type != "invoice" or m.state != "open" or m.status in (CANCELLED, PAID) or not m.amount or not m.currency or not m.first:
        return None
    quotes = [o for o in others if o.type == "quote" and o.status != CANCELLED and o.amount and o.currency == m.currency
              and o.first and o.first <= m.first <= o.first + QUOTE_DAYS * DAY and records.alike(o.party, m.party)]
    if len(quotes) != 1 or not quotes[0].amount:
        return None
    ratio = m.amount / quotes[0].amount
    if ratio <= 1.01 or TAX[0] <= ratio <= TAX[1] or ratio > 3:     # three times as much is another job
        return None
    return _found(m, "over_quote", MISMATCH, [m.amount, quotes[0].amount], f"The invoice from {m.party} is above their quote",
                  f"{money(m.amount, m.currency)}, and the quote was {money(quotes[0].amount, m.currency)}", write=True)


def charged_twice(m: Matter, others: Sequence[Matter], charges: Sequence[Move]) -> Optional[Found]:
    """Two settled charges of the amount within days, for what the messages know as one thing with one number."""
    if m.type == "refund" or m.type == "quote" or not (m.amount and m.reference and m.first):
        return None
    if any(o.id != m.id and o.type not in ("refund", "quote") and o.amount == m.amount and records.alike(o.party, m.party)
           for o in others):
        return None     # bought twice, charged twice
    day = m.first.astimezone(clock.get_timezone()).date()
    mine = sorted({c.id: c for c in charges if not c.money_in and c.settled and not c.part and records.named_in(m.party, c.names)
                   and abs(c.day - day) <= (TWICE_DAYS + 1) * DAY and c.currency == m.currency}.values(), key=lambda c: (c.day, c.id))
    if len(mine) != 2 or mine[1].day - mine[0].day > TWICE_DAYS * DAY:
        return None
    if any(c.money_in and c.day >= mine[0].day and records.named_in(m.party, c.names) for c in charges):
        return None     # one of them was given back
    days = [Moment(c.day).words() for c in mine]
    return _found(m, "charged_twice", MISMATCH, [m.amount, *(c.id for c in mine)], f"{m.party} charged you twice for {m.reference}",
                  f"{money(m.amount, m.currency)} " + (f"twice on {days[0]}" if days[0] == days[1] else f"on {days[0]} and on {days[1]}"),
                  write=True)


# --- Time ------------------------------------------------------------------------------------------

def cancel_ends(m: Matter, now: datetime.datetime) -> Optional[Found]:
    """Free cancellation ends within a day."""
    if not live(m) or m.cancel_by is None or not (m.cancel_by.passes - CANCEL_AHEAD <= now < m.cancel_by.passes):
        return None
    return _found(m, "cancel_by", CANCEL_BY, [m.cancel_by], f"Free cancellation ends soon: {label(m.type, m.party)}",
                  f"Until {m.cancel_by.words(now)}", by=m.cancel_by.passes, until=m.cancel_by.passes)


def promised(m: Matter) -> Tuple[Optional[datetime.date], bool]:
    """The day a refund or a parcel was promised for, and whether they said it (else how long it usually takes)."""
    if m.due_at is not None:
        return m.due_at.day, True
    if m.type == "delivery" and m.starts_at is not None:
        return m.starts_at.day, True
    # An order alone promises nothing, nor does a parcel without a number (a meal on its way, say).
    days = REFUND_DAYS if m.type == "refund" else DELIVERY_DAYS if m.type == "delivery" and m.reference else 0
    return (m.first.astimezone(clock.get_timezone()).date() + days * DAY, False) if days and m.first else (None, False)


def _came_another_way(m: Matter, others: Sequence[Matter]) -> bool:
    """Whether a parcel told of later may be ``m``: couriers write with a number of their own, often without the shop's
    name. An order may be any of them; a parcel, one of that business that came."""
    return any(o.id != m.id and o.type == "delivery" and o.told is not None and m.first is not None and o.told >= m.first
               and (m.type == "order" or o.status in (DELIVERED, READY) and records.alike(o.party, m.party)) for o in others)


def late(m: Matter, now: datetime.datetime, *, others: Sequence[Matter] = (), through: Optional[datetime.date] = None,
         charges: Sequence[Move] = ()) -> Optional[Found]:
    """A refund or a parcel that did not come in time. A refund only when Dana saw the statements up to a later day
    and no sum like it came from anyone."""
    kind = family(m.type)
    if not live(m) or kind not in GRACE or m.status in (READY, DELIVERED, REFUNDED) or kind == "parcel" and _came_another_way(m, others):
        return None
    day, said = promised(m)
    if day is None or now.date() <= day + GRACE[kind] * DAY:
        return None
    if kind == "refund" and (not m.amount or through is None or through <= day + GRACE[kind] * DAY
                             or any(c.money_in for c in charges)):
        return None
    told = (m.told or m.first or now).astimezone(clock.get_timezone()).date()
    if kind == "parcel" and told >= day - DAY:
        return None     # they wrote when it was due ("arrives today"): it came, and nobody writes that it did
    since = m.first.astimezone(clock.get_timezone()).date() if m.first else day
    text = f"Promised by {Moment(day).words(now)}" if said else f"Nothing came since {Moment(since).words(now)}"
    return _found(m, "late", LATE, [day], f"{'The refund' if kind == 'refund' else 'The delivery'} from {m.party} is late",
                  text + (f", {money(m.amount, m.currency)}" if m.amount else ""), write=True)


def expires(m: Matter, now: datetime.datetime) -> Optional[Found]:
    """A document, a warranty or a subscription that runs out soon."""
    ahead = EXPIRES_AHEAD.get(m.type)
    if ahead is None or not live(m) or m.due_at is None or not 0 <= (m.due_at.day - now.date()).days <= ahead:
        return None
    word = "renews" if m.type == "renewal" else "runs out"
    what = f"{m.party} subscription" if m.type == "renewal" else f"{records.TYPES[m.type][0].lower()} from {m.party}"
    return _found(m, "expires", EXPIRES, [m.due_at], f"The {what} {word} on {Moment(m.due_at.day).words(now)}", m.what or "",
                  until=m.due_at.passes)


# --- All of them ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Seen:
    """What the checks go by. ``events`` / ``charges`` None: not read, so nothing that needs them is said."""
    now: datetime.datetime
    others: Sequence[Matter] = ()
    events: Optional[Sequence[Event]] = None
    known: Sequence[Known] = ()
    charges: Optional[Sequence[Move]] = None
    through: Optional[datetime.date] = None


def run(m: Matter, s: Seen) -> List[Found]:
    """Everything that does not add up about ``m`` now."""
    if m.state not in ("open", "closed"):
        return []
    found = [against_calendar(m, s.events, s.known, s.now) if s.events is not None else None,
             booked_twice(m, s.others, s.now), over_quote(m, s.others), cancel_ends(m, s.now), expires(m, s.now),
             charged_twice(m, s.others, s.charges) if s.charges is not None else None,
             late(m, s.now, others=s.others, through=s.through, charges=s.charges or ()), *only_said(m, s.now)]
    return [f for f in found if f is not None]


def needs_calendar(m: Matter, now: datetime.datetime) -> bool:
    """Whether the calendar can say anything about ``m``."""
    return dated(m) and m.starts_at is not None and m.starts_at.passes > now and (m.state == "open" or m.status == CANCELLED)


def needs_money(m: Matter, now: datetime.datetime) -> bool:
    """Whether the statements can finish ``m`` or show something about it: it has an amount, and is recent enough."""
    return bool(m.amount and m.first and m.type != "quote" and m.status != CANCELLED and now - m.first < 120 * DAY)


def days_to_read(m: Matter) -> Set[datetime.date]:
    """The days of the calendar :func:`against_calendar` needs for ``m``."""
    return {at.day for at in (m.starts_at, m.was, m.ends_at) if at is not None}
