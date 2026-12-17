"""Core's own connector tools and what every call returns (docs/connector.md, "The tools a
connected app sees").

Core's tools (:data:`CORE`), offered to every connected app before the add-ons' marked
tools: ``search`` (Dana's search), ``now`` (the Now screen), ``live_activities``,
``action_status`` (a held call's answer) and ``ask`` (a turn of Dana's agent in the
user's main thread, as if typed in the app; device ``mcp``). Their names are reserved
for core (``core.addons.addon.CONNECTOR_CORE_TOOLS``, which also keeps ``context``).
A tool that changes anything is left out at level ``read``.

:class:`Reply` is what a call returns over MCP; :func:`result_reply` turns a tool's
result into one (an ``untrusted_result`` tool's inside ``core.text.untrusted``'s frame,
capped like Dana's agent caps it; a failure as one sentence a person can read,
``isError``), :func:`held_reply` a held call's state.
"""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from core import live, now as now_screen, search as search_mod, session_runner, thread, tool_failure
from core.addons.addon import CONNECTOR_CORE_TOOLS
from core.agent import for_model, limit_tool_output
from core.connector import apps, catalog, held as held_calls, record
from core.runs import SessionBusyError
from core.users import User

ASK_TIMEOUT_SECONDS = 240.0
DEVICE = "mcp"
WAITING_SENTENCE = ("The user was asked to approve this in the Dana app. Do not call the tool again: "
                    "check the answer later with action_status and this action_id.")
OUTCOME_OF = {"waiting": "held", "running": "held", "approved": "approved", "denied": "denied", "expired": "expired",
              "failed": "failed"}


class ToolError(Exception):
    """A core tool's call that failed in a way the caller should read (an ``isError`` result)."""


@dataclass
class Reply:
    """What one call returns over MCP: text blocks, structured content, whether it failed."""
    texts: List[str]
    structured: Optional[Dict[str, Any]] = None
    error: bool = False

    def to_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"content": [{"type": "text", "text": t} for t in self.texts], "isError": self.error}
        if self.structured is not None:
            out["structuredContent"] = self.structured
        return out

    @property
    def size(self) -> int:
        """Characters returned."""
        return sum(len(t) for t in self.texts)


def failure(sentence: str) -> Reply:
    """An ``isError`` reply of one sentence."""
    return Reply([sentence], error=True)


def result_reply(tool_name: str, value: Any) -> Reply:
    """A tool's result as the caller gets it."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if tool_failure.looks_failed(text):
        return failure(tool_failure.sentence(tool_name, text))
    return Reply([for_model(tool_name, limit_tool_output(text))])


def held_reply(held: held_calls.Held, *, first: bool) -> Reply:
    """A held call's state: when ``first`` (the call that was held) and it ran, its result as
    if it had run at once; else its status, with the result once it ran."""
    status = {"action_id": held.id}
    if held.status in held_calls.OPEN:
        structured = {"status": "waiting_for_approval" if first else "waiting", **status,
                      "expires_at": record.wire_time(held.expires_at)}
        sentence = WAITING_SENTENCE if first else "The user has not answered yet in the Dana app."
        return Reply([json.dumps(structured), sentence], structured)
    if held.status == "approved":
        ran = result_reply(held.tool, held.result)
        if first:
            return ran
        structured = {"status": "approved", **status}
        return Reply([json.dumps(structured), *ran.texts], structured)
    if held.status == "failed":
        structured = {"status": "failed", **status}
        return Reply([json.dumps(structured), tool_failure.sentence(held.tool, held.result or "Error")], structured,
                     error=True)
    sentence = ("The user said no in the Dana app; do not try it again." if held.status == "denied"
                else "Nobody answered in time, so nothing was done.")
    structured = {"status": held.status, **status}
    return Reply([json.dumps(structured), sentence], structured)


# --- Core's tools ------------------------------------------------------------------------

def _schema(properties: Dict[str, Any], required: Tuple[str, ...] = ()) -> Dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(required)}


def _text(value: Any) -> Reply:
    return Reply([value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)])


async def _search(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    hits = await asyncio.to_thread(search_mod.search, user, str(args.get("query") or ""), int(args.get("limit") or 8))
    return _text(hits)


async def _now(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    screen = await now_screen.build(user)
    items = [{k: i.get(k) for k in ("id", "title", "body", "kind", "when") if i.get(k) is not None}
             for i in screen.get("items", [])]
    return _text({"now": screen.get("now"), "lede": screen.get("lede"), "items": items,
                  "notifications": screen.get("notifications")})


async def _live(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    return _text(await asyncio.to_thread(live.payload, user))


async def _action_status(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    found = held_calls.of_app(app, str(args.get("action_id") or "").strip())
    if found is None:
        raise ToolError("No call of this app has that action_id.")
    return held_reply(found, first=False)


def reply_of(events: List[Dict[str, Any]]) -> str:
    """What a finished run said: its reply, or why it stopped."""
    for event in reversed(events):
        kind = event.get("type")
        if kind == "final":
            return str(event.get("content") or "")
        if kind == "approval_required":
            card = event.get("card") or {}
            return (f"Dana is waiting for the user's approval in the Dana app: {card.get('title') or event.get('name')}. "
                    "Ask them to approve or deny it there.")
        if kind == "selection_required":
            return f"Dana asks the user to choose, in the Dana app: {event.get('prompt') or ''}"
        if kind == "iterations_exceeded":
            return "Dana stopped after many steps; the user can continue in the app."
        if kind == "error":
            raise ToolError(str(event.get("message") or "Dana failed to answer."))
        if kind == "cancelled":
            raise ToolError("The turn was cancelled.")
    raise ToolError("Dana did not answer.")


async def _ask(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    message = str(args.get("message") or "").strip()
    if not message:
        raise ToolError("Say what to ask Dana.")
    try:
        run = session_runner.start_agent_task(user, thread.THREAD_ID, message, device=DEVICE)
    except SessionBusyError:
        raise ToolError("Dana is busy with another message in the user's chat; try again in a moment.") from None
    if run.task is not None:
        try:
            await asyncio.wait_for(asyncio.shield(run.task), ASK_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            raise ToolError("Dana is still working; the answer will be in the user's chat.") from None
    return Reply([reply_of(run.events)])


Run = Callable[[apps.App, User, Dict[str, Any]], Awaitable[Reply]]


@dataclass(frozen=True)
class CoreTool:
    """One of core's connector tools: its face (as ``tools/list`` gives it), class and function."""
    name: str
    title: str
    description: str
    schema: Dict[str, Any]
    cls: str
    run: Run
    annotations: Dict[str, bool] = field(default_factory=dict)

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name, "title": self.title, "description": self.description, "inputSchema": self.schema,
                "annotations": self.annotations or {"readOnlyHint": True}}


CORE: Dict[str, CoreTool] = {t.name: t for t in (
    CoreTool("search", "Search Dana",
             "Search the user's things in Dana (tasks, notes, people, messages and more, from their add-ons).",
             _schema({"query": {"type": "string", "description": "What to look for"},
                      "limit": {"type": "integer", "description": "At most this many results per kind (1-20)"}},
                     ("query",)), catalog.READ, _search),
    CoreTool("now", "What is going on now",
             "What is going on for the user now: Dana's Now screen (the cards that need them, the day's summary).",
             _schema({}), catalog.READ, _now),
    CoreTool("live_activities", "Live activities",
             "The user's live activities now (timers, trains, agent sessions and the like).", _schema({}),
             catalog.READ, _live),
    CoreTool("action_status", "Check a call waiting for approval",
             "The answer to a call that waited for the user's approval in Dana, by its action_id: waiting, "
             "approved (with the result), denied, expired or failed.",
             _schema({"action_id": {"type": "string", "description": "The action_id the waiting call returned"}},
                     ("action_id",)), catalog.READ, _action_status),
    CoreTool("ask", "Ask Dana",
             "Ask Dana anything, as the user would in her app (it runs in their main chat and can use everything "
             "Dana can: their home, calendar, messages and more; actions that need the user's approval wait for it "
             "in the app).",
             _schema({"message": {"type": "string"}}, ("message",)), catalog.OUTSIDE, _ask,
             {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}),
)}
if not set(CORE) <= set(CONNECTOR_CORE_TOOLS):
    raise RuntimeError("core's connector tools must be named in core.addons.addon.CONNECTOR_CORE_TOOLS")


def core_tools(level: str) -> List[CoreTool]:
    """Core's tools an app at ``level`` sees (at ``read``, only those that read)."""
    return [t for t in CORE.values() if level == "act" or t.cls == catalog.READ]
