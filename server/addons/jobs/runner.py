"""Waking a job and what happens when its run ends (docs/jobs.md, "Waking").

A wake is ``{kind, why, at, event?, by_user?}``: ``start``, ``check`` (its ``check_at`` came), ``wait``
(a bound watch fired; ``event`` what it saw), ``deadline`` (a wait's ``until`` passed), ``due`` (the
job is due tomorrow), ``user`` (the user told it something), ``reopen``. :func:`wake` is the only way a
job runs on its own: one agent run in the job's session ``job-<id>`` with every queued wake in its
message, or the wake waits in ``wakes_json`` while the job is busy (a run is active, a prompt is open)
or past a run cap. ``wait`` / ``deadline`` / ``user`` wakes decline a prompt left open (the news came
first); ``check`` / ``due`` wait for it.

:class:`JobSessions` is the session owner of ``job-`` sessions (``core.addons.hooks.SessionOwner``):
every run there is the job's in "What Dana did" (why ``jobs``), its push opens the job and is silent
for ``NOTHING_NEW``, and :meth:`JobSessions.finished` records how the run ended and runs what queued.

:func:`tick` (every 30 s, per user) wakes a job whose run a restart cut off, runs due checks and the
day-before-due wake, drains the queues of free jobs, keeps the invariant (an active job with nothing
that will wake it gets a check tomorrow 09:00), reconciles waits and sends the one nudge.
"""

import datetime as dt
import logging
import os
from typing import Any, Dict, List, Mapping, Optional, Set

from core import action_log, budget, clock, notify, runs, session_runner
from core.addons import SessionOwner
from core.addons.hooks import isolate
from core.text import untrusted
from core.users import User
from addons.jobs import payloads, store
from addons.jobs.addon import addon

logger = logging.getLogger(__name__)

KINDS = ("start", "check", "wait", "deadline", "due", "user", "reopen")
# Wakes that decline a prompt left open: the news came in after the question was asked.
DECLINES = ("wait", "deadline", "user")
MAX_WAKES = 10
NOTHING_NEW = "NOTHING_NEW"
PURPOSE = "job_work"
MODEL = "balanced"
NUDGE_HOURS = 48
MORNING = dt.time(9, 0)
RESUME_AFTER_CAP = dt.time(8, 0)
STUCK_ASK = "Tell Dana how to go on"
CUT_OFF = ("the server restarted while you were working on this: see what was already done before you repeat "
           "anything")
# The jobs whose run this process started: another with ``running_since`` was cut off by a restart.
_begun: Set[int] = set()


def runs_per_day() -> int:
    """Background runs one job may make in a local day (``JOBS_RUNS_PER_DAY``, default 12)."""
    return _env_int("JOBS_RUNS_PER_DAY", 12)


def user_runs_per_day() -> int:
    """Background runs all of one user's jobs may make in a local day (``JOBS_USER_RUNS_PER_DAY``, default 40)."""
    return _env_int("JOBS_USER_RUNS_PER_DAY", 40)


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name) or default))
    except ValueError:
        return default


def nothing_new(reply: str) -> Optional[str]:
    """Why a run's reply says there is no news (its text after ``NOTHING_NEW``), None when it has news."""
    from addons.watches import actions as watch_actions
    return watch_actions.nothing_new(reply)


def _final(run: runs.Run) -> str:
    for event in reversed(run.events):
        if event.get("type") == "final":
            return str(event.get("content") or "")
    return ""


def _error(run: runs.Run) -> str:
    for event in reversed(run.events):
        if event.get("type") == "error":
            return str(event.get("message") or "")
    return ""


def free(user: User, job: Mapping[str, Any]) -> bool:
    """No run is active in the job's session and no prompt is open there."""
    return not payloads.running(user, job) and payloads.open_prompt(user, job) is None


def _today(now: dt.datetime) -> str:
    return now.date().isoformat()


def _queue(user: User, job: Dict[str, Any], wakes: List[Dict[str, Any]], **fields: Any) -> Dict[str, Any]:
    """Add ``wakes`` to the job's queue: deduplicated by kind + why (the newest kept), at most :data:`MAX_WAKES`."""
    queued = list(job["wakes"])
    for w in wakes:
        queued = [q for q in queued if (q.get("kind"), q.get("why")) != (w.get("kind"), w.get("why"))] + [w]
    return store.update(user, job["id"], wakes=queued[-MAX_WAKES:], **fields) or job


def _capped(user: User, job: Mapping[str, Any], now: dt.datetime) -> Optional[str]:
    """Why a background run must wait (a cap reached today), else None."""
    today = _today(now)
    if job["runs_day"] == today and job["runs_count"] >= runs_per_day():
        return f"Dana looked at this {job['runs_count']} times today"
    if store.runs_today(user, today) >= user_runs_per_day():
        return f"Dana worked on your jobs {user_runs_per_day()} times today"
    return None


def _held_why(user: User, job: Mapping[str, Any], now: dt.datetime) -> Optional[str]:
    """Why a background run must wait until tomorrow (a cap reached today, the month's budget spent), else None."""
    cap = _capped(user, job, now)
    if cap is not None:
        return cap
    if budget.holds(PURPOSE):
        return "this month's model budget is spent"
    return None


def _hold(user: User, job: Dict[str, Any], wakes: List[Dict[str, Any]], why: str, now: dt.datetime) -> Dict[str, Any]:
    """Queue ``wakes`` and hold the job's background runs until 08:00 tomorrow, with one note a day."""
    until = dt.datetime.combine(now.date() + dt.timedelta(days=1), RESUME_AFTER_CAP, tzinfo=now.tzinfo)
    fields: Dict[str, Any] = {"held_until": store.local(until)}
    if job["capped_day"] != _today(now):
        fields["capped_day"] = _today(now)
        store.add_step(user, job["id"], "note", f"Paused until tomorrow: {why}")
    return _queue(user, job, wakes, **fields)


def _message(job: Mapping[str, Any], wakes: List[Dict[str, Any]], now: dt.datetime) -> str:
    lines = [f"[Job wake] {w.get('why') or w.get('kind')}" for w in wakes]
    for w in wakes:
        event = w.get("event")
        if event:
            lines.append(untrusted(f"what happened ({w.get('kind')})",
                                   event if isinstance(event, str) else str(event)))
    lines.append("Work on the job now. Call update_job before you finish. "
                 f"Reply {NOTHING_NEW} when there is no news for the user.")
    return "\n".join(lines)


def decline_open_prompt(user: User, job: Mapping[str, Any], why: str, answer: str = "denied",
                        result: str = "") -> bool:
    """Answer the prompt open in the job's session without running it ("Not done: <why> came in first"),
    with a note saying so. False when nothing was open."""
    prompt = payloads.pending(user, job)
    gone = session_runner.decline_prompt(user, job["session_id"], device="jobs",
                                         result=result or f"Not done: {why} came in first. Look at what is new "
                                                           "before you ask again.", answer=answer)
    if gone is None:
        return False
    what = (prompt or {}).get("question") or "the open question"
    store.add_step(user, job["id"], "note", f"Set aside “{what}”: {why} came in first")
    return True


def wake(user: User, job_id: int, kind: str, why: str, event: Any = None,
         by_user: bool = False) -> Optional[runs.Run]:
    """Wake ``user``'s job: run it now when it is free (every queued wake in the one run), else queue the
    wake (``wait`` / ``deadline`` / ``user`` decline an open prompt and run). ``by_user``: the user
    asked (``user`` wakes, "Check now"): no cap, no budget pause. Returns the run started, or None.
    Never awaits between the check and the start, so two wakes cannot both start a run."""
    if kind not in KINDS:
        raise ValueError(f"wake kind must be one of {KINDS}")
    job = store.get(user, job_id)
    if job is None or job["status"] != store.ACTIVE:
        return None
    now = clock.now()
    by_user = by_user or kind == "user"
    w: Dict[str, Any] = {"kind": kind, "why": " ".join(str(why or kind).split())[:300], "at": store.utc(now)}
    if event:
        w["event"] = event
    if by_user:
        w["by_user"] = True
    if not by_user:
        held = store.parse_local(job["held_until"])
        if held is not None and now < held:
            _queue(user, job, [w])
            return None
        why = _held_why(user, job, now)
        if why is not None:  # a cap or the budget: queued as is, an open prompt stays open
            _hold(user, job, [w], why, now)
            return None
    if payloads.running(user, job):
        _queue(user, job, [w])
        return None
    if payloads.open_prompt(user, job) is not None:
        if kind not in DECLINES:
            _queue(user, job, [w])
            return None
        decline_open_prompt(user, job, w["why"])
    return _start(user, job, [*job["wakes"], w], now, direct=True)


def _start(user: User, job: Dict[str, Any], wakes: List[Dict[str, Any]], now: dt.datetime,
           direct: bool = False) -> Optional[runs.Run]:
    """Start one run with ``wakes`` (the queue is emptied first; put back when the run cannot start).
    ``direct``: the wake was just given (not drained from the queue); a run the user just asked for
    ("Check now", a tell, the start) is theirs and supersedes the previous run's push, any other
    never does (core/followup.py)."""
    background = not any(w.get("by_user") for w in wakes)
    mine = direct and not background
    fields: Dict[str, Any] = {"wakes": [], "running_since": store.utc(now)}
    _begun.add(job["id"])
    if background:
        today = _today(now)
        fields.update(runs_day=today, runs_count=(job["runs_count"] if job["runs_day"] == today else 0) + 1)
    job = store.update(user, job["id"], **fields) or job
    text = _message(job, wakes, now)
    try:
        if background:
            run = session_runner.start_agent_task(user, job["session_id"], text, device="jobs", model_id=MODEL,
                                                  purpose=PURPOSE, user_started=False)
        else:
            with budget.user_started():
                run = session_runner.start_agent_task(user, job["session_id"], text, device="jobs", model_id=MODEL,
                                                      purpose=PURPOSE, user_started=mine)
    except (runs.SessionBusyError, budget.Paused) as e:
        logger.info(f"Job {job['id']} of user {user.id}: not started now ({type(e).__name__}); its wakes wait")
        undo: Dict[str, Any] = {"wakes": [], "running_since": None}
        if background:
            undo.update(runs_count=max(0, int(job["runs_count"]) - 1))
        job = store.update(user, job["id"], **undo) or job
        if isinstance(e, budget.Paused):
            _hold(user, job, wakes, "this month's model budget is spent", now)
        else:
            _queue(user, job, wakes)
        return None
    logger.info(f"Job {job['id']} of user {user.id}: run {run.run_id} for {', '.join(w['kind'] for w in wakes)}")
    return run


def drain(user: User, job_id: int) -> Optional[runs.Run]:
    """Run the job's queued wakes when it is free (and not held past a cap or the budget, unless the user
    asked). A prompt left open waits for its answer, unless the queue holds news (``wait`` / ``deadline``
    / ``user``): then it is declined, as :func:`wake` does, and the run goes."""
    job = store.get(user, job_id)
    if job is None or job["status"] != store.ACTIVE or not job["wakes"] or payloads.running(user, job):
        return None
    news = next((w for w in job["wakes"] if w.get("kind") in DECLINES), None)
    prompt = payloads.open_prompt(user, job) is not None
    if prompt and news is None:
        return None
    now = clock.now()
    by_user = any(w.get("by_user") for w in job["wakes"])
    held = store.parse_local(job["held_until"])
    if not by_user:
        if held is not None and now < held:
            return None
        why = _held_why(user, job, now)
        if why is not None:
            _hold(user, job, [], why, now)
            return None
    if held is not None and now >= held:
        job = store.update(user, job_id, held_until=None) or job
    if prompt:
        decline_open_prompt(user, job, news["why"])
    return _start(user, job, list(job["wakes"]), now)


def refresh_need(user: User, job_id: int) -> None:
    """Keep ``needs_since`` (when the job started needing the user; a new need resets the nudge)."""
    job = store.get(user, job_id)
    if job is None:
        return
    needs = payloads.needs_user(user, job)
    if needs and not job["needs_since"]:
        store.update(user, job_id, needs_since=store.utc(), nudged_at=None)
    elif not needs and (job["needs_since"] or job["nudged_at"]):
        store.update(user, job_id, needs_since=None, nudged_at=None)


# --- The session owner --------------------------------------------------------------------------------

@addon.sessions("job-")
class JobSessions(SessionOwner):
    """Core's questions about ``job-<id>`` sessions (docs/jobs.md, "Core pieces")."""
    protected = True
    tools = True
    now = False
    trusts_own_tools = True  # update_job in the job's own chat changes only that job

    def why(self, user: User, session_id: str) -> Optional[action_log.Why]:
        job = store.by_session(user, session_id)
        return action_log.Why("jobs", str(job["id"]), job["title"]) if job else None

    def push(self, user: User, run: runs.Run, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        job = store.by_session(user, run.session_id)
        if job is None:
            return data
        if data.get("kind") == "answer":
            if nothing_new(_final(run)) is not None:
                return None
            data["title"] = job["title"]
        elif data.get("kind") in ("error", "steps"):
            why = "it ran out of steps" if data["kind"] == "steps" else (data.get("text") or "the run failed")
            data["title"] = job["title"]
            data["text"] = f"{job['title']} got stuck: {why}"[:400]
        data["open"] = f"/jobs/{job['id']}"
        return data

    async def finished(self, user: User, run: runs.Run) -> None:
        job = store.by_session(user, run.session_id)
        if job is None:
            return
        after(user, job, run)

    def gone(self, user: User, session_id: str) -> Optional[str]:
        return None if store.by_session(user, session_id) is not None else "This job was deleted."

    def before_message(self, user: User, session_id: str, text: str) -> None:
        job = store.by_session(user, session_id)
        if job is None:
            return
        store.add_step(user, job["id"], "you", text)
        if payloads.open_prompt(user, job) is not None:
            decline_open_prompt(user, job, "your message", answer="no_answer",
                                result=session_runner.NEW_MESSAGE)


def after(user: User, job: Dict[str, Any], run: runs.Run) -> None:
    """What a run in the job's session came to: a reply step (or a note for ``NOTHING_NEW``), the need it
    left (an open prompt), or stuck; then the queued wakes run if the job is free."""
    from core.session import get_pending
    if run.status != "cancelled" or run.stopped:  # cancelled by nobody: the server is stopping (:data:`CUT_OFF`)
        store.update(user, job["id"], running_since=None)
    pending = get_pending(user.id, job["session_id"]) or {}
    current = store.get(user, job["id"]) or job
    if current["status"] != store.ACTIVE and pending and pending.get("status") != "iterations_exceeded":
        # The job was closed while the run went on: nothing is asked for a closed job.
        decline_open_prompt(user, current, "the job was closed")
        pending = {}
    if run.status == "cancelled":
        pass
    elif pending.get("status") == "iterations_exceeded":
        session_runner.decline_prompt(user, job["session_id"], device="jobs")
        _stuck(user, job, "it ran out of steps", run)
    elif pending:
        pass  # an approval or a choice: the job needs the user (refresh_need)
    elif run.status == "error" or (_error(run) and not _final(run)):
        _stuck(user, job, _error(run) or "the run failed", run)
    else:
        final = _final(run)
        quiet = nothing_new(final)
        if quiet is not None:
            store.add_step(user, job["id"], "note", f"Looked again, nothing new: {quiet}", run.run_id)
        elif final.strip():
            store.add_step(user, job["id"], "reply", final, run.run_id)
        _unstick(user, job["id"])
    refresh_need(user, job["id"])
    drain(user, job["id"])


def _stuck(user: User, job: Mapping[str, Any], why: str, run: runs.Run) -> None:
    short = " ".join(str(why).split())[:160]
    store.add_step(user, job["id"], "stuck", f"Dana got stuck: {short}", run.run_id)
    current = store.get(user, job["id"])
    if current is not None and current["status"] == store.ACTIVE:
        store.update(user, job["id"], waiting_on="you", ask=STUCK_ASK)


def _unstick(user: User, job_id: int) -> None:
    """A run ended normally: a "stuck" need an earlier failed run left (the ask :data:`STUCK_ASK`) is
    cleared, unless this run asked something else (then the ask is no longer the stuck one)."""
    current = store.get(user, job_id)
    if current is not None and current["waiting_on"] == "you" and current["ask"] == STUCK_ASK:
        store.update(user, job_id, waiting_on="", ask="")


# --- The tick -----------------------------------------------------------------------------------------

def _due_wake_at(due: str) -> Optional[dt.datetime]:
    """When the day-before-due wake comes: 09:00 the day before a due date, 24 hours before a due time."""
    when = payloads.due_moment(due)
    if when is None:
        return None
    if len(due) == 10:
        return dt.datetime.combine(when.date() - dt.timedelta(days=1), MORNING, tzinfo=when.tzinfo)
    return when - dt.timedelta(days=1)


async def tick(user: User, now: Optional[dt.datetime] = None) -> int:
    """One pass over ``user``'s active jobs; returns how many runs it started."""
    from addons.jobs import waits
    now = now or clock.now()
    started = 0
    for listed in store.list_for(user, (store.ACTIVE,)):
        # Each job is read again: an earlier job's nudge awaited, so the listing may be stale.
        job = store.get(user, listed["id"])
        if job is None or job["status"] != store.ACTIVE:
            continue
        try:
            started += _tick_job(user, job, now)
            waits.reconcile(user, job["id"], now)
            invariant(user, job["id"], now)
            await nudge(user, job["id"], now)
        except Exception:
            logger.exception(f"Jobs tick: job {job['id']} of user {user.id} failed")
    return started


def _tick_job(user: User, job: Dict[str, Any], now: dt.datetime) -> int:
    job = store.get(user, job["id"])
    if job is None or job["status"] != store.ACTIVE:
        return 0  # closed or deleted since the listing
    count = 0
    if job["running_since"] and job["id"] not in _begun:
        store.update(user, job["id"], running_since=None)
        count += wake(user, job["id"], "check", CUT_OFF) is not None
    check = store.parse_local(job["check_at"])
    if check is not None and check <= now:
        # Taken once: check_at clears whether it runs now or waits in the queue.
        why = job["check_why"] or "time to look again"
        store.update(user, job["id"], check_at=None, check_why="")
        count += wake(user, job["id"], "check", f"It is {now.strftime('%A %H:%M')}: {why}") is not None
    if job["due"] and job["due_woken"] != job["due"]:
        at = _due_wake_at(job["due"])
        if at is not None and at <= now:
            store.update(user, job["id"], due_woken=job["due"])
            store.add_step(user, job["id"], "event", f"Due {payloads.due_label(job['due'], now)}")
            count += wake(user, job["id"], "due", f"The job is due {payloads.due_label(job['due'], now)}") is not None
    count += drain(user, job["id"]) is not None
    return count


def invariant(user: User, job_id: int, now: dt.datetime) -> bool:
    """An active job with nothing that will wake it (no check, no open wait, no open prompt, no active run,
    nothing queued) gets a check tomorrow 09:00 and a note; True when it did."""
    job = store.get(user, job_id)
    if job is None or job["status"] != store.ACTIVE or job["check_at"] or job["wakes"]:
        return False
    if store.waits(user, job_id, (store.WAITING,)) or not free(user, job):
        return False
    at = dt.datetime.combine(now.date() + dt.timedelta(days=1), MORNING, tzinfo=now.tzinfo)
    store.update(user, job_id, check_at=store.local(at), check_why="See how it is going")
    store.add_step(user, job_id, "note", "Dana didn't say when to look again: it will look tomorrow at 09:00")
    return True


async def nudge(user: User, job_id: int, now: dt.datetime) -> bool:
    """The one nudge: a job that has needed the user for :data:`NUDGE_HOURS` hours gets one push."""
    refresh_need(user, job_id)
    job = store.get(user, job_id)
    if job is None or not job["needs_since"] or job["nudged_at"]:
        return False
    since = payloads._utc_parse(job["needs_since"])
    if since is None or now - since < dt.timedelta(hours=NUDGE_HOURS):
        return False
    prompt = payloads.pending(user, job)
    what = job["ask"] or (prompt or {}).get("question") or "Dana needs your answer"
    text = f"{job['title']} is waiting for you: {what}"
    store.update(user, job_id, nudged_at=store.utc(now))
    await notify.send(user, notify.Message(f"💼 {text}", kind="notify", data={
        "title": job["title"][:200], "text": text[:4000], "tag": f"job-{job_id}", "channel": "updates",
        "open": f"/jobs/{job_id}"}, about="jobs.waiting", label="A job waits for you", lane="need", card=f"job:{job_id}"))
    return True


def describe_wait(condition: str) -> str:
    return isolate(condition, 120)
