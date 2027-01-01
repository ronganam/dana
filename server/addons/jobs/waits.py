"""What a job waits for: each wait is a watch the job owns (docs/jobs.md, "Waits").

``update_job(wait_for=[{condition, until?}])`` → :func:`add`: the condition is compiled as any watch request,
its actions replaced with one ``job`` action (``on_match`` and ``on_deadline``), ``repeat: once``, the window
ending at ``until`` (else in 14 days). When the watch fires, watches asks the ``job_wake`` provider
(:func:`job_wake`): the wait becomes ``happened`` / ``missed``, an ``event`` step says what happened and the
job wakes. Closing the job pauses its open waits, reopening resumes them, deleting deletes their watches.
"""

import datetime as dt
import logging
from typing import Any, Dict, List, Mapping, Optional, Set

from core import authorship, clock, web_address
from core.addons.hooks import isolate
from core.users import User
from addons.jobs import store
from addons.jobs.addon import addon

logger = logging.getLogger(__name__)

MAX_OPEN = 8
DEFAULT_DAYS = 14
MAX_DAYS = 60
CONDITION_MAX = 200
# A wait whose watch closed this long ago without waking the job is given up (reconcile).
SETTLE = dt.timedelta(minutes=2)


def _watches():
    from addons.watches import compiler, service, spec as S, store as wstore
    return compiler, service, S, wstore


def _cut_off(user: User, now: dt.datetime) -> Set[str]:
    """The watches with a fire whose actions are still to be finished (after a restart: by their next pass)."""
    from addons.watches import engine, store as wstore
    return {f["watch_id"] for f in wstore.unfinished(user, now - engine.GRACE)}


def parse_until(value: Any, now: dt.datetime) -> Optional[dt.datetime]:
    """A wait's ``until`` (local ``YYYY-MM-DDTHH:MM`` or a date: its 20:00).

    Raises:
        ValueError: unreadable, in the past or more than 60 days ahead.
    """
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) == 10:
        text += "T20:00"
    when = store.parse_local(text)
    if when is None:
        raise ValueError(f"until {value!r}: use YYYY-MM-DDTHH:MM")
    if when <= now:
        raise ValueError(f"until {value!r} is in the past")
    if when > now + dt.timedelta(days=MAX_DAYS):
        raise ValueError(f"until {value!r} is more than {MAX_DAYS} days ahead")
    return when


def _new_address(user: User, sp: Mapping[str, Any]) -> str:
    """The address of a page this wait would follow that the user did not write in the job's chat: it may come from a
    message the job read, and Dana opens no page on others' word ("" when there is none)."""
    _, service, S, _ = _watches()
    typed = "\n".join(authorship.typed_texts())
    for trigger, follow in service.followed(user, sp):
        for value in S.pinned_values([{"spec": {"triggers": [trigger]}}], trigger["event_type"], follow.field) or []:
            if not web_address.named_in(value, typed):
                return value
    return ""


async def add(user: User, job: Mapping[str, Any], items: List[Any]) -> List[str]:
    """Add waits to ``job``; returns one line per item (what was added, or why not, in words)."""
    compiler, service, S, _ = _watches()
    out: List[str] = []
    now = clock.now()
    for item in items:
        if isinstance(item, str):
            item = {"condition": item}
        if not isinstance(item, dict):
            out.append("A wait needs a condition.")
            continue
        condition = " ".join(str(item.get("condition") or "").split())[:CONDITION_MAX]
        if not condition:
            out.append("A wait needs a condition.")
            continue
        if len(store.waits(user, job["id"], (store.WAITING,))) >= MAX_OPEN:
            out.append(f"Not waiting for “{condition}”: the job already waits for {MAX_OPEN} things; "
                       "cancel one first (cancel_waits).")
            continue
        try:
            until = parse_until(item.get("until"), now)
        except ValueError as e:
            out.append(f"Not waiting for “{condition}”: {e}.")
            continue
        try:
            compiled = await compiler.compile_request(user, condition, now=now)
        except compiler.CompileError as e:
            out.append(f"Couldn't wait for “{condition}”: {e.message} ({'; '.join(e.errors)[:300]}). "
                       "Rephrase it as something that happens, or use check_at.")
            continue
        end = until or now + dt.timedelta(days=DEFAULT_DAYS)
        action = [{"type": "job", "job_id": int(job["id"])}]
        raw = {**compiled.spec, "kind": "watch", "task_title": "", "repeat": "once", "on_match": action,
               "on_deadline": action, "window_end": S.fmt(end),
               "title": f"{job['title']}: {condition}"[:120]}
        raw.pop("task_id", None)
        if not raw.get("window_start") or (S.parse_local(raw.get("window_start")) or now) > end:
            raw["window_start"] = S.fmt(now)
        try:
            sp = service.validate(user, raw, budget=False)
        except service.Invalid as e:
            out.append(f"Couldn't wait for “{condition}”: {'; '.join(e.errors)[:300]}.")
            continue
        address = _new_address(user, sp)
        if address:
            out.append(f"Not waiting for “{condition}”: the user has not written {address} in this chat. Ask them for "
                       "the page's address (waiting_on \"you\"), then wait for it.")
            continue
        try:
            row = await service.save_new(user, sp, f"[{job['title']}] {condition}")
        except service.Invalid as e:
            out.append(f"Couldn't wait for “{condition}”: {'; '.join(e.errors)[:300]}")
            continue
        store.add_wait(user, job["id"], watch_id=row["id"], condition=condition,
                       until=store.local(until) if until else None)
        out.append(f"Waiting for “{condition}”" + (f" until {store.local(until)[:16]}" if until else
                                                    f" (for up to {DEFAULT_DAYS} days)"))
    return out


def cancel(user: User, job_id: int, wait_ids: List[Any]) -> List[str]:
    """Cancel these open waits of the job (their watches deleted); one line per id."""
    out = []
    for wid in wait_ids:
        w = store.get_wait(user, wid)
        if w is None or w["job_id"] != job_id:
            out.append(f"No wait {wid} on this job.")
            continue
        if w["status"] not in (store.WAITING, store.PAUSED):
            out.append(f"Wait {wid} is already {w['status']}.")
            continue
        cancel_one(user, w)
        out.append(f"Stopped waiting for “{w['condition']}”")
    return out


def cancel_one(user: User, w: Mapping[str, Any]) -> None:
    _, _, _, wstore = _watches()
    if w["watch_id"]:
        wstore.delete(user, w["watch_id"])
    store.set_wait(user, w["id"], store.CANCELLED)


def pause_all(user: User, job_id: int) -> int:
    """The job closed: its open waits whose watch is active pause (watch and wait ``paused``: the ones
    :func:`resume_all` resumes). A wait whose watch is not active (the user paused it, it ended) stays as
    it is; reconcile settles it once the job is active again."""
    _, _, _, wstore = _watches()
    n = 0
    for w in store.waits(user, job_id, (store.WAITING,)):
        row = wstore.get(user, w["watch_id"]) if w["watch_id"] else None
        if row is None or row["status"] != wstore.ACTIVE:
            continue
        wstore.update(user, row["id"], status=wstore.PAUSED)
        store.set_wait(user, w["id"], store.PAUSED)
        n += 1
    return n


def resume_all(user: User, job_id: int) -> int:
    """The job reopened: the waits :func:`pause_all` paused resume, when their watch is still the paused one
    and in its window (a watch the user resumed meanwhile just goes on); the rest are cancelled."""
    _, service, S, wstore = _watches()
    now = clock.now()
    n = 0
    for w in store.waits(user, job_id, (store.PAUSED,)):
        row = wstore.get(user, w["watch_id"]) if w["watch_id"] else None
        end = S.parse_local(row["spec"].get("window_end")) if row else None
        if row is None or row["status"] not in (wstore.PAUSED, wstore.ACTIVE) or (end is not None and end <= now):
            if row is not None:
                wstore.delete(user, row["id"])
            store.set_wait(user, w["id"], store.CANCELLED)
            continue
        if row["status"] == wstore.PAUSED:
            service.set_status(user, row, wstore.ACTIVE)
        store.set_wait(user, w["id"], store.WAITING)
        n += 1
    return n


def delete_all(user: User, job_id: int) -> None:
    """The job is deleted: its waits' watches go too."""
    _, _, _, wstore = _watches()
    for w in store.waits(user, job_id):
        if w["watch_id"]:
            wstore.delete(user, w["watch_id"])


def reconcile(user: User, job_id: int, now: dt.datetime) -> int:
    """Open waits of an active job whose watch is gone, paused (in Watching: it would never wake the job),
    or closed a while ago without waking the job, become ``cancelled`` with a note (the invariant then
    takes over); returns how many."""
    _, _, _, wstore = _watches()
    n = 0
    for w in store.waits(user, job_id, (store.WAITING,)):
        row = wstore.get(user, w["watch_id"]) if w["watch_id"] else None
        if row is not None and row["status"] == wstore.ACTIVE:
            continue
        if row is not None and row["status"] != wstore.PAUSED:
            closed = store.parse_local(row.get("closed_at"))
            if (closed is not None and now - closed < SETTLE) or row["id"] in _cut_off(user, now):
                continue  # its last fire may still be running, or was cut off by a restart
        store.set_wait(user, w["id"], store.CANCELLED)
        why = ("its watch was deleted" if row is None else "its watch was paused" if row["status"] == wstore.PAUSED
               else "its watch ended without news")
        store.add_step(user, job_id, "note", f"Stopped waiting for “{isolate(w['condition'], 120)}”: {why}")
        n += 1
    return n


def _why(condition: str, kind: str) -> str:
    """The wake's why, the condition only (Dana's words): what was seen goes in the wake's framed event."""
    return f"No news by the deadline: {condition}" if kind == "deadline" else f"Happened: {condition}"


def _event_text(condition: str, kind: str, seen: Optional[Mapping[str, Any]]) -> str:
    """The ``event`` step on the job's timeline (shown to the user; framed in the job's prompt)."""
    summary = str((seen or {}).get("summary") or "").strip() if kind != "deadline" else ""
    return _why(condition, kind) + (f" ({summary})" if summary else "")


@addon.provide("job_wake")
async def job_wake(user: User, job_id: Any, watch_id: str, kind: str,
                   seen: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Watches' ``job`` action fired: the wait closes and the job wakes (``kind`` ``wait`` / ``deadline``).
    None when the job is gone or closed (watches records the action as skipped)."""
    from addons.jobs import runner
    job = store.get(user, job_id)
    if job is None or job["status"] != store.ACTIVE:
        return None
    w = store.wait_for_watch(user, job["id"], str(watch_id))
    condition = w["condition"] if w else "something the job waited for"
    if w is not None:
        if w["status"] not in (store.WAITING, store.PAUSED):
            return f"the wait was already {w['status']}"
        store.set_wait(user, w["id"], store.MISSED if kind == "deadline" else store.HAPPENED)
    text = _event_text(condition, kind, seen)
    store.add_step(user, job["id"], "event", text)
    event = None
    if seen:
        event = str(seen.get("summary") or "")
        data = seen.get("data")
        if data:
            event = f"{event}\n{data}" if event else str(data)
    run = runner.wake(user, job["id"], "deadline" if kind == "deadline" else "wait", _why(condition, kind),
                      event=event)
    return "the job woke" if run is not None else "the job will look at it when it is free"
