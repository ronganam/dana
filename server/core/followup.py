"""Follow-up push: Dana's answer (or the question it waits on) reaches the user
when nobody was looking (docs/live.md, "Follow-up push").

When a run ends and no client stream got its end (core/runs.py: ``Run.attach``,
``delivered``), :func:`finished` waits :data:`GRACE` seconds (a client that
reconnects at once still gets it) and sends one ``dana_reply`` message through
``core.notify.send`` (the phone's push channel, web push, the room screens'
glance): what Dana answered, or the approval / selection it waits for, with a
short-lived action token. A newer run in the session hides the push only when a
person started it (``Run.user_started``: a message, an answer); a run Dana started
on its own (a job's queued wake) never does. A run started with ``follow_up=False`` (Telegram
answers by itself; a watch's run shows as its own live activity) and a
cancelled run send nothing. A run in a session an addon owns (``@addon.sessions``,
a job's) goes through its owner's ``push`` first: it sets ``open`` / ``title``,
or returns None and nothing is sent (a job run with no news).

``dana_reply`` (``tests/fixtures/reply_push_web.json``)::

    {"kind": "answer" | "approval" | "selection" | "error" | "steps",
     "run_id", "session_id", "session_title",
     "message_id": the thread message it is ("msg_assistant_<seq>", an approval's "msg_tool_<seq>_<call id>") | null,
     "title": "Dana" | the approval's question, "text": "…" (≤ 400 characters),
     "asked": the user's message it answers ("" when unknown),
     "call_id": the waiting call (approval), "card": core/approval_text.describe (approval),
     "options": [label, …] (selection), "actions": ["reply", "approve", "deny", "select"],
     "action_token", "token_expires_at", "open": "/chat/<session id>" (a Dana path; an addon's session may
     say another: a job's opens "/jobs/<id>"), "created_at"}

The token answers ``POST /api/followup/reply`` / ``POST /api/followup/answer``
(core/followup_api.py) without the device's credentials for
:data:`TOKEN_HOURS`; an approve / deny uses it up. Only its SHA-256 is stored
(``push_actions``). :func:`reply` and :func:`answer` are what those routes (and
Now's approval card) run: a reply continues the session like a message, an
answer resumes the waiting call it names and is refused (:class:`Gone`) once
that call was answered elsewhere.
"""

import asyncio
import datetime
import hashlib
import logging
import re
import secrets
from typing import Any, Dict, List, Optional, Tuple

from core import approval_text, notify, thread
from core.addons import registry
from core.db import get_db_connection
from core.runs import Run, runs
from core.session import format_session_history, get_pending, get_session_state, thread_state_fields
from core.session_runner import start_agent_task, start_resume_selection_task, start_resume_task
from core.users import User

logger = logging.getLogger(__name__)

KIND = "dana_reply"
GRACE = 3.0
TOKEN_HOURS = 12
TEXT_MAX = 400
ACTIONS = ("approve", "deny", "select")
_tasks: set = set()


class Gone(LookupError):
    """The waiting call the push answered is no longer waiting (answered elsewhere, or a new message came)."""


def _utc(dt: Optional[datetime.datetime] = None) -> str:
    return (dt or datetime.datetime.now(datetime.timezone.utc)).isoformat(timespec="seconds")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def install() -> None:
    """Follow every run's end from now on (idempotent; core/followup_api.py's ``setup``)."""
    runs.add_finish_listener(finished)


def finished(run: Run) -> None:
    """A run ended: unless a client stream got it, push it after :data:`GRACE` seconds."""
    if not run.follow_up or run.delivered or run.status == "cancelled":
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_later(run))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _later(run: Run) -> None:
    await asyncio.sleep(GRACE)
    if run.delivered:
        return
    newer = runs.active(run.user.id, run.session_id)
    if newer is not None and newer.user_started:
        return  # the user already went on (a new message, an answer): that run reports instead
    # A run Dana started on its own after this one (a job's queued wake) never hides its news.
    try:
        await send(run)
    except Exception:
        logger.exception(f"Follow-up push of run {run.run_id} failed")


async def send(run: Run) -> bool:
    """Push ``run``'s outcome to its user (``dana_reply``). True when a channel delivered it."""
    data = payload(run)
    if data is None:
        return False
    res = await notify.send(run.user, notify.Message(kind=KIND, data=data))
    logger.info(f"Follow-up push: {data['kind']} of run {run.run_id} → "
                + (", ".join(k for k, v in res.items() if v) or "no channel"))
    return any(res.values())


def short(text: Any, limit: int = TEXT_MAX) -> str:
    """``text`` on one line (Markdown marks and runs of spaces dropped), cut at ``limit`` with "…"."""
    s = re.sub(r"[*_`#>]+", "", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _last_event(run: Run, etype: str) -> Optional[Dict[str, Any]]:
    for event in reversed(run.events):
        if event.get("type") == etype:
            return event
    return None


def _exchange(user: User, session_id: str) -> Tuple[str, Optional[str], str]:
    """The user's last message in the session, the id of Dana's last message there (its reply, or the card of the
    call it waits on), and the session's title."""
    state = get_session_state(user.id, session_id) or {}
    if thread.is_thread(session_id):
        messages = thread_state_fields(user.id, session_id, limit=20)["messages"]
    else:
        messages = format_session_history(state.get("history") or [])
    asked = next((m.get("message") or "" for m in reversed(messages) if m.get("isUser")), "")
    said = next((m.get("id") for m in reversed(messages)
                 if not m.get("isUser") and str(m.get("id") or "").startswith(("msg_assistant_", "msg_tool_"))), None)
    return asked, said, str(state.get("title") or thread.THREAD_TITLE)


def issue_token(user: User, session_id: str, run_id: str, kind: str, call_id: str = "") -> Tuple[str, str]:
    """A new action token for one push (and when it expires, ISO UTC); expired ones are dropped."""
    token = secrets.token_urlsafe(24)
    now = datetime.datetime.now(datetime.timezone.utc)
    expires = _utc(now + datetime.timedelta(hours=TOKEN_HOURS))
    with get_db_connection() as conn:
        # scoped: server-wide expiry of push action tokens
        conn.execute("DELETE FROM push_actions WHERE expires_at <= ?", (_utc(now),))
        conn.execute("INSERT INTO push_actions (token_hash, user_id, session_id, run_id, call_id, kind, created_at, "
                     "expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (_hash(token), user.id, session_id, run_id, call_id, kind, _utc(now), expires))
        conn.commit()
    return token, expires


def redeem(token: str) -> Optional[Dict[str, Any]]:
    """The unexpired token's row (user_id, session_id, run_id, call_id, kind, used_at), or None."""
    if not token or len(token) > 200:
        return None
    with get_db_connection() as conn:
        # scoped: the token itself names its user (it is the credential)
        r = conn.execute("SELECT user_id, session_id, run_id, call_id, kind, used_at FROM push_actions "
                         "WHERE token_hash = ? AND expires_at > ?", (_hash(token), _utc())).fetchone()
    return dict(r) if r else None


def use_up(token: str) -> None:
    """Mark the token used by an approve / deny (it answers nothing more)."""
    with get_db_connection() as conn:
        # scoped: the token itself names its user (it is the credential)
        conn.execute("UPDATE push_actions SET used_at = ? WHERE token_hash = ?", (_utc(), _hash(token)))
        conn.commit()


def consume(token: str) -> bool:
    """Atomically claim an unexpired, unused push action token. False when already used or expired."""
    now = _utc()
    with get_db_connection() as conn:
        # scoped: the token itself names its user (it is the credential)
        cur = conn.execute("UPDATE push_actions SET used_at = ? "
                           "WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
                           (now, _hash(token), now))
        conn.commit()
    return cur.rowcount == 1


def unconsume(token: str) -> None:
    """Release a just-claimed token when the session was busy so the user may retry."""
    with get_db_connection() as conn:
        # scoped: the token itself names its user (it is the credential)
        conn.execute("UPDATE push_actions SET used_at = NULL WHERE token_hash = ?", (_hash(token),))
        conn.commit()


def payload(run: Run) -> Optional[Dict[str, Any]]:
    """The ``dana_reply`` data of ``run``'s outcome (see the module docstring), or None when there is nothing to say."""
    user, sid = run.user, run.session_id
    pending = get_pending(user.id, sid) or {}
    status = pending.get("status")
    asked, message_id, session_title = _exchange(user, sid)
    data: Dict[str, Any] = {"run_id": run.run_id, "session_id": sid, "session_title": session_title,
                            "message_id": message_id, "asked": short(asked, 200), "open": f"/chat/{sid}",
                            "created_at": _utc()}
    call_id = ""
    if status in ("pending_approval", "tool_call") and pending.get("tool_name"):
        card = approval_text.describe(str(pending["tool_name"]), pending.get("tool_args"), user)
        call_id = str(pending.get("tool_call_id") or "")
        body = approval_text.plain(card).split("\n", 1)
        data.update(kind="approval", title=short(card["question"], 120),
                    text=short(card["title"] + (" — " + body[1] if len(body) > 1 else "")),
                    call_id=call_id, card=card, actions=["approve", "deny", "reply"])
    elif status == "awaiting_selection":
        options = [o.get("label") if isinstance(o, dict) else str(o) for o in pending.get("options") or []]
        data.update(kind="selection", title="Dana asks", text=short(pending.get("prompt") or "Pick one"),
                    options=[short(o, 80) for o in options if o][:10], multiple=bool(pending.get("multiple")),
                    call_id=str(pending.get("tool_call_id") or ""), actions=["select", "reply"])
        call_id = data["call_id"]
    elif status == "iterations_exceeded" or _last_event(run, "iterations_exceeded") is not None:
        # The run's own event too: its owner may have closed the prompt already (a job's run gets stuck).
        data.update(kind="steps", title="Dana needs more steps",
                    text="The task ran out of steps before it finished. Open the chat to let it go on.",
                    actions=["reply"])
    elif run.status == "error" or (_last_event(run, "error") is not None and _last_event(run, "final") is None):
        # A failed run: its task raised, or the agent reported an error and never answered.
        err = _last_event(run, "error") or {}
        data.update(kind="error", title="Dana couldn't finish", text=short(err.get("message") or "Something failed."),
                    actions=["reply"])
    else:
        final = _last_event(run, "final")
        if not final or not str(final.get("content") or "").strip():
            return None
        data.update(kind="answer", title="Dana", text=short(final["content"]), actions=["reply"])
    owner = registry.session_owner(user, sid)
    if owner is not None:  # an addon's session (a job's): it says where the push opens, or that none goes
        try:
            data = owner[1].push(user, run, data)
        except Exception:
            logger.exception(f"The {owner[0]} session owner's push failed for run {run.run_id}")
        if data is None:
            return None
    data["action_token"], data["token_expires_at"] = issue_token(user, sid, run.run_id, data["kind"], call_id)
    return data


def _waiting_call(user: User, session_id: str) -> Tuple[Optional[str], str]:
    pending = get_pending(user.id, session_id) or {}
    return pending.get("status"), str(pending.get("tool_call_id") or "")


def reply(user: User, session_id: str, text: str, device: str = "", input: str = "", surface: str = "") -> Run:
    """Continue ``user``'s session with ``text`` as their message (a notification's or a car's reply;
    ``input`` / ``surface`` as for :func:`core.session_runner.start_agent_task`). A reply is said to Dana
    on purpose, so a spoken one skips the speech check.

    Raises:
        ValueError: no text.
        core.runs.SessionBusyError: the session is still working.
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("text is required")
    return start_agent_task(user, session_id, text[:4000], device=device, input=input, surface=surface,
                            confirmed=True)


def answer(user: User, session_id: str, action: str, call_id: str = "", selection: Optional[List[int]] = None,
           device: str = "") -> Run:
    """Answer the call ``user``'s session waits on: ``approve`` / ``deny`` an approval, ``select`` options of a
    selection (indices; empty = none). ``call_id``: the call the answer is for (a push's or a card's); "" takes
    whatever waits.

    Raises:
        ValueError: an unknown action, or one that does not fit what waits.
        Gone: nothing waits, or another call than ``call_id`` does.
        core.runs.SessionBusyError: the session is working.
    """
    if action not in ACTIONS:
        raise ValueError(f"action must be one of: {', '.join(ACTIONS)}")
    status, waiting = _waiting_call(user, session_id)
    if status is None or (call_id and waiting != call_id):
        raise Gone("That was already answered.")
    if action == "select":
        if status != "awaiting_selection":
            raise ValueError("Dana is not waiting for a pick here.")
        picks = [i for i in (selection or []) if isinstance(i, int) and not isinstance(i, bool)]
        return start_resume_selection_task(user, session_id, picks, device=device)
    if status not in ("pending_approval", "tool_call"):
        raise ValueError("Dana is not waiting for an OK here.")
    return start_resume_task(user, session_id, action, device=device)
