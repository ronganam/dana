"""When Dana looks, and what the rest of Dana gets from it (docs/looks.md):

- ``due`` (each minute): the looks at their times, conversations that went quiet, and what time does to ideas;
- the ``idea:<id>`` actions, the day line's ``ideas`` (provider ``day_ideas``), the chat about an idea;
- ``looks.ideas`` still true: while one of the look's ideas is still shown."""

import asyncio
import datetime
from typing import Any, Dict, Optional

from core import budget, clock
from core.addons import ContextRequest, DemoContext, minutes, registry
from core.text import untrusted
from core.users import User
from addons.looks import ideas, look, steps, store
from addons.looks.addon import addon

# How long after its time a look still runs (the server was down), how often a failed one is tried, a day.
LATE, TRIES = datetime.timedelta(hours=2), 2
QUIET, LEAST, MINE, CHATS_A_DAY = datetime.timedelta(minutes=25), 10, 3, 3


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
        return
    chats = await asyncio.to_thread(store.quiet_chats, user, now, QUIET, LEAST, MINE)
    if chats and store.settings(user)["chats"] and len(store.tries(user, store.CHAT, now - datetime.timedelta(hours=24))) < CHATS_A_DAY:
        c = chats[0]
        look.begin(user, store.CHAT, f"{c['name'] or 'A chat'} on {c['source']} [{c['chat_id']}]\n{c['count']} messages from "
                                     f"{store.when(c['first_at']):%H:%M} to {store.when(c['last_at']):%H:%M}. Read that chat.")


@addon.on("whatsapp.message.received")
async def chat_came(user: User, data: Dict[str, Any]) -> None:
    if data["chat_kind"] in ("person", "group") and not data["business"]:
        await asyncio.to_thread(store.chat_message, user, "WhatsApp", data["chat_id"], data["chat"], bool(data["from_me"]), clock.now(), QUIET)
    if data["from_me"]:  # sent by an idea's own step too: that one is running or done, so it stays
        await ideas.settled(user, data["chat_id"], "you wrote there yourself", sends=True)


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
