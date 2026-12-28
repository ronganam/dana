"""The prepared first step of an idea (docs/looks.md, "A prepared step"): one or a few calls of Dana's own tools, written down
while she looks and run only by the user's tap on the whole of what they do.

:func:`prepare` checks a step while the model can still correct it: the tools are the user's and change something, the
arguments fit their schemas, the ids, addresses and numbers in them were read, no gap is left in a text. It is kept with
the approval card of each call (``core.approval_text``), which is all the user is shown and answers. :func:`run` runs the
kept calls, with the one text the user may have changed; nothing else comes from the client."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

import jsonschema

from core import action_log, approval_text, tool_failure, undo, users
from core.addons import registry
from core.addons.addon import Tool
from core.addons.hooks import MaybeSent
from core.connector import catalog as connector_catalog
from core.reader import Reader
from core.users import User
from addons.looks import store

logger = logging.getLogger(__name__)

CALLS_MAX = 5
BUTTON_MAX, LABEL_MAX, TEXT_MAX = 26, 40, 4000
_GAP = re.compile(r"\[[^\]\n]{1,60}\]|<[a-zא-ת _-]{2,40}>|_{3,}|\bX{2,}\b|\{\w*\}", re.I)
# A time or a date in a message may be Dana's proposal: it need not have been read.
_WHEN = re.compile(r"\b\d{1,2}:\d\d\b|\b\d{4}-\d\d-\d\d(?:T[\d:+.-]+)?\b|\b\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\b|\b20\d\d\b")
_REF = re.compile(r"(^|_)(ids?|to|chat|recipients?|phone|number|emails?|address|attendees|cc|bcc|account|url|link)$")


class Wrong(ValueError):
    """Why a step cannot be kept, for the model."""


def offered(user: User) -> Dict[str, Tool]:
    """The tools a step may be made of: ``user``'s that change something and say in words of their own what (``describe=``)."""
    return {t.name: t for t in registry.tools_for(user) if t.describe and (t.is_write or t.confirm or t.acts_outside) and t.addon != store.ADDON}


def catalog(user: User) -> str:
    """One line per tool a step may use."""
    return "\n".join(f"- {t.name}: {' '.join(str(t.schema['function'].get('description') or '').split())[:140]}" for t in offered(user).values())


def details(user: User, names: Sequence[Any]) -> str:
    tools = offered(user)
    return "\n".join(json.dumps(tools[n].schema["function"], ensure_ascii=False)
                     if n in tools else f"There is no tool {n} for a step." for n in map(str, names[:8]))


def strings(value: Any, key: str = "") -> Iterator[Tuple[str, str]]:
    if isinstance(value, Mapping):
        for k, v in value.items():
            yield from strings(v, str(k))
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from strings(v, key)
    elif value not in (None, "") and not isinstance(value, bool):
        yield key, str(value)


def _text_arg(args: Mapping[str, Any], card: Mapping[str, Any]) -> str:
    """The argument that is the words sent (the card's body), which the user may change; "" for none."""
    body = str(card.get("body") or "").strip()
    return next((k for k, v in args.items() if body and isinstance(v, str) and v.strip() == body), "")


def _checked(user: User, reader: Reader, raw: Any) -> Tuple[Tool, Dict[str, Any], bool]:
    """The tool and arguments of a call the model wrote, and whether it sends or deletes."""
    if not isinstance(raw, dict) or not isinstance(raw.get("args"), dict):
        raise Wrong("each call is {tool, args}")
    name, args = str(raw.get("tool") or ""), raw["args"]
    tool = offered(user).get(name)
    if tool is None:
        raise Wrong(f"there is no tool {name} for a step")
    known = (tool.schema["function"].get("parameters") or {}).get("properties") or {}
    if set(args) - set(known):
        raise Wrong(f"{name} has no {', '.join(sorted(set(args) - set(known)))}; it takes {', '.join(known)}")
    try:
        jsonschema.validate(args, tool.schema["function"].get("parameters") or {})
    except jsonschema.ValidationError as e:
        raise Wrong(f"{name}: {e.message[:200]} (its parameters: tool_details)") from None
    card = approval_text.describe(name, args, user)
    # As a turn that read others' words, which every look is: what acts outside Dana, or a lock, is a step that sends.
    sends = registry.needs_confirmation(name, args, untrusted=True)
    text = _text_arg(args, card)
    read = reader.material().casefold()
    for key, value in strings(args):
        if key != text and _REF.search(key) and value.casefold() not in read and reader.unread(value) != []:
            raise Wrong(f"{name}: {key} {value!r} is in nothing you read; look it up")
    if sends:
        made_up = reader.unread(_WHEN.sub(" ", " ".join(v for _, v in strings(args))))
        if made_up:
            raise Wrong(f"{name}: {', '.join(made_up)} is in nothing you read; correct it or leave it out")
        gap = _GAP.search("\n".join(v for _, v in strings(args)))
        if gap:
            raise Wrong(f"{name}: there is a gap to fill ({gap.group(0)}); write it whole, or ask in it for what is missing")
    return tool, args, sends


async def _call(user: User, reader: Reader, raw: Any) -> Dict[str, Any]:
    """One call, checked, its target exact: a name becomes the one chat or task it names now, not when it is tapped."""
    tool, args, sends = await asyncio.to_thread(_checked, user, reader, raw)
    name = tool.name
    try:
        args = await connector_catalog.pin(tool, user, args)
    except Exception as e:
        raise Wrong(f"{name}: {str(e)[:400] or type(e).__name__}") from None
    unsaid = await asyncio.to_thread(approval_text.unsaid, name, args, user)
    card = await asyncio.to_thread(_card, user, name, args, unsaid)
    if approval_text.too_long(card):
        raise Wrong(f"{name}: too long to read before saying yes")
    if any(value == approval_text.BY_NAME for _, value in card["facts"]):
        raise Wrong(f"{name}: give the chat's id, as you read it, not its name")
    text = _text_arg(args, card) if registry.needs_confirmation(name, args) else ""
    return {"tool": name, "args": args, "card": card, "unsaid": unsaid, "text": text, "sends": sends}


def _card(user: User, name: str, args: Dict[str, Any], unsaid: Sequence[str]) -> Dict[str, Any]:
    card = approval_text.with_all(approval_text.describe(name, args, user), args, unsaid)
    return {k: card.get(k) for k in ("title", "body_label", "body", "facts", "yes")}


def fresh(user: User, step: Mapping[str, Any]) -> Dict[str, Any]:
    """``step`` with its cards' facts as they read now: "tomorrow" is another day than when it was prepared. The rest stays
    as it was: a name the tool knew then, it may not know now."""
    def now(c: Mapping[str, Any]) -> Dict[str, Any]:
        said = dict(_card(user, c["tool"], c["args"], c.get("unsaid") or ())["facts"])
        return {**c, "card": {**c["card"], "facts": [(k, said.get(k, v)) for k, v in c["card"].get("facts") or []]}}
    return {**step, "calls": [now(c) for c in step["calls"]]}


async def prepare(user: User, reader: Reader, label: Any, calls: Any) -> Dict[str, Any]:
    """A step of ``calls`` ([{tool, args}]), checked.

    Raises:
        Wrong: what is wrong with it, for the model to correct.
    """
    calls = calls if isinstance(calls, list) else []
    if not 1 <= len(calls) <= CALLS_MAX:
        raise Wrong(f"a step is 1 to {CALLS_MAX} calls")
    kept = [await _call(user, reader, c) for c in calls]
    if sum(1 for c in kept if c["sends"]) and len(kept) > 1 and any(c["text"] for c in kept):
        raise Wrong("a message is a step of its own: prepare it alone")
    label = " ".join(str(label or "").split())
    yes = str(kept[0]["card"].get("yes") or "")
    # What sends or deletes is named by its own tool, never by the model.
    named = yes if len(kept) == 1 and kept[0]["sends"] and yes and yes != "Approve" else ""
    if any(c["sends"] for c in kept) and not named:
        named = "Yes, do it"
    if not (named or label):
        raise Wrong("label: what the button says")
    return {"label": (label or named)[:LABEL_MAX], "button": (named or label)[:BUTTON_MAX], "calls": kept}


def shown(step: Mapping[str, Any]) -> str:
    """The step as the model reads it back."""
    return "\n".join(f"{c['card']['title']}" + (f": {c['card']['body']}" if c["card"].get("body") else "")
                     + "".join(f"; {k}: {v}" for k, v in c["card"].get("facts") or []) for c in step["calls"])


def to_wire(step: Mapping[str, Any]) -> Dict[str, Any]:
    """The step as a client draws it (docs/looks.md, "An idea"): ``text`` when its words may be changed."""
    first = step["calls"][0]
    out: Dict[str, Any] = {"label": step["label"], "button": step["button"], "sends": any(c["sends"] for c in step["calls"]),
                           "calls": [{"title": c["card"]["title"], "body_label": c["card"].get("body_label") or "",
                                      "body": c["card"].get("body") or "", "facts": [list(f) for f in c["card"].get("facts") or []]}
                                     for c in step["calls"]]}
    if first["text"]:
        out["text"] = str(first["args"][first["text"]])
    return out


def small(step: Mapping[str, Any]) -> bool:
    """All of what it does fits a notification, so its button may be there."""
    return len(step["calls"]) == 1 and approval_text.approve_outside(step["calls"][0]["card"])


async def _one(user: User, call: Mapping[str, Any], text: Optional[str], surface: str) -> Tuple[bool, str, List[Dict[str, str]]]:
    """Run one kept call as the approval it is: (it worked, what came of it, its undo ids)."""
    args = dict(call["args"])
    if call["text"] and text is not None:
        args[call["text"]] = text
    entry = action_log.approval_asked(user, call["tool"], args, action_log.Why("tap"))
    with users.acting_as(user), action_log.answering(call["tool"]), undo.collect() as undos:
        try:
            value = await registry.execute(user, call["tool"], args)
            said = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
            ok = not tool_failure.looks_failed(said)
            words = said if ok else tool_failure.sentence(call["tool"], said)
        except MaybeSent as e:
            ok, words = True, str(e)
        except registry.ToolNotAvailable:
            ok, words = False, "That can't be done from here any more."
        except Exception as e:
            logger.warning(f"The step {call['tool']} of an idea failed for user {user.id}: {type(e).__name__}: {e}")
            ok, words = False, tool_failure.sentence(call["tool"], "Error", e)
    action_log.approval_answered(user, entry, "approved", result=words if ok else f"Error: {words}",
                                 undos=[u["id"] for u in undos], surface=surface)
    return ok, words, list(undos)


async def run(user: User, step: Mapping[str, Any], text: Optional[str], surface: str,
              ran: Callable[[int], None]) -> Tuple[bool, int, str, List[Dict[str, str]]]:
    """Run the step's calls in order, stopping at one that fails: (all worked, how many did, the last words, the undos).
    ``ran`` is told after each that worked, so that one cut off later is not run again."""
    undos: List[Dict[str, str]] = []
    words = ""
    for n, call in enumerate(step["calls"]):
        ok, words, more = await _one(user, call, text, surface)
        undos += more
        if not ok:
            return False, n, words, undos
        ran(n + 1)
    return True, len(step["calls"]), words, undos
