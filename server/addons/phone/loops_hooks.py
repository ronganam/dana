"""Open loops on the user's surfaces (addons/phone/loops.py): the Now section,
its actions, the briefing's and the weekly review's sections and the tick.

- **Now** (``@addon.now_cards``): one ``loops`` card, id ``loops:open``, while
  loops are open: who is waiting on the user, what they wait for, a ``checks``
  block per direction (key ``me`` / ``them``; a "done?" proposal comes checked);
  ``done`` marks the checked ones done, ``snooze`` hides the card (default until
  tomorrow 08:00). ``loop:<id>`` acts on one loop like ``POST /api/loops/{id}/act``.
  An option of a question with a prepared answer carries it (``draft``, with their message in ``detail``);
  both cards take ``send_draft`` and ``redraft`` (addons/phone/drafts.py, written by a job of their own).
- **Briefing** ``loops``: who is waiting on the user and what they wait for from
  others; the push gets the ``loops`` count.
- **Weekly review** ``loops``: loops open for 3 days or more, to mark done,
  dismiss or keep.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

from core import cards, now as now_screen, undo
from core.addons import BriefingContext, Card, NowContext, Section, helpers, isolate, minutes
from core.users import User
from addons.phone import drafts, loops
from addons.phone.addon import addon

NOW_MAX = 5
REVIEW_DAYS = 3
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


def on_card(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    """What waits on ``user`` as the card shows it: at most :data:`NOW_MAX`, those with an answer to send first."""
    return sorted(loops.list_loops(user, "open", "waiting_on_me", now=now), key=lambda l: not l["draft"])[:NOW_MAX]


def section_card(user: User, now: datetime.datetime) -> Optional[Card]:
    """The Now section of ``user``'s open loops (None when none is open)."""
    mine, theirs = on_card(user, now), loops.list_loops(user, "open", "waiting_on_them", limit=NOW_MAX, now=now)
    if not mine and not theirs:
        return None
    c = loops.counts(user, now)
    if mine:
        who = [l["who"] for l in mine]
        title = f"Waiting on you: {_names(who)}" if any(who) else "Waiting on you"
    else:
        title = f"Waiting on {_names([l['who'] for l in theirs])}"
    ready = sum(1 for l in mine if l["draft"])
    why = [f"{c['waiting_on_me']} waiting on you" if c["waiting_on_me"] else "",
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
    return Card(id=SECTION_ID, kind="loops", source="Open loops", title=title,
                why=" · ".join(w for w in why if w) or None,
                primary=cards.action("done", "Mark done"),
                secondary=[cards.action("snooze", "Tomorrow"), cards.action("open", "All loops", client=True)],
                # It asks when something is due, looks done or has an answer to send; else it is one of those that can wait.
                can_wait=not (c["proposals"] or ready or any(_due(l, now) for l in mine)),
                schedulable=False, ref={"type": "loops", "id": "open"}, blocks=blocks,
                extra={"counts": c})


@addon.now_cards(order=25)
def loops_now(user: User, ctx: NowContext) -> List[Card]:
    if SECTION_ID in ctx.hidden:
        return []
    card = section_card(user, ctx.now)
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
    return await loops.tick(user, nudge=drafts.say_due)


@addon.still_true("loop_due")
async def still_due(user: User, key: str, data: Dict[str, Any]) -> bool:
    return loops.still_open(user, str(data["id"]))


@addon.still_true("answer_ready")
async def still_waits(user: User, key: str, data: Dict[str, Any]) -> bool:
    return await drafts.still_waits(user, str(data["id"]), str(data["made_at"]))


@addon.on("phone.loop.closed")
async def loop_closed(user: User, data: Dict[str, Any]) -> None:
    """Answered, done or put aside, anywhere: the notification that offered an answer goes."""
    await drafts.clear(user, str(data["loop_id"]))


@addon.job(every=minutes(1), delay=30, timeout=900)
async def prepare_answers(user: User) -> int:
    """``user``'s questions that just showed (or changed) get a prepared answer (addons/phone/drafts.py)."""
    return await drafts.prepare(user)


@addon.provide("ready_answers")
def ready_answers(user: User) -> int:
    """How many of ``user``'s open questions have an answer ready to send (the briefing says it)."""
    return drafts.ready(user)


# --- Briefing & weekly review ---------------------------------------------------------------

@addon.briefing("loops", counts=("loops",), default={"waiting_on_me": 0, "waiting_on_them": 0, "top": []}, rank=42)
def briefing_loops(user: User, ctx: BriefingContext) -> Section:
    mine = loops.list_loops(user, "open", "waiting_on_me", limit=3, now=ctx.now)
    theirs = loops.list_loops(user, "open", "waiting_on_them", limit=3, now=ctx.now)
    c = loops.counts(user, ctx.now)
    data = {"waiting_on_me": c["waiting_on_me"], "waiting_on_them": c["waiting_on_them"],
            "top": [{"id": l["id"], "title": l["title"], "who": l["who"], "direction": l["direction"], "deadline": l["deadline"]}
                    for l in mine + theirs]}
    points = []
    if mine:
        points.append(f"Waiting on you: {'; '.join(l['title'] for l in mine)}")
    if theirs:
        points.append(f"You're waiting on {_names([l['who'] for l in theirs])}: {'; '.join(l['title'] for l in theirs)}")
    return Section(data, points=points, counts={"loops": c["waiting_on_me"]})


@addon.provide("open_loops")
def open_loops_count(user: User) -> int:
    """How many loops wait on ``user`` now (the evening briefing's count: core/briefing.py ``open_loops``)."""
    return loops.counts(user)["waiting_on_me"]


@addon.review("loops")
def review_loops(user: User, ctx: BriefingContext) -> Section:
    items = []
    for l in loops.list_loops(user, "open", limit=40, now=ctx.now):
        opened = cards.parse_local(l["opened_at"])
        days = (ctx.now - opened).days if opened else 0
        if days < REVIEW_DAYS:
            continue
        side = "waiting on you" if l["direction"] == "waiting_on_me" else f"waiting on {l['who']}"
        items.append({"ref": l["id"], "type": "loop", "title": l["title"], "why": "open_loop",
                      "facts": [f"{side} for {days} days", *([f"due {l['deadline']}"] if l["deadline"] else []),
                                *([f"{l['proposal']} — done?"] if l["proposal"] else [])],
                      "due_date": (l["deadline"] or "")[:10] or None})
    return Section(items=items)


@addon.review_action("loop", ("done", "dismiss", "keep"), primary=False)
async def apply_review_loop(user: User, item: Dict[str, Any], action: str, decision: Dict[str, Any],
                            today: datetime.date) -> str:
    if action == "keep":
        return "kept"
    res = loops.act(user, item["ref"], action)
    return res["loop"]["state"]
