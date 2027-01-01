"""Tools listed and executed for a user (docs/access.md, "Addon" → Rules), and
the addons' hooks collected for the core (../docs/addons.md, "The manifest").

A user's tools are the tools of the addons they have connected, minus those
whose ``needs`` are not all connected and those whose availability rule
(``@addon.tool(available=...)``) refuses them, in the fixed addon order and then the
order the tools are defined in (so the tool block stays cacheable). The same
check runs again at execution, whoever asks: a tool the user does not have is
refused exactly like a tool that does not exist.

A chat turn is not sent all of them (:func:`turn_tools`; docs/usage.md, "Where
the tokens go"): it gets the tools of everyone's addons (``Addon(everyone=True)``,
which holds :data:`LOAD_TOOL`), the user's favourite tools (core/tool_usage.py)
and the tools of the addons the conversation loaded with :data:`LOAD_TOOL` or
already called a tool of; :func:`loadable_addons` lists the rest for the
system prompt. Mode ``all`` (core/tool_usage.py) sends every tool.

Hooks (:func:`jobs`, :func:`services`, :func:`handlers`, :func:`event_types`, :func:`channels`,
:func:`hooks`, :func:`hook_for`) come in the fixed addon order. Those asked
for a user come only from the addons the user has *active*
(:func:`active_addons`: connected, enabled on the server, and every addon the
addon ``depends`` on connected too); those asked without a user (``None``:
the server's own view, e.g. its self-checks) from every addon enabled on the
server. Composers look hooks up only through :func:`hooks`,
:func:`hook_for` and :func:`addon_hook` (an addon's own one, for live
activities); providers (``@addon.provide``) through :func:`providers`,
:func:`provider` and :func:`answer`, ranked: several addons may provide one
key. The scheduler checks jobs and services itself.
"""

import asyncio
import contextlib
import contextvars
import inspect
import logging
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Iterable, Iterator, List, Mapping, Optional, Tuple

from core import action_log, events, text_guard, tool_usage
from core.users import User
from core.addons import marks, state, store
from core.addons.addon import Addon, Tool, all_tools, find_tool, get_addon, all_addons, version
from core.addons.hooks import Channel, EventType, Handler, Hook, Job, Service, SessionOwner
from core.addons.schema import flatten_for_realtime

logger = logging.getLogger(__name__)

# The meta-tool (the essentials addon's) whose call adds the named addons' tools to the
# rest of the conversation (:func:`turn_tools`, :func:`load_addons`).
LOAD_TOOL = "use_tools"


class ToolNotAvailable(ValueError):
    """The tool does not exist, or the user does not have it. The message is
    the same either way (``Tool 'x' is not registered.``), so a refusal never
    reveals whether someone else has the tool."""

    def __init__(self, name: str) -> None:
        super().__init__(f"Tool '{name}' is not registered.")
        self.name = name


# The connected app the work in this context is done for (None: Dana's own work): a direct call of
# the app, a run in its session (``ask_dana``), a watch it made (core/connector/scope.py). Such work
# uses at most the tools the app sees and sees only the add-ons it may see (:func:`may_see`), so
# Dana's agent there can never do more than the app could by calling them itself.
@dataclass(frozen=True)
class ForApp:
    """Work done for a connected app of user ``user_id``: the app's id, the add-ons it may see and the
    tools it may use. ``as_user``: the app acts like Dana (docs/connector.md, "Acts like Dana"): what its work
    writes is the user's own words, judged as Dana's own chat would judge it (core/authorship.py)."""
    user_id: str
    app_id: str
    addons: FrozenSet[str]
    tools: FrozenSet[str]
    as_user: bool = False


_for: "contextvars.ContextVar[Optional[ForApp]]" = contextvars.ContextVar("registry_for_app", default=None)


@contextlib.contextmanager
def for_app(user_id: str, app_id: str, addons: Iterable[str], tools: Iterable[str], *,
            as_user: bool = False) -> Iterator[None]:
    """Inside, the work is done for user ``user_id``'s connected app ``app_id``: the user's tools are at most ``tools``
    (listing: :func:`tools_for` and everything built on it: a turn's tools, :data:`LOAD_TOOL`, the
    prompt's add-on list; :func:`has_tool`, :func:`execute`, the prompt's sections and parts) and
    :func:`may_see` answers only for ``addons``. Tasks started inside keep it (a run's task copies
    the context)."""
    token = _for.set(ForApp(str(user_id), str(app_id), frozenset(addons), frozenset(tools), bool(as_user)))
    try:
        yield
    finally:
        _for.reset(token)


@contextlib.contextmanager
def own_work() -> Iterator[None]:
    """Inside, the work is Dana's own again (no :func:`for_app`): an event's handlers, which serve
    the user whoever emitted the event."""
    token = _for.set(None)
    try:
        yield
    finally:
        _for.reset(token)


def acting_for() -> Optional[ForApp]:
    """The connected app the current work is done for (:func:`for_app`), or None."""
    return _for.get()


@dataclass(frozen=True)
class RunningTool:
    """A marked tool a connected app called (directly, or a held call once approved): its name and whether it is
    marked as using Dana's model (``Connector(model=True)``)."""
    name: str
    model: bool


_running: "contextvars.ContextVar[Optional[RunningTool]]" = contextvars.ContextVar("registry_running_tool", default=None)


@contextlib.contextmanager
def running(tool: Tool) -> Iterator[None]:
    """Inside, a connected app's call of ``tool`` runs: a model call there is refused unless the tool is marked
    ``Connector(model=True)`` (core/budget.py ``for_app_check``). Tasks started inside keep it."""
    token = _running.set(RunningTool(tool.name, bool(tool.connector is not None and tool.connector.model)))
    try:
        yield
    finally:
        _running.reset(token)


def running_tool() -> Optional[RunningTool]:
    """The marked tool a connected app's call runs now (:func:`running`), or None."""
    return _running.get()


def shown_to_app(message: str, sender: Optional[str] = None) -> str:
    """One message someone else wrote (``sender``: its SMS sender, when the add-on knows it) as the current work
    may show it: as it is for Dana's own work; for a connected app's (:func:`for_app`), a verification or
    login message replaced by one line saying it was hidden, and card numbers cut to their last four
    (``core.text_guard``). An add-on that lists messages calls it per message, where it knows where one ends
    and who sent it; :func:`execute` guards the whole result again."""
    if acting_for() is None:
        return message
    return text_guard.message_for_app(message, sender)


def may_see(addon: str) -> bool:
    """May the current work see add-on ``addon``'s data? Always yes for Dana's own work; for work
    done for a connected app (:func:`for_app`), only the add-ons that app may see. A tool that joins
    another add-on's data asks this before showing or writing it."""
    found = _for.get()
    return found is None or addon in found.addons


def _limit() -> Optional[FrozenSet[str]]:
    found = _for.get()
    return None if found is None else found.tools


def _in_scope(tools: Tuple[Tool, ...]) -> Tuple[Tool, ...]:
    limit = _limit()
    return tools if limit is None else tuple(t for t in tools if t.name in limit)


def _scoped_addons() -> Optional[FrozenSet[str]]:
    """The add-ons with a tool the current work may use (None: no limit)."""
    limit = _limit()
    if limit is None:
        return None
    return frozenset(t.addon for t in all_tools() if t.name in limit)


_ListKey = Tuple[int, FrozenSet[str], FrozenSet[str]]
_lists: Dict[_ListKey, Tuple[Tuple[Tool, ...], List[Dict[str, Any]], List[Dict[str, Any]]]] = {}


def _passes(tool: Tool, user: User) -> bool:
    """The tool's own availability rule (if any) allows ``user`` now."""
    if tool.available is None:
        return True
    try:
        return bool(tool.available(user))
    except Exception:
        logger.warning(f"availability rule of {tool.name} failed; not offering it", exc_info=True)
        return False


_ruled: Tuple[int, Tuple[Tool, ...]] = (-1, ())


def _ruled_tools() -> Tuple[Tool, ...]:
    """Tools that have an availability rule (recomputed when tools change)."""
    global _ruled
    if _ruled[0] != version():
        _ruled = (version(), tuple(t for t in all_tools() if t.available is not None))
    return _ruled[1]


def _available(user: User) -> Tuple[Tuple[Tool, ...], List[Dict[str, Any]], List[Dict[str, Any]]]:
    connected = frozenset(store.connected_addons(user))
    # Tools with an availability rule that refuses this user now (part of the cache key).
    refused = frozenset(t.name for t in _ruled_tools() if not _passes(t, user))
    key = (version(), connected, refused)
    hit = _lists.get(key)
    if hit is None:
        if len(_lists) > 64:
            _lists.clear()
        offered = tuple(t for k in all_addons() if k.name in connected for t in k.tools
                        if set(t.needs) <= connected and t.name not in refused)
        schemas = [t.schema for t in offered]
        # Realtime voice gets every tool at the start of a call: nothing to load.
        realtime = [flatten_for_realtime(t.schema) for t in offered
                    if t.in_voice and t.name != LOAD_TOOL]
        hit = _lists[key] = (offered, schemas, realtime)
    return hit


def tools_for(user: User) -> Tuple[Tool, ...]:
    """The tools ``user`` has, in order (within :func:`for_app`'s tools)."""
    return _in_scope(_available(user)[0])


def tool_schemas(user: User) -> List[Dict[str, Any]]:
    """``user``'s tool list for chat models (do not modify the result)."""
    if _limit() is not None:
        return [t.schema for t in tools_for(user)]
    return _available(user)[1]


def realtime_tool_schemas(user: User) -> List[Dict[str, Any]]:
    """``user``'s tool list in the flat shape of the OpenAI Realtime API,
    without the tools of addons kept out of realtime voice
    (``Addon(realtime=False)``; do not modify the result)."""
    limit = _limit()
    found = _available(user)[2]
    return found if limit is None else [s for s in found if s.get("name") in limit]


def _always_on(user: User, offered: Tuple[Tool, ...]) -> List[Tool]:
    """The tools every chat turn of ``user`` gets: everyone's addons' and the favourites."""
    favourites = set(tool_usage.favourites(user))
    return [t for t in offered if get_addon(t.addon).everyone or t.name in favourites]


def turn_tools(user: User, loaded: Iterable[str] = ()) -> Tuple[List[Dict[str, Any]], int]:
    """The tool list of one chat call for ``user`` and how many of its first
    schemas are the stable part (the prompt-cache prefix): the always-on tools
    (everyone's addons, :data:`LOAD_TOOL`, the favourites) in the usual order,
    then the other tools of the ``loaded`` addons. :data:`LOAD_TOOL` is left
    out when every tool is always on; mode ``all`` sends every tool but it."""
    offered = tools_for(user)
    if tool_usage.send_all():
        everything = [t.schema for t in offered if t.name != LOAD_TOOL]
        return everything, len(everything)
    base = _always_on(user, offered)
    names = {t.name for t in base}
    wanted = set(loaded)
    extra = [t for t in offered if t.addon in wanted and t.name not in names]
    if all(t.name in names for t in offered):
        base = [t for t in base if t.name != LOAD_TOOL]
    return [t.schema for t in base] + [t.schema for t in extra], len(base)


def loadable_addons(user: User) -> List[Tuple[Addon, List[str]]]:
    """``user``'s addons whose tools a chat turn does not always get, in order,
    each with the names of all its tools they have ([] in mode ``all``)."""
    if tool_usage.send_all():
        return []
    offered = tools_for(user)
    on = {t.name for t in _always_on(user, offered)}
    found: Dict[str, List[str]] = {}
    for t in offered:
        found.setdefault(t.addon, []).append(t.name)
    return [(get_addon(name), tools) for name, tools in found.items() if any(n not in on for n in tools)]


def resolve_addons(user: User, names: Iterable[Any]) -> Tuple[List[str], List[str]]:
    """(the addons of ``user`` that ``names`` mean, the names that mean none):
    an addon's name or title (any case), or one of its tools' names."""
    offered = tools_for(user)
    by_tool = {t.name: t.addon for t in offered}
    mine = {t.addon for t in offered}
    titles = {get_addon(a).title.casefold(): a for a in mine}
    found: List[str] = []
    unknown: List[str] = []
    for raw in names:
        key = str(raw or "").strip()
        addon = key if key in mine else by_tool.get(key) or titles.get(key.casefold()) or (
            key.casefold() if key.casefold() in mine else None)
        if addon is None:
            unknown.append(key)
        elif addon not in found:
            found.append(addon)
    return found, unknown


def loaded_by(user: User, calls: Iterable[Tuple[str, Mapping[str, Any]]]) -> List[str]:
    """The addons a conversation's tool ``calls`` (name, args) loaded for ``user``:
    those named in :data:`LOAD_TOOL` calls and those of any called tool a turn
    does not always get."""
    on = {t.name for t in _always_on(user, tools_for(user))}
    names: List[Any] = []
    for name, args in calls:
        if name == LOAD_TOOL:
            asked = args.get("addons") if isinstance(args, Mapping) else None
            names.extend(asked if isinstance(asked, list) else [asked] if isinstance(asked, str) else [])
        elif name not in on:
            names.append(name)
    return resolve_addons(user, names)[0] if names else []


def load_addons(user: User, names: Iterable[Any]) -> str:
    """What :data:`LOAD_TOOL` answers: the tools now loaded for each addon
    ``names`` means and what it could not find."""
    found, unknown = resolve_addons(user, names)
    offered = tools_for(user)
    lines = [f"Loaded {a}: {', '.join(t.name for t in offered if t.addon == a)}. Call them now; "
             "they stay loaded while you use them." for a in found]
    if unknown:
        choices = ", ".join(a.name for a, _ in loadable_addons(user)) or "none"
        lines.append(f"No add-on called {', '.join(repr(u) for u in unknown)} (yours to load: {choices}).")
    return "\n".join(lines) or "Name at least one add-on."


def count_call(user: Optional[User], name: str) -> None:
    """Count one call of tool ``name`` that ``user``'s model made (core/tool_usage.py),
    when they have the tool (a made-up name never becomes a favourite)."""
    if has_tool(user, name):
        tool_usage.record(user, name)


def has_tool(user: Optional[User], name: str) -> bool:
    """``user`` has tool ``name`` now: it exists, every addon it needs is
    connected for them and its availability rule (if any) allows them
    (False without a user)."""
    tool = find_tool(name)
    limit = _limit()
    if user is None or tool is None or (limit is not None and name not in limit):
        return False
    connected = store.connected_addons(user)
    return all(k in connected for k in tool.addons) and _passes(tool, user)


def in_realtime(user: Optional[User], name: str) -> bool:
    """``user`` has tool ``name`` and it is offered in realtime voice (its addon is, and the tool is not chat only)."""
    tool = find_tool(name)
    return tool is not None and tool.in_voice and has_tool(user, name)


async def execute(user: Optional[User], name: str, arguments: Mapping[str, Any]) -> Any:
    """Run tool ``name`` for ``user`` with ``arguments``: the user must have
    the tool's addon and every addon it needs connected; the function gets the
    user's connection as ``conn``.

    When the addon says the connection is blocked (``Addon(blocked=)``)
    the result is ``"Error: <reason>"`` and the function is not called. A
    write tool, or one that may run without asking (``standing``), run outside a chat turn is logged
    (:func:`core.action_log.logged`). Inside a connected app's
    work (:func:`for_app`) the result is what an app may read (``core.text_guard.value_for_app``: card
    numbers cut to their last four; in others' text, verification and login messages hidden).

    Raises:
        RuntimeError: no user (a tool never runs without one).
        ToolNotAvailable: the user does not have the tool (or it does not
            exist); the message is the same either way.
    """
    if user is None:
        raise RuntimeError(f"Tool '{name}' was asked for outside any user's work; tools run only for a user.")
    tool = find_tool(name)
    if tool is None or not has_tool(user, name):
        if tool is not None:
            why = "not available to them now" if not _passes(tool, user) else f"needs {', '.join(tool.addons)}"
            logger.warning(f"Refused tool {name} for user {user.id}: {why}")
        raise ToolNotAvailable(name)
    conn = store.require(user, tool.addon)
    addon = get_addon(tool.addon)
    reason = addon.blocked(conn) if addon.blocked is not None else None
    if reason:
        logger.info(f"Tool {name} not run for user {user.id}: the {tool.addon} connection is blocked")
        return f"Error: {reason}"
    async def call() -> Any:
        if inspect.iscoroutinefunction(tool.func):
            return await tool.func(conn, **arguments)
        return tool.func(conn, **arguments)

    with marks.watching() as read:  # whose marked rows it reads (finding A5): its result and writes are theirs
        if tool.is_write or tool.standing:  # outside a chat turn it goes into "What Dana did" (core/action_log.py)
            value = await action_log.logged(user, name, arguments, call)
        else:
            value = await call()
    value = marks.frame_read(read, value, f"what the {name} tool returned")
    found = acting_for()
    if marks.writes(tool) and (found is None or found.as_user):
        # What a turn that read an app's or others' words writes goes into the net as theirs (core/connector/written.py);
        # an app that acts like Dana writes as the user does, so its run's writes are judged as Dana's own chat's.
        from core.connector import written
        written.remember_turn(user.id, arguments)
    # A connected app's words the add-on's result holds unframed are framed whole (core/addons/marks.py).
    value = marks.frame_unmarked(tool.addon, user, value, f"what the {name} tool returned")
    if acting_for() is not None:  # a connected app never reads login codes or whole card numbers
        others = tool.untrusted_result or (tool.connector is not None and tool.connector.others_text)
        value = text_guard.value_for_app(value, others)
    return value


async def pin(user: Optional[User], name: str, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    """The arguments of a call that is about to ask, its loose target made exact (``@addon.tool(pin=)``; as they are
    without one): what the card shows and the approved call runs with.

    Raises:
        ValueError: they name no one target, or it could not be looked up (the sentence says why).
    """
    tool, args = find_tool(name), dict(arguments)
    if tool is None or tool.pin is None or user is None:
        return args
    blocked = get_addon(tool.addon).blocked
    reason = blocked(store.require(user, tool.addon)) if blocked is not None else None
    if reason:
        raise ValueError(reason)
    try:
        pinned = tool.pin(user, args)
        return dict(await pinned if inspect.isawaitable(pinned) else pinned)
    except ValueError:
        raise
    except Exception as e:
        logger.warning(f"The pin of {name} failed", exc_info=True)
        raise ValueError("Dana could not tell exactly what this call is for. Nothing was done.") from e


def prompt_section(user: Optional[User], name: str) -> str:
    """Addon ``name``'s section of the agent's system prompt for ``user``
    (``Addon(prompt_section=)``): "" without a user, when the addon is
    unknown, has no section or is not connected for them, and when the
    section fails (logged). The agent takes every addon's at once through
    :func:`prompt_sections`."""
    if user is None:
        return ""
    try:
        addon = get_addon(name)
    except KeyError:
        return ""
    if addon.prompt_section is None or not store.is_connected(user, name):
        return ""
    try:
        with marks.watching() as read:
            text = addon.prompt_section(user)
        text = marks.frame_read(read, text, f"the {addon.title} add-on's section") if isinstance(text, str) else text
    except Exception:
        logger.exception(f"prompt section of {name} failed for user {user.id}; continuing without it")
        return ""
    # A connected app's words the add-on put in unframed are framed whole (core/addons/marks.py).
    return marks.frame_unmarked(name, user, text, f"the {addon.title} add-on's section") if isinstance(text, str) else ""


def prompt_sections(user: Optional[User]) -> List[str]:
    """Every section of the agent's system prompt for ``user``: the
    ``prompt_section`` of each addon active for them (official or installed),
    in the fixed addon order so the prompt's prefix stays the same from turn to
    turn (cacheable); each stripped, empty ones and failing ones (logged) left
    out. Empty without a user."""
    if user is None:
        return []
    out = []
    scoped = _scoped_addons()
    for name in active_addons(user):
        if scoped is not None and name not in scoped:
            continue
        text = prompt_section(user, name).strip()
        if text:
            out.append(text)
    return out


def prompt_parts(user: Optional[User], slot: str) -> List[str]:
    """The texts of every addon's :class:`~core.addons.addon.PromptPart`
    for ``slot`` that applies to ``user`` (their addon and every addon it needs
    connected), ordered by rank, then the fixed addon order (empty without a user)."""
    if user is None:
        return []
    connected = set(store.connected_addons(user))
    scoped = _scoped_addons()
    if scoped is not None:
        connected &= scoped
    found = [(part.rank, i, part.text) for i, k in enumerate(all_addons()) if k.name in connected
             for part in k.prompt_parts if part.slot == slot and set(part.needs) <= connected]
    return [text for _, _, text in sorted(found, key=lambda f: (f[0], f[1]))]


def is_write_tool(name: str) -> bool:
    """The tool changes something (``is_write`` / ``confirm``)."""
    tool = find_tool(name)
    return bool(tool and tool.is_write)


def acts_outside(name: str) -> bool:
    """The tool acts outside Dana with no undo (``acts_outside`` flag)."""
    tool = find_tool(name)
    return bool(tool and tool.acts_outside)


def returns_untrusted(name: Optional[str]) -> bool:
    """The tool's result carries text written by other people (``untrusted_result`` flag)."""
    tool = find_tool(name or "")
    return bool(tool and tool.untrusted_result)


def _own_session_tool(tool: Tool) -> bool:
    """The current run is in a session ``tool``'s addon owns and trusts its own tools in
    (``SessionOwner.trusts_own_tools``: a job's ``update_job`` in the job's own chat)."""
    from core.runs import current_run
    run = current_run()
    if run is None:
        return False
    owner = session_owner(run.user, run.session_id)
    return owner is not None and owner[0] == tool.addon and bool(getattr(owner[1], "trusts_own_tools", False))


def needs_confirmation(name: str, arguments: Optional[Dict[str, Any]] = None, *, untrusted: bool = False,
                       wary: bool = False, own_chat: bool = False) -> bool:
    """Whether this call must wait for the user's Approve (sends to another
    person or destroys something). ``arguments`` = None answers "can this
    tool ever ask" (used when no arguments are at hand).

    ``untrusted``: the turn carries content the user did not write (the phone
    screen they shared, an email a tool read). Then every ``acts_outside`` tool asks too, so text on
    a web page or in a chat can never open the gate on its own (except an addon's own tool in a
    session it owns and trusts its tools in, ``SessionOwner.trusts_own_tools``, which skips the ``wary`` and
    unmarked-write rules too). It is per
    call, never global: the agent loop passes its run's flag.

    ``wary``: the turn carries others' words read in an earlier turn (core/trust.py). Then a tool's ``wary``
    calls ask (a lock, the alarm, starting a job); they ask in an ``untrusted`` turn too.

    ``own_chat``: the call is Dana's own agent's for the user, and no connected app's words were read (only others'
    words, a shared screen or a web search): then the calls its tool declares ``calm`` run at once in an
    ``untrusted`` turn too (a light, a title on the user's own TV). Never for a connected app, nor when an app's
    words were read.

    In either, a write that would keep free text where no mark follows it (``core.addons.marks.unmarked_texts``:
    a store neither a UserTable nor its add-on marks, or a write tool that does not say where its text goes) asks
    too, unless the text is the user's own typed words of this turn: what such a turn writes stays the app's or
    others' words, and a later conversation reading it back is not trusted by mistake."""
    tool = find_tool(name)
    if tool is None:
        return False
    own = _own_session_tool(tool)
    if (untrusted or wary) and tool.wary and not own and _rule(name, tool.wary, arguments):
        return True
    if untrusted and tool.acts_outside and not own and not (own_chat and _calm(name, tool.calm, arguments)):
        return True
    if (untrusted or wary) and not own and marks.unmarked_texts(tool, arguments):
        return True
    rule = tool.confirm
    if callable(rule):
        if arguments is None:
            return True
        try:
            return bool(rule(arguments or {}))
        except Exception:
            logger.warning(f"confirm rule of {name} failed; asking to be safe", exc_info=True)
            return True
    return bool(rule)


def wary_call(name: str, arguments: Optional[Dict[str, Any]] = None) -> bool:
    """The call is one of its tool's ``wary`` calls (a lock, the alarm, starting a job), whatever the turn read."""
    tool = find_tool(name)
    return tool is not None and bool(tool.wary) and _rule(name, tool.wary, arguments)


def may_stand(user: User, name: str, arguments: Dict[str, Any]) -> bool:
    """Whether ``user`` may let their own watch make exactly this call without asking (core/standing.py): the
    tool is theirs, allows it by its own declaration (``@addon.tool(standing=)``, default never), and the call is
    none that always asks (``confirm``). False in work for a connected app, and whenever a rule fails."""
    tool = find_tool(name)
    if tool is None or not tool.standing or acting_for() is not None or not has_tool(user, name):
        return False
    if needs_confirmation(name, arguments):
        return False
    try:
        return bool(tool.standing(user, dict(arguments)) if callable(tool.standing) else tool.standing)
    except Exception:
        logger.warning(f"The standing rule of {name} failed; asking to be safe", exc_info=True)
        return False


def _calm(name: str, rule: Any, arguments: Optional[Dict[str, Any]]) -> bool:
    """The call is one its tool says runs at once even in a turn that carries others' words (``calm``). Never
    without arguments (can it ever ask) and never when the rule fails."""
    if not rule or arguments is None:
        return False
    if not callable(rule):
        return bool(rule)
    try:
        return bool(rule(arguments or {}))
    except Exception:
        logger.warning(f"The calm rule of {name} failed; asking to be safe", exc_info=True)
        return False


def _rule(name: str, rule: Any, arguments: Optional[Dict[str, Any]]) -> bool:
    """A ``confirm`` / ``wary`` rule on these arguments (None: can it ever; a failing rule asks)."""
    if not callable(rule):
        return bool(rule)
    if arguments is None:
        return True
    try:
        return bool(rule(arguments or {}))
    except Exception:
        logger.warning(f"A rule of {name} failed; asking to be safe", exc_info=True)
        return True


# --- Hooks ------------------------------------------------------------------------------

def jobs() -> List[Job]:
    """Every ``@addon.job`` of every addon."""
    return [j for a in all_addons() for j in a.jobs]


def job(key: str) -> Job:
    """The job ``<addon>.<name>`` (tests run one pass with ``scheduler.run_once``).

    Raises:
        KeyError: no such job.
    """
    found = next((j for j in jobs() if j.key == key), None)
    if found is None:
        raise KeyError(key)
    return found


def services() -> List[Service]:
    """Every ``@addon.service`` of every addon."""
    return [s for a in all_addons() for s in a.services]


def active_addons(user: User) -> Tuple[str, ...]:
    """The addons ``user`` has that are active for them: connected (or
    ``everyone``), enabled on the server, and with every addon they
    ``depends`` on connected too; in the fixed addon order."""
    connected = store.connected_addons(user)
    have = set(connected)
    return tuple(n for n in connected if set(get_addon(n).depends) <= have)


def handlers(event: str, user: User) -> List[Handler]:
    """The ``@addon.on(event)`` handlers of the addons active for ``user``."""
    active = set(active_addons(user))
    return [h for a in all_addons() if a.name in active for h in a.handlers if h.event == event]


def event_types(user: User) -> List[EventType]:
    """The event catalog for ``user``: core's events (``core.events.CORE_EVENTS``)
    and those declared (``Addon(events=)``) by the addons active for them; in work
    done for a connected app (:func:`for_app`), only those it may see (:func:`may_see_event`)."""
    active = set(active_addons(user))
    found = [*events.CORE_EVENTS, *(e for a in all_addons() if a.name in active for e in a.events)]
    return [e for e in found if may_see_event(e.name)]


# Core's events work for a connected app may see, and the add-on whose data each carries ("": none):
# a place's arrival names the tasks add-on's zones; the held-call events, other apps' calls, never.
_APP_CORE_EVENTS = {"core.signal.car": "", "core.signal.train": "", "core.user.woke": "", "core.signal.location": "tasks"}


def may_see_event(name: str) -> bool:
    """May the current work see events of type ``name``? Always for Dana's own work; for work done for a
    connected app (:func:`for_app`), an add-on's event (``<addon>.…``) when it may see that add-on
    (:func:`may_see`), and of core's only the car, the train, the wake-up and (with tasks) the places."""
    if _for.get() is None:
        return True
    owner = str(name or "").split(".", 1)[0]
    if owner == "core":
        needs = _APP_CORE_EVENTS.get(str(name))
        return needs is not None and (not needs or may_see(needs))
    return bool(owner) and may_see(owner)


def channels(user: User) -> List[Channel]:
    """The ``@addon.channel`` channels of the addons active for ``user``."""
    active = set(active_addons(user))
    return [c for a in all_addons() if a.name in active for c in a.channels]


def _scope(user: Optional[User]) -> List[Addon]:
    """The addons whose hooks ``user`` gets (None: every addon enabled on the server)."""
    if user is None:
        off = state.disabled()
        return [a for a in all_addons() if a.name not in off]
    active = set(active_addons(user))
    return [a for a in all_addons() if a.name in active]


def hooks(kind: str, user: Optional[User]) -> List[Hook]:
    """Every composer hook of ``kind`` (``now_cards``, ``briefing``…) of the
    addons active for ``user``, in addon order; ``user`` None: of every addon
    enabled on the server."""
    return [h for a in _scope(user) for h in a.hooks if h.kind == kind]


def hook_for(kind: str, key: str, user: Optional[User]) -> Optional[Hook]:
    """The hook of ``kind`` declared for ``key`` (a card prefix, a section or
    check key, an item type, a context kind) when it is ``user``'s (``user``
    None: of any addon enabled on the server); None when no enabled addon
    declares it.

    Raises:
        NotConnected: an enabled addon declares it, but it is not active for ``user``.
    """
    off = state.disabled()
    owner = next((h for a in all_addons() if a.name not in off for h in a.hooks if h.kind == kind and h.key == key),
                 None)
    if owner is None or user is None:
        return owner
    if owner.addon not in active_addons(user):
        raise store.NotConnected(user, owner.addon)
    return owner


def addon_hook(kind: str, addon: str, user: User) -> Optional[Hook]:
    """The hook of ``kind`` that addon ``addon`` declares once (``live_refresh``,
    ``live_action``: core/live.py) when the addon is active for ``user``; None
    when it is not, or declares none."""
    return next((h for h in hooks(kind, user) if h.addon == addon), None)


def addon_hook_keyed(kind: str, addon: str, key: str, user: User) -> Optional[Hook]:
    """Addon ``addon``'s hook of ``kind`` for ``key`` (its ``screen`` /
    ``screen_action`` of that name: core/screens.py) when the addon is active
    for ``user``; None when it is not, or declares none."""
    return next((h for h in hooks(kind, user) if h.addon == addon and h.key == key), None)


def session_owner(user: Optional[User], session_id: Optional[str]) -> Optional[Tuple[str, SessionOwner]]:
    """(addon name, its :class:`~core.addons.hooks.SessionOwner`) of the addon that owns
    ``user``'s session ``session_id`` (``@addon.sessions(prefix)``: the id starts with its
    prefix and the addon is active for them); None for an ordinary session. Never raises."""
    if user is None or not session_id:
        return None
    try:
        for hook in hooks("sessions", user):
            if str(session_id).startswith(hook.key):
                return hook.addon, hook.func
    except Exception:
        logger.warning(f"Could not look up the owner of session {session_id}", exc_info=True)
    return None


def providers(key: str, user: Optional[User]) -> List[Hook]:
    """Every ``@addon.provide(key)`` hook of the addons active for ``user``
    (``user`` None: of every addon enabled on the server), ranked: lower
    ``rank`` first, ties in the fixed addon order. In work done for a connected app
    (:func:`for_app`) only the providers of the add-ons it may see (:func:`may_see`)."""
    found = [h for h in hooks("provide", user) if h.key == key and may_see(h.addon)]
    return sorted(found, key=lambda h: h.option("rank", 50))


def provider(key: str, user: Optional[User]) -> Optional[Hook]:
    """The highest-ranked ``@addon.provide(key)`` hook active for ``user``
    (None when there is none). A key several addons answer is read with
    :func:`answer`, which falls back to the next one."""
    ranked = providers(key, user)
    return ranked[0] if ranked else None


def source_of(hook: Hook) -> str:
    """The source a provider hook answers as (its ``source=``, else its addon's name)."""
    return str(hook.option("source", "") or hook.addon)


async def answer(key: str, user: User, *args: Any, **kwargs: Any) -> Tuple[Optional[Hook], Any]:
    """Ask ``user``'s providers of ``key`` in rank order and return the first
    that answers (anything but None) with its answer; (None, None) when none
    does. A sync provider runs in a worker thread; one that raises is logged
    and the next is asked."""
    for hook in providers(key, user):
        try:
            if inspect.iscoroutinefunction(hook.func):
                value = await hook.func(user, *args, **kwargs)
            else:
                value = await asyncio.to_thread(hook.func, user, *args, **kwargs)
        except Exception:
            logger.warning(f"provider {key} of {hook.addon} failed for user {user.id}; asking the next",
                           exc_info=True)
            continue
        if value is not None:
            return hook, value
    return None, None
