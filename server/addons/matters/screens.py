"""The "Open matters" screen and the ones it opens (docs/matters.md, "The screens")."""
from __future__ import annotations

import asyncio
import datetime
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from core import budget, clock, undo, users
from core.addons import Draft
from core.cards import clip
from core.screens import MAX_PARAGRAPH, MAX_TEXT, MAX_TITLE, MAX_VALUE, Action, Done, Input, Open, Refused, Row, Screen, ScreenContext, Section
from core.users import User
from addons.matters import records, store, work, write
from addons.matters.addon import addon
from addons.matters.checks import LATE, money
from addons.matters.closing import Proof
from addons.matters.moments import DAY, Moment
from addons.matters.records import CANCELLED, CHANGED, DELIVERED, ON_THE_WAY, PAID, READY, REFUNDED, Matter
from addons.matters.store import Entry

ICONS = {"booking": "utensils", "appointment": "clock", "visit": "house", "order": "package", "delivery": "truck",
         "refund": "package", "invoice": "package", "quote": "package", "renewal": "bell", "document": "bell", "warranty": "bell"}
STATUS = {CHANGED: "Changed", CANCELLED: "Cancelled", ON_THE_WAY: "On the way", READY: "Ready to collect", DELIVERED: "Delivered", REFUNDED: "Refunded", PAID: "Paid"}
SOURCES = {"gmail": "Mail", "whatsapp": "WhatsApp", "phone": "Phone", "call": "Call"}
QUIET_AFTER = 30 * DAY      # nothing was heard for this long, and nothing is ahead
CLOSED_SHOWN = 30
LIVE = 15
DRAFT_WAIT = 8.0
DRAFTS_KEPT = 50


# --- Words -------------------------------------------------------------------------------------------

def _day(at: Optional[datetime.datetime], now: datetime.datetime) -> str:
    return Moment(at.astimezone(clock.get_timezone()).date()).words(now) if at else ""


def _name(m: Matter) -> str:
    return clip(records.label(m.type, m.party), MAX_TITLE)


DUE = {"renewal": "Renews", "document": "Runs out", "warranty": "Runs out", "invoice": "To pay by"}


def _when(m: Matter, now: datetime.datetime) -> str:
    if m.starts_at:
        return m.starts_at.words(now)
    return f"{DUE.get(m.type, 'By')} {m.due_at.words(now)}" if m.due_at else ""


def _line(e: Entry, source: Optional[Dict[str, Any]], now: datetime.datetime) -> str:
    """"Mon 4 Jan, 10:00 · Changed"; when nothing of it is known, where it came from ("Mail, Sun 3 Jan")."""
    m = e.matter
    known = [e.proof] if m.state == store.CLOSED else [_when(m, now), STATUS.get(m.status, "")]
    came = f"{SOURCES.get(source['source'], '')}, {_day(store.when(source['at']), now)}" if source else ""
    return clip(" · ".join(x for x in known if x) or came, MAX_TEXT)


def _flag_row(f: Dict[str, Any], *, opens: bool) -> Row:
    fix = f["fix"]
    return Row(clip(f["title"], MAX_TITLE), clip(f["text"], MAX_TEXT), icon="bell",
               action=Action(fix["label"], action="fix", args={"flag": f["id"]}) if fix else None,
               open=Open("matter", {"id": f["matter_id"]}) if opens else None,
               menu=(Action("Leave it as it is", action="fine", args={"flag": f["id"]}),))


# --- Open matters --------------------------------------------------------------------------------------

@addon.screen("matters", title="Open matters", icon="package", order=27,
              description="Bookings, orders and refunds")
def matters_screen(user: User, ctx: ScreenContext) -> Screen:
    now, came = ctx.now, store.latest_sources(user)
    entries = store.entries(user)
    closed = store.entries(user, (store.CLOSED,))[:CLOSED_SHOWN]
    flags = [f for f in store.flags(user) if (store.when(f["until_at"]) or now) >= now]
    late = {f["matter_id"] for f in flags if f["kind"] == LATE}
    noted = [f for f in flags if f["kind"] != LATE]

    def rows(found: Sequence[Entry]) -> List[Row]:
        return [Row(_name(e.matter), _line(e, came.get(e.matter.id), now), icon=ICONS[e.matter.type],
                    open=Open("matter", {"id": e.matter.id})) for e in found]

    def silent(e: Entry) -> bool:
        ahead = e.matter.starts_at or e.matter.due_at
        return (e.matter.told or now) < now - QUIET_AFTER and (ahead is None or ahead.passes < now)

    waiting = [e for e in entries if e.matter.id not in late and not silent(e)]
    waiting.sort(key=lambda e: (e.matter.starts_at or e.matter.due_at) is None and "9" or str(e.matter.starts_at or e.matter.due_at))
    sections = [Section("Look at these", [_flag_row(f, opens=True) for f in noted[:20]])] if noted else []
    if late:
        sections.append(Section("Late", rows([e for e in entries if e.matter.id in late])))
    sections.append(Section("Waiting", rows(waiting[:100]), empty="" if waiting else
                            "Nothing is open. Dana finds bookings, orders and visits in messages from businesses."))
    old = [e for e in entries if e.matter.id not in late and silent(e)]
    if old:
        sections.append(Section("No news for a while", rows(old[:20])))
    if closed:
        sections.append(Section("Closed", rows(closed)))
    if store.ignored(user):
        sections.append(Section(rows=[Row("Not followed", "Senders you said are not a matter", open=Open("ignored"))]))
    return Screen("Open matters", "Bookings, orders and refunds Dana follows for you", sections)


# --- One matter ----------------------------------------------------------------------------------------

def _entry(user: User, value: Any) -> Entry:
    e = store.entry(user, value)
    if e is None or e.matter.state == store.IGNORED:
        raise Refused("That is not here any more.", 404)
    return e


def _facts(e: Entry, now: datetime.datetime) -> List[Row]:
    m = e.matter
    rows = [("What", m.what), ("When", m.starts_at.words(now) if m.starts_at else ""), ("Until", m.ends_at.words(now) if m.ends_at else ""),
            ("It was", m.was.words(now) if m.was else ""), (DUE.get(m.type, "By"), m.due_at.words(now) if m.due_at else ""),
            ("Free cancellation until", m.cancel_by.words(now) if m.cancel_by else ""),
            ("Amount", money(m.amount, m.currency) if m.amount else ""), ("Number", m.reference), ("They said", STATUS.get(m.status, "")),
            ("Closed", e.proof), ("You wrote to them", _day(e.wrote_at, now))]
    return [Row(name, value=value) if len(value) <= MAX_VALUE else Row(name, clip(value, MAX_TEXT)) for name, value in rows if value]


@addon.screen("matter", title="Matter", nav=False)
def matter_screen(user: User, ctx: ScreenContext) -> Screen:
    e = _entry(user, ctx.params.get("id"))
    m, now, args = e.matter, ctx.now, {"id": e.matter.id}
    flags = store.flags(user, matter_id=m.id, states=(store.CURRENT, store.FINE))
    flags = [f for f in flags if (store.when(f["until_at"]) or now) >= now]
    sections: List[Section] = []
    current = [f for f in flags if f["state"] == store.CURRENT]
    if current:
        sections.append(Section("Look at this", [_flag_row(f, opens=False) for f in current]))
    sections.append(Section("What Dana knows", _facts(e, now)))
    came = [Row(clip(s["sender"] or m.party, MAX_TITLE), f"{SOURCES.get(s['source'], '')}, {_day(store.when(s['at']), now)}")
            for s in store.sources(user, m.id)[:20]]
    sections.append(Section("Where it came from", came, text=f"“{m.evidence}”" if m.evidence else ""))
    fine = [f for f in flags if f["state"] == store.FINE]
    if fine:
        sections.append(Section("You left these as they are", [
            Row(clip(f["title"], MAX_TITLE), clip(f["text"], MAX_TEXT),
                action=Action("Show again", action="show_again", args={"flag": f["id"]})) for f in fine]))
    done = Row("Finished?", "Dana stops following it", action=Action("Done", action="done", args=args)) if m.state == store.OPEN \
        else Row("Not finished?", "Dana follows it again", action=Action("Open again", action="open_again", args=args))
    write_to = Action("Write to them", open=Open("write", args))
    ask = [] if current else [Row("Something to ask or change?", action=write_to)]
    sections.append(Section(rows=[*ask, done, Row("Not a matter?", clip(f"Dana stops following {records.plural(m.type).lower()} from this sender",
                                                                 MAX_TEXT), action=Action("Not a matter", action="not_a_matter", args=args))]))
    return Screen(_name(m), "", sections, primary=write_to if current else None)


def _flag(user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    f = store.flag(user, args.get("flag"))
    if f is None or f["state"] == store.GONE:
        raise Refused("This is not so any more.", 409)
    return f


@addon.screen_action("fix")
async def fix(user: User, args: Dict[str, Any]) -> Done:
    try:
        said, undo_id = await work.fix(user, _flag(user, args))
    except work.NotSo as e:
        raise Refused(str(e), 409) from None
    return Done(said, undo=undo_id)


@addon.screen_action("fine")
async def fine(user: User, args: Dict[str, Any]) -> Done:
    return Done("Dana leaves it as it is", undo=work.leave(user, _flag(user, args)))


@addon.screen_action("show_again")
async def show_again(user: User, args: Dict[str, Any]) -> Done:
    f = _flag(user, args)
    store.set_flag(user, f["id"], store.CURRENT)
    return Done("Shown again", undo=undo.record("Shown again", lambda: store.set_flag(user, f["id"], store.FINE), source=store.ADDON))


@addon.screen_action("done")
async def done(user: User, args: Dict[str, Any]) -> Done:
    m = _entry(user, args.get("id")).matter
    if not store.close(user, m.id, Proof(store.YOU, "You marked it done")):
        raise Refused("It is closed already.", 409)
    return Done("Done", undo=undo.record(f"Closed {_name(m)}", lambda: store.reopen(user, m.id, refuse=False), source=store.ADDON))


@addon.screen_action("open_again")
async def open_again(user: User, args: Dict[str, Any]) -> Done:
    e = _entry(user, args.get("id"))
    if not store.reopen(user, e.matter.id):
        raise Refused("It is open already.", 409)
    before = Proof(e.proof_key, e.proof)
    return Done("Open again", undo=undo.record(f"Opened {_name(e.matter)} again", lambda: store.close(user, e.matter.id, before),
                                               source=store.ADDON))


@addon.screen_action("not_a_matter")
async def not_a_matter(user: User, args: Dict[str, Any]) -> Done:
    e = _entry(user, args.get("id"))
    came = store.sources(user, e.matter.id)
    store.ignore(user, e.matter, came)
    return Done(clip(f"{records.plural(e.matter.type)} from {e.matter.party} are not followed", MAX_TEXT),
                undo=undo.record(f"Not a matter: {_name(e.matter)}", lambda: store.unignore(user, e, came), source=store.ADDON),
                open=Open("matters"))


@addon.screen("ignored", title="Not followed", nav=False)
def ignored_screen(user: User, ctx: ScreenContext) -> Screen:
    rows = [Row(clip(f"{records.plural(r['type'])} from {r['sender']}", MAX_TITLE),
                action=Action("Follow again", action="follow_again", args={"sender": r["sender_key"], "type": r["type"]}))
            for r in store.ignored(user)[:200]]
    return Screen("Not followed", "You said these are not a matter.", [Section(rows=rows, empty="" if rows else "Every sender is followed.")])


@addon.screen_action("follow_again")
async def follow_again(user: User, args: Dict[str, Any]) -> Done:
    if not store.follow_again(user, str(args.get("sender") or ""), str(args.get("type") or "")):
        raise Refused("It is followed already.", 409)
    return Done("Followed again, from the next message")


# --- Write to them --------------------------------------------------------------------------------------

@dataclass
class Writing:
    """A draft being written, or written (memory only: after a restart another is)."""
    names: Sequence[str]
    task: "asyncio.Task[Optional[Draft]]"


_writing: Dict[str, Writing] = {}
_typed: Dict[str, str] = {}         # the user's own words of a Send that was stopped, to send again (memory only)


async def _drafted(user: User, m: Matter, to: Optional[write.Target], names: Sequence[str]) -> Writing:
    """The draft for this matter, started when there is none for what is wrong with it now."""
    key = f"{user.id}/{m.id}"
    w = _writing.get(key)
    if w is None or w.names != names:
        async def go() -> Optional[Draft]:
            with users.acting_as(user), budget.user_started():
                return await write.draft(user, m, to, names)

        while len(_writing) >= DRAFTS_KEPT:
            _writing.pop(next(iter(_writing))).task.cancel()
        w = _writing[key] = Writing(names, asyncio.get_running_loop().create_task(go()))
        await asyncio.wait({w.task}, timeout=DRAFT_WAIT)
    return w


@addon.screen("write", title="Write to them", nav=False)
async def write_screen(user: User, ctx: ScreenContext) -> Screen:
    e = _entry(user, ctx.params.get("id"))
    m, to, unread = e.matter, None, False
    try:
        to = await write.target(user, m.id)
    except write.NotRead:
        unread = True
    names = tuple(sorted(f["name"] for f in store.flags(user, matter_id=m.id) if f["write"]))
    w = await _drafted(user, m, to, names)
    title = clip(f"Write to {m.party}", MAX_TITLE)
    if not w.task.done():
        return Screen(title, _name(m), [Section(text="Dana is writing…")], refresh=LIVE)
    drafted = None if w.task.cancelled() or w.task.exception() else w.task.result()
    text = _typed.get(f"{user.id}/{m.id}") or (drafted.options[0].text if drafted and drafted.options else write.plain(m, names))
    sections: List[Section] = []
    if e.wrote_at:
        sections.append(Section(rows=[Row("You wrote to them", _day(e.wrote_at, ctx.now))]))
    if to is None:
        sections.append(Section("Copy this and send it yourself", text=text[:MAX_PARAGRAPH]))
        sections.append(Section(text="Your mail can't be read now, so Dana can't tell where an answer goes." if unread else
                                "Dana has no way to answer where this came from."))
    else:
        sections.append(Section(rows=[Row(clip(f"By {to.way} to {to.to}", MAX_TITLE), to.address)]))
        sections.append(Section(inputs=[Input("text", "Your message", type="multiline", value=text, required=True)],
                                submit=Action("Send", action="send", args={"id": m.id, "shown": to.pin, "draft": drafted.id if drafted else ""})))
    if drafted and drafted.missing:
        sections.append(Section("Dana doesn't know", [Row(clip(x, MAX_TITLE)) for x in drafted.missing]))
    sections.append(Section(rows=[Row("Another way to say it", action=Action("Write another", action="write_another", args={"id": m.id}))]))
    return Screen(title, _name(m), sections)


@addon.screen_action("write_another")
async def write_another(user: User, args: Dict[str, Any]) -> Done:
    m = _entry(user, args.get("id")).matter
    _typed.pop(f"{user.id}/{m.id}", None)
    w = _writing.pop(f"{user.id}/{m.id}", None)
    if w is not None:
        w.task.cancel()
    return Done()


@addon.screen_action("send")
async def send(user: User, args: Dict[str, Any]) -> Done:
    m, text = _entry(user, args.get("id")).matter, str(args.get("text") or "")
    key = f"{user.id}/{m.id}"
    try:
        to = await write.send(user, m.id, text, str(args.get("shown") or ""), str(args.get("draft") or ""))
    except write.NotShown:      # the page is drawn again, with their words and where they would go now
        while len(_typed) >= DRAFTS_KEPT:
            _typed.pop(next(iter(_typed)))
        _typed[key] = text
        return Done("Nothing was sent: they wrote again since. Look at who it goes to, then send")
    _typed.pop(key, None)
    _writing.pop(key, None)
    return Done(clip(f"Sent to {to.to} by {to.way}", MAX_TEXT), open=Open("matter", {"id": m.id}))
