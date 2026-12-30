"""The screens behind Dana's notifications (core/shade.py, docs/shade.md):

- "What Dana told you": all of the last two weeks, by day; a quiet notification not seen yet says "New". Nothing is
  marked as seen by drawing it (a client reads screens ahead);
- "Where notifications show": every kind under the group it shows in, moved from its ⋯ with an Undo.
"""

import datetime
from typing import Any, Dict, List

from core import cards, shade
from core.screens import Action, Done, MAX_PARAGRAPH, Open, Refused, Row, Screen, ScreenContext, Section
from core.users import User
from addons.essentials.addon import addon

ROWS = 100
ABOUT = {shade.NEED: "One notification for each thing, with a sound. It goes when the thing is handled.",
         shade.KNOW: "One notification for each, without a sound.",
         shade.LOG: "No notification. It is kept here for two weeks.",
         shade.OFF: "No notification, and it is not kept here."}
MOVE = {shade.NEED: "Notify with a sound", shade.KNOW: "Notify quietly", shade.LOG: "Keep it only in Dana", shade.OFF: "Not at all"}
MOVED = {shade.NEED: "These notify you with a sound", shade.KNOW: "These come quietly", shade.LOG: "These stay in Dana, without a notification",
         shade.OFF: "You won't hear about these"}
EMPTY = {shade.NEED: "Nothing. Dana never makes a sound.", shade.KNOW: "Nothing.", shade.LOG: "Nothing.", shade.OFF: "Nothing. Move a kind here from its ⋯."}


def _day(day: datetime.date, today: datetime.date) -> str:
    gone = (today - day).days
    return "Today" if gone <= 0 else "Yesterday" if gone == 1 else day.strftime("%A, %-d %B")


@addon.screen("told", title="What Dana told you", icon="bell", order=28, description="The last two weeks, and which things notify you")
def told(user: User, ctx: ScreenContext) -> Screen:
    labels = {k["kind"]: k["label"] for k in shade.kinds(user)}
    waiting = {n["id"] for n in shade.notes(user, shade.NEED)}
    new = {n["id"] for n in shade.notes(user, shade.KNOW)}
    days: Dict[datetime.date, List[Row]] = {}
    for n in shade.notes(user, open_only=False, limit=ROWS):
        if n["id"] in waiting:
            continue  # it is under "Needs you"
        at = n["at"].astimezone(ctx.now.tzinfo)
        days.setdefault(at.date(), []).append(Row(
            cards.clip(n["title"], 80), " · ".join(x for x in (at.strftime("%H:%M"), labels.get(n["kind"], "")) if x),
            state="New" if n["id"] in new else "", open=Open("told_one", {"id": n["id"]})))
    parts = [Section(_day(day, ctx.now.date()), rows=rows) for day, rows in list(days.items())[:15]]
    if not parts:
        parts.append(Section(empty="Nothing yet. What Dana tells you without needing anything from you is kept here for two weeks."))
    parts.append(Section(rows=[Row("Where notifications show", "Which make a sound, which come quietly, which stay in Dana", icon="bell", open=Open("told_where"))]))
    return Screen("What Dana told you", "The last two weeks", sections=parts,
                  primary=Action("Mark all as seen", action="told_seen") if new else None)


@addon.screen("told_one", title="What Dana told you", icon="bell", nav=False)
def told_one(user: User, ctx: ScreenContext) -> Screen:
    n = shade.note(user, ctx.params.get("id", ""))
    if n is None:
        raise Refused("This is no longer here", 404)
    kind = next((k for k in shade.kinds(user) if k["kind"] == n["kind"]), None)
    at = datetime.datetime.fromisoformat(n["created_at"]).astimezone(ctx.now.tzinfo)
    parts = [Section(text=n["text"][:MAX_PARAGRAPH])] if n["text"] else []
    if kind:
        parts.append(Section(rows=[Row("Shows under", icon="bell", value=shade.LANES[kind["lane"]], open=Open("told_where"))]))
    return Screen(cards.clip(n["title"], 80), " · ".join(x for x in (kind["label"] if kind else "", f"{_day(at.date(), ctx.now.date())}, {at:%H:%M}") if x),
                  sections=parts, primary=Action("Open", link=n["link"]) if n["link"] and n["link"] != "/" else None)


@addon.screen_action("told_seen")
async def told_seen(user: User, args: Dict[str, Any]) -> Done:
    shade.seen(user, [n["id"] for n in shade.notes(user, shade.KNOW, limit=200)])
    return Done("")


@addon.screen("told_where", title="Where notifications show", icon="bell", nav=False)
def told_where(user: User, ctx: ScreenContext) -> Screen:
    kinds = shade.kinds(user)
    return Screen("Where notifications show", "Move a kind from its ⋯", sections=[
        Section(label, text=ABOUT[lane], empty=EMPTY[lane], rows=[
            Row(cards.clip(k["label"], 80), "" if k["lane"] == k["default"] else f"You moved it from {shade.LANES[k['default']]}",
                menu=[Action(MOVE[to], action="told_move",
                             args={"kind": k["kind"], "lane": to})
                      for to in shade.LANES if to != lane])
            for k in kinds if k["lane"] == lane])
        for lane, label in shade.LANES.items()])


@addon.screen_action("told_move")
async def told_move(user: User, args: Dict[str, Any]) -> Done:
    kind, lane = str(args.get("kind") or ""), str(args.get("lane") or "")
    try:
        undo_id = shade.choose(user, {kind: lane})
    except ValueError as e:
        raise Refused(str(e), 409) from None
    return Done(MOVED[lane], undo=undo_id)
