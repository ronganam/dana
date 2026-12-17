"""Core's own connector tools and what every call returns (docs/connector.md, "The tools a
connected app sees").

Core's tools (:data:`CORE`), offered to every connected app before the add-ons' marked
tools: ``context`` (who the user is, what this app has, what waits for approval),
``search`` (Dana's search), ``now`` (the Now screen), ``live_activities``,
``action_status`` (a held call's answer, or an ask's) and ``ask`` (a turn of Dana's
agent in the app's own session, carrying others' text). Their names are reserved for
core (``core.addons.addon.CONNECTOR_CORE_TOOLS``). A tool that changes anything is left
out at level ``read``.

``ask`` (:func:`_ask`): the message, prefaced with which app sent it, starts a run in
the app's own session (:func:`ask_session`, titled with the app's name, listed with
the user's chats; never the shared thread) as a turn that carries others' text
(``session_runner.start_agent_task(untrusted=True)``: its ``acts_outside`` tools ask
first). It waits ``CONNECTOR_HOLD_SECONDS``: the reply when the run ended by then,
else ``{"status": "working", "action_id"}``; ``action_status`` with that id answers
from the session: still working, waiting for the user (an approval there is a normal
chat approval, pushed like one), or Dana's last reply.

:class:`Reply` is what a call returns over MCP; :func:`result_reply` turns a tool's
result into one (an ``untrusted_result`` tool's inside ``core.text.untrusted``'s frame,
capped like Dana's agent caps it; a failure as one sentence a person can read,
``isError``), :func:`held_reply` a held call's state.
"""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from core import (approval_text, clock, followup, live, now as now_screen, search as search_mod, session_runner,
                  tool_failure, user_profile, users, zones)
from core.addons import store
from core.addons.addon import CONNECTOR_CORE_TOOLS, get_addon
from core.agent import for_model, limit_tool_output
from core.connector import apps, catalog, held as held_calls, record
from core.runs import Run, SessionBusyError, runs
from core.session import create_new_session_db, get_history, get_pending, get_session_state, set_session_title
from core.users import User

DEVICE = "mcp"
# An ask's session: connector-<app id>; its action_id: ask_<run id>.
ASK_SESSION_PREFIX = "connector-"
ASK_ACTION_PREFIX = "ask_"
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
    action_id = str(args.get("action_id") or "").strip()
    if action_id.startswith(ASK_ACTION_PREFIX):
        return _ask_status(app, user, action_id)
    found = held_calls.of_app(app, action_id)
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


def ask_session(app: apps.App) -> str:
    """The session ``app``'s asks run in (one per connected app)."""
    return ASK_SESSION_PREFIX + app.id


def ask_message(app: apps.App, message: str) -> str:
    """An ask's message as Dana's agent reads it: prefaced with the app that sent it."""
    return f"[Sent by {app.name}, an app the user connected to Dana]\n{message}"


def _waits_for_user(user: User, session_id: str) -> Optional[str]:
    """What the session waits for from the user, in a sentence (None: nothing)."""
    pending = get_pending(user.id, session_id) or {}
    status = pending.get("status")
    if status in ("pending_approval", "tool_call") and pending.get("tool_name"):
        card = approval_text.describe(str(pending["tool_name"]), pending.get("tool_args"), user)
        return (f"Dana is waiting for the user's approval in the Dana app: {card['title']}. "
                "Ask them to approve or deny it there.")
    if status == "awaiting_selection":
        return f"Dana asks the user to choose, in the Dana app: {pending.get('prompt') or ''}"
    if status == "iterations_exceeded":
        return "Dana stopped after many steps; the user can continue in the app."
    return None


def _last_reply(user: User, session_id: str) -> str:
    """Dana's last words in the session after its last message (its reply)."""
    for entry in reversed(get_history(user.id, session_id)):
        if entry.get("role") == "user":
            break
        if entry.get("role") == "assistant" and isinstance(entry.get("content"), str) and entry["content"].strip():
            return entry["content"]
    return ""


def _ask_status(app: apps.App, user: User, action_id: str) -> Reply:
    """``action_status`` of an ask: the state of the app's ask session."""
    sid = ask_session(app)
    if get_session_state(user.id, sid) is None:
        raise ToolError("No call of this app has that action_id.")
    status = {"action_id": action_id}
    if runs.active(user.id, sid) is not None:
        structured = {"status": "working", **status}
        return Reply([json.dumps(structured), "Dana is still working on it."], structured)
    waiting = _waits_for_user(user, sid)
    if waiting is not None:
        structured = {"status": "waiting_for_user", **status}
        return Reply([json.dumps(structured), waiting], structured)
    structured = {"status": "answered", **status}
    return Reply([json.dumps(structured), _last_reply(user, sid) or "Dana did not answer."], structured)


_asked: set = set()


def _push_prompt(run: Run) -> None:
    """The run ended while ``ask`` followed it, waiting for the user: push that like any chat's
    approval (followup.send; a run followed to its end is not pushed on its own)."""
    task = asyncio.get_running_loop().create_task(followup.send(run))
    _asked.add(task)
    task.add_done_callback(_asked.discard)


async def _ask(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    message = str(args.get("message") or "").strip()
    if not message:
        raise ToolError("Say what to ask Dana.")
    sid = ask_session(app)
    create_new_session_db(user.id, sid, title=app.name)
    if (get_session_state(user.id, sid) or {}).get("title") != app.name:
        set_session_title(user.id, sid, app.name)
    try:
        run = session_runner.start_agent_task(user, sid, ask_message(app, message), device=DEVICE, untrusted=True)
    except SessionBusyError:
        raise ToolError("Dana is still working on this app's last ask: check it with action_status.") from None
    action_id = ASK_ACTION_PREFIX + run.run_id
    if run.task is not None:
        with run.attach():
            try:
                await asyncio.wait_for(asyncio.shield(run.task), held_calls.hold_seconds())
            except asyncio.TimeoutError:
                structured = {"status": "working", "action_id": action_id}
                return Reply([json.dumps(structured), "Dana is still working on it. Do not ask again: check the "
                              "answer later with action_status and this action_id."], structured)
            except Exception:
                pass  # its events say how it ended
    waiting = _waits_for_user(user, sid)
    if waiting is not None:
        _push_prompt(run)
        structured = {"status": "waiting_for_user", "action_id": action_id}
        return Reply([json.dumps(structured), waiting], structured)
    structured = {"status": "answered", "action_id": action_id}
    return Reply([reply_of(run.events)], structured)


def _context(app: apps.App, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    """Who the user is, what this app has and what waits for approval (the ``context`` tool)."""
    profile = user_profile.for_user(user)
    accounts = []
    for info in store.list_connections(user):
        if info.account and not info.account_conflict:
            try:
                title = get_addon(info.addon).title
            except KeyError:
                continue
            accounts.append({"addon": info.addon, "title": title, "account": info.account})
    household = [u.name for u in users.list_users() if u.id != user.id and u.demo == user.demo]
    always, depends = [], []
    for tool in apps.tools(app, user):
        assert tool.connector is not None
        face = {"name": tool.connector.name, "title": tool.connector.title}
        cls = catalog.tool_class(tool)
        if cls == catalog.SEND:
            (always if tool.confirm is True else depends).append(face)
        elif cls == catalog.OUTSIDE:
            if tool.connector.name not in app.allowed or tool.connector.ask is True:
                always.append(face)
            elif tool.connector.ask is not None:
                depends.append(face)
    addons = []
    for name in app.addons:
        try:
            addons.append({"name": name, "title": get_addon(name).title})
        except KeyError:
            continue
    return {
        "user": {"name": profile.name, "other_names": user.other_names, "pronoun": profile.pronoun,
                 "time_zone": str(clock.get_timezone()), "own_accounts": accounts},
        "places": [{"name": z.name, "home": z.is_home} for z in zones.list_zones(user)],
        "household": household,
        "app": {"name": app.name, "level": app.level, "addons": addons},
        "approval": {"always_asks": always, "asks_for_some_arguments": depends,
                     "runs_without_asking": list(app.allowed),
                     "how": "A call that waits answers status waiting_for_approval with an action_id: the user "
                            "approves or denies it in the Dana app. Never repeat it; ask action_status."},
    }


async def _context_tool(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    return _text(await asyncio.to_thread(_context, app, user, args))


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
    CoreTool("context", "Who the user is",
             "Call once first: who the user is (name, other names, their own accounts, time zone, places, the "
             "names of their household), which of their add-ons this app has, and which calls wait for the "
             "user's approval in Dana.", _schema({}), catalog.READ, _context_tool),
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
             "Hand Dana's own agent a request (it runs in this app's own chat in Dana and can use everything Dana "
             "can: the user's home, calendar, messages and more; anything that sends or acts outside Dana waits "
             "for the user's approval in the Dana app). Answers within about half a minute, else status working "
             "with an action_id: check it with action_status.",
             _schema({"message": {"type": "string"}}, ("message",)), catalog.OUTSIDE, _ask,
             {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}),
)}
if not set(CORE) <= set(CONNECTOR_CORE_TOOLS):
    raise RuntimeError("core's connector tools must be named in core.addons.addon.CONNECTOR_CORE_TOOLS")


def core_tools(level: str) -> List[CoreTool]:
    """Core's tools an app at ``level`` sees (at ``read``, only those that read)."""
    return [t for t in CORE.values() if level == "act" or t.cls == catalog.READ]
