"""Dana's job tools (docs/jobs.md, "Tools"). In a job's own session (``job-<id>``) the job is implied
and only that job can be changed; elsewhere ``job`` names it (id or title)."""

import datetime as dt
import logging
from typing import Any, Dict, List, Optional

from core import clock
from core.addons import Approval, Connection, helpers
from core.addons.hooks import quoted
from core.runs import current_run
from core.text import untrusted
from core.users import User
from addons.jobs import payloads, service, store, waits
from addons.jobs.addon import addon
from addons.jobs.service import JobError

logger = logging.getLogger(__name__)

CHECK_MIN = dt.timedelta(minutes=60)
CHECK_MAX = dt.timedelta(days=60)
CLEAR = ("", "none", "null", "clear")


def _own_job(user: User) -> Optional[Dict[str, Any]]:
    """The job whose session this run is in (None outside a job's session)."""
    run = current_run()
    sid = getattr(run, "session_id", "") or ""
    return store.by_session(user, sid) if sid.startswith("job-") else None


def _target(user: User, job: Any) -> Dict[str, Any]:
    own = _own_job(user)
    if own is not None:
        if job not in (None, "") and str(job).strip().lstrip("#") not in (str(own["id"]), own["title"]):
            raise JobError(f"This chat is the job “{own['title']}”: only it can be changed here.")
        return own
    if job in (None, ""):
        raise JobError("Name the job (its id or title; list_jobs shows them).")
    return service.find(user, job)


def _line(user: User, job: Dict[str, Any], now: dt.datetime) -> str:
    c = payloads.card(user, job, now)
    parts = [f"{job['id']}: {job['title']} [{c['chip']['label']}]"]
    if job["state"]:
        parts.append(job["state"])
    p = payloads.pending(user, job)
    if job["ask"] or p:
        parts.append(f"needs: {job['ask'] or p['question']}")
    if c["next"]:
        parts.append(f"next: {c['next']['text']}" + (f" ({c['next']['when_label']})" if c["next"]["when_label"] else ""))
    if c["due_label"]:
        parts.append(f"due {c['due_label']}")
    if job["status"] != store.ACTIVE and job["outcome"]:
        parts.append(f"outcome: {job['outcome']}")
    return " · ".join(parts)


def _describe_start(user: Optional[User], a: Dict[str, Any]) -> Approval:
    title = f"Have Dana take care of {quoted(a.get('title') or 'this')}"
    return Approval(title, "New job", "🧰", title + "?", yes="Start", no="Don't start", body_label="Goal", body=a.get("goal"),
                    facts=[("Due", helpers.fmt_date(a["due"]) if a.get("due") else "")])


# Not acts_outside: starting a job acts on nothing; every job turn counts as having read others' text (its goal
# is framed so), so anything the job later does outside Dana asks first.
@addon.tool(stores={"title": "jobs.title", "goal": "jobs.goal", "due": ""}, is_write=True, wary=True, describe=_describe_start)  # a job acts for days: asks in a turn carrying others' words (core/trust.py)
async def start_job(conn: Connection, title: str, goal: str, due: str = "") -> str:
    """Hand Dana something to take care of over days until it is done ('get the dishwasher fixed', 'get the ₪89 back from the internet company', 'find Maya a gift and have it here by Thursday'). Dana works on it in the background, waits for people, looks again when it should and asks before it sends, pays or books anything.

    Args:
        title: Short, sentence case, the thing not the activity: 'Dishwasher repair', 'Internet bill refund' (at most 60 characters).
        goal: What done means and everything the conversation knows: people, phone numbers, numbers, constraints, the deadline, in plain text.
        due: When it must be done by, local YYYY-MM-DD or YYYY-MM-DDTHH:MM; empty when there is no deadline.
    """
    user = conn.user
    if _own_job(user) is not None:
        return "Error: this chat is already a job; use update_job here, or tell the user to start a new job from another chat."
    try:
        job = service.create(user, title=title, goal=goal, due=due)
    except JobError as e:
        return f"Error: {e}"
    service.start(user, job)
    return (f"Started the job “{job['title']}”. I'll work on it in the background and tell you when I need you. "
            f"(job {job['id']})")


# A job's goal, state, notes and timeline may hold others' words (a message it read, a reply it got):
# list_jobs and get_job frame what they return, and the rest of the turn asks before acting outside.
FRAME = "the user's jobs (what Dana and others wrote about them)"


@addon.tool(untrusted_result=True)
async def list_jobs(conn: Connection, include_closed: bool = False) -> str:
    """List the user's jobs (things Dana takes care of over days): id, title, where each stands, what it needs from the user, the next step and due date.

    Args:
        include_closed: Also list the last 10 closed jobs with their outcome.
    """
    user, now = conn.user, clock.now()
    active = store.list_for(user, (store.ACTIVE,))
    lines = [_line(user, j, now) for j in active] or ["No active jobs."]
    if include_closed:
        closed = store.list_for(user, (store.DONE, store.STOPPED), limit=10)
        if closed:
            lines.append("Closed:")
            lines += [_line(user, j, now) for j in closed]
    if not active and len(lines) == 1:
        return lines[0]
    return untrusted(FRAME, "\n".join(lines))


@addon.tool(untrusted_result=True)
async def get_job(conn: Connection, job: str) -> str:
    """One job in full: its goal, where it stands, the next step, what it waits for and the last 20 lines of what happened.

    Args:
        job: The job's id or title.
    """
    user, now = conn.user, clock.now()
    try:
        row = service.find(user, job)
    except JobError as e:
        return f"Error: {e}"
    lines = [_line(user, row, now), f"Goal: {row['goal']}"]
    check = payloads.check(row, now)
    if check:
        lines.append(f"Looks again {check['at_label']}: {check['why']}")
    for w in store.waits(user, row["id"], (store.WAITING, store.PAUSED)):
        lines.append(f"Waits for (wait {w['id']}, {w['status']}): {w['condition']}"
                     + (f" until {w['until'][:16]}" if w["until"] else ""))
    steps = payloads.timeline(user, row, now, limit=20)
    if steps:
        lines.append("What happened (newest first):")
        lines += [f"- {s['at_label']} {s['kind']}: {s['text']}" + (f" ({s['outcome']})" if s["outcome"] else "")
                  for s in steps]
    return untrusted(FRAME, "\n".join(lines))


def _check_at(value: str, now: dt.datetime) -> Optional[dt.datetime]:
    when = store.parse_local(value)
    if when is None:
        raise JobError(f"check_at {value!r}: use local YYYY-MM-DDTHH:MM")
    if when < now + CHECK_MIN - dt.timedelta(seconds=30):
        raise JobError("check_at must be at least 60 minutes ahead (use wait_for to wait for something sooner)")
    if when > now + CHECK_MAX:
        raise JobError("check_at must be within 60 days")
    return when


def _shape_error(done: Any, next: Any, wait_for: Any, cancel_waits: Any, close: Any) -> Optional[str]:
    """What is wrong with the arguments' types (None: nothing), checked before anything changes."""
    if next is not None and not isinstance(next, dict):
        return 'next must be an object: {"text": "...", "when": "YYYY-MM-DDTHH:MM"}'
    if close is not None and (not isinstance(close, dict)
                              or str(close.get("status") or "").strip().lower() not in (store.DONE, store.STOPPED)):
        return 'close must be an object: {"status": "done" or "stopped", "outcome": "..."}'
    if done is not None and not isinstance(done, (list, str)):
        return "done must be a list of lines"
    if wait_for is not None and not isinstance(wait_for, list):
        return 'wait_for must be a list: [{"condition": "...", "until": "YYYY-MM-DDTHH:MM"}]'
    if cancel_waits is not None and not isinstance(cancel_waits, list):
        return "cancel_waits must be a list of wait ids"
    return None


# acts_outside: from an ordinary chat that read others' text it asks first (what goes into a job steers
# its later runs); in the job's own chat it never asks for that (JobSessions.trusts_own_tools).
@addon.tool(wary=True, stores={"title": "jobs.title", "goal": "jobs.goal", "state": "jobs.state", "done": "job_steps.text", "next": "jobs.next_text", "check_why": "jobs.check_why", "ask": "jobs.ask", "wait_for": "watches.request", "close": "jobs.outcome", "job": "", "waiting_on": "", "due": ""}, is_write=True, acts_outside=True)
async def update_job(conn: Connection, job: str = "", title: Optional[str] = None, goal: Optional[str] = None,
                     state: Optional[str] = None, done: Optional[List[str]] = None,
                     next: Optional[Dict[str, str]] = None, check_at: Optional[str] = None,
                     check_why: Optional[str] = None, waiting_on: Optional[str] = None, ask: Optional[str] = None,
                     wait_for: Optional[List[Dict[str, str]]] = None, cancel_waits: Optional[List[int]] = None,
                     due: Optional[str] = None, close: Optional[Dict[str, str]] = None) -> str:
    """Update a job's card; changes only what is given. Call it before every job run ends: state, next, and when to look again (check_at and/or wait_for), or close the job.

    Args:
        job: The job's id or title (implied in the job's own chat).
        title: A better short title (at most 60 characters).
        goal: The whole goal, rewritten with the new constraints the user gave.
        state: Where it stands, the facts in one line (at most 200 characters).
        done: What you learned or decided this run, one line each (your tool actions are recorded by themselves).
        next: The next step: {"text": "...", "when": "YYYY-MM-DDTHH:MM" (optional)} (plain words are the text); {"text": ""} clears it.
        check_at: When to look again on your own, local YYYY-MM-DDTHH:MM, 60 minutes to 60 days ahead; "" clears it.
        check_why: Why you will look again then ("See if Noam confirmed").
        waiting_on: "you" (you need the user: say what in ask), "them" (someone else must act) or "" (nobody).
        ask: With waiting_on "you": exactly what you need from the user, as a question.
        wait_for: Things others must do or that must happen, each {"condition": "Noam replies on WhatsApp", "until": "YYYY-MM-DDTHH:MM" (optional: by when it should happen)}; the job wakes when it happens or the time passes. Never wait for the user's own answer: what they say about the job wakes it by itself.
        cancel_waits: Ids of waits to stop waiting for.
        due: When it must be done by, YYYY-MM-DD or YYYY-MM-DDTHH:MM; "" clears it.
        close: Close the job: {"status": "done" or "stopped", "outcome": "what came of it, one or two sentences"}.
    """
    user, now = conn.user, clock.now()
    if isinstance(next, str):   # models often pass the step as plain words
        next = {"text": next}
    shape = _shape_error(done, next, wait_for, cancel_waits, close)
    if shape:
        return f"Error: {shape}. Nothing was changed."
    if isinstance(done, str):
        done = [done]
    try:
        row = _target(user, job)
    except JobError as e:
        return f"Error: {e}"
    if row["status"] != store.ACTIVE:
        # Never reopened from here: only the user reopens a job (tell_job, the job's page, Undo).
        if _own_job(user) is not None:
            return (f"Error: the job “{row['title']}” is {row['status']}; it can't be changed any more. "
                    "Tell the user what you have, in your reply.")
        return (f"Error: the job “{row['title']}” is {row['status']}; it can't be changed. To open it again, pass "
                "what the user said with tell_job.")
    fields: Dict[str, Any] = {}
    changed: List[str] = []
    errors: List[str] = []
    try:
        if title is not None and service.one_line(title, service.TITLE_MAX) and title.strip() != row["title"]:
            fields["title"] = service.one_line(title, service.TITLE_MAX)
            changed.append("title")
        if goal is not None and service.clean_goal(goal):
            fields["goal"] = service.clean_goal(goal)
            changed.append("goal")
        if state is not None:
            fields["state"] = service.one_line(state, service.STATE_MAX)
            changed.append("state")
        if next is not None:
            text = service.one_line((next or {}).get("text"), 200)
            when = store.parse_local((next or {}).get("when")) if text else None
            fields.update(next_text=text, next_when=store.local(when) if when else None)
            changed.append("next")
        if check_at is not None:
            if check_at.strip().lower() in CLEAR:
                fields.update(check_at=None, check_why="")
                changed.append("check cleared")
            else:
                when = _check_at(check_at, now)
                fields.update(check_at=store.local(when), check_why=service.one_line(check_why, 160) or "See how it is going")
                changed.append("check")
        elif check_why is not None and row["check_at"]:
            fields["check_why"] = service.one_line(check_why, 160)
        if waiting_on is not None:
            w = waiting_on.strip().strip('"\'').strip().lower()
            if w in ("none", "nobody", "no one", "null"):
                w = ""
            if w not in store.WAITING_ON:
                raise JobError('waiting_on must be "you", "them" or ""')
            ask_text = service.one_line(ask, service.ASK_MAX) if ask is not None else (row["ask"] if w == "you" else "")
            if w == "you" and not ask_text:
                raise JobError('waiting_on "you" needs ask: what you need from the user, as a question')
            fields.update(waiting_on=w, ask=ask_text if w == "you" else "")
            changed.append("waiting_on")
        elif ask is not None:
            fields["ask"] = service.one_line(ask, service.ASK_MAX)
            if fields["ask"] and row["waiting_on"] != "you":
                fields["waiting_on"] = "you"
            changed.append("ask")
        if due is not None:
            fields["due"] = service.parse_due(due)
            if fields["due"] != row["due"]:
                fields["due_woken"] = None
            changed.append("due")
    except JobError as e:
        errors.append(str(e))
    if fields:
        row = store.update(user, row["id"], **fields) or row
        if "title" in fields:
            service.rename_session(user, row)
    for line in done or []:
        text = service.one_line(line, store.STEP_TEXT_MAX)
        if text:
            store.add_step(user, row["id"], "note", text, getattr(current_run(), "run_id", "") or "")
    if done:
        changed.append(f"{len(done)} note{'s' if len(done) != 1 else ''}")
    out: List[str] = []
    if cancel_waits:
        out += waits.cancel(user, row["id"], list(cancel_waits))
    if wait_for:
        out += await waits.add(user, row, list(wait_for))
    if close is not None:
        status = str((close or {}).get("status") or "").strip().lower()
        try:
            closed = service.close(user, row["id"], status, (close or {}).get("outcome"))
        except JobError as e:
            errors.append(str(e))
        else:
            row = closed["job"]
            out.append(f"Closed the job ({status}).")
    row = store.get(user, row["id"]) or row
    head = f"Updated “{row['title']}”" + (f": {', '.join(changed)}" if changed else "")
    lines = [head, *out, *[f"Error: {e}" for e in errors]]
    if row["status"] == store.ACTIVE and not row["check_at"] and not store.waits(user, row["id"], (store.WAITING,)):
        lines.append("Warning: nothing will wake this job: set check_at or wait_for (or close it), "
                     "else Dana looks again tomorrow at 09:00.")
    return "\n".join(lines)


# acts_outside: in a chat that read others' text, what "the user said" could be someone else's words: ask first.
@addon.tool(wary=True, stores={"text": "job_steps.text", "job": ""}, is_write=True, acts_outside=True)
async def tell_job(conn: Connection, job: str, text: str) -> str:
    """Pass on something the user said about one of their jobs in this chat ('Noam said Thursday is fine'): it goes to the job and wakes it; a closed job reopens.

    Args:
        job: The job's id or title.
        text: What the user said, in their words, with the names, times and numbers they gave.
    """
    user = conn.user
    if _own_job(user) is not None:
        return "Error: this chat is the job itself; use update_job here."
    try:
        row = service.find(user, job)
        out = service.tell(user, row["id"], text)
    except JobError as e:
        return f"Error: {e}"
    j = out["job"]
    return (f"Told the job “{j['title']}”; Dana is on it." if out["run"] is not None else
            f"Told the job “{j['title']}”; Dana will look at it as soon as it is free.")

