"""The add-ons' tools on the connector (docs/connector.md, "The tools a connected app sees").

A tool exists for connected apps only when its add-on marked it
(``@addon.tool(connector=Connector(...))``); a connected app sees the marked tools of
the add-ons it may see that its user has (``registry.tools_for``), without those that
change anything at level ``read``. Each has a **class**, from the flags it already has
(:func:`tool_class`), and the MCP annotations of that class (:func:`annotations`).
Nothing here knows connected apps: callers pass the user, the add-ons and the level.
"""

import copy
import inspect
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from core.addons import registry
from core.addons.addon import Addon, Tool, all_tools, get_addon
from core.users import User

READ, CHANGE, OUTSIDE, SEND = "read", "change", "outside", "send_or_destroy"
CLASSES = (READ, CHANGE, OUTSIDE, SEND)
LEVELS = ("read", "act")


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
    return [t for t in registry.tools_for(user) if t.connector is not None and (not wanted or t.addon in wanted)]


def visible(user: User, addons: Sequence[str], level: str) -> List[Tool]:
    """The tools a connected app of ``user`` with ``addons`` and ``level`` sees."""
    if not addons:
        return []
    return [t for t in marked(user, addons) if level == "act" or not changes(t)]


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


def _host(host: str) -> str:
    """A declared host inside a sentence ("The web search …" → "the web search …")."""
    first, _, rest = host.partition(" ")
    return f"{first.lower()} {rest}" if first in ("The", "A", "An") and rest else host


def about(addon: Addon) -> str:
    """What an add-on's tools touch, in one line, from its own manifest: its description, then
    what it declares it reaches outside Dana (``Touches.hosts``, ``acts_outside``)."""
    line = addon.description.strip()
    if line and line[-1] not in ".!?":
        line += "."
    hosts = ", ".join(_host(h) for h in addon.touches.hosts)
    if hosts and addon.touches.acts_outside:
        line += f" Reaches {hosts}, and acts there for you."
    elif hosts:
        line += f" Reaches {hosts}."
    elif addon.touches.acts_outside:
        line += " Acts for you outside Dana."
    return line.strip()


def choices(user: User) -> List[Dict[str, Any]]:
    """What ``user`` may pick for a connected app: each add-on of theirs with marked tools, what
    they touch (:func:`about`), and its tools with their class and whether they may be allowed
    without asking."""
    out: Dict[str, Dict[str, Any]] = {}
    for tool in marked(user):
        assert tool.connector is not None
        addon = get_addon(tool.addon)
        entry = out.setdefault(tool.addon, {"addon": tool.addon, "title": addon.title, "about": about(addon),
                                            "tools": []})
        entry["tools"].append({"name": tool.connector.name, "tool": tool.name, "title": tool.connector.title,
                               "class": tool_class(tool), "allowable": allowable(tool)})
    return list(out.values())


def check(user: User, addons: Iterable[Any], level: str, allowed: Iterable[Any]) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """``addons`` and ``allowed`` as stored (in order, each once), when ``user`` may give them to
    an app at ``level``.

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
