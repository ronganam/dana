"""Tasks for a user: what they can see and change, and the reads and writes
the tools, the HTTP handlers and other services share (docs/tasks-and-triggers.md).

A task belongs to the owner of its list (``tasks.user_id``) and records who
created it (``tasks.created_by``: reminders go to them). A user sees their own
tasks plus every task in a list shared with them (:mod:`.groups`); a ``read``
share refuses writes (:class:`ReadOnly`). A task the user cannot see answers
as if it did not exist. A user who does not have ``tasks`` connected sees no
task at all (:func:`visible_sql`); HTTP handlers check that first with
``store.require`` (403 ``not_connected``).

Payloads never carry the owner columns; a task seen through a share carries
``shared_by`` / ``access`` (:func:`public_task`).

Events (core/events.py) for the user who acted: ``tasks.task.created``
(``task_id``, ``title``, ``group_id``), ``tasks.task.completed`` (whatever
marked it done: :func:`save_task` emits it when the status becomes
``completed``) and ``tasks.task.deleted`` (``task_id``, ``title``).

A task Dana marked done itself (:mod:`.evidence`) carries ``done_by`` 'dana'
and ``done_why``; reopening it clears both.
"""

import datetime
import json
import logging
import re
import sqlite3
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.addons import marks as text_marks
from core import authorship, clock, events, undoable, users, zones
from core.db import get_db_connection
from core.undoable import UndoConflict
from core.users import User
from core.addons import sharing, store
from addons.tasks import groups, links

logger = logging.getLogger(__name__)

ADDON = "tasks"
# Columns a person edits; an undo only goes ahead while these still hold what
# the tool wrote (so it never overwrites a newer change).
TASK_COLUMNS = ("title", "description", "priority", "due_date", "status", "triggers", "group_id")
# Columns that never leave the server (the app marks leave as ``added_by_app``, the app's name).
OWNER_COLUMNS = ("user_id", "created_by", *authorship.OWNER_COLUMNS)
# The columns whose text an app may write (core/authorship.py): each keeps which app wrote it.
TEXT_COLUMNS = ("title", "description")
text_marks.own("tasks", TEXT_COLUMNS)  # its writes keep whose words these are (core.authorship.writes)
# Who marked a task done ('' the user, 'dana') and Dana's few words why; empty on an open task.
DONE_COLUMNS = ("done_by", "done_why")
# An undo refused because the user lost write access.
NO_LONGER = "You can no longer change this task, so it was left as it is."
# A task id (a UUID), also found inside a longer text.
TASK_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


class ReadOnly(PermissionError):
    """The task (or list) is shared with the user read-only."""

    def __init__(self, what: str = "task") -> None:
        super().__init__(f"This {what} is shared with you read-only, so it can't be changed.")


class UnknownZone(ValueError):
    """A location trigger names a zone the user does not have (core/zones.py)."""


# --- Scope -----------------------------------------------------------------------------

def has_tasks(user: Optional[User]) -> bool:
    return user is not None and store.is_connected(user, ADDON)


def visible_sql(user: Optional[User], alias: str = "t") -> Tuple[str, List[Any]]:
    """A WHERE condition (and its parameters) for the tasks ``user`` can see:
    their own plus those in lists shared with them; nothing without a user or
    without ``tasks``. ``alias`` is the tasks table's alias in the query
    (``""`` for none)."""
    if not has_tasks(user):
        return "0", []
    assert user is not None
    col = f"{alias}." if alias else ""
    shared = list(groups.shared_lists(user))
    if not shared:
        return f"{col}user_id = ?", [user.id]
    return f"({col}user_id = ? OR {col}group_id IN ({','.join('?' * len(shared))}))", [user.id, *shared]


def level_of(user: Optional[User], task: Dict[str, Any]) -> Optional[str]:
    """``owner`` / ``edit`` / ``read`` / None for ``user`` on a task row."""
    if not has_tasks(user):
        return None
    assert user is not None
    if task.get("user_id") == user.id:
        return sharing.OWNER
    return groups.shared_lists(user).get(task.get("group_id") or "")


def get_task(user: Optional[User], task_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The task row (all columns) if ``user`` can see it."""
    if not task_id:
        return None
    where, args = visible_sql(user, "")
    with get_db_connection() as conn:
        row = conn.execute(f"SELECT * FROM tasks WHERE id = ? AND {where}", (task_id, *args)).fetchone()
    return dict(row) if row else None


def writable_task(user: Optional[User], task_id: Optional[str]) -> Dict[str, Any]:
    """The task row if ``user`` may change it.

    Raises:
        LookupError: they cannot see it (or it does not exist).
        ReadOnly: it is in a list shared with them read-only.
    """
    task = get_task(user, task_id)
    if task is None:
        raise LookupError("Task not found")
    if level_of(user, task) == sharing.READ:
        raise ReadOnly()
    return task


def check_still_writable(user: Optional[User], task_id: str) -> None:
    """For an undo, right before it changes or removes a task: ``user`` may
    still change it (its list may have been unshared or made read-only since
    the action). A task that is gone passes (the undo decides what that means).

    Raises:
        UndoConflict: they can no longer change it.
    """
    try:
        writable_task(user, task_id)
    except ReadOnly:
        raise UndoConflict(NO_LONGER) from None
    except LookupError:
        with get_db_connection() as db:
            # scoped: only whether the task exists, after the user's own lookup failed (nothing returned)
            if db.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone():
                raise UndoConflict(NO_LONGER) from None


def find_task(user: Optional[User], ref: str) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """The task ``ref`` names (the tools' lookup): the id anywhere in it, else
    among open tasks the title, with or without its emoji (the user's own task
    wins a tie), else the one title that contains it. ``(None, candidates)``
    when it contains several titles and none equals it; ``(None, [])`` when nothing matches."""
    where, args = visible_sql(user, "")
    found = TASK_ID.search(ref or "")
    with get_db_connection() as db:
        if found:
            row = db.execute(f"SELECT * FROM tasks WHERE id = ? AND {where}", (found.group(0), *args)).fetchone()
            return (dict(row) if row else None), []
        rows = [dict(r) for r in db.execute(
            f"SELECT * FROM tasks WHERE title LIKE ? AND status = 'needs_action' AND {where} "
            "ORDER BY user_id = ? DESC, created_at DESC", (f"%{(ref or '').strip()}%", *args, user.id if user else ""))]
    wanted = _bare_title(ref or "")
    exact = [r for r in rows if _bare_title(r["title"]) == wanted]
    if exact or len(rows) == 1:
        return (exact or rows)[0], []
    return None, rows


def _bare_title(title: str) -> str:
    """A title without its leading emoji / symbols, lower case (what a person types)."""
    return re.sub(r"^\W+", "", title.strip()).lower()


def public_task(user: User, task: Dict[str, Any]) -> Dict[str, Any]:
    """A task row as API payloads show it: no owner columns; ``done_by`` /
    ``done_why`` only when Dana marked it done; ``shared_by`` / ``access``
    when it is seen through a share."""
    out = {k: v for k, v in task.items() if k not in OWNER_COLUMNS and (k not in DONE_COLUMNS or v)}
    out["added_by_app"] = authorship.app_name(authorship.any_app(task, TEXT_COLUMNS))
    level = level_of(user, task)
    if level in (sharing.READ, sharing.EDIT):
        owner = users.get(task.get("user_id") or "")
        out["shared_by"] = owner.name if owner else ""
        out["access"] = level
    return out


# The groups of open reminders, in the order every client lists them (``moment``).
MOMENTS = ("late", "on_waking", "today", "places", "later", "none")


def _local_time(value: Any, tz: Any) -> Optional[datetime.datetime]:
    """An ISO time (naive = local) or a YYYY-MM-DD date → aware local time; None when unparsable."""
    if not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=tz)).astimezone(tz)


def moment_of(task: Dict[str, Any], now: Optional[datetime.datetime] = None) -> Optional[str]:
    """The group an open reminder is listed under (one of :data:`MOMENTS`), the
    same on every client; None for a finished one.

    ``late``: its time passed (its only moment), or with no moment its due date
    is before today; ``today``: a time later today, or no time but due today
    (all day); ``on_waking``: a wake trigger; ``places``: a place or the car;
    ``later``: a time (or, with no moment, a due date) after today; ``none``:
    no moment and no due date."""
    if task.get("status") not in (None, "needs_action"):
        return None
    now = now or clock.now()
    tz = now.tzinfo or clock.get_timezone()
    today = now.date()
    try:
        trig = json.loads(task.get("triggers") or "{}") if isinstance(task.get("triggers"), str) else (task.get("triggers") or {})
    except ValueError:
        trig = {}
    trig = trig if isinstance(trig, dict) else {}
    at = _local_time(trig.get("time"), tz)
    wake = bool(trig.get("wake"))
    place = bool(trig.get("location")) or bool(trig.get("car"))
    due = _local_time(task.get("due_date"), tz)
    if at is None and not wake and not place:
        if due is None:
            return "none"
        d = due.date()
        return "late" if d < today else "today" if d == today else "later"
    if at is not None and at < now and not wake and not place:
        return "late"
    if at is not None and at >= now and at.date() == today:
        return "today"
    if wake:
        return "on_waking"
    if place:
        return "places"
    return "late" if at is not None and at < now else "later"


def list_tasks(user: User) -> List[Dict[str, Any]]:
    """Every task ``user`` can see with its list's name / emoji / color and
    its links (the ``GET /api/tasks`` payload), open first, newest first; an
    open one carries its ``moment`` (:func:`moment_of`), a finished one ``null``."""
    where, args = visible_sql(user)
    with get_db_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            f"""
            SELECT t.*, tg.name AS group_name, tg.emoji AS group_emoji, tg.color AS group_color
            FROM tasks t
            LEFT JOIN task_groups tg ON t.group_id = tg.id
            WHERE {where}
            ORDER BY t.status ASC, t.created_at DESC
            """, args).fetchall()]
    all_links = links.links_for_tasks(user, [t["id"] for t in rows])
    now = clock.now()
    out = []
    for t in rows:
        item = public_task(user, t)
        item["links"] = all_links.get(t["id"], [])
        item["moment"] = moment_of(t, now)
        out.append(item)
    return out


def tasks_for_call(user: Optional[User], call_id: str) -> List[Dict[str, Any]]:
    """Tasks linked to a call that ``user`` can see."""
    where, args = visible_sql(user)
    with get_db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT t.id, t.title, t.status, t.priority, t.due_date, t.triggers, l.role, t.written_by_app, t.app_text
            FROM task_links l JOIN tasks t ON t.id = l.task_id
            WHERE l.ref_type = 'call' AND l.ref_id = ? AND {where}
            ORDER BY t.created_at
            """, (call_id, *args)).fetchall()
    return [dict(r) for r in rows]


# --- Writes ------------------------------------------------------------------------------

def _target_group(user: User, group_id: Optional[str]) -> Tuple[str, str]:
    """(group id, its owner) for a task ``user`` puts in list ``group_id``
    (their 'General' list when None).

    Raises:
        LookupError: they cannot see the list.
        ReadOnly: the list is shared with them read-only.
    """
    group_id = group_id or groups.default_group_id(user)
    level = groups.access(user, group_id)
    if level is None:
        raise LookupError("Task group not found")
    if level == sharing.READ:
        raise ReadOnly("list")
    owner = groups.owner_of(group_id)
    assert owner is not None
    return group_id, owner


def create_task(user: User, *, title: str, description: Optional[str] = None, priority: str = "medium",
                due_date: Optional[str] = None, triggers: str = "{}",
                group_id: Optional[str] = None, task_links: Sequence[Tuple[str, str, str]] = (),
                conn: Optional[sqlite3.Connection] = None, carries: Optional[Dict[str, Any]] = None) -> str:
    """Insert an open task created by ``user`` in list ``group_id`` (their
    'General' list when None), ``triggers`` already as JSON text, and link it (``(ref_type, ref_id, role)`` each).
    The task belongs to the list's owner. With ``conn`` it runs in the
    caller's transaction (the caller commits). ``carries``: a row whose app-written words the new task's text
    repeats (a first step of a task), so each of its columns is marked as that row's app's. Returns the new id.

    Raises:
        LookupError: the list is not one ``user`` can see.
        ReadOnly: the list is shared with them read-only.
    """
    gid, owner = _target_group(user, group_id)
    task_id = str(uuid.uuid4())
    marks = authorship.writes(None, [c for c, v in (("title", title), ("description", description)) if v])
    carried = authorship.any_app(carries, TEXT_COLUMNS) if carries is not None else ""
    if carried:
        marks = authorship.writes({authorship.MARKS: {c: carried for c in TEXT_COLUMNS}}, ())
    db = conn or get_db_connection()
    try:
        db.execute(
            """
            INSERT INTO tasks (id, title, description, priority, due_date, status, triggers, group_id, created_at,
                               updated_at, user_id, created_by, written_by_app, app_text)
            VALUES (?, ?, ?, ?, ?, 'needs_action', ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?, ?, ?, ?)
            """,
            (task_id, title, description, priority, due_date, triggers, gid,
             owner, user.id, marks[authorship.SUMMARY], marks[authorship.MARKS]))
        for ref_type, ref_id, role in task_links:
            links.link_task(task_id, ref_type, ref_id, role, conn=db)
        if conn is None:
            db.commit()
    finally:
        if conn is None:
            db.close()
    events.emit("tasks.task.created", user, task_id=task_id, title=title, group_id=gid)
    return task_id


def save_task(user: User, task_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    """Write ``fields`` (columns of :data:`TASK_COLUMNS`, ``snooze_count``,
    :data:`DONE_COLUMNS`) to a task ``user`` may change; moving it to another
    list (``group_id``) needs edit on that list and gives the task to that
    list's owner. A status that becomes ``completed`` emits
    ``tasks.task.completed``; any other status clears :data:`DONE_COLUMNS`.
    Returns the row as it was before.

    Raises:
        LookupError: the task (or the target list) is not one they can see.
        ReadOnly: the task or the target list is shared with them read-only.
    """
    before = writable_task(user, task_id)
    sets = dict(fields)
    changed = [c for c in TEXT_COLUMNS if c in sets and (sets[c] or "") != (before.get(c) or "")]
    if authorship.MARKS not in sets and changed:
        # each column written: the app's words, or the user's own once they write that column
        sets.update(authorship.writes(before, changed, TEXT_COLUMNS, sets))
    if "group_id" in sets and sets["group_id"] != before.get("group_id"):
        sets["group_id"], sets["user_id"] = _target_group(user, sets["group_id"])
    if not sets:
        return before
    if sets.get("status", "completed") != "completed":
        sets.update({c: "" for c in DONE_COLUMNS})
    with get_db_connection() as conn:
        # scoped: writable_task(user, task_id) checked above
        conn.execute(f"UPDATE tasks SET {', '.join(c + ' = ?' for c in sets)}, updated_at = CURRENT_TIMESTAMP "
                     "WHERE id = ?", (*sets.values(), task_id))
        conn.commit()
    if sets.get("status") == "completed" and before.get("status") != "completed":
        events.emit("tasks.task.completed", user, task_id=task_id, title=sets.get("title") or before.get("title") or "")
    return before


def restore_task(user: User, task_id: str, before: Dict[str, Any], after: Dict[str, Any],
                 columns: Sequence[str] = TASK_COLUMNS) -> None:
    """Undo of a change ``user`` made to a task: put ``columns`` back to
    ``before`` while they still hold ``after`` — through :func:`save_task`, so
    it is checked like a new edit: write access on the list the task is in
    now and, when it goes back to another list, on that list too; the owner
    follows the list it goes back to.

    Raises:
        UndoConflict: it was deleted, changed again, or ``user`` can no longer
            change it where it is or where it would go back to.
    """
    changed = [c for c in columns if undoable.norm(before.get(c)) != undoable.norm(after.get(c))] or list(columns)
    try:
        current = writable_task(user, task_id)
    except ReadOnly:
        raise UndoConflict(NO_LONGER) from None
    except LookupError:
        with get_db_connection() as db:
            # scoped: only whether the task exists, after the user's own lookup failed (nothing returned)
            if db.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone():
                raise UndoConflict(NO_LONGER) from None
        raise UndoConflict("It was deleted in the meantime, so there is nothing to restore.") from None
    if not undoable.same(current, after, changed):
        raise UndoConflict("It was changed again since, so it was left as it is.")
    try:
        back = {c: before.get(c) for c in changed}
        text = [c for c in TEXT_COLUMNS if c in back]
        if text:  # each column's text goes back to whoever wrote it (unknown: the marks stay as they are)
            back.update(authorship.restored(before if authorship.MARKS in before else current, current, text,
                                            TEXT_COLUMNS))
        save_task(user, task_id, back)
    except (LookupError, ReadOnly):
        raise UndoConflict(NO_LONGER) from None


def record_change_undo(user: User, label: str, task_id: str, before: Dict[str, Any], after: Dict[str, Any],
                       source: str) -> Optional[str]:
    """Register the undo of a change ``user`` just made to a task
    (:func:`restore_task`). Returns the undo id (None if it could not be registered)."""
    return undoable.safe_record(label, lambda: restore_task(user, task_id, before, after), source)


def delete_task(user: User, task_id: str) -> Dict[str, Any]:
    """Delete a task ``user`` may change, with its links. Returns the deleted row.

    Raises:
        LookupError / ReadOnly: as :func:`writable_task`.
    """
    task = writable_task(user, task_id)
    remove_task_rows(task_id)
    events.emit("tasks.task.deleted", user, task_id=task_id, title=task.get("title") or "")
    return task


def record_delete_undo(user: User, label: str, task_id: str, source: str) -> Optional[str]:
    """Register the undo of a deletion ``user`` is about to make (call it before :func:`delete_task`): the task
    and its links come back as they are now, on the list it was in when they may still write there."""
    before = writable_task(user, task_id)
    task = undoable.row("tasks", "id", task_id) or {}
    with get_db_connection() as conn:
        # scoped: writable_task(user, task_id) checked above
        links = [dict(r) for r in conn.execute("SELECT * FROM task_links WHERE task_id = ?", (task_id,))]

    def _restore() -> None:
        sets = dict(task)
        try:
            if before.get("group_id"):
                sets["group_id"], sets["user_id"] = _target_group(user, before["group_id"])
        except (LookupError, ReadOnly):
            raise UndoConflict(NO_LONGER) from None
        with get_db_connection() as conn:
            for table, row in [("tasks", sets), *(("task_links", link) for link in links)]:
                conn.execute(f"INSERT OR IGNORE INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                             tuple(row.values()))
            conn.commit()

    return undoable.safe_record(label, _restore, source)


def remove_task_rows(task_id: str) -> None:
    """Delete a task and its links, no questions asked: for undoing a task the
    caller itself just created (access was checked when it was created)."""
    with get_db_connection() as conn:
        # scoped: undo of a task the caller itself just created (docstring)
        conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        conn.execute("DELETE FROM task_links WHERE task_id = ?", (task_id,))
        conn.commit()


# --- The project link (``tasks.project_id``: a knowledge project's id, no foreign key) ---

def project_task_counts(user: User, project_ids: Sequence[str]) -> Dict[str, int]:
    """How many tasks ``user`` can see carry each of ``project_ids`` (ids without any are left out)."""
    if not project_ids:
        return {}
    where, args = visible_sql(user, "")
    with get_db_connection() as conn:
        rows = conn.execute(f"SELECT project_id, COUNT(*) AS n FROM tasks WHERE project_id IN "
                            f"({','.join('?' * len(project_ids))}) AND {where} GROUP BY project_id",
                            (*project_ids, *args)).fetchall()
    return {r["project_id"]: r["n"] for r in rows}


def project_tasks(user: User, project_id: str) -> List[Dict[str, Any]]:
    """The tasks ``user`` can see that carry ``project_id``, open first, newest
    first, as API payloads show them (:func:`public_task`)."""
    where, args = visible_sql(user, "")
    with get_db_connection() as conn:
        rows = conn.execute(f"SELECT * FROM tasks WHERE project_id = ? AND {where} "
                            "ORDER BY status ASC, created_at DESC", (project_id, *args)).fetchall()
    return [public_task(user, dict(r)) for r in rows]


def project_in_use(project_id: str) -> bool:
    """Any task (anyone's) carries ``project_id``: the knowledge addon keeps a
    project whose creation is undone once something was saved into it."""
    with get_db_connection() as conn:
        # scoped: only whether the project is in use, nothing of the task is returned
        return conn.execute("SELECT 1 FROM tasks WHERE project_id = ? LIMIT 1", (project_id,)).fetchone() is not None


def forget_project(owner: User, project_id: str) -> None:
    """A project was deleted by its ``owner``: their tasks that carry it are
    deleted (with their links), everyone else's only lose the link."""
    with get_db_connection() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM tasks WHERE project_id = ? AND user_id = ?",
                                             (project_id, owner.id))]
        for tid in ids:
            # scoped: the owner's own tasks (selected above)
            conn.execute("DELETE FROM tasks WHERE id = ?", (tid,))
            conn.execute("DELETE FROM task_links WHERE task_id = ?", (tid,))
        # scoped: the project is gone (its owner deleted it): others' tasks only lose the link
        conn.execute("UPDATE tasks SET project_id = NULL WHERE project_id = ?", (project_id,))
        conn.commit()


def complete_task(user: User, task_id: str, *, done_by: str = "", done_why: str = "") -> Dict[str, Any]:
    """Mark a task done (``done_by`` 'dana' with ``done_why`` when Dana noticed
    it itself: :mod:`.evidence`). Returns the row as it was before.

    Raises:
        LookupError / ReadOnly: as :func:`writable_task`.
    """
    return save_task(user, task_id, {"status": "completed", "done_by": done_by, "done_why": done_why})


def snooze_task(user: User, task_id: str, triggers: str) -> Dict[str, Any]:
    """Replace the triggers (JSON text), keep it open and count the snooze
    (``POST /api/tasks/{id}/snooze``, Now). Returns the row as it was before.

    Raises:
        LookupError / ReadOnly: as :func:`writable_task`.
    """
    before = writable_task(user, task_id)
    with get_db_connection() as conn:
        # scoped: writable_task(user, task_id) checked above
        conn.execute("UPDATE tasks SET triggers = ?, status = 'needs_action', done_by = '', done_why = '', "
                     "snooze_count = COALESCE(snooze_count, 0) + 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (triggers, task_id))
        conn.commit()
    return before


# --- Location triggers ------------------------------------------------------------------

def resolve_zone(user: User, name: str) -> str:
    """The name of ``user``'s zone called ``name`` (any case), as they wrote it;
    "home" is their Home zone whatever it is called.

    Raises:
        UnknownZone: they have no zones, or none by that name (the message lists theirs).
    """
    found = zones.find(user, name) or (zones.home(user) if name.strip().lower() == "home" else None)
    if found is not None:
        return found.name
    names = [z.name for z in zones.list_zones(user)]
    if not names:
        raise UnknownZone("Location reminders need one of your zones, and you have none yet: add your places "
                          "in Settings → Zones. Use a time, car or wake-up reminder instead.")
    raise UnknownZone(f"'{name.strip()}' is not one of your zones. Your zones: {', '.join(names)}.")
