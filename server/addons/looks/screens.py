"""The screens behind Dana's ideas (docs/looks.md, "What Dana looks at"): every look with what it read, what came of it and
what was left out and why; when she looks; and what the user said about her ideas, in words they can change."""

import datetime
from typing import Any, Dict, List

from core import cards, undo
from core.screens import MAX_PARAGRAPH, Action, Done, Input, Open, Option, Refused, Row, Screen, ScreenContext, Section
from core.users import User
from addons.looks import look, store
from addons.looks.addon import addon

NAMES = {store.MORNING: "Early morning", store.MIDDAY: "Midday", store.AFTERNOON: "Afternoon", store.EVENING: "Evening",
         store.WEEK: "Weekly look", store.ASKED: "You asked", store.CHAT: "Said in a chat"}
ICONS = {store.MORNING: "clock", store.MIDDAY: "clock", store.AFTERNOON: "clock", store.EVENING: "clock", store.WEEK: "sparkles",
         store.ASKED: "sparkles", store.CHAT: "bell"}
DAY_NAMES = {"sun": "Sunday", "mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday", "sat": "Saturday"}
BECAME = {store.OPEN: ("Shown", "good"), store.LATER: ("Put off", "neutral"), store.RUNNING: ("Under way", "neutral"), store.DONE: ("Done", "good"),
          store.NO: ("Not wanted", "muted"), store.OVER: ("No longer so", "muted"), store.EXPIRED: ("Not answered", "muted")}
HOW_LOUD = {store.QUIET: "Only in the list", store.FULL: "Full screen"}
LOOKS_SHOWN = 40


def _day(day: datetime.date, today: datetime.date) -> str:
    gone = (today - day).days
    return "Today" if gone <= 0 else "Yesterday" if gone == 1 else day.strftime("%A, %-d %B")


def _came(x: Dict[str, Any], made: int) -> str:
    if x["state"] == "running":
        return "Looking now"
    if x["state"] == "failed":
        return x["note"] or "It did not finish"
    if x["state"] == "quiet":
        return "Nothing new"
    return f"{made} suggestion{'s' if made != 1 else ''}" if made else "Nothing worth your time"


@addon.screen("looks", title="What Dana looks at", icon="sparkles", order=27,
              description="When she goes over your things, and what came of it")
def looks(user: User, ctx: ScreenContext) -> Screen:
    choices = store.settings(user)
    made: Dict[str, int] = {}
    for i in store.ideas(user, limit=300):
        made[i["look_id"]] = made.get(i["look_id"], 0) + 1
    days: Dict[datetime.date, List[Row]] = {}
    for x in store.looks(user, LOOKS_SHOWN):
        at = store.when(x["started_at"]) or ctx.now
        days.setdefault(at.date(), []).append(Row(
            NAMES.get(x["kind"], x["kind"]), " · ".join(t for t in (f"{at:%H:%M}", _came(x, made.get(x["id"], 0)), x["about"]) if t),
            icon=ICONS.get(x["kind"], "sparkles"), open=Open("one", {"id": x["id"]})))
    times = [choices[k] for k in store.TIMED if choices[k]]
    when = ", ".join(times) if choices["on"] and times else "Off"
    told = len(store.rules(user))
    parts = [Section(rows=[Row("When she looks", when, icon="clock", open=Open("when")),
                           Row("What you told her", f"{told} thing{'s' if told != 1 else ''}" if told else "Say what you never, or always, want to hear about",
                               icon="bot", open=Open("told"))])]
    parts += [Section(_day(day, ctx.now.date()), rows=rows) for day, rows in list(days.items())[:15]]
    if not days:
        parts.append(Section("Looks", empty="None yet."))
    busy = look.running(user)
    return Screen("What Dana looks at", "Going over your things now" if busy else "A few times a day she reads what is new and suggests what to do",
                  sections=parts, primary=None if busy else Action("Look now", action="now"), refresh=20 if busy else 0)


@addon.screen("one", title="A look", icon="sparkles", nav=False)
def one(user: User, ctx: ScreenContext) -> Screen:
    x = store.look(user, ctx.params.get("id", ""))
    if x is None:
        raise Refused("This is no longer here", 404)
    at = store.when(x["started_at"]) or ctx.now
    ended = store.when(x["ended_at"])
    parts = [Section(text=x["note"][:MAX_PARAGRAPH])] if x["note"] else []
    rows = []
    for i in store.ideas(user, look_id=x["id"])[::-1]:
        word, tone = BECAME[i["state"]]
        rows.append(Row(cards.clip(i["title"], 80), " · ".join(t for t in (HOW_LOUD.get(i["show"]), cards.clip(i["why"], 180)) if t), state=word, tone=tone,
                        menu=[Action("Show it again", action="again", args={"id": i["id"]})]
                        if i["state"] in (store.NO, store.EXPIRED, store.OVER, store.LATER) else []))
    if rows:
        parts.append(Section("Suggested", rows=rows))
    if x["held"]:
        parts.append(Section("Left out", rows=[Row(cards.clip(h["title"], 80), cards.clip(h["why"], 200)) for h in x["held"]]))
    if x["reads"]:
        def words(r: Dict[str, Any]) -> str:
            return ", ".join(t for t in (f"{r['new']} new" if r["new"] else "", f"{r['open']} open" if r["open"] else "",
                                         f"{r.get('opened')} opened" if r.get("opened") else "") if t) or "Nothing"
        parts.append(Section("What she read", rows=[Row(cards.clip(r["title"], 80), words(r)) for r in x["reads"]]))
    took = f"{max(1, round((ended - at).total_seconds() / 60))} min" if ended else "Going on"
    return Screen(NAMES.get(x["kind"], "A look"), f"{_day(at.date(), ctx.now.date())}, {at:%H:%M} · {took}", sections=parts,
                  refresh=0 if ended else 20)


@addon.screen("when", title="When she looks", icon="clock", nav=False)
def when(user: User, ctx: ScreenContext) -> Screen:
    c = store.settings(user)
    return Screen("When she looks", "Leave a time empty to skip that look", sections=[Section(inputs=[
        Input("on", "Look by herself", type="toggle", value=c["on"]),
        *(Input(k, NAMES[k], type="time", value=c[k]) for k in store.TIMED),
        Input("week_day", "Weekly look, day", type="choice", value=c["week_day"], options=[Option(k, v) for k, v in DAY_NAMES.items()]),
        Input(store.WEEK, "Weekly look, time", type="time", value=c[store.WEEK]),
        Input("most", "Suggestions a look, at most", type="number", value=c["most"]),
        Input("chats", "When a chat agrees or asks something", type="toggle", value=c["chats"]),
        Input("chats_most", "From chats a day, at most", type="number", value=c["chats_most"]),
        Input("full_most", "Full screen a day, at most", type="number", value=c["full_most"])], submit=Action("Save", action="when"))])


@addon.screen("told", title="What you told her", icon="bot", nav=False)
def told(user: User, ctx: ScreenContext) -> Screen:
    parts = [Section("What you said", empty="Nothing yet.", rows=[
        Row(cards.clip(r["text"], 80), r["text"] if len(r["text"]) > 80 else "", icon="bot", open=Open("rule", {"id": r["id"]})) for r in store.rules(user)]),
        Section("Say something", inputs=[Input("text", "In your words", required=True, placeholder="Nothing about the gym")],
                submit=Action("Add", action="tell"))]
    return Screen("What you told her", "She follows it from the next look on", sections=parts)


@addon.screen("rule", title="What you told her", icon="bot", nav=False)
def rule(user: User, ctx: ScreenContext) -> Screen:
    r = next((r for r in store.rules(user) if r["id"] == ctx.params.get("id")), None)
    if r is None:
        raise Refused("This is no longer here", 404)
    return Screen("What you told her", sections=[
        Section(inputs=[Input("text", "In your words", value=cards.clip(r["text"], 200), required=True)], submit=Action("Save", action="tell", args={"id": r["id"]})),
        Section(rows=[Row("Forget this", action=Action("Remove", action="untell", args={"id": r["id"]}, destructive=True))])])


@addon.screen_action("now")
async def now_(user: User, args: Dict[str, Any]) -> Done:
    return Done("Looking. It takes a few minutes" if look.begin(user, store.ASKED) else "She is looking already")


@addon.screen_action("again")
async def again(user: User, args: Dict[str, Any]) -> Done:
    if not store.move(user, str(args.get("id")), store.OPEN, only=(store.NO, store.EXPIRED, store.OVER, store.LATER)):
        raise Refused("It can't be shown again")
    return Done("It is on your day again")


@addon.screen_action("when")
async def set_when(user: User, args: Dict[str, Any]) -> Done:
    before = store.settings(user)
    try:
        store.set_settings(user, args)
    except (TypeError, ValueError) as e:
        raise Refused(str(e) if str(e).startswith(("Between", "That")) else "That is not a time") from None
    return Done("Saved", undo.record("When Dana looks", lambda: store.set_settings(user, before) and None, source="looks"))


@addon.screen_action("tell")
async def tell(user: User, args: Dict[str, Any]) -> Done:
    text = str(args.get("text") or "")
    if args.get("id"):
        store.set_rule(user, str(args["id"]), text)
        return Done("Saved", open=Open("told"))
    added = store.add_rule(user, text)
    return Done("Kept", undo.record("What you told her", lambda: store.set_rule(user, added, "") and None, source="looks"))


@addon.screen_action("untell")
async def untell(user: User, args: Dict[str, Any]) -> Done:
    was = next((r for r in store.rules(user) if r["id"] == args.get("id")), None)
    if was is None:
        raise Refused("It is gone already")
    store.set_rule(user, was["id"], "")
    return Done("Forgotten", undo.record("What you told her", lambda: store.add_rule(user, was["text"], was["idea_id"]) and None, source="looks"), open=Open("told"))
