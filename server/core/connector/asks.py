"""What each ``ask_dana`` call came to (docs/connector.md, "ask_dana"; table ``connector_asks``).

An ask is one turn of Dana's agent in the app's own session (``connector-<app id>``),
known to the app by its ``action_id``. Its row says where that turn is:
``working``, ``waiting_for_user`` (an approval, a pick, the step limit: ``reply`` says
which), ``answered`` (``reply`` is Dana's), ``failed``, ``superseded`` (a later ask
of the app came while this one still waited for the user) or ``expired`` (the user did
not answer within ``CONNECTOR_HOLD_MINUTES``, core/connector/scope.py). A run that ends in the
session settles the app's open ask (:func:`settle`, a finish listener of
``core.runs``): the turn's own run, or the run that resumes it once the user answered.
So an action id keeps answering for its own call after the app asks again.
"""

import datetime
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from core import approval_text
from core.text import untrusted
from core.connector import held, record
from core.db import get_db_connection
from core.runs import Run, runs
from core.session import APP_SESSION_PREFIX, get_pending
from core.users import User

SESSION_PREFIX = APP_SESSION_PREFIX  # an app's own session: connector-<app id>
ACTION_PREFIX = "ask_"
WORKING, WAITING, ANSWERED, FAILED, SUPERSEDED, EXPIRED = ("working", "waiting_for_user", "answered", "failed",
                                                            "superseded", "expired")
EXPIRED_REPLY = "Nobody answered in time, so nothing was done."
OPEN = (WORKING, WAITING)


@dataclass(frozen=True)
class Ask:
    """One ``ask_dana`` call: its action id, app, status and reply (or what it waits for)."""
    id: str
    app_id: str
    status: str
    reply: str


def session_of(app_id: str) -> str:
    """The session a connected app's asks run in."""
    return SESSION_PREFIX + app_id


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def _ask(row: Any) -> Ask:
    return Ask(id=row["id"], app_id=row["app_id"], status=row["status"], reply=row["reply"])


def start(user: User, app_id: str, action_id: str) -> None:
    """A new ask of ``app_id`` is working; the app's earlier one still waiting for the user is
    superseded, and asks older than the record's retention go."""
    now = _now()
    cutoff = (datetime.datetime.now(datetime.timezone.utc)
              - datetime.timedelta(days=record.retention_days())).isoformat(timespec="microseconds")
    with get_db_connection() as conn:
        conn.execute("UPDATE connector_asks SET status = ?, updated_at = ? WHERE user_id = ? AND app_id = ? "
                     "AND status IN (?, ?)", (SUPERSEDED, now, user.id, app_id, *OPEN))
        conn.execute("DELETE FROM connector_asks WHERE user_id = ? AND app_id = ? AND created_at < ?",
                     (user.id, app_id, cutoff))
        conn.execute("INSERT INTO connector_asks (id, user_id, app_id, status, created_at, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (action_id, user.id, app_id, WORKING, now, now))
        conn.commit()


def get(user: User, app_id: str, action_id: str) -> Optional[Ask]:
    """The ask ``action_id`` of ``app_id``, or None."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM connector_asks WHERE id = ? AND user_id = ? AND app_id = ?",
                           (action_id, user.id, app_id)).fetchone()
    return _ask(row) if row else None


def _latest_open(user: User, app_id: str) -> Optional[Ask]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM connector_asks WHERE user_id = ? AND app_id = ? AND status IN (?, ?) "
                           "ORDER BY created_at DESC LIMIT 1", (user.id, app_id, *OPEN)).fetchone()
    return _ask(row) if row else None


def _set(user: User, action_id: str, status: str, reply: str) -> None:
    with get_db_connection() as conn:
        conn.execute("UPDATE connector_asks SET status = ?, reply = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                     (status, reply, _now(), action_id, user.id))
        conn.commit()


def prompt_expired(pending: Optional[Dict[str, Any]], session_id: str, at: Optional[float] = None) -> bool:
    """``pending`` (a session's open approval / pick) was asked for a connected app (in its session, or in
    work done for it anywhere else: ``for_app``, a watch the app made) longer ago than a held call waits
    (``CONNECTOR_HOLD_MINUTES``)."""
    if not pending or not (str(session_id or "").startswith(SESSION_PREFIX) or pending.get("for_app")):
        return False
    asked = pending.get("asked_at")
    if not isinstance(asked, (int, float)):
        return True
    return (at if at is not None else time.time()) - asked > held.hold_minutes() * 60


def expire(user: User, app_id: str) -> None:
    """The app's ask that waited for the user expired unanswered."""
    found = _latest_open(user, app_id)
    if found is not None:
        _set(user, found.id, EXPIRED, EXPIRED_REPLY)


def waits_for_user(user: User, session_id: str) -> Optional[str]:
    """What the session waits for from the user, in a sentence (None: nothing)."""
    pending = get_pending(user.id, session_id) or {}
    status = pending.get("status")
    if status in ("pending_approval", "tool_call") and pending.get("tool_name"):
        card = approval_text.describe(str(pending["tool_name"]), pending.get("tool_args"), user)
        # The card's title and a pick's prompt can quote what others wrote: framed (docs/connector.md, "Results").
        return ("Dana is waiting for the user's approval in the Dana app. Ask them to approve or deny it there. "
                + untrusted("the approval's title", str(card["title"])))
    if status == "awaiting_selection":
        return ("Dana asks the user to choose, in the Dana app. "
                + untrusted("what Dana asks the user to choose", str(pending.get("prompt") or "")))
    if status == "iterations_exceeded":
        return "Dana stopped after the most steps it takes for a connected app's request; it is not continued."
    return None


def outcome(user: User, session_id: str, events: List[Dict[str, Any]]) -> Tuple[str, str]:
    """How a run in an ask session ended: ``(status, reply)``."""
    waiting = waits_for_user(user, session_id)
    if waiting is not None:
        return WAITING, waiting
    for event in reversed(events):
        kind = event.get("type")
        if kind == "final":
            return ANSWERED, str(event.get("content") or "")
        if kind == "error":
            return FAILED, str(event.get("message") or "Dana failed to answer.")
        if kind == "cancelled":
            return FAILED, "The turn was cancelled."
    return FAILED, "Dana did not answer."


def settle(run: Run) -> None:
    """A run ended in an ask session: its app's open ask takes the run's outcome."""
    if not run.session_id.startswith(SESSION_PREFIX):
        return
    app_id = run.session_id[len(SESSION_PREFIX):]
    found = _latest_open(run.user, app_id)
    if found is None:
        return
    status, reply = outcome(run.user, run.session_id, run.events)
    _set(run.user, found.id, status, reply)


def current(user: User, app_id: str, action_id: str) -> Optional[Ask]:
    """The ask ``action_id`` of ``app_id`` as it is now (None: no such ask): an open one is
    ``working`` while a run of its session goes (the turn, or its resume after the user
    answered); one left ``working`` with no run (the server restarted) is read from the
    session."""
    found = get(user, app_id, action_id)
    if found is None or found.status not in OPEN:
        return found
    sid = session_of(app_id)
    if runs.active(user.id, sid) is not None:
        return Ask(found.id, found.app_id, WORKING, "")
    if prompt_expired(get_pending(user.id, sid), sid):
        _set(user, found.id, EXPIRED, EXPIRED_REPLY)
        return Ask(found.id, found.app_id, EXPIRED, EXPIRED_REPLY)
    if found.status == WORKING:
        waiting = waits_for_user(user, sid)
        status, reply = (WAITING, waiting) if waiting is not None else (FAILED, "Dana stopped before answering.")
        _set(user, found.id, status, reply)
        return Ask(found.id, found.app_id, status, reply)
    return found


runs.add_finish_listener(settle)
