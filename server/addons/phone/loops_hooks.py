"""Open loops on the user's surfaces (addons/phone/loops.py): the Now section,
its actions, the briefing's section and the tick.

- **Now** (``@addon.now_cards``): one ``loops`` card, id ``loops:open``, while
  loops are open: who is waiting on the user, what they wait for, a ``checks``
  block per direction (key ``me`` / ``them``; a "done?" proposal comes checked);
  ``done`` marks the checked ones done, ``snooze`` hides the card (default until
  tomorrow 08:00). ``loop:<id>`` acts on one loop like ``POST /api/loops/{id}/act``.
  An option of a question with a prepared answer carries it (``draft``, with their message in ``detail``);
  both cards take ``send_draft`` and ``redraft`` (addons/phone/drafts.py, written by a job of their own).
- **Briefing** ``loops``: what waits on the user with a deadline, today or in the coming days.
"""
from __future__ import annotations

import datetime
import sqlite3
from typing import Any, Dict, List, Optional, Set

from core import briefing as briefings, cards, clock, notify, now as now_screen, speak, speak_store, undo, wrist
from core.addons import BriefingContext, Card, NowContext, Section, Soon, helpers, isolate, minutes
from core.aloud import Fact, spell
from core.db import connection
from core.text import norm_name
from core.users import User
from addons.people import store as people_store
from addons.phone import drafts, loops
from addons.phone.addon import addon

NOW_MAX = 8
DUE = "phone.loop_due"
DONE = "phone.loop_done"
# A person's question or call asks for the user this long after it came; then it can wait, with the others.
ASKS_HOURS = 24
SECTION_ID = "loops:open"


def _names(names: List[str]) -> str:
    names = list(dict.fromkeys(n for n in names if n))
    if len(names) <= 2:
        return " and ".join(names)
    return f"{', '.join(names[:2])} and {len(names) - 2} more"


def _age(loop: Dict[str, Any], now: datetime.datetime) -> str:
    opened = cards.parse_local(loop.get("opened_at"))
    return helpers.ago(opened, now) if opened else ""


def _option(loop: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    bits = [isolate(loop["title"], 200)]
    if loop["direction"] == "waiting_on_them" and loop["who"] and loop["who"] not in loop["title"]:
        bits.append(isolate(loop["who"]))
    if loop.get("count", 1) > 1:
        bits.append(f"{loop['count']} calls")
    if loop.get("deadline"):
        bits.append(f"due {helpers.fmt_date(loop['deadline'][:10])}")
    bits.append(_age(loop, now))
    if loop.get("proposal"):
        bits.append(f"{loop['proposal']} — done?")
    out = {"label": " · ".join(b for b in bits if b), "value": loop["id"], "checked": bool(loop.get("proposal"))}
    return {**out, "detail": loop["detail"], "draft": loop["draft"]} if loop["draft"] else out


def _due(loop: Dict[str, Any], now: datetime.datetime) -> bool:
    return bool(loop.get("deadline")) and str(loop["deadline"])[:10] <= now.date().isoformat()


def _first(found: List[Dict[str, Any]], now: datetime.datetime) -> List[Dict[str, Any]]:
    """As the card shows them: those with an answer to send first, then those that ask; all of these, and others up to
    :data:`NOW_MAX`."""
    found = sorted(found, key=lambda l: (not l["draft"], not asks(l, now)))
    return found[:max(NOW_MAX, sum(1 for l in found if asks(l, now)))]


def shown(user: User, ctx: NowContext, direction: str) -> List[Dict[str, Any]]:
    """``user``'s open loops of one direction on the day. While they have the card hidden: what is new since they hid it
    (it came, its answer got ready, or it became due after that), since that may be told to them."""
    own = with_own_card(user, ctx.now)
    found = [l for l in loops.list_loops(user, "open", direction, now=ctx.now) if l["id"] not in own]
    if SECTION_ID in ctx.hidden:
        since = cards.parse_local((ctx.hidden[SECTION_ID] or {}).get("created_at"))
        found = [l for l in found if since and _news_at(l, ctx.now) > since]
    return _first(found, ctx.now)


def with_own_card(user: User, now: datetime.datetime) -> Set[str]:
    """The questions whose message is a card of its own on the day (addons/phone/now_cards.py), or put off as one: one
    message is one thing there, and that card has its reply."""
    with connection() as conn:
        rows = conn.execute("SELECT l.id FROM phone_loops l JOIN notifications n ON n.id = l.source_id AND n.user_id = l.user_id "
                            "WHERE l.user_id = ? AND l.state = 'open' AND l.source = 'notification' AND l.direction = 'waiting_on_me' "
                            "AND l.show_at <= ? AND n.status = 'active' AND n.bucket = 'needs_you'", (user.id, loops._utc(now))).fetchall()
    return {r["id"] for r in rows}


def _news_at(loop: Dict[str, Any], now: datetime.datetime) -> datetime.datetime:
    """When a loop last became something to look at."""
    due = loops.deadline_moment(loop.get("deadline") or "")
    draft = cards.parse_local(loop["draft"]["made_at"]) if loop["draft"] else None
    opened = cards.parse_local(loop.get("opened_at"))
    return max([t for t in (opened, draft, due) if t is not None and t <= now], default=datetime.datetime.min.replace(tzinfo=now.tzinfo))


def asks(loop: Dict[str, Any], now: datetime.datetime) -> bool:
    """Whether a loop asks for the user now: an answer is ready, it is due, it looks done, or somebody just waits."""
    opened = cards.parse_local(loop.get("opened_at"))
    if loop["draft"] or loop.get("proposal"):
        return True
    if loop["direction"] != "waiting_on_me":  # what somebody else owes: on the day it is due and the next
        return _due(loop, now) and str(loop["deadline"])[:10] >= (now.date() - datetime.timedelta(days=1)).isoformat()
    return _due(loop, now) or bool(loop["source"] != "call" and opened and now - opened < datetime.timedelta(hours=ASKS_HOURS))


def _on_phone(user: User) -> List[Dict[str, Any]]:
    """The apps' own notifications that are on the user's phone now."""
    with connection() as conn:
        rows = conn.execute("SELECT id, sender, title, text FROM notifications WHERE user_id = ? AND status = 'active' "
                            "AND removed_at IS NULL AND device_key IS NOT NULL AND posted_at >= ?",
                            (user.id, (clock.now() - datetime.timedelta(days=2)).isoformat(timespec="seconds"))).fetchall()
    return [dict(r) for r in rows]


def _ask(loop: Dict[str, Any], now: datetime.datetime, there: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One loop as a thing that needs the user (docs/shade.md): what to do in its title, their words under it."""
    who, draft = loop["who"], loop["draft"]
    day = str(loop["deadline"] or "")[:10]
    due = "" if not _due(loop, now) else "Due today" if day == now.date().isoformat() else f"Was due {helpers.fmt_date(day)}"
    opened = cards.parse_local(loop.get("opened_at"))
    calls = f"{loop['count']} missed calls" if loop.get("count", 1) > 1 else "Missed call"
    called = " · ".join(x for x in (calls, loop["app"], helpers.when_phrase(opened, now) if opened else "") if x)
    out: Dict[str, Any] = {
        "key": f"loop:{loop['id']}", "title": loop["title"], "open": loops.path(loop["id"]), "tag": drafts.tag(loop["id"]),
        "text": " · ".join(x for x in (due, called if loop["source"] == "missed_call" else loop["detail"]) if x),
        "acts": [{"id": f"loop:{loop['id']}", "action": "done", "label": "Done"}]}
    # Each by its own kind (addon.py ``says``), which the user may keep out of "Needs you".
    out["about"] = drafts.READY if draft else DONE if loop.get("proposal") else DUE
    if draft:
        out.update(title=f"Answer {draft['to']}", answer={"loop_id": loop["id"], "to": draft["to"], "made_at": draft["made_at"],
                                                          "options": draft["options"]})
    elif loop.get("proposal"):
        out.update(title=f"Done? {loop['title']}", text=loop["proposal"],
                   acts=[*out["acts"], {"id": out["key"], "action": "keep", "label": "Not yet"}])
    elif loop["source"] == "missed_call" and loop["phone"]:
        out["phone"] = loop["phone"]
    # The app's own notification says it already, with its own Reply: no second one beside it.
    name = norm_name(who)
    out["elsewhere"] = not draft and any(n["id"] == loop["source_id"] or name and name in (norm_name(n["sender"]), norm_name(n["title"]))
                                         for n in there)
    return out


def section_card(user: User, ctx: NowContext) -> Optional[Card]:
    """The Now section of ``user``'s open loops (None when there is none to show)."""
    now = ctx.now
    mine, theirs = shown(user, ctx, "waiting_on_me"), shown(user, ctx, "waiting_on_them")
    if not mine and not theirs:
        return None
    c = loops.counts(user, now)
    c["waiting_on_me"] -= len(with_own_card(user, now))
    if mine:
        who = [l["who"] for l in mine]
        title = f"{len(mine)} waiting on you" if len(mine) > 1 else f"Waiting on you: {_names(who)}" if any(who) else "Waiting on you"
    else:
        title = f"Waiting on {_names([l['who'] for l in theirs])}"
    ready = sum(1 for l in mine if l["draft"])
    why = [f"{c['waiting_on_me']} waiting on you" if c["waiting_on_me"] and not (len(mine) == c["waiting_on_me"] > 1) else "",
           f"{ready} answer{'s' if ready != 1 else ''} ready" if ready else "",
           f"{c['waiting_on_them']} waiting on others" if c["waiting_on_them"] else "",
           f"{c['proposals']} may be done" if c["proposals"] else ""]
    blocks = []
    if mine:
        blocks.append({"type": "checks", "label": "Waiting on you", "key": "me",
                       "options": [_option(l, now) for l in mine]})
    if theirs:
        blocks.append({"type": "checks", "label": "Waiting on them", "key": "them",
                       "options": [_option(l, now) for l in theirs]})
    there = _on_phone(user)
    asking = [_ask(l, now, there) for l in mine + theirs if asks(l, now)]
    return Card(id=SECTION_ID, kind="loops", source="Waiting", title=title,
                why=" · ".join(w for w in why if w) or None,
                primary=cards.action("done", "Mark done"),
                secondary=[cards.action("snooze", "Tomorrow"), cards.action("open", "Everyone waiting", client=True)],
                # It asks while one of them does (:func:`asks`); else it is one of those that can wait.
                can_wait=not asking, asks=asking,
                schedulable=False, ref={"type": "loops", "id": "open"}, blocks=blocks,
                extra={"counts": c, "loops": mine + theirs})


@addon.now_cards(order=25)
def loops_now(user: User, ctx: NowContext) -> List[Card]:
    card = section_card(user, ctx)
    return [card] if card else []


@addon.now_action("loops")
async def act_section(user: User, ref: str, action: str, args: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    if ref != "open":
        raise cards.ActError("unknown loops card", 404)
    if action in drafts.ACTIONS:
        return await drafts.act(user, action, args, now)
    if action == "done":
        ids = [str(i) for key in ("me", "them") for i in (args.get(key) or []) if isinstance(i, str)]
        if not ids:
            raise cards.ActError("Pick the loops that are done")
        done: List[str] = []
        with undo.collect() as recorded:
            for loop_id in dict.fromkeys(ids):
                try:
                    loops.act(user, loop_id, "done", now=now)
                    done.append(loop_id)
                except LookupError:
                    continue
        if not done:
            raise cards.ActError("Those loops are gone", 404)
        undo_ids = [r["id"] for r in recorded]

        async def _undo() -> None:
            for uid in reversed(undo_ids):
                await undo.run(uid)
        msg = f"{len(done)} loop{'s' if len(done) != 1 else ''} done"
        return cards.result(msg, undo.record(msg, _undo, source="now.loops"), count=len(done))
    if action in ("snooze", "schedule", "dismiss"):
        slot = str(args.get("slot") or "")
        until = (now_screen.hide_until_for_slot(slot, now) if slot else cards.until_from(args, now)) or \
            (now + datetime.timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        msg = f"Hidden until {helpers.when_phrase(until, now)}"
        return cards.result(msg, cards.hide_with_undo(user, SECTION_ID, until, msg))
    raise cards.ActError(f"'{action}' isn't an action for open loops")


@addon.now_action("loop")
async def act_one(user: User, ref: str, action: str, args: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    if action in drafts.ACTIONS:
        return await drafts.act(user, action, {**args, "loop_id": ref}, now)
    try:
        res = loops.act(user, ref, action, args, now=now)
    except LookupError as e:
        raise cards.ActError(str(e), 404)
    except ValueError as e:
        raise cards.ActError(str(e))
    return cards.result(res["message"], res["undo_id"], loop=res["loop"])


@addon.job(every=minutes(1))
async def loops_tick(user: User) -> Dict[str, int]:
    """``user``'s loops over time (loops.tick): snoozed back, shown, one word at a deadline, expiry."""
    done = await loops.tick(user, nudge=drafts.say_due)
    return {**done, "asked": await ask_done(user)}


async def ask_done(user: User) -> int:
    """Ask at once about each open loop that looks done: a card on the watch answered with one press, else the phone's
    notification. Once for each thing that made it look so. Here and not where it is noticed, since a loop may not show
    yet then."""
    asked = 0
    for loop in loops.list_loops(user, "open"):
        why, key = loop["proposal"], f"{loop['id']}:{loop['proposal']}"
        if not why or loop["draft"]:
            continue
        with connection() as conn:
            if any(speak_store.known(conn, user, DONE, key)):
                continue
        item, tag, title = f"loop:{loop['id']}", drafts.tag(loop["id"]), helpers.one_line(loop["title"])
        who = helpers.one_line(loop["who"]) if loop["direction"] == "waiting_on_them" else ""
        until = clock.now() + datetime.timedelta(hours=ASKS_HOURS)
        data = {"title": f"Done? {cards.clip(title, 150)}", "text": why, "tag": tag, "channel": "messages", "open": loops.path(loop["id"]),
                wrist.KEY: wrist.card(tag, title, why, kicker=f"Did {who} do it?" if who else "Done?", options=[wrist.act("Done", item, "done")],
                                      no=wrist.act("Not yet", item, "keep"), talk=("loop", loop["id"]), until=until)}
        await speak.say(user, speak.Say(
            DONE, key=key, title=data["title"], text=why, why=loops.FROM.get(loop["source"], ""), until=until, link=data["open"], card=item,
            data={"id": loop["id"]}, message=notify.Message(text=f"{data['title']}\n{why}", kind="notify", data=data, card=item)))
        asked += 1
    return asked


@addon.still_true("loop_done")
async def still_looks_done(user: User, key: str, data: Dict[str, Any]) -> bool:
    loop = loops.get_loop(user, str(data["id"]))
    return bool(loop and loop["state"] == "open" and loop["proposal"])


@addon.still_true("loop_due")
async def still_due(user: User, key: str, data: Dict[str, Any]) -> bool:
    return loops.still_open(user, str(data["id"]))


@addon.still_true("answer_ready")
async def still_waits(user: User, key: str, data: Dict[str, Any]) -> bool:
    return await drafts.still_waits(user, str(data["id"]), str(data["made_at"]))


@addon.on("phone.loop.closed")
async def loop_closed(user: User, data: Dict[str, Any]) -> None:
    """Answered, done or put aside, anywhere: the notification that offered an answer goes; answered, their message too."""
    await drafts.clear(user, str(data["loop_id"]))
    if data.get("closed_by") == "reply":
        with connection() as conn:
            row = loops._row(conn, user, str(data["loop_id"]))
        if row is not None:
            drafts.settle_notification(user, row)


@addon.job(every=minutes(1), delay=30, timeout=900)
async def prepare_answers(user: User) -> int:
    """``user``'s questions that just showed (or changed) get a prepared answer (addons/phone/drafts.py)."""
    return await drafts.prepare(user)


# --- Briefing -------------------------------------------------------------------------------

@addon.briefing("loops", default={"top": []}, rank=42)
def briefing_loops(user: User, ctx: BriefingContext) -> Section:
    """What waits on the user with a deadline: today's, and the coming days' as ``soon``."""
    until = (ctx.now.date() + datetime.timedelta(days=max(briefings.REACH))).isoformat()
    top = [{"id": l["id"], "title": l["title"], "who": l["who"], "deadline": l["deadline"]}
           for l in loops.list_loops(user, "open", "waiting_on_me", now=ctx.now) if ctx.today <= (l["deadline"] or "")[:10] <= until]
    return Section({"top": top}, points=[f"Today: {l['title']}" for l in top if l["deadline"][:10] == ctx.today],
                   soon=[Soon(str(l["id"]), l["title"], l["deadline"][:10]) for l in top if l["deadline"][:10] > ctx.today])


# --- The start of a drive (docs/speak.md, "Said aloud") ------------------------------------------------

DRIVE_FRESH = datetime.timedelta(hours=12)


@addon.provide("person_moved")
def person_moved(user: User, conn: sqlite3.Connection, person_id: str, to: str) -> None:
    """The user's person ``person_id`` is ``to`` now (merged), or gone (''): what waits is of them, in the same transaction."""
    conn.execute("UPDATE phone_loops SET person_id = ? WHERE user_id = ? AND person_id = ?", (to, user.id, person_id))


@addon.provide("drive_facts")
def waiting_for_the_drive(user: User, now: datetime.datetime) -> List[Fact]:
    """The last people who wrote and wait for an answer, or called: a drive is the time to call back. One fact a person."""
    out: Dict[str, Fact] = {}
    for q in sorted(loops.list_loops(user, "open", "waiting_on_me", now=now), key=lambda q: q["opened_at"] or "", reverse=True):
        at = cards.parse_local(q["opened_at"])
        if q["proposal"] or at is None or now - at > DRIVE_FRESH or q["source"] == "call" or norm_name(q["who"]) in out:
            continue
        with connection() as conn:
            person = people_store.row(conn, user, q["person_id"]) if q["person_id"] else None
        who = q["who"] if person is None else person["name"] + (f" ({person['relation']})" if person["relation"] else "")
        said = ""
        if q["source"] == "missed_call":
            said = f"{who} called {spell(now - at)} ago and was not answered"
        elif q["detail"]:
            said = f"{who} waits for an answer. They wrote: {cards.clip(q['detail'], 300)}"
        if said:
            out[norm_name(q["who"])] = Fact(f"loop:{q['id']}", said, 20)
    return list(out.values())[:2]
