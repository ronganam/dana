"""Add-on screens: a page an addon describes once, as data, and every client
draws natively in Dana's own look (docs/screens.md).

An addon declares a screen and returns what is on it for a user::

    from core import screens

    @addon.screen("plants", title="Plants", icon="sprout")
    def plants(user, ctx: screens.ScreenContext) -> screens.Screen:
        return screens.Screen("Plants", sections=[screens.Section("Need water", rows=[
            screens.Row("Basil", "Every 2 days", icon="sprout",
                        action=screens.Action("Watered", action="water", args={"id": 3}))])])

    @addon.screen_action("water")
    async def water(user, args) -> screens.Done:
        ...
        return screens.Done("Watered", undo=undo_id)

No code of the addon runs on a client: a screen is a header, sections of rows
(leading icon or initials, title, one supporting line, ONE trailing thing: a
value, a state word or one button), a paragraph, a small form, one primary
button. An action calls the addon's ``@addon.screen_action``, runs one of its
own tools (Dana's confirmation rules apply: a ``confirm`` tool asks first),
opens another of its screens or goes to another place in Dana. Dana validates everything (:class:`ScreenError`)
before it leaves the server; :data:`VERSION` is the wire schema's version.

``core/screens_api.py`` serves them (``GET /api/screens``, the screen, its
actions); the phone (``ui/screens/addons/``) and the web
(``static/addon-screen.js``) draw them. Nothing here imports an addon.
"""

import asyncio
import datetime
import inspect
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

from core import approval_text, clock, users, webpush
from core.addons import registry
from core.addons.addon import find_tool, get_addon
from core.addons.hooks import Hook
from core.users import User

logger = logging.getLogger(__name__)

# The wire schema's version: a client that knows an older one still draws what it knows.
VERSION = 4
TONES = ("neutral", "good", "warn", "bad", "muted")
INPUT_TYPES = ("text", "multiline", "number", "choice", "toggle", "date", "time")
SCREEN_ID = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
ACTION_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
PARAM_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_TITLE, MAX_TEXT, MAX_LABEL, MAX_VALUE, MAX_PARAGRAPH = 80, 200, 40, 24, 1000
MAX_SECTIONS, MAX_ROWS, MAX_MENU, MAX_INPUTS, MAX_OPTIONS, MAX_PARAMS = 20, 200, 4, 12, 400, 12
# A ``multiline`` input's text, and any text an action is sent (characters).
MAX_LONG_TEXT = 4000
MAX_ARGS_BYTES = 4096
# What an action may be sent: its own args plus a form of long texts (UTF-8 takes up to 4 bytes a character).
MAX_ACT_BYTES = MAX_ARGS_BYTES + MAX_INPUTS * MAX_LONG_TEXT * 4
MAX_INITIALS = 3
# A refresh below this many seconds is refused (0: none).
MIN_REFRESH = 15
HOOK_TIMEOUT = 20.0


class ScreenError(ValueError):
    """A screen Dana refuses to send (the message says what is wrong): the addon's bug."""


class Refused(Exception):
    """An action that cannot be done: ``message`` is shown to the person, ``status`` is the HTTP answer."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Open:
    """Opens another screen of the same addon (``screen``, one it declares) with
    ``params`` (text values; its function reads them in ``ctx.params``)."""
    screen: str
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Action:
    """A button. Exactly one of: ``action`` (the addon's ``@addon.screen_action``
    of that name, called with ``args``), ``tool`` (one of the addon's own tools,
    run as the person with ``args``; a tool that needs the person's OK asks with
    its approval card's words), ``open`` (another of its screens) or ``link``
    (version 4: another place in Dana by its path, "/money"; never on a form). ``confirm``:
    a question asked before it runs ("Stop watching the 17:59?");
    ``destructive``: drawn as a warning. On a form, the inputs' values join
    ``args`` (or ``open``'s params)."""
    label: str
    action: str = ""
    tool: str = ""
    open: Optional[Open] = None
    args: Mapping[str, Any] = field(default_factory=dict)
    confirm: str = ""
    destructive: bool = False
    link: str = ""


@dataclass(frozen=True)
class Row:
    """A row: a leading ``icon`` (one of :data:`core.live.ICONS`) or ``initials``
    (an avatar in a hue of the name), the ``title`` (one line) and one supporting
    line (``text``), and at most ONE trailing thing: a short ``value`` ("17:59"),
    a ``state`` word coloured by ``tone`` ("On time", "Late"), or one button
    (``action``). ``open``: tapping the row opens another screen; ``menu``: up
    to four more actions behind ⋯."""
    title: str
    text: str = ""
    icon: str = ""
    initials: str = ""
    value: str = ""
    state: str = ""
    tone: str = "neutral"
    action: Optional[Action] = None
    open: Optional[Open] = None
    menu: Sequence[Action] = ()


@dataclass(frozen=True)
class Option:
    """A choice of a ``choice`` input: the ``value`` sent, the ``label`` shown,
    a ``hint`` under it in the picker (another name, a place; searched too)."""
    value: str
    label: str = ""
    hint: str = ""


@dataclass(frozen=True)
class Input:
    """A form field: ``type`` one of :data:`INPUT_TYPES` (``text``: one line;
    ``multiline``: up to 4,000 characters, line breaks kept, only in a form
    whose submit is an ``action`` or a ``tool``; ``number``, ``choice`` with
    ``options``, ``toggle``, ``date`` YYYY-MM-DD, ``time`` HH:MM); ``value`` its
    current value; ``name`` its key in the values sent."""
    name: str
    label: str
    type: str = "text"
    value: Any = ""
    placeholder: str = ""
    options: Sequence[Option] = ()
    required: bool = False


@dataclass(frozen=True)
class Section:
    """A named section: an optional paragraph (``text``), its ``rows`` (one
    tonal group; ``empty`` is said when there are none), or a form: ``inputs``
    and the ``submit`` action that sends their values."""
    title: str = ""
    rows: Sequence[Row] = ()
    text: str = ""
    empty: str = ""
    inputs: Sequence[Input] = ()
    submit: Optional[Action] = None


@dataclass(frozen=True)
class Filters:
    """What the screen shows, chosen at its top (version 2): ``inputs`` drawn
    compactly under the header (a choice of many as a field, of up to four as a
    segmented row, a date or a time as a button, a toggle as a switch chip);
    changing one opens the same screen again at once, with every filter's
    value merged over its current params (no submit button). ``swap``: the
    names of two inputs the client offers to exchange with one button
    (from ⇄ to)."""
    inputs: Sequence[Input] = ()
    swap: Sequence[str] = ()


@dataclass(frozen=True)
class Screen:
    """What a screen shows now: its ``title`` and one supporting line
    (``subtitle``), its ``filters`` (optional, drawn at the top), its
    ``sections`` in order, ``primary``: the one filled button of the screen
    (optional), ``refresh``: seconds between reloads while it is on screen
    (None: the decorator's; 0: only when opened or after an action)."""
    title: str
    subtitle: str = ""
    sections: Sequence[Section] = ()
    primary: Optional[Action] = None
    refresh: Optional[int] = None
    filters: Optional[Filters] = None


@dataclass(frozen=True)
class Done:
    """What a ``screen_action`` answers: the ``message`` shown, an ``undo`` id
    (``core.undo.record``: the client offers Undo), ``open``: a screen to show
    next (else the current one is drawn again)."""
    message: str = ""
    undo: Optional[str] = None
    open: Optional[Open] = None


@dataclass(frozen=True)
class ScreenContext:
    """What a screen function gets besides the user: ``params`` (text values
    from the ``Open`` or the form that opened it; never trust them) and ``now``
    (aware, the user's zone)."""
    params: Mapping[str, str]
    now: datetime.datetime


# --- Validation and the wire form -----------------------------------------------------

def _words(what: str, value: Any, limit: int, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise ScreenError(f"{what} must be text")
    if required and not value.strip():
        raise ScreenError(f"{what} is required")
    if len(value) > limit:
        raise ScreenError(f"{what} is {len(value)} characters; keep it to {limit}")
    return value


def _icon(what: str, icon: Any) -> str:
    from core import live  # core.live imports the addons framework
    if icon != "" and icon not in live.ICONS:
        raise ScreenError(f"{what} {icon!r} is not one of Dana's icons (core.live.ICONS)")
    return icon


def _params(what: str, params: Any) -> Dict[str, str]:
    if not isinstance(params, Mapping) or len(params) > MAX_PARAMS:
        raise ScreenError(f"{what} must be a mapping of at most {MAX_PARAMS} values")
    out: Dict[str, str] = {}
    for k, v in params.items():
        if not isinstance(k, str) or not PARAM_KEY.match(k):
            raise ScreenError(f"{what}: {k!r} must be lower-case letters, digits and _")
        if isinstance(v, bool):
            v = "1" if v else "0"
        if v is None:
            v = ""
        if not isinstance(v, (str, int, float)):
            raise ScreenError(f"{what}: {k} must be text or a number")
        out[k] = _words(f"{what}: {k}", str(v), MAX_TEXT)
    return out


def _args(what: str, args: Any, limit: int = MAX_ARGS_BYTES) -> Dict[str, Any]:
    if not isinstance(args, Mapping):
        raise ScreenError(f"{what} must be a mapping")
    try:
        text = json.dumps(dict(args), ensure_ascii=False)
    except (TypeError, ValueError):
        raise ScreenError(f"{what} must be plain JSON values") from None
    if len(text.encode("utf-8", "replace")) > limit:
        raise ScreenError(f"{what} is over {limit} bytes")
    return json.loads(text)


class _Wire:
    """Turns one addon's screen into the wire form, checking every value."""

    def __init__(self, addon: str, user: Optional[User]):
        self.addon = addon
        self.user = user
        self.declared = {h.key for h in get_addon(addon).hooks if h.kind == "screen"}
        self.actions = {h.key for h in get_addon(addon).hooks if h.kind == "screen_action"}

    def open(self, o: Any, what: str) -> Dict[str, Any]:
        if not isinstance(o, Open):
            raise ScreenError(f"{what} must be an Open")
        if o.screen not in self.declared:
            raise ScreenError(f"{what}: {o.screen!r} is not a screen of the {self.addon} addon")
        return {"screen": o.screen, "params": _params(f"{what} params", o.params)}

    def action(self, a: Any, what: str) -> Dict[str, Any]:
        if not isinstance(a, Action):
            raise ScreenError(f"{what} must be an Action")
        out: Dict[str, Any] = {"label": _words(f"{what} label", a.label, MAX_LABEL, required=True)}
        kinds = [k for k in ("action", "tool", "open", "link") if getattr(a, k)]
        if len(kinds) != 1:
            raise ScreenError(f"{what} {a.label!r}: give exactly one of action, tool, open or link")
        args = _args(f"{what} args", a.args)
        confirm = _words(f"{what} confirm", a.confirm, MAX_TEXT)
        if a.action:
            if a.action not in self.actions:
                raise ScreenError(f"{what}: {a.action!r} is not a @addon.screen_action of the {self.addon} addon")
            out["action"] = a.action
        elif a.tool:
            tool = find_tool(a.tool)
            if tool is None or tool.addon != self.addon:
                raise ScreenError(f"{what}: {a.tool!r} is not a tool of the {self.addon} addon")
            out["tool"] = a.tool
            if not confirm and registry.needs_confirmation(a.tool, args):
                with users.acting_as(self.user):  # describe= reads the current user
                    confirm = confirm_words(a.tool, args)
        elif a.link:
            path = webpush.dana_path(a.link)
            if path is None:
                raise ScreenError(f"{what}: link {a.link!r} must be a path inside Dana (/money)")
            out["link"] = path
        else:
            out["open"] = self.open(a.open, f"{what} open")
        if args:
            out["args"] = args
        if confirm:
            out["confirm"] = confirm
        if a.destructive:
            out["destructive"] = True
        return out

    def row(self, r: Any, what: str) -> Dict[str, Any]:
        if not isinstance(r, Row):
            raise ScreenError(f"{what} must be a Row")
        if r.tone not in TONES:
            raise ScreenError(f"{what} tone {r.tone!r} must be one of {', '.join(TONES)}")
        trailing = [k for k in ("value", "state", "action") if getattr(r, k)]
        if len(trailing) > 1:
            raise ScreenError(f"{what} {r.title!r}: one trailing thing (value, state or action), not {trailing}")
        if r.icon and r.initials:
            raise ScreenError(f"{what} {r.title!r}: an icon or initials, not both")
        out: Dict[str, Any] = {"title": _words(f"{what} title", r.title, MAX_TITLE, required=True)}
        if r.text:
            out["text"] = _words(f"{what} text", r.text, MAX_TEXT)
        if r.icon:
            out["icon"] = _icon(f"{what} icon", r.icon)
        if r.initials:
            out["initials"] = _words(f"{what} initials", r.initials, MAX_INITIALS)
        if r.value:
            out["trailing"] = {"value": _words(f"{what} value", r.value, MAX_VALUE)}
        elif r.state:
            out["trailing"] = {"state": _words(f"{what} state", r.state, MAX_VALUE), "tone": r.tone}
        elif r.action is not None:
            out["trailing"] = {"action": self.action(r.action, f"{what} action")}
        if r.open is not None:
            out["open"] = self.open(r.open, f"{what} open")
        menu = list(r.menu or ())
        if len(menu) > MAX_MENU:
            raise ScreenError(f"{what}: at most {MAX_MENU} menu actions")
        if menu:
            out["menu"] = [self.action(a, f"{what} menu") for a in menu]
        return out

    def input(self, i: Any, what: str) -> Dict[str, Any]:
        if not isinstance(i, Input):
            raise ScreenError(f"{what} must be an Input")
        if not PARAM_KEY.match(i.name or ""):
            raise ScreenError(f"{what} name {i.name!r} must be lower-case letters, digits and _")
        if i.type not in INPUT_TYPES:
            raise ScreenError(f"{what} {i.name}: type {i.type!r} must be one of {', '.join(INPUT_TYPES)}")
        out: Dict[str, Any] = {"name": i.name, "label": _words(f"{what} label", i.label, MAX_LABEL, required=True),
                               "type": i.type}
        value = i.value
        if i.type == "toggle":
            value = bool(value) and value not in ("0", "false", "no")
        elif i.type == "number":
            if value in ("", None):
                value = None
            elif isinstance(value, bool) or not isinstance(value, (int, float)):
                try:
                    value = float(str(value)) if "." in str(value) else int(str(value))
                except ValueError:
                    raise ScreenError(f"{what} {i.name}: value {i.value!r} is not a number") from None
        else:
            value = _words(f"{what} {i.name} value", "" if value is None else str(value),
                           MAX_LONG_TEXT if i.type == "multiline" else MAX_TEXT)
        out["value"] = value
        if i.placeholder:
            out["placeholder"] = _words(f"{what} placeholder", i.placeholder, MAX_TITLE)
        options = list(i.options or ())
        if i.type == "choice":
            if not options or len(options) > MAX_OPTIONS:
                raise ScreenError(f"{what} {i.name}: a choice has 1 to {MAX_OPTIONS} options")
            out["options"] = []
            for o in options:
                if not isinstance(o, Option):
                    raise ScreenError(f"{what} {i.name}: options are Option")
                option = {"value": _words("an option value", o.value, MAX_TEXT, required=True),
                          "label": _words("an option label", o.label or o.value, MAX_TITLE)}
                if o.hint:
                    option["hint"] = _words("an option hint", o.hint, MAX_TITLE)
                out["options"].append(option)
        elif options:
            raise ScreenError(f"{what} {i.name}: only a choice has options")
        if i.required:
            out["required"] = True
        return out

    def section(self, s: Any, what: str) -> Dict[str, Any]:
        if not isinstance(s, Section):
            raise ScreenError(f"{what} must be a Section")
        rows, inputs = list(s.rows or ()), list(s.inputs or ())
        if len(rows) > MAX_ROWS:
            raise ScreenError(f"{what}: at most {MAX_ROWS} rows")
        if len(inputs) > MAX_INPUTS:
            raise ScreenError(f"{what}: at most {MAX_INPUTS} inputs")
        if inputs and s.submit is None:
            raise ScreenError(f"{what}: a form needs its submit action")
        if s.submit is not None and not inputs:
            raise ScreenError(f"{what}: submit goes with inputs")
        if isinstance(s.submit, Action) and s.submit.open and any(getattr(i, "type", "") == "multiline" for i in inputs):
            raise ScreenError(f"{what}: a multiline input is sent to an action or a tool, not to a screen's params")
        if isinstance(s.submit, Action) and s.submit.link:
            raise ScreenError(f"{what}: a form's values can't go to a link")
        names = [i.name for i in inputs if isinstance(i, Input)]
        if len(set(names)) != len(names):
            raise ScreenError(f"{what}: input names must differ")
        out: Dict[str, Any] = {"title": _words(f"{what} title", s.title, MAX_TITLE)}
        if s.text:
            out["text"] = _words(f"{what} text", s.text, MAX_PARAGRAPH)
        out["rows"] = [self.row(r, f"{what} row") for r in rows]
        if s.empty:
            out["empty"] = _words(f"{what} empty", s.empty, MAX_TEXT)
        if inputs:
            out["form"] = {"inputs": [self.input(i, f"{what} input") for i in inputs],
                           "submit": self.action(s.submit, f"{what} submit")}
        return out

    def filters(self, f: Any) -> Dict[str, Any]:
        if not isinstance(f, Filters):
            raise ScreenError("filters must be Filters")
        inputs = list(f.inputs or ())
        if not inputs or len(inputs) > MAX_INPUTS:
            raise ScreenError(f"filters have 1 to {MAX_INPUTS} inputs")
        wired = [self.input(i, "a filter") for i in inputs]
        if any(i["type"] == "multiline" for i in wired):
            raise ScreenError("filters: a multiline input goes in a form")
        names = [i["name"] for i in wired]
        if len(set(names)) != len(names):
            raise ScreenError("filters: input names must differ")
        out: Dict[str, Any] = {"inputs": wired}
        swap = list(f.swap or ())
        if swap:
            if len(swap) != 2 or swap[0] == swap[1] or any(n not in names for n in swap):
                raise ScreenError("filters: swap names two different filters")
            types = {i["name"]: i["type"] for i in wired}
            if types[swap[0]] != types[swap[1]]:
                raise ScreenError("filters: swap two filters of the same type")
            out["swap"] = swap
        return out

    def screen(self, sc: Any, screen_id: str, default_refresh: int) -> Dict[str, Any]:
        if not isinstance(sc, Screen):
            raise ScreenError(f"the {self.addon} screen {screen_id!r} must return a Screen")
        sections = list(sc.sections or ())
        if len(sections) > MAX_SECTIONS:
            raise ScreenError(f"a screen has at most {MAX_SECTIONS} sections")
        refresh = default_refresh if sc.refresh is None else sc.refresh
        check_refresh(f"the {self.addon} screen {screen_id!r}", refresh)
        hook = _hook(self.addon, screen_id)
        out = {
            "version": VERSION, "addon": self.addon, "id": screen_id,
            "title": _words("the screen title", sc.title, MAX_TITLE, required=True),
            "subtitle": _words("the screen subtitle", sc.subtitle, MAX_TEXT),
            "icon": hook.option("icon", "") if hook else "",
            "refresh": refresh,
            "primary": self.action(sc.primary, "the primary action") if sc.primary is not None else None,
            "sections": [self.section(s, "a section") for s in sections],
        }
        if sc.filters is not None:
            out["filters"] = self.filters(sc.filters)
        return out


def check_refresh(what: str, refresh: Any) -> None:
    if isinstance(refresh, bool) or not isinstance(refresh, int) or refresh < 0 or 0 < refresh < MIN_REFRESH:
        raise ScreenError(f"{what}: refresh is 0 or at least {MIN_REFRESH} seconds")


def confirm_words(tool: str, args: Mapping[str, Any]) -> str:
    """The question a tool that needs the person's OK asks: its approval card's words."""
    d = approval_text.describe(tool, dict(args))
    title, question = str(d.get("title") or "").strip(), str(d.get("question") or "").strip()
    if title and title[-1] not in ".?!":
        title += "."
    return " ".join(p for p in (title, question) if p)[:MAX_TEXT]


# --- Listing, drawing, acting -----------------------------------------------------------

def _hook(addon: str, screen_id: str) -> Optional[Hook]:
    try:
        a = get_addon(addon)
    except KeyError:
        return None
    return next((h for h in a.hooks if h.kind == "screen" and h.key == screen_id), None)


def listed(user: User) -> List[Dict[str, Any]]:
    """The screens in the user's navigation: each ``nav`` screen of the addons
    active for them, ordered by ``order`` then title. ``web``: False for one the
    web's Library leaves out (its addon's own page shows the same thing: the
    addon said so, or the page has the same name)."""
    def on_web(h: Hook) -> bool:
        said = h.option("web")
        if said is not None:
            return bool(said)
        pages = {p.nav.label.strip().casefold() for p in get_addon(h.addon).web if p.nav is not None}
        return str(h.option("title")).strip().casefold() not in pages

    out = []
    for h in registry.hooks("screen", user):
        if not h.option("nav", True):
            continue
        out.append({"addon": h.addon, "id": h.key, "title": h.option("title"), "icon": h.option("icon", ""),
                    "text": h.option("description", ""), "order": h.option("order", 100),
                    "web": on_web(h)})
    return sorted(out, key=lambda s: (s["order"], s["title"].lower(), s["addon"], s["id"]))


def _active_hook(user: User, addon: str, kind: str, key: str) -> Hook:
    """The addon's hook of ``kind`` for ``key`` when the addon is active for ``user``.

    Raises:
        LookupError: no such addon, or it declares no such hook.
        NotConnected: the addon is not active for ``user``.
    """
    from core.addons import store
    hook = registry.addon_hook_keyed(kind, addon, key, user)
    if hook is not None:
        return hook
    try:
        a = get_addon(addon)
    except KeyError:
        raise LookupError(addon) from None
    if not any(h.kind == kind and h.key == key for h in a.hooks):
        raise LookupError(key)
    raise store.NotConnected(user, addon)


async def _call(hook: Hook, user: User, *args: Any) -> Any:
    with users.acting_as(user):
        if inspect.iscoroutinefunction(hook.func):
            return await asyncio.wait_for(hook.func(user, *args), HOOK_TIMEOUT)
        return await asyncio.wait_for(asyncio.to_thread(hook.func, user, *args), HOOK_TIMEOUT)


async def render(user: User, addon: str, screen_id: str, params: Mapping[str, Any]) -> Dict[str, Any]:
    """The wire form of the addon's screen for ``user`` with ``params``.

    Raises:
        LookupError: no such screen.
        NotConnected: the addon is not active for ``user``.
        Refused: the screen function refused (a param it cannot read).
        ScreenError: the addon returned something Dana cannot draw (logged).
    """
    hook = _active_hook(user, addon, "screen", screen_id)
    ctx = ScreenContext(params=_clean_params(params), now=clock.now())
    result = await _call(hook, user, ctx)
    try:
        return _Wire(addon, user).screen(result, screen_id, hook.option("refresh", 0))
    except ScreenError as e:
        logger.warning(f"The {addon} screen {screen_id!r} cannot be drawn: {e}")
        raise


def _clean_params(params: Mapping[str, Any]) -> Dict[str, str]:
    """What a client sent as params, as text (unknown shapes dropped, sizes capped)."""
    out: Dict[str, str] = {}
    for k, v in list((params or {}).items())[:MAX_PARAMS * 2]:
        if isinstance(k, str) and PARAM_KEY.match(k) and isinstance(v, (str, int, float, bool)):
            out[k] = (("1" if v else "0") if isinstance(v, bool) else str(v))[:MAX_TEXT]
    return out


def _result(done: Any, addon: str) -> Dict[str, Any]:
    if done is None:
        done = Done()
    if isinstance(done, str):
        done = Done(done)
    if isinstance(done, dict):  # core.cards.result(...)
        done = Done(str(done.get("message") or ""), done.get("undo_id"))
    if not isinstance(done, Done):
        raise ScreenError(f"a {addon} screen action must return Done, a message or None")
    out: Dict[str, Any] = {"ok": True, "message": _words("the message", done.message, MAX_TEXT)}
    if done.undo:
        out["undo_id"] = done.undo
    if done.open is not None:
        out["open"] = _Wire(addon, None).open(done.open, "the next screen")
    return out


def _tool_message(result: Any) -> str:
    text = result if isinstance(result, str) else ""
    if text.startswith("Error:"):
        raise Refused(text[len("Error:"):].strip() or "That didn't work.")
    text = " ".join(text.split())
    return text if 0 < len(text) <= MAX_TEXT and not text.startswith(("{", "[")) else "Done"


async def act(user: User, addon: str, *, action: str = "", tool: str = "", args: Optional[Mapping[str, Any]] = None,
              confirmed: bool = False) -> Dict[str, Any]:
    """Carry out one of the addon's screen actions or run one of its tools for ``user``.

    Returns ``{ok, message, undo_id?, open?}``.

    Raises:
        LookupError: no such action, or not a tool of this addon.
        NotConnected: the addon is not active for ``user``.
        Refused: the action refused (its message and status).
        NeedsConfirmation: the tool asks first and ``confirmed`` is False.
    """
    try:
        given = _args("args", args or {}, MAX_ACT_BYTES)
    except ScreenError as e:
        raise Refused(str(e))
    long = max((len(v) for v in given.values() if isinstance(v, str)), default=0)
    if long > MAX_LONG_TEXT:
        raise Refused(f"That text is {long:,} characters long; keep it to {MAX_LONG_TEXT:,}.")
    if bool(action) == bool(tool):
        raise Refused("Name an action or a tool.")
    if action:
        hook = _active_hook(user, addon, "screen_action", action)
        try:
            done = await _call(hook, user, given)
        except (Refused, ValueError) as e:
            status = getattr(e, "status", 400)
            raise Refused(str(e), status) from None
        return _result(done, addon)
    t = find_tool(tool)
    if t is None or t.addon != addon:
        raise LookupError(tool)
    if not registry.has_tool(user, tool):
        from core.addons import store
        raise store.NotConnected(user, addon)
    if registry.needs_confirmation(tool, given) and not confirmed:
        with users.acting_as(user):
            raise NeedsConfirmation(confirm_words(tool, given))
    try:
        with users.acting_as(user):
            result = await registry.execute(user, tool, given)
    except TypeError as e:  # arguments the tool does not take
        raise Refused(f"That action doesn't fit the tool: {e}") from None
    return {"ok": True, "message": _tool_message(result)}


class NeedsConfirmation(Exception):
    """A tool that needs the person's OK was called without it: ``question`` is what to ask."""

    def __init__(self, question: str):
        super().__init__(question)
        self.question = question


def check_screen_declaration(owner: str, screen_id: str, title: str, icon: str, description: str,
                             refresh: int) -> None:
    """Refuse a ``@addon.screen`` declaration Dana cannot list (ValueError)."""
    if not SCREEN_ID.match(screen_id or ""):
        raise ValueError(f"{owner}: the id must be lower-case letters, digits, _ or -, starting with a letter")
    if not title or len(title) > MAX_LABEL:
        raise ValueError(f"{owner}: title must be words, up to {MAX_LABEL} characters")
    if description and len(description) > MAX_TEXT:
        raise ValueError(f"{owner}: description is one line, up to {MAX_TEXT} characters")
    try:
        _icon(f"{owner}: icon", icon)
        check_refresh(owner, refresh)
    except ScreenError as e:
        raise ValueError(str(e)) from None


__all__ = ["Action", "Done", "Filters", "Input", "NeedsConfirmation", "Open", "Option", "Refused", "Row", "Screen",
           "ScreenContext", "ScreenError", "Section", "VERSION", "act", "listed", "render"]
