"""Addons, the tools they own and their hooks (../docs/addons.md; docs/access.md, "Addon").

An addon is declared once, in its folder's ``addon.py``::

    addon = Addon("whatsapp", title="WhatsApp", credentials=(Field("url"), ...), settings=(...))

    @addon.tool(confirm=True)                     # in its tools.py
    async def send_whatsapp_message(conn, chat_id: str, text: str) -> str: ...

    @addon.job(every=minutes(10))                 # in any module the loader imports
    async def refresh(user): ...

Declaring an addon registers it. The loader (core/addons/loader.py) imports
every addon and fixes their order (:func:`set_order`); that order, then the
order tools are defined in, is the order of every tool list and of every
hook's results.
"""

import datetime
import inspect
import logging
import os
import re
from dataclasses import dataclass
from typing import (Any, Awaitable, Callable, Collection, Dict, List, Mapping, Optional, Sequence, Tuple, TypeVar,
                    Union)

from core import server_settings
from core.access import CAPABILITIES
from core.users import User
from core.addons import addresses, crypto
from core.addons.hooks import (ADDON as ADDON_NEED, CONNECT, DEFAULT_WIDGET_SIZES, EVENT_NAME, WIDGET_SIZES, Channel,
                               Connector, EventType, Fix, Handler, Hook, Job, LlmJob, Need, Page, SESSION_PREFIX, SayKind, Service, SessionOwner,
                               Touches, WebhookCheck, Worker, checks_of)
from core.addons.schema import generate_schema

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])
ConfirmRule = Union[bool, Callable[[Dict[str, Any]], bool]]
# Whether a watch may be allowed to make this exact call without asking (core/standing.py).
StandingRule = Union[bool, Callable[[User, Dict[str, Any]], bool]]
# Whether a tool is offered to a user beyond their connected addons (e.g.
# share_item: only on a server with more than one user).
AvailabilityRule = Callable[[User], bool]
# An addon's part of the agent's system prompt for one user (About-you facts,
# the home map): text appended as is, "" for nothing.
PromptSection = Callable[[User], str]
# The three hooks below take the user's core.addons.store.Connection
# (typed Any here: store imports this module).
# Why the addon's tools cannot run for a connection right now, or None.
ConnectionBlock = Callable[[Any], Optional[str]]
# A cheap request that tells whether a stored connection works: None when it
# does, else a short reason without secrets.
ConnectionTest = Callable[[Any], Awaitable[Optional[str]]]
# Signs in with what was just typed (user, given, stored) and returns what to keep instead (Addon(sign_in=)).
SignIn = Callable[[User, Mapping[str, Any], Mapping[str, str]], Awaitable[Dict[str, Optional[str]]]]
# Values a client can offer for the addon's settings, read from the user's own
# service: {setting name: [{"value": ..., "label": ...}]}.
SettingOptions = Callable[[Any], Awaitable[Dict[str, List[Dict[str, Any]]]]]
# An addon's own rule over a connect / update: the user it is for, the values
# given (credentials and settings by name; None: removed / back to the
# default), the credentials and the settings after the change (defaults
# filled in) and who makes the change (None: the server itself / an operator
# with shell access). Raises InvalidValue to refuse.
SettingsRule = Callable[[User, Mapping[str, Any], Mapping[str, Any], Mapping[str, Any], Optional[User]], None]
# The Approve card of one call of a tool: (the user, the call's arguments) → a
# core.addons.hooks.Approval (typed Any here).
DescribeRule = Callable[[User, Dict[str, Any]], Any]
# f(user, args) -> args with a loose target made exact, sync or async (``@addon.tool(pin=)``).
PinRule = Callable[[User, Dict[str, Any]], Any]
DAILY = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# Composer hooks: their functions are plain (not async): composers call them in
# a worker thread, next to their own database reads. ``FLEX_HOOKS`` accept either
# sync or async functions (e.g. ``briefing`` sections that fetch weather, or ``provide``).
SYNC_HOOKS = ("now_cards", "day_items", "day_past", "glance", "search", "selfcheck", "context", "context_card",
              "context_block", "demo", "removing_user", "user_leaves")
FLEX_HOOKS = ("briefing", "news", "provide", "widget", "screen")
# Hooks declared for a key (a card prefix, a section key, a check key, an item
# type, a context kind): one addon per key and kind across every addon (the
# loader fails the later addon that repeats one). A provider key (``provide``)
# may be declared by several addons, ranked (core/addons/registry.py ``providers``).
KEYED_HOOKS = ("now_action", "briefing", "selfcheck", "fix", "context", "context_card",
               "context_block", "widget", "sessions")
_MISSING = object()


@dataclass(frozen=True)
class PromptPart:
    """A piece of the agent's instructions that applies only to a user who has
    the addon (and every addon in ``needs``) connected.

    ``slot`` names the place in the instructions (core/agent.py lists the
    slots and how each joins its parts: a phrase in a list, a sentence, a
    paragraph); ``rank`` orders the parts of one slot (lower first; ties in
    the fixed addon order)."""
    slot: str
    text: str
    rank: int = 50
    needs: Tuple[str, ...] = ()


# Field types (docs/access.md, "Security rules"): what a value must look like
# and who may set it, checked by core.addons.store on connect / update.
TEXT = "text"
# A base URL the server sends requests to (core/addons/addresses.py):
# validated and stored normalised for everyone; a user without
# ``manage_users`` may only use an origin an admin allowed for the addon.
ADDRESS = "address"
# A Telegram chat id the server sends to (or reads from): a user without
# ``manage_users`` may only name one of their own Telegram ids (their private
# chat with the bot).
TELEGRAM_CHAT = "telegram_chat"
# A short name that goes into a request path (a WAHA session): letters,
# digits, ``_``, ``-``, ``.``.
NAME = "name"
FIELD_TYPES = (TEXT, ADDRESS, TELEGRAM_CHAT, NAME)


class InvalidValue(ValueError):
    """A credential or setting value that is refused (``field`` names it):
    the API answers 400 ``{"error": "invalid", "field", "message"}``."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


# Limits of the words a manifest gives the Addons page (checked when it is declared).
MAX_LABEL = 40
MAX_HELP = 200
MAX_PLACEHOLDER = 80
MAX_LINE = 200
MAX_LINES = 8
ICON = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ENV_VAR = re.compile(r"^[A-Z][A-Z0-9_]*$")
TOOL_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
WEBHOOK_PATH = re.compile(r"^[a-z0-9]+([/_-][a-z0-9]+)*$")
# Where an addon's server setting is stored in core.server_settings (encrypted).
SERVER_SETTING_KEY = "addon.{addon}.{name}"
# A dashboard widget's key, and the file of the addon's web/ folder that draws it.
WIDGET_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
WIDGET_SCRIPT = re.compile(r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*\.js$")
MAX_WIDGET_SETTINGS = 8
# The shortest interval of @addon.live_refresh (core/live.py ticks every 5 seconds).
MIN_LIVE_EVERY = 5


def _https_url(owner: str, url: str) -> None:
    """Refuse a help link that is not a plain ``https://`` address."""
    if url and (not url.startswith("https://") or len(url) <= len("https://") or any(c.isspace() for c in url)):
        raise ValueError(f"{owner}: url {url!r} must be an https:// address")


def _short(owner: str, what: str, text: str, limit: int) -> None:
    if len(text) > limit:
        raise ValueError(f"{owner}: {what} is {len(text)} characters; keep it to {limit}")


@dataclass(frozen=True)
class Field:
    """One credential or setting of an addon.

    ``default`` (settings only): the value a connection gets while the user has
    not set one (True or False: the Addons page shows a switch). ``required`` (credentials only): connecting without it is
    refused. ``type``: one of :data:`FIELD_TYPES` (what the value must look
    like and who may set it).

    What the Addons page shows beside the input, for someone setting it up:
    ``label`` (its short name, "Access token"; default: the name in words),
    ``help`` (where to find the value, one sentence of plain words: "In Home
    Assistant: your profile → Security → Long-lived access tokens → Create
    token"), ``url`` (an ``https://`` page where it is found or made, shown as
    a link) and ``placeholder`` (an example value inside the empty input).
    ``description`` stays what the value is for.

    ``env`` (server settings only, ``Addon(server_settings=)``): the
    environment variable that overrides the value an admin stored.
    """
    name: str
    description: str = ""
    default: Any = None
    required: bool = True
    type: str = TEXT
    label: str = ""
    help: str = ""
    url: str = ""
    placeholder: str = ""
    env: str = ""

    def __post_init__(self) -> None:
        if self.type not in FIELD_TYPES:
            raise ValueError(f"Field {self.name!r} has unknown type {self.type!r}")
        owner = f"Field {self.name!r}"
        if self.env and not ENV_VAR.match(self.env):
            raise ValueError(f"{owner}: env {self.env!r} must be an environment variable name (A-Z, 0-9, _)")
        _short(owner, "label", self.label, MAX_LABEL)
        _short(owner, "help", self.help, MAX_HELP)
        _short(owner, "placeholder", self.placeholder, MAX_PLACEHOLDER)
        _https_url(owner, self.url)

    @property
    def title(self) -> str:
        """Its name for people: ``label``, else the name in words ("api_key" → "Api key")."""
        return self.label or self.name.replace("_", " ").capitalize()

    @property
    def secret(self) -> bool:
        """As a credential: its value is write-only (only whether it is set is
        ever returned). Every credential is, except an address: an address is
        not a secret, so it is returned to the connection's own user (and to
        an admin acting for them) like a setting. Storage is the same for
        both (encrypted with the other credentials)."""
        return self.type != ADDRESS


@dataclass
class Tool:
    """A registered tool: its addon, function, schema and approval flags."""
    name: str
    addon: str
    func: Callable[..., Any]
    schema: Dict[str, Any]
    is_write: bool
    confirm: ConfirmRule
    acts_outside: bool
    needs: Tuple[str, ...]
    available: Optional[AvailabilityRule] = None
    untrusted_result: bool = False
    describe: Optional[DescribeRule] = None
    shortcut: ConfirmRule = False
    shortcut_prep: bool = False
    shortcut_describe: Optional[Callable[[Optional[User], Dict[str, Any]], str]] = None
    # Offered in realtime voice: True / False; None: as its addon is (Tool.in_voice).
    realtime: Optional[bool] = None
    # Its face on the connector (core/connector/); None: no connected app sees it.
    connector: Optional[Connector] = None
    # The calls that matter enough to ask in any turn that carries others' words, earlier ones included
    # (core/trust.py; registry.needs_confirmation ``wary``).
    wary: ConfirmRule = False
    # The calls that run at once even in a turn that carries others' words (an ``acts_outside`` tool otherwise asks
    # there): ordinary, harmless ones the user would not want a card for (a light, a show on their own TV). A
    # ``wary`` call still asks first.
    calm: ConfirmRule = False
    # Which arguments are free text and where each is kept ({"arg": "table.column"}; "" kept nowhere; "untrusted"
    # read back as others' words); None: not said (core/addons/marks.py, docs/writing-an-addon.md).
    stores: Optional[Mapping[str, str]] = None
    # The calls the user may let their own watch make without asking (core/standing.py; registry.may_stand).
    standing: StandingRule = False
    # Offered when Dana looks something up on her own (core/find_out.py); None: as its flags say (looks_up).
    lookup: Optional[bool] = None
    # Makes a loose target exact before Dana's own approval card is made (registry.pin).
    pin: Optional[PinRule] = None

    @property
    def looks_up(self) -> bool:
        """It only reads, so Dana may call it on her own to find something out (core/find_out.py): its own ``lookup``
        when said, else that no flag of it tells of a change, an act or a card."""
        if self.lookup is not None:
            return self.lookup
        return not (self.is_write or self.confirm or self.acts_outside or self.wary or self.describe or self.shortcut
                    or self.standing or self.stores)

    @property
    def in_voice(self) -> bool:
        """Offered in realtime voice: its own ``realtime`` when said, else its addon's."""
        return self.realtime if self.realtime is not None else bool(get_addon(self.addon).realtime)

    @property
    def addons(self) -> Tuple[str, ...]:
        """Every addon a user needs connected to have this tool."""
        return (self.addon, *self.needs)


# The names of core's own connector tools (core/connector/tools.py): no addon's tool may take one.
CONNECTOR_CORE_TOOLS = ("get_user_context", "search", "get_today_overview", "list_live_activities", "get_action_status",
                        "ask_dana")

_addons: Dict[str, "Addon"] = {}
_tools: Dict[str, Tool] = {}
# The fixed addon order (set by the loader); addons declared later (tests)
# follow in declaration order.
_order: Tuple[str, ...] = ()
# Bumped whenever an addon or tool is registered (tool list caches key on it).
_version = 0


def _bump() -> None:
    global _version
    _version += 1


def version() -> int:
    return _version


class Addon:
    """An addon: what connecting needs, the user's settings, who may turn it
    on, the tools it owns and its hooks (../docs/addons.md, "The manifest").

    Args:
        name: Unique id (``"homeassistant"``), the folder's name.
        title: Its name for people ("Home Assistant"); default: the name, capitalised.
        description: What it does, in a sentence (also the line the model reads to load its tools).
        version: Its own version ("1.0.0").
        needs: What running it takes, a :class:`~core.addons.hooks.Need`
            each: env values, accounts, hardware, the phone app, a region,
            other addons (required or ``optional``). The required addon needs
            are :attr:`depends`: loaded (and their migrations run) before it,
            on for a user before it is active for them; a site / installed
            addon whose required addons are missing is not loaded.
        touches: What it may touch beyond Dana's own data
            (:class:`~core.addons.hooks.Touches`: hosts, acting for the user
            outside Dana, stored credentials, other addons' data). An addon
            with ``credentials`` must say it stores them.
        credentials: Fields needed to connect, stored encrypted.
        settings: Per-user choices, stored as plain JSON (defaults allowed).
        server_settings: Values for the whole server (an OAuth client, a
            webhook's signing secret, a service key), declared like
            ``settings`` (:class:`Field`; type ``TEXT`` or ``ADDRESS``). An
            admin sets them on the Addons page; they are stored encrypted
            (``core.server_settings``), a ``TEXT`` one is write-only, and a
            field's ``env`` variable, when set, overrides the stored value.
            Read with :meth:`server_value`.
        default_on: New users get it turned on (it must need no credentials):
            :func:`core.addons.store.connect_defaults`.
        everyone: Every user has it, with no row and no way to turn it off
            (the ``essentials`` addon).
        requires: An :class:`core.access.AccessLevel` capability the user's
            level must have to connect it (``"ops"``), or None.
        prompt_parts: The addon's pieces of the agent's fixed instructions
            (:class:`PromptPart`), included only for a user who has the addon
            (:func:`core.addons.registry.prompt_parts`); the slot must be one
            of ``core.agent.SLOTS`` (checked when loading).
        llm_jobs: Its LLM purposes and their default model profile
            (``{"task_emoji": "fast"}``, or an :class:`~core.addons.hooks.LlmJob`
            with a label): ``core.llm`` accepts them as ``purpose=``.
        web: Its pages in the web app, any number: a tuple of
            :class:`~core.addons.hooks.Page` (files served from its ``web/``;
            page ids unique across addons).
        worker: Its sidecar (:class:`~core.addons.hooks.Worker`): a published image, or built from its ``worker/``.
        events: The events it emits (:class:`~core.addons.hooks.EventType`),
            for the event catalog (:func:`core.addons.registry.event_types`):
            each named ``<this addon>.<thing>.<what happened>``, once. Emitting
            does not need a declaration; declaring makes the event watchable.
        says: The kinds of things it says to the user unasked
            (:class:`~core.addons.hooks.SayKind`), through ``core.speak.say``
            as ``<this addon>.<name>`` (an undeclared kind raises). Each needs
            its ``@addon.still_true(name)`` (checked when loading).
        modules: More modules of its folder the loader imports after
            ``addon.py`` and ``tools.py`` (dotted, relative: ``"calls.tools"``):
            where its other tools and hooks are declared. ``hooks.py`` is
            imported without being named.
        order: Its place among the official addons (lower first; others follow by name).
        on_connect: Called with the user right after the addon is connected
            for them (e.g. ``tasks`` gives them the default task lists); a
            failure is logged and does not undo the connection.
        on_credentials_change: Called with the user right after
            :func:`core.addons.store.update` changed the stored
            credentials (another address or account: ``whatsapp`` learns its
            account again); a failure is logged and does not undo the change.
        on_change: Called with the user right after any connect, update or
            disconnect of the addon for them (``money``: delete the user's
            money data once it is disconnected); a failure is logged.
        prompt_section: The addon's section of the agent's system prompt for
            a user (``about``: their facts), asked on every turn through
            :func:`core.addons.registry.prompt_sections` only while
            the user has the addon connected, and placed in the fixed addon
            order before the date/time line. It must be cheap (cached), never
            block and return "" for nothing.
        test: An async function of a stored connection making one cheap
            request: None when the connection works, else a short reason
            (never a secret). ``POST /api/addons/{name}/test``.
        options: An async function of a stored connection returning values
            a client can offer for its settings, read from the user's own
            service. ``GET /api/addons/{name}/options``.
        change_requires: A capability the user who *makes* a change needs to
            connect, update or disconnect the addon, for themselves or anyone
            (``cameras``: ``manage_users``, so an admin decides who sees
            which cameras). Existing connections keep working for their user.
        validate: The addon's own rule over the values a change would store
            (:data:`SettingsRule`; ``shopping``: one list per Telegram group,
            the active list; ``whatsapp``: one user per WAHA session).
        blocked: A function of the user's connection returning why its tools
            cannot run for it right now, or None (``whatsapp``: the account
            its WAHA reports is held by another user's connection). Asked by
            :func:`core.addons.registry.execute` before each of the
            addon's tools; the reason becomes the tool's result
            (``"Error: <reason>"``), the tool function is not called.
        connect_url: A path of this server that connects the addon by a
            sign-in at the service instead of typed credentials (the Google
            addons: ``/api/google/connect``); clients offer it as a button.
        connect_label: That button's words ("Connect Telegram"); empty: the
            Google sign-in's.
        realtime: False keeps the addon's tools out of realtime voice calls
            (``gmail``: mail is read best on a screen): there they are neither
            offered nor run, but those marked ``@addon.tool(realtime=True)``
            (its sends, which voice hands to the chat for approval).
        icon: Its icon on the Addons page: a Lucide icon name (``"house"``).
        features: What it adds for the user, a short line each in plain words
            ("Turn lights and devices on and off"); empty: the first line of
            each tool's docstring.
        setup: Steps done outside Dana before connecting, in order, one
            sentence each ("Install the WAHA server", "Scan its QR code with
            WhatsApp"); the Addons page numbers them before its own steps.
        examples: Things to say to Dana once it is on ("Turn off the living
            room lights"): shown after connecting.
        disconnect_warning: What disconnecting deletes, in one sentence
            (``money``: the logins and transactions); empty: nothing is deleted.
        reconnect_fix: Where its Reconnect button goes when
            :func:`core.addons.store.needs_reconnect` says a connection's
            credentials stopped working (a :class:`~core.addons.hooks.Fix`);
            None: its own page on the Addons page (``Fix.connect``). ``money``
            sends it to the Money page, where each bank login is fixed.
        sign_in: ``async (user, given, stored) -> {credential: value or None}``: signs in at the service with the
            credentials someone just typed (``given``; ``stored``: the ones kept until now) and returns what to
            keep in their place, so a password is never stored (``bitwarden``: the master password becomes an API
            key and the vault's key). Runs before anything is stored, after the values' own rules; raises
            :class:`InvalidValue` for what the service refused. The typed values are gone afterwards.

    Hooks are declared with the decorators below (``@addon.job``,
    ``@addon.on``, ``@addon.now_cards``, ``@addon.live_refresh``…);
    docs/writing-an-addon.md has an example of each.
    """

    def __init__(self, name: str, *, title: str = "", description: str = "", version: str = "",
                 needs: Sequence[Need] = (), touches: Touches = Touches(),
                 credentials: Sequence[Field] = (), settings: Sequence[Field] = (),
                 server_settings: Sequence[Field] = (),
                 default_on: bool = False, everyone: bool = False, requires: Optional[str] = None,
                 prompt_parts: Sequence[PromptPart] = (), llm_jobs: Optional[Mapping[str, Union[str, LlmJob]]] = None,
                 web: Sequence[Page] = (), worker: Optional[Worker] = None, events: Sequence[EventType] = (),
                 says: Sequence[SayKind] = (),
                 modules: Sequence[str] = (), order: Optional[int] = None,
                 on_connect: Optional[Callable[[User], None]] = None,
                 on_credentials_change: Optional[Callable[[User], None]] = None,
                 on_change: Optional[Callable[[User], None]] = None,
                 prompt_section: Optional[PromptSection] = None,
                 test: Optional[ConnectionTest] = None, options: Optional[SettingOptions] = None,
                 change_requires: Optional[str] = None, validate: Optional[SettingsRule] = None,
                 blocked: Optional[ConnectionBlock] = None, connect_url: Optional[str] = None,
                 connect_label: str = "", realtime: bool = True, icon: str = "", features: Sequence[str] = (),
                 setup: Sequence[str] = (), examples: Sequence[str] = (), disconnect_warning: str = "",
                 reconnect_fix: Optional[Fix] = None, sign_in: Optional[SignIn] = None) -> None:
        if not name.isidentifier():
            raise ValueError(f"Addon {name!r} must be an identifier")
        owner = f"Addon {name!r}"
        if icon and not ICON.match(icon):
            raise ValueError(f"{owner}: icon {icon!r} must be a Lucide icon name (lower-case words joined by -)")
        for what, lines in (("features", features), ("setup", setup), ("examples", examples)):
            if isinstance(lines, str):
                raise ValueError(f"{owner}: {what} must be a tuple of strings, not one string")
            if len(lines) > MAX_LINES:
                raise ValueError(f"{owner}: {what} has {len(lines)} lines; keep it to {MAX_LINES}")
            for line in lines:
                if not isinstance(line, str) or not line.strip():
                    raise ValueError(f"{owner}: every line of {what} must be words")
                _short(owner, f"a line of {what}", line, MAX_LINE)
        _short(owner, "disconnect_warning", disconnect_warning, MAX_LINE)
        if name in _addons:
            raise ValueError(f"Addon {name!r} is declared twice")
        for capability in (requires, change_requires):
            if capability is not None and capability not in CAPABILITIES:
                raise ValueError(f"Addon {name!r} requires unknown capability {capability!r}")
        if default_on and any(f.required for f in credentials):
            raise ValueError(f"Addon {name!r} is default_on but needs credentials")
        if isinstance(web, Page) or not all(isinstance(p, Page) for p in web):
            raise TypeError(f"Addon {name!r}: web= takes a tuple of Page: web=(Page(...),)")
        page_ids = [p.id for p in web]
        if len(set(page_ids)) != len(page_ids):
            raise ValueError(f"Addon {name!r} declares a page id twice: {page_ids}")
        if isinstance(events, EventType) or not all(isinstance(e, EventType) for e in events):
            raise TypeError(f"{owner}: events= takes a tuple of EventType: events=(EventType(...),)")
        event_names = [e.name for e in events]
        if len(set(event_names)) != len(event_names):
            raise ValueError(f"{owner} declares an event twice: {event_names}")
        for event_name in event_names:
            if not event_name.startswith(f"{name}."):
                raise ValueError(f"{owner}: its event {event_name!r} must start with {name}.")
        if isinstance(says, SayKind) or not all(isinstance(k, SayKind) for k in says):
            raise TypeError(f"{owner}: says= takes a tuple of SayKind: says=(SayKind(...),)")
        say_names = [k.name for k in says]
        if len(set(say_names)) != len(say_names):
            raise ValueError(f"{owner} declares a kind to say twice: {say_names}")
        if isinstance(needs, Need) or not all(isinstance(n, Need) for n in needs):
            raise TypeError(f"{owner}: needs= takes a tuple of Need: needs=(Need(\"addon\", \"tasks\", \"why\"),)")
        seen = [(n.kind, n.what) for n in needs]
        if len(set(seen)) != len(seen):
            raise ValueError(f"{owner}: needs names one thing twice")
        if (ADDON_NEED, name) in seen:
            raise ValueError(f"{owner}: needs itself")
        if not isinstance(touches, Touches):
            raise TypeError(f"{owner}: touches= takes a Touches(...)")
        if credentials and not touches.stores_credentials:
            raise ValueError(f"{owner}: it declares credentials, so touches= must say stores_credentials=True")
        if isinstance(server_settings, Field) or not all(isinstance(f, Field) for f in server_settings):
            raise TypeError(f"{owner}: server_settings= takes a tuple of Field")
        server_names = [f.name for f in server_settings]
        if len(set(server_names)) != len(server_names):
            raise ValueError(f"{owner} declares a server setting twice: {server_names}")
        if any(f.type not in (TEXT, ADDRESS) for f in server_settings):
            raise ValueError(f"{owner}: a server setting is TEXT or ADDRESS")
        if any(f.env for f in (*credentials, *settings)):
            raise ValueError(f"{owner}: only a server setting takes env= (a user's values never come from env)")
        if reconnect_fix is not None and (not isinstance(reconnect_fix, Fix) or reconnect_fix.kind == "server"):
            raise TypeError(f"{owner}: reconnect_fix= takes a Fix that opens something (connect, screen or link)")
        self.name = name
        self.title = title or name.replace("_", " ").capitalize()
        self.description = description
        self.version = version
        self.needs: Tuple[Need, ...] = tuple(needs)
        self.touches = touches
        # The addons it cannot work without: loaded first, on for a user before it is active for them.
        self.depends: Tuple[str, ...] = tuple(n.what for n in needs if n.kind == ADDON_NEED and not n.optional)
        self.credentials: Tuple[Field, ...] = tuple(credentials)
        self.settings: Tuple[Field, ...] = tuple(settings)
        self.server_settings: Tuple[Field, ...] = tuple(server_settings)
        self.default_on = default_on
        self.requires = requires
        self.everyone = everyone
        self.on_connect = on_connect
        self.on_credentials_change = on_credentials_change
        self.on_change = on_change
        self.prompt_section = prompt_section
        self.prompt_parts: Tuple[PromptPart, ...] = tuple(prompt_parts)
        self.llm_jobs: Dict[str, LlmJob] = {k: v if isinstance(v, LlmJob) else LlmJob(v)
                                            for k, v in (llm_jobs or {}).items()}
        self.web: Tuple[Page, ...] = tuple(web)
        self.worker = worker
        self.events: Tuple[EventType, ...] = tuple(events)
        self.says: Tuple[SayKind, ...] = tuple(says)
        self.modules: Tuple[str, ...] = tuple(modules)
        self.order = order
        self.test = test
        self.options = options
        self.change_requires = change_requires
        self.validate = validate
        self.blocked = blocked
        self.connect_url = connect_url
        self.connect_label = connect_label
        self.realtime = realtime
        self.icon = icon
        self.features: Tuple[str, ...] = tuple(features)
        self.setup: Tuple[str, ...] = tuple(setup)
        self.examples: Tuple[str, ...] = tuple(examples)
        self.disconnect_warning = disconnect_warning
        self.sign_in = sign_in
        self.reconnect_fix: Fix = reconnect_fix or Fix(CONNECT, name, "Reconnect")
        self.tools: List[Tool] = []
        self.jobs: List[Job] = []
        self.services: List[Service] = []
        self.handlers: List[Handler] = []
        self.channels: List[Channel] = []
        self.hooks: List[Hook] = []
        _addons[name] = self
        _bump()

    def __repr__(self) -> str:
        return f"Addon({self.name!r})"

    def setting_defaults(self) -> Dict[str, Any]:
        return {f.name: f.default for f in self.settings}

    def allowed_for(self, user: User) -> bool:
        """The user's access level lets them connect this addon."""
        return self.requires is None or user.level.allows(self.requires)

    def changeable_by(self, actor: Optional[User]) -> bool:
        """``actor`` may connect / update / disconnect this addon (for anyone);
        None = the server itself or an operator with shell access."""
        return actor is None or self.change_requires is None or actor.level.allows(self.change_requires)

    def feature_lines(self) -> Tuple[str, ...]:
        """What it adds, for people: ``features``, else the first docstring line of its first tools."""
        if self.features:
            return self.features
        lines = ((inspect.getdoc(t.func) or "").strip().splitlines() for t in self.tools)
        return tuple(dict.fromkeys(first[0].strip() for first in lines if first and first[0].strip()))[:MAX_LINES]

    def field(self, name: str) -> Optional[Field]:
        """The credential or setting called ``name``."""
        return next((f for f in (*self.credentials, *self.settings) if f.name == name), None)

    # --- Server settings ---------------------------------------------------------

    def server_field(self, name: str) -> Field:
        """The server setting called ``name``.

        Raises:
            KeyError: the addon declares no such server setting.
        """
        found = next((f for f in self.server_settings if f.name == name), None)
        if found is None:
            raise KeyError(f"The {self.name} addon has no server setting {name!r}")
        return found

    def _stored_server_value(self, name: str) -> str:
        token = server_settings.get(SERVER_SETTING_KEY.format(addon=self.name, name=name))
        if not isinstance(token, str) or not token:
            return ""
        try:
            return str(crypto.decrypt(token).get("value") or "")
        except crypto.CredentialsKeyError as e:
            logger.error(f"The {self.name} server setting {name} cannot be read: {e}")
            return ""

    def server_value_source(self, name: str) -> str:
        """Where :meth:`server_value` takes ``name`` from: ``env``, ``stored``, ``default`` or "" (not set)."""
        field = self.server_field(name)
        if field.env and os.getenv(field.env, "").strip():
            return "env"
        if self._stored_server_value(name):
            return "stored"
        return "default" if field.default not in (None, "") else ""

    def server_value(self, name: str) -> str:
        """The server setting ``name``: its ``env`` variable when set, else
        the value an admin stored, else its default ("" for none).

        Raises:
            KeyError: the addon declares no such server setting.
        """
        field = self.server_field(name)
        if field.env:
            from_env = os.getenv(field.env, "").strip()
            if from_env:
                return from_env
        return self._stored_server_value(name) or ("" if field.default is None else str(field.default))

    def set_server_value(self, name: str, value: Optional[str], *, by: Optional[str] = None) -> None:
        """Store the server setting ``name`` encrypted (None or "" removes it);
        ``by``: the id of the user who changed it.

        Raises:
            KeyError: no such server setting.
            InvalidValue: an address that is not a valid service address.
            CredentialsKeyError: no usable credentials key.
        """
        field = self.server_field(name)
        key = SERVER_SETTING_KEY.format(addon=self.name, name=name)
        value = (value or "").strip()
        if not value:
            server_settings.delete(key)
            return
        if field.type == ADDRESS:
            try:
                value = addresses.normalize(value)
            except ValueError as e:
                raise InvalidValue(name, str(e)) from None
        server_settings.put(key, crypto.encrypt({"value": value}), by=by)

    def tool(self, name: Optional[str] = None, *, is_write: bool = False, confirm: ConfirmRule = False,
             acts_outside: bool = False, needs: Sequence[str] = (), available: Optional[AvailabilityRule] = None,
             untrusted_result: bool = False, describe: Optional[DescribeRule] = None,
             shortcut: ConfirmRule = False, shortcut_prep: bool = False,
             shortcut_describe: Optional[Callable[[Optional[User], Dict[str, Any]], str]] = None,
             connector: Optional[Connector] = None, wary: ConfirmRule = False, calm: ConfirmRule = False,
             realtime: Optional[bool] = None, stores: Optional[Mapping[str, str]] = None,
             standing: StandingRule = False, lookup: Optional[bool] = None,
             pin: Optional[PinRule] = None) -> Callable[[F], F]:
        """Register a function as a tool of this addon. The function's first
        parameter is ``conn`` (the user's connection), never in the schema.

        Args:
            name: Tool name (defaults to the function name).
            is_write: The tool changes something (data, devices, other people's
                inboxes). Informational on its own: a write tool runs at once
                and registers an undo where it can (``core.undo``).
            confirm: The agent suspends and asks the user before running it
                (Approve / Deny). Only for tools that send something to another
                person or destroy something. Either a bool, or a callable that
                gets the call's arguments and returns whether this particular
                call needs asking (e.g. add_event only when it invites people).
                Implies ``is_write``.
            acts_outside: The tool acts on the world outside Dana and cannot be
                undone (home devices, the TV, the cluster, running code), or it
                writes something that feeds every later prompt (what Dana
                remembers about the user). It runs at once normally, but asks
                first in a turn that carries text other people wrote (the
                phone screen the user shared, an ``untrusted_result`` tool's
                result, a context or message framed by
                ``core.text.untrusted``): see
                :func:`core.addons.registry.needs_confirmation`.
            needs: Other addons the tool also requires; it is offered and runs
                only for a user who has all of them connected.
            available: A function of the user, asked on top of the addons
                both when listing and when executing: the tool is offered and
                runs only while it returns True (``share_item``: more than one
                user on the server). It must be cheap (asked for every tool
                list) and never raise.
            untrusted_result: The tool's result carries text written by other
                people (an email, a chat message, a notification, a web page).
                The model reads the result framed by ``core.text.untrusted``
                (unless the tool framed it itself), and once it ran the rest
                of that turn counts as carrying untrusted content: every
                ``acts_outside`` tool asks first (``core/agent.py``).
            describe: The Approve card's words for one call: ``f(user,
                args)`` returning a :class:`~core.addons.hooks.Approval`
                (``core/approval_text.py`` uses it before its own
                descriptions; when it raises, the default card is shown).
            shortcut: Calls of this tool may become learned phrases
                (core/shortcuts.py): a bool, or a function of the call's
                arguments saying whether this call may.
            shortcut_prep: A read-only lookup allowed before the shortcut's call
                in a turn that teaches a phrase.
            shortcut_describe: ``f(user, args) -> str``: what a learned phrase
                for this call does, in words (default: the name and arguments).
            connector: Offer the tool to other assistants over Dana's connector
                (:class:`~core.addons.hooks.Connector`: its name, title, words
                and the calls that always ask; server/docs/connector.md). What a
                call may do follows the flags above, decided as in a turn that
                carries others' text. Without it no connected app sees the tool.
            wary: The calls that matter enough to ask first in any turn that carries others' words, also when
                they were read in an earlier turn still in the conversation (core/trust.py): a bool, or a
                function of the call's arguments (``call_ha_service``: a lock, the alarm, a garage door, a
                script). Such a call also asks in a turn that reads others' words now, like ``acts_outside``.

            calm: The calls of an ``acts_outside`` tool that still run at once in a turn that carries others' words
                (the shared screen, a web search's text): a bool, or a function of the call's arguments (a light,
                an ordinary service of the user's own devices, a show on their own TV). A ``wary`` call asks anyway.
            realtime: False keeps this tool out of realtime voice calls (chat only); True offers it there even
                when its add-on is chat only (``Addon(realtime=False)``); None (the default): as its add-on. A
                message's send is offered in voice in every add-on (Gmail's, Telegram's, WhatsApp's): the voice
                gate never runs it and hands the request to the chat, where the user approves it on the card
                (docs/agent-actions.md, "Realtime voice").
            stores: For a tool that changes something: which arguments are free text and where each is kept,
                ``{"note": "plants.note"}`` (``"table.column"``, several separated by commas; ``""``: kept
                nowhere, a message sent or a name looked up; ``"untrusted"``: kept outside Dana where every tool
                reading it back returns it as others' words), or ``{}`` when it keeps none. In a conversation that
                read others' or a connected app's words, a call that would keep text where no mark follows it
                (a column neither a ``UserTable`` nor the add-on marks) asks first, its card showing the text;
                a write tool that does not say asks then too (``bin/dana addons check`` warns). Defaults to
                ``Connector(stores=)``.
            standing: After the user approved the same call of their own watch three times in a row, Dana may
                offer to make it without asking from then on (core/standing.py, docs/watches.md "Without
                asking"). Only for a tool that asks (``acts_outside``) and is harmless: a bool, or a function of
                (user, the call's arguments) saying which calls. Never for what sends to people, pays, deletes,
                or unlocks, opens or disarms; a call that ``confirm`` asks about never can, whatever this says.
                The default (False), a rule that raises, and any tool made at run time (``add_tool``): never.
            lookup: Dana may call the tool on her own while she finds out what an answer needs (core/find_out.py).
                None (the default): when it only reads by its other flags. False: it reads, but starts work, costs a
                model call, or has nothing an answer could need. True is refused on a tool that changes or acts.
            pin: For a tool that asks and takes a target by name: ``f(user, args) -> args``, sync or async, with the
                one target the name means (a chat's id), run when a call in Dana's own chat is about to ask. The card
                shows, and the approved call runs with, what it returns. ``ValueError`` (several, or none): no card;
                its sentence is the call's result. A connected app's call has ``Connector(pin=)``.

        Re-registering a name in the same addon replaces that tool in place
        (tests swap a tool for a fake this way); a name owned by another addon
        is refused.
        """
        needs_t = tuple(needs)
        if lookup and (is_write or confirm or acts_outside):
            raise ValueError(f"{self.name}: lookup=True is for a tool that only reads")
        if connector is not None and not isinstance(connector, Connector):
            raise ValueError(f"{self.name}: connector= takes a Connector(name, title, ...)")

        def decorator(func: F) -> F:
            tool_name = name or func.__name__
            existing = _tools.get(tool_name)
            if existing is not None and existing.addon != self.name:
                raise ValueError(f"Tool {tool_name!r} already belongs to the {existing.addon!r} addon")
            schema = generate_schema(tool_name, func)
            if connector is not None:
                _check_connector(tool_name, connector, schema)
            if stores is not None:
                _check_stores(tool_name, stores, schema)
            registered = Tool(name=tool_name, addon=self.name, func=func, schema=schema,
                              is_write=bool(is_write or confirm), confirm=confirm, acts_outside=bool(acts_outside),
                              needs=needs_t, available=available, untrusted_result=bool(untrusted_result),
                              describe=describe, shortcut=shortcut, shortcut_prep=bool(shortcut_prep),
                              shortcut_describe=shortcut_describe, connector=connector, wary=wary, calm=calm,
                              realtime=None if realtime is None else bool(realtime),
                              stores=dict(stores) if stores is not None else None, standing=standing, lookup=lookup,
                              pin=pin)
            if existing is not None:
                self.tools[self.tools.index(existing)] = registered
                logger.info(f"Replaced tool: {tool_name} ({self.name})")
            else:
                self.tools.append(registered)
            _tools[tool_name] = registered
            _bump()
            from core.addons import marks
            marks.offered(registered)  # logs, once, a marked write tool that does not say what it stores
            logger.debug(f"Registered tool: {tool_name} ({self.name}, is_write={registered.is_write}, "
                         f"confirm={bool(confirm)})")
            return func
        return decorator

    def add_tool(self, name: str, func: Callable[..., Any], *, description: str, parameters: Mapping[str, Any],
                 confirm: ConfirmRule = False, acts_outside: bool = False, untrusted_result: bool = False,
                 available: Optional[AvailabilityRule] = None, describe: Optional[DescribeRule] = None,
                 realtime: Optional[bool] = None, stores: Optional[Mapping[str, str]] = None,
                 lookup: Optional[bool] = None) -> Tool:
        """Register a tool whose JSON schema is given instead of read from a signature
        (one known only at run time: an MCP server's; one a signature can't describe:
        essentials' ``show``). ``func(conn, **arguments)`` (async or not); ``parameters``:
        a JSON Schema object. The flags are those of :meth:`tool`; ``realtime=False``
        keeps it out of realtime voice; ``stores`` and ``lookup``: as for :meth:`tool`. Re-adding a name of this addon replaces that
        tool; :meth:`remove_tool` takes it away.

        Raises:
            ValueError: a bad name, or a name another addon owns.
        """
        if lookup and (confirm or acts_outside):
            raise ValueError(f"{self.name}: lookup=True is for a tool that only reads")
        if not TOOL_NAME.match(name or ""):
            raise ValueError(f"{self.name}: tool name {name!r} must be letters, digits, _ or - (at most 64)")
        existing = _tools.get(name)
        if existing is not None and existing.addon != self.name:
            raise ValueError(f"Tool {name!r} already belongs to the {existing.addon!r} addon")
        params = dict(parameters) if isinstance(parameters, Mapping) else {}
        params.setdefault("type", "object")
        params.setdefault("properties", {})
        schema = {"type": "function", "function": {"name": name, "description": description, "parameters": params}}
        registered = Tool(name=name, addon=self.name, func=func, schema=schema, is_write=bool(confirm or acts_outside),
                          confirm=confirm, acts_outside=bool(acts_outside), needs=(), available=available,
                          untrusted_result=bool(untrusted_result), describe=describe,
                          realtime=None if realtime is None else bool(realtime),
                          stores=dict(stores) if stores is not None else None, lookup=lookup)
        if existing is not None:
            self.tools[self.tools.index(existing)] = registered
        else:
            self.tools.append(registered)
        _tools[name] = registered
        _bump()
        return registered

    def remove_tool(self, name: str) -> None:
        """Take away this addon's tool ``name`` (nothing when it has none)."""
        existing = _tools.get(name)
        if existing is None or existing.addon != self.name:
            return
        self.tools.remove(existing)
        del _tools[name]
        _bump()

    # --- Background work --------------------------------------------------------

    def job(self, *, every: Optional[datetime.timedelta] = None, daily: Optional[str] = None,
            at_start: bool = False, delay: float = 0.0, timeout: float = 600.0,
            name: Optional[str] = None) -> Callable[[F], F]:
        """``async def f(user)`` run for every user who has this addon, each as
        that user (``users.acting_as``), one failing user never stopping the
        next (core/addons/scheduler.py). Exactly one of ``every`` (an interval:
        ``minutes(5)``; a restart waits out what is left of it), ``daily``
        ("HH:MM", local time; once a day, also on the day the server starts after
        that time, never twice on one day across restarts) or ``at_start`` (once,
        when the server starts, or once the addon is enabled when it was
        disabled then). ``delay``: seconds after the start before its
        first pass. ``timeout``: seconds one user's run may take before it is
        cancelled. Each pass writes a heartbeat (:func:`core.addons.scheduler.last_run`)."""
        if sum(bool(x) for x in (every, daily, at_start)) != 1:
            raise ValueError(f"{self.name}: a job takes exactly one of every=, daily=, at_start=")
        if daily is not None and not DAILY.match(daily):
            raise ValueError(f"{self.name}: daily={daily!r} must be HH:MM")
        if every is not None and every.total_seconds() <= 0:
            raise ValueError(f"{self.name}: every= must be positive")
        if timeout <= 0:
            raise ValueError(f"{self.name}: timeout= must be positive")

        def decorator(func: F) -> F:
            _require_async(self.name, "job", func)
            self.jobs.append(Job(self.name, name or func.__name__, func, every=every, daily=daily,
                                 at_start=at_start, delay=delay, timeout=timeout))
            return func
        return decorator

    def service(self, func: F) -> F:
        """``async def f(app)``: a long-running task started once with the
        server (watchers, websockets), restarted with backoff when it ends or raises."""
        _require_async(self.name, "service", func)
        self.services.append(Service(self.name, func.__name__, func))
        return func

    def on(self, event: str) -> Callable[[F], F]:
        """``async def f(user, data)`` called in the background, as ``user``,
        whenever any addon or core emits ``event`` for a user who has this addon
        (core/events.py). A failure is logged."""
        if not EVENT_NAME.match(event):
            raise ValueError(f"{self.name}: event {event!r} must look like <addon>.<thing>.<what happened>")

        def decorator(func: F) -> F:
            _require_async(self.name, "event handler", func)
            self.handlers.append(Handler(self.name, event, func))
            return func
        return decorator

    def channel(self, name: str, *, reaches: Optional[Callable[..., bool]] = None) -> Callable[[F], F]:
        """``async def f(user, message) -> bool``: a delivery channel of
        :func:`core.notify.send` for users who have this addon; True when it
        delivered the message (core/notify.py). ``reaches``: ``def r(user) ->
        bool`` (plain, quick) saying whether it can reach the user right now
        (a phone registered); without it, whenever the addon is theirs.
        ``notify.has_channel`` and the web push routing read it."""
        def decorator(func: F) -> F:
            _require_async(self.name, "channel", func)
            if reaches is not None and inspect.iscoroutinefunction(reaches):
                raise TypeError(f"{self.name}: @addon.channel({name!r}, reaches=) takes a plain function")
            self.channels.append(Channel(self.name, name, func, reaches))
            return func
        return decorator

    def webhook(self, path: str, *, verify: Union[WebhookCheck, Sequence[WebhookCheck]]) -> Callable[[F], F]:
        """``async def f(call: WebhookCall) -> dict | None``: an inbound
        webhook at ``/webhook/<addon>/<path>`` (core/addons/webhooks.py),
        reachable without a Dana token. ``verify``: how the sender proves
        itself, one check or several that must all pass (``hmac_signature``,
        ``shared_secret``, ``url_token``); a per-connection ``url_token``
        webhook answers at ``/webhook/<addon>/<path>/<token>`` and runs as
        that connection's user. ``path``: lower-case words joined by ``/``,
        ``-`` or ``_``. A secret comes from ``server_setting(name)`` (declared
        in ``server_settings=``) or ``credential(name)`` (the connection's,
        with ``url_token`` only). It returns a JSON-able dict (200), an aiohttp
        response, or None (``{"status": "accepted"}``); a failed check is 403."""
        if not WEBHOOK_PATH.match(path or ""):
            raise ValueError(f"{self.name}: webhook path {path!r} must be lower-case words joined by /, - or _")
        checks = checks_of(verify)
        for check in checks:
            secret = getattr(check, "secret", None)
            if secret is not None and secret.kind == "server" and secret.name not in {f.name for f in self.server_settings}:
                raise ValueError(f"{self.name}: webhook {path!r} reads the server setting {secret.name!r}, "
                                 f"which server_settings= does not declare")

        def decorator(func: F) -> F:
            _require_async(self.name, "webhook", func)
            if any(h.kind == "webhook" and h.key == path for h in self.hooks):
                raise ValueError(f"{self.name}: @addon.webhook({path!r}) is declared twice")
            self.hooks.append(Hook(self.name, "webhook", func, path, (("verify", checks),)))
            return func
        return decorator

    def telegram_button(self, func: F) -> F:
        """``async def f(user, key, press: core.notify.ButtonPress)``: one of
        this addon's Telegram buttons (``core.notify.Button(label, addon, key)``,
        sent with ``notify.telegram_send``) was pressed by ``user``, who has the
        addon active; it runs as them. Check that ``key`` is theirs before
        acting, and answer the press (``press.answer``). One per addon."""
        self._once("telegram_button")
        return self._hook("telegram_button")(func)

    # --- Composer hooks (plain functions, see SYNC_HOOKS) ------------------------

    def _hook(self, kind: str, key: str = "", **options: Any) -> Callable[[F], F]:
        def decorator(func: F) -> F:
            if kind in SYNC_HOOKS and inspect.iscoroutinefunction(func):
                raise TypeError(f"{self.name}: @addon.{kind} takes a plain function (composers call it in a "
                                f"worker thread), not {func.__name__!r} (async)")
            if kind not in SYNC_HOOKS and kind not in FLEX_HOOKS:
                _require_async(self.name, kind, func)
            if key and any(h.kind == kind and h.key == key for h in self.hooks):
                raise ValueError(f"{self.name}: @addon.{kind}({key!r}) is declared twice")
            self.hooks.append(Hook(self.name, kind, func, key, tuple(sorted(options.items()))))
            return func
        return decorator

    def now_cards(self, func: Optional[F] = None, *, order: int = 50) -> Any:
        """``def f(user, ctx: NowContext) -> list[Card]``: cards on the Now screen.
        Usable as ``@addon.now_cards`` or ``@addon.now_cards(order=20)``."""
        dec = self._hook("now_cards", order=order)
        return dec(func) if func is not None else dec

    def day_items(self, func: F) -> F:
        """``def f(user, ctx: NowContext) -> list[DayItem]``: items in the Now day strip."""
        return self._hook("day_items")(func)

    def day_past(self, func: F) -> F:
        """``def f(user, ctx: NowContext) -> list[DayItem]``: what happened since ``ctx.since`` (when the
        user's day began), for the "Earlier" part of the day line (docs/day.md): each with its ``at`` and in
        ``fields`` ``by`` (``dana`` when Dana did it) and, when it can be taken back, ``act``
        (``{id, action, label}``, done by ``@addon.now_action``); ``answers``: several of those;
        ``open``: the path inside Dana it opens."""
        return self._hook("day_past")(func)

    def glance(self, func: F) -> F:
        """``def f(user, ctx: NowContext) -> list[Glance]``: short lines to keep at hand on the watch face,
        soonest first, the next train and the ones after it (docs/day.md, "Glances"). Only read what is already
        known: a job fetches."""
        return self._hook("glance")(func)

    def news(self, func: Optional[F] = None, *, rank: int = 50) -> Any:
        """``def f(user, ctx: NewsContext) -> News | None`` (or async): what is new in this addon and what is open in it,
        read when Dana goes over everything a few times a day (docs/looks.md). ``rank``: lower is read first."""
        dec = self._hook("news", rank=rank)
        return dec(func) if func is not None else dec

    def still_true(self, name: str) -> Callable[[F], F]:
        """``async def f(user, key, data) -> bool``: whether the thing of its kind ``name``
        (``Addon(says=)``) said with ``key`` and ``data`` still holds, asked right before something that
        waited is told to the user (docs/speak.md). False: never said. A failure, or no answer within
        some seconds: no message, only shown quietly."""
        if name not in {k.name for k in self.says}:
            raise ValueError(f"{self.name}: @addon.still_true({name!r}): says= declares no such kind")
        return self._hook("still_true", name)

    def removing_user(self, func: F) -> F:
        """``def f(user) -> Iterable[Path]``: the files and folders this addon keeps for ``user`` in the data
        directory (a folder's name must hold their id), deleted once their rows are gone when they are removed from
        Dana. Only what is theirs alone, never a file someone else still uses. A question: it changes nothing, since
        it is also asked only to say what a removal would delete. Asked of every addon, also one turned off."""
        return self._hook("removing_user")(func)

    def user_leaves(self, func: F) -> F:
        """``def f(user, conn) -> None``: ``user`` is being removed from Dana. On ``conn``, the transaction that
        removes them (no commit, no other connection), clear what points at theirs from others' rows; their own go by
        themselves (``ON DELETE CASCADE``), their files with ``@addon.removing_user``. Told to every addon, also one
        turned off."""
        return self._hook("user_leaves")(func)

    def now_action(self, prefix: str) -> Callable[[F], F]:
        """``async def f(user, ref, action, args, now) -> dict``: acting on this
        addon's Now cards whose id is ``<prefix>:<ref>`` (``POST /api/now/act``);
        raise ``core.cards.ActError`` to refuse, return ``core.cards.result(...)``.
        The user must have this addon (403 ``not_connected`` otherwise)."""
        return self._hook("now_action", prefix)

    def briefing(self, key: str, *, counts: Sequence[str] = (), default: Any = _MISSING,
                 rank: int = 50) -> Callable[[F], F]:
        """``def f(user, ctx: BriefingContext) -> Section | None`` (or async): this addon's
        section of the morning briefing, stored under ``key`` in the briefing's
        data (unique across addons). ``counts``: the keys of ``Section.counts``
        it may give the briefing's push (unique across addons; others are dropped).
        ``default``: stored under ``key`` when the addon is not active for a user
        or returns None. ``rank``: orders plain-briefing points (lower first)."""
        if not key:
            raise ValueError(f"{self.name}: @addon.briefing needs a section key")
        opts: Dict[str, Any] = {"counts": tuple(counts), "rank": rank}
        if default is not _MISSING:
            opts["has_default"] = True
            opts["default"] = default
        return self._hook("briefing", key, **opts)

    def search(self, func: F) -> F:
        """``def f(user, query, limit) -> list[Hit]``: at most ``limit`` results in
        the global search (``core.addons.helpers.match_score`` / ``like_pattern`` help match)."""
        return self._hook("search")(func)

    def selfcheck(self, key: str, label: str, *, server: bool = False, after: str = "") -> Callable[[F], F]:
        """``def f(user, now) -> Check``: a line of the self-checks
        (``/api/checks``) for users who have this addon; ``server=True``: a check
        of the server itself, shown to users who may see everyone instead.
        ``after``: the check it is listed after (default: at the end)."""
        return self._hook("selfcheck", key, label=label, server=server, after=after)

    def fix(self, key: str) -> Callable[[F], F]:
        """``async def f(user, action) -> str``: carries out the server action
        a failing check ``key`` of this addon offers (its ``Check.fix`` is
        ``Fix.run(action, label)``) for ``user``, who pressed its button;
        returns the result's words. Raise ``ValueError`` to refuse (the client
        shows the message). Only called while that check fails for that user
        and offers ``action``."""
        return self._hook("fix", key)

    def context(self, kind: str) -> Callable[[F], F]:
        """``def f(user, ref_id, req: ContextRequest) -> str | None``: the agent's
        context for a chat opened from this addon's item of ``kind``."""
        return self._hook("context", kind)

    def context_card(self, kind: str) -> Callable[[F], F]:
        """``def f(user, ref_id) -> dict``: the card attached to a chat opened
        from this addon's item of ``kind``; raise LookupError when it is not theirs."""
        return self._hook("context_card", kind)

    def context_block(self, kind: str) -> Callable[[F], F]:
        """``def f(user, ref_id) -> str``: a plain description of this addon's
        item of ``kind`` for another addon's context prompt (e.g. a task's source call)."""
        return self._hook("context_block", kind)

    def demo(self, func: F) -> F:
        """``def f(user, ctx: DemoContext) -> int``: write this addon's sample
        data for ``user``, a member of the demo household (core/demo.py), and
        return how many rows it wrote. Only into tables whose rows go with the
        user (``user_id ... ON DELETE CASCADE``, or rows of such rows): removing
        the demo deletes its users, and nothing else is cleaned up. Never
        through the model or an outside service."""
        return self._hook("demo")(func)

    def widget(self, key: str, *, title: str, script: str, sizes: Sequence[str] = DEFAULT_WIDGET_SIZES,
               settings: Sequence[Field] = (), description: str = "", icon: str = "",
               refresh: int = 60, choices: Optional[Mapping[str, Callable[..., Any]]] = None,
               multiple: Sequence[str] = ()) -> Callable[[F], F]:
        """``def f(user, ctx: WidgetContext) -> dict`` (or async): the data of this
        addon's dashboard widget ``key`` (unique across addons) for ``user``, as
        JSON. Offered on the dashboards of users who have the addon; on one of a
        user who does not, it answers ``not_connected``. ``script``: the file of
        the addon's ``web/`` folder that draws it, registering with
        ``Dana.widget(key, …)`` (static/dana.js). ``sizes``: the sizes it can be
        drawn at, of ``small`` / ``medium`` / ``large`` / ``wide`` (the first is
        its default). ``settings``: what each placed widget lets the user choose
        (:class:`Field`; values are text, the default used while one is
        empty). ``refresh``: seconds between its data refreshes on a dashboard
        (0: only when the page loads or its script asks). ``choices``: for a
        setting, ``f(user)`` (or async) listing the values to pick from,
        ``[{"value", "label"}]`` (the user's cameras, their lights…): the editor
        and Dana offer those instead of a text box. ``multiple``: the settings
        that take several of their choices (stored separated by commas)."""
        owner = f"{self.name}: @addon.widget({key!r})"
        if not WIDGET_KEY.match(key or ""):
            raise ValueError(f"{owner}: the key must be lower-case letters, digits and _, starting with a letter")
        if not title or len(title) > MAX_LABEL:
            raise ValueError(f"{owner}: title must be words, up to {MAX_LABEL} characters")
        _short(owner, "description", description, MAX_LINE)
        if not WIDGET_SCRIPT.match(script or ""):
            raise ValueError(f"{owner}: script must be a .js file of its web/ folder (\"widget.js\")")
        if isinstance(sizes, str) or not sizes or len(set(sizes)) != len(sizes) \
                or any(s not in WIDGET_SIZES for s in sizes):
            raise ValueError(f"{owner}: sizes must name some of {WIDGET_SIZES}, each once")
        if isinstance(settings, Field) or not all(isinstance(f, Field) for f in settings):
            raise TypeError(f"{owner}: settings= takes a tuple of Field")
        names = [f.name for f in settings]
        if len(set(names)) != len(names) or len(names) > MAX_WIDGET_SETTINGS:
            raise ValueError(f"{owner}: settings must have distinct names, at most {MAX_WIDGET_SETTINGS}")
        if any(f.type != TEXT for f in settings):
            raise ValueError(f"{owner}: a widget setting is plain text (type TEXT)")
        if icon and not ICON.match(icon):
            raise ValueError(f"{owner}: icon {icon!r} must be a Lucide icon name")
        if not isinstance(refresh, int) or refresh < 0 or 0 < refresh < 10:
            raise ValueError(f"{owner}: refresh is 0 or at least 10 seconds")
        choices = dict(choices or {})
        if any(n not in names or not callable(f) for n, f in choices.items()) \
                or isinstance(multiple, str) or any(n not in choices for n in multiple):
            raise ValueError(f"{owner}: choices maps settings it declares to functions; multiple names some of them")
        return self._hook("widget", key, title=title, script=script, sizes=tuple(sizes), settings=tuple(settings),
                          description=description, icon=icon, refresh=refresh,
                          choices=tuple(choices.items()), multiple=tuple(multiple))

    def provide(self, key: str, *, rank: int = 50, source: str = "", label: str = "") -> Callable[[F], F]:
        """Register a named capability ``key`` (sync or async) that core composers
        look up through :func:`core.addons.registry.providers` without importing the addon.

        Several addons may provide the same key: they come ranked, lower
        ``rank`` first (ties in the fixed addon order), and a caller takes the
        first that answers (:func:`core.addons.registry.answer`). ``source`` /
        ``label``: who answers, when the key is a signal's (core/signals.py:
        ``"phone"`` / ``"Dana's phone app"``); default the addon's name and title."""
        if not key:
            raise ValueError(f"{self.name}: @addon.provide needs a key")
        if source and not re.match(r"^[a-z][a-z0-9_]*$", source):
            raise ValueError(f"{self.name}: @addon.provide source {source!r} must be lower case letters, digits, _")
        _short(self.name, "a provider label", label, MAX_LABEL)
        return self._hook("provide", key, rank=int(rank), source=source or self.name, label=label or self.title)


    # --- Screens (core/screens.py, docs/screens.md) -------------------------------

    def screen(self, id: str, *, title: str, icon: str = "", description: str = "", order: int = 100,
               nav: bool = True, web: Optional[bool] = None, refresh: int = 0) -> Callable[[F], F]:
        """``def f(user, ctx: screens.ScreenContext) -> screens.Screen`` (or async):
        a screen of this addon that Dana's phone app and web app draw
        (``from core import screens``; server/docs/screens.md): header, sections
        of rows, a small form, buttons calling its ``@addon.screen_action`` or
        its own tools. ``id``: unique within the addon. ``nav``: listed in the
        Library of both (False: opened only from another of its screens,
        ``screens.Open``), with ``title``, ``icon`` (one of ``core.live.ICONS``),
        ``description`` (one line) and ``order``. ``web=False``: the web's
        Library leaves it out, because a page of the addon (``web=(Page(…),)``)
        already shows the same thing there; its links still open it. Not said:
        left out when a page of the addon has the same name in the navigation.
        ``refresh``: seconds between reloads while it is on screen (0: when
        opened and after an action). Only for users who have the addon active."""
        owner = f"{self.name}: @addon.screen({id!r})"
        from core import screens  # core.screens imports this module
        screens.check_screen_declaration(owner, id, title, icon, description, refresh)
        return self._hook("screen", id, title=title, icon=icon, description=description, order=int(order),
                          nav=bool(nav), web=web, refresh=refresh)

    def screen_action(self, name: str) -> Callable[[F], F]:
        """``async def f(user, args) -> screens.Done | str | None``: a button of
        this addon's screens (``screens.Action(label, action=name, args=...)``)
        was pressed, as ``user`` (``args``: the action's, plus a form's values;
        they come from the client, so check them). Return ``screens.Done``
        (message, ``undo`` id, a screen to ``open``), a message or None; raise
        ``screens.Refused(message, status)`` (or ``ValueError``) to refuse. The
        screen is drawn again after it. Only for users who have the addon active."""
        from core import screens
        if not screens.ACTION_NAME.match(name or ""):
            raise ValueError(f"{self.name}: @addon.screen_action({name!r}): lower-case letters, digits and _")
        return self._hook("screen_action", name)

    # --- Sessions it owns -----------------------------------------------------------

    def sessions(self, prefix: str) -> Callable[[Any], Any]:
        """Own every session whose id starts with ``prefix`` (``"job-"``: lower-case letters,
        digits and ``_``, ending with ``-``; unique across addons), for users who have this addon
        active. Decorates a :class:`~core.addons.hooks.SessionOwner` subclass (instantiated once)
        or instance (``from core.addons import SessionOwner``; docs/jobs.md, "Core pieces"):

        - ``why(user, session_id) -> action_log.Why | None``: what every run there is for in
          "What Dana did" (its writes, approvals and resumed calls);
        - ``push(user, run, data) -> dict | None``: the run's follow-up push (``dana_reply``; set
          ``open`` / ``title``; None sends nothing). Runs there always follow up;
        - ``async finished(user, run)``: after every run there ends, whoever started it;
        - ``before_message(user, session_id, text)``: before a user's own message starts a run there;
        - ``protected`` (``DELETE /api/sessions/<id>`` refuses), ``tools`` (this addon's tools from
          the first turn), ``now`` (False: core's approval card leaves the sessions out)."""
        if not isinstance(prefix, str) or not SESSION_PREFIX.match(prefix):
            raise ValueError(f"{self.name}: @addon.sessions({prefix!r}): lower-case letters, digits and _, ending with -")

        def decorator(owner: Any) -> Any:
            instance = owner() if isinstance(owner, type) else owner
            if not isinstance(instance, SessionOwner):
                raise TypeError(f"{self.name}: @addon.sessions({prefix!r}) takes a SessionOwner subclass or instance")
            if not inspect.iscoroutinefunction(instance.finished):
                raise TypeError(f"{self.name}: a SessionOwner's finished must be async")
            if any(h.kind == "sessions" for h in self.hooks):
                raise ValueError(f"{self.name}: @addon.sessions is declared twice (one per addon)")
            self.hooks.append(Hook(self.name, "sessions", instance, prefix))
            return owner
        return decorator

    # --- Live activities (core/live.py, docs/live.md) -----------------------------

    def _once(self, kind: str) -> None:
        if any(h.kind == kind for h in self.hooks):
            raise ValueError(f"{self.name}: @addon.{kind} is declared twice (one per addon)")

    def live_refresh(self, *, every: int = 60) -> Callable[[F], F]:
        """``async def f(user, current: live.Current) -> live.HookResult``: keeps
        this addon's running live activities current (``from core import live``,
        server/docs/live.md). Dana calls it for each of them, as their user and
        only while the addon is active for them, when it is due: at the
        activity's ``refresh_at`` when it set one later than the last call, else
        ``every`` seconds (at least 5) after the last call or the start. An
        ``Activity`` updates it (one that changes nothing on the wire is
        dropped), ``live.END`` ends it, None leaves it as it is. A failure (or
        a call over 30 s) is logged and never ends it; each call runs on its
        own, never two at once for one activity, so a slow one holds up no
        other. One per addon."""
        if isinstance(every, bool) or not isinstance(every, (int, float)) or every < MIN_LIVE_EVERY:
            raise ValueError(f"{self.name}: @addon.live_refresh(every=) is seconds, at least {MIN_LIVE_EVERY}")

        def decorator(func: F) -> F:
            self._once("live_refresh")
            return self._hook("live_refresh", every=every)(func)
        return decorator

    def live_action(self, func: F) -> F:
        """``async def f(user, current: live.Current, action, choice) -> live.HookResult``:
        a person acted on one of this addon's live activities (the
        ``/api/live/{id}`` routes: act, select, stop). ``live.HookResult`` is a
        ``live.Activity`` (update it), ``live.END`` (end it) or None (leave it).
        ``action`` is a ``server`` :class:`~core.live.Action`'s id (``choice``:
        the choice it was pressed on), ``"select"`` once Dana stored a new
        selection (``choice``: its key), or ``"stop"`` once Dana ended the
        activity (clean up your own rows; the return value is ignored). A
        failure is logged. One per addon; only for users who have the addon active."""
        self._once("live_action")
        return self._hook("live_action")(func)


def _require_async(addon: str, what: str, func: Callable[..., Any]) -> None:
    if not inspect.iscoroutinefunction(func):
        raise TypeError(f"{addon}: a {what} must be an async function ({func.__name__!r} is not)")


def set_order(order: Sequence[str]) -> None:
    """Fix the addon order: every declared addon, each once.

    Raises:
        ValueError: ``order`` misses a declared addon, repeats one or names an unknown one.
    """
    global _order
    if len(set(order)) != len(order) or set(order) != set(_addons):
        raise ValueError(f"The addon order {list(order)} must list each declared addon once: {sorted(_addons)}")
    _order = tuple(order)
    _bump()


def forget(name: str) -> None:
    """Remove a declared addon and its tools (the loader, for a site or
    installed addon that failed to load after declaring itself)."""
    addon = _addons.pop(name, None)
    if addon is None:
        return
    for t in addon.tools:
        if _tools.get(t.name) is t:
            del _tools[t.name]
    global _order
    _order = tuple(n for n in _order if n != name)
    _bump()


def all_addons() -> List[Addon]:
    """Every declared addon, in the fixed order."""
    rank = {k: i for i, k in enumerate(_order)}
    declared = list(_addons)
    return sorted(_addons.values(), key=lambda k: (rank.get(k.name, len(rank)), declared.index(k.name)))


def get_addon(name: str) -> Addon:
    """The addon called ``name``.

    Raises:
        KeyError: no such addon.
    """
    try:
        return _addons[name]
    except KeyError:
        raise KeyError(f"Unknown addon {name!r}") from None


def find_tool(name: str) -> Optional[Tool]:
    return _tools.get(name)


def all_tools() -> List[Tool]:
    """Every tool of every addon, in the fixed order."""
    return [t for k in all_addons() for t in k.tools]


def _check_stores(tool_name: str, stores: Mapping[str, str], schema: Mapping[str, Any]) -> None:
    """Refuse ``stores=`` that is not a mapping of the tool's parameters to places.

    Raises:
        ValueError: a malformed place, or a name that is no parameter of the tool.
    """
    from core.addons import marks
    marks.parse_stores(tool_name, stores)
    known = ((schema.get("function") or {}).get("parameters") or {}).get("properties") or {}
    unknown = [k for k in stores if k not in known]
    if unknown:
        raise ValueError(f"Tool {tool_name!r}: stores names no parameter of it: {', '.join(unknown)}")


def _check_connector(tool_name: str, connector: Connector, schema: Mapping[str, Any]) -> None:
    """Refuse a connector name core's own connector tools or another tool's connector already has,
    and ``params`` naming a parameter the tool does not take.

    Raises:
        ValueError: the name is taken, or a parameter is unknown.
    """
    known = ((schema.get("function") or {}).get("parameters") or {}).get("properties") or {}
    unknown = [k for k in connector.params or {} if k not in known]
    unknown += [k for k in connector.stores or {} if k not in known]
    if unknown:
        raise ValueError(f"Tool {tool_name!r}: Connector params or stores names no parameter of it: "
                         f"{', '.join(unknown)}")
    if connector.name in CONNECTOR_CORE_TOOLS:
        raise ValueError(f"Tool {tool_name!r}: connector name {connector.name!r} is one of core's own connector tools")
    for other in _tools.values():
        if other.name != tool_name and other.connector is not None and other.connector.name == connector.name:
            raise ValueError(f"Tool {tool_name!r}: connector name {connector.name!r} is already {other.name!r}'s "
                             f"({other.addon})")


def connector_tool(name: str) -> Optional[Tool]:
    """The tool marked for the connector under ``name`` (its :class:`Connector` name), or None."""
    return next((t for t in _tools.values() if t.connector is not None and t.connector.name == name), None)


def needs_problem(addon: Addon, known: Collection[str]) -> Optional[str]:
    """Why ``addon``'s tools or prompt parts cannot be used (one ``needs`` an
    addon not in ``known``), or None."""
    for t in addon.tools:
        unknown = [k for k in t.needs if k not in known]
        if unknown:
            return f"tool {t.name!r} needs {', '.join(unknown)}, which is not loaded"
    for part in addon.prompt_parts:
        unknown = [n for n in part.needs if n not in known]
        if unknown:
            return f"a prompt part needs {', '.join(unknown)}, which is not loaded"
    return None


def key_clash(addon: Addon, others: Sequence[Addon]) -> Optional[str]:
    """Why ``addon`` cannot load next to ``others`` (the addons already loaded):
    it declares a page id, a keyed hook (:data:`KEYED_HOOKS`) key or a briefing
    count key another addon has; None when every key is its own."""
    pages = {p.id: o.name for o in others for p in o.web}
    for p in addon.web:
        if p.id in pages:
            return f"the page id {p.id!r} is already the {pages[p.id]} addon's"
    taken = {(h.kind, h.key): o.name for o in others for h in o.hooks if h.kind in KEYED_HOOKS}
    counts = {c: o.name for o in others for h in o.hooks if h.kind == "briefing" for c in h.option("counts", ())}
    for h in addon.hooks:
        if h.kind in KEYED_HOOKS and (h.kind, h.key) in taken:
            return f"@addon.{h.kind}({h.key!r}) is already declared by the {taken[(h.kind, h.key)]} addon"
        if h.kind == "briefing":
            for c in h.option("counts", ()):
                if c in counts:
                    return f"the briefing count {c!r} is already declared by the {counts[c]} addon"
    return None


def check_values(addon: Addon, credentials: Optional[Mapping[str, Any]],
                 settings: Optional[Mapping[str, Any]]) -> None:
    """Refuse credential / setting names the addon does not declare.

    Raises:
        ValueError: an unknown name.
    """
    for label, given, declared in (("credential", credentials, addon.credentials),
                                   ("setting", settings, addon.settings)):
        names = {f.name for f in declared}
        unknown = sorted(set(given or {}) - names)
        if unknown:
            raise ValueError(f"The {addon.name} addon has no {label} {', '.join(unknown)}"
                             f" (known: {', '.join(sorted(names)) or 'none'})")
