"""Coding agents' permission requests, answered from the user's phone (or any
client of their live activities): the open requests, in memory.

``bin/dana-agent-hook`` turns a ``PermissionRequest`` hook event (Claude Code,
Codex) into ``POST /api/agent-sessions/permission`` (:func:`open_request`) and
then waits for the answer with ``GET /api/agent-sessions/permission/{id}``
(:func:`wait`, at most :data:`POLL_MAX` seconds a call) until its own deadline;
the session's live activity shows exactly what is asked with Allow / Allow
for session / Deny (addons/phone/agent_sessions.py), each button bound to the
request's id. :func:`decide` takes the first answer only; :func:`cancel` (the
hook gave up: the terminal asks as before), :func:`clear_session` (the agent
moved on: any later event of that session) and :func:`expire` (past the
deadline) close it without one. Nothing here allows by itself: no answer means
the agent asks in its own terminal.

Requests live in this process only: a restart drops them and the hook's next
poll gets 404, so it falls back to the terminal. Every lookup is under the
asking user's id: another user's request answers like a missing one. Each
request is recorded in "What Dana did" (core/action_log.py, why ``agent``).
"""

import asyncio
import datetime
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core import action_log, clock, live
from core.users import User

logger = logging.getLogger(__name__)

DECISIONS = ("allow", "always", "deny")
WAIT_DEFAULT, WAIT_MAX = 120, 600
POLL_MAX = 30
MAX_OPEN = 20
# What is asked, in full; the activity shows it only when it fits (live.MAX_TEXT).
ASKED_MAX = 4000
_DECIDED_KEEP = 60.0


@dataclass
class Request:
    """One open permission request of a coding-agent session."""
    id: str
    owner: User
    session: str          # the agent_sessions row id ("claude:<session id>", a subagent's "…/<agent id>")
    agent: str
    tool: str
    asked: str            # what is asked, in full ("Bash: rm -rf build")
    cwd: str
    remember: bool        # the agent takes "allow for this session" (Claude Code with permission suggestions)
    created: datetime.datetime
    deadline: float       # time.monotonic()
    deadline_at: datetime.datetime
    log_id: str = ""
    has_hidden_content: bool = False
    decision: Optional[str] = None
    closed: bool = False
    closed_at: float = 0.0
    waiters: List["asyncio.Future[None]"] = field(default_factory=list)

    @property
    def user_id(self) -> str:
        return self.owner.id

    @property
    def fits(self) -> bool:
        """What is asked fits the activity's text, so the user sees all of it."""
        return not self.has_hidden_content and len(self.asked) <= live.MAX_TEXT


_requests: Dict[str, Request] = {}


def _rel(path: str, cwd: str) -> str:
    if cwd and path.startswith(cwd.rstrip("/") + "/"):
        return path[len(cwd.rstrip("/")) + 1:]
    return path


# Said about a command, never part of what it does.
_ABOUT_COMMAND = ("description", "timeout", "run_in_background")
# What a file tool writes or replaces: too long to show, so it makes the request one to allow at the computer.
_FILE_TEXT = ("content", "new_string", "new_source", "old_string")


def _with_rest(text: str, args: Dict[str, Any], *known: str) -> str:
    """``text`` and, as JSON, every argument it does not say: what is asked is shown whole."""
    rest = {k: v for k, v in args.items() if k not in known and v is not None}
    return f"{text} {_json(rest)}" if rest else text


def _json(args: Dict[str, Any]) -> str:
    return json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(", ", ": "))


def asked(tool: str, args: Dict[str, Any], cwd: str = "") -> str:
    """Exactly what the agent asks to do, in one string: the tool, then its
    command, file path or address and any other argument, else its whole input as JSON."""
    tool = tool or "a tool"
    command = args.get("command")
    if isinstance(command, list):
        command = " ".join(str(c) for c in command)
    if isinstance(command, str) and command.strip():
        return _with_rest(f"{tool}: {command.strip()}", args, "command", *_ABOUT_COMMAND)
    for key in ("file_path", "notebook_path", "path"):
        if isinstance(args.get(key), str) and args[key].strip():
            return _with_rest(f"{tool} {_rel(args[key].strip(), cwd)}", args, key, *_FILE_TEXT)
    if isinstance(args.get("url"), str) and args["url"].strip():
        # Claude Code's own WebFetch: the prompt only says what to read from the page.
        return _with_rest(f"{tool} {args['url'].strip()}", args, "url", *(("prompt",) if tool == "WebFetch" else ()))
    if not args:
        return tool
    return f"{tool} {_json(args)}"


def _notify(req: Request) -> None:
    for fut in req.waiters:
        if not fut.done():
            fut.set_result(None)
    req.waiters.clear()


def _close(req: Request, decision: Optional[str], surface: str) -> None:
    req.closed, req.closed_at, req.decision = True, time.monotonic(), decision
    outcome = {"allow": "approved", "always": "approved", "deny": "denied"}.get(decision or "", "no_answer")
    if req.log_id:
        action_log.approval_answered(req.owner, req.log_id, outcome, surface=surface,
                                     result="for this session" if decision == "always" else "")
    _notify(req)


def _drop_old() -> None:
    now = time.monotonic()
    for rid in [r.id for r in _requests.values() if r.closed and now - r.closed_at > _DECIDED_KEEP]:
        _requests.pop(rid, None)


def open_request(user: User, session: str, agent: str, agent_name: str, event: Dict[str, Any], wait: int,
                 remember: bool) -> Request:
    """Open a request for ``user``'s session ``session`` from a PermissionRequest
    hook event; it stays open ``wait`` seconds (clamped to 1–:data:`WAIT_MAX`).

    Raises:
        ValueError: too many open requests for this user.
    """
    expire()
    _drop_old()
    if sum(1 for r in _requests.values() if r.user_id == user.id and not r.closed) >= MAX_OPEN:
        raise ValueError("too many open permission requests")
    wait = max(1, min(WAIT_MAX, int(wait)))
    tool = str(event.get("tool_name") or "")[:100]
    args = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    cwd = str(event.get("cwd") or "")[:500]
    what = asked(tool, args, cwd)
    if len(what) > ASKED_MAX:
        what = what[:ASKED_MAX - 1] + "…"
    has_hidden = any(k in args for k in ("file_path", "notebook_path", "path")) and any(
        args.get(k) is not None for k in _FILE_TEXT)  # "" too: it empties the file
    now = clock.now()
    req = Request(id=secrets.token_hex(12), owner=user, session=session, agent=agent, tool=tool, asked=what,
                  cwd=cwd, remember=bool(remember), created=now, deadline=time.monotonic() + wait,
                  deadline_at=now + datetime.timedelta(seconds=wait), has_hidden_content=has_hidden)
    project = os.path.basename(cwd.rstrip("/"))
    try:
        req.log_id = action_log.approval_asked(
            user, tool, args, action_log.Why("agent", session, " · ".join(p for p in (agent_name, project) if p)),
            title=what, detail="\n".join(p for p in (what, f"In {cwd}" if cwd else "") if p))
    except Exception:
        logger.exception(f"Agent permissions: could not record request {req.id} in the action log")
    _requests[req.id] = req
    return req


def get(user: User, rid: str) -> Optional[Request]:
    """``user``'s request ``rid`` (open or just decided), else None."""
    req = _requests.get(rid)
    return req if req is not None and req.user_id == user.id else None


def pending(user: User, sessions: Iterable[str]) -> Optional[Request]:
    """The oldest open request of ``user`` in any of ``sessions``."""
    wanted = set(sessions)
    now = time.monotonic()
    found = [r for r in _requests.values()
             if r.user_id == user.id and not r.closed and r.session in wanted and r.deadline > now]
    return min(found, key=lambda r: r.created) if found else None


def allowed(req: Request) -> Tuple[str, ...]:
    """The answers ``req`` takes: Allow only when what is asked is shown in full
    (:attr:`Request.fits`), Allow for session only when the agent takes it."""
    if not req.fits:
        return ("deny",)
    return DECISIONS if req.remember else ("allow", "deny")


def decide(user: User, rid: str, decision: str, *, surface: str = "live") -> bool:
    """Answer ``user``'s open request ``rid`` (``allow`` / ``always`` / ``deny``),
    once. False: unknown, another user's, already closed, past its deadline, or
    an answer it does not take (:func:`allowed`)."""
    req = get(user, rid)
    if req is None or req.closed or req.deadline <= time.monotonic() or decision not in allowed(req):
        return False
    _close(req, decision, surface)
    return True


async def wait(user: User, rid: str, seconds: float) -> Optional[Dict[str, Any]]:
    """Wait up to ``seconds`` (at most :data:`POLL_MAX`) for ``user``'s request
    ``rid`` to close: ``{"decision": "allow" | "always" | "deny" | None, "open": bool}``;
    None when there is no such request of theirs."""
    req = get(user, rid)
    if req is None:
        return None
    if not req.closed:
        left = min(float(seconds), POLL_MAX, max(0.0, req.deadline - time.monotonic()))
        if left > 0:
            fut: "asyncio.Future[None]" = asyncio.get_running_loop().create_future()
            req.waiters.append(fut)
            try:
                await asyncio.wait_for(fut, timeout=left)
            except asyncio.TimeoutError:
                pass
            finally:
                if fut in req.waiters:
                    req.waiters.remove(fut)
        if not req.closed and req.deadline <= time.monotonic():
            _close(req, None, "")
    return {"decision": req.decision, "open": not req.closed}


def cancel(user: User, rid: str) -> bool:
    """The hook stopped waiting for ``user``'s request ``rid`` (closed without an answer)."""
    req = get(user, rid)
    if req is None or req.closed:
        return False
    _close(req, None, "")
    return True


def clear_session(user: User, sessions: Iterable[str]) -> List[str]:
    """Close ``user``'s open requests of ``sessions`` without an answer (the
    agent moved on, or the user dismissed it: the terminal asks). Returns their ids."""
    wanted = set(sessions)
    hit = [r for r in _requests.values() if r.user_id == user.id and not r.closed and r.session in wanted]
    for r in hit:
        _close(r, None, "")
    return [r.id for r in hit]


def expire() -> List[str]:
    """Close every open request past its deadline; returns the user ids touched."""
    now = time.monotonic()
    hit = [r for r in _requests.values() if not r.closed and r.deadline <= now]
    for r in hit:
        _close(r, None, "")
    return sorted({r.user_id for r in hit})
