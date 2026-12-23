"""The "How you write" screen and the ones it opens (docs/style.md, "The screen")."""
from __future__ import annotations

import asyncio
import datetime
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from core import budget, clock, undo, user_locale, users
from core.addons import DraftAsk, StyleSource
from core.screens import (MAX_PARAGRAPH, MAX_TEXT, MAX_TITLE, Action, Done, Input, Open, Option, Refused, Row, Screen,
                          ScreenContext, Section)
from core.users import User
from addons.style import compose, learner, measure, prompt, sources, store, words
from addons.style.addon import addon

LIVE = 15                       # seconds between reloads while something runs
CHATS_SECONDS = 15.0
TRY_WAIT = 12.0
PEOPLE = {"chat": "To one person", "group": "In groups", "mail": "In mail", "dana": "To Dana"}
CALLS = "Calls are not used: their text doesn't say who is speaking."


@dataclass
class Trial:
    """The last "Try it" of a user (memory only)."""
    message: str
    where: str
    task: "asyncio.Task[Any]"
    at: float


_trials: Dict[str, Trial] = {}


def _short(text: Any, limit: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def _group(register: str, language: str) -> str:
    return f"{PEOPLE.get(register, register)}, {user_locale.language_name(language, native=False)}"


def _n(n: int, one: str = "message") -> str:
    return f"{n:,} {one}{'' if n == 1 else 's'}"


def _day(iso: Optional[str]) -> str:
    if not iso:
        return ""
    at = clock.from_timestamp(datetime.datetime.fromisoformat(iso).timestamp())
    return f"{at.day} {at.strftime('%b')}"


def _after_change(user: User) -> None:
    """Something it learned from is gone: the prompt's line now, and, once it learned at all, a learning without it."""
    prompt.refresh(user)
    if any(r["active"] and r["read_at"] for r in store.sources(user).values()):
        learner.start(user)


# --- The main screen ----------------------------------------------------------------------------

async def _source_rows(user: User) -> List[Row]:
    rows = store.sources(user)
    offered = await sources.offered(user)
    counts = await asyncio.gather(*(sources.count(user, s) for s in offered))
    out: List[Row] = []
    for s, count in zip(offered, counts):
        row = rows.get(s.key) or {}
        on = bool(row.get("active"))
        if on and row.get("error"):
            text = "Could not be read last time. What was learned before stays."
        elif on and row.get("read_at"):
            text = f"Learned from {_n(row['read_count'])} on {_day(row['read_at'])}"
        else:
            text = s.about + (f" {_n(count)}." if count else "")
        out.append(Row(_short(s.label, MAX_TITLE), _short(text, MAX_TEXT),
                       action=Action("Turn off" if on else "Turn on", action="turn_off" if on else "turn_on",
                                     args={"source": s.key},
                                     confirm=f"Turn off {_short(s.label, 60)}? What was learned from it is removed." if on else ""),
                       open=Open("source", {"key": s.key})))
    here = {s.key for s in offered}
    out += [Row(_short(r["label"] or k, MAX_TITLE), "Not connected. What was learned before stays.",
                action=Action("Turn off", action="turn_off", args={"source": k},
                              confirm=f"Turn off {_short(r['label'] or k, 60)}? What was learned from it is removed."))
            for k, r in rows.items() if r["active"] and k not in here]
    return out


def _learning(user: User, busy: str) -> Section:
    if busy:
        return Section(rows=[Row("Learning now", _short(busy, MAX_TEXT), icon="sparkles")])
    failed = learner.problem(user)
    if failed:
        return Section(rows=[Row("Last learning", _short(failed, MAX_TEXT), icon="sparkles")])
    return Section()


@addon.screen("style", title="How you write", icon="sparkles", order=61,
              description="Teach Dana to sound like you")
async def main_screen(user: User, ctx: ScreenContext) -> Screen:
    active, cards, examples = store.active(user), store.cards(user), store.examples(user)
    busy = learner.progress(user)
    read = [r["read_at"] for r in store.sources(user).values() if r["active"] and r["read_at"]]
    subtitle = f"Last learned on {_day(max(read))}" if read else (
        "Not learned yet" if active else "Everything is off. Dana learns only from what you turn on.")
    sections = [_learning(user, busy)] if busy or learner.problem(user) else []
    try_it = Section(rows=[Row("Try it", "Paste a message you got and see Dana's answer", open=Open("try"))])
    known = store.sources(user)
    fresh = bool(active) and (not cards or any(not (known.get(k) or {}).get("read_at") for k in active))   # something to learn now
    again = [Row("Learn again", "Dana does it by herself once a week", action=Action("Learn now", action="learn"))]
    sources_part = Section("What Dana learns from", await _source_rows(user) + (again if active and not fresh and not busy else []), text=CALLS)
    if active or cards:
        learned = Section("What Dana learned", [
            Row(_group(c["register"], c["language"]),
                ("There is a newer version. " if c["next_text"] else "")
                + ("Changed by you" if c["edited"] else f"From {_n(c['count'])}"), open=Open("card", {"id": c["id"]})) for c in cards]
            + ([Row("Examples", f"{_n(len(examples))} of yours, without names and numbers", open=Open("examples"))] if examples else []),
            empty=f"Nothing yet. It takes {learner.ENOUGH} messages of one kind in one language.")
        sections += [learned, try_it, sources_part] if cards else [sources_part, learned, try_it]
    else:
        sections += [sources_part, try_it]
    if active or cards or examples or store.samples(user):
        sections.append(Section(rows=[Row("Forget everything", "Turns everything off and deletes all that was learned; it stays when you turn this off in Add-ons",
                                          action=Action("Forget", action="forget", destructive=True,
                                                        confirm="Delete everything Dana learned about how you write? "
                                                                "This can't be undone."))]))
    return Screen("How you write", subtitle, sections,
                  primary=Action("Learn now", action="learn") if fresh and not busy else None,
                  refresh=LIVE if busy else 0)


@addon.screen_action("turn_on")
async def turn_on(user: User, args: Dict[str, Any]) -> Done:
    source = await sources.find(user, str(args.get("source") or ""))
    if source is None:
        raise Refused("That isn't connected now.", 409)
    store.turn_on(user, source.key, source.label)
    if source.key == sources.SAMPLES and not store.samples(user):
        return Done("On. Paste a few messages you wrote.", open=Open("source", {"key": source.key}))
    return Done("On. Press Learn now, or Dana learns tonight.")


@addon.screen_action("turn_off")
async def turn_off(user: User, args: Dict[str, Any]) -> Done:
    key = str(args.get("source") or "")
    if key not in store.active(user):
        raise Refused("That is off already.", 409)
    store.turn_off(user, key)
    _after_change(user)
    return Done("Off. What was learned from it is removed.")


@addon.screen_action("learn")
async def learn(user: User, args: Dict[str, Any]) -> Done:
    if not store.active(user):
        raise Refused("Turn on something to learn from first.", 409)
    return Done("Learning started" if learner.start(user) else "Dana is learning already, and will go over it again")


@addon.screen_action("forget")
async def forget(user: User, args: Dict[str, Any]) -> Done:
    learner.stop(user)
    store.forget(user)
    _trials.pop(user.id, None)
    prompt.refresh(user)
    return Done("Everything is deleted")


# --- One source -----------------------------------------------------------------------------------

async def _chats(source: StyleSource) -> Optional[List[Tuple[str, str]]]:
    if source.chats is None:
        return []
    try:
        return list(await asyncio.wait_for(source.chats(), CHATS_SECONDS))
    except Exception:
        return None


def _samples_sections(user: User) -> List[Section]:
    where = [Option("chat", "Chat messages", "One message a line"), Option("mail", "A mail")]
    return [
        Section("Your samples", [
            Row(_short(s["text"], MAX_TITLE), "Mail" if s["register"] == "mail" else "Chat messages",
                action=Action("Delete", action="delete_sample", args={"id": s["id"]}, destructive=True))
            for s in store.samples(user)], empty="None yet."),
        Section("Add a sample", text="Something you wrote yourself. For chats, put each message on its own line.",
                inputs=[Input("where", "What it is", type="choice", value="chat", options=where),
                        Input("text", "Your text", type="multiline", required=True)],
                submit=Action("Add", action="add_sample")),
    ]


@addon.screen("source", title="What Dana learns from", nav=False)
async def source_screen(user: User, ctx: ScreenContext) -> Screen:
    source = await sources.find(user, ctx.params.get("key", ""))
    if source is None:
        raise LookupError("source")
    row = store.sources(user).get(source.key) or {}
    on = bool(row.get("active"))
    sections: List[Section] = []
    if source.key == sources.SAMPLES:
        sections += _samples_sections(user)
    elif source.chats is not None:
        out = store.skips(user, source.key)
        sections.append(Section("Left out", [Row(_short(s["name"] or s["to_key"], MAX_TITLE), action=Action(
            "Include", action="include", args={"source": source.key, "chat": s["to_key"]})) for s in out],
            empty="No chat is left out."))
        chats = await _chats(source)
        left = [c for c in chats or [] if c[0] not in {s["to_key"] for s in out}]
        if left:
            sections.append(Section("Leave a chat out", inputs=[Input(
                "chat", "Chat", type="choice", value=left[0][0], options=[Option(k, _short(n, MAX_TITLE) or k) for k, n in left])],
                submit=Action("Leave out", action="leave_out", args={"source": source.key})))
        elif chats is None:
            sections.append(Section("Leave a chat out", text="The chats could not be read now. Try again in a minute."))
    if row.get("error") and on:
        sections.insert(0, Section(text="It could not be read last time. What was learned before stays."))
    state = f"On. Learned from {_n(row['read_count'])} on {_day(row['read_at'])}" if on and row.get("read_at") else \
        ("On" if on else "Off")
    return Screen(source.label, f"{state}. {source.about}", sections,
                  primary=None if on else Action("Turn on", action="turn_on", args={"source": source.key}))


@addon.screen_action("leave_out")
async def leave_out(user: User, args: Dict[str, Any]) -> Done:
    source = await sources.find(user, str(args.get("source") or ""))
    name = dict(await _chats(source) or []).get(str(args.get("chat") or "")) if source is not None else None
    if source is None or name is None:
        raise Refused("That chat isn't there now.", 409)
    store.skip(user, source.key, str(args["chat"]), name)
    if source.key in store.active(user):
        _after_change(user)
    return Done(_short(f"{name} is left out", MAX_TEXT))


@addon.screen_action("include")
async def include(user: User, args: Dict[str, Any]) -> Done:
    if not store.unskip(user, str(args.get("source") or ""), str(args.get("chat") or "")):
        raise Refused("That chat isn't left out.", 409)
    return Done("Included from the next learning on")


@addon.screen_action("add_sample")
async def add_sample(user: User, args: Dict[str, Any]) -> Done:
    text = str(args.get("text") or "").strip()
    if not text:
        raise Refused("Paste something you wrote.")
    if len(text) > store.SAMPLE_CHARS:
        raise Refused(f"That is {len(text):,} characters. Keep a sample to {store.SAMPLE_CHARS:,}.")
    if len(store.samples(user)) >= store.MAX_SAMPLES:
        raise Refused("There are enough samples. Delete one first.", 409)
    store.add_sample(user, "mail" if args.get("where") == "mail" else "chat", text)
    if sources.SAMPLES not in store.active(user):
        source = await sources.find(user, sources.SAMPLES)
        store.turn_on(user, sources.SAMPLES, source.label if source else "")
    return Done("Added. Press Learn now when you are done, or Dana learns tonight.")


@addon.screen_action("delete_sample")
async def delete_sample(user: User, args: Dict[str, Any]) -> Done:
    gone = store.remove_sample(user, sources.SAMPLES, args.get("id"))
    if gone is None:
        raise Refused("That sample is gone already.", 409)

    def restore() -> None:
        store.add_sample(user, gone["register"], gone["text"])

    return Done("Sample deleted", undo=undo.record("Deleted a sample", restore, source=store.ADDON))


# --- One card -------------------------------------------------------------------------------------

def _found(user: User, args: Any) -> Dict[str, Any]:
    card = store.card(user, args.get("id"))
    if card is None:
        raise Refused("That is gone.", 404)
    return card


@addon.screen("card", title="How you write", nav=False)
async def card_screen(user: User, ctx: ScreenContext) -> Screen:
    card = store.card(user, ctx.params.get("id"))
    if card is None:
        raise LookupError("card")
    this = {"id": card["id"]}
    sections: List[Section] = []
    if card["next_text"]:
        sections.append(Section("A newer version", text=card["next_text"][:MAX_PARAGRAPH], rows=[
            Row("Use this one instead of yours", action=Action("Use this one", action="use_new", args=this)),
            Row("Keep what you wrote", action=Action("Keep mine", action="keep_mine", args=this))]))
    sections.append(Section("What Dana goes by", inputs=[
        Input("text", "In your own words if you like", type="multiline", value=card["text"], required=True)],
        submit=Action("Save", action="save_card", args=this)))
    counted = measure.in_words(store.measures(user).get((card["register"], card["language"])) or {})
    if counted:
        sections.append(Section("Counted in your messages", text="\n".join(c[:1].upper() + c[1:] for c in counted)[:MAX_PARAGRAPH]))
    if card["words"]:
        sections.append(Section("Your words", [Row(w["word"], w["meaning"]) for w in card["words"]]))
    if card["edited"]:
        sections.append(Section(rows=[Row("Let Dana write it again", "Your changes are replaced at the next learning",
                                          action=Action("Give back", action="give_back", args=this))]))
    return Screen(_group(card["register"], card["language"]),
                  ("Changed by you. Dana doesn't write over it." if card["edited"] else
                   f"From {_n(card['count'])}, {_day(card['learned_at'])}"), sections)


@addon.screen_action("save_card")
async def save_card(user: User, args: Dict[str, Any]) -> Done:
    card = _found(user, args)
    text = "\n".join(" ".join(x.split()) for x in str(args.get("text") or "").splitlines() if x.strip())
    if not text:
        raise Refused("It is empty. To delete everything, use Forget everything.")
    if len(text) > store.CARD_CHARS:
        raise Refused(f"That is {len(text)} characters. Keep it to {store.CARD_CHARS}.")
    if text == card["text"]:
        return Done("Nothing changed")
    store.edit_card(user, card["id"], text)

    def back() -> None:
        store.edit_card(user, card["id"], card["text"], edited=card["edited"])

    return Done("Saved. Dana keeps it as you wrote it.", undo=undo.record("Changed how you write", back, source=store.ADDON))


@addon.screen_action("use_new")
async def use_new(user: User, args: Dict[str, Any]) -> Done:
    card = _found(user, args)
    if not card["next_text"]:
        raise Refused("There is no newer version now.", 409)
    store.edit_card(user, card["id"], card["next_text"], edited=False, keep_next=False)
    return Done("Dana goes by the newer version")


@addon.screen_action("keep_mine")
async def keep_mine(user: User, args: Dict[str, Any]) -> Done:
    store.drop_next(user, _found(user, args)["id"])
    return Done("Yours stays")


@addon.screen_action("give_back")
async def give_back(user: User, args: Dict[str, Any]) -> Done:
    card = _found(user, args)
    store.edit_card(user, card["id"], card["text"], edited=False)
    return Done("Dana writes it again at the next learning")


# --- Examples ----------------------------------------------------------------------------------------

@addon.screen("examples", title="Examples", nav=False)
def examples_screen(user: User, ctx: ScreenContext) -> Screen:
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for e in store.examples(user):
        groups.setdefault((e["register"], e["language"]), []).append(e)
    sections = [Section(_group(*g), [Row(_short(e["text"], MAX_TITLE), _short(e["text"], MAX_TEXT)
                                         if len(" ".join(e["text"].split())) > MAX_TITLE else "",
                                         action=Action("Remove", action="remove_example", args={"id": e["id"]}))
                                     for e in found]) for g, found in groups.items()]
    if not sections:
        sections = [Section(empty="No examples are kept.")]
    removed = len(store.removed_examples(user))
    if removed:
        sections.append(Section(rows=[Row("Removed", f"{_n(removed, 'example')} Dana won't pick again",
                                          action=Action("Allow again", action="allow_removed"))]))
    return Screen("Examples", "Messages of yours that show how you write. Names, numbers and links are taken out.", sections)


@addon.screen_action("remove_example")
async def remove_example(user: User, args: Dict[str, Any]) -> Done:
    gone = store.remove_example(user, args.get("id"))
    if gone is None:
        raise Refused("That example is gone already.", 409)

    def restore() -> None:
        store.restore_example(user, gone["id"], gone["text"])

    return Done("Removed. It won't be picked again.", undo=undo.record("Removed an example", restore, source=store.ADDON))


@addon.screen_action("allow_removed")
async def allow_removed(user: User, args: Dict[str, Any]) -> Done:
    return Done("They may be picked again" if store.allow_removed(user) else "None was removed")


# --- Try it -----------------------------------------------------------------------------------------

@addon.screen("try", title="Try it", nav=False)
async def try_screen(user: User, ctx: ScreenContext) -> Screen:
    trial = _trials.get(user.id)
    sections: List[Section] = []
    busy = trial is not None and not trial.task.done()
    if busy:
        sections.append(Section("Your answer", text="Dana is writing…"))
    elif trial is not None:
        draft = None if trial.task.cancelled() or trial.task.exception() else trial.task.result()
        if draft is None:
            sections.append(Section("Your answer", text="Dana couldn't write one now. Try again in a minute."))
        else:
            for o in draft.options:
                sections.append(Section("Your answer" if len(draft.options) == 1 else o.label, text=o.text[:MAX_PARAGRAPH]))
            if draft.missing:
                sections.append(Section("What Dana would ask you", [Row(_short(m, MAX_TITLE)) for m in draft.missing]))
    where = [Option("whatsapp", "A chat"), Option("gmail", "Mail")]
    sections.append(Section("A message you got", inputs=[
        Input("message", "Their message", type="multiline", value=trial.message if trial else "", required=True),
        Input("where", "Where", type="choice", value=trial.where if trial else "whatsapp", options=where)],
        submit=Action("Write an answer", action="try")))
    return Screen("Try it", "Nothing is sent." if store.active(user) else
                  "Nothing is sent. Dana hasn't learned how you write yet, so the answer is plain.", sections,
                  refresh=LIVE if busy else 0)


@addon.screen_action("try")
async def try_it(user: User, args: Dict[str, Any]) -> Done:
    message = str(args.get("message") or "").strip()[:store.SAMPLE_CHARS]
    if not message:
        raise Refused("Paste a message first.")
    where = "gmail" if args.get("where") == "gmail" else "whatsapp"
    ask = DraftAsk(where, "the sender", "", "Answer this message", (("Them", message),))

    async def go() -> Any:
        with users.acting_as(user), budget.user_started():
            return await compose.write(user, ask)

    before = _trials.get(user.id)
    if before is not None and not before.task.done():
        before.task.cancel()
    task = asyncio.get_running_loop().create_task(go())
    _trials[user.id] = Trial(message, where, task, time.monotonic())
    await asyncio.wait({task}, timeout=TRY_WAIT)
    return Done(open=Open("try"))
