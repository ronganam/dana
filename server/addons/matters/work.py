"""How a message becomes a matter, and how matters are looked over (docs/matters.md, "How it works").

:func:`offer` keeps a message in the queue when the code of prefilter.py lets it through; :func:`read_waiting` (each
minute) reads what waits: the records in it, the matter each belongs to, then :func:`review` of what changed.
:func:`review` closes what is proved finished, runs the checks on fresh data and hands what is new to ``core.speak``.
"""
from __future__ import annotations

import asyncio
import datetime
import logging
from dataclasses import replace
from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from core import budget, cards, clock, undo
from core.addons import registry
from core.speak import Say, say
from core.text import norm_name
from core.users import User
from addons.matters import checks, closing, extract, moments, prefilter, records, store
from addons.matters.checks import Event, Found, Known, Move, Seen
from addons.matters.moments import DAY, Moment
from addons.matters.prefilter import GMAIL, PHONE, Incoming
from addons.matters.records import CANCELLED, Claim, Matter, Record

logger = logging.getLogger(__name__)

TOO_OLD = 3 * DAY           # an account just connected brings old mail: not read
WAITS = 7 * DAY             # what waited this long (the month's budget was spent) is let go
AGAIN = datetime.timedelta(minutes=10)
PASS_SECONDS = 40.0         # a pass takes no new message after this
SOON = 14 * DAY             # the calendar is read every hour for what is this near, once a day for the rest
CALENDAR_EVERY = datetime.timedelta(minutes=55)

FROM = {"gmail": "mail", "whatsapp": "WhatsApp message", "phone": "message on your phone", "call": "call"}

_calendar_read: Dict[str, datetime.datetime] = {}


# --- Coming in --------------------------------------------------------------------------------------

def known_people(user: User) -> Set[str]:
    """The names of everybody the user knows, as they are compared."""
    out: Set[str] = set()
    for hook in registry.providers("known_names", user):
        try:
            out.update(norm_name(n) for n in hook.func(user))
        except Exception as e:
            logger.warning(f"Matters: no names from {hook.addon} for user {user.id}: {type(e).__name__}: {e}")
    return out - {""}


def offer(user: User, m: Incoming) -> str:
    """Keep ``m`` to be read, or say why not ("" when kept). Mail is judged by its first words here, and by all of it
    when it is read; one that a business's machine sent waits even when its first words say nothing."""
    at = _time(m.at)
    if at is not None and clock.now() - at > TOO_OLD:
        return "old"
    why = prefilter.left_out(m, known_people(user))
    if why and not (m.source == GMAIL and m.service and not m.ad and why in prefilter.UNSURE):
        return why
    return "" if store.enqueue(user, m, prefilter.fingerprint(m) if m.source != GMAIL else "") else "known"


def _time(value: str) -> Optional[datetime.datetime]:
    try:
        at = datetime.datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    return at if at is None or at.tzinfo else at.replace(tzinfo=clock.get_timezone())


# --- Reading what waits ------------------------------------------------------------------------------

class _Later(Exception):
    """Not now: the budget is spent, or today's questions are."""


async def read_waiting(user: User) -> int:
    """Read the messages that wait, oldest first, for some seconds; how many were done with."""
    done, began = 0, asyncio.get_running_loop().time()
    while asyncio.get_running_loop().time() - began < PASS_SECONDS:
        w = store.next_waiting(user)
        if w is None:
            break
        if clock.now() - w.created > WAITS:
            store.settle(user, w.id, store.LEFT, "waited too long")
            continue
        try:
            touched = await _read(user, w)
        except _Later:
            break       # nothing else can be read either; it keeps its place
        done += 1
        if touched:
            await review(user, touched, calendar=True)
    return done


async def _read(user: User, w: store.Waiting) -> List[str]:
    """One message: the ids of the matters it made or changed."""
    m = w.message
    if m.source == GMAIL:
        if budget.holds(extract.READ) or not store.calls_left(user):
            raise _Later()      # before the mail is fetched: this is tried again every minute
        try:
            whole = await _mail(user, m)
        except Exception as e:      # Gmail did not answer: nothing was asked of a model yet
            logger.info(f"Matters: mail not read for user {user.id}: {type(e).__name__}: {e}")
            if clock.now() - w.created > DAY:
                store.settle(user, w.id, store.FAILED, "the mail could not be read")
            else:
                store.put_off(user, w.id, clock.now() + 3 * AGAIN)
            return []
        if whole is None:
            store.settle(user, w.id, store.LEFT, "the mail is gone")
            return []
        m = whole
    at = _time(m.at) or w.created
    print_ = prefilter.fingerprint(m)
    why = "old" if w.created - at > TOO_OLD else prefilter.left_out(m, known_people(user))
    if why:
        store.settle(user, w.id, store.LEFT, why, print_)
        return []
    copy = store.copy_of(user, m.source, print_)
    if copy is not None:
        ids = store.from_message(user, *copy)
        for matter_id in ids:
            e = store.entry(user, matter_id)
            store.add_source(user, matter_id, m, at, own=e is not None and _its_own(store.beginnings(user).get(matter_id), e.matter, m, e.matter.party))
        store.settle(user, w.id, store.READ, "a copy", print_)
        return ids
    try:
        found = await _asked(user, extract.READ, extract.read(user, m, at.astimezone(clock.get_timezone())))
        ignored = store.ignored_types(user, m.sender_key)
        touched: List[str] = []
        for r in found:
            if r.type not in ignored:
                touched.append(await _keep(user, r, m, at, touched))
    except _Later:
        raise
    except Exception as e:
        logger.warning(f"Matters: a message of user {user.id} was not read: {type(e).__name__}: {e}")
        if w.tries:
            store.settle(user, w.id, store.FAILED, "it could not be read")
        else:
            store.put_off(user, w.id, clock.now() + AGAIN, tried=True)
        return []
    store.settle(user, w.id, store.READ, "" if found else "nothing in it", print_)
    return [i for i in touched if i]


async def _asked(user: User, purpose: str, question: Any) -> Any:
    """The answer to one question to a model, counted before it is asked.

    Raises:
        _Later: the month's budget is spent, or today's questions are.
    """
    if budget.holds(purpose) or not store.take_call(user):
        question.close()
        raise _Later()
    try:
        return await question
    except budget.Paused:
        store.give_call_back(user)
        raise _Later() from None


async def _mail(user: User, m: Incoming) -> Optional[Incoming]:
    """The whole mail behind its first words; None when it is gone.

    Raises:
        Exception: it could not be read now.
    """
    hook = registry.provider("mail_text", user)
    got = await hook.func(user, m.ref) if hook is not None else None
    if got is None:
        return None
    address = got["from_email"] or m.sender_key
    return replace(m, text=got["text"], subject=got["subject"], sender=got["from_name"] or address, sender_key=address,
                   service=m.service or prefilter.business_address(address), at=got["at"], to_key=got["thread_id"] or m.to_key)


def _its_own(first: Optional[Mapping[str, Any]], x: Matter, m: Incoming, party: str) -> bool:
    """Whether ``m`` (which speaks of the business ``party``) is of the sender the matter ``x`` began with, by ``first``."""
    return first is not None and prefilter.one_sender(first["source"], first["sender_key"], m.source, m.sender_key,
                                                      ((first["sender"], m.sender), (x.party, party)))


async def _keep(user: User, r: Record, m: Incoming, at: datetime.datetime, taken: Sequence[str] = ()) -> str:
    """Join ``r`` to the matter it is about, or follow it as a new one; the matter's id ("" when it is neither).
    ``taken``: the matters the same message told of already (a flight there is not the flight back).

    Only the sender a matter began with changes it (:func:`prefilter.one_sender`). Anybody else's message about it is
    listed with it; a courier's also says when the parcel comes and that it came, under the parcel's own number
    (:func:`records.carrier_news`). A name on the phone (an SMS, an app) can be faked. So a cancellation or another time from
    any of these is only kept as said (:func:`records.claim_of`), for the user to apply."""
    began = store.beginnings(user)

    def its_own(x: Matter) -> bool:
        return _its_own(began.get(x.id), x, m, r.party)

    def only_said(x: Matter, own: bool) -> bool:
        """Lists the message with ``x``; what it says against it is kept. False: it says nothing against it."""
        claim = records.claim_of(x, r, source=m.source, sender=m.sender or x.party, at=at, own=own)
        if claim is None:
            return False
        store.add_source(user, x.id, m, at, own=own)
        store.update(user, records.with_claim(x, claim))
        return True

    could = [x for x in store.joinable(user) if x.id not in taken]
    how, matter = records.same_as(r, could)
    if matter is None or not records.reference_key(r.reference) or records.reference_key(r.reference) != records.reference_key(matter.reference):
        # No number says which: one of this sender's own comes before anybody else's.
        theirs = records.same_as(r, [x for x in could if its_own(x)])
        how, matter = theirs if theirs[1] is not None else (how, matter)
    if matter is not None and not its_own(matter):
        news = records.carrier_news(matter, r)
        if news is None and r.type == "delivery" and not (r.status == CANCELLED and records.same_number(matter, r)):
            matter = None       # a courier's parcel under a number of its own
        elif news is None:
            if how == records.SAME or await _asked(user, extract.SAME, extract.same(user, matter, r)):
                if not only_said(matter, False):
                    store.add_source(user, matter.id, m, at, own=False)
                return matter.id
            matter = None
        else:
            r = news
    elif how == records.ASK and matter is not None and not await _asked(user, extract.SAME, extract.same(user, matter, r)):
        matter = None
    phone = m.source == PHONE
    if matter is None:
        if not records.stands_alone(r):
            return ""
        said = (Claim(r, m.source, m.sender or r.party, at, True),) if phone and r.status == CANCELLED else ()
        matter_id = store.create(user, Matter(**{**vars(r), "first": at, "told": at, "claims": said}))
        store.add_source(user, matter_id, m, at, own=True)
        return matter_id
    own = its_own(matter)
    if phone and own:
        if only_said(matter, True):
            return matter.id
        if matter.status == CANCELLED:
            r = replace(r, status=CANCELLED, starts_at=None, ends_at=None, due_at=None)     # nor is it taken back this way
        if matter.cancel_by is not None:
            r = replace(r, cancel_by=None)
    merged = records.merge(matter, r, at)
    store.update(user, records.settled(merged, r, at) if own and not phone else merged)
    _again(user, matter, merged)
    store.add_source(user, matter.id, m, at, own=own)
    return matter.id


def _again(user: User, before: Matter, now_: Matter) -> None:
    """A matter that was over opens again when it is on another day ahead."""
    e = store.entry(user, before.id)
    if (e is not None and e.matter.state == store.CLOSED and e.proof_key.startswith("passed:")
            and now_.starts_at != before.starts_at and closing.proof(now_, clock.now()) is None):
        store.reopen(user, before.id, refuse=False)


# --- What the checks go by ----------------------------------------------------------------------------

def as_event(e: Mapping[str, Any]) -> Event:
    """An event of the calendar add-on's ``calendar_range``."""
    zone = clock.get_timezone()

    def at(value: str) -> datetime.datetime:
        t = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=zone)

    start = at(e["start"])
    return Event(e["id"], cards.clip(e["title"], 80), start, at(e["end"]) if e["end"] else start, bool(e["all_day"]),
                 moments.parse(e["there"]), e["words"], bool(e["repeats"]), bool(e["shown"]), bool(e["declined"]), bool(e["free"]),
                 bool(e["editable"]), {"id": e["id"], "calendar_id": e["calendar_id"], "title": cards.clip(e["title"], 80)})


async def events_on(user: User, days: Iterable[datetime.date]) -> Optional[List[Event]]:
    """Every event of the user's calendars around ``days`` (two days on each side, so a thing planned the day before is
    seen); None when there is no calendar.

    Raises:
        Exception: it could not be read whole.
    """
    hook = registry.provider("calendar_range", user)
    if hook is None:
        return None
    spans: List[Tuple[datetime.date, datetime.date]] = []
    for day in sorted(set(days)):
        if spans and day - spans[-1][1] <= 7 * DAY:
            spans[-1] = (spans[-1][0], day)
        else:
            spans.append((day, day))
    found: Dict[str, Event] = {}
    for first, last in spans:
        for e in await hook.func(user, Moment(first - 2 * DAY).begins, Moment(last + 2 * DAY).passes):
            found[f"{e['calendar_id']}/{e['id']}"] = as_event(e)
    return list(found.values())


async def already_known(user: User) -> List[Known]:
    """The user's open tasks and what Dana offered them lately."""
    hook = registry.provider("known_items", user)
    if hook is None:
        return []
    out = []
    for item in await asyncio.to_thread(hook.func, user):
        due = cards.parse_local(item.get("due")) if item.get("due") else None
        alone = due is not None and len(str(item["due"])) <= 10
        out.append(Known(str(item.get("text") or ""), Moment(due.date(), None if alone else due.time().replace(second=0, microsecond=0))
                         if due else None))
    return out


async def moves_of(user: User, m: Matter) -> Tuple[Optional[List[Move]], Optional[datetime.date]]:
    """The transactions of a matter's amount since it began, and the day the statements were read through; (None,
    None) when there are none to go by."""
    hook = registry.provider("money_moves", user)
    if hook is None or not m.amount or m.first is None:
        return None, None
    start = m.first.astimezone(clock.get_timezone()).date() - 5 * DAY
    got = await asyncio.to_thread(hook.func, user, m.amount, start, clock.now().date())
    through = got.get("through")
    return ([Move(str(r["id"]), datetime.date.fromisoformat(r["day"]), bool(r["money_in"]), r["names"], bool(r["settled"]),
                  bool(r["part"]), r["currency"] or "") for r in got["rows"]],
            datetime.date.fromisoformat(through) if through else None)


class Look(NamedTuple):
    """What was found out about one matter: its checks, the proof that it is finished, and the checks that had nothing
    to go by."""
    found: List[Found]
    proof: Optional[closing.Proof]
    unread: Set[str]


CALENDAR_CHECKS = frozenset({"cancelled", "differs", "clash", "missing"})


async def look(user: User, m: Matter, now: datetime.datetime, *, others: Sequence[Matter], events: Optional[Sequence[Event]],
               known: Sequence[Known]) -> Look:
    """Close-or-not and the checks of ``m`` on what was read."""
    unread: Set[str] = set() if events is not None else set(CALENDAR_CHECKS)
    charges, through = None, None
    if checks.needs_money(m, now):
        try:
            charges, through = await moves_of(user, m)
        except Exception as e:
            logger.warning(f"Matters: no transactions for user {user.id}: {type(e).__name__}: {e}")
        if charges is None:
            unread |= {"charged_twice"} | ({"late"} if m.type == "refund" else set())
    proof = closing.proof(m, now, charges or ()) if m.state == store.OPEN else None
    seen = replace(m, state=store.CLOSED) if proof else m
    return Look(checks.run(seen, Seen(now, others, events, known, charges, through)), proof, unread)


# --- Looking matters over -------------------------------------------------------------------------------

async def review(user: User, ids: Optional[Iterable[str]] = None, *, calendar: bool = False, every_day: bool = False) -> None:
    """Close what is proved finished and say what does not add up, of the matters ``ids`` (None: all of them).
    ``calendar``: read the calendar now for what is near (``every_day``: however far)."""
    now = clock.now()
    all_ = [e.matter for e in store.entries(user, (store.OPEN, store.CLOSED), closed_since=now - store.JOINS)]
    wanted = None if ids is None else set(ids)
    mine = [m for m in all_ if wanted is None or m.id in wanted]
    ahead = [m for m in mine if checks.needs_calendar(m, now) and m.starts_at is not None
             and (every_day or wanted is not None or m.starts_at.begins - now < SOON)]
    events: Optional[List[Event]] = None
    known: List[Known] = []
    if ahead and calendar:
        try:
            events = await events_on(user, set().union(*(checks.days_to_read(m) for m in ahead)))
            known = await already_known(user) if events is not None else []
        except Exception as e:
            events = None
            logger.info(f"Matters: the calendar was not read for user {user.id}: {type(e).__name__}: {e}")
    looked_at = {m.id for m in ahead} if events is not None else set()
    for m in mine:
        got = await look(user, m, now, others=all_, events=events if m.id in looked_at else None, known=known)
        if got.proof is not None:
            store.close(user, m.id, got.proof)
        unread = got.unread if checks.needs_calendar(m, now) else got.unread - CALENDAR_CHECKS
        for f in store.keep_flags(user, m.id, got.found, unread):
            await tell(user, m, f)


async def review_all(user: User) -> None:
    """The half-hourly look: the calendar at most once an hour."""
    now, last = clock.now(), _calendar_read.get(user.id)
    due = last is None or now - last >= CALENDAR_EVERY
    if due:
        _calendar_read[user.id] = now
    await review(user, calendar=due)


async def tell(user: User, m: Matter, f: Found) -> None:
    """Hand one new finding to the place that decides whether it is said."""
    latest = next((s for s in store.sources(user, m.id) if s["own"]), None)
    at = store.when(latest["at"]) if latest else None
    why = f.why or f"From {m.party}'s {FROM.get(latest['source'], 'message')}" + (
        f" of {Moment(at.astimezone(clock.get_timezone()).date()).words()}" if at else "") if latest else ""
    page = "write" if f.kind == checks.LATE else "matter"
    await say(user, Say(f"{store.ADDON}.{f.kind}", f.key, f.title, f.text, why, by=f.by, until=f.until,
                        link=f"/screens/{store.ADDON}/{page}?id={m.id}", data={"matter": m.id}))


async def fresh(user: User, matter_id: str) -> List[Found]:
    """What does not add up about one matter right now, everything read again.

    Raises:
        Exception: the calendar could not be read, so nobody can tell.
    """
    e, now = store.entry(user, matter_id), clock.now()
    if e is None or e.matter.state == store.IGNORED:
        return []
    events: Optional[List[Event]] = None
    known: List[Known] = []
    if checks.needs_calendar(e.matter, now):
        events = await events_on(user, checks.days_to_read(e.matter))
        known = await already_known(user) if events is not None else []
    others = [o.matter for o in store.entries(user, (store.OPEN, store.CLOSED), closed_since=now - store.JOINS)]
    return (await look(user, e.matter, now, others=others, events=events, known=known)).found


async def holds(user: User, key: str, matter_id: str) -> bool:
    """Whether a finding is still so, on fresh data, and the user did not call it fine."""
    if any(f["key"] == key and f["state"] == store.FINE for f in store.flags(user, matter_id=matter_id, states=(store.FINE,))):
        return False
    return any(f.key == key for f in await fresh(user, matter_id))


# --- The one change that mends it -----------------------------------------------------------------------

class NotSo(Exception):
    """What the button would mend is not there any more."""


async def fix(user: User, flag: Mapping[str, Any]) -> Tuple[str, Optional[str]]:
    """Do what a flag's button says, on the calendar as it is now: what to tell the user, and the Undo's id.

    Raises:
        NotSo: it is mended already, or changed; nothing was done.
        ValueError: the calendar could not be changed (plain words).
    """
    if not store.claim_flag(user, flag["id"]):
        raise NotSo("Nothing was changed: this is not so any more.")
    try:
        return await _mend(user, flag)
    except NotSo:
        raise
    except BaseException:       # nothing was changed: the button stays
        store.set_flag(user, flag["id"], store.CURRENT)
        raise


async def _mend(user: User, flag: Mapping[str, Any]) -> Tuple[str, Optional[str]]:
    """:func:`fix`, once the flag is taken."""
    if flag["fix"] and flag["fix"]["do"] == checks.APPLY:
        return await _apply(user, flag, flag["fix"]["claim"])
    try:
        now_found = next((f for f in await fresh(user, flag["matter_id"]) if f.key == flag["key"]), None)
    except Exception as e:
        logger.info(f"Matters: the calendar was not read for user {user.id}: {type(e).__name__}: {e}")
        raise ValueError("The calendar can't be read now. Try again in a minute.") from None
    e = store.entry(user, flag["matter_id"])
    if now_found is None or not now_found.fix or e is None or e.matter.starts_at is None:
        raise NotSo("Nothing was changed: this is not so any more.")
    m, todo = e.matter, now_found.fix
    hook = registry.provider(f"calendar_{todo['do']}", user)
    if hook is None:
        raise ValueError("Your calendar is not connected.")
    if todo["do"] == checks.ADD:
        title = records.label(m.type, m.party) + (f": {m.what}" if m.what else "")
        done = await hook.func(user, title, str(m.starts_at), str(m.ends_at or ""), f"Number: {m.reference}" if m.reference else "")
        said = "Added to your calendar"
    elif todo["do"] == checks.MOVE:
        done = await hook.func(user, todo["event"], todo["to"])
        said = "Moved in your calendar"
    else:
        done = await hook.func(user, todo["event"])
        said = "Removed from your calendar"
    if not done.undo_id:
        return said, None

    async def back() -> None:
        await undo.run(done.undo_id)
        store.set_flag(user, flag["id"], store.CURRENT)     # it does not add up again: the button is back at once

    return said, undo.record(said, back, source=store.ADDON)


async def _apply(user: User, flag: Mapping[str, Any], key: str) -> Tuple[str, Optional[str]]:
    """The user says a message is right: the matter takes what it says, and is looked over again (what is left to
    change in the calendar then has a button of its own)."""
    e = store.entry(user, flag["matter_id"])
    claim = next((c for c in checks.open_claims(e.matter, clock.now()) if c.key == key), None) if e is not None else None
    if e is None or claim is None:
        raise NotSo("Nothing was changed: this is not so any more.")
    m = e.matter
    at = max(claim.at, m.told or claim.at)
    after = records.merge(m, claim.record, at)
    after = replace(after, claims=() if after.status == CANCELLED else tuple(c for c in m.claims if c.at > claim.at))
    store.update(user, after)
    _again(user, m, after)
    await review(user, [m.id], calendar=True)
    said = "Marked as cancelled" if after.status == CANCELLED else f"It is on {claim.to.words(clock.now())} now" if claim.to else "Changed"

    async def back() -> None:
        now_ = store.entry(user, m.id)
        if now_ is None or not store.same(now_.matter, after):
            raise ValueError("Something newer came since, so it was not changed back.")
        store.restore(user, e)
        await review(user, [m.id], calendar=True)

    return said, undo.record(said, back, source=store.ADDON)


def mark(user: User, flag: Mapping[str, Any], state: str) -> None:
    """Leave a flag as it is (``fine``), or show it again."""
    if flag["fix"] and flag["fix"]["do"] == checks.APPLY:
        store.leave_claim(user, flag["matter_id"], flag["fix"]["claim"], state == store.FINE)
    store.set_flag(user, flag["id"], state)


def leave(user: User, flag: Mapping[str, Any]) -> str:
    """The user says a flag is fine: it is not shown again. Its Undo's id."""
    mark(user, flag, store.FINE)
    return undo.record("Left it as it is", lambda: mark(user, flag, store.CURRENT), source=store.ADDON)
