"""The add-ons' tools on the connector (docs/connector.md, "The tools a connected app sees").

A tool exists for connected apps only when its add-on marked it
(``@addon.tool(connector=Connector(...))``); a connected app sees the marked tools of
the add-ons it may see that its user has (``registry.tools_for``), without those that
change anything at level ``read`` (``act`` and ``full`` see them all). Each has a **class**, from the flags it already has
(:func:`tool_class`), and the MCP annotations of that class (:func:`annotations`).
Nothing here knows connected apps: callers pass the user, the add-ons and the level.
"""

import copy
import inspect
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from core.addons import marks, registry
from core.addons.addon import Addon, Tool, all_tools, get_addon
from core.users import User

READ, CHANGE, OUTSIDE, SEND = "read", "change", "outside", "send_or_destroy"
CLASSES = (READ, CHANGE, OUTSIDE, SEND)
# The levels of a connected app: ``read`` (reads only), ``act`` (changes too, under the connector's policy) and
# ``full`` ("Acts like Dana": its calls are judged as a turn the user typed in Dana's own chat; docs/connector.md,
# "Acts like Dana").
READ_LEVEL, ACT, FULL = "read", "act", "full"
LEVELS = (READ_LEVEL, ACT, FULL)
# The levels that may change things.
ACTING = (ACT, FULL)
# Each level in the user's words (the CLI; the pages keep their own copy).
LEVEL_LABELS = {READ_LEVEL: "Reads only", ACT: "Reads and acts", FULL: "Acts like Dana"}


class Invalid(ValueError):
    """A connected app's field that cannot be set: ``field`` and a sentence."""

    def __init__(self, field: str, detail: str) -> None:
        super().__init__(field, detail)
        self.field = field
        self.detail = detail


def tool_class(tool: Tool, args: Optional[Dict[str, Any]] = None) -> str:
    """The tool's class for these arguments (None: the most it can be): ``send_or_destroy``
    when its ``confirm`` rule asks, ``outside`` when it acts outside Dana, ``change`` when it
    writes, else ``read``."""
    if registry.needs_confirmation(tool.name, args):
        return SEND
    if tool.acts_outside:
        return OUTSIDE
    return CHANGE if tool.is_write else READ


def changes(tool: Tool) -> bool:
    """Any call of the tool may change something (it is more than a read)."""
    return tool_class(tool) != READ


def allowable(tool: Tool) -> bool:
    """The user may let a connected app run the tool without asking: it acts outside Dana,
    has no ``confirm`` rule and its connector does not ask for every call."""
    return bool(tool.acts_outside and not tool.confirm and tool.connector is not None
                and tool.connector.ask is not True)


def asks(tool: Tool, user: User, args: Dict[str, Any]) -> bool:
    """The tool's ``Connector(ask=)`` rule matches this call (a failing rule asks)."""
    rule = tool.connector.ask if tool.connector is not None else None
    if rule is None or rule is False:
        return False
    if rule is True:
        return True
    try:
        return bool(rule(user, dict(args)))
    except Exception:
        return True


async def pin(tool: Tool, user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    """The call's arguments with loose targets made exact by the tool's ``Connector(pin=)`` (as they
    are without one): what the card shows, the user approves and the tool runs with.

    Raises:
        ValueError: the arguments name no one target (its sentence says why).
    """
    rule = tool.connector.pin if tool.connector is not None else None
    if rule is None:
        return args
    pinned = rule(user, dict(args))
    if inspect.isawaitable(pinned):
        pinned = await pinned
    if not isinstance(pinned, dict):
        raise ValueError("Dana could not tell exactly what this call is for.")
    return pinned


def model_names() -> Tuple[str, ...]:
    """The connector names of every marked tool that may use Dana's model (``Connector(model=True)``), and core's
    ``ask_dana`` is not one (it has its own limit)."""
    return tuple(sorted(t.connector.name for t in all_tools() if t.connector is not None and t.connector.model))


def can_hold(tool: Tool) -> bool:
    """A call of the tool may be held for the user's OK (some arguments, or every call)."""
    return bool(tool.confirm or tool.acts_outside or (tool.connector is not None
                                                      and tool.connector.ask not in (None, False)))


def frames_result(tool: Tool) -> bool:
    """Over the connector the tool's result is framed as text other people wrote: it is
    ``untrusted_result`` for Dana's agent too, or its connector says ``others_text``."""
    return bool(tool.untrusted_result or (tool.connector is not None and tool.connector.others_text))


def annotations(tool: Tool) -> Dict[str, bool]:
    """The MCP annotations of the tool's class (docs/connector.md, "Classes")."""
    cls = tool_class(tool)
    if cls == READ:
        return {"readOnlyHint": True}
    if cls == CHANGE:
        return {"readOnlyHint": False, "destructiveHint": False}
    if cls == OUTSIDE:
        return {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}
    sends = tool.acts_outside or get_addon(tool.addon).touches.acts_outside
    return {"readOnlyHint": False, "destructiveHint": True, **({"openWorldHint": True} if sends else {})}


def marked(user: User, addons: Iterable[str] = ()) -> List[Tool]:
    """The marked tools ``user`` has, of ``addons`` (every add-on when empty), in order."""
    wanted = set(addons)
    # A tool that changes something and does not say what free text it stores is never offered (core/addons/marks.py).
    return [t for t in registry.tools_for(user) if t.connector is not None and marks.offered(t)
            and (not wanted or t.addon in wanted)]


def visible(user: User, addons: Sequence[str], level: str) -> List[Tool]:
    """The tools a connected app of ``user`` with ``addons`` and ``level`` sees."""
    if not addons:
        return []
    return [t for t in marked(user, addons) if level in ACTING or not changes(t)]


def find(user: User, addons: Sequence[str], level: str, name: str) -> Optional[Tool]:
    """The tool such an app calls ``name`` (its connector name), or None when it does not see one."""
    return next((t for t in visible(user, addons, level) if t.connector is not None and t.connector.name == name), None)


def renames() -> Dict[str, str]:
    """Dana's name → connector name of every marked tool whose two names differ (a Dana name
    that is some tool's connector name already is left as it is)."""
    tools = [t for t in all_tools() if t.connector is not None]
    faces = {t.connector.name for t in tools if t.connector is not None}
    return {t.name: t.connector.name for t in tools
            if t.connector is not None and t.name != t.connector.name and t.name not in faces}


def translate(text: str, names: Dict[str, str]) -> str:
    """``text`` with every whole identifier in ``names`` replaced by its connector name."""
    if not names or not text:
        return text
    pattern = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
                         + r")(?![A-Za-z0-9_])")
    return pattern.sub(lambda m: names[m.group(1)], text)


def describe(tool: Tool) -> Dict[str, Any]:
    """The tool as ``tools/list`` gives it: name, title, description, input schema, annotations.
    Words come from its ``Connector`` (``description``, ``params``), else its docstring, and
    name other marked tools by their connector names."""
    assert tool.connector is not None
    names = renames()
    function = tool.schema.get("function") or {}
    schema = copy.deepcopy(function.get("parameters") or {"type": "object", "properties": {}})
    own = tool.connector.params or {}
    for key, prop in (schema.get("properties") or {}).items():
        if not isinstance(prop, dict):
            continue
        words = own.get(key, prop.get("description"))
        if isinstance(words, str):
            prop["description"] = translate(words, names)
    description = tool.connector.description or function.get("description") or tool.connector.title
    return {"name": tool.connector.name, "title": tool.connector.title,
            "description": translate(description, names), "inputSchema": schema,
            "annotations": annotations(tool)}


def _titles(tools: Sequence[Tool]) -> str:
    """Tools by their titles in a sentence: "add a task, update a task and delete a task"."""
    words = [t.connector.title[:1].lower() + t.connector.title[1:] for t in tools if t.connector is not None]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def how(tools: Sequence[Tool]) -> str:
    """What a connected app may do with ``tools`` (one add-on's marked tools), in words a person reads before
    giving them: "Read only.", else "Reads; add a task and update a task run at once, with Undo; delete a task
    always asks you first." From the tools' classes and ``Connector(ask=)``: a change runs at once with Undo
    (some calls of it may ask), an outside tool asks first unless the user lets the app run it, a send or a
    delete and a tool whose connector asks every time always ask."""
    def always(t: Tool) -> bool:
        return tool_class(t) == SEND or (t.connector is not None and t.connector.ask is True)

    reads = [t for t in tools if tool_class(t) == READ]
    runs = [t for t in tools if tool_class(t) == CHANGE and not always(t)]
    asks_first = [t for t in tools if tool_class(t) == OUTSIDE and not always(t)]
    always_ask = [t for t in tools if always(t)]
    if reads and not (runs or asks_first or always_ask):
        return "Read only."
    parts = ["Reads"] if reads else []
    if runs:
        some = any(t.connector is not None and t.connector.ask not in (None, False) for t in runs)
        parts.append(f"{_titles(runs)} {'runs' if len(runs) == 1 else 'run'} at once, with Undo"
                     + (" (some calls ask you first)" if some else ""))
    if asks_first:
        parts.append(f"{_titles(asks_first)} {'asks' if len(asks_first) == 1 else 'ask'} you first")
    if always_ask:
        parts.append(f"{_titles(always_ask)} always {'asks' if len(always_ask) == 1 else 'ask'} you first")
    line = "; ".join(parts)
    return line[:1].upper() + line[1:] + "."


def gets(tools: Sequence[Tool]) -> str:
    """What ``tools`` (one add-on's marked tools) hand a connected app, from each one's ``Connector(gives=)``
    (its title when it has none), in one sentence: never the add-on's own description, which speaks of what
    Dana does with it."""
    phrases: List[str] = []
    for tool in sorted(tools, key=lambda t: CLASSES.index(tool_class(t))):  # what it reads first
        assert tool.connector is not None
        phrase = (tool.connector.gives or tool.connector.title).strip().rstrip(".")
        if phrase and phrase not in phrases:
            phrases.append(phrase)
    line = "; ".join(phrases)
    return line[:1].upper() + line[1:] + "." if line else ""


# Said of an add-on whose marked tools hand an app what others wrote (messages, mail, notifications): the
# verification net (core/text_guard.py) hides the codes it recognises, not every one.
CODES_READABLE = "Codes and sign-in links sent to you may be readable: Dana hides the ones it recognises, not every one."


def about(addon: Addon, tools: Sequence[Tool]) -> str:
    """What a connected app would get of an add-on, in one line a person reads when choosing: what its marked
    ``tools`` hand the app (:func:`gets`), then what they may do (:func:`how`), then, when they hand it what
    others wrote, that a code sent to the user may be readable (:data:`CODES_READABLE`)."""
    return f"{gets(tools)} {how(tools)}{' ' + CODES_READABLE if _lists_messages(addon) else ''}".strip()


_messages: Dict[str, bool] = {}


def _lists_messages(addon: Addon) -> bool:
    """``addon`` lists messages other people sent the user: its code passes each through ``shown_to_app``, as
    an add-on that lists messages must (docs/writing-an-addon.md, "On the connector")."""
    if addon.name not in _messages:
        import inspect
        from pathlib import Path
        try:
            here = Path(inspect.getfile(addon.tools[0].func)).resolve()
            # The add-on's own folder: the one right under an ``addons`` folder (official or installed).
            folder = next((p for p in here.parents if p.parent.name == "addons"), None)
            _messages[addon.name] = folder is not None and any(
                "shown_to_app(" in f.read_text(encoding="utf-8", errors="ignore")
                for f in folder.rglob("*.py") if "tests" not in f.relative_to(folder).parts)
        except (OSError, TypeError, IndexError):
            _messages[addon.name] = False
    return _messages[addon.name]


def choices(user: User) -> List[Dict[str, Any]]:
    """What ``user`` may pick for a connected app: each add-on of theirs with marked tools, what
    an app would get of it (:func:`about`), and its tools with their class and whether they may be allowed
    without asking."""
    out: Dict[str, Dict[str, Any]] = {}
    by_addon: Dict[str, List[Tool]] = {}
    for tool in marked(user):
        assert tool.connector is not None
        addon = get_addon(tool.addon)
        by_addon.setdefault(tool.addon, []).append(tool)
        entry = out.setdefault(tool.addon, {"addon": tool.addon, "title": addon.title, "about": "", "tools": []})
        entry["tools"].append({"name": tool.connector.name, "tool": tool.name, "title": tool.connector.title,
                               "class": tool_class(tool), "allowable": allowable(tool)})
    for name, entry in out.items():
        entry["about"] = about(get_addon(name), by_addon[name])
    return list(out.values())


def check(user: User, addons: Iterable[Any], level: str, allowed: Iterable[Any]) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """``addons`` and ``allowed`` as stored (in order, each once), when ``user`` may give them to
    an app at ``level``. At ``full`` the list means nothing (only what Dana would ask about asks) and is
    stored empty.

    Raises:
        Invalid: an add-on the user does not have or that has no connector tools, an unknown
            level, a tool in ``allowed`` the app would not see or that may not be allowed
            (``confirm`` tools never are).
    """
    if level not in LEVELS:
        raise Invalid("level", f"level must be one of {', '.join(LEVELS)}")
    offered = [t.addon for t in marked(user)]
    picked = [a for a in addons]
    if any(not isinstance(a, str) for a in picked):
        raise Invalid("addons", "addons must be add-on names")
    unknown = [a for a in picked if a not in offered]
    if unknown:
        raise Invalid("addons", f"{', '.join(unknown)}: not an add-on of yours with tools for connected apps")
    order = list(dict.fromkeys(offered))
    stored = tuple(a for a in order if a in set(picked))
    names = [n for n in allowed]
    if level == FULL:
        return stored, ()
    if any(not isinstance(n, str) for n in names):
        raise Invalid("allowed", "allowed must be tool names")
    seen = {t.connector.name: t for t in visible(user, stored, level) if t.connector is not None}
    for name in names:
        tool = seen.get(name)
        if tool is None:
            raise Invalid("allowed", f"{name}: not a tool this app sees")
        if not allowable(tool):
            raise Invalid("allowed", f"{name}: always asks first (it sends, deletes or must ask every time)")
    return stored, tuple(dict.fromkeys(names))
