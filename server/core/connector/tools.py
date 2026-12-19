"""Core's own connector tools and what every call returns (docs/connector.md, "The tools a
connected app sees").

Core's tools (:data:`CORE`), offered to every connected app before the add-ons' marked
tools: ``get_user_context`` (who the user is, what this app has, what waits for
approval), ``search`` (Dana's search over the app's add-ons), ``get_today_overview``
(what is going on now from the app's add-ons: ``core.now.overview_for``),
``list_live_activities`` (the app's add-ons'),
``get_action_status`` (a held call's answer, or an ``ask_dana``'s) and ``ask_dana`` (a
turn of Dana's agent in the app's own session, carrying others' text; for an app that acts
like Dana, a turn as the user typed it). Their names are
reserved for core (``core.addons.addon.CONNECTOR_CORE_TOOLS``). A tool that changes
anything is left out at level ``read``.

``ask_dana`` (:func:`_ask`): the message, prefaced with which app sent it, starts a run
in the app's own session (``asks.session_of``, titled with the app's name, listed with
the user's chats; never the shared thread) as a turn that carries others' text
(``session_runner.start_agent_task(untrusted=True)``: its ``acts_outside`` tools ask
first), or, for an app that acts like Dana (``App.as_user``), as a turn the user typed in
Dana's own chat (careful only for what the run itself reads), with exactly the app's tools
(core/connector/scope.py); its reply goes back framed
as others' text. It waits ``CONNECTOR_HOLD_SECONDS``: the reply when the run ended by then, else
``{"status": "working", "action_id"}``; ``get_action_status`` with that id answers for
that ask (core/connector/asks.py): still working, waiting for the user (an approval
there is a normal chat approval, pushed like one), its reply, or superseded (a new ask
while the last one still waits for the user declines that prompt, as a new message
does in the shared thread).

:class:`Reply` is what a call returns over MCP; :func:`result_reply` turns a tool's
result into one (an ``untrusted_result`` or ``Connector(others_text=True)`` tool's inside
``core.text.untrusted``'s frame,
capped like Dana's agent caps it; a failure as one sentence a person can read,
``isError``), :func:`held_reply` a held call's state.
"""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from core import (clock, followup, live, now as now_screen, search as search_mod, session_runner, tool_failure,
                  user_profile, users, zones)
from core.addons import store
from core.addons.addon import CONNECTOR_CORE_TOOLS, connector_tool, find_tool, get_addon
from core.agent import limit_tool_output
from core.connector import apps, asks, catalog, held as held_calls, record, slow
from core.runs import Run, SessionBusyError, runs
from core.session import create_new_session_db, get_session_state, set_session_title
from core.text import untrusted, wholly_framed_here
from core.users import User

DEVICE = "mcp"
# Core's tools by role: the names other parts of core and the server's instructions use.
CONTEXT, SEARCH, OVERVIEW, LIVE, STATUS, ASK = ("get_user_context", "search", "get_today_overview",
                                                "list_live_activities", "get_action_status", "ask_dana")
WAITING_SENTENCE = ("The user was asked to approve this in the Dana app. Do not call the tool again: "
                    f"check the answer later with {STATUS} and this action_id.")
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


def framed(source: str, text: str) -> str:
    """``text`` inside ``core.text.untrusted``'s frame, unless it is already one frame made here, whole (a text
    with a frame inside, of one task among others, is framed again: the rest is others' text too)."""
    return text if wholly_framed_here(text) else untrusted(source, text)


def failed_sentence(tool_name: str, content: Any) -> str:
    """Why a tool failed, as an app reads it (``tool_failure.sentence``): the tool's own first sentence is
    framed as others' text, since it can quote what the tool read (a chat's name, a task's title); Dana's
    plain sentences ("WhatsApp didn't answer.") are not."""
    said = tool_failure.sentence(tool_name, content)
    tool = find_tool(tool_name)
    if tool is not None and tool_failure.own_words(tool_name, content):
        name = tool.connector.name if tool.connector is not None else tool_name
        return framed(f"why the {name} tool failed", said)
    return said


def result_reply(tool_name: str, value: Any) -> Reply:
    """A tool's result as the caller gets it: capped as Dana's agent caps it, framed as others'
    text when the tool's result carries it (``catalog.frames_result``)."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if tool_failure.looks_failed(text):
        return failure(failed_sentence(tool_name, text))
    text = limit_tool_output(text)
    tool = find_tool(tool_name)
    if tool is not None and catalog.frames_result(tool):
        name = tool.connector.name if tool.connector is not None else tool_name
        text = framed(f"what the {name} tool returned", text)
    return Reply([text])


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
        return Reply([json.dumps(structured), failed_sentence(held.tool, held.result or "Error")], structured,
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


def _framed_json(tool: str, value: Any) -> Reply:
    """A core tool's JSON result framed as others' text (titles, notes and previews can be theirs)."""
    return Reply([framed(f"what the {tool} tool returned", json.dumps(value, ensure_ascii=False, default=str))])


async def _search(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    hits = await asyncio.to_thread(search_mod.search, user, str(args.get("query") or ""), int(args.get("limit") or 8),
                                   app.addons)
    return _framed_json(SEARCH, hits)


async def _overview(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    return _framed_json(OVERVIEW, await now_screen.overview_for(user, app.addons))


async def _live(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    shown = [live.to_json(c) for c in await asyncio.to_thread(live.listed, user) if c.addon in app.addons]
    return _framed_json(LIVE, {"activities": shown})


async def _action_status(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    action_id = str(args.get("action_id") or "").strip()
    if action_id.startswith(slow.PREFIX):  # a call that outlasted the connector listener's deadline
        found_slow = slow.status(app.id, action_id)
        if found_slow is None:
            raise ToolError("No call of this app has that action_id.")
        return Reply(found_slow["texts"], found_slow["structured"], error=found_slow["error"])
    if action_id.startswith(asks.ACTION_PREFIX):
        found = asks.current(user, app.id, action_id)
        if found is None:
            raise ToolError("No call of this app has that action_id.")
        return ask_reply(found)
    held = held_calls.of_app(app, action_id)
    if held is None:
        raise ToolError("No call of this app has that action_id.")
    return held_reply(held, first=False)


def ask_message(app: apps.App, message: str) -> str:
    """An ask's message as Dana's agent reads it: prefaced with the app that sent it."""
    return f"[Sent by {app.name}, an app the user connected to Dana]\n{message}"


def dana_said(reply: str) -> str:
    """Dana's reply to an ask, framed as others' text: it can quote messages, mail, notifications."""
    return framed(f"Dana's reply to this app's {ASK}", reply)


def ask_reply(ask: asks.Ask) -> Reply:
    """An ask's state as ``get_action_status`` gives it (an answer framed: :func:`dana_said`)."""
    structured = {"status": ask.status, "action_id": ask.id}
    words = {asks.WORKING: "Dana is still working on it.",
             asks.SUPERSEDED: f"A later {ASK} of this app came before the user answered this one; it was left "
                              "unanswered."}.get(ask.status) or ask.reply or "Dana did not answer."
    if ask.status == asks.ANSWERED:
        words = dana_said(words)
    return Reply([json.dumps(structured), words], structured, error=ask.status == asks.FAILED)


_asked: set = set()


def _push_prompt(run: Run) -> None:
    """The run ended while ``ask_dana`` followed it, waiting for the user: push that like any chat's
    approval (followup.send; a run followed to its end is not pushed on its own)."""
    task = asyncio.get_running_loop().create_task(followup.send(run))
    _asked.add(task)
    task.add_done_callback(_asked.discard)


async def _ask(app: apps.App, user: User, args: Dict[str, Any]) -> Reply:
    message = str(args.get("message") or "").strip()
    if not message:
        raise ToolError("Say what to ask Dana.")
    sid = asks.session_of(app.id)
    create_new_session_db(user.id, sid, title=app.name)
    if (get_session_state(user.id, sid) or {}).get("title") != app.name:
        set_session_title(user.id, sid, app.name)
    busy = ToolError(f"Dana is still working on this app's last ask: check it with {STATUS}.")
    if runs.active(user.id, sid) is not None:
        raise busy
    # A new ask moves the app's session on, as a new message does in the shared thread: a prompt of
    # the last ask still open counts as declined (that ask is then superseded).
    session_runner.decline_prompt(user, sid, DEVICE)
    try:
        run = session_runner.start_agent_task(user, sid, ask_message(app, message), device=DEVICE,
                                              untrusted=not app.as_user)
    except SessionBusyError:
        raise busy from None
    action_id = asks.ACTION_PREFIX + run.run_id
    asks.start(user, app.id, action_id)
    if run.task is not None:
        with run.attach():
            try:
                await asyncio.wait_for(asyncio.shield(run.task), held_calls.hold_seconds())
            except asyncio.TimeoutError:
                structured = {"status": asks.WORKING, "action_id": action_id}
                return Reply([json.dumps(structured), "Dana is still working on it. Do not ask again: check the "
                              f"answer later with {STATUS} and this action_id."], structured)
            except Exception:
                pass  # its events say how it ended
    found = asks.current(user, app.id, action_id) or asks.Ask(action_id, app.id, asks.FAILED, "Dana did not answer.")
    if found.status == asks.FAILED:
        raise ToolError(found.reply)
    structured = {"status": found.status, "action_id": action_id}
    if found.status == asks.WAITING:
        _push_prompt(run)
        return Reply([json.dumps(structured), found.reply], structured)
    return Reply([dana_said(found.reply or "Dana did not answer.")], structured)


def _context(app: apps.App, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    """Who the user is, what this app has and what waits for approval (``get_user_context``)."""
    profile = user_profile.for_user(user)
    accounts = []
    for info in store.list_connections(user):
        if info.addon in app.addons and info.account and not info.account_conflict:  # only the app's add-ons
            try:
                title = get_addon(info.addon).title
            except KeyError:
                continue
            accounts.append({"addon": info.addon, "title": title, "account": info.account})
    household = [u.name for u in users.list_users() if u.id != user.id and u.demo == user.demo]
    always, depends, runs = [], [], []
    for tool in apps.tools(app, user):
        assert tool.connector is not None
        face = {"name": tool.connector.name, "title": tool.connector.title}
        cls = catalog.tool_class(tool)
        if app.as_user:  # only what Dana would ask the user about asks (core/connector/policy.py)
            if cls == catalog.SEND:
                (always if tool.confirm is True else depends).append(face)
            elif cls != catalog.READ:
                runs.append(tool.connector.name)
        elif cls == catalog.SEND:
            (always if tool.confirm is True or tool.connector.ask is True else depends).append(face)
        elif cls == catalog.OUTSIDE:
            if tool.connector.name not in app.allowed or tool.connector.ask is True:
                always.append(face)
            elif tool.connector.ask is not None:
                depends.append(face)
        elif tool.connector.ask is True:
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
        # Places are the tasks add-on's zones: only an app that sees tasks learns them.
        "places": ([{"name": z.name, "home": z.is_home} for z in zones.list_zones(user)]
                   if "tasks" in app.addons else []),
        "household": household,
        "app": {"name": app.name, "level": app.level, "addons": addons},
        "approval": {"always_asks": always, "asks_for_some_arguments": depends,
                     "runs_without_asking": runs if app.as_user else list(app.allowed),
                     "how": "A call that waits answers status waiting_for_approval with an action_id: the user "
                            f"approves or denies it in the Dana app. Never repeat it; ask {STATUS}."},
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

    as_user: str = ""  # its description for an app that acts like Dana, when it differs

    def describe(self, level: str = catalog.ACT) -> Dict[str, Any]:
        """Its face in ``tools/list`` for an app at ``level``."""
        words = self.as_user if level == catalog.FULL and self.as_user else self.description
        return {"name": self.name, "title": self.title, "description": words, "inputSchema": self.schema,
                "annotations": self.annotations or {"readOnlyHint": True}}


CORE: Dict[str, CoreTool] = {t.name: t for t in (
    CoreTool(CONTEXT, "Get context about you",
             "Call once first: who the user is (name, other names, their own accounts, time zone, places, the "
             "names of their household), which of their add-ons this app has, and which calls wait for the "
             "user's approval in Dana.", _schema({}), catalog.READ, _context_tool),
    CoreTool(SEARCH, "Search Dana",
             "Search the user's things in Dana kept by the add-ons this app has (tasks, notes, people and more: "
             "only those add-ons' items).",
             _schema({"query": {"type": "string", "description": "What to look for"},
                      "limit": {"type": "integer", "description": "At most this many results per kind (1-20)"}},
                     ("query",)), catalog.READ, _search),
    CoreTool(OVERVIEW, "Get today's overview",
             "What is going on for the user now, from the add-ons this app has: the date and time, the cards on "
             "their home screen in Dana that those add-ons made (most important first), the rest of today from "
             "them by part of the day, what of theirs is live right now and, with the weather add-on, the "
             "weather. Call it once for \"what's going on?\" or \"what do I have today?\".",
             _schema({}), catalog.READ, _overview),
    CoreTool(LIVE, "List live activities",
             "The user's live activities now (timers, trains and the like) that the add-ons this app has run.",
             _schema({}),
             catalog.READ, _live),
    CoreTool(STATUS, "Get an action's status",
             f"The answer to a call that returned an action_id, by that id: a call that waited for the user's "
             f"approval in Dana (waiting, approved with the result, denied, expired or failed) or an {ASK} "
             "(working, waiting_for_user, answered with Dana's reply, failed or superseded).",
             _schema({"action_id": {"type": "string", "description": "The action_id the call returned"}},
                     ("action_id",)), catalog.READ, _action_status),
    CoreTool(ASK, "Ask Dana",
             "Hand Dana's own agent a request in words: it runs in this app's own chat in Dana with the same tools "
             "this app has (nothing more), and anything that sends or acts outside Dana waits for the user's "
             "approval in the Dana app. Answers within about half a minute, else status working with an "
             f"action_id: check it with {STATUS}.",
             _schema({"message": {"type": "string", "description": "The request, in the user's words or yours"}},
                     ("message",)), catalog.OUTSIDE, _ask,
             {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True},
             "Hand Dana's own agent a request in words, as if the user typed it in Dana: it runs in this app's own "
             "chat in Dana with the same tools this app has (nothing more), and only what Dana would ask the user "
             "about (sending to people, deleting, paying) waits for the user's approval in the Dana app. Answers "
             f"within about half a minute, else status working with an action_id: check it with {STATUS}."),
)}
if not set(CORE) <= set(CONNECTOR_CORE_TOOLS):
    raise RuntimeError("core's connector tools must be named in core.addons.addon.CONNECTOR_CORE_TOOLS")


def choice() -> Dict[str, Any]:
    """Core's own tools as a group of ``GET /api/connector/apps``'s ``choices``: every connected
    app has them (at level ``read``, those that read)."""
    return {"addon": "", "core": True, "title": "Dana",
            "about": "Every connected app has these. Search, today's overview and live activities reach only the "
                     "add-ons it sees; asking Dana runs Dana with this app's own tools, nothing more.",
            "tools": [{"name": t.name, "tool": t.name, "title": t.title, "class": t.cls, "allowable": False}
                      for t in CORE.values()]}


def title_of(name: str) -> str:
    """The title of the connector tool ``name`` (core's or an add-on's), "" for none."""
    if name in CORE:
        return CORE[name].title
    tool = connector_tool(name)
    return tool.connector.title if tool is not None and tool.connector is not None else ""


def core_tools(level: str) -> List[CoreTool]:
    """Core's tools an app at ``level`` sees (at ``read``, only those that read)."""
    return [t for t in CORE.values() if level in catalog.ACTING or t.cls == catalog.READ]
