"""What Dana says unasked, in everyone's day (core/speak.py decides, docs/speak.md):

- a job every minute, the wake and the end of a drive say what waited for a good moment;
- the ``noticed`` section of the briefing: what waited overnight, and the quiet ones not seen yet, word for word;
- the day's line: each thing told or shown quietly, with its answers (``@addon.now_action("say")``);
- a card that offers to say a quiet kind the user keeps finding useful, and the weekly review's one line;
- the screen "What Dana noticed": what was said, waits, was shown quietly or left out, each with why, how each kind
  is told, and how many messages a day ("How Dana tells you").
"""

import datetime
import hashlib
from typing import Any, Dict, List, Optional

from core import cards, speak, speak_choices, speak_store
from core.addons import BriefingContext, Card, DayItem, NowContext, Section, minutes
from core.db import connection
from core.screens import Action, Done, Input, MAX_INPUTS, MAX_PARAGRAPH, Open, Option, Refused, Row, Screen, ScreenContext
from core.screens import Section as Part
from core.speak_choices import ANSWERED, LEVELS
from core.speak_store import PER_DAY_MAX
from core.users import User
from addons.essentials.addon import addon

# How far back the page goes, and how many things each of its parts lists.
PAGE_DAYS, PAGE_ROWS = 14, 30
# What each answer means, beside its button.
HELPED = {speak_choices.USEFUL: "It was good to know", speak_choices.KNEW: "You knew it already",
          speak_choices.LATER: "It came at a bad time", speak_choices.LESS: "These should come quietly"}


@addon.job(every=minutes(1))
async def say_what_waited(user: User) -> None:
    await speak.tick(user)


@addon.on("core.user.woke")
async def up(user: User, data: Dict[str, Any]) -> None:
    await speak.woke(user)


@addon.on("core.signal.car")
async def parked(user: User, data: Dict[str, Any]) -> None:
    if data.get("action") == "leave":
        await speak.tick(user)


@addon.briefing(speak.SECTION, rank=5)
async def noticed_section(user: User, ctx: BriefingContext) -> Optional[Section]:
    found = await speak.for_briefing(user, ctx.edition)
    return Section({"items": found["items"]}, first=found["first"], last=found["last"]) if found else None


@addon.review("noticed")
def noticed_week(user: User, ctx: BriefingContext) -> Optional[Section]:
    line = speak_choices.week_line(user, ctx.now)
    return Section(points=[line]) if line else None


# --- The day's line ----------------------------------------------------------------------

@addon.day_past
def noticed_today(user: User, ctx: NowContext) -> List[DayItem]:
    """What Dana told or showed since the day began, but what its add-on has an entry for itself
    (``SayKind(own_entry=True)``). ``answers``: those a message offers; ``act``: one of them, for a client that
    draws a single button."""
    out = []
    kinds = speak.kinds(user)
    for r in speak_store.listed(user, states=(speak_store.SAID, speak_store.QUIET), since=ctx.since):
        if r["kind"] in kinds and kinds[r["kind"]].own_entry:
            continue
        takes = {a for a, _ in speak_choices.answers_of(r)}
        answers = [{"id": f"say:{r['id']}", "action": a["answer"], "label": a["label"]}
                   for a in speak.ANSWERS if a["answer"] in takes]
        note = r["text"] or r["reason"]
        if r["answer"] in ANSWERED and not answers:
            note = f"{ANSWERED[r['answer']]} · {note}" if note else ANSWERED[r["answer"]]
        out.append(DayItem(r["title"], "noticed", at=speak_store.when(r["said_at"]), fields={
            "by": "dana", "note": note, "open": r["link"] or None, "answers": answers or None,
            "act": answers[-1] if answers else None}))
    return out


def _answer(user: User, say_id: str, given: str) -> Dict[str, Any]:
    try:
        return speak_choices.answer(user, say_id, given)
    except speak_choices.Refused as e:
        raise cards.ActError(str(e), e.status) from None


@addon.now_action("say")
async def answer_say(user: User, ref: str, action: str, args: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    return _answer(user, ref, action)


# --- Saying a quiet kind -------------------------------------------------------------------

@addon.now_cards(order=95)
def say_more_cards(user: User, ctx: NowContext) -> List[Card]:
    """Asks whether to tell the user about a quiet kind they keep finding useful."""
    return [Card(f"say_more:{kind}", "noticed", "Dana", k.label,
                 why=f"You found {useful} of the last {of} of these useful. Should Dana tell you about them?",
                 primary=cards.action("moment", LEVELS["moment"]),
                 secondary=[cards.action("now", LEVELS["now"]), cards.action("quiet", "Keep them quiet")],
                 schedulable=False, can_wait=True)
            for kind, k, useful, of in speak_choices.offers(user)]


@addon.now_action("say_more")
async def say_more(user: User, ref: str, action: str, args: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    if action == "quiet":
        return cards.result("These stay quiet", cards.hide_with_undo(user, f"say_more:{ref}", cards.FAR,
                                                                     "Kept quiet", reason="dismiss"))
    if action not in ("now", "moment"):
        raise cards.ActError("That is not a choice")
    try:
        return cards.result(f"Told you {LEVELS[action].lower()} from now on", speak_choices.choose(user, {ref: action}))
    except speak_choices.Refused as e:
        raise cards.ActError(str(e), e.status) from None


# --- The screen "What Dana noticed" --------------------------------------------------------

def _when(value: Optional[str], now: datetime.datetime) -> str:
    at = speak_store.when(value)
    if at is None:
        return ""
    at = at.astimezone(now.tzinfo)
    return at.strftime("%H:%M") if at.date() == now.date() else at.strftime("%a %-d %b, %H:%M")


def _row(r: Dict[str, Any], now: datetime.datetime) -> Row:
    return Row(cards.clip(r["title"], 80), cards.clip(f"{_when(r['said_at'] or r['created_at'], now)} · {r['reason']}", 200),
               state=ANSWERED.get(r["answer"] or "", ""), open=Open("noticed_one", {"id": r["id"]}),
               menu=[Action(label, action="say_answer", args={"id": r["id"], "answer": a})
                     for a, label in speak_choices.answers_of(r)])


def _input(kind: str) -> str:
    """The form's name of a kind (a full kind has a dot and may be longer than a name can be)."""
    return "k_" + hashlib.sha256(kind.encode()).hexdigest()[:12]


@addon.screen("noticed", title="What Dana noticed", icon="sparkles", order=29,
              description="What Dana told you by herself")
def noticed_screen(user: User, ctx: ScreenContext) -> Screen:
    rows = speak_store.listed(user, since=ctx.now - datetime.timedelta(days=PAGE_DAYS))
    kinds = speak_choices.choices(user)[1]
    parts = []
    for title, state in (("Waiting", speak_store.HELD), ("Told you", speak_store.SAID),
                         ("Shown quietly", speak_store.QUIET), ("Left out", speak_store.DROPPED)):
        of = [_row(r, ctx.now) for r in rows if r["state"] == state][:PAGE_ROWS]
        if of or (rows and state == speak_store.SAID):
            parts.append(Part(title, rows=of, empty="Nothing in the last two weeks."))
    if not rows:
        parts.append(Part(empty="Nothing yet. When something is late, runs out or doesn't add up, Dana tells you, and you find it here."))
    changed = [Row(k["label"], f"{LEVELS[k['level']]} now · {k['why']}",
                   action=Action("Put back", action="say_put_back", args={"kind": k["kind"]})) for k in kinds if k["why"]]
    if changed:
        parts.append(Part("Changed", rows=changed))
    parts.append(Part(rows=[Row("How Dana tells you", " · ".join(f"{n['label']}: {n['value']}" for n in speak_choices.numbers(user)) + " a day",
                                icon="bell", open=Open("noticed_how")),
                            Row("Where notifications show", "Which ones make a sound, which stay quiet", icon="bell",
                                open=Open("told_where"))]))
    return Screen("What Dana noticed", "What Dana told you by herself, and why", sections=parts)


@addon.screen("noticed_how", title="How Dana tells you", icon="bell", order=30,
              description="How many messages a day, and what comes at once")
def noticed_how(user: User, ctx: ScreenContext) -> Screen:
    kinds = speak_choices.choices(user)[1]
    options = [Option(level, label) for level, label in LEVELS.items()]
    parts = [Part("How many a day", text=f"0 to {PER_DAY_MAX}. What is over the number is only shown on your day.",
                  inputs=[Input(_input(n["name"]), n["label"], type="number", value=n["value"]) for n in speak_choices.numbers(user)],
                  submit=Action("Save", action="say_number"))]
    for i in range(0, len(kinds), MAX_INPUTS):
        parts.append(Part("What and when" if i == 0 else "", inputs=[
            Input(_input(k["kind"]), k["label"], type="choice", value=k["level"], options=options)
            for k in kinds[i:i + MAX_INPUTS]], submit=Action("Save", action="say_levels")))
    return Screen("How Dana tells you", "Quietly: only on your day and here", sections=parts)


@addon.screen("noticed_one", title="What Dana noticed", icon="sparkles", nav=False)
def noticed_one(user: User, ctx: ScreenContext) -> Screen:
    with connection() as conn:
        r = speak_store.get(conn, user, ctx.params.get("id", ""))
    if r is None:
        raise Refused("This is no longer here", 404)
    kind = speak.kinds(user).get(r["kind"])
    parts = [Part(title, text=text[:MAX_PARAGRAPH]) for title, text in (
        ("", r["text"]), ("How Dana knows", r["why"]),
        ("What became of it", f"{_when(r['said_at'] or r['created_at'], ctx.now)} · {r['reason']}")) if text]
    takes = speak_choices.answers_of(r)
    if takes:
        parts.append(Part("Did it help?", rows=[
            Row(HELPED[a], action=Action(label, action="say_answer", args={"id": r["id"], "answer": a})) for a, label in takes]))
    elif r["answer"] in ANSWERED:
        parts.append(Part("Did it help?", text=ANSWERED[r["answer"]]))
    return Screen(cards.clip(r["title"], 80), kind.label if kind else "", sections=parts,
                  primary=Action("Open", link=r["link"]) if r["link"] else None)


@addon.screen_action("say_answer")
async def screen_answer(user: User, args: Dict[str, Any]) -> Done:
    try:
        done = speak_choices.answer(user, str(args.get("id") or ""), str(args.get("answer") or ""))
    except speak_choices.Refused as e:
        raise Refused(str(e), e.status) from None
    return Done(done["message"], undo=done.get("undo_id"))


def _choose(user: User, levels: Dict[str, str], daily: Optional[Dict[str, int]] = None) -> Done:
    try:
        undo_id = speak_choices.choose(user, levels, daily)
    except speak_choices.Refused as e:
        raise Refused(str(e), e.status) from None
    return Done("Saved" if undo_id else "Nothing changed", undo=undo_id)


@addon.screen_action("say_levels")
async def screen_levels(user: User, args: Dict[str, Any]) -> Done:
    names = {_input(kind): kind for kind in speak.kinds(user)}
    return _choose(user, {names[k]: str(v) for k, v in args.items() if k in names})


@addon.screen_action("say_put_back")
async def screen_put_back(user: User, args: Dict[str, Any]) -> Done:
    kind = str(args.get("kind") or "")
    known = speak.kinds(user).get(kind)
    if known is None:
        raise Refused("That choice is not here any more", 409)
    return _choose(user, {kind: known.level})


@addon.screen_action("say_number")
async def screen_number(user: User, args: Dict[str, Any]) -> Done:
    names = {_input(n["name"]): n["name"] for n in speak_choices.numbers(user)}
    try:
        daily = {names[k]: int(v) for k, v in args.items() if k in names}
    except (TypeError, ValueError):
        daily = {}
    if not daily:
        raise Refused(f"Say how many a day, 0 to {PER_DAY_MAX}")
    return _choose(user, {}, daily)
