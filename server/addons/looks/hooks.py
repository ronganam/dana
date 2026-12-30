"""When Dana looks, and what the rest of Dana gets from it (docs/looks.md):

- ``due`` (each minute): the looks at their times and what time does to ideas; ``chats``: what was just said in a chat (moments.py);
- the ``idea:<id>`` actions, the day line's ``ideas`` (provider ``day_ideas``), the chat about an idea;
- ``looks.ideas`` still true: while one of the look's ideas is still shown."""

import asyncio
import datetime
from typing import Any, Dict, List, Optional

from core import budget, clock
from core.addons import ContextRequest, DemoContext, minutes, registry
from core.aloud import Fact
from core.text import untrusted
from core.users import User
from addons.looks import ideas, look, moments, steps, store
from addons.looks.addon import addon

# How long after its time a look still runs (the server was down), how often a failed one is tried, a day.
LATE, TRIES = datetime.timedelta(hours=2), 2
# Looks at chats a day at most, whatever the user lets her tell: a safety on what they cost.
CHAT_LOOKS = 100
# user id → what was heard in chats and waits for its look (one look at a time).
_heard: Dict[str, List[moments.Moment]] = {}


def due(user: User, now: datetime.datetime) -> str:
    """The kind of look whose time came and that was not made yet; ""."""
    choices = store.settings(user)
    if not choices["on"]:
        return ""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    kinds = [k for k in store.TIMED if choices[k]]
    if choices[store.WEEK] and store.DAYS[now.weekday()] == choices["week_day"]:
        kinds.append(store.WEEK)
    for kind in kinds:
        at = datetime.datetime.combine(now.date(), datetime.time.fromisoformat(choices[kind]), tzinfo=now.tzinfo)
        if at <= now < at + LATE:
            made = store.tries(user, kind, today)
            if len(made) < TRIES and all(m["state"] == "failed" for m in made):
                return kind
    return ""


@addon.job(every=minutes(1), delay=60, timeout=60.0)
async def tick(user: User) -> None:
    now = clock.now()
    expired = await asyncio.to_thread(store.tidy, user, now)
    if expired:
        await ideas.gone(user, expired)
    if look.running(user) or budget.holds(store.LOOK) or not registry.hooks("news", user):
        return
    kind = await asyncio.to_thread(due, user, now)
    if kind:
        look.begin(user, kind)


def _chats_on(user: User) -> bool:
    choices = store.settings(user)
    return bool(choices["on"] and choices["chats"] and choices["chats_most"])


@addon.job(every=minutes(1), delay=20, timeout=55.0)
async def chats(user: User) -> None:
    """What was just agreed or asked in a chat gets its look, one after another."""
    now = clock.now()
    waiting = _heard.setdefault(user.id, [])
    if not _chats_on(user) or budget.holds(store.MOMENT):
        waiting.clear()
        return
    waiting += [m for m in await moments.read_paused(user, now) if m.chat_id not in {w.chat_id for w in waiting}]
    if not waiting or look.running(user):
        return
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if store.told_from_chats(user, day) >= store.settings(user)["chats_most"] or len(store.tries(user, store.CHAT, day)) >= CHAT_LOOKS:
        waiting.clear()  # the next look over everything still sees them
        return
    look.begin(user, store.CHAT, waiting.pop(0).about())


@addon.on("whatsapp.message.received")
async def chat_came(user: User, data: Dict[str, Any]) -> None:
    if data["chat_kind"] in ("person", "group") and not data["business"]:
        await asyncio.to_thread(moments.heard, user, "whatsapp", data["chat_id"], data["chat"], bool(data["from_me"]))
    if data["from_me"]:  # sent by an idea's own step too: that one is running or done, so it stays
        await ideas.settled(user, data["chat_id"], "you wrote there yourself", sends=True)


@addon.on("phone.notification.sorted")
async def person_wrote(user: User, data: Dict[str, Any]) -> None:
    """A person's message only the phone told of (Telegram): the add-on with the user's account finds its chat."""
    if not _chats_on(user):
        return
    for n in data["items"]:
        if n["is_group"] or n["from_person"] < 0.7 or not n["sender"] or not n["text"]:
            continue
        for hook in registry.providers("chat_of_message", user):
            found = await hook.func(user, n["sender"], n["text"], n["posted_at"])
            if found and found.get("chat_id"):
                await asyncio.to_thread(moments.heard, user, registry.source_of(hook), str(found["chat_id"]), n["sender"], False)
                break


@addon.on("tasks.task.completed")
@addon.on("tasks.task.deleted")
async def task_over(user: User, data: Dict[str, Any]) -> None:
    await ideas.settled(user, str(data["task_id"]), "the reminder is done")


@addon.still_true("ideas")
async def still(user: User, key: str, data: Dict[str, Any]) -> bool:
    return bool(store.ideas(user, (store.OPEN,), look_id=str(data.get("look") or key)))


@addon.now_action("idea")
async def act(user: User, ref: str, action: str, args: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    return await ideas.act(user, ref, action, args, now)


@addon.provide("day_ideas")
def day_ideas(user: User, now: datetime.datetime) -> Dict[str, Any]:
    return ideas.on_the_day(user, now)


# --- Talking about one -----------------------------------------------------------------------------------

@addon.context_card("idea")
def idea_card(user: User, ref_id: str) -> Dict[str, Any]:
    i = store.idea(user, ref_id)
    if i is None:
        raise LookupError("This idea is gone")
    return {"kind": "idea", "ref_id": ref_id, "call_id": None, "emoji": "✨", "title": i["title"][:80], "subtitle": i["why"][:160],
            "quick_prompts": ["Tell me more", "Do it differently", "What did you read?"]}


@addon.context("idea")
def idea_context(user: User, ref_id: str, req: ContextRequest) -> Optional[str]:
    i = store.idea(user, ref_id)
    if i is None:
        return None
    prepared = "\n".join(f"Prepared ({s['button']}): {steps.shown(steps.fresh(user, s))}\nIts calls: {[{'tool': c['tool'], 'args': c['args']} for c in s['calls']]}" for s in i["steps"])
    about = "\n".join(x for x in (f"{i['title']}\n{i['why']}", f"Read in: {', '.join(i['sources'])}" if i["sources"] else "", prepared, i["page"]) if x)
    return ("The user opened this chat from an idea of yours: something you suggested they do, after going over what is new. Help them with it: "
            "look up what they ask, change what you prepared, and do it with your ordinary tools when they say so.\n"
            + untrusted("the idea, written from the user's messages and mail", about))


# --- Sample data -------------------------------------------------------------------------------------------

@addon.demo
def demo(user: User, ctx: DemoContext) -> int:
    from addons.looks import demo as samples
    return samples.fill(user, ctx)


@addon.provide("drive_facts")
def from_a_chat(user: User, now: datetime.datetime) -> List[Fact]:
    """What was just agreed or asked in a chat and still waits for the user's OK."""
    lately = {l["id"] for l in store.tries(user, store.CHAT, now - datetime.timedelta(hours=4))}
    mine = [i for i in store.ideas(user, (store.OPEN,)) if i["look_id"] in lately]
    return [Fact(f"idea:{i['id']}", f"Dana prepared this after a chat, and it waits for their OK: {i['title']}", 25) for i in mine[:1]]
