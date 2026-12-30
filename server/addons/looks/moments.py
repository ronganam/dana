"""As it happens (docs/looks.md, "As it happens"): a chat that paused a moment ago is read by the fast model, which only says
whether something in the new lines is worth acting on at once: a plan made, moved or called off, something asked for a certain
moment, a promise, a fact needed today. Only then a look at that chat begins (look.py, ``CHAT``), which checks and prepares.

:func:`heard` keeps that a chat goes on; :func:`read_paused` (each minute) reads those that paused, and gives what it found."""
from __future__ import annotations

import asyncio
import datetime
import logging
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence

from core import clock, llm, user_profile
from core.addons import registry
from core.text import untrusted
from core.users import User
from addons.looks import store

logger = logging.getLogger(__name__)

# A chat paused when nobody wrote in it for this long; one that never pauses is read after LONG.
PAUSE, LONG = datetime.timedelta(seconds=45), datetime.timedelta(minutes=10)
# What waited longer (the server was down) is no longer "as it happens": the next look over everything sees it.
STALE = datetime.timedelta(hours=2)
READ, BEFORE, LINE_MAX = 40, 12, 500
READ_SECONDS, ASK_SECONDS = 20.0, 25.0
AT_ONCE = 4
CHANNELS = {"whatsapp": "WhatsApp", "telegram": "Telegram"}
NONE, PLAN, ASK, PROMISE, FACT = "none", "plan", "ask", "promise", "fact"
# From how sure each kind is looked into. Measured on a month of real chats: a plan told in half a sentence ("20:00 at Bruno
# with Noa") is a plan, and the model is modest about it; a request that small is mostly talk.
SURE = {PLAN: 0.3, FACT: 0.45, ASK: 0.5, PROMISE: 0.5}
SCHEMA: Dict[str, Any] = {"type": "object", "additionalProperties": False, "required": ["kind", "what", "sure"], "properties": {
    "kind": {"type": "string", "enum": [NONE, PLAN, ASK, PROMISE, FACT]}, "what": {"type": "string"}, "sure": {"type": "number"}}}


class Moment(NamedTuple):
    channel: str
    chat_id: str
    name: str
    kind: str
    what: str
    lines: str

    def about(self) -> str:
        """What the look is given: its first line names it on "What Dana looks at"."""
        return f"{self.name or 'A chat'} on {CHANNELS.get(self.channel, self.channel)} [{self.chat_id}]\nIn it: {self.what}\n{self.lines}"


def heard(user: User, channel: str, chat_id: str, name: str, mine: bool) -> None:
    store.chat_message(user, channel, chat_id, name, mine, clock.now(), STALE)


def _prompt(user: User, chat: Mapping[str, Any], lines: str, now: datetime.datetime) -> str:
    who = user_profile.for_user(user)
    name = who.first_name or "the user"
    return f"""A chat of {name}'s paused a moment ago. The messages were written to {name} or by {who.obj} ("{name}" below).

{who.about()}{untrusted(f"a {CHANNELS.get(chat['source'], '')} chat", f"Chat: {chat['name']}" + chr(10) + lines)}

Now: {now:%A %Y-%m-%d %H:%M}. The lines marked > are new; the others were there before.

Do the NEW lines hold something a good assistant would act on at once, because it is easily forgotten or missed? One of:
- {PLAN}: something {name} takes part in got a day or an hour, was moved, or was called off ("20:00 at Bruno with Noa", "let's say Thursday at yours", "can't make it tomorrow"). Told is enough, also when {name} has not answered; and an answer of {name}'s that settles what was offered. A place or an hour given alone counts when the lines before say what for.
- {ASK}: somebody asks {name} to do, bring, buy, collect or send something at a certain moment or later (on getting home, at the office, tomorrow), not something {name} answers or does right there in the chat.
- {PROMISE}: {name} said {who.pronoun} will do something later that somebody counts on.
- {FACT}: something {name} needs within hours: a code, an address to go to, an order ready to collect.
- {NONE}: everything else, and most chats: talk, jokes, opinions, feelings, questions {name} only has to answer, what is happening right now ("I'm on my way", "finished", "call me"), what is over, an offer or an ad, what a group is told that is not about {name}, and what was dealt with in the same lines.

what: one short sentence with who, what and when, in English; "" for none. sure: 0 to 1, that {name} would be glad to be offered help with it now."""


def _lines(user: User, messages: Sequence[Mapping[str, Any]], since: datetime.datetime) -> str:
    """The chat as the model reads it, what was written since then marked; "" when that is nothing with words."""
    name = user_profile.for_user(user).first_name or "Me"
    at = [store.when(m.get("at")) for m in messages]
    # A message's own clock may be a little before the moment it was heard.
    new = {i for i, t in enumerate(at) if t is not None and t >= since - datetime.timedelta(minutes=1)} or {len(messages) - 1}
    first = min(new)
    if not any(str(messages[i].get("text") or "").strip() for i in new):
        return ""
    out = []
    for i in range(max(0, first - BEFORE), len(messages)):
        m, when = messages[i], at[i]
        text = " ".join(str(m.get("text") or "").split())[:LINE_MAX]
        out.append(f"{'>' if i in new else ' '} [{f'{when:%a %d %b %H:%M}' if when else '?'}] {name if m['from_me'] else m.get('sender') or 'They'}: {text}")
    return "\n".join(out)


async def _one(user: User, chat: Mapping[str, Any]) -> Optional[Moment]:
    read = next((h.func for h in registry.providers("chat_thread", user) if registry.source_of(h) == chat["source"]), None)
    since = store.when(chat["first_at"])
    if read is None or since is None:
        return None
    try:
        found = await asyncio.wait_for(read(user, chat["chat_id"], READ), READ_SECONDS)
        if not found or str(found.get("to_key")) != chat["chat_id"] or not found.get("messages"):
            return None
        lines = _lines(user, found["messages"], since)
        if not lines:
            return None
        name = str(chat["name"] or found.get("name") or "")
        said = await llm.complete_json(_prompt(user, {**chat, "name": name}, lines, clock.now()), SCHEMA, purpose=store.MOMENT,
                                       temperature=0.0, timeout=ASK_SECONDS, attempts=2, ref=f"chat:{chat['source']}")
    except Exception as e:
        logger.info(f"A chat of user {user.id} that paused was not read: {type(e).__name__}")
        return None
    kind, what = str(said.get("kind")), " ".join(str(said.get("what") or "").split())[:300]
    if not what or float(said.get("sure") or 0) < SURE.get(kind, 2.0):
        return None
    return Moment(chat["source"], chat["chat_id"], name, kind, what, lines)


async def read_paused(user: User, now: datetime.datetime) -> List[Moment]:
    """What the chats that just paused hold, those that hold nothing left out."""
    chats = await asyncio.to_thread(store.paused_chats, user, now, PAUSE, LONG)
    chats = [c for c in chats if (store.when(c["last_at"]) or now) > now - STALE]
    gate = asyncio.Semaphore(AT_ONCE)

    async def ask(chat: Mapping[str, Any]) -> Optional[Moment]:
        async with gate:
            return await _one(user, chat)
    return [m for m in await asyncio.gather(*(ask(c) for c in chats)) if m]
