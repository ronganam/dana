"""Making, changing, closing and deleting jobs (docs/jobs.md): what the tools, the routes and Now share.

Raises :class:`JobError` with a code the routes answer (``too_many`` 409, ``active`` 409, ``busy`` 409,
``gone`` 409, ``invalid`` 400, ``not_found`` 404)."""

import datetime as dt
import logging
from typing import Any, Dict, List, Mapping, Optional

from core import authorship, clock, undo
from core.addons import registry
from core.session import create_new_session_db, delete_session_from_db, get_session_state
from core.users import User
from addons.jobs import payloads, runner, store, waits

logger = logging.getLogger(__name__)

MAX_ACTIVE = 30
TITLE_MAX = 60
GOAL_MAX = 4000
STATE_MAX = 200
ASK_MAX = 200
OUTCOME_MAX = 400
CLOSED_BY_YOU = "Closed by you"


class JobError(ValueError):
    STATUS = {"too_many": 409, "active": 409, "busy": 409, "gone": 409, "closed": 409, "prompt_open": 409,
              "invalid": 400, "not_found": 404}

    def __init__(self, message: str, code: str = "invalid") -> None:
        super().__init__(message)
        self.code = code
        self.status = self.STATUS.get(code, 400)


def one_line(text: Any, limit: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def clean_goal(text: Any) -> str:
    s = "\n".join(" ".join(line.split()) for line in str(text or "").strip().splitlines()).strip()
    return s[:GOAL_MAX]


def parse_due(value: Any) -> Optional[str]:
    """A due date (``YYYY-MM-DD``) or date-time (local ``YYYY-MM-DDTHH:MM``) as stored; None for empty.

    Raises:
        JobError: unreadable.
    """
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) == 10:
        try:
            return dt.date.fromisoformat(text).isoformat()
        except ValueError:
            raise JobError(f"due {value!r}: use YYYY-MM-DD or YYYY-MM-DDTHH:MM")
    when = store.parse_local(text)
    if when is None:
        raise JobError(f"due {value!r}: use YYYY-MM-DD or YYYY-MM-DDTHH:MM")
    return store.local(when)


def get(user: User, job_id: Any) -> Dict[str, Any]:
    job = store.get(user, job_id)
    if job is None:
        raise JobError("Job not found", "not_found")
    return job


def find(user: User, ref: Any) -> Dict[str, Any]:
    """A job by id or title (exact, else the only active one whose title contains it).

    Raises:
        JobError: none, or several match.
    """
    text = str(ref if ref is not None else "").strip()
    if not text:
        raise JobError("Name the job (its id or title).")
    if text.lstrip("#").isdigit():
        return get(user, text.lstrip("#"))
    jobs = store.list_for(user)
    low = text.casefold()
    exact = [j for j in jobs if j["title"].casefold() == low]
    if exact:
        return exact[0]
    near = [j for j in jobs if low in j["title"].casefold()]
    active = [j for j in near if j["status"] == store.ACTIVE]
    pick = active if active else near
    if len(pick) == 1:
        return pick[0]
    if not pick:
        raise JobError(f"No job called “{text}”. list_jobs shows them.", "not_found")
    raise JobError(f"Several jobs match “{text}”: " + "; ".join(f"{j['id']}: {j['title']}" for j in pick[:6])
                   + ". Name one by its id.")


def create(user: User, *, title: str, goal: str, due: Any = None, start_text: str = "") -> Dict[str, Any]:
    """A new active job, its session (context ``job``) and its ``start`` step; it wakes (``start``).

    Raises:
        JobError: too many active jobs, or no title / goal.
    """
    title, goal = one_line(title, TITLE_MAX), clean_goal(goal)
    if not title or not goal:
        raise JobError("A job needs a title and a goal.")
    if store.count_active(user) >= MAX_ACTIVE:
        raise JobError(f"You already have {MAX_ACTIVE} active jobs; close one first.", "too_many")
    job = store.create(user, title=title, goal=goal, due=parse_due(due))
    from addons.jobs.context import job_card
    # A job whose goal is a connected app's words (the turn that started it read them, and the user did not type
    # the goal) is that app's work on every run, whoever wakes it (core/authorship.py, core/connector/scope.py).
    create_new_session_db(user.id, job["session_id"], f"💼 {title}"[:80], context=job_card(user, str(job["id"])),
                          for_app=authorship.writer("", goal))
    store.add_step(user, job["id"], "start", start_text or "You asked Dana to take care of this")
    return store.get(user, job["id"]) or job


def start(user: User, job: Mapping[str, Any]) -> Any:
    """The first run of a new job (queued when it can't start now)."""
    return runner.wake(user, job["id"], "start", "The job was just started: make a plan and take the first step",
                       by_user=True)


def edit(user: User, job_id: Any, *, title: Any = None, goal: Any = None, due: Any = ...) -> Dict[str, Any]:
    """Change a job's title, goal or due (the page's Edit)."""
    job = get(user, job_id)
    fields: Dict[str, Any] = {}
    if title is not None:
        t = one_line(title, TITLE_MAX)
        if not t:
            raise JobError("The title can't be empty.")
        fields["title"] = t
    if goal is not None:
        g = clean_goal(goal)
        if not g:
            raise JobError("The goal can't be empty.")
        fields["goal"] = g
    if due is not ...:
        fields["due"] = parse_due(due)
        if fields["due"] != job["due"]:
            fields["due_woken"] = None
    if not fields:
        return job
    out = store.update(user, job["id"], **fields) or job
    if "title" in fields:
        rename_session(user, out)
    return out


def rename_session(user: User, job: Mapping[str, Any]) -> None:
    from core.session import set_session_title
    if get_session_state(user.id, job["session_id"]) is not None:
        set_session_title(user.id, job["session_id"], f"💼 {job['title']}"[:80])


def tell(user: User, job_id: Any, text: Any) -> Dict[str, Any]:
    """What the user tells the job: a ``you`` line and a ``user`` wake (a closed job reopens first).
    Returns ``{job, run}`` (run None when the wake waits)."""
    text = str(text or "").strip()
    if not text:
        raise JobError("Say what to tell Dana about the job.")
    job = get(user, job_id)
    if job["status"] != store.ACTIVE:
        job = reopen(user, job["id"], why="You told Dana something about it")
    store.add_step(user, job["id"], "you", text)
    run = runner.wake(user, job["id"], "user", f"The user said about the job: {one_line(text, 280)}")
    return {"job": store.get(user, job["id"]) or job, "run": run}


def _about_task(user: User, job: Mapping[str, Any], done: bool) -> None:
    """A job made from one of the user's tasks: once it is done, the tasks add-on asks whether the task is too
    (its "Done?" card, nothing is completed by itself); once it is open again, that question goes."""
    task_id = store.task_of(user, job["id"])
    hook = registry.provider("task_looks_done" if done else "task_not_done", user) if task_id else None
    if hook is None:
        return
    try:
        about = (user, task_id, "job", str(job["id"]))
        hook.func(*about, one_line(job["outcome"], 160), f"your job “{job['title']}”") if done else hook.func(*about)
    except Exception:
        logger.warning(f"Asking about the task of job {job['id']} failed", exc_info=True)


def close(user: User, job_id: Any, status: str, outcome: Any) -> Dict[str, Any]:
    """Close a job ``done`` or ``stopped`` with its outcome: a run going in its session is cancelled
    (unless it is the run closing it, ``update_job(close=…)``), its open waits pause, a step says so,
    an open prompt is declined. Returns ``{job, undo_id}`` (the undo reopens it)."""
    if status not in (store.DONE, store.STOPPED):
        raise JobError("close status must be done or stopped")
    job = get(user, job_id)
    if job["status"] != store.ACTIVE:
        raise JobError(f"The job is already {job['status']}.", "closed")
    text = one_line(outcome, OUTCOME_MAX) or (CLOSED_BY_YOU if status == store.DONE else "Stopped")
    from core.runs import current_run, runs
    active = runs.active(user.id, job["session_id"])
    if active is not None and active is not current_run():
        runs.cancel(user.id, job["session_id"])  # "Mark done" / "Stop job": the run must not undo it
    if payloads.open_prompt(user, job) is not None:
        runner.decline_open_prompt(user, job, "the job was closed")
    waits.pause_all(user, job["id"])
    before = {k: job[k] for k in ("status", "outcome", "closed_at", "waiting_on", "ask", "check_at", "check_why",
                                  "next_text", "next_when")}
    out = store.update(user, job["id"], status=status, outcome=text, closed_at=store.utc(), waiting_on="", ask="",
                       check_at=None, check_why="", next_text="", next_when=None, wakes=[], needs_since=None, nudged_at=None, held_until=None)
    store.add_step(user, job["id"], "done" if status == store.DONE else "stopped", text)
    if status == store.DONE:
        _about_task(user, out or job, True)
    label = f"{'Finished' if status == store.DONE else 'Stopped'} the job “{job['title']}”"
    undo_id = undo.record(label, lambda: _undo_close(user, job["id"], before), source=f"jobs.{status}")
    return {"job": out or job, "undo_id": undo_id}


def _undo_close(user: User, job_id: int, before: Dict[str, Any]) -> None:
    job = store.get(user, job_id)
    if job is None:
        raise RuntimeError("The job was deleted in the meantime.")
    if job["status"] == store.ACTIVE:
        return
    store.update(user, job_id, **before)
    _about_task(user, job, False)
    store.add_step(user, job_id, "reopened", "Undone: the job is open again")
    waits.resume_all(user, job_id)


def reopen(user: User, job_id: Any, why: str = "You reopened it") -> Dict[str, Any]:
    """A closed job becomes active again: its paused waits resume (those still in their window), a
    ``reopened`` step, and the invariant gives it a check if nothing else will wake it."""
    job = get(user, job_id)
    if job["status"] == store.ACTIVE:
        return job
    # The day's run counts stay: closing and reopening never resets the caps.
    out = store.update(user, job["id"], status=store.ACTIVE, closed_at=None, outcome="", held_until=None)
    store.add_step(user, job["id"], "reopened", why)
    _about_task(user, job, False)
    waits.resume_all(user, job["id"])
    return out or job


def check_now(user: User, job_id: Any) -> Any:
    """"Check now": a ``check`` wake the user asked for (409 ``busy`` while a run is active)."""
    job = get(user, job_id)
    if job["status"] != store.ACTIVE:
        raise JobError("The job is closed; reopen it first.", "closed")
    if payloads.running(user, job):
        raise JobError("Dana is already working on it.", "busy")
    if payloads.open_prompt(user, job) is not None:
        raise JobError("Answer Dana's question first.", "prompt_open")
    return runner.wake(user, job["id"], "check", "The user asked Dana to look at the job now", by_user=True)


def delete(user: User, job_id: Any) -> None:
    """Delete a closed job: its session, steps, waits and their watches.

    Raises:
        JobError: an active job (close it first).
    """
    job = get(user, job_id)
    if job["status"] == store.ACTIVE:
        raise JobError("Close the job before deleting it.", "active")
    from core.runs import runs
    if runs.active(user.id, job["session_id"]) is not None:
        raise JobError("Dana is still working on it.", "busy")
    waits.delete_all(user, job["id"])
    try:
        delete_session_from_db(user.id, job["session_id"])
    except ValueError:
        pass
    store.delete(user, job["id"])


def summary(user: User) -> List[Dict[str, Any]]:
    """The active jobs in a few words each (``whats_up``, the briefing): title, chip, state, ask."""
    out = []
    now = clock.now()
    for job in store.list_for(user, (store.ACTIVE,)):
        c = payloads.card(user, job, now)
        p = payloads.pending(user, job)
        out.append({"id": job["id"], "title": job["title"], "chip": c["chip"]["label"], "state": job["state"],
                    "ask": job["ask"] or ((p or {}).get("question") or ""), "due": c["due_label"],
                    "needs_you": c["chip"]["tone"] == "needs"})
    out.sort(key=lambda j: not j["needs_you"])
    return out
