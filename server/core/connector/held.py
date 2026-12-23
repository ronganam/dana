"""Held calls: a connector call that waits for the user's OK (docs/connector.md, "Held
calls"; table ``held_calls``).

:func:`hold` stores the call with its approval card (``core/approval_text.describe``,
saying which app asks: ``approval_text.asked_by``),
writes it to "What Dana did" as an approval (why ``connector``, the app's name) and
emits :data:`ASKED` (core.events) for the surfaces that show the card. The MCP call
then :func:`wait`\\ s up to :func:`hold_seconds` for the answer. The user answers with
:func:`answer`: approving runs the tool through ``registry.execute`` as the user, once
(a second approve, from anywhere, finds it decided), after checking again that the app
and the tool are still there; denying ends it. Unanswered, it expires after
:func:`hold_minutes` (:func:`expire_due`, run by :func:`run_loop` and before every
lookup). Each end emits :data:`DECIDED` with the status.

The same call again from the same app (same tool and arguments) while one is open is
that held call; within :data:`REPEAT_SECONDS` of a finished one (approved, denied,
failed), its outcome: a retry never runs twice. At most :data:`MAX_OPEN` open per app.
State lives in the database, so a restart in between loses nothing but the waiting
MCP call itself.

While every connected app is paused (core/connector/state.py) a waiting held call cannot be
approved (:func:`answer` leaves it waiting: :data:`PAUSED`); it may be denied, and expires as
usual. A send whose app reached its sends for the day (core/connector/limits.py) ends ``failed``
when approved.

Statuses: ``waiting`` → ``running`` (approved, the tool runs) → ``approved`` (it ran) or
``failed`` (it reported an error, or was no longer available); ``waiting`` →
``denied`` / ``expired``.
"""

import asyncio
import datetime
import hashlib
import json
import logging
import math
import os
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core import action_log, approval_text, events, tool_failure, undo, users
from core.addons import registry
from core.addons.addon import Tool, find_tool
from core.connector import apps, catalog, limits, record, scope, state
from core.db import connection
from core.users import User

logger = logging.getLogger(__name__)

ASKED = "core.held_call.asked"
DECIDED = "core.held_call.decided"
STATUSES = ("waiting", "running", "approved", "denied", "expired", "failed")
OPEN = ("waiting", "running")
FINAL = ("approved", "denied", "expired", "failed")
ACTIONS = ("approve", "deny")
DEFAULT_HOLD_SECONDS = 25.0
DEFAULT_HOLD_MINUTES = 10
REPEAT_SECONDS = 60
MAX_OPEN = 5
RESULT_MAX = 50_000
WIRE_RESULT_MAX = 300
# A held call still running after this long was cut off (a restart): it failed.
STUCK_MINUTES = 10
LOOP_SECONDS = 15.0
UNAVAILABLE = "That isn't available to this app any more."
PAUSED = ("Every connected app is paused, so this can't be approved now. Resume them under Connected apps first; "
          "until then it waits, and expires as usual.")

_waiters: Dict[str, asyncio.Event] = {}


def blocked(user: User, held: "Held") -> Optional[Tuple[str, str]]:
    """Why ``held`` cannot be approved now, ``(code, sentence)``, or None: every app is paused (``paused``), or its
    app may only read now while the call acts (``reads_only``: an app over the internet once cloud apps only read).
    It then waits as it is, and may be denied or expire."""
    if state.paused():
        return "paused", PAUSED
    app = apps.get(user, held.app_id)
    if app is not None and not app.acts and app.own_level in catalog.ACTING:
        return "reads_only", apps.APPROVE_READS_ONLY
    return None


class TooMany(Exception):
    """The app already has :data:`MAX_OPEN` calls waiting for the user."""


class TooLong(Exception):
    """The call's approval card would be cut (``approval_text.too_long``): the user could not read in
    full what they would approve, so it is refused, never held."""


@dataclass(frozen=True)
class Held:
    """One held call."""
    id: str
    user_id: str
    app_id: str
    tool: str
    name: str
    args: Dict[str, Any]
    card: Dict[str, Any]
    status: str
    result: str
    log_id: str
    surface: str
    created_at: str
    expires_at: str
    decided_at: Optional[str]


def hold_seconds() -> float:
    """How long a held MCP call waits for the answer before it returns (``CONNECTOR_HOLD_SECONDS``, 25)."""
    try:
        value = float(os.getenv("CONNECTOR_HOLD_SECONDS") or DEFAULT_HOLD_SECONDS)
    except ValueError:
        return DEFAULT_HOLD_SECONDS
    # nan and inf are not a wait (the connector listener refuses to start with them: core/connector/network.py)
    return max(0.0, value) if math.isfinite(value) else DEFAULT_HOLD_SECONDS


def hold_minutes() -> int:
    """How long a held call waits for the user before it expires (``CONNECTOR_HOLD_MINUTES``, 10)."""
    try:
        return max(1, int(os.getenv("CONNECTOR_HOLD_MINUTES") or DEFAULT_HOLD_MINUTES))
    except ValueError:
        return DEFAULT_HOLD_MINUTES


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _iso(dt: datetime.datetime) -> str:
    return dt.isoformat(timespec="microseconds")


def _key(args: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(dict(args), sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _held(row: Mapping[str, Any]) -> Held:
    return Held(id=row["id"], user_id=row["user_id"], app_id=row["app_id"], tool=row["tool"], name=row["name"],
                args=json.loads(row["args"]), card=json.loads(row["card"]), status=row["status"],
                result=row["result"], log_id=row["log_id"], surface=row["surface"], created_at=row["created_at"],
                expires_at=row["expires_at"], decided_at=row["decided_at"])


def get(user: User, held_id: str) -> Optional[Held]:
    """One of ``user``'s held calls (None: unknown or another user's)."""
    expire_due()
    with connection() as conn:
        row = conn.execute("SELECT * FROM held_calls WHERE id = ? AND user_id = ?", (held_id, user.id)).fetchone()
    return _held(row) if row else None


def of_app(app: apps.App, held_id: str) -> Optional[Held]:
    """One of ``app``'s held calls (None: unknown, another app's or another user's)."""
    expire_due()
    with connection() as conn:
        row = conn.execute("SELECT * FROM held_calls WHERE id = ? AND app_id = ? AND user_id = ?",
                           (held_id, app.id, app.user_id)).fetchone()
    return _held(row) if row else None


def open_for(user: User) -> List[Held]:
    """``user``'s held calls still waiting for them, oldest first."""
    expire_due()
    with connection() as conn:
        rows = conn.execute("SELECT * FROM held_calls WHERE user_id = ? AND status = 'waiting' "
                            "ORDER BY created_at, id", (user.id,)).fetchall()
    return [_held(r) for r in rows]


def same(app: apps.App, user: User, tool: Tool, args: Dict[str, Any]) -> Optional[Held]:
    """The held call this call of ``tool`` from ``app`` would be (:func:`hold` gives it again instead of a new
    one): the same call open, or finished within :data:`REPEAT_SECONDS`; None when it would be new."""
    expire_due()
    recent = _iso(_now() - datetime.timedelta(seconds=REPEAT_SECONDS))
    with connection() as conn:
        row = conn.execute("SELECT * FROM held_calls WHERE app_id = ? AND user_id = ? AND tool = ? AND args_key = ? "
                           "AND (status IN ('waiting', 'running') OR (status IN ('approved', 'denied', 'failed') "
                           "AND decided_at >= ?)) ORDER BY created_at DESC LIMIT 1",
                           (app.id, user.id, tool.name, _key(args), recent)).fetchone()
    return _held(row) if row else None


def open_count(app: apps.App, user: User) -> int:
    """How many of ``app``'s held calls wait for the user now (or run)."""
    with connection() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM held_calls WHERE app_id = ? AND user_id = ? "
                                "AND status IN ('waiting', 'running')", (app.id, user.id)).fetchone()[0])


def hold(app: apps.App, user: User, tool: Tool, args: Dict[str, Any]) -> Tuple[Held, bool]:
    """Hold this call of ``tool`` from ``app`` for ``user``'s OK. Returns the held call and
    whether it is new (False: the same call is open, or finished moments ago).

    Raises:
        TooMany: the app has :data:`MAX_OPEN` calls waiting already.
        TooLong: its card would be cut.
    """
    assert tool.connector is not None
    key = _key(args)
    found = same(app, user, tool, args)
    if found is not None:
        return found, False
    if open_count(app, user) >= MAX_OPEN:
        raise TooMany(app.id)
    card = approval_text.asked_by(approval_text.describe(tool.name, args, user), app.name)
    if approval_text.too_long(card):
        raise TooLong(app.id)
    log_id = action_log.approval_asked(user, tool.name, args, action_log.Why("connector", app.id, app.name))
    now = _now()
    held_id = uuid.uuid4().hex
    expires = _iso(now + datetime.timedelta(minutes=hold_minutes()))
    with connection() as conn:
        conn.execute("INSERT INTO held_calls (id, user_id, app_id, tool, name, args, args_key, card, status, log_id, "
                     "created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?, ?)",
                     (held_id, user.id, app.id, tool.name, tool.connector.name,
                      json.dumps(args, ensure_ascii=False, default=str), key,
                      json.dumps(card, ensure_ascii=False, default=str), log_id, _iso(now), expires))
        conn.commit()
    held = get(user, held_id)
    assert held is not None
    logger.info(f"Held call {held_id}: {tool.name} from connected app {app.id} of user {user.id}")
    events.emit(ASKED, user, held_id=held_id, app_id=app.id, app=app.name, tool=tool.name, name=held.name,
                title=str(card.get("title") or tool.name), expires_at=record.wire_time(expires))
    return held, True


async def wait(user: User, held: Held, seconds: Optional[float] = None) -> Held:
    """``held`` once it is decided, or as it is after ``seconds`` (default :func:`hold_seconds`)."""
    if held.status in FINAL:
        return held
    event = _waiters.setdefault(held.id, asyncio.Event())
    try:
        await asyncio.wait_for(event.wait(), hold_seconds() if seconds is None else seconds)
    except asyncio.TimeoutError:
        pass
    return get(user, held.id) or held


def _finish(user: User, held: Held, status: str, result: str = "", *, surface: str = "",
            undos: Tuple[str, ...] = ()) -> Held:
    """Store the end of a held call (its row already claimed) and tell everyone who waits."""
    result = result[:RESULT_MAX]
    with connection() as conn:
        conn.execute("UPDATE held_calls SET status = ?, result = ?, surface = ?, decided_at = ? "
                     "WHERE id = ? AND user_id = ?",
                     (status, result, surface[:40], _iso(_now()), held.id, user.id))
        conn.commit()
    record.settle(user, held.id, status, len(result))
    answer = {"approved": "approved", "failed": "approved", "denied": "denied"}.get(status, "no_answer")
    action_log.approval_answered(user, held.log_id, answer, result=result if answer == "approved" else "",
                                 undos=undos, surface=surface)
    app = apps.get(user, held.app_id)
    events.emit(DECIDED, user, held_id=held.id, app_id=held.app_id, app=app.name if app else "", tool=held.tool,
                name=held.name, title=str(held.card.get("title") or held.tool), status=status, surface=surface)
    waiter = _waiters.pop(held.id, None)
    if waiter is not None:
        waiter.set()
    with connection() as conn:
        row = conn.execute("SELECT * FROM held_calls WHERE id = ? AND user_id = ?", (held.id, user.id)).fetchone()
    return _held(row)


def _available(user: User, held: Held) -> Optional[Tool]:
    """The tool, when the app still sees it and the user still has it."""
    app = apps.get(user, held.app_id)
    tool = find_tool(held.tool)
    if app is None or not app.usable or tool is None or not registry.has_tool(user, tool.name):
        return None
    return tool if any(t.name == tool.name for t in apps.tools(app, user)) else None


async def _run(user: User, held: Held, tool: Tool, surface: str) -> Held:
    # Approved, it is still the app's work: its tools, its add-ons (core/connector/scope.py).
    with users.acting_as(user), scope.acting_for(user, held.app_id), registry.running(tool), \
            action_log.answering(tool.name), undo.collect() as undos:
        try:
            value = await registry.execute(user, tool.name, held.args)
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
            status = "failed" if tool_failure.looks_failed(text) else "approved"
        except registry.ToolNotAvailable:
            text, status = UNAVAILABLE, "failed"
        except Exception as e:
            # One line in the log; never the exception's text to the app (tool_failure reads only its type).
            logger.warning(f"Held call {held.id} ({tool.name}) failed for user {user.id}: {type(e).__name__}: {e}")
            text, status = f"Error: {tool_failure.sentence(tool.name, 'Error', e)}", "failed"
    return _finish(user, held, status, text, surface=surface, undos=tuple(u["id"] for u in undos))


async def answer(user: User, held_id: str, action: str, *, surface: str = "") -> Tuple[Optional[Held], bool]:
    """``user`` approves or denies held call ``held_id`` (from ``surface``: "web", "phone"…).
    Returns the held call as it is now (None: unknown or another user's) and whether this
    answer decided it (False: it was decided or expired already). Approving runs the tool
    once, as ``user``, when the app and the tool are still there.

    Raises:
        ValueError: an unknown action.
    """
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
    held = get(user, held_id)
    if held is None or held.status != "waiting":
        return held, False
    stop = blocked(user, held) if action == "approve" else None
    if stop is not None:
        # Every connected app is paused, or its app only reads now: nothing of it runs; it waits (and expires) as it is.
        logger.info(f"Held call {held.id}: approval refused ({stop[0]})")
        return held, False
    claim = "running" if action == "approve" else "denied"
    with connection() as conn:
        won = conn.execute("UPDATE held_calls SET status = ?, surface = ?, decided_at = ? "
                           "WHERE id = ? AND user_id = ? AND status = 'waiting' AND expires_at > ?",
                           (claim, surface[:40], _iso(_now()), held.id, user.id, _iso(_now()))).rowcount
        conn.commit()
    if not won:
        return get(user, held_id), False
    logger.info(f"Held call {held.id} {action}d by user {user.id} ({surface or 'no surface'})")
    if action == "deny":
        return _finish(user, held, "denied", surface=surface), True
    tool = _available(user, held)
    if tool is None:
        return _finish(user, held, "failed", UNAVAILABLE, surface=surface), True
    if catalog.tool_class(tool, held.args) == limits.SEND_CLASS:
        reached = limits.before_send(user.id, held.app_id)
        if reached is not None:
            return _finish(user, held, "failed", f"Error: {reached.sentence}", surface=surface), True
    # Shielded: a client that goes away does not cut the tool off halfway.
    return await asyncio.shield(asyncio.ensure_future(_run(user, held, tool, surface))), True


def expire_due() -> int:
    """End every user's held calls that waited past their expiry (and any cut off while
    running, as failed); returns how many."""
    now = _now()
    stuck = _iso(now - datetime.timedelta(minutes=STUCK_MINUTES))
    with connection() as conn:
        # scoped: server-wide expiry of everyone's held calls; each is ended as its own user below
        rows = conn.execute("SELECT * FROM held_calls WHERE (status = 'waiting' AND expires_at <= ?) "
                            "OR (status = 'running' AND decided_at <= ?)", (_iso(now), stuck)).fetchall()
    ended = 0
    for row in rows:
        held = _held(row)
        user = users.get(held.user_id)
        if user is None:
            continue
        status = "expired" if held.status == "waiting" else "failed"
        with connection() as conn:
            won = conn.execute("UPDATE held_calls SET status = ?, decided_at = ? WHERE id = ? AND user_id = ? "
                               "AND status = ?", (status, _iso(now), held.id, user.id, held.status)).rowcount
            conn.commit()
        if won:
            _finish(user, held, status, "" if status == "expired" else "Dana stopped before it finished.")
            ended += 1
    return ended


def close_app(user: User, app: apps.App) -> int:
    """End ``app``'s open held calls before it is removed (as expired: nobody answered); returns how many."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM held_calls WHERE app_id = ? AND user_id = ? AND status = 'waiting'",
                            (app.id, user.id)).fetchall()
    ended = 0
    for row in rows:
        with connection() as conn:
            won = conn.execute("UPDATE held_calls SET status = 'expired' WHERE id = ? AND user_id = ? "
                               "AND status = 'waiting'", (row["id"], user.id)).rowcount
            conn.commit()
        if won:
            _finish(user, _held(row), "expired")
            ended += 1
    return ended


async def run_loop() -> None:
    """Expire held calls every :data:`LOOP_SECONDS` for as long as the server runs (core/server.py)."""
    while True:
        try:
            expire_due()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Held calls: an expiry pass failed; the loop goes on")
        await asyncio.sleep(LOOP_SECONDS)


def to_wire(user: User, held: Held) -> Dict[str, Any]:
    """A held call as the API sends it: its app, the tool's connector name and class, the card,
    the status and times; the start of the result once it ran."""
    app = apps.get(user, held.app_id)
    tool = find_tool(held.tool)
    out: Dict[str, Any] = {"id": held.id, "app": {"id": held.app_id, "name": app.name if app else ""},
                           "tool": held.name, "class": catalog.tool_class(tool, held.args) if tool else "",
                           "card": held.card, "status": held.status, "asked_at": record.wire_time(held.created_at),
                           "expires_at": record.wire_time(held.expires_at)}
    if held.decided_at:
        out["decided_at"] = record.wire_time(held.decided_at)
    if held.surface:
        out["surface"] = held.surface
    stop = blocked(user, held) if held.status == "waiting" else None
    if stop is not None and stop[0] != "paused":
        out["blocked"] = stop[1]  # why it cannot be approved now (the switch has its own flag, ``paused``)
    if held.result and held.status in ("approved", "failed"):
        out["result"] = held.result if len(held.result) <= WIRE_RESULT_MAX else held.result[:WIRE_RESULT_MAX - 1] + "…"
    return out
