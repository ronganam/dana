"""The watches, their fires and their trace in the database, always for one user
(another user's id answers like a missing one). Tables from
``migrations/m0001_watches.py`` and ``m0002_trace.py``; ``app_id`` (the connected app a watch
was made for) from ``m0006_made_by_app.py``, ``say_kind`` (how Dana tells it unasked) from ``m0008_say_kind.py``."""

import datetime as dt
import json
import uuid
from typing import Any, Callable, Dict, List, Mapping, Optional

from core import clock, standing
from core.db import connection
from core.users import User

ACTIVE, PAUSED, DONE, EXPIRED = "active", "paused", "done", "expired"
STATUSES = (ACTIVE, PAUSED, DONE, EXPIRED)
# An action of a fire without an outcome yet: not begun, or begun (it may have been done).
WAITING, STARTED = "waiting", "started"
FIRE_DAYS = 90
TRACE_DAYS = 30
TRACE_PER_WATCH = 2000
TRACE_DATA_CHARS = 4000
TRACE_COLUMNS = "id, watch_id, at, trigger_id, event_type, event_id, summary, data, outcome, reason, near"
COLUMNS = ("id, user_id, title, kind, status, request, spec, task_id, created_at, updated_at, next_time, "
           "fires_count, last_fired_at, closed_at, checks, checks_day, checks_today, noise, app_id, say_kind")

# Called with the user after any change to their watches (the engine's cache).
_listeners: List[Callable[[User], None]] = []


def on_change(fn: Callable[[User], None]) -> None:
    """Call ``fn(user)`` after every change to that user's watches."""
    _listeners.append(fn)


def _changed(user: User) -> None:
    for fn in _listeners:
        fn(user)


def _now() -> str:
    return clock.now().isoformat(timespec="seconds")


def _row(r: Any) -> Dict[str, Any]:
    d = dict(r)
    d["spec"] = json.loads(d.get("spec") or "{}")
    return d


def create(user: User, *, title: str, kind: str, request: str, spec: Dict[str, Any], task_id: Optional[str],
           next_time: Optional[str], app_id: Optional[str] = None, say_kind: Optional[str] = None) -> Dict[str, Any]:
    """A new active watch of ``user``; returns its row. ``app_id``: the connected app it was made for;
    ``say_kind``: the kind it tells the user as (docs/speak.md), for one an add-on made."""
    wid = uuid.uuid4().hex[:12]
    now = _now()
    with connection() as conn:
        conn.execute("INSERT INTO watches (id, user_id, title, kind, status, request, spec, task_id, created_at, "
                     "updated_at, next_time, app_id, say_kind) VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)",
                     (wid, user.id, title, kind, request, json.dumps(spec, ensure_ascii=False), task_id, now, now,
                      next_time, app_id, say_kind))
        conn.commit()
    _changed(user)
    return get(user, wid) or {}


def get(user: User, watch_id: str) -> Optional[Dict[str, Any]]:
    """``user``'s watch, or None (also for someone else's id)."""
    with connection() as conn:
        r = conn.execute(f"SELECT {COLUMNS} FROM watches WHERE id = ? AND user_id = ?", (watch_id, user.id)).fetchone()
    return _row(r) if r else None


def list_for(user: User, statuses: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """``user``'s watches, newest first (only these statuses when given)."""
    sql = f"SELECT {COLUMNS} FROM watches WHERE user_id = ?"
    args: List[Any] = [user.id]
    if statuses:
        sql += f" AND status IN ({','.join('?' * len(statuses))})"
        args += statuses
    with connection() as conn:
        rows = conn.execute(sql + " ORDER BY created_at DESC, rowid DESC", args).fetchall()
    return [_row(r) for r in rows]


def update(user: User, watch_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    """Change some columns of ``user``'s watch (``spec`` as a dict); returns the row after, None when not theirs.
    A changed spec ends what the watch may do without asking (docs/watches.md, "Without asking")."""
    allowed = {"title", "kind", "status", "request", "spec", "task_id", "next_time", "closed_at", "app_id",
               "say_kind"}
    sets = {k: (json.dumps(v, ensure_ascii=False) if k == "spec" else v) for k, v in fields.items() if k in allowed}
    if not sets:
        return get(user, watch_id)
    if "spec" in fields:
        before = get(user, watch_id)
        if before is not None and before["spec"] != fields["spec"]:
            standing.edited(user, "watch", watch_id)
    sets["updated_at"] = _now()
    with connection() as conn:
        cur = conn.execute(f"UPDATE watches SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ? AND user_id = ?",
                           (*sets.values(), watch_id, user.id))
        conn.commit()
    if not cur.rowcount:
        return None
    _changed(user)
    return get(user, watch_id)


def close(user: User, watch_id: str, status: str) -> Optional[Dict[str, Any]]:
    """End ``user``'s watch as ``done`` or ``expired`` (nothing more fires)."""
    return update(user, watch_id, status=status, closed_at=_now(), next_time=None)


def delete(user: User, watch_id: str) -> Optional[Dict[str, Any]]:
    """Delete ``user``'s watch and its fires; returns what was deleted (for undo), None when not theirs."""
    row = get(user, watch_id)
    if row is None:
        return None
    with connection() as conn:
        fires = [dict(r) for r in conn.execute("SELECT id, watch_id, user_id, at, trigger_id, event_type, event, "
                                                "actions FROM watch_fires WHERE watch_id = ? AND user_id = ?",
                                                (watch_id, user.id)).fetchall()]
        conn.execute("DELETE FROM watch_fires WHERE watch_id = ? AND user_id = ?", (watch_id, user.id))
        conn.execute("DELETE FROM watches WHERE id = ? AND user_id = ?", (watch_id, user.id))
        conn.commit()
    standing.gone(user, "watch", watch_id)
    row["_fires"] = fires
    _changed(user)
    return row


def restore(user: User, row: Dict[str, Any]) -> None:
    """Put back a watch :func:`delete` returned (undo), with its fires."""
    with connection() as conn:
        # scoped: the row is the user's own deleted watch, written back with their user id
        conn.execute(f"INSERT OR REPLACE INTO watches ({COLUMNS}) VALUES ({','.join('?' * 20)})",
                     (row["id"], user.id, row["title"], row["kind"], row["status"], row["request"],
                      json.dumps(row["spec"], ensure_ascii=False), row["task_id"], row["created_at"],
                      row["updated_at"], row["next_time"], row["fires_count"], row["last_fired_at"],
                      row["closed_at"], row.get("checks") or 0, row.get("checks_day"), row.get("checks_today") or 0,
                      row.get("noise") or "{}", row.get("app_id"), row.get("say_kind")))
        for f in row.get("_fires") or []:
            conn.execute("INSERT OR REPLACE INTO watch_fires (id, watch_id, user_id, at, trigger_id, event_type, "
                         "event, actions) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (f["id"], f["watch_id"], user.id, f["at"], f["trigger_id"], f["event_type"], f["event"],
                          f["actions"]))
        conn.commit()
    _changed(user)


def by_task(user: User, task_id: str) -> List[Dict[str, Any]]:
    """``user``'s open watches about task ``task_id`` (reminders)."""
    with connection() as conn:
        rows = conn.execute(f"SELECT {COLUMNS} FROM watches WHERE user_id = ? AND task_id = ? "
                            "AND status IN ('active', 'paused')", (user.id, task_id)).fetchall()
    return [_row(r) for r in rows]


# --- Fires ----------------------------------------------------------------------------


def _fire(r: Any) -> Dict[str, Any]:
    d = dict(r)
    d["event"] = json.loads(d.get("event") or "{}")
    d["actions"] = json.loads(d.get("actions") or "[]")
    return d


def add_fire(user: User, watch_id: str, *, trigger_id: str, event_type: str, event: Dict[str, Any],
             actions: Optional[List[Dict[str, Any]]] = None, at: Optional[dt.datetime] = None) -> str:
    """Record that ``user``'s watch fired; returns the fire id."""
    fid = uuid.uuid4().hex[:12]
    when = (at or clock.now()).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("INSERT INTO watch_fires (id, watch_id, user_id, at, trigger_id, event_type, event, actions) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (fid, watch_id, user.id, when, trigger_id, event_type,
                      json.dumps(event, ensure_ascii=False, default=str), json.dumps(actions or [], ensure_ascii=False)))
        conn.execute("UPDATE watches SET fires_count = fires_count + 1, last_fired_at = ?, updated_at = ? "
                     "WHERE id = ? AND user_id = ?", (when, _now(), watch_id, user.id))
        conn.commit()
    _changed(user)
    return fid


def set_fire_actions(user: User, fire_id: str, actions: List[Dict[str, Any]]) -> None:
    """Store what the actions of ``user``'s fire did."""
    with connection() as conn:
        conn.execute("UPDATE watch_fires SET actions = ? WHERE id = ? AND user_id = ?",
                     (json.dumps(actions, ensure_ascii=False), fire_id, user.id))
        conn.commit()


def fires(user: User, watch_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """The fires of ``user``'s watch, newest first."""
    with connection() as conn:
        rows = conn.execute("SELECT id, at, trigger_id, event_type, event, actions FROM watch_fires "
                            "WHERE watch_id = ? AND user_id = ? ORDER BY at DESC, rowid DESC LIMIT ?",
                            (watch_id, user.id, limit)).fetchall()
    return [_fire(r) for r in rows]


def fires_since(user: User, since: dt.datetime) -> List[Dict[str, Any]]:
    """The last fire of each of ``user``'s watches since ``since``, with the watch's ``title`` and how many
    ``times`` it fired, newest first."""
    with connection() as conn:
        rows = conn.execute("SELECT f.id, f.watch_id, f.at, f.trigger_id, f.event_type, f.event, f.actions, w.title "
                            "FROM watch_fires f JOIN watches w ON w.id = f.watch_id "
                            "WHERE f.user_id = ? AND f.at >= ? ORDER BY f.at DESC, f.rowid DESC LIMIT 200",
                            (user.id, since.isoformat(timespec="seconds"))).fetchall()
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if r["watch_id"] in out:
            out[r["watch_id"]]["times"] += 1
        else:
            out[r["watch_id"]] = {**_fire(r), "times": 1}
    return list(out.values())


def unfinished(user: User, since: dt.datetime) -> List[Dict[str, Any]]:
    """``user``'s fires since ``since`` with an action that has no outcome yet, with their watch id, oldest first."""
    with connection() as conn:
        rows = conn.execute("SELECT id, watch_id, at, trigger_id, event_type, event, actions FROM watch_fires "
                            "WHERE user_id = ? AND at >= ? ORDER BY at, rowid",
                            (user.id, since.isoformat(timespec="seconds"))).fetchall()
    return [f for f in map(_fire, rows)
            if not f["actions"] or any(a.get("status") in (WAITING, STARTED) for a in f["actions"])]


def get_fire(user: User, fire_id: str) -> Optional[Dict[str, Any]]:
    """One fire of ``user``'s, with its watch id, or None."""
    with connection() as conn:
        r = conn.execute("SELECT id, watch_id, at, trigger_id, event_type, event, actions FROM watch_fires "
                         "WHERE id = ? AND user_id = ?", (fire_id, user.id)).fetchone()
    return _fire(r) if r else None


def prune(user: User, now: dt.datetime) -> int:
    """Delete ``user``'s fires older than :data:`FIRE_DAYS`; returns how many."""
    cutoff = (now - dt.timedelta(days=FIRE_DAYS)).isoformat(timespec="seconds")
    with connection() as conn:
        cur = conn.execute("DELETE FROM watch_fires WHERE user_id = ? AND at < ?", (user.id, cutoff))
        conn.commit()
    return cur.rowcount


# --- Trace ----------------------------------------------------------------------------


def trace_data(data: Mapping[str, Any]) -> str:
    """An event's data as the trace stores it: JSON of at most :data:`TRACE_DATA_CHARS` characters (long texts
    cut first, then whole fields dropped)."""
    out = json.dumps(data, ensure_ascii=False, default=str)
    if len(out) <= TRACE_DATA_CHARS:
        return out
    cut = {k: (v[:400] + "…" if isinstance(v, str) and len(v) > 400 else v) for k, v in data.items()}
    out = json.dumps(cut, ensure_ascii=False, default=str)
    while len(out) > TRACE_DATA_CHARS and cut:
        cut.pop(max(cut, key=lambda k: len(json.dumps(cut[k], ensure_ascii=False, default=str))))
        cut["_cut"] = True
        out = json.dumps(cut, ensure_ascii=False, default=str)
    return out


def add_trace(user: User, rows: List[Dict[str, Any]]) -> None:
    """Store trace rows of ``user`` (``{watch_id, trigger_id, event_type, event_id, summary, data, outcome,
    reason, near, at?}``; ``data`` a dict) in one transaction."""
    if not rows:
        return
    when = _now()
    with connection() as conn:
        conn.executemany(
            "INSERT INTO watch_trace (user_id, watch_id, at, trigger_id, event_type, event_id, summary, data, "
            "outcome, reason, near) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(user.id, r["watch_id"], r.get("at") or when, r.get("trigger_id") or "", r.get("event_type") or "",
              r.get("event_id") or "", str(r.get("summary") or "")[:200], trace_data(r.get("data") or {}),
              r["outcome"], str(r.get("reason") or "")[:300], 1 if r.get("near") else 0) for r in rows])
        conn.commit()


def trace(user: User, watch_id: str, limit: int = 100, outcome: str = "") -> List[Dict[str, Any]]:
    """The trace of ``user``'s watch, newest first; ``outcome``: ``near`` (near misses and fires), ``fired``,
    or one outcome name ("" or ``all``: every row)."""
    sql = f"SELECT {TRACE_COLUMNS} FROM watch_trace WHERE user_id = ? AND watch_id = ?"
    args: List[Any] = [user.id, watch_id]
    if outcome == "near":
        sql += " AND near = 1"
    elif outcome and outcome != "all":
        sql += " AND outcome = ?"
        args.append(outcome)
    with connection() as conn:
        rows = conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["data"] = json.loads(d.get("data") or "{}")
        d["near"] = bool(d["near"])
        out.append(d)
    return out


def prune_trace(user: User, now: dt.datetime) -> int:
    """Delete ``user``'s trace rows older than :data:`TRACE_DAYS` and all but the newest
    :data:`TRACE_PER_WATCH` of each watch; returns how many."""
    cutoff = (now - dt.timedelta(days=TRACE_DAYS)).isoformat(timespec="seconds")
    with connection() as conn:
        n = conn.execute("DELETE FROM watch_trace WHERE user_id = ? AND at < ?", (user.id, cutoff)).rowcount
        over = conn.execute("SELECT watch_id FROM watch_trace WHERE user_id = ? GROUP BY watch_id HAVING COUNT(*) > ?",
                            (user.id, TRACE_PER_WATCH)).fetchall()
        for r in over:
            n += conn.execute(
                "DELETE FROM watch_trace WHERE user_id = ? AND watch_id = ? AND id <= (SELECT id FROM watch_trace "
                "WHERE user_id = ? AND watch_id = ? ORDER BY id DESC LIMIT 1 OFFSET ?)",
                (user.id, r["watch_id"], user.id, r["watch_id"], TRACE_PER_WATCH)).rowcount
        conn.commit()
    return n


def seen_events(user: User, event_type: str, since: dt.datetime) -> List[Dict[str, Any]]:
    """The distinct events of ``event_type`` the trace kept for ``user`` since ``since`` (any watch's), oldest
    first: ``{at, event_id, data}``; what dry runs see of a type that has no history of its own."""
    with connection() as conn:
        rows = conn.execute("SELECT at, event_id, data FROM watch_trace WHERE user_id = ? AND event_type = ? "
                            "AND at >= ? AND outcome != 'unstored' ORDER BY id",
                            (user.id, event_type, since.isoformat(timespec="seconds"))).fetchall()
    out: List[Dict[str, Any]] = []
    seen = set()
    for r in rows:
        key = r["event_id"] or f"{r['at']}|{r['data']}"
        if key in seen:
            continue
        seen.add(key)
        try:
            data = json.loads(r["data"] or "{}")
        except ValueError:
            continue
        if isinstance(data, dict) and data:
            out.append({"at": r["at"], "event_id": r["event_id"], "data": data})
    return out
