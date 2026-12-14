"""A job as the clients read it (docs/jobs.md, "JobCard", "Job"; the shared contract is
tests/fixtures/jobs_web.json): the card, the whole job with its check, waits, open prompt and
timeline, and the times in the user's words."""

import datetime as dt
from typing import Any, Dict, List, Mapping, Optional

from core import action_log, approval_text, clock, runs
from core.addons.addon import get_addon
from core.addons.hooks import isolate
from core.session import get_pending
from core.users import User
from addons.jobs import store
from addons.jobs.addon import ADDON

TIMELINE_MAX = 100
PROMPT_STATUSES = ("pending_approval", "tool_call", "awaiting_selection")


# --- Times in words ---------------------------------------------------------------------------------

def _day_month(d: dt.date, today: dt.date) -> str:
    return f"{d.day} {d.strftime('%b')}" + (f" {d.year}" if d.year != today.year else "")


def time_label(when: Optional[dt.datetime], now: Optional[dt.datetime] = None) -> str:
    """"Today 16:00", "Tomorrow 09:00", "Yesterday 18:30", "Wed 19:00" (within six days), else "17 Mar"."""
    if when is None:
        return ""
    now = now or clock.now()
    when = when.astimezone(now.tzinfo)
    days = (when.date() - now.date()).days
    hm = when.strftime("%H:%M")
    if days == 0:
        return f"Today {hm}"
    if days == 1:
        return f"Tomorrow {hm}"
    if days == -1:
        return f"Yesterday {hm}"
    if -6 <= days <= 6:
        return f"{when.strftime('%a')} {hm}"
    return _day_month(when.date(), now.date())


def day_label(when: Optional[dt.datetime], now: Optional[dt.datetime] = None) -> str:
    """A past moment's day: "Today", "Yesterday", "Mon" (this week), else "2 Dec"."""
    if when is None:
        return ""
    now = now or clock.now()
    d = when.astimezone(now.tzinfo).date()
    days = (now.date() - d).days
    if days == 0:
        return "Today"
    if days == 1:
        return "Yesterday"
    if 1 < days <= 6:
        return d.strftime("%a")
    return _day_month(d, now.date())


def due_moment(due: Optional[str]) -> Optional[dt.datetime]:
    """When a due date (``YYYY-MM-DD``: the end of that day) or date-time falls."""
    if not due:
        return None
    if len(due) == 10:
        try:
            d = dt.date.fromisoformat(due)
        except ValueError:
            return None
        return dt.datetime.combine(d, dt.time(23, 59), tzinfo=clock.get_timezone())
    return store.parse_local(due)


def due_label(due: Optional[str], now: Optional[dt.datetime] = None) -> str:
    """"Today", "Tomorrow", "Fri 18 Dec"; a due time adds it ("Fri 18 Dec 18:00")."""
    if not due:
        return ""
    now = now or clock.now()
    when = due_moment(due)
    if when is None:
        return due
    days = (when.date() - now.date()).days
    hm = "" if len(due) == 10 else f" {when.strftime('%H:%M')}"
    if days == 0:
        return f"Today{hm}"
    if days == 1:
        return f"Tomorrow{hm}"
    return f"{when.strftime('%a')} {_day_month(when.date(), now.date())}{hm}"


def _utc_parse(value: Any) -> Optional[dt.datetime]:
    if not value:
        return None
    try:
        when = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


# --- State --------------------------------------------------------------------------------------------

def running(user: User, job: Mapping[str, Any]) -> bool:
    return runs.runs.active(user.id, job["session_id"]) is not None


def open_prompt(user: User, job: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The approval or choice open in the job's session (the stored pending prompt), else None."""
    pending = get_pending(user.id, job["session_id"]) if job.get("session_id") else None
    return pending if pending and pending.get("status") in PROMPT_STATUSES else None


def needs_user(user: User, job: Mapping[str, Any]) -> bool:
    """The job needs the user: a prompt is open in its session, or it waits on them."""
    return job["status"] == store.ACTIVE and (job["waiting_on"] == "you" or open_prompt(user, job) is not None)


def chip(user: User, job: Mapping[str, Any], is_running: Optional[bool] = None) -> Dict[str, str]:
    """The card's chip (clients show it as it is): Done, Stopped, Working (a run is active), Needs you,
    Waiting (on someone else), On track."""
    if job["status"] == store.DONE:
        return {"label": "Done", "tone": "done"}
    if job["status"] == store.STOPPED:
        return {"label": "Stopped", "tone": "stopped"}
    if running(user, job) if is_running is None else is_running:
        return {"label": "Working", "tone": "working"}
    if needs_user(user, job):
        return {"label": "Needs you", "tone": "needs"}
    if job["waiting_on"] == "them":
        return {"label": "Waiting", "tone": "waiting"}
    return {"label": "On track", "tone": "ok"}


def _next(user: User, job: Mapping[str, Any], now: dt.datetime) -> Optional[Dict[str, Any]]:
    if job["status"] != store.ACTIVE:
        return None
    if job["next_text"]:
        when = store.parse_local(job["next_when"])
        return {"text": job["next_text"], "when": store.local(when) if when else None, "when_label": time_label(when, now)}
    options = []
    check = store.parse_local(job["check_at"])
    if check is not None:
        options.append((check, job["check_why"] or "Dana looks again"))
    for w in store.waits(user, job["id"], (store.WAITING,)):
        until = store.parse_local(w["until"])
        if until is not None:
            options.append((until, f"Waiting: {isolate(w['condition'], 120)}"))
    if not options:
        return None
    when, text = min(options, key=lambda o: o[0])
    return {"text": text, "when": store.local(when), "when_label": time_label(when, now)}


def card(user: User, job: Mapping[str, Any], now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """The JobCard: what a list row and Now's "Dana is on it" show."""
    now = now or clock.now()
    is_running = running(user, job)
    closed = _utc_parse(job["closed_at"])
    return {"id": job["id"], "title": job["title"], "state": job["state"], "status": job["status"],
            "chip": chip(user, job, is_running), "waiting_on": job["waiting_on"], "ask": job["ask"],
            "running": is_running, "next": _next(user, job, now), "due": job["due"] or None,
            "due_label": due_label(job["due"], now), "outcome": job["outcome"],
            "closed_at": job["closed_at"] or None, "closed_label": day_label(closed, now) if closed else "",
            "updated_at": job["updated_at"], "open": f"/jobs/{job['id']}"}


def pending(user: User, job: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The open prompt as the job page shows it: an approval (its card) or a choice (its options)."""
    p = open_prompt(user, job)
    if p is None:
        return None
    if p["status"] == "awaiting_selection":
        options = [o.get("label") if isinstance(o, dict) else str(o) for o in p.get("options") or []]
        return {"kind": "selection", "call_id": str(p.get("tool_call_id") or ""),
                "question": str(p.get("prompt") or "Pick one"), "card": None,
                "options": [o for o in options if o], "multiple": bool(p.get("multiple"))}
    described = approval_text.describe(str(p.get("tool_name") or ""), p.get("tool_args"), user)
    return {"kind": "approval", "call_id": str(p.get("tool_call_id") or ""), "question": described["question"],
            "card": {**described, "facts": [list(f) for f in described.get("facts") or []]},
            "options": [], "multiple": False}


def _own_tools() -> set:
    return {t.name for t in get_addon(ADDON).tools}


def timeline(user: User, job: Mapping[str, Any], now: Optional[dt.datetime] = None,
             limit: int = TIMELINE_MAX) -> List[Dict[str, Any]]:
    """The job's steps merged with the user's "What Dana did" rows whose why is this job, newest first."""
    now = now or clock.now()
    out: List[tuple] = []
    for s in store.steps(user, job["id"], limit):
        at = _utc_parse(s["at"])
        out.append((at, {"id": f"s:{s['id']}", "at": s["at"], "at_label": time_label(at, now), "kind": s["kind"],
                         "text": s["text"], "detail": "", "outcome": "", "undo_id": None}))
    own = _own_tools()
    rows, _ = action_log.entries(user, why="jobs", why_ref=str(job["id"]), limit=limit)
    for r in rows:
        if r.get("tool") in own:
            continue
        at = _utc_parse(r["at"])
        undo = r.get("undo") or {}
        out.append((at, {"id": f"a:{r['id']}", "at": store.utc(at) if at else r["at"], "at_label": time_label(at, now),
                         "kind": r["kind"], "text": r["title"], "detail": r.get("detail") or "",
                         "outcome": r["outcome"], "undo_id": undo.get("id") if isinstance(undo, dict) else None}))
    floor = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    out.sort(key=lambda pair: (pair[0] or floor, pair[1]["id"]), reverse=True)
    return [item for _, item in out[:limit]]


def check(job: Mapping[str, Any], now: dt.datetime) -> Optional[Dict[str, Any]]:
    at = store.parse_local(job["check_at"])
    if at is None or job["status"] != store.ACTIVE:
        return None
    return {"at": store.local(at), "at_label": time_label(at, now), "why": job["check_why"] or "Dana looks again"}


def wait_json(w: Mapping[str, Any], now: dt.datetime) -> Dict[str, Any]:
    until = store.parse_local(w["until"])
    return {"id": w["id"], "condition": w["condition"], "until": store.local(until) if until else None,
            "until_label": time_label(until, now), "status": w["status"],
            "open": f"/watching/{w['watch_id']}" if w["watch_id"] else None}


def job(user: User, row: Mapping[str, Any], now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """The whole job: the card plus its goal, session, check, waits, open prompt and timeline."""
    now = now or clock.now()
    return {**card(user, row, now), "goal": row["goal"], "session_id": row["session_id"],
            "created_at": row["created_at"], "check": check(row, now),
            "waits": [wait_json(w, now) for w in store.waits(user, row["id"])][-20:],
            "pending": pending(user, row), "timeline": timeline(user, row, now)}


def listing(user: User, now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """``GET /api/jobs``: active jobs (needing the user first, then the nearest due, then the most recently
    changed), the last 20 closed, and the counts."""
    now = now or clock.now()
    active = [card(user, j, now) for j in store.list_for(user, (store.ACTIVE,))]
    far = dt.datetime.max.replace(tzinfo=dt.timezone.utc)
    active.sort(key=lambda c: c["updated_at"], reverse=True)
    active.sort(key=lambda c: (c["chip"]["tone"] != "needs", due_moment(c["due"]) or far))
    closed = [card(user, j, now) for j in store.list_for(user, (store.DONE, store.STOPPED), limit=20)]
    return {"jobs": active, "closed": closed,
            "counts": {"active": len(active), "needs_you": sum(1 for c in active if c["chip"]["tone"] == "needs")}}
