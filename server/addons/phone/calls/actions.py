"""Acting on a user's suggestion: accept (the task / calendar event it
describes, through that user's own addons), dismiss, edit, reopen.

Nothing is created without the user: a suggestion becomes a task / calendar
event only through :func:`accept_suggestion` (a tap in the app, or the agent
acting on an explicit request in a chat opened from that suggestion). One left
pending for ``SUGGESTION_EXPIRE_DAYS`` goes to the dismissed list
(:func:`expire_pending`), from which any dismissed one can be restored
(:func:`restore_suggestion`). Every function takes the user it acts for;
another user's suggestion answers like one that does not exist.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import re
import weakref
from typing import Any, Dict, Optional, Tuple

from core.db import connection
from core.users import User
from addons.calendar import config as calendar_config, tools as calendar_tools
from core.addons import registry, store
from addons.phone import suggestions as phone_suggestions
from addons.phone.calls.analysis import valid_date
from addons.phone.calls.values import loads, text
from addons.tasks import groups as task_groups, service as tasks_service, titles as task_titles


def resolve_suggestion_id(user: Optional[User], ref: str) -> Optional[str]:
    """``user``'s suggestion by full id or a unique prefix (the agent sometimes shortens ids); ``%`` and ``_``
    in ``ref`` are themselves, never wildcards."""
    ref = (ref or "").strip()
    if not ref or user is None:
        return None
    prefix = ref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with connection() as conn:
        rows = conn.execute("SELECT id FROM call_suggestions WHERE user_id = ? AND (id = ? OR id LIKE ? ESCAPE '\\') "
                            "LIMIT 2", (user.id, ref, prefix)).fetchall()
    return rows[0]["id"] if len(rows) == 1 or (rows and rows[0]["id"] == ref) else None


async def create_task_record(user: User, fields: Dict[str, Any], call_id: Optional[str] = None,
                             link: Optional[Tuple[str, str]] = None) -> str:
    """Insert a task for ``user`` (same rules as POST /api/tasks) and link it to ``call_id``
    (or to ``link`` = (ref_type, ref_id)).

    Raises:
        NotConnected: ``user`` does not have ``tasks``.
        ValueError: no title, or a location trigger naming none of the
            user's zones (``tasks_service.UnknownZone``).
        LookupError / tasks_service.ReadOnly: the list is not one they can add to.
    """
    store.require(user, tasks_service.ADDON)
    title = text(fields.get("title"))
    if not title:
        raise ValueError("A task needs a title")
    title = await task_titles.sanitize_task_title(title)
    group_id = None
    gname = text(fields.get("group"))
    if gname:
        g = task_groups.find_group(user, gname)
        group_id = g["id"] if g else None
    if not group_id:
        group_id = await task_titles.resolve_task_group(user, gname or None, title)

    triggers = fields.get("triggers") or {}
    if not isinstance(triggers, dict):
        triggers = loads(triggers, {}) or {}
    loc = triggers.get("location")
    if isinstance(loc, dict) and loc.get("location"):
        loc["location"] = tasks_service.resolve_zone(user, str(loc["location"])).lower()
        loc["event"] = loc.get("event") if loc.get("event") in ("arrive", "leave") else "arrive"
    triggers = {k: v for k, v in triggers.items() if v not in (None, "", False, {})}

    refs = []
    if call_id:
        refs.append(("call", call_id, "origin"))
    if link and link[1]:
        refs.append((link[0], link[1], "origin"))
    return tasks_service.create_task(
        user, title=title, description=text(fields.get("description")) or None,
        priority=(fields.get("priority") or "medium").lower(), due_date=valid_date(fields.get("due_date")),
        triggers=json.dumps(triggers, ensure_ascii=False), group_id=group_id, task_links=refs)


def undo_created_task(user: User, task_id: str) -> None:
    """Undo of a task :func:`create_task_record` just made for ``user`` (the
    Now screen's accept / "remind me"): removed while it is still open and
    they may still change it.

    Raises:
        RuntimeError: it was completed meanwhile (it is kept).
        UndoConflict: they can no longer change it.
    """
    task = tasks_service.get_task(user, task_id)
    if task and task.get("status") != "needs_action":
        raise RuntimeError("The reminder was already completed, so it was kept.")
    tasks_service.check_still_writable(user, task_id)
    tasks_service.remove_task_rows(task_id)


# suggestion id → held while it is being accepted (a model call or the calendar is waited for).
_accepting: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


async def accept_suggestion(user: User, suggestion_id: str,
                            overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Create the task / calendar event ``user``'s suggestion describes (with edits), for ``user``. Accepted from two
    places at once, it is made once: the second answers ``already``.

    Raises:
        LookupError: not their suggestion.
        NotConnected: ``user`` lacks the addon it needs (``tasks`` / ``calendar``).
    """
    lock = _accepting.setdefault(suggestion_id, asyncio.Lock())
    async with lock:
        return await _accept(user, suggestion_id, overrides)


async def _accept(user: User, suggestion_id: str, overrides: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    s = phone_suggestions.get_suggestion(user, suggestion_id)
    if not s:
        raise LookupError("Suggestion not found")
    if s["status"] != "pending":
        return {"status": s["status"], "id": s["id"], "result_ref": s.get("result_ref"), "already": True}
    payload = dict(s["payload"])
    overrides = dict(overrides or {})
    if s["kind"] == "task_update" and overrides.pop("as_new", False):
        # "A new task instead": the suggestion Dana turned into an update of an open task
        # (addons/phone/known.py), accepted as the task it first was.
        original = payload.get("original") or {}
        s = {**s, "kind": original.get("kind") or "task"}
        payload = dict(original.get("payload") or {"title": payload.get("title"),
                                                   "description": payload.get("description")})
    # Keys present in the request win, including null (clears a due date).
    payload.update(overrides)
    # Remember what was suggested when the user rewrote it (feedback for the prompts).
    if text(payload.get("title")) != text(s["payload"].get("title")) and not payload.get("suggested_title"):
        payload["suggested_title"] = s["payload"].get("title")

    if s["kind"] == "alert":
        _resolve(s["id"], "dismissed", None)
        return {"status": "dismissed", "id": s["id"]}

    if s["kind"] == "event":
        result = await asyncio.to_thread(
            calendar_tools.add_event, store.require(user, calendar_config.ADDON), text(payload.get("title")) or "Event",
            payload.get("start"), payload.get("end") or payload.get("start"),
            payload.get("description"), payload.get("location"))
        if str(result).startswith("Error"):
            raise RuntimeError(result)
        m = re.search(r"ID: (\S+?)\.?$", str(result))
        _resolve(s["id"], "accepted", f"event:{m.group(1) if m else ''}")
        return {"status": "accepted", "id": s["id"], "kind": "event", "message": result}

    if s["kind"] != "task":
        # A kind another addon proposes (``entry_update``): ``@addon.provide("suggestion_kind:<kind>")``
        # makes the change and answers {message, result_ref, undo_id}.
        hook = registry.provider(f"suggestion_kind:{s['kind']}", user)
        if hook is None:
            raise ValueError(f"None of your add-ons can act on a {s['kind']} suggestion")
        res = await hook.func(user, payload)
        _resolve(s["id"], "accepted", res.get("result_ref"), payload=payload)
        return {"status": "accepted", "id": s["id"], "kind": s["kind"], "message": res.get("message") or "",
                "result_ref": res.get("result_ref"), "undo_id": res.get("undo_id")}

    task_id = await create_task_record(user, payload, call_id=s["call_id"])
    _resolve(s["id"], "accepted", f"task:{task_id}", payload=payload)
    return {"status": "accepted", "id": s["id"], "kind": "task", "task_id": task_id}


def _resolve(suggestion_id: str, status: str, result_ref: Optional[str], payload: Optional[Dict[str, Any]] = None):
    """Close a suggestion the caller already found among the user's own."""
    with connection() as conn:
        if payload is not None:
            # scoped: the caller found the suggestion among the user's own
            conn.execute("UPDATE call_suggestions SET payload = ? WHERE id = ?",
                         (json.dumps(payload, ensure_ascii=False), suggestion_id))
        conn.execute(
            # scoped: the caller found the suggestion among the user's own
            "UPDATE call_suggestions SET status = ?, result_ref = ?, resolved_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, result_ref, suggestion_id))
        conn.commit()


def dismiss_suggestion(user: Optional[User], suggestion_id: str) -> bool:
    """Dismiss ``user``'s suggestion (a no-op when it is no longer pending).
    False: not their suggestion."""
    s = phone_suggestions.get_suggestion(user, suggestion_id)
    if not s:
        return False
    if s["status"] == "pending":
        _resolve(suggestion_id, "dismissed", None)
    return True


def restore_suggestion(user: Optional[User], suggestion_id: str) -> Optional[bool]:
    """Put ``user``'s dismissed (or expired) suggestion back to pending. None: not
    theirs; False: it is not dismissed (pending already, or accepted into a task)."""
    s = phone_suggestions.get_suggestion(user, suggestion_id)
    if not s or user is None:
        return None
    if s["status"] != "dismissed":
        return False
    reopen_suggestion(user, suggestion_id, {**s["payload"], phone_suggestions.RESTORED: True})
    return True


def expire_pending(user: User, days: float, now: Optional[datetime.datetime] = None) -> int:
    """``user``'s suggestions pending longer than ``days`` go to the dismissed list
    (``result_ref='expired'``: listed and restorable like any dismissed one), those the user brought back
    themselves left out. Returns how many."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    before = (now.astimezone(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with connection() as conn:
        n = conn.execute("UPDATE call_suggestions SET status = 'dismissed', result_ref = 'expired', "
                         "resolved_at = CURRENT_TIMESTAMP WHERE user_id = ? AND status = 'pending' AND created_at < ? "
                         f"AND json_extract(payload, '$.{phone_suggestions.RESTORED}') IS NULL", (user.id, before)).rowcount
        conn.commit()
    return n


def update_suggestion_payload(user: Optional[User], suggestion_id: str,
                              changes: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Edit ``user``'s pending suggestion (None: not theirs, or not pending)."""
    s = phone_suggestions.get_suggestion(user, suggestion_id)
    if not s or s["status"] != "pending":
        return None
    payload = dict(s["payload"])
    payload.update({k: v for k, v in changes.items() if v is not None})
    with connection() as conn:
        # scoped: get_suggestion(user, suggestion_id) checked above
        conn.execute("UPDATE call_suggestions SET payload = ? WHERE id = ?",
                     (json.dumps(payload, ensure_ascii=False), suggestion_id))
        conn.commit()
    return phone_suggestions.get_suggestion(user, suggestion_id)


def reopen_suggestion(user: User, suggestion_id: str, payload: Dict[str, Any]) -> None:
    """Put ``user``'s suggestion back to pending with ``payload`` (an undo)."""
    with connection() as conn:
        conn.execute(
            "UPDATE call_suggestions SET status = 'pending', result_ref = NULL, resolved_at = NULL, payload = ? "
            "WHERE id = ? AND user_id = ?", (json.dumps(payload, ensure_ascii=False), suggestion_id, user.id))
        conn.commit()
