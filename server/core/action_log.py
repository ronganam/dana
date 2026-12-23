"""What Dana did: a lasting, per-user log of the writes Dana made on its own
and of every approval (docs/agent-actions.md, "What Dana did").

Two kinds of rows (table ``action_log``, core migration ``m0015_action_log``):

- ``action``: a write tool (``is_write``) run outside a chat turn, recorded
  by :func:`core.addons.registry.execute` through :func:`logged`: a watch's
  tool action, an agent run a watch started, a trigger, a job or event
  handler, a live activity's button, a learned phrase, any run in a session an
  addon owns (why ``jobs``: a job's run, its resumed approvals and the messages
  typed in its chat; ``core.session_runner``), a connected app's call (why
  ``connector``, the app's id and name; core/connector/). Outcome ``done`` or
  ``failed``; the undo ids it registered (core/undo.py) ride along and are
  offered while still valid.
- ``approval``: a call that waited for the user's OK, from any surface (the
  chat's card on the web, the phone or Telegram; a coding agent's permission
  request answered from the phone; a connected app's held call:
  core/connector/held.py; a text the user sent with a tap on it: :func:`tapped`,
  why ``tap``). :func:`approval_asked` writes it with
  outcome ``asked``; :func:`approval_answered` sets ``approved`` / ``denied``
  / ``no_answer``, when and where.

**Why** (:class:`Why`): what made Dana do it. Entry points say so with
:func:`because` (``kind``, a reference, a label in words); the innermost one
wins. A chat turn (core/runs.py starts every run inside :func:`turn`; realtime
voice and Telegram updates too) marks the work as the user's own: its writes
are not logged, since the user saw them happen. Work no entry point named is
logged with why ``background``.

Rows are the user's own: every read is scoped to the asking user. Old rows go
after :func:`retention_days` (server setting ``action_log_days``, env
``ACTION_LOG_DAYS``, default 180), pruned at most hourly as rows are written.
"""
from __future__ import annotations

import contextlib
import contextvars
import datetime
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple, Union

from core import approval_text, clock, server_settings, undo
from core.addons.hooks import MaybeSent
from core.db import connection, get_db_connection
from core.users import User

logger = logging.getLogger(__name__)

KINDS = ("action", "approval")
WHY_KINDS = ("chat", "watch", "job", "jobs", "event", "live", "shortcut", "agent", "connector", "tap", "background")
OUTCOMES = ("done", "failed", "asked", "approved", "denied", "no_answer")
ANSWERS = ("approved", "denied", "no_answer")
DEFAULT_DAYS = 180
MIN_DAYS, MAX_DAYS = 7, 3650
SETTING = "action_log_days"
TITLE_MAX, DETAIL_MAX, RESULT_MAX, LABEL_MAX, REF_MAX = 200, 1000, 300, 120, 200
PAGE_MAX = 200
PRUNE_EVERY = 3600


@dataclass(frozen=True)
class Why:
    """What made Dana act: ``kind`` (one of :data:`WHY_KINDS`), the thing's id
    (a watch id, a job key, an event name, a live activity id, a session id)
    and a label in words."""
    kind: str
    ref: str = ""
    label: str = ""

    def to_json(self) -> Dict[str, str]:
        out = {"kind": self.kind}
        if self.ref:
            out["ref"] = self.ref
        if self.label:
            out["label"] = self.label
        return out


class _Interactive:
    def __repr__(self) -> str:
        return "INTERACTIVE"


INTERACTIVE = _Interactive()
BACKGROUND = Why("background")
_origin: contextvars.ContextVar[Union[Why, _Interactive, None]] = contextvars.ContextVar("action_origin",
                                                                                         default=None)
# The undo ids of the logged call running in this context (nested writes add theirs to it).
_open: contextvars.ContextVar[Optional[List[str]]] = contextvars.ContextVar("action_log_open", default=None)
# The tool whose call the user just approved on its card, while that call runs (:func:`answering`).
_approved: contextvars.ContextVar[str] = contextvars.ContextVar("action_approved", default="")
_last_prune = 0.0


def _cut(value: Any, limit: int, *, oneline: bool = True) -> str:
    text = " ".join(str(value or "").split()) if oneline else str(value or "").strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


@contextlib.contextmanager
def because(kind: str, ref: Any = "", label: Any = "") -> Iterator[Why]:
    """Run the block (and tasks started inside it) as Dana's own work for
    ``kind`` (one of :data:`WHY_KINDS`): its write tools are logged with this why."""
    if kind not in WHY_KINDS:
        raise ValueError(f"why kind must be one of {', '.join(WHY_KINDS)}")
    why = Why(kind, _cut(ref, REF_MAX), _cut(label, LABEL_MAX))
    token = _origin.set(why)
    opened = _open.set(None)  # a new entry point: not part of a logged call around it
    try:
        yield why
    finally:
        _open.reset(opened)
        _origin.reset(token)


@contextlib.contextmanager
def turn() -> Iterator[None]:
    """Mark the block as the user's own chat turn (its writes are not logged),
    unless an entry point already said why Dana is working (a watch's run)."""
    token = _origin.set(INTERACTIVE) if _origin.get() is None else None
    try:
        yield
    finally:
        if token is not None:
            _origin.reset(token)


@contextlib.contextmanager
def answering(tool: str = "") -> Iterator[None]:
    """Run a call the user just approved: its approval row records it, so it is not logged again.
    ``tool``: the call's tool, which can then tell (:func:`approved`) that its card was answered."""
    token, said = _origin.set(INTERACTIVE), _approved.set(tool)
    try:
        yield
    finally:
        _approved.reset(said)
        _origin.reset(token)


def approved(tool: str) -> bool:
    """The user said yes to this very call of ``tool`` on its card. False for a call that ran without one,
    and for calls another approved tool makes."""
    return bool(tool) and _approved.get() == tool


def chat_why(session_id: str) -> Why:
    """The current why, with the session when it is a chat turn (an approval asked in chat)."""
    why = current_why()
    return Why("chat", _cut(session_id, REF_MAX), "Chat") if why.kind == "chat" else why


def interactive() -> bool:
    """The current work is a chat turn of the user's."""
    return _origin.get() is INTERACTIVE


def current_why() -> Why:
    """Why the current work happens (``background`` when nobody said; a chat turn answers ``chat``)."""
    origin = _origin.get()
    if origin is INTERACTIVE:
        return Why("chat")
    return origin if isinstance(origin, Why) else BACKGROUND


def _utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def _describe(user: User, tool: str, args: Mapping[str, Any]) -> Tuple[str, str]:
    """The call in words (title, detail), as its approval card says it."""
    desc = approval_text.describe(tool, dict(args), user)
    lines = []
    if desc.get("body"):
        lines.append(f"{desc['body_label']}: {desc['body']}" if desc.get("body_label") else desc["body"])
    lines += [f"{k}: {v}" for k, v in desc.get("facts") or []]
    return _cut(desc.get("title") or tool, TITLE_MAX), _cut("\n".join(lines), DETAIL_MAX, oneline=False)


def _insert(user: User, kind: str, *, tool: str, title: str, detail: str, why: Why, outcome: str,
            result: str = "", undos: Iterable[str] = (), surface: str = "", answered: bool = False) -> str:
    entry_id = uuid.uuid4().hex
    now = _utc()
    with connection() as conn:
        conn.execute("INSERT INTO action_log (id, user_id, at, kind, tool, title, detail, why_kind, why_ref, "
                     "why_label, outcome, result, surface, answered_at, undo) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (entry_id, user.id, now, kind, tool, _cut(title, TITLE_MAX), _cut(detail, DETAIL_MAX, oneline=False), why.kind,
                      why.ref, why.label, outcome, _cut(result, RESULT_MAX), _cut(surface, 40),
                      now if answered else None, json.dumps(list(undos))))
        conn.commit()
    _maybe_prune()
    return entry_id


UNSURE = "Not known"        # how the result of a send begins that nobody knows the end of


def failed(result: Any) -> bool:
    return str(result).lstrip().lower().startswith("error")


def unsure(result: Any) -> bool:
    return str(result).startswith(UNSURE)


async def logged(user: User, tool: str, args: Mapping[str, Any], call: Callable[[], Awaitable[Any]]) -> Any:
    """Run ``call`` (write tool ``tool`` with ``args`` for ``user``) and, when
    this is not a chat turn, log it with its outcome and undo ids. A call
    inside another logged call is part of it (its undo ids join the outer row)."""
    if interactive() or _open.get() is not None:
        return await call()
    why = current_why()
    ids: List[str] = []
    token = _open.set(ids)
    outcome, result = "done", ""
    try:
        with undo.collect() as undos:
            value = await call()
        ids += [u["id"] for u in undos]
        outcome, result = ("failed" if failed(value) else "done"), str(value)
        return value
    except BaseException as e:
        outcome, result = "failed", f"Error: {e}" if str(e) else f"Error: {type(e).__name__}"
        raise
    finally:
        _open.reset(token)
        try:
            title, detail = _describe(user, tool, args)
            _insert(user, "action", tool=tool, title=title, detail=detail, why=why, outcome=outcome,
                    result=result, undos=ids)
        except Exception:
            logger.exception(f"Action log: could not record {tool} for user {user.id}")


def approval_asked(user: User, tool: str, args: Mapping[str, Any], why: Optional[Why] = None, *,
                   title: str = "", detail: str = "") -> str:
    """Log that ``tool`` waits for ``user``'s OK (outcome ``asked``) and return
    the row's id for :func:`approval_answered`. ``title`` / ``detail`` replace
    the tool's own wording (a coding agent's request is not a Dana tool)."""
    if not title:
        title, detail = _describe(user, tool, args)
    return _insert(user, "approval", tool=tool, title=title, detail=detail, why=why or current_why(),
                   outcome="asked")


def approval_answered(user: User, entry_id: Optional[str], outcome: str, *, result: Any = "",
                      undos: Iterable[str] = (), surface: str = "") -> bool:
    """Record the answer to one of ``user``'s approvals (``approved`` /
    ``denied`` / ``no_answer``), where it was given and, once approved, what
    the call returned and its undo ids. False: no such open approval of theirs
    (unknown id, another user's, already answered)."""
    if outcome not in ANSWERS:
        raise ValueError(f"outcome must be one of {', '.join(ANSWERS)}")
    if not entry_id:
        return False
    with get_db_connection() as conn:
        changed = conn.execute(
            "UPDATE action_log SET outcome = ?, result = ?, undo = ?, surface = ?, answered_at = ? "
            "WHERE id = ? AND user_id = ? AND kind = 'approval' AND outcome = 'asked'",
            (outcome, _cut(result, RESULT_MAX), json.dumps(list(undos)), _cut(surface, 40), _utc(), entry_id,
             user.id)).rowcount
        conn.commit()
    return bool(changed)


async def tapped(user: User, tool: str, args: Mapping[str, Any], call: Callable[[], Awaitable[Any]], *,
                 said: Callable[[], str]) -> Any:
    """Run ``call``, which the user just asked for with a tap on its whole text (a prepared answer's Send): logged as
    an approval of theirs (why ``tap``), in the words of ``tool`` with ``args``, asked before it runs, so one that never
    came back is listed too. A failure is its result. Once it left, the row is named what the user did (``said``:
    "You sent a mail to Gal"): it was not Dana's doing, here nor on the day's line (core/day.py)."""
    entry = approval_asked(user, tool, args, Why("tap"))
    try:
        with answering():
            value = await call()
    except MaybeSent as e:
        approval_answered(user, entry, "approved", result=f"{UNSURE}: {e}")
        raise
    except Exception as e:
        approval_answered(user, entry, "approved", result=f"Error: {e}" if str(e) else f"Error: {type(e).__name__}")
        raise
    approval_answered(user, entry, "approved", result="Sent")
    try:
        with connection() as conn:
            conn.execute("UPDATE action_log SET title = ? WHERE id = ? AND user_id = ?", (_cut(said(), TITLE_MAX), entry, user.id))
            conn.commit()
    except Exception:  # it was sent: nothing here may say it was not
        logger.exception(f"Action log: could not name what user {user.id} sent")
    return value


# --- Reading -----------------------------------------------------------------------------

def _wire_time(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    return datetime.datetime.fromisoformat(raw).astimezone(clock.get_timezone()).isoformat(timespec="seconds")


def to_wire(row: Mapping[str, Any]) -> Dict[str, Any]:
    """One row as the API sends it (empty fields left out; ``undo`` only while it can still be undone)."""
    out: Dict[str, Any] = {"id": row["id"], "at": _wire_time(row["at"]), "kind": row["kind"], "title": row["title"],
                           "why": Why(row["why_kind"], row["why_ref"], row["why_label"]).to_json(),
                           "outcome": row["outcome"]}
    for key in ("tool", "detail", "result", "surface"):
        if row[key]:
            out[key] = row[key]
    if row["answered_at"] and row["kind"] == "approval":
        out["answered_at"] = _wire_time(row["answered_at"])
    for undo_id in json.loads(row["undo"] or "[]"):
        live = undo.describe(undo_id, row["user_id"])
        if live is not None:
            out["undo"] = live
            break
    return out


def entries(user: User, *, kind: Optional[str] = None, why: Optional[str] = None, outcome: Optional[str] = None,
            query: str = "", before: str = "", limit: int = 50,
            why_ref: Optional[str] = None) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """``user``'s log, newest first, with optional filters (``kind``, the why's
    kind and its ``why_ref``, ``outcome``, words in the title / detail / why label), ``limit`` rows
    (at most :data:`PAGE_MAX`) older than the cursor ``before``. Returns the
    rows (wire form) and the cursor of the next page (None: no more).

    Raises:
        ValueError: an unknown filter value or cursor.
    """
    where, params = ["user_id = ?"], [user.id]
    if kind:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        where.append("kind = ?")
        params.append(kind)
    if why:
        if why not in WHY_KINDS:
            raise ValueError(f"why must be one of {', '.join(WHY_KINDS)}")
        where.append("why_kind = ?")
        params.append(why)
    if why_ref is not None:
        where.append("why_ref = ?")
        params.append(_cut(why_ref, REF_MAX))
    if outcome:
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
        where.append("outcome = ?")
        params.append(outcome)
    if query.strip():
        like = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(title LIKE ? ESCAPE '\\' OR detail LIKE ? ESCAPE '\\' OR why_label LIKE ? ESCAPE '\\')")
        params += [like, like, like]
    if before:
        at, _, entry_id = before.partition("|")
        if not at or not entry_id:
            raise ValueError("before is not a cursor this API gave")
        where.append("(at < ? OR (at = ? AND id < ?))")
        params += [at, at, entry_id]
    limit = max(1, min(PAGE_MAX, int(limit)))
    with get_db_connection() as conn:
        # scoped: where starts with user_id = ?
        rows = conn.execute(f"SELECT * FROM action_log WHERE {' AND '.join(where)} ORDER BY at DESC, id DESC "
                            f"LIMIT ?", (*params, limit + 1)).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    cursor = f"{rows[-1]['at']}|{rows[-1]['id']}" if more and rows else None
    return [to_wire(r) for r in rows], cursor


def get(user: User, entry_id: str) -> Optional[Dict[str, Any]]:
    """One of ``user``'s rows in wire form (None: unknown or another user's)."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM action_log WHERE id = ? AND user_id = ?", (entry_id, user.id)).fetchone()
    return to_wire(row) if row else None


# --- Retention ---------------------------------------------------------------------------

def retention_days() -> int:
    """How many days rows are kept: env ``ACTION_LOG_DAYS``, else the server setting, else 180."""
    raw = os.getenv("ACTION_LOG_DAYS") or server_settings.get(SETTING, DEFAULT_DAYS)
    try:
        return max(MIN_DAYS, min(MAX_DAYS, int(raw)))
    except (TypeError, ValueError):
        return DEFAULT_DAYS


def retention_fixed() -> bool:
    """The retention is set in env (``ACTION_LOG_DAYS``), so the app cannot change it."""
    return bool(os.getenv("ACTION_LOG_DAYS"))


def set_retention_days(days: int, *, by: Optional[str] = None) -> int:
    """Store the retention (:data:`MIN_DAYS`–:data:`MAX_DAYS`) and prune now.

    Raises:
        ValueError: out of range, or fixed in env.
    """
    if retention_fixed():
        raise ValueError("the retention is set by ACTION_LOG_DAYS on the server")
    if isinstance(days, bool) or not isinstance(days, int) or not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"retention_days must be a whole number of days from {MIN_DAYS} to {MAX_DAYS}")
    server_settings.put(SETTING, days, by=by)
    prune()
    return days


def prune() -> int:
    """Delete every user's rows older than the retention; returns how many."""
    global _last_prune
    _last_prune = time.monotonic()
    cutoff = (datetime.datetime.now(datetime.timezone.utc)
              - datetime.timedelta(days=retention_days())).isoformat(timespec="microseconds")
    with connection() as conn:
        # scoped: server-wide retention of everyone's old rows
        gone = conn.execute("DELETE FROM action_log WHERE at < ?", (cutoff,)).rowcount
        conn.commit()
    return gone


def _maybe_prune() -> None:
    if time.monotonic() - _last_prune >= PRUNE_EVERY or not _last_prune:
        try:
            prune()
        except Exception:
            logger.exception("Action log: pruning failed")
