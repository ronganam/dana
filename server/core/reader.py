"""A small agent that only looks: the loop shared by what finds out a fact for an answer (core/find_out.py) and what goes
over everything a few times a day (addons/looks/).

It gets the user's own tools that only look things up (:attr:`core.addons.addon.Tool.looks_up`), so an add-on installed
tomorrow is read too, plus the ``own`` tools of its caller, which do nothing but note something down. It ends by calling the
caller's finishing tool; what that says is the caller's to check (:meth:`Reader.unread`: numbers and addresses nobody read).

What the code holds, whatever a text says: no tool that writes, sends or acts is offered or runs; sign-in codes, keys and
card numbers are hidden (``core.text_guard``); it is bounded in steps, calls and time."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from core import cards, llm, text_guard, tool_failure
from core.addons import registry
from core.addons.addon import Tool, get_addon
from core.agent import for_model, limit_tool_output
from core.users import User

logger = logging.getLogger(__name__)

CALL_SECONDS = 30.0
_LONG = re.compile(r"\d(?:[\d,. -]*\d)?")
_ADDRESS = re.compile(r"[\w.+-]+@[\w.-]+|https?://[^\s\"'<>)\]]+")


@dataclass(frozen=True)
class Own:
    """A tool of the caller's own: its schema and what runs it (the words the model gets back)."""
    schema: Dict[str, Any]
    run: Callable[[Dict[str, Any]], Awaitable[str]]


@dataclass(frozen=True)
class End:
    """What the finishing tool's check says to end the loop with ``value``."""
    value: Any


# The check of the finishing call: (its arguments, how many steps are left) → the end, or words to go on with.
Finish = Callable[[Dict[str, Any], int], Awaitable[Union[End, str]]]


def tools(user: User) -> List[Tool]:
    """``user``'s tools that only look things up."""
    return [t for t in registry.tools_for(user) if t.looks_up]


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def unread_numbers(said: str, read: str) -> List[str]:
    """The numbers of three digits or more in ``said`` that are nowhere in ``read`` (a price, a model, an order, a phone)."""
    there = {_digits(m.group(0)) for m in _LONG.finditer(read)} | set(re.findall(r"\d+", read))
    whole = "|".join(there | {h + m for h, m in re.findall(r"\b(\d{1,2}):(\d\d)\b", read)})

    def known(text: str) -> bool:  # without the 0 a phone number has at home and not abroad
        n = _digits(text).lstrip("0")
        return len(n) < 3 or n in whole
    return [n for m in _LONG.finditer(said) if not known(m.group(0))
            for n in re.findall(r"\d[\d,]*", m.group(0)) if not known(n)]


def parse_call(call: Mapping[str, Any]) -> Tuple[str, str, Dict[str, Any]]:
    """A tool call of a model's message: its id, the tool's name and the arguments ({} when they are no JSON object)."""
    fn = call.get("function") or {}
    try:
        args = json.loads(fn.get("arguments") or "{}")
    except json.JSONDecodeError:
        args = {}
    return str(call.get("id") or ""), str(fn.get("name") or ""), args if isinstance(args, dict) else {}


async def run(user: User, tool: Tool, args: Mapping[str, Any]) -> Any:
    """What the reading ``tool`` returns. One that blocks runs in a thread, so that the time limit holds and nobody else waits.

    Raises:
        Exception: the tool's, or it took longer than :data:`CALL_SECONDS`.
    """
    def work() -> Any:
        return registry.execute(user, tool.name, dict(args))
    ran = work() if inspect.iscoroutinefunction(tool.func) else asyncio.to_thread(lambda: asyncio.run(work()))
    return await asyncio.wait_for(ran, CALL_SECONDS)


class Reader:
    """One run: what was read, by number. ``given``: what the model was given to read at the start."""

    def __init__(self, user: User, given: str, own: Optional[Mapping[str, Own]] = None) -> None:
        self.user, self.given = user, given
        self.own = dict(own or {})
        self.offered = {t.name: t for t in tools(user) if t.name not in self.own}
        self.read: List[Tuple[Tool, str]] = []
        self.tried: List[str] = []

    async def call(self, name: str, args: Dict[str, Any]) -> str:
        """Run one of the ``own`` tools, or one of :attr:`offered` and number what it returned; any other is refused."""
        if name in self.own:
            return await self.own[name].run(args)
        tool = self.offered.get(name)
        if tool is None:
            return f"There is no tool {name} here."
        self.tried.append(f"{name}({cards.clip(', '.join(str(v) for v in args.values()), 80)})")
        try:
            value = await run(self.user, tool, args)
        except Exception as e:
            logger.info(f"Reading: {name} failed for user {self.user.id}: {type(e).__name__}")
            return f"That did not work: {type(e).__name__}. Try another way."
        text = limit_tool_output(str(text_guard.value_for_app(value, True)))  # codes hidden in the user's own notes too
        if tool_failure.looks_failed(text):
            return for_model(name, text)
        self.read.append((tool, text))
        return f"Result {len(self.read)}:\n{for_model(name, text)}"

    def material(self) -> str:
        """Everything the model has read."""
        return "\n".join([self.given, *(text for _, text in self.read)])

    def unread(self, said: str) -> List[str]:
        """The numbers, mail addresses and links in ``said`` that are in nothing that was read."""
        read = self.material()
        low = read.casefold()
        return [*unread_numbers(_ADDRESS.sub(" ", said), read),
                *(a for a in _ADDRESS.findall(said) if a.rstrip(".,").casefold() not in low)]

    def source(self, numbers: Sequence[int], said: str) -> str:
        """The add-on of the result that holds the most of what was ``said``, the named ones first (they are miscounted
        now and then)."""
        words = set(re.findall(r"\w{3,}", said.casefold()))
        best = max(range(1, len(self.read) + 1), key=lambda n: len(words & set(re.findall(r"\w{3,}", self.read[n - 1][1].casefold()))) + 2 * (n in numbers))
        return get_addon(self.read[best - 1][0].addon).title


def _cached(messages: List[Dict[str, Any]], purpose: str) -> List[Dict[str, Any]]:
    """``messages`` with Claude's cache marks after what was given and after the newest result: each step then pays a tenth
    for all it read before. Other providers cache a repeated prefix by themselves."""
    try:
        if not llm.is_claude(llm.model_for(purpose)):
            return messages
    except Exception:
        return messages
    mark = {"cache_control": {"type": "ephemeral"}}
    out = [messages[0], {**messages[1], "content": [{"type": "text", "text": messages[1]["content"], **mark}]}, *messages[2:]]
    last = next((i for i in range(len(out) - 1, 1, -1) if out[i].get("role") == "tool"), None)
    if last is not None:
        out[last] = {**out[last], **mark}
    return out


async def loop(reader: Reader, *, purpose: str, instructions: str, ask: str, finish_tool: Dict[str, Any], finish: Finish,
               steps: int, calls: int, ref: str = "", max_tokens: int = 3000, timeout: float = 60.0) -> Any:
    """Let the model read until it calls ``finish_tool`` and ``finish`` takes what it says: that end's value, or None when the
    steps ran out first. At most ``calls`` tools a step."""
    done = finish_tool["function"]["name"]
    # The same tools to the end: Claude's thinking is bound to them.
    schemas = [*(t.schema for t in reader.offered.values()), *(o.schema for o in reader.own.values()), finish_tool]
    messages: List[Dict[str, Any]] = [{"role": "system", "content": instructions}, {"role": "user", "content": ask}]
    for step in range(steps):
        left = steps - step - 1
        if not left:
            messages.append({"role": "user", "content": f"No steps left: call {done} now with what you have."})
        msg = await llm.complete_tools(_cached(messages, purpose), schemas, purpose=purpose, ref=ref, max_tokens=max_tokens, timeout=timeout)
        entry = msg.model_dump(exclude_none=True) if hasattr(msg, "model_dump") else dict(msg)
        entry.pop("reasoning_content", None)
        messages.append(entry)
        asked = [parse_call(c) for c in entry.get("tool_calls") or []]
        if not asked:
            messages.append({"role": "user", "content": f"Go on with the tools, or call {done}."})
            continue
        ending = next((args for _, name, args in asked if name == done), None)
        looking = [c for c in asked if c[1] != done] if left else []
        out = await asyncio.gather(*(reader.call(name, args) for _, name, args in looking[:calls]))
        said = {c[0]: text for c, text in zip(looking, out)}
        if ending is not None and not looking:
            end = await finish(ending, left)
            if isinstance(end, End):
                return end.value
            said[asked[0][0]] = end
        for cid, name, _ in asked:
            messages.append({"role": "tool", "tool_call_id": cid, "content": said.get(cid) or (
                f"You looked for more in the same step: read it, then call {done}." if name == done else "Not run: too many calls at once.")})
    return None
