"""Jobs, their steps and their waits in the database, always for one user (another user's id answers
like a missing one). Tables from ``migrations/m0001_jobs.py``; times the server writes itself
(``created_at``, a step's ``at``) are UTC ISO with ``Z``, times a person reads as local (``check_at``,
``next_when``, a wait's ``until``) are local ISO with their offset."""

import datetime as dt
import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

from core import clock
from core.db import get_db_connection
from core.users import User

ACTIVE, DONE, STOPPED = "active", "done", "stopped"
STATUSES = (ACTIVE, DONE, STOPPED)
WAITING_ON = ("", "you", "them")
STEP_KINDS = ("note", "reply", "you", "event", "start", "done", "stopped", "reopened", "stuck")
WAITING, HAPPENED, MISSED, CANCELLED, PAUSED = "waiting", "happened", "missed", "cancelled", "paused"
WAIT_STATUSES = (WAITING, HAPPENED, MISSED, CANCELLED, PAUSED)
STEP_TEXT_MAX = 1000
FIELDS = ("title", "goal", "state", "status", "waiting_on", "ask", "next_text", "next_when", "check_at", "check_why",
          "due", "outcome", "session_id", "wakes", "runs_day", "runs_count", "held_until", "capped_day", "due_woken",
          "needs_since", "nudged_at", "closed_at")


def utc(when: Optional[dt.datetime] = None) -> str:
    """``when`` (default: now, from ``core.clock``) as UTC ISO with ``Z``."""
    return (when or clock.now()).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local(when: dt.datetime) -> str:
    """An aware time as local ISO with its offset (``2026-12-16T19:00:00+02:00``)."""
    return when.astimezone(clock.get_timezone()).replace(microsecond=0).isoformat()


def task_of(user: User, job_id: int) -> Optional[str]:
    """The task ``user``'s job was made from (Dana's offer they said yes to, ``offers.py``), or None."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT task_id FROM job_offers WHERE user_id = ? AND job_id = ?", (user.id, job_id)).fetchone()
    return str(r["task_id"]) if r else None


def drop_offer(user: User) -> None:
    """Forget the offer that waits for an answer (``offers.py``); what the user said no to stays."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM job_offers WHERE user_id = ? AND state = 'open'", (user.id,))
        conn.commit()


def session_id(job_id: int) -> str:
    return f"job-{job_id}"


def _row(r: Any) -> Dict[str, Any]:
    d = dict(r)
    try:
        wakes = json.loads(d.pop("wakes_json") or "[]")
    except ValueError:
        wakes = []
    d["wakes"] = wakes if isinstance(wakes, list) else []
    return d


def create(user: User, *, title: str, goal: str, due: Optional[str]) -> Dict[str, Any]:
    """A new active job of ``user`` (its session id set); returns the row."""
    now = utc()
    with get_db_connection() as conn:
        cur = conn.execute("INSERT INTO jobs (user_id, title, goal, due, created_at, updated_at) "
                           "VALUES (?, ?, ?, ?, ?, ?)", (user.id, title, goal, due, now, now))
        job_id = int(cur.lastrowid)
        conn.execute("UPDATE jobs SET session_id = ? WHERE id = ? AND user_id = ?", (session_id(job_id), job_id, user.id))
        conn.commit()
    out = get(user, job_id)
    assert out is not None
    return out


def get(user: User, job_id: Any) -> Optional[Dict[str, Any]]:
    try:
        job_id = int(job_id)
    except (TypeError, ValueError):
        return None
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user.id)).fetchone()
    return _row(r) if r else None


def by_session(user: User, sid: str) -> Optional[Dict[str, Any]]:
    """The job whose session is ``sid`` (``job-<id>``)."""
    if not sid.startswith("job-") or not sid[4:].isdigit():
        return None
    return get(user, int(sid[4:]))


def list_for(user: User, statuses: Sequence[str] = (), limit: int = 0) -> List[Dict[str, Any]]:
    """``user``'s jobs (only these statuses when given), the most recently changed first."""
    sql, args = "SELECT * FROM jobs WHERE user_id = ?", [user.id]
    if statuses:
        sql += f" AND status IN ({','.join('?' * len(statuses))})"
        args += list(statuses)
    sql += " ORDER BY COALESCE(closed_at, updated_at) DESC, id DESC"
    if limit:
        sql += " LIMIT ?"
        args.append(limit)
    with get_db_connection() as conn:
        return [_row(r) for r in conn.execute(sql, args).fetchall()]


def count_active(user: User) -> int:
    with get_db_connection() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM jobs WHERE user_id = ? AND status = 'active'",
                                (user.id,)).fetchone()[0])


def users_with_active() -> List[str]:
    """The ids of the users who have an active job."""
    with get_db_connection() as conn:
        # scoped: lists user ids only (the tick runs per user)
        return [r[0] for r in conn.execute("SELECT DISTINCT user_id FROM jobs WHERE status = 'active'")]


def update(user: User, job_id: int, **fields: Any) -> Optional[Dict[str, Any]]:
    """Change the named fields of ``user``'s job (``wakes`` is a list); returns the row (None: not theirs)."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown job fields: {sorted(unknown)}")
    cols, args = [], []
    for key, value in fields.items():
        if key == "wakes":
            key, value = "wakes_json", json.dumps(list(value or []), ensure_ascii=False)
        cols.append(f"{key} = ?")
        args.append(value)
    cols.append("updated_at = ?")
    args.append(utc())
    with get_db_connection() as conn:
        conn.execute(f"UPDATE jobs SET {', '.join(cols)} WHERE id = ? AND user_id = ?", (*args, job_id, user.id))
        conn.commit()
    return get(user, job_id)


def delete(user: User, job_id: int) -> bool:
    with get_db_connection() as conn:
        gone = conn.execute("DELETE FROM jobs WHERE id = ? AND user_id = ?", (job_id, user.id)).rowcount
        conn.commit()
    return bool(gone)


def runs_today(user: User, day: str) -> int:
    """How many background runs ``user``'s jobs made on the local day ``day`` (ISO date)."""
    with get_db_connection() as conn:
        return int(conn.execute("SELECT COALESCE(SUM(runs_count), 0) FROM jobs WHERE user_id = ? AND runs_day = ?",
                                (user.id, day)).fetchone()[0])


# --- Steps ----------------------------------------------------------------------------------------

def add_step(user: User, job_id: int, kind: str, text: str, run_id: str = "") -> int:
    if kind not in STEP_KINDS:
        raise ValueError(f"step kind must be one of {STEP_KINDS}")
    text = " ".join(str(text or "").split()) if kind != "reply" else str(text or "").strip()
    if len(text) > STEP_TEXT_MAX:
        text = text[:STEP_TEXT_MAX - 1].rstrip() + "…"
    with get_db_connection() as conn:
        cur = conn.execute("INSERT INTO job_steps (job_id, user_id, at, kind, text, run_id) VALUES (?, ?, ?, ?, ?, ?)",
                           (job_id, user.id, utc(), kind, text, run_id or ""))
        conn.commit()
    return int(cur.lastrowid)


def steps(user: User, job_id: int, limit: int = 100) -> List[Dict[str, Any]]:
    """The job's steps, newest first."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM job_steps WHERE job_id = ? AND user_id = ? ORDER BY at DESC, id DESC "
                            "LIMIT ?", (job_id, user.id, limit)).fetchall()
    return [dict(r) for r in rows]


def last_step(user: User, job_id: int, kind: str, since: str) -> Optional[Dict[str, Any]]:
    """The job's newest step of ``kind`` at or after ``since`` (UTC ISO)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM job_steps WHERE job_id = ? AND user_id = ? AND kind = ? AND at >= ? "
                         "ORDER BY at DESC, id DESC LIMIT 1", (job_id, user.id, kind, since)).fetchone()
    return dict(r) if r else None


# --- Waits ----------------------------------------------------------------------------------------

def add_wait(user: User, job_id: int, *, watch_id: str, condition: str, until: Optional[str]) -> Dict[str, Any]:
    with get_db_connection() as conn:
        cur = conn.execute("INSERT INTO job_waits (job_id, user_id, watch_id, condition, until, status, created_at) "
                           "VALUES (?, ?, ?, ?, ?, 'waiting', ?)", (job_id, user.id, watch_id, condition, until, utc()))
        conn.commit()
    out = get_wait(user, int(cur.lastrowid))
    assert out is not None
    return out


def get_wait(user: User, wait_id: Any) -> Optional[Dict[str, Any]]:
    try:
        wait_id = int(wait_id)
    except (TypeError, ValueError):
        return None
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM job_waits WHERE id = ? AND user_id = ?", (wait_id, user.id)).fetchone()
    return dict(r) if r else None


def waits(user: User, job_id: int, statuses: Sequence[str] = ()) -> List[Dict[str, Any]]:
    """The job's waits (only these statuses when given), oldest first."""
    sql, args = "SELECT * FROM job_waits WHERE job_id = ? AND user_id = ?", [job_id, user.id]
    if statuses:
        sql += f" AND status IN ({','.join('?' * len(statuses))})"
        args += list(statuses)
    with get_db_connection() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY id", args).fetchall()]


def wait_for_watch(user: User, job_id: int, watch_id: str) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM job_waits WHERE job_id = ? AND user_id = ? AND watch_id = ? "
                         "ORDER BY id DESC LIMIT 1", (job_id, user.id, watch_id)).fetchone()
    return dict(r) if r else None


def set_wait(user: User, wait_id: int, status: str) -> None:
    if status not in WAIT_STATUSES:
        raise ValueError(f"wait status must be one of {WAIT_STATUSES}")
    closed = None if status in (WAITING, PAUSED) else utc()
    with get_db_connection() as conn:
        conn.execute("UPDATE job_waits SET status = ?, closed_at = ? WHERE id = ? AND user_id = ?",
                     (status, closed, wait_id, user.id))
        conn.commit()


def parse_local(value: Any) -> Optional[dt.datetime]:
    """A stored local time (ISO with offset, or naive = local) → aware local; None when empty or bad."""
    if not value:
        return None
    try:
        when = dt.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=clock.get_timezone())
    return when.astimezone(clock.get_timezone())


def text_of(row: Mapping[str, Any], key: str) -> str:
    return str(row.get(key) or "")
