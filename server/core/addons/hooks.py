"""The types an addon declares and its hooks return (../docs/addons.md, "The
manifest"; docs/writing-an-addon.md). Plain data: nothing here imports the
rest of the app.

Manifest values: :class:`Page` / :class:`Nav` (a page in the web app),
:class:`Worker` (a sidecar), :class:`LlmJob` (an LLM purpose),
:class:`Need` (what running it takes) / :class:`Touches` (what it may touch),
:class:`EventType` (an event it emits, for the catalog), and the schedule helpers :func:`minutes` / :func:`hours` for ``@addon.job(every=)``.

What hooks get besides the user: :class:`NowContext`, :class:`BriefingContext`,
:class:`ContextRequest`, :class:`DemoContext`, :class:`WidgetContext`. What they return (``to_json()`` gives a payload):

- :class:`Card` — a card on the Now screen (``@addon.now_cards``);
- :class:`DayItem` — an item in the Now screen's day strip (``@addon.day_items``);
- :class:`Section` — a part of the morning briefing (``@addon.briefing``) or the weekly review (``@addon.review``);
- :class:`Hit` — a result of the global search (``@addon.search``);
- :class:`StyleSource` / :class:`StyleItem` — the user's own messages for "How you write" (``style_source``), and
  :class:`DraftAsk` → :class:`Draft` of :class:`DraftOption` for text written as them (``write_as_user``);
- :class:`Check` — a line of the self-checks (``@addon.selfcheck``), with an optional :class:`Fix`;
- :class:`Approval` — the Approve card of a tool call (``@addon.tool(describe=)``).

What the framework keeps per hook registration: :class:`Job`,
:class:`Service`, :class:`Handler`, :class:`Channel`, :class:`Hook`.
"""

import base64
import contextlib
import contextvars
import datetime
import hashlib
import hmac
import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

# --- Manifest values ----------------------------------------------------------------


@dataclass(frozen=True)
class Nav:
    """The addon's entry in the web app's navigation: ``order`` places it
    among the others, ``primary`` asks for a place in the default navigation
    bar (Chat and up to three such pages; each user may choose their own:
    docs/web-design.md, "Navigation"). ``text``: a few words under it in the
    Library, for a name that does not explain itself."""
    label: str
    icon: str = ""
    order: int = 100
    primary: bool = False
    text: str = ""


# The web app's own screens: no addon page may take one of these ids (static/app-nav.js, CORE_SCREENS).
CORE_SCREENS = ("now", "chat", "settings", "attention", "actions", "addons", "devices", "connector", "household",
                "usage", "debug", "review", "briefing", "more", "screens")
PAGE_ID = re.compile(r"^[a-z][a-z0-9_-]*$")


@dataclass(frozen=True)
class Page:
    """A page of the addon in the web app: ``id`` names the screen (its
    ``#panel-<id>`` element, ``/<id>`` and ``#<id>`` open it; unique across
    addons, not a core screen's), ``panel`` (JavaScript) and ``style`` (CSS)
    are paths inside the addon's ``web/`` folder, served at
    ``/addons/<name>/web/`` and listed by ``GET /api/addons``
    (core/addons_api.py); ``nav`` puts a button in the navigation (None: the
    page opens only from a link or another page). ``watch``: tools of the
    addon whose running steps this page shows live (the chat's step line
    offers "Watch", opening this page with ``{tool, args}``: the browser's
    ``browse``)."""
    id: str
    panel: str
    style: str = ""
    nav: Optional[Nav] = None
    watch: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not PAGE_ID.match(self.id):
            raise ValueError(f"Page id {self.id!r}: lowercase letters, digits, _ or -, starting with a letter")
        if self.id in CORE_SCREENS:
            raise ValueError(f"Page id {self.id!r} is a core screen's")
        if not self.panel:
            raise ValueError(f"Page {self.id!r} needs its panel script")
        if not isinstance(self.watch, tuple) or not all(isinstance(t, str) and t for t in self.watch):
            raise ValueError(f"Page {self.id!r}: watch is a tuple of tool names: watch=(\"browse\",)")


@dataclass(frozen=True)
class Worker:
    """A sidecar process next to Dana: the port it listens on and the env
    variable that tells Dana its URL. ``image``: the published image it runs
    (``ghcr.io/<owner>/<name>``, the addon's repository building it from its
    ``worker/`` folder; a tag of its own, else ``bin/deploy`` pins it to the
    commit the addon was installed at, so an addon installed from a folder
    names a tag); empty: nothing is published, the ``worker/`` folder (a
    ``Dockerfile``) is built where it runs (``bin/dana addons dev``, your own
    compose file). ``compose.yaml`` runs it under a profile named after the
    addon (docs/operations.md, "Workers")."""
    port: int
    url_env: str
    image: str = ""


# What a Need can be: a server env value, an account at a service, hardware or a server you run, the
# Dana phone app, a place it only works in, another addon.
ENV, ACCOUNT, HARDWARE, APP, REGION, ADDON = "env", "account", "hardware", "app", "region", "addon"
NEED_KINDS = (ENV, ACCOUNT, HARDWARE, APP, REGION, ADDON)
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
ADDON_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
MAX_WHAT = 80
MAX_WHY = 160
MAX_HOST = 80


def _line(owner: str, what: str, text: Any, limit: int) -> None:
    """Refuse ``text`` unless it is one short line of words."""
    if not isinstance(text, str) or not text.strip() or "\n" in text:
        raise ValueError(f"{owner}: {what} must be one line of words")
    if len(text) > limit:
        raise ValueError(f"{owner}: {what} is {len(text)} characters; keep it to {limit}")


@dataclass(frozen=True)
class Need:
    """Something the addon needs from whoever runs it, shown before it is
    turned on (the Addons page, ``bin/dana addons table``, the README).

    ``kind`` is one of :data:`NEED_KINDS`: ``env`` (``what`` is the env
    variable, ``GOOGLE_CLIENT_ID``), ``account`` (an account at a service),
    ``hardware`` (a device, or a server you run: Home Assistant, WAHA),
    ``app`` (the Dana Android app), ``region`` (where it works at all: a
    country), ``addon`` (``what`` is the other addon's name). Other kinds'
    ``what`` is a phrase that reads inside a sentence ("a Google account").
    ``why`` says in one line what it is for. ``optional``: the addon works without it, with
    less. A required ``addon`` need is loaded first and must be on for the
    addon to work (``Addon.depends``)."""
    kind: str
    what: str
    why: str
    optional: bool = False

    def __post_init__(self) -> None:
        owner = f"Need({self.kind!r}, {self.what!r})"
        if self.kind not in NEED_KINDS:
            raise ValueError(f"{owner}: kind must be one of {', '.join(NEED_KINDS)}")
        _line(owner, "what", self.what, MAX_WHAT)
        _line(owner, "why", self.why, MAX_WHY)
        if self.kind == ENV and not ENV_NAME.match(self.what):
            raise ValueError(f"{owner}: an env need names the variable (upper case, digits, _)")
        if self.kind == ADDON and not ADDON_NAME.match(self.what):
            raise ValueError(f"{owner}: an addon need names the addon (lower case, digits, _)")

    def to_json(self) -> Dict[str, Any]:
        return {"kind": self.kind, "what": self.what, "why": self.why, "optional": self.optional}


@dataclass(frozen=True)
class Touches:
    """What the addon may touch beyond Dana's own data, shown before it is
    turned on and before it is installed: the network ``hosts`` it contacts
    (a domain, or words for an address the user gives: "your Home Assistant
    server"), whether it ``acts_outside`` (sends messages or mail, changes
    things at a service or on devices for the user), whether it
    ``stores_credentials`` (passwords, tokens, sign-ins; encrypted), and the
    other addons whose data it ``reads``. A declaration, not a sandbox: every
    addon runs with the server's full access (SECURITY.md). Installing or
    updating an addon whose touches grew asks the admin again
    (core/addons/install.py)."""
    hosts: Tuple[str, ...] = ()
    acts_outside: bool = False
    stores_credentials: bool = False
    reads: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for what, items in (("hosts", self.hosts), ("reads", self.reads)):
            if not isinstance(items, tuple):
                raise ValueError(f"Touches: {what} must be a tuple of strings: {what}=(\"...\",)")
            if len(set(items)) != len(items):
                raise ValueError(f"Touches: {what} names one twice")
        for host in self.hosts:
            _line("Touches", "a host", host, MAX_HOST)
        for name in self.reads:
            if not isinstance(name, str) or not ADDON_NAME.match(name):
                raise ValueError(f"Touches: reads names addons (lower case, digits, _), not {name!r}")
        for what in ("acts_outside", "stores_credentials"):
            if not isinstance(getattr(self, what), bool):
                raise ValueError(f"Touches: {what} must be True or False")

    @property
    def empty(self) -> bool:
        """It touches nothing beyond Dana's own data."""
        return not (self.hosts or self.acts_outside or self.stores_credentials or self.reads)

    def added_since(self, before: "Touches") -> "Touches":
        """What this declares that ``before`` did not (empty: nothing new)."""
        return Touches(hosts=tuple(h for h in self.hosts if h not in before.hosts),
                       acts_outside=self.acts_outside and not before.acts_outside,
                       stores_credentials=self.stores_credentials and not before.stores_credentials,
                       reads=tuple(r for r in self.reads if r not in before.reads))

    def to_json(self) -> Dict[str, Any]:
        return {"hosts": list(self.hosts), "acts_outside": self.acts_outside,
                "stores_credentials": self.stores_credentials, "reads": list(self.reads)}

    @classmethod
    def from_json(cls, data: Any) -> "Touches":
        """The touches a payload gives (``to_json``'s shape; missing keys: none).

        Raises:
            ValueError: not that shape.
        """
        if not isinstance(data, dict):
            raise ValueError("touches must be an object: {hosts, acts_outside, stores_credentials, reads}")
        unknown = sorted(set(data) - {"hosts", "acts_outside", "stores_credentials", "reads"})
        if unknown:
            raise ValueError(f"touches has no {unknown[0]!r}")
        hosts, reads = data.get("hosts", []), data.get("reads", [])
        if not isinstance(hosts, list) or not isinstance(reads, list):
            raise ValueError("touches: hosts and reads must be lists")
        return cls(hosts=tuple(hosts), acts_outside=data.get("acts_outside", False),
                   stores_credentials=data.get("stores_credentials", False), reads=tuple(reads))


@dataclass(frozen=True)
class LlmJob:
    """An LLM purpose of the addon: its default model profile (``fast`` /
    ``balanced`` / ``deep``), how the Usage screen names it ("" = from the
    purpose's name), and whether it is ``background`` work Dana does on its
    own (the monthly budget pauses it; core/budget.py) rather than something a
    person asked for, and how hard the model thinks (``effort``: ``low`` /
    ``medium`` / ``high``; "" = ``low`` for background work, else the
    model's default; core/purposes.py)."""
    profile: str
    label: str = ""
    background: bool = False
    effort: str = ""


def minutes(n: float) -> datetime.timedelta:
    """``@addon.job(every=minutes(5))``."""
    return datetime.timedelta(minutes=n)


def hours(n: float) -> datetime.timedelta:
    """``@addon.job(every=hours(6))``."""
    return datetime.timedelta(hours=n)


# An event's name: ``<addon>.<thing>.<what happened>`` (core's start with ``core.``).
EVENT_NAME = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+\.[a-z0-9_]+$")
MAX_ABOUT = 200
# One past event: when it happened (aware) and its data, the shape it is emitted with.
PastEvent = Tuple[datetime.datetime, Dict[str, Any]]


class NeedsUser(ValueError):
    """What a watch asks for lacks something only the user can give (:class:`Follow`'s ``check``); said to them as it is."""


@dataclass(frozen=True)
class Follow:
    """How a watch is set up on an event Dana finds out by going to look (a web page), not by being told:
    every trigger on the event names what to look at.

    ``field``: the event's field that says what is looked at (the page's address). The add-on reads which values the
    active watches name from ``core.events.interest``. ``days``: how long such a watch lasts unless the user said.
    ``check(trigger, words)``: puts the trigger right in place, or returns what is wrong with it, for the watch
    builder; ``words`` is what the user asked (None for a spec edited by hand); raises :class:`NeedsUser` when they
    must say more. Pure. ``start(user, trigger)``: async, asked when a watch on it starts (made, changed, turned on
    again); may change the trigger; returns one plain sentence worth telling the user, or ""; raises ``ValueError`` in
    plain words when it can not be followed. ``looked(user, value)``: when Dana last looked at it (ISO 8601), or None;
    sync, one query."""
    field: str
    days: int
    check: Callable[[Dict[str, Any], Optional[str]], str]
    start: Callable[[Any, Dict[str, Any]], Awaitable[str]]
    looked: Callable[[Any, str], Optional[str]]


@dataclass(frozen=True)
class EventType:
    """An event an addon (``Addon(events=)``) or core (``core.events.CORE_EVENTS``)
    emits, for the event catalog (``core.addons.registry.event_types``): its
    ``name``, what it means in one sentence (``about``), its data keys with a
    description each (units, allowed values) in ``fields``, and ``history``:
    ``history(user, since)`` gives this user's past events of this type since
    ``since`` (aware), oldest first, with the same data as emitted (dry runs);
    sync, one cheap query, scoped to the user. None: no history. ``values``:
    ``values(user)`` gives the known real values of some fields
    (``{field: ["value", "value (what it is)", ...]}``, most relevant first; the
    text before `` (`` is the value), e.g. the user's entity ids: shown to the
    model that writes watches, and a field listed there is a closed set (an
    ``eq`` / ``in`` condition naming another value is refused); sync, cheap
    (no network), scoped to the user. None: none known. ``lookup``:
    ``lookup(user, id)`` gives the data of this user's one event with that id
    (the id field the event carries: a notification's, a call's, a
    transaction's), as emitted, or None when it is not theirs or gone ("Watch
    this" builds follow-up watches from it); sync, one query. None: events of
    this type cannot be looked up. ``measured``: every field is Dana's own
    measurement (a time, a distance, in or out of the car) or the user's own
    name for a place, so the user's own watch that fires on it is not a turn
    that read others' words (docs/watches.md, "What Dana measured itself"). Core's and Dana's
    own add-ons' only: an installed add-on that sets it is not loaded
    (``core.addons.loader``). ``follow``: for an event Dana goes to look
    for herself, how a watch on it is set up (:class:`Follow`)."""
    name: str
    about: str
    fields: Dict[str, str]
    # history(user: core.users.User, since) (typed Any here: this module imports nothing of the app).
    history: Optional[Callable[[Any, datetime.datetime], Iterable[PastEvent]]] = None
    # values(user: core.users.User) -> {field: [known value, ...]}.
    values: Optional[Callable[[Any], Dict[str, List[str]]]] = None
    # lookup(user: core.users.User, event id) -> the event's data, or None.
    lookup: Optional[Callable[[Any, str], Optional[Dict[str, Any]]]] = None
    measured: bool = False
    follow: Optional[Follow] = None

    def __post_init__(self) -> None:
        owner = f"EventType({self.name!r})"
        if not isinstance(self.name, str) or not EVENT_NAME.match(self.name):
            raise ValueError(f"{owner}: the name must look like <addon>.<thing>.<what happened>")
        _line(owner, "about", self.about, MAX_ABOUT)
        if not isinstance(self.fields, dict) or not all(
                isinstance(k, str) and k and isinstance(v, str) and v.strip() for k, v in self.fields.items()):
            raise ValueError(f"{owner}: fields maps each data key to its description")
        if self.history is not None and not callable(self.history):
            raise ValueError(f"{owner}: history must be a function of (user, since)")
        if self.values is not None and not callable(self.values):
            raise ValueError(f"{owner}: values must be a function of (user)")
        if self.lookup is not None and not callable(self.lookup):
            raise ValueError(f"{owner}: lookup must be a function of (user, event id)")
        if self.follow is not None and self.follow.field not in self.fields:
            raise ValueError(f"{owner}: follow names the field {self.follow.field!r}, which the event does not have")

    def to_json(self) -> Dict[str, Any]:
        return {"name": self.name, "about": self.about, "fields": dict(self.fields)}


# --- Registrations ------------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    """``@addon.job``: ``func(user)`` run for every user who has the addon,
    either ``every`` interval, ``daily`` at "HH:MM" local time, or once at start."""
    addon: str
    name: str
    func: Callable[..., Any]
    every: Optional[datetime.timedelta] = None
    daily: Optional[str] = None
    at_start: bool = False
    # Seconds to wait after the server starts before the first pass.
    delay: float = 0.0
    # Seconds one user's run may take before it is cancelled (logged as failed for that user).
    timeout: float = 600.0

    @property
    def key(self) -> str:
        return f"{self.addon}.{self.name}"


@dataclass(frozen=True)
class Service:
    """``@addon.service``: ``func(app)`` started once with the server, restarted with backoff."""
    addon: str
    name: str
    func: Callable[..., Any]

    @property
    def key(self) -> str:
        return f"{self.addon}.{self.name}"


@dataclass(frozen=True)
class Handler:
    """``@addon.on(event)``: ``func(user, data)`` called in the background when ``event`` is emitted."""
    addon: str
    event: str
    func: Callable[..., Any]


@dataclass(frozen=True)
class Channel:
    """``@addon.channel(name, reaches=)``: ``func(user, message) -> bool`` delivering a :func:`core.notify.send`;
    ``reaches(user) -> bool`` (sync, optional) says whether it can reach the user now (None: whenever the addon
    is theirs)."""
    addon: str
    name: str
    func: Callable[..., Any]
    reaches: Optional[Callable[..., bool]] = None


@dataclass(frozen=True)
class Hook:
    """A hook declared with ``@addon.<kind>`` (``now_cards``, ``day_items``,
    ``now_action``, ``briefing``, ``review``, ``review_action``, ``search``,
    ``selfcheck``, ``context``, ``context_card``, ``context_block``,
    ``provide``, ``widget``, ``fix``, ``live_refresh``, ``live_action``): ``key`` names what it is for when the hook has one (the card
    prefix it acts on, the section key, the item type, the context kind, the
    check (``selfcheck``, ``fix``), provider or widget key; unique across addons), ``options`` its decorator's
    other values."""
    addon: str
    kind: str
    func: Callable[..., Any]
    key: str = ""
    options: Tuple[Tuple[str, Any], ...] = ()

    def option(self, name: str, default: Any = None) -> Any:
        return dict(self.options).get(name, default)


# --- Sessions an addon owns -------------------------------------------------------------

SESSION_PREFIX = re.compile(r"^[a-z][a-z0-9_]*-$")


class SessionOwner:
    """What an addon that owns some sessions tells core about them (``@addon.sessions(prefix)``:
    every session of a user whose id starts with ``prefix``, while the addon is active for them;
    ``jobs`` owns ``job-<id>``). Subclass it and override what you need; each method gets the
    session's user.

    - :meth:`why`: the action log's why (``core.action_log.Why``) of every run in the session, so
      approvals, resumed calls and typed messages there are attributed to the owner's item; None:
      an ordinary chat.
    - :meth:`push`: the follow-up push (``dana_reply``, core/followup.py) of a run in the session:
      return the data to send (change ``open``, ``title``…) or None to send nothing. Runs in owned
      sessions always start with ``follow_up=True``, so core's rules (a run a client followed is not
      pushed; the grace) still hold.
    - :meth:`finished` (async): after every run in the session ended, whoever started it.
    - :meth:`before_message`: before a user's own message (``text``) starts a run in the session
      (once, after the speech check let it through; not before the owner's own background messages).
    - :meth:`gone`: words when the session's item no longer exists ("This job was deleted."), else
      None: nothing may start in such a session (a stale push's reply, a chat left open), which
      would bring it back as an ordinary chat (``core.session_runner.SessionGone``, a 409), and
      ``protected`` no longer holds for it.

    ``protected``: ``DELETE /api/sessions/<id>`` answers 400 while the item exists (the owner deletes
    its sessions).
    ``tools``: the addon's tools are loaded from the first turn in its sessions (no ``use_tools``).
    ``trusts_own_tools``: in its sessions the addon's own ``acts_outside`` tools do not ask just
    because the turn read others' text (they change the session's own item: a job's
    ``update_job``); everywhere else they ask as usual.
    ``now``: False leaves its sessions out of core's approval card on Now (the addon shows their
    decisions itself)."""
    protected: bool = False
    tools: bool = False
    now: bool = True
    trusts_own_tools: bool = False

    def why(self, user: Any, session_id: str) -> Any:
        return None

    def push(self, user: Any, run: Any, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return data

    async def finished(self, user: Any, run: Any) -> None:
        return None

    def before_message(self, user: Any, session_id: str, text: str) -> None:
        return None

    def gone(self, user: Any, session_id: str) -> Optional[str]:
        return None


# --- Now ------------------------------------------------------------------------------


@dataclass
class Card:
    """A card in the Now queue (docs/now.md). ``id`` is ``<kind prefix>:<id>``;
    the prefix routes ``POST /api/now/act`` to the addon's ``@addon.now_action``.
    ``primary`` / ``secondary`` are actions (``core.cards.action``). Set ``why=None``
    to omit the key from the payload; ``extra`` adds top-level keys."""
    id: str
    kind: str
    source: str
    title: str
    why: Optional[str] = ""
    primary: Optional[Dict[str, Any]] = None
    secondary: List[Dict[str, Any]] = field(default_factory=list)
    schedulable: bool = True
    ref: Optional[Dict[str, Any]] = None
    blocks: List[Dict[str, Any]] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)
    # On the day line (docs/day.md): it never asks by itself, or only until then; after it, it is listed as "can wait".
    can_wait: bool = False
    asks_until: Optional[datetime.datetime] = None
    # What it is about, as the user chooses where such things show (docs/shade.md): one of a kind they keep under
    # "Good to know" waits. ``asks``: the things in it that ask, when it holds several or its title does not say what to
    # do: ``{key, title, text?, tag?, open?, answer?, phone?, elsewhere?, acts?}`` each.
    about: str = ""
    asks: List[Dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self.id, "kind": self.kind, "source": self.source, "title": self.title}
        if self.why is not None:
            out["why"] = self.why
        out.update({"primary": self.primary, "secondary": list(self.secondary), "schedulable": self.schedulable,
                    "ref": self.ref, "blocks": list(self.blocks), **self.extra})
        if self.can_wait:
            out["can_wait"] = True
        if self.asks_until is not None:
            out["asks_until"] = self.asks_until.isoformat(timespec="seconds")
        if self.about:
            out["about"] = self.about
        if self.asks:
            out["asks"] = [dict(a) for a in self.asks]
        return out


@dataclass
class DayItem:
    """An item of the user's day (docs/day.md): at a time (``at``), or at a moment (``slot``): ``home`` (getting
    home), ``wake``, ``today`` (no time), ``place:<arrive|leave>:<zone>``, ``car:<enter|leave>``,
    ``train:<enter|leave>``, or ``way_home``
    (leaving where they are for home; shown only while they are out). ``fields`` are extra keys of its payload:
    ``{"task_id": ...}`` (what it opens), ``note`` (a short line under it), ``until`` (aware or ISO: when
    it ends, so it is drawn as long as it takes, and still while it is under way), ``open`` (the Dana
    path its page opens: ``/israel_rail``), ``about`` (true: they may not be in it), and for what already happened
    (``@addon.day_past``) ``by`` (``dana`` or ``you``) and ``act`` (one Now action that takes it back:
    ``{id, action, label}``)."""
    title: str
    kind: str
    at: Optional[datetime.datetime] = None
    slot: str = ""
    fields: Dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"title": self.title, "kind": self.kind, **self.fields}
        if self.at is not None and not self.slot:
            out["time"] = self.at.strftime("%H:%M")
        return out


@dataclass
class Glance:
    """One short line kept at hand where there is room for a single one, like the watch face (docs/day.md,
    "Glances"): ``title`` ("17:42") and ``text`` ("home"), with more in ``note`` ("platform 3 · 4 min late").
    ``at`` (aware) is its moment: it is shown until then. Give the next several (trains), so a watch that cannot
    ask goes on to the following one by itself."""
    title: str
    at: datetime.datetime
    text: str = ""
    note: str = ""
    icon: str = ""

    def to_json(self, source: str) -> Dict[str, Any]:
        return {"source": source, "title": self.title, "text": self.text, "note": self.note, "icon": self.icon,
                "at": self.at.isoformat(timespec="seconds")}


@dataclass(frozen=True)
class NowContext:
    """What a Now hook gets besides the user: the moment, the cards the user
    hid (``now_hidden``: item id → row) and today's calendar events (None:
    not read)."""
    now: datetime.datetime
    hidden: Dict[str, Any]
    events: Optional[List[Dict[str, Any]]] = None
    # When the user's day began (04:00): what ``@addon.day_past`` tells about starts there.
    since: Optional[datetime.datetime] = None


# The sizes a dashboard widget can be drawn at (``@addon.widget``; docs/dashboard.md): small 1×1 cell, medium 1 column
# × 2 rows, large 2 × 3, wide the whole row × 3 (a widget offers wide only when it names it).
WIDGET_SIZES = ("small", "medium", "large", "wide")
DEFAULT_WIDGET_SIZES = ("small", "medium", "large")


@dataclass(frozen=True)
class WidgetContext:
    """What a dashboard widget's function gets besides the user (``@addon.widget``):
    this widget's ``settings`` on the dashboard (every setting it declares, the
    default filled in where the dashboard has none), the ``size`` it is drawn at
    and the moment ``now`` (aware, the user's zone)."""
    settings: Dict[str, Any]
    size: str
    now: datetime.datetime


@dataclass(frozen=True)
class DemoContext:
    """What ``@addon.demo`` gets besides the user: the moment, the demo
    household's users (oldest first; ``household[0]`` is the one an admin
    views first) and the user's place in it."""
    now: datetime.datetime
    household: Tuple[Any, ...]
    index: int

    def ago(self, days: float = 0, hours: float = 0, minutes: float = 0) -> datetime.datetime:
        """``now`` minus the given time (aware, the server's zone)."""
        return self.now - datetime.timedelta(days=days, hours=hours, minutes=minutes)


# --- Briefing / weekly review ---------------------------------------------------------


@dataclass(frozen=True)
class BriefingContext:
    """What ``@addon.briefing`` and ``@addon.review`` get besides the user: the moment it is made."""
    now: datetime.datetime

    @property
    def today(self) -> str:
        return self.now.date().isoformat()


@dataclass
class Soon:
    """Something with a date in the coming days that is worth getting ready for (``Section.soon``): its ``id`` in the
    section, its ``title`` ("Maya's birthday") and its ``date`` (YYYY-MM-DD). Give it every day: the briefing says it
    when it is 3 days away and once more the day before."""
    id: str
    title: str
    date: str


@dataclass
class Section:
    """An addon's part of a briefing (``@addon.briefing``) or weekly review
    (``@addon.review``), stored under the key its decorator declares.

    ``data``: what goes in the stored briefing / review data, for the apps
    (the review's model reads it too). Briefing: ``points`` are today's facts that change what the
    user does, a line each, the first ones first (the model picks and words
    at most three of all the sections'; a line given yesterday too is left out; a line
    that counts what waits is not one), ``soon`` what is dated in the coming days
    (:class:`Soon`), ``headline`` is added to the plain headline, ``counts`` go to
    the phone push (only the keys the decorator declares). Weekly review:
    ``items`` are things to decide (each with ``ref``, ``type``, ``title``,
    ``why``, ``facts``), acted on by the addon's ``@addon.review_action(type)``;
    ``points`` are plain lines added after the model's summary, word for word.

    ``first`` / ``last``: briefing lines said word for word before / after the
    points the model writes. A section with either is never shown to the model
    (its words may be other people's); a line that is the ``title`` of one of
    the items its ``data`` lists is about that item.

    A briefing section whose source cannot be read raises :class:`Unread`
    (``Unread("Your calendar")``), so the briefing says so instead of nothing.
    """
    data: Any = None
    points: List[str] = field(default_factory=list)
    soon: List[Soon] = field(default_factory=list)
    headline: str = ""
    counts: Dict[str, int] = field(default_factory=dict)
    items: List[Dict[str, Any]] = field(default_factory=list)
    first: List[str] = field(default_factory=list)
    last: List[str] = field(default_factory=list)

    @property
    def verbatim(self) -> bool:
        """Its lines are said as they are, and the model never sees the section."""
        return bool(self.first or self.last)


class Unread(Exception):
    """Raised by an ``@addon.briefing`` section whose source could not be read; ``what`` names it to the user
    (``Unread("Your calendar")``): the briefing says "Your calendar could not be read", once until it is read
    again."""

    def __init__(self, what: str) -> None:
        super().__init__(f"{what} could not be read")
        self.what = what


# --- What is new, for a look ----------------------------------------------------------


@dataclass(frozen=True)
class NewsContext:
    """What ``@addon.news`` gets besides the user: ``since``, when Dana last went over everything (aware), ``now``, and
    ``week``: this is the weekly look, which reads further back and ahead."""
    now: datetime.datetime
    since: datetime.datetime
    week: bool = False


@dataclass
class News:
    """An addon's part of what Dana reads when she goes over everything (docs/looks.md): ``new``, what happened since
    ``ctx.since``, and ``open``, what is there and still open whatever its age. One line each, newest or soonest first,
    with the exact names, times and amounts and, in brackets, the id the addon's own tools take
    (``[chat 97250…@c.us]``), so that it can be opened. With nothing ``new`` in any addon no model runs."""
    new: List[str] = field(default_factory=list)
    open: List[str] = field(default_factory=list)


# --- What Dana says unasked ------------------------------------------------------------

NOW, MOMENT, QUIET, NEVER = "now", "moment", "quiet", "never"
# The levels a kind can start at; the user may also choose NEVER.
SAY_LEVELS = (NOW, MOMENT, QUIET)
SAY_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_SAY_LABEL = 40


@dataclass(frozen=True)
class SayKind:
    """A kind of thing an addon says to the user unasked (``Addon(says=)``), through ``core.speak.say`` as
    ``<addon>.<name>`` (docs/speak.md).

    ``label`` names it on the page where the user chooses what Dana may say ("A refund or delivery is late").
    ``level`` is where it starts: ``now`` (a message as it happens), ``moment`` (a message at the next good
    moment: waking, getting home, the end of a drive, noon, evening) or ``quiet`` (no message: on the day's
    line and in the next briefing). The user can change it, also to never. Every kind needs its
    ``@addon.still_true(name)``, asked right before something that waited is said.
    ``own_entry``: the addon's ``@addon.day_past`` already has an entry for the same thing on the day's line
    (with its own button), so Dana adds none there.
    ``per_day``: the kind is counted by itself, not among the day's messages, up to this many a day until the user
    chooses another number, and each is a message of its own (never "3 things", nor a line of the briefing): for what
    is acted on from its notification. ``counted`` names that number for the user ("Prepared answers").
    ``needs``: it asks the user to do something, so its message comes under "Needs you", with a sound; else it is
    good to know: shown without one, with the others (docs/shade.md; the user can change it).
    ``own_place``: the thing has a place of its own on the day (Dana's ideas), so its message is in neither of the two."""
    name: str
    label: str
    level: str = QUIET
    own_entry: bool = False
    per_day: int = 0
    counted: str = ""
    needs: bool = False
    own_place: bool = False

    def __post_init__(self) -> None:
        owner = f"SayKind({self.name!r})"
        if not isinstance(self.name, str) or not SAY_NAME.match(self.name):
            raise ValueError(f"{owner}: the name is lower-case letters, digits and _, starting with a letter")
        _line(owner, "label", self.label, MAX_SAY_LABEL)
        if self.level not in SAY_LEVELS:
            raise ValueError(f"{owner}: level {self.level!r} is not one of {', '.join(SAY_LEVELS)}")
        if not isinstance(self.per_day, int) or self.per_day < 0 or bool(self.per_day) != bool(self.counted):
            raise ValueError(f"{owner}: per_day= is a number of its own and counted= its name; give both or neither")
        if self.counted:
            _line(owner, "counted", self.counted, MAX_SAY_LABEL)


# --- Search ---------------------------------------------------------------------------


@dataclass
class Hit:
    """A global-search result; ``score`` orders results (higher first),
    ``extra`` are more keys of its payload (``{"project_id": ...}``)."""
    kind: str
    id: str
    title: str
    subtitle: str = ""
    score: float = 0.5
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> Dict[str, Any]:
        return {"kind": self.kind, "id": self.id, "title": self.title, "subtitle": self.subtitle, **self.extra}


# --- Learning about the user -----------------------------------------------------------


@dataclass(frozen=True)
class LearnItem:
    """Something an add-on gives the About-you learner to read: a finished
    piece of the user's day it keeps (a call's summary, a note). Offered by
    ``@addon.provide("learn_source")``: ``def f(user, after: str) -> list[LearnItem]``,
    the user's items whose ``at`` is later than ``after`` ("" the first time),
    oldest first (docs/about.md, "Learner").

    ``id``: unique within the add-on. ``at``: a sortable UTC time (ISO 8601 or
    SQLite's ``YYYY-MM-DD HH:MM:SS``), the learner's bookmark. ``text``: what
    to read (at most 2 500 characters are used); "" when there is nothing to
    learn from it (skipped, never sent). ``label``: where a fact came from,
    shown as "learned from <label>" ("a call with Maya"). ``kind``: a short
    word for the kind of item (``call``, ``note``). ``by_others``: the text
    carries other people's words (it reaches the model framed, and facts from
    it wait for the user's OK in About you unless they are certain and about
    the user). ``ready=False``: still being processed; the learner waits for
    it and reads nothing after it."""
    id: str
    at: str
    text: str
    label: str
    kind: str = "item"
    by_others: bool = True
    ready: bool = True


# --- How the user writes (docs/style.md) -----------------------------------------------

@dataclass(frozen=True)
class StyleItem:
    """One message the user wrote themselves, given by a :class:`StyleSource`.

    ``id``: unique within the source. ``at``: when, UTC ISO 8601. ``text``: their own words only (no quote,
    no forward, no signature). ``to`` / ``to_key``: whom it went to, a name to show and a stable key (a chat
    id, an address), which leaving a chat out is matched by. ``register``: ``chat`` (one person), ``group``,
    ``mail`` or ``dana`` (typed to Dana). ``answers``: what it replied to; others' words, never stored."""
    id: str
    at: str
    text: str
    to: str
    to_key: str
    register: str = "chat"
    answers: str = ""


@dataclass(frozen=True)
class StyleSource:
    """A place the user's own messages can be learned from, one the user turns on in "How you write"
    (``@addon.provide("style_source")``: ``def f(user) -> list[StyleSource]``, sync or async; asked only while
    the addon is connected, and it reads nothing by itself).

    ``key``: lower-case, unique across addons. ``label`` / ``about``: its name and one line for the page.
    ``items``: ``async (skip_chats: set[str], limit: int) -> list[StyleItem]``, newest first, bounded in time
    (a chat that fails is skipped; raise when nothing could be read). ``chats``: ``async () -> list[(to_key,
    name)]``, for leaving some out. ``count``: ``async () -> int``, how many messages it would read, only
    when that is cheap to tell."""
    key: str
    label: str
    about: str
    items: Callable[..., Any]
    chats: Optional[Callable[..., Any]] = None
    count: Optional[Callable[..., Any]] = None


class MaybeSent(ValueError):
    """What a ``send_text`` raises when nobody knows whether the message left: no answer in time, a connection that
    broke, an error of the service's own. Its words are for the user. Whoever asked for the send keeps its mark that it
    was sent for a while, so the next tap does not send it twice (docs/style.md, "Sending")."""

    def __init__(self, plain: str = "It may have been sent. Look in the chat first.") -> None:
        super().__init__(plain)


class LoginError(RuntimeError):
    """A saved login that cannot be given: a sentence for the user, never a secret."""


@dataclass(frozen=True)
class SiteLogin:
    """A saved login as it may be named before the user says yes: never its password, code or passkey.
    ``protected``: the password manager wants the user's own hand each time, so Dana does not use it."""
    id: str
    name: str
    username: str
    has_password: bool = True
    has_code: bool = False
    has_passkey: bool = False
    protected: bool = False


@dataclass(frozen=True)
class SiteLogins:
    """The user's password manager, for signing in to sites in Dana's browser
    (``@addon.provide("site_logins")``: ``def f(user) -> SiteLogins``; docs/browser.md, "Signing in with a saved
    login"). The browser asks the user before every sign-in, whatever their ask mode; what it is given never
    reaches a model, a log or the task's steps.

    ``label``: its name ("Bitwarden"). ``find``: ``async (origin) -> list[SiteLogin]``, the logins saved for the
    page at ``origin`` (``https://accounts.example.com``) and nothing about any other. ``secret``:
    ``async (login_id, what, origin) -> str``, ``what`` one of ``username`` | ``password`` | ``code``.
    ``passkey``: ``async (login_id, origin) -> dict`` (``rp_id``; ``id``, ``key``, ``user_handle`` in base64), only
    of one that does not count its uses. Each checks the page again and raises :class:`LoginError`."""
    label: str
    find: Callable[..., Any]
    secret: Callable[..., Any]
    passkey: Callable[..., Any]


@dataclass(frozen=True)
class DraftAsk:
    """What to write as the user (``registry.provider("write_as_user", user)``:
    ``async def f(user, DraftAsk) -> Draft | None``).

    ``channel``: ``whatsapp`` | ``telegram`` | ``gmail``, or another app's name ("Instagram"). ``register``: ``chat`` |
    ``group`` | ``mail``; "" = as the channel and ``to_key`` say. ``to`` / ``to_key``: whom. ``intent``: what it should
    say or do. ``thread``: the latest messages as (who, text), oldest first ("Me": the user). ``own``: the
    user's latest messages in this same chat, never another's (read live, not stored). ``facts``: what is known
    and may be used. ``language``: a code (``he``); "" = the chat's own."""
    channel: str
    to: str
    to_key: str
    intent: str
    thread: Sequence[Tuple[str, str]] = ()
    own: Sequence[str] = ()
    facts: Sequence[str] = ()
    language: str = ""
    register: str = ""


@dataclass(frozen=True)
class DraftOption:
    """One text the user could send, under a short ``label`` ("Yes", "No", "Reply")."""
    label: str
    text: str


@dataclass(frozen=True)
class Draft:
    """What was written: its ``id`` (``draft_sent`` takes it), one or two ``options`` (the likelier first) and what the
    writer did not know (``missing``: "what time you arrive"), never invented. ``about``: what the message it answers is
    about (:data:`DRAFT_ABOUT`; "" when it did not say). ``by``: the last day (YYYY-MM-DD) an answer is of use, "" when
    the message names none."""
    id: str
    options: Sequence[DraftOption]
    missing: Sequence[str] = ()
    about: str = ""
    by: str = ""


# A plan (when, where, are you coming, can we talk), a favour, a fact they need, what the user thinks, anything else said.
DRAFT_ABOUT = ("plan", "favour", "fact", "opinion", "talk")


# --- Self-checks ----------------------------------------------------------------------


# What a fix does: open the addon's connect page, open a screen of the app, open a web address (each done by
# the client), or run an action the check's addon handles on the server (``@addon.fix``).
CONNECT, SCREEN, URL, SERVER = "connect", "screen", "url", "server"
FIX_KINDS = (CONNECT, SCREEN, URL, SERVER)
FIX_ACTION = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_FIX_LABEL = 40


@dataclass(frozen=True)
class Fix:
    """The button that fixes a failing check (docs/now.md, "Fixes"): its
    ``label`` and what it does. Build one with :meth:`connect` (the addon's
    connect page on the Addons page: sign in again, type a new key),
    :meth:`screen` (a screen of the app: ``devices``, ``money``),
    :meth:`link` (an https address) or :meth:`run` (an action the check's
    addon carries out on the server, its ``@addon.fix(<check key>)``
    receiving ``target`` as the action's name)."""
    kind: str
    target: str
    label: str

    def __post_init__(self) -> None:
        owner = f"Fix({self.kind!r}, {self.target!r})"
        if self.kind not in FIX_KINDS:
            raise ValueError(f"{owner}: kind must be one of {', '.join(FIX_KINDS)}")
        _line(owner, "label", self.label, MAX_FIX_LABEL)
        if self.kind == CONNECT and not ADDON_NAME.match(self.target):
            raise ValueError(f"{owner}: a connect fix names the addon")
        if self.kind == SCREEN and not PAGE_ID.match(self.target):
            raise ValueError(f"{owner}: a screen fix names a screen id (lower case, digits, _ or -)")
        if self.kind == URL and not re.match(r"^https://[^\s\"'<>]+$", self.target):
            raise ValueError(f"{owner}: a link fix is an https:// address")
        if self.kind == SERVER and not FIX_ACTION.match(self.target):
            raise ValueError(f"{owner}: a server fix names its action (lower case, digits, _)")

    @classmethod
    def connect(cls, addon: str, label: str = "Reconnect") -> "Fix":
        """Open ``addon``'s page on the Addons page (its sign-in or its credentials)."""
        return cls(CONNECT, addon, label)

    @classmethod
    def screen(cls, screen: str, label: str) -> "Fix":
        """Open a screen of the app: a core screen (``devices``, ``usage``…) or an addon's page id."""
        return cls(SCREEN, screen, label)

    @classmethod
    def link(cls, url: str, label: str) -> "Fix":
        """Open an https address (the service's own settings page)."""
        return cls(URL, url, label)

    @classmethod
    def run(cls, action: str, label: str) -> "Fix":
        """Run ``action`` on the server: the check's addon's ``@addon.fix`` gets the user and the action."""
        return cls(SERVER, action, label)

    def to_json(self) -> Dict[str, Any]:
        key = {CONNECT: "addon", SCREEN: "screen", URL: "url", SERVER: "action"}[self.kind]
        return {"kind": self.kind, "label": self.label, key: self.target}


@dataclass
class Check:
    """A self-check line (``/api/checks``; a failing one is a Now card and a
    line of Settings → Needs attention). ``title`` / ``why`` / ``blocks``
    describe the card when ``ok`` is False; ``fix`` is its button (none: the
    card only explains)."""
    ok: bool
    detail: str
    since: Optional[datetime.datetime] = None
    title: str = ""
    why: str = ""
    blocks: List[Dict[str, Any]] = field(default_factory=list)
    fix: Optional[Fix] = None

    def to_json(self, key: str, label: str) -> Dict[str, Any]:
        return {"key": key, "label": label, "ok": self.ok, "detail": self.detail,
                "since": self.since.isoformat(timespec="seconds") if self.since else None,
                "title": self.title, "why": self.why, "blocks": list(self.blocks),
                "fix": self.fix.to_json() if self.fix is not None else None}


# --- Context chats --------------------------------------------------------------------


@dataclass(frozen=True)
class ContextRequest:
    """What ``@addon.context`` gets besides the user and item id: ``block(kind,
    ref_id)`` gives another item's description for the prompt (a task's source
    call), "" when there is none."""
    block: Callable[[str, str], str]


# --- Approval -------------------------------------------------------------------------


def clean(value: Any, limit: int = 600) -> str:
    """A value as one tidy string for a person to read (JSON for dicts / lists), cut at ``limit``."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    s = re.sub(r"[ \t]+", " ", str(value)).strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


FSI, PDI = "\u2068", "\u2069"  # first-strong isolate … pop directional isolate (W3C bidi)


def one_line(value: Any) -> str:
    """``value`` as one line a person reads as it is: control characters (newlines included) and
    invisible format characters (bidi overrides and isolates, zero-width ones) dropped, runs of
    spaces made one."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    kept = "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in str(value)
                   if unicodedata.category(ch) != "Cf")
    return " ".join(kept.split())


# The values :func:`isolate` cut while an approval card was being made (``core.approval_text.describe``
# collects them and shows each whole on the card: a card's title is never cut silently).
_cuts: "contextvars.ContextVar[Optional[List[str]]]" = contextvars.ContextVar("approval_cuts", default=None)


@contextlib.contextmanager
def collect_cuts() -> Iterator[List[str]]:
    """Inside, every value :func:`isolate` (and :func:`quoted`) cuts is kept whole in the list yielded."""
    found: List[str] = []
    token = _cuts.set(found)
    try:
        yield found
    finally:
        _cuts.reset(token)


def isolate(text: Any, limit: int = 80) -> str:
    """``text`` on one line (:func:`one_line`: no newline, control or bidi character can bend the
    sentence around it), cut at ``limit``, wrapped in FSI…PDI, so a Hebrew name or title inside
    an English sentence keeps its own direction and the punctuation around it lands where it
    belongs ("" for nothing). A value cut while an approval card is made is shown whole on the card
    (:func:`collect_cuts`)."""
    line = one_line(text)
    s = clean(line, limit)
    if s != line:
        found = _cuts.get()
        if found is not None and line not in found:
            found.append(line)
    return f"{FSI}{s}{PDI}" if s else ""


def quoted(text: Any, limit: int = 80) -> str:
    """``text`` isolated (:func:`isolate`) inside single quotes: ‘⁨…⁩’ ("" for nothing)."""
    s = isolate(text, limit)
    return f"\u2018{s}\u2019" if s else ""


# The most an approval card's body or one of its facts holds: a person approves only what they could
# read in full (a connected app's call whose card would hold more is refused, never held).
CARD_MAX = 8000


@dataclass
class Approval:
    """The words of an Approve card (Telegram, the app, the web): the action
    as a sentence (``title``, naming what it acts on), the header (``heading`` +
    ``emoji``), the content (``body`` under ``body_label``: the exact words a send
    sends), other details (``facts``: label, value; empty values are left out),
    the ``question`` (the title as a question) and the buttons' words: ``yes``
    (the outcome verb: "Send", "Delete") and ``no`` ("Don't send", "Keep it").
    Names and titles inside the sentences go through :func:`quoted` /
    :func:`isolate` (FSI…PDI) so Hebrew content does not scramble them."""
    title: str
    heading: str
    emoji: str
    question: str
    body_label: str = ""
    body: Any = ""
    facts: Sequence[Tuple[str, Any]] = ()
    yes: str = ""
    no: str = ""

    def to_json(self) -> Dict[str, Any]:
        """The card: the body and each fact whole up to :data:`CARD_MAX` characters (a longer one
        is cut one character past it, so ``approval_text.too_long`` tells it was cut); each fact on one
        line (:func:`one_line`)."""
        return {"title": self.title, "heading": self.heading, "emoji": self.emoji,
                "body_label": self.body_label if self.body else "", "body": clean(self.body, CARD_MAX + 1),
                # Each fact one line (no newline or control character can draw what looks like more of the card).
                "facts": [(one_line(k), clean(one_line(v), CARD_MAX + 1)) for k, v in self.facts if one_line(v)],
                "question": self.question, "yes": self.yes or "Approve", "no": self.no or "Deny"}


# --- The connector (core/connector/, server/docs/connector.md) ----------------------

CONNECTOR_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
MAX_CONNECTOR_NAME = 64
MAX_CONNECTOR_TITLE = 80
MAX_CONNECTOR_DESCRIPTION = 1000
MAX_CONNECTOR_GIVES = 160
# ask(user, args) -> whether this call must always wait for the user's OK.
ConnectorAsk = Union[bool, Callable[[Any, Dict[str, Any]], bool]]
# pin(user, args) -> the arguments with loose targets made exact (or an awaitable of them); raises
# ValueError with a sentence for a call that names no one target.
ConnectorPin = Callable[[Any, Dict[str, Any]], Any]


@dataclass(frozen=True)
class Connector:
    """A tool's face on Dana's connector (``@addon.tool(connector=Connector(...))``;
    server/docs/connector.md), for other assistants that call Dana over MCP. A tool
    without one does not exist for any connected app.

    ``name`` is what the other assistant calls it (lower case, digits, ``_``; at most
    64 characters; unique across every marked tool and core's own connector tools),
    ``title`` the words a person reads in that assistant's own prompts ("Add a task"),
    ``description`` replaces the docstring's first part when that speaks of things only
    Dana's agent has (a tool that is not marked, Dana's prompt; a marked tool's name is
    shown by its connector name without it), and ``ask`` names calls that
    always wait for the user's OK, even when the user let the connected app run the tool
    without asking: True for every call, or ``ask(user, args) -> bool`` (a lock, a garage
    door). ``params`` maps a parameter's name to its words over the connector, for a
    parameter whose docstring text speaks of what only Dana's agent has. ``pin``
    (``pin(user, args)``, plain or async) replaces loose targets in a call's arguments
    with exact ids before its approval card is made and it is held, so what the user
    approves is what runs (a chat's name → its chat id); it raises ``ValueError`` with a
    sentence for arguments that name no one target. ``others_text`` frames the tool's
    result over the connector as text other people wrote (a device's or a list's names)
    when the tool is not ``untrusted_result`` for Dana's own agent. ``model`` says a call
    may use Dana's model (a compile, a file read, a task's emoji, a voice note's transcript,
    work it starts in the background): such calls count against the app's model-backed calls a
    day and are refused once it is reached or the month's budget is spent; a model call in an
    app's call of a tool not marked is refused. ``gives`` is what the tool hands a connected app, in a
    short phrase the person choosing reads on the Connected apps page ("your bank transactions, with payees,
    amounts and dates"): say the sensitive things plainly (whose messages, which numbers, where you were);
    without it the page shows the title. ``stores`` is required of a tool that changes something (a change or
    more): which of its arguments are free text and where that text is kept, ``{"name":
    "showcase_plants.name"}`` (several places separated by commas; ``""``: free text kept nowhere), or ``{}``
    when it keeps no free text (a send, a device command). A ``UserTable`` over a declared table then marks
    which connected app wrote each such column, and what the add-on puts into a prompt is framed where it holds
    an app's words (core/addons/marks.py; docs/writing-an-addon.md, "Text a connected app writes"). A tool
    that changes something and declares nothing is not offered to connected apps (it still loads, and Dana's own
    agent uses it as before). The input schema is otherwise the tool's own; what a call may do follows its
    flags."""
    name: str
    title: str
    description: Optional[str] = None
    ask: Optional[ConnectorAsk] = None
    params: Optional[Mapping[str, str]] = field(default=None, hash=False)
    pin: Optional[ConnectorPin] = None
    others_text: bool = False
    model: bool = False
    gives: Optional[str] = None
    stores: Optional[Mapping[str, str]] = field(default=None, hash=False)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not CONNECTOR_NAME.match(self.name) \
                or len(self.name) > MAX_CONNECTOR_NAME:
            raise ValueError(f"Connector: name {self.name!r} must be lower case letters, digits and _, "
                             f"starting with a letter, at most {MAX_CONNECTOR_NAME} characters")
        _line(f"Connector({self.name!r})", "title", self.title, MAX_CONNECTOR_TITLE)
        if self.description is not None and (not isinstance(self.description, str) or not self.description.strip()
                                             or len(self.description) > MAX_CONNECTOR_DESCRIPTION):
            raise ValueError(f"Connector({self.name!r}): description must be words, at most "
                             f"{MAX_CONNECTOR_DESCRIPTION} characters")
        if self.ask is not None and not isinstance(self.ask, bool) and not callable(self.ask):
            raise ValueError(f"Connector({self.name!r}): ask must be True or a function of (user, args)")
        if self.pin is not None and not callable(self.pin):
            raise ValueError(f"Connector({self.name!r}): pin must be a function of (user, args)")
        if not isinstance(self.others_text, bool):
            raise ValueError(f"Connector({self.name!r}): others_text must be True or False")
        if not isinstance(self.model, bool):
            raise ValueError(f"Connector({self.name!r}): model must be True or False")
        if self.gives is not None:
            _line(f"Connector({self.name!r})", "gives", self.gives, MAX_CONNECTOR_GIVES)
        if self.stores is not None:
            from core.addons.marks import parse_stores
            parse_stores(self.name, self.stores)
        if self.params is not None and (not isinstance(self.params, Mapping) or any(
                not isinstance(k, str) or not isinstance(v, str) or not v.strip()
                or len(v) > MAX_CONNECTOR_DESCRIPTION for k, v in self.params.items())):
            raise ValueError(f"Connector({self.name!r}): params maps parameter names to their words, at most "
                             f"{MAX_CONNECTOR_DESCRIPTION} characters each")


# --- Webhooks (core/addons/webhooks.py) ---------------------------------------------

ALGORITHMS = ("sha1", "sha256", "sha512")
ENCODINGS = ("hex", "base64")
SERVER, CREDENTIAL = "server", "credential"


@dataclass(frozen=True)
class SecretRef:
    """Where a check's secret comes from: the addon's server setting or the connection's credential ``name``."""
    kind: str
    name: str


def server_setting(name: str) -> SecretRef:
    """The secret is the addon's server setting ``name`` (``Addon(server_settings=)``)."""
    return SecretRef(SERVER, name)


def credential(name: str) -> SecretRef:
    """The secret is the credential ``name`` of the connection the URL token names (needs :func:`url_token`)."""
    return SecretRef(CREDENTIAL, name)


@dataclass(frozen=True)
class HmacSignature:
    """The header ``header`` carries the HMAC of the raw body with the secret
    (``prefix`` + hex or base64 digest, e.g. GitHub's ``sha256=…``)."""
    header: str
    secret: SecretRef
    algorithm: str = "sha256"
    encoding: str = "hex"
    prefix: str = ""


@dataclass(frozen=True)
class SharedSecret:
    """The header ``header`` carries the secret itself (compared in constant time)."""
    header: str
    secret: SecretRef


@dataclass(frozen=True)
class UrlToken:
    """The URL ends in a random token Dana made for one user's connection (:func:`url_for`)."""


WebhookCheck = Union[HmacSignature, SharedSecret, UrlToken]


def hmac_signature(header: str, secret: SecretRef, *, algorithm: str = "sha256", encoding: str = "hex",
                   prefix: str = "") -> HmacSignature:
    """Verify an HMAC signature of the raw body in ``header``."""
    if algorithm not in ALGORITHMS or encoding not in ENCODINGS:
        raise ValueError(f"hmac_signature: algorithm is one of {ALGORITHMS}, encoding one of {ENCODINGS}")
    return HmacSignature(header, secret, algorithm, encoding, prefix)


def shared_secret(header: str, secret: SecretRef) -> SharedSecret:
    """Verify that ``header`` holds the secret."""
    return SharedSecret(header, secret)


def url_token() -> UrlToken:
    """Verify (and find the connection by) a per-connection random token at the end of the URL."""
    return UrlToken()


def signature(secret: str, body: bytes, algorithm: str = "sha256", encoding: str = "hex") -> str:
    """The HMAC of ``body`` with ``secret`` as :class:`HmacSignature` expects it (without a prefix)."""
    digest = hmac.new(secret.encode(), body, getattr(hashlib, algorithm))
    return digest.hexdigest() if encoding == "hex" else base64.b64encode(digest.digest()).decode()


def checks_of(verify: Union[WebhookCheck, Sequence[WebhookCheck]]) -> Tuple[WebhookCheck, ...]:
    """``verify`` as a tuple of checks.

    Raises:
        ValueError: no check, an unknown one, or a credential secret without :func:`url_token`.
    """
    checks = (verify,) if isinstance(verify, (HmacSignature, SharedSecret, UrlToken)) else tuple(verify or ())
    if not checks or not all(isinstance(c, (HmacSignature, SharedSecret, UrlToken)) for c in checks):
        raise ValueError("a webhook needs verify= (hmac_signature, shared_secret and/or url_token)")
    per_connection = any(isinstance(c, UrlToken) for c in checks)
    for c in checks:
        if isinstance(c, (HmacSignature, SharedSecret)) and c.secret.kind == CREDENTIAL and not per_connection:
            raise ValueError("a webhook whose secret is a connection's credential also needs url_token()")
    return checks
