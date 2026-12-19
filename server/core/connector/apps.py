"""Connected apps (docs/connector.md, "Connected apps"): another app's access to Dana
for one user, over ``POST /mcp``. Never called a "connection": that word is a user's
connection to an add-on.

Each app has a kind, chosen when it is made and never changed (a token never moves
between doors): ``local``, served on the main listener's ``/mcp``, or ``cloud``,
served only on the connector listener (core/connector/door.py). Its own token (a
``user_tokens`` row labelled ``mcp``, or ``mcp-cloud`` for a cloud app, made with
``users.insert_token``, stored hashed, shown once; the token is an app's because this
table names it, never because of its label: core/auth.py lets a local app's token open
only ``/mcp`` and a cloud app's nothing on the main listener), the user's
add-ons it may see, a level (``read``: read tools only;
``act``: changes too; ``full``, "Acts like Dana": its calls are judged as a turn the user typed in Dana's
own chat, :attr:`App.as_user`), the ``acts_outside`` tools it may run without asking
(``allowed``, at ``act`` only), a state (``on`` | ``paused``) and an optional expiry. A paused or
expired app, one whose token or user is gone, and every app while all are paused
(core/connector/state.py), is no app at all for ``/mcp`` (:func:`for_token`,
and the connector listener's check of :func:`by_token`: 401 like a wrong token).

A cloud app, while its sign-in is a static key, keeps three rules whatever a client
sends (:func:`create`, :func:`update`): it always has an end date (default
:data:`CLOUD_DAYS` days, at most :data:`CLOUD_MAX_DAYS`), its ``allowed`` list stays
empty (every call that acts outside Dana asks the user, each time), and its level is
``read`` unless the user chooses ``act``. It can be made only while the connector
listener is configured (core/connector/network.py). While ``CONNECTOR_CLOUD_ACTS`` is off (the
default) a cloud app only reads: ``act`` and ``full`` cannot be chosen for one, and one whose stored level is
either is read as ``read`` (:attr:`App.level`; its own in :attr:`App.stored_level`), so every path that
asks what an app may do (the policy, ``ask_dana``'s runs, its watches, its held calls) gets the same answer
from this one place (docs/connector.md, "Apps over the internet read only"). Deleting an app revokes its token;
turning an add-on off for a user takes it out of their apps (the database does it:
migration ``m0018_connector``). Every lookup is scoped to the user.
"""

import datetime
import json
import logging
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core import clock, users
from core.addons.hooks import one_line
from core.auth import CLOUD_LABEL, MCP_LABEL
from core.connector import catalog, network, state
from core.connector.catalog import Invalid
from core.db import connection
from core.users import User

logger = logging.getLogger(__name__)

STATES = ("on", "paused")
LOCAL, CLOUD = "local", "cloud"
KINDS = (LOCAL, CLOUD)
# A cloud app's end date: this many days from today by default, at most CLOUD_MAX_DAYS.
CLOUD_DAYS, CLOUD_MAX_DAYS = 90, 180
# The user is told this many days before an app's end date (core/connector/notices.py).
EXPIRY_NOTICE_DAYS = 7
# The refusal of an allowed list for a cloud app while cloud apps only read (:func:`may_allow`).
NO_ALLOWED = ("Apps over the internet only read here, so nothing can be allowed to run without asking for one: "
              "anything that acts outside Dana asks you first, every time.")
NEEDS_END = f"A cloud app always has an end date, at most {CLOUD_MAX_DAYS} days away."
# Whether a cloud app may be given "reads and acts" (off by default): docs/connector.md, "Apps over the internet
# read only". Read at every lookup, so turning it off holds at once.
CLOUD_ACTS = "CONNECTOR_CLOUD_ACTS"
_ON, _OFF = ("1", "true", "yes", "on"), ("", "0", "false", "no", "off")
# The page's sentence instead of the level's choice for an app over the internet, and the refusal of "act" for one.
CLOUD_READS_ONLY = ("Apps over the internet only read: they can look things up in the add-ons you pick, but they "
                    "can't change, send or switch anything. An app on your network can do more.")
# An app over the internet whose own level is "reads and acts" (or "acts like Dana") while such apps only read
# (``App.level_note``).
READS_FOR_NOW = ("You chose Reads and acts for it, but apps over the internet only read here, so for now it only "
                 "reads. It gets its level back if that changes.")


def reads_for_now(level: str) -> str:
    """:data:`READS_FOR_NOW` for an app whose own level is ``level``."""
    return READS_FOR_NOW.replace("Reads and acts", catalog.LEVEL_LABELS.get(level, "Reads and acts"))
# A held call, or a prompt of its run, waiting for an app over the internet once such apps only read.
APPROVE_READS_ONLY = ("This app reaches Dana over the internet, and such apps only read now, so this can't be "
                      "approved. Nothing was done: deny it, or let it expire.")
NAME_MAX = 60
CLIENT_MAX = 64
# last_used_at is written at most this often per app.
TOUCH_INTERVAL_SECONDS = 60.0
_UNSET: Any = object()
_touched: Dict[str, float] = {}
# Raised by every change made here (an app made, changed, removed): the connector listener's copy of the cloud
# apps' keys (core/connector/door.py ``Keys``) is read again at its next request, not a second later.
_generation = 0


@dataclass(frozen=True)
class App:
    """One connected app (never its token)."""
    id: str
    user_id: str
    name: str
    token_id: str
    addons: Tuple[str, ...]
    level: str
    allowed: Tuple[str, ...]
    state: str
    expires_at: Optional[str]
    created_at: str
    last_used_at: Optional[str]
    last_client: str
    kind: str = LOCAL
    # The level as stored ("" for the same as level): differs from ``level`` only for a cloud app stored at "act"
    # or "full" while cloud apps only read (:func:`cloud_acts`).
    stored_level: str = ""
    # The allowed list as stored (empty for the same as allowed): differs from ``allowed`` only for a cloud app
    # with tools allowed while cloud apps only read (:func:`allowed_in_effect`).
    stored_allowed: Tuple[str, ...] = ()

    @property
    def own_allowed(self) -> Tuple[str, ...]:
        """The tools the user let run without asking (stored), whatever this server lets it use now."""
        return self.stored_allowed or self.allowed

    @property
    def own_level(self) -> str:
        """The level the user chose (stored), whatever this server lets it use now."""
        return self.stored_level or self.level

    @property
    def acts(self) -> bool:
        """It may change things now (level ``act`` or ``full`` in effect)."""
        return self.level in catalog.ACTING

    @property
    def as_user(self) -> bool:
        """It acts like Dana now (level ``full`` in effect): its calls are judged as a turn the user typed in Dana's
        own chat, and what it writes is the user's own words (docs/connector.md, "Acts like Dana")."""
        return self.level == catalog.FULL

    @property
    def level_note(self) -> Optional[str]:
        """Why its level in effect is not the one the user chose (None when it is)."""
        return reads_for_now(self.own_level) if self.own_level != self.level else None

    def expired(self, at: Optional[datetime.datetime] = None) -> bool:
        """Its expiry has passed."""
        return bool(self.expires_at) and datetime.datetime.fromisoformat(str(self.expires_at)) <= (at or _now())

    @property
    def usable(self) -> bool:
        """``/mcp`` answers it: on, not expired, its user still there, connected apps not all paused."""
        return (self.state == "on" and not self.expired() and users.get(self.user_id) is not None
                and not state.paused())

    def ends_soon(self, at: Optional[datetime.datetime] = None) -> bool:
        """Its end date is less than :data:`EXPIRY_NOTICE_DAYS` days away (and not past)."""
        if not self.expires_at or self.expired(at):
            return False
        ends = datetime.datetime.fromisoformat(str(self.expires_at))
        return ends - (at or _now()) <= datetime.timedelta(days=EXPIRY_NOTICE_DAYS)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")


def cloud_acts() -> bool:
    """A cloud app may act (``CONNECTOR_CLOUD_ACTS`` on). Off by default; a value that is neither on nor off is
    off, with a warning."""
    raw = str(os.environ.get(CLOUD_ACTS, "")).strip().lower()
    if raw in _ON:
        return True
    if raw not in _OFF and raw not in _warned:
        _warned.add(raw)
        logger.warning(f"{CLOUD_ACTS} is neither on nor off: apps over the internet only read")
    return False


_warned: set = set()


def cloud_levels() -> Tuple[str, ...]:
    """The levels a cloud app may have now."""
    return tuple(catalog.LEVELS) if cloud_acts() else ("read",)


def level_in_effect(kind: str, level: str) -> str:
    """The one rule: what an app of ``kind`` stored at ``level`` may do now (a cloud app reads only unless
    :func:`cloud_acts`; then it may act, or act like Dana, as an app on the network)."""
    return "read" if kind == CLOUD and level in catalog.ACTING and not cloud_acts() else level


def may_allow(kind: str) -> bool:
    """An app of ``kind`` may have tools allowed to run without asking now: a local app always, a cloud app only
    while :func:`cloud_acts` (then it has the same rules as a local one)."""
    return kind != CLOUD or cloud_acts()


def allowed_in_effect(kind: str, allowed: Iterable[str]) -> Tuple[str, ...]:
    """The one rule for ``allowed``, as :func:`level_in_effect` is for the level: what an app of ``kind`` stored
    with ``allowed`` may run without asking now (nothing, for a cloud app while cloud apps only read)."""
    return tuple(allowed) if may_allow(kind) else ()


def _app(row: sqlite3.Row) -> App:
    kind = row["kind"] if row["kind"] in KINDS else LOCAL
    level = level_in_effect(kind, row["level"])
    stored_allowed = tuple(json.loads(row["allowed"] or "[]"))
    allowed = allowed_in_effect(kind, stored_allowed)
    return App(id=row["id"], user_id=row["user_id"], name=row["name"], token_id=row["token_id"],
               addons=tuple(json.loads(row["addons"] or "[]")), level=level,
               allowed=allowed, state=row["state"], expires_at=row["expires_at"],
               created_at=row["created_at"], last_used_at=row["last_used_at"], last_client=row["last_client"],
               kind=kind, stored_level=row["level"] if row["level"] != level else "",
               stored_allowed=stored_allowed if stored_allowed != allowed else ())


def clean_name(name: Any) -> str:
    """An app's name as stored: one line, without control or invisible format characters (it is
    shown inside the user's approval cards), at most :data:`NAME_MAX` characters.

    Raises:
        Invalid: not text, or empty.
    """
    shown = one_line(name) if isinstance(name, str) else ""
    if not shown:
        raise Invalid("name", "name must be a few words (\"Claude\", \"Claude Code on the laptop\")")
    return shown[:NAME_MAX].strip()


def parse_expiry(value: Any) -> Optional[str]:
    """An expiry as stored (UTC) from an ISO 8601 time (without an offset: the server's zone; a
    date alone: the end of that day); None for none (None or "").

    Raises:
        Invalid: not a time, or one already past.
    """
    if value is None or value == "":
        return None
    text = str(value).strip()
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        raise Invalid("expires_at", "expires_at must be an ISO 8601 time or date") from None
    if len(text) == 10:
        parsed = parsed.replace(hour=23, minute=59, second=59)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=clock.get_timezone())
    if parsed <= _now():
        raise Invalid("expires_at", "expires_at is already past")
    return _iso(parsed)


def _end_of_day_in(days: int) -> datetime.datetime:
    """The end of the day ``days`` days from today, in the server's zone."""
    day = clock.now().date() + datetime.timedelta(days=days)
    return datetime.datetime.combine(day, datetime.time(23, 59, 59), tzinfo=clock.get_timezone())


def cloud_expiry(value: Any) -> str:
    """A cloud app's end date as stored: ``value`` (as :func:`parse_expiry` reads it), or by default the
    end of the day :data:`CLOUD_DAYS` days from today.

    Raises:
        Invalid: not a time, already past, none at all, or more than :data:`CLOUD_MAX_DAYS` days away.
    """
    if value is None or value == "":
        return _iso(_end_of_day_in(CLOUD_DAYS))
    parsed = parse_expiry(value)
    assert parsed is not None
    if datetime.datetime.fromisoformat(parsed) > _end_of_day_in(CLOUD_MAX_DAYS):
        raise Invalid("expires_at", NEEDS_END)
    return parsed


def default_cloud_expiry() -> str:
    """A new cloud app's end date when none is given (wire form): the end of the day :data:`CLOUD_DAYS` days away."""
    return _iso(_end_of_day_in(CLOUD_DAYS))


def _kind(value: Any) -> str:
    if value not in KINDS:
        raise Invalid("kind", f"kind must be one of {', '.join(KINDS)}")
    return str(value)


def _level(value: Any) -> str:
    if value not in catalog.LEVELS:
        raise Invalid("level", f"level must be one of {', '.join(catalog.LEVELS)}")
    return str(value)


def _list(value: Any, field: str) -> List[Any]:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise Invalid(field, f"{field} must be a list")
    return list(value)


# --- Reading ---------------------------------------------------------------------------

def get(user: User, app_id: str) -> Optional[App]:
    """One of ``user``'s apps (None: unknown or another user's)."""
    with connection() as conn:
        row = conn.execute("SELECT * FROM connected_apps WHERE id = ? AND user_id = ?", (app_id, user.id)).fetchone()
    return _app(row) if row else None


def list_for(user: User) -> List[App]:
    """``user``'s apps, newest first."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM connected_apps WHERE user_id = ? ORDER BY created_at DESC, id",
                            (user.id,)).fetchall()
    return [_app(r) for r in rows]


def list_all() -> List[App]:
    """Every user's apps (the operator's CLI), by user, newest first."""
    with connection() as conn:
        # scoped: every user's apps, for bin/dana connector list (an operator with shell access)
        rows = conn.execute("SELECT * FROM connected_apps ORDER BY user_id, created_at DESC").fetchall()
    return [_app(r) for r in rows]


def by_id(app_id: str) -> Optional[App]:
    """An app by id, whoever's (the operator's CLI; callers that serve a user use :func:`get`)."""
    with connection() as conn:
        # scoped: by id, for bin/dana connector (an operator with shell access)
        row = conn.execute("SELECT * FROM connected_apps WHERE id = ?", (app_id,)).fetchone()
    return _app(row) if row else None


def for_token(user: User, token_id: Optional[str], kind: str = LOCAL) -> Optional[App]:
    """The usable app of ``user`` of ``kind`` whose token is ``token_id`` (None: no such app, another
    kind, paused, expired, all apps paused)."""
    if not token_id:
        return None
    with connection() as conn:
        row = conn.execute("SELECT * FROM connected_apps WHERE token_id = ? AND user_id = ?",
                           (token_id, user.id)).fetchone()
    app = _app(row) if row else None
    return app if app is not None and app.kind == kind and app.usable else None


def by_token(token_id: str) -> Optional[App]:
    """The app whose token is ``token_id``, whoever's and in whatever state (None: no app has it): one
    indexed lookup. What a token is comes from this row, never from the token's label (core/auth.py)."""
    if not token_id:
        return None
    with connection() as conn:
        # scoped: by the token's id, which only its own user's token resolves to (core/connector/door.py)
        row = conn.execute("SELECT * FROM connected_apps WHERE token_id = ?", (token_id,)).fetchone()
    return _app(row) if row else None


def generation() -> int:
    """A number that changes whenever this process made, changed or removed an app."""
    return _generation


def _changed() -> None:
    global _generation
    _generation += 1


def cloud_keys() -> Dict[str, str]:
    """Every cloud app's key as the hash ``user_tokens`` keeps (SHA-256, hex) → the app's id, whatever its state
    (a paused or expired app's key is still the owner's: the connector listener refuses it as ``inactive``, never
    as a wrong key)."""
    with connection() as conn:
        # scoped: every user's cloud apps, for the connector listener's in-memory filter (core/connector/door.py)
        rows = conn.execute("SELECT t.token_hash, a.id FROM connected_apps a JOIN user_tokens t ON t.id = a.token_id "
                            "WHERE a.kind = ?", (CLOUD,)).fetchall()
    return {r["token_hash"]: r["id"] for r in rows}


def tools(app: App, user: User) -> List[Any]:
    """The add-ons' tools ``app`` sees now (core/connector/catalog.py)."""
    return catalog.visible(user, app.addons, app.level)


# --- Changing --------------------------------------------------------------------------

def create(user: User, name: Any, addons: Iterable[Any], *, level: Any = None, allowed: Iterable[Any] = (),
           expires_at: Any = None, kind: Any = LOCAL) -> Tuple[str, App]:
    """A new app of ``user`` with its own token. Returns ``(token, app)``: the token is
    given once and never stored. ``level`` defaults to ``act`` for a local app and ``read`` for a
    cloud one; a cloud app gets an end date when none is given and may have none allowed while cloud apps only
    read (:func:`may_allow`).

    Raises:
        Invalid: a field that cannot be set (``catalog.check``), a cloud app while the connector
            listener is not configured (field ``kind``, the sentence says why), or one app more than a user
            may have (``CONNECTOR_MAX_APPS``, field ``name``).
    """
    from core.connector import limits  # limits imports nothing of the connector; read at call time all the same
    with connection() as conn:
        count = conn.execute("SELECT COUNT(*) FROM connected_apps WHERE user_id = ?", (user.id,)).fetchone()[0]
    if count >= limits.max_apps():
        raise Invalid("name", f"You have {count} connected apps, the most one person may have here. Remove one you "
                              "no longer use first.")
    kind = _kind(kind)
    clean = clean_name(name)
    level = _level(level if level is not None else ("read" if kind == CLOUD else "act"))
    wanted_allowed = _list(allowed, "allowed")
    if kind == CLOUD:
        why = network.unavailable()
        if why is not None:
            raise Invalid("kind", why)
        if level not in cloud_levels():
            raise Invalid("level", CLOUD_READS_ONLY)
        if wanted_allowed and not may_allow(kind):
            raise Invalid("allowed", NO_ALLOWED)
    stored, allowed_t = catalog.check(user, _list(addons, "addons"), level, wanted_allowed)
    expiry = cloud_expiry(expires_at) if kind == CLOUD else parse_expiry(expires_at)
    app_id = uuid.uuid4().hex[:12]
    with connection() as conn:
        raw, token = users.insert_token(conn, user.id, CLOUD_LABEL if kind == CLOUD else MCP_LABEL)
        conn.execute("INSERT INTO connected_apps (id, user_id, token_id, name, addons, level, allowed, state, "
                     "expires_at, created_at, kind) VALUES (?, ?, ?, ?, ?, ?, ?, 'on', ?, ?, ?)",
                     (app_id, user.id, token.id, clean, json.dumps(list(stored)), level, json.dumps(list(allowed_t)),
                      expiry, _iso(_now()), kind))
        conn.commit()
    users.invalidate()
    _changed()
    logger.info(f"Connected app {app_id} made for user {user.id} ({kind}, level {level}, add-ons "
                f"{', '.join(stored) or 'none'})")
    app = get(user, app_id)
    assert app is not None
    return raw, app


def update(user: User, app: App, *, name: Any = _UNSET, addons: Any = _UNSET, level: Any = _UNSET,
           allowed: Any = _UNSET, state: Any = _UNSET, expires_at: Any = _UNSET) -> App:
    """Change ``user``'s ``app`` (fields left out stay; its kind never changes). Add-ons it no longer
    may see, and tools it no longer sees or that may no longer be allowed (one that now always asks),
    leave ``allowed`` on their own. A cloud app keeps an end date (at most :data:`CLOUD_MAX_DAYS` days
    away). A cloud app's ``allowed`` may be changed only while cloud apps may act (:func:`may_allow`); while they
    only read it may be emptied, and a change of anything else keeps the list the user chose.

    Raises:
        Invalid: a field that cannot be set.
    """
    new_name = app.name if name is _UNSET else clean_name(name)
    new_level = app.own_level if level is _UNSET else _level(level)
    if app.kind == CLOUD and new_level not in cloud_levels() and new_level != app.own_level:
        raise Invalid("level", CLOUD_READS_ONLY)
    if addons is _UNSET:
        offered = {t.addon for t in catalog.marked(user)}
        wanted: List[Any] = [a for a in app.addons if a in offered]
    else:
        wanted = _list(addons, "addons")
    if allowed is _UNSET:
        seen = {t.connector.name for t in catalog.visible(user, tuple(a for a in wanted if isinstance(a, str)),
                                                           new_level) if t.connector is not None and catalog.allowable(t)}
        wanted_allowed: List[Any] = [n for n in app.own_allowed if n in seen]
    else:
        wanted_allowed = _list(allowed, "allowed")
        if wanted_allowed and not may_allow(app.kind):
            raise Invalid("allowed", NO_ALLOWED)
    stored, allowed_t = catalog.check(user, wanted, new_level, wanted_allowed)
    if state is not _UNSET and state not in STATES:
        raise Invalid("state", f"state must be one of {', '.join(STATES)}")
    new_state = app.state if state is _UNSET else str(state)
    if expires_at is _UNSET:
        expiry = app.expires_at
    elif app.kind == CLOUD:
        if expires_at is None or expires_at == "":
            raise Invalid("expires_at", NEEDS_END)
        expiry = cloud_expiry(expires_at)
    else:
        expiry = parse_expiry(expires_at)
    with connection() as conn:
        conn.execute("UPDATE connected_apps SET name = ?, addons = ?, level = ?, allowed = ?, state = ?, "
                     "expires_at = ? WHERE id = ? AND user_id = ?",
                     (new_name, json.dumps(list(stored)), new_level, json.dumps(list(allowed_t)), new_state, expiry,
                      app.id, user.id))
        conn.commit()
    _changed()
    updated = get(user, app.id)
    assert updated is not None
    return updated


def remove(user: User, app: App) -> None:
    """Delete ``user``'s ``app`` and its token: its next call is refused (its held calls and
    record go with it; core/connector/held.py ``close_app`` closes the open ones first)."""
    with connection() as conn:
        conn.execute("DELETE FROM user_tokens WHERE id = ? AND user_id = ?", (app.token_id, user.id))
        conn.execute("DELETE FROM connected_apps WHERE id = ? AND user_id = ?", (app.id, user.id))
        conn.commit()
    users.invalidate()
    _changed()
    _touched.pop(app.id, None)
    logger.info(f"Connected app {app.id} of user {user.id} removed")


def touch(app: App, client: str) -> bool:
    """Record that ``app`` made a call from ``client`` (at most once per
    :data:`TOUCH_INTERVAL_SECONDS` unless the address changed). Returns True for the app's
    first call ever (once, even when two first calls race). Never raises."""
    client = (client or "")[:CLIENT_MAX]
    now = time.monotonic()
    if app.last_used_at is None and app.id not in _touched:
        _touched[app.id] = now
        try:
            with connection() as conn:
                first = conn.execute("UPDATE connected_apps SET last_used_at = ?, last_client = ? WHERE id = ? "
                                     "AND user_id = ? AND last_used_at IS NULL",
                                     (_iso(_now()), client, app.id, app.user_id)).rowcount == 1
                conn.commit()
            return first
        except Exception as e:
            logger.warning(f"Could not record connected app use: {e}")
            return False
    if client == app.last_client and now - _touched.get(app.id, -TOUCH_INTERVAL_SECONDS) < TOUCH_INTERVAL_SECONDS:
        return False
    _touched[app.id] = now
    try:
        with connection() as conn:
            conn.execute("UPDATE connected_apps SET last_used_at = ?, last_client = ? WHERE id = ? AND user_id = ?",
                         (_iso(_now()), client, app.id, app.user_id))
            conn.commit()
    except Exception as e:
        logger.warning(f"Could not record connected app use: {e}")
    return False
