"""An idea as the user sees it and what they do with it (docs/looks.md, "An idea"): the wire form every client draws, and the
actions behind ``POST /api/now/act {id: "idea:<id>", action}``: ``do`` a step, ``later``, ``no``, ``open`` (take it back)."""
from __future__ import annotations

import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional

from core import cards, clock, routine, shade, speak, undo, users, wrist
from core.addons import registry
from core.addons.helpers import fmt_date, when_phrase
from core.users import User
from addons.looks import steps, store

# What an idea is about; a client has an icon for each (``other`` for one it does not know).
KINDS = ("reply", "plan", "remind", "money", "family", "home", "health", "buy", "prepare", "tidy", "travel", "work", "other")
# Why not, as the user may say it.
REASONS = ({"reason": "done", "label": "Already done"}, {"reason": "known", "label": "I know"},
           {"reason": "wrong", "label": "It's wrong"}, {"reason": "never", "label": "Nothing like this again"})
_WORDS = {"done": "already done", "known": "they knew", "wrong": "it was wrong", "never": "nothing like this again", "": ""}


def later_choices(now: datetime.datetime) -> List[Dict[str, Any]]:
    """When an idea can come back."""
    def at(days: int, hour: int) -> str:
        return (now + datetime.timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    out = [{"label": "In 2 hours", "until": (now + datetime.timedelta(hours=2)).isoformat(timespec="seconds")}] if now.hour < 20 else []
    if now.hour < 17:
        out.append({"label": "This evening", "until": at(0, 19)})
    morning = 0 if now.hour < routine.DAY_START else 1
    return [*out, {"label": "Tomorrow morning", "until": at(morning, 8)}, {"label": "Next week", "until": at(7, 8)}]


def _by_words(by: Optional[datetime.datetime], now: datetime.datetime) -> str:
    if by and (by.hour, by.minute) == (23, 59):  # a day, no hour
        return f"By {fmt_date(by.date().isoformat())}"
    return f"By {when_phrase(by, now)}" if by else ""


def to_wire(i: Mapping[str, Any], now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
    now = now or clock.now()
    owner = users.get(i["user_id"])
    by = store.when(i["by_at"])
    if i["state"] in (store.OPEN, store.LATER) and owner:
        i = {**i, "steps": [steps.fresh(owner, s) for s in i["steps"]]}
    out: Dict[str, Any] = {"id": i["id"], "kind": i["kind"], "title": i["title"], "why": i["why"], "sources": list(i["sources"]),
                           "steps": [steps.to_wire(s) for s in i["steps"]], "state": i["state"], "new": not i["seen_at"],
                           "at": _iso(store.when(i["created_at"]))}
    about = store.about(i["key"])
    if about:
        out["about"] = about
    if by and by > now:
        out.update(by=_iso(by), by_text=_by_words(by, now))
    if i["page"]:
        out["page"] = i["page"]
    if i["state"] == store.LATER:
        back = store.when(i["later_at"])
        out["later_text"] = f"Back {when_phrase(back, now)}" if back else ""
    if i["result"]:
        out["result"] = i["result"]
    if i["reason"]:
        out["reason"] = _WORDS.get(i["reason"], i["reason"])
    return out


def _iso(at: Optional[datetime.datetime]) -> Optional[str]:
    return at.isoformat(timespec="seconds") if at else None


def for_push(i: Mapping[str, Any]) -> Dict[str, Any]:
    """The idea in a notification: its words, and the first step's button and text when they fit whole."""
    out: Dict[str, Any] = {"id": i["id"], "title": i["title"], "why": i["why"]}
    if i["steps"] and steps.small(i["steps"][0]):  # small: every word of it fits
        first = steps.to_wire(i["steps"][0])
        call = first["calls"][0]
        out["step"] = {"n": 0, "button": first["button"], "title": call["title"], "sends": first["sends"],
                       "body": "\n".join([*([call["body"]] if call["body"] else []), *(f"{k}: {v}" for k, v in call["facts"])])}
    return out


def on_the_wrist(user: User, i: Mapping[str, Any], kicker: str) -> Dict[str, Any]:
    """The idea on the user's watch (core/wrist.py): its steps whose every word fits as buttons, no, and a chat about it.
    One that has to be read first opens on the phone."""
    item, options = f"idea:{i['id']}", []
    for n, step in enumerate(i["steps"]):
        said = _words(steps.to_wire(steps.fresh(user, step)))
        if steps.small(step) and wrist.fits(said) and len(options) < 2:
            options.append(wrist.act(cards.clip(step["button"], wrist.LABEL_MAX), item, "do", {"step": n, "surface": "watch"}, words=said))
    return wrist.card(f"idea:{i['id']}", i["title"], i["why"], kicker=kicker, options=options or [wrist.show("Open on phone", f"/ideas/{i['id']}")],
                      no=wrist.act("No", item, "no"), talk=("idea", i["id"]), until=store.when(i["until_at"]) or clock.now() + store.SHOWN_FOR, full=i["show"] == store.FULL)


def _words(step: Mapping[str, Any]) -> str:
    """Everything a step of one call does, in lines."""
    call = step["calls"][0]
    return "\n".join([call["title"], *([call["body"]] if call["body"] else []), *(f"{k}: {v}" for k, v in call["facts"])])


async def off_the_wrist(user: User, which: Iterable[Mapping[str, Any]]) -> None:
    """Each of these ideas was answered or is over: its card goes, whatever else its look told."""
    for i in which:
        if i["show"] != store.QUIET and speak.told(user, "looks.ideas", i["look_id"]):
            for hook in registry.providers("clear_notification", user):
                await hook.func(user, f"idea:{i['id']}")


async def gone(user: User, look_ids: Iterable[str]) -> None:
    """Ideas of these looks were answered or are over: the notification goes once nothing it told is left. A newer
    look's took its place, so only the newest look's counts."""
    left = store.ideas(user, (store.OPEN,), limit=1)
    for look_id in look_ids:
        if speak.told(user, "looks.ideas", look_id) and not store.ideas(user, (store.OPEN,), look_id=look_id) \
                and not (left and left[0]["look_id"] != look_id and speak.told(user, "looks.ideas", left[0]["look_id"])):
            for hook in registry.providers("clear_notification", user):
                await hook.func(user, "ideas")
            return


async def settled(user: User, ref: str, why: str, *, sends: bool = False) -> None:
    """The user took care of ``ref`` (a chat's or a task's id) themselves: what is suggested about it is over (``sends``: only
    steps that write there; an idea with other steps left keeps those). It stays under "Before", where it can be brought back."""
    def theirs(call: Mapping[str, Any]) -> bool:
        return (call["sends"] or not sends) and any(ref == value for _, value in steps.strings(call["args"]))
    closed = []
    for i in store.ideas(user, (store.OPEN, store.LATER)):
        left = [{**s, "calls": kept} for s in i["steps"] if (kept := [c for c in s["calls"] if not theirs(c)])]
        touched = sum(len(s["calls"]) for s in left) < sum(len(s["calls"]) for s in i["steps"])
        if touched and left:  # one of several reminders, or one of two ways
            store.set_steps(user, i["id"], left)
        elif touched or (not sends and store.names(i["key"], ref)):
            if store.move(user, i["id"], store.OVER, reason=why):
                closed.append(i)
    if closed:
        await off_the_wrist(user, closed)
        await gone(user, [i["look_id"] for i in closed])
        shade.touch(user)


def _again(user: User, idea_id: str, was: str) -> None:
    store.move(user, idea_id, store.OPEN, only=(was,))


async def _do(user: User, i: Dict[str, Any], args: Mapping[str, Any]) -> Dict[str, Any]:
    n = args.get("step", 0)
    if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n < len(i["steps"]):
        raise cards.ActError("There is no such step")
    step, text = i["steps"][n], args.get("text")
    if text is not None and (not isinstance(text, str) or not text.strip() or len(text) > steps.TEXT_MAX):
        raise cards.ActError(f"Write something, up to {steps.TEXT_MAX} characters")
    if not store.move(user, i["id"], store.RUNNING):
        raise cards.ActError("This is done or gone already.", 409)
    try:
        ok, ran, words, undos = await steps.run(user, step, text, str(args.get("surface") or ""), lambda n: n < len(step["calls"]) and
                                              store.set_steps(user, i["id"], [{**step, "calls": step["calls"][n:]}]))
    except BaseException:
        store.move(user, i["id"], store.OPEN, only=(store.RUNNING,), result="It was cut off, so look whether it happened first")
        raise
    if not ok:
        store.move(user, i["id"], store.OPEN, only=(store.RUNNING,), result=words)
        raise cards.ActError(f"{ran} of {len(step['calls'])} done. {words}" if ran else words, 502)
    title = cards.clip(step["calls"][0]["card"]["title"], 120) if len(step["calls"]) == 1 else i["title"]
    store.move(user, i["id"], store.DONE, only=(store.RUNNING,), result=title)
    said = "Sent" if step["button"] == "Send" else "Done"
    # A message can't be taken back; anything else is, whole.
    if not undos or len(undos) < len(step["calls"]):
        return cards.result(said)

    async def back() -> None:
        for u in reversed(undos):
            await undo.run(u["id"])
        store.set_steps(user, i["id"], i["steps"])
        _again(user, i["id"], store.DONE)
    return cards.result(said, undo.record(title, back, source="looks"))


async def act(user: User, idea_id: str, action: str, args: Mapping[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    i = store.idea(user, idea_id)
    if i is None:
        raise cards.ActError("This idea is gone.", 404)
    out = await _act(user, i, action, args, now)
    if action != "open":
        await off_the_wrist(user, [i])
    await gone(user, [i["look_id"]])
    return out


async def _act(user: User, i: Dict[str, Any], action: str, args: Mapping[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    idea_id = i["id"]
    if action == "do":
        return await _do(user, i, args)
    if action == "later":
        until = cards.until_from(dict(args), now) or datetime.datetime.fromisoformat(later_choices(now)[-2]["until"])
        if not store.move(user, idea_id, store.LATER, later=until):
            raise cards.ActError("This is done or gone already.", 409)
        store.extend(user, idea_id, until)
        return cards.result(f"Back {when_phrase(until, now)}", undo.record("Put off", lambda: _again(user, idea_id, store.LATER), source="looks"))
    if action in ("no", "dismiss"):
        reason = str(args.get("reason") or "")
        if reason not in _WORDS:
            raise cards.ActError("That is not a reason")
        if not store.move(user, idea_id, store.DONE if reason == "done" else store.NO, reason=reason,
                          only=(store.OPEN, store.LATER, store.NO)):  # also a reason given after the no
            raise cards.ActError("This is done or gone already.", 409)
        rule = store.add_rule(user, f"Nothing like “{i['title']}”", idea_id) if reason == "never" else ""

        def back() -> None:
            _again(user, idea_id, store.DONE if reason == "done" else store.NO)
            if rule:
                store.set_rule(user, rule, "")
        words = {"done": "Good", "never": "Nothing like this again", "wrong": "Thanks, noted"}.get(reason, "Gone")
        return cards.result(words, undo.record(words, back, source="looks"))
    if action == "open":
        if not store.move(user, idea_id, store.OPEN, only=(store.LATER, store.NO, store.EXPIRED, store.OVER)):
            raise cards.ActError("This can't be brought back.", 409)
        store.extend(user, idea_id, now)
        return cards.result("It is back")
    raise cards.ActError(f"'{action}' isn't something to do with an idea")


def on_the_day(user: User, now: datetime.datetime) -> Dict[str, Any]:
    """The day line's ``ideas`` (docs/day.md): those shown now, in the order they came, newest look first."""
    shown = store.ideas(user, (store.OPEN,))
    order: List[str] = list(dict.fromkeys(i["look_id"] for i in shown))
    mine = sorted(shown[::-1], key=lambda i: order.index(i["look_id"]))
    return {"count": len(mine), "new": sum(1 for i in mine if not i["seen_at"]), "items": [to_wire(i, now) for i in mine],
            "later": later_choices(now), "reasons": [dict(r) for r in REASONS]}
