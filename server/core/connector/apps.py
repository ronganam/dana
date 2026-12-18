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
``act``: changes too), the ``acts_outside`` tools it may run without asking
(``allowed``), a state (``on`` | ``paused``) and an optional expiry. A paused or
expired app, one whose token or user is gone, and every app while all are paused
(core/connector/state.py), is no app at all for ``/mcp`` (:func:`for_token`,
and the connector listener's check of :func:`by_token`: 401 like a wrong token).

A cloud app, while its sign-in is a static key, keeps three rules whatever a client
sends (:func:`create`, :func:`update`): it always has an end date (default
:data:`CLOUD_DAYS` days, at most :data:`CLOUD_MAX_DAYS`), its ``allowed`` list stays
empty (every call that acts outside Dana asks the user, each time), and its level is
``read`` unless the user chooses ``act``. It can be made only while the connector
listener is configured (core/connector/network.py). Deleting an app revokes its token;
turning an add-on off for a user takes it out of their apps (the database does it:
migration ``m0018_connector``). Every lookup is scoped to the user.
"""

import datetime
import json
import logging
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
NO_ALLOWED = ("A cloud app asks you before anything that acts outside Dana, every time: nothing can be allowed "
              "to run without asking.")
NEEDS_END = f"A cloud app always has an end date, at most {CLOUD_MAX_DAYS} days away."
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


def _app(row: sqlite3.Row) -> App:
    return App(id=row["id"], user_id=row["user_id"], name=row["name"], token_id=row["token_id"],
               addons=tuple(json.loads(row["addons"] or "[]")), level=row["level"],
               allowed=tuple(json.loads(row["allowed"] or "[]")), state=row["state"], expires_at=row["expires_at"],
               created_at=row["created_at"], last_used_at=row["last_used_at"], last_client=row["last_client"],
               kind=row["kind"] if row["kind"] in KINDS else LOCAL)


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
    cloud one; a cloud app gets an end date when none is given and may have none allowed.

    Raises:
        Invalid: a field that cannot be set (``catalog.check``), a cloud app while the connector
            listener is not configured (field ``kind``, the sentence says why), or one app more than a user
            may have (``CONNECTOR_MAX_APPS``, field ``name``).
    """
    from core.connector import limits  # limits imports nothing of the connector; read at call time all the same
    with get_db_connection() as conn:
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
        if wanted_allowed:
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
    away) and an empty ``allowed``.

    Raises:
        Invalid: a field that cannot be set.
    """
    new_name = app.name if name is _UNSET else clean_name(name)
    new_level = app.level if level is _UNSET else _level(level)
    if addons is _UNSET:
        offered = {t.addon for t in catalog.marked(user)}
        wanted: List[Any] = [a for a in app.addons if a in offered]
    else:
        wanted = _list(addons, "addons")
    if allowed is _UNSET:
        seen = {t.connector.name for t in catalog.visible(user, tuple(a for a in wanted if isinstance(a, str)),
                                                           new_level) if t.connector is not None and catalog.allowable(t)}
        wanted_allowed: List[Any] = [n for n in app.allowed if n in seen]
    else:
        wanted_allowed = _list(allowed, "allowed")
    if app.kind == CLOUD and wanted_allowed:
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
