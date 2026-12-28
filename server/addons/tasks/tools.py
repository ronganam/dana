"""The tasks tools (docs/tasks-and-triggers.md). Every tool works on what
the connection's user can see: their own lists and tasks plus the lists shared
with them (``service`` / ``groups``). A task is named by its id or its title
(``service.find_task``). ``add_task`` first asks whether the errand is already
on the list (:mod:`.matching`; :data:`ALREADY_LISTED`) and then adds what is
new to that task instead of a second one. ``list_tasks`` offers the tasks it lists
as a dataset ``show`` can draw (core/answer_ui.py)."""

import asyncio
import datetime
import json
import logging
import re
import sqlite3
from typing import Any, Dict, List, Literal, Optional, Tuple

from core import answer_ui, authorship, clock, signals, undoable, users, zones
from core.addons import Color, Connection, Connector, Emoji, sharing
from core.db import connection
from core.text import untrusted
from core.users import User
from addons.tasks import approvals, groups, matching, moments as task_moments, service
from addons.tasks import titles as task_titles
from addons.tasks.addon import addon

logger = logging.getLogger(__name__)

PRIORITIES = ("low", "medium", "high")
DESCRIPTION_SHOWN = 200  # characters of a description list_tasks shows
# add_task: the model's ``same`` (0-1) from which a new to-do is an open task's errand, so no second task is added.
ALREADY_LISTED = 0.85
NOTE_CHARS = 300  # of a new description added to the task already on the list
SEPARATE_HINT = "To add a separate reminder anyway, call add_task again with separate=true."


def _extract_uuid(text: str) -> Optional[str]:
    match = service.TASK_ID.search(text)
    return match.group(0) if match else None


def _parse_relative_time(text: str) -> Optional[str]:
    """Try to parse a natural language relative time into an absolute YYYY-MM-DD HH:MM string.

    Supports: 'now', 'in X hours/minutes/seconds', 'X minutes from now',
    'today/tomorrow at HH:MM', 'HH:MM' (today).
    Returns None if the text cannot be parsed as a relative expression.
    """
    t = text.strip().lower()
    now = clock.now()

    if t == "now":
        return now.strftime("%Y-%m-%d %H:%M")

    m = re.match(r'(?:in\s+)?(\d+)\s*(hour|minute|second|hr|min|sec)s?(?:\s+from\s+now)?$', t)
    if m:
        amount = int(m.group(1))
        unit = m.group(2)
        if unit in ("hour", "hr"):
            dt = now + datetime.timedelta(hours=amount)
        elif unit in ("minute", "min"):
            dt = now + datetime.timedelta(minutes=amount)
        else:
            dt = now + datetime.timedelta(seconds=amount)
        return dt.strftime("%Y-%m-%d %H:%M")

    m = re.match(r'tomorrow(?:\s+at\s+|\s+)(\d{1,2}):(\d{2})(?::(\d{2}))?$', t)
    if m:
        # "Tomorrow" is the day after the user wakes: today's date in a night they have not slept yet.
        day = clock.tomorrow(users.current(), now)
        dt = now.replace(year=day.year, month=day.month, day=day.day, hour=int(m.group(1)), minute=int(m.group(2)),
                         second=int(m.group(3) or 0), microsecond=0)
        return dt.strftime("%Y-%m-%d %H:%M")

    m = re.match(r'today(?:\s+at\s+|\s+)(\d{1,2}):(\d{2})(?::(\d{2}))?$', t)
    if m:
        dt = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=int(m.group(3) or 0), microsecond=0)
        return dt.strftime("%Y-%m-%d %H:%M")

    m = re.match(r'^(\d{1,2}):(\d{2})(?::(\d{2}))?$', t)
    if m:
        dt = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=int(m.group(3) or 0), microsecond=0)
        if dt <= now:
            dt += datetime.timedelta(days=1)
        return dt.strftime("%Y-%m-%d %H:%M")

    return None


def _time_trigger(text: str) -> str:
    """A time trigger as stored ('YYYY-MM-DD HH:MM'): relative words resolved,
    a time already past moved to the next day.

    Raises:
        ValueError: not a time (only a time is kept: ``stores=`` lists it as kept nowhere as text).
    """
    final = (_parse_relative_time(text) or text).strip()
    now = clock.now()
    try:
        when = datetime.datetime.strptime(final, "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
    except ValueError:
        raise ValueError(f"time_trigger {text!r}: use 'YYYY-MM-DD HH:MM'") from None
    if when <= now:
        final = (when + datetime.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        logger.info(f"Time trigger '{text}' was in the past, advanced to tomorrow: {final}")
    return final


def _due(text: str) -> Optional[str]:
    """A due date as stored: relative words resolved; '' → None."""
    return (_parse_relative_time(text) or text).strip() or None


def _trigger_words(triggers_json: Optional[str]) -> List[str]:
    """A task's triggers in words: 'remind 2026-11-24 09:00', 'arriving at home', 'car enter', 'on waking'."""
    try:
        trig = json.loads(triggers_json or "{}")
    except ValueError:
        return []
    out = [f"remind {trig['time']}"] if trig.get("time") else []
    loc = trig.get("location") or {}
    if loc.get("location"):
        out.append(f"{'leaving' if loc.get('event') == 'leave' else 'arriving at'} {loc['location']}")
    if trig.get("car"):
        out.append(f"car {trig['car']}")
    if trig.get("train"):
        out.append("getting off the train" if trig["train"] == "leave" else "on the train")
    if trig.get("wake"):
        out.append("on waking")
    return out


def _no_trains(user: User, train_trigger: Optional[str]) -> str:
    """An error for a train reminder of a user whose trains nothing follows ("" when it is fine)."""
    if train_trigger not in (None, "", "enter", "leave"):
        return "Error: train_trigger must be 'enter' or 'leave'."
    if train_trigger and not signals.usable(user, "train"):
        return ("Error: Dana can't tell when they are on a train: that needs an add-on that follows their trains. "
                "Use a time, place, car or wake-up reminder instead.")
    return ""


def _bad_choice(location_event: Optional[str], car_trigger: Optional[str], priority: Optional[str]) -> str:
    """The error for an argument outside its choices ("" when all are fine)."""
    if location_event not in (None, "", "arrive", "leave"):
        return "Error: location_event must be 'arrive' or 'leave'."
    if car_trigger not in (None, "", "enter", "leave"):
        return "Error: car_trigger must be 'enter' or 'leave'."
    if priority not in (None, "") and priority.strip().lower() not in PRIORITIES:
        return "Error: priority must be 'low', 'medium' or 'high'."
    return ""


def _no_group(user: User, name: str) -> str:
    return f"Error: no task group called '{name}'. Groups: {', '.join(groups.group_names(user))}."


def _task_or_error(user: User, item: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """The task ``item`` names, or the error to return (nothing / several match)."""
    if not (item or "").strip():
        return None, "Error: name the task (its ID from list_tasks, or its title)."
    task, candidates = service.find_task(user, item)
    if task:
        return task, ""
    if candidates:
        listed = "; ".join(f"{authorship.for_prompt(c, 'title', 'a task title')} (ID: {c['id']})" for c in candidates[:8])
        return None, f"Error: '{item}' matches several open tasks: {listed}. Call again with the ID."
    return None, f"Error: no task matches '{item}'. Use list_tasks to find it."


async def _already_listed(user: User, title: str, description: Optional[str]) -> Optional[Dict[str, Any]]:
    """The open task of ``user``'s that is the same errand as a new to-do (the model's ``same`` ≥
    :data:`ALREADY_LISTED`), or None (also when nothing could be compared)."""
    text = title.strip() + (f"\n{description.strip()}" if (description or "").strip() else "")
    found = (await matching.match(user, [{"key": "new", "kind": "todo", "text": text, "source": "a new reminder",
                                          "at": clock.now().isoformat(timespec="minutes")}])).get("new")
    if found is None or found.same < ALREADY_LISTED:
        return None
    task = service.get_task(user, found.task_id)
    return task if task and task.get("status") == "needs_action" else None


def _add_to_listed(user: User, task: Dict[str, Any], description: Optional[str], due_date: Optional[str],
                   triggers: Dict[str, Any]) -> str:
    """Put what a repeated to-do brings on the task already on the list: a description it does not
    contain as a dated note, a due date / triggers only when it has none; with an Undo. Returns
    the tool's answer."""
    fields: Dict[str, Any] = {}
    note, old = " ".join((description or "").split())[:NOTE_CHARS], task.get("description") or ""
    if note and note not in " ".join(old.split()):
        line = f"{clock.now().strftime('%d/%m')}: {note}"
        fields["description"] = f"{old.rstrip()}\n{line}" if old.strip() else line
    if due_date and not task.get("due_date"):
        fields["due_date"] = _due(due_date)
    if triggers and (task.get("triggers") or "{}").strip() in ("", "{}"):
        fields["triggers"] = json.dumps(triggers)
    head = f"Already on the list: '{authorship.for_prompt(task, 'title', 'a task title')}' (ID: {task['id']})."
    if not fields:
        return f"{head} There was nothing new to add. {SEPARATE_HINT}"
    before = service.save_task(user, task["id"], fields)
    after = undoable.row("tasks", "id", task["id"], service.TASK_COLUMNS)
    if after:
        service.record_change_undo(user, f"Updated “{task['title']}”", task["id"], before, after, "add_task")
    added = ", ".join({"description": "a note", "due_date": "the due date", "triggers": "the reminder"}[k] for k in fields)
    return f"{head} Added the new details to it ({added}). {SEPARATE_HINT}"


async def _nothing() -> None:
    return None


def _nobody_else_adds(user: User, args: Dict[str, Any]) -> bool:
    """``standing=`` of add_task: it names no list, and no list Dana could pick for it is seen by anyone else."""
    return not args.get("group") and not any(groups.others_see(user, g["id"]) for g in groups.list_groups(user))


def _nobody_else_updates(user: User, args: Dict[str, Any]) -> bool:
    """``standing=`` of update_task: one task of the user's, in a list nobody else sees, that stays in it."""
    task, _ = service.find_task(user, str(args.get("item") or ""))
    return bool(task and task["user_id"] == user.id and args.get("group") is None
                and not groups.others_see(user, task["group_id"] or groups.default_group_id(user)))


@addon.tool(is_write=True, describe=approvals.add_task, standing=_nobody_else_adds, connector=Connector(
    "add_task", "Add a task", stores={"title": "tasks.title", "description": "tasks.description", "group": "", "location": "", "remind": "", "time_trigger": ""}, gives="adding tasks and reminders, also for a time or a place", model=True,
    description=("Add a task to the user's task list in Dana; a time, place, car or wake-up trigger makes it a "
                 "reminder on their phone. With no trigger and no due date Dana picks the next natural moment from "
                 "the user's habits (getting home, leaving a place, this evening, waking up) and names it in the "
                 "result. An errand already on the list gets no second task: its new details go on the existing "
                 "one, and the result says so.")))
async def add_task(
    conn: Connection,
    title: str,
    due_date: Optional[str] = None,
    priority: Literal["low", "medium", "high"] = "medium",
    group: Optional[str] = None,
    location: Optional[str] = None,
    location_event: Literal["arrive", "leave"] = "arrive",
    time_trigger: Optional[str] = None,
    car_trigger: Optional[Literal["enter", "leave"]] = None,
    train_trigger: Optional[Literal["enter", "leave"]] = None,
    wake_trigger: Optional[bool] = None,
    description: Optional[str] = None,
    call_id: Optional[str] = None,
    remind: bool = True,
    separate: bool = False
) -> str:
    """Add a task to the user's task list; a time, place, car or wake-up trigger makes it a reminder. With no trigger and no due date it gets the next natural moment from the user's habits (getting home, leaving a place, this evening, waking up), named in the result. An errand already on the list gets no second task: its new details go on the existing one, and the result says so.

    Args:
        title: What to do, e.g. 'Buy a gift for Maya'.
        due_date: YYYY-MM-DD (compute it with get_current_time).
        priority: 'low', 'medium' or 'high'.
        group: The task group by name, e.g. 'Work'; picked automatically when left out.
        location: One of the user's zones, e.g. 'home' (get_zones maps 'work' or 'my parents' to one).
        location_event: 'arrive' at or 'leave' the location.
        time_trigger: When to remind, 'YYYY-MM-DD HH:MM' (compute it with get_current_time); a time already past moves to the next day.
        car_trigger: 'enter' or 'leave' the car.
        train_trigger: 'enter' (when they are on the train) or 'leave' (when they get off it).
        wake_trigger: True to remind when the user wakes up.
        description: Details.
        call_id: The phone call it came from (from list_recent_calls / search_calls); the task is linked to it.
        remind: False for a plain to-do with no reminder (only when the user says so).
        separate: True to add it even when the same errand is already on the list (only after a result said it is, and the user wants both).
    """
    user = conn.user
    if not (title or "").strip():
        return "Error: the task needs a title."
    error = _bad_choice(location_event, car_trigger, priority) or _no_trains(user, train_trigger)
    if error:
        return error
    triggers: Dict[str, Any] = {}
    try:
        if location:
            triggers["location"] = {"location": service.resolve_zone(user, location).strip().lower(),
                                    "event": location_event or "arrive"}
        if time_trigger:
            triggers["time"] = _time_trigger(time_trigger)
        if car_trigger:
            triggers["car"] = car_trigger
        if train_trigger:
            triggers["train"] = train_trigger
        if wake_trigger:
            triggers["wake"] = True
        # Already on the list? The emoji and the group are one small model call each: ask all at once.
        listed, title_sanitized, group_id = await asyncio.gather(
            _nothing() if separate else _already_listed(user, title, description),
            task_titles.sanitize_task_title(title), task_titles.resolve_task_group(user, group, title))
        if listed is not None:
            return _add_to_listed(user, listed, description, due_date, triggers)
        moment = None
        if not triggers and not due_date and remind:
            moment = task_moments.next_moment(user, clock.now())
            triggers = dict(moment.triggers)
        call_note = ""
        with connection() as db:
            task_links = []
            if call_id and call_id.strip():
                call_row = db.execute("SELECT id FROM phone_calls WHERE id = ? AND user_id = ?",
                                      (call_id.strip(), user.id)).fetchone()
                if call_row:
                    task_links.append(("call", call_row["id"], "origin"))
                    call_note = f", linked to call {call_row['id']}"
                else:
                    call_note = f" (no call {call_id.strip()} was found, so it is not linked)"
            task_id = service.create_task(
                user, title=title_sanitized, description=(description or "").strip() or None,
                priority=(priority or "medium").strip().lower(), due_date=_due(due_date) if due_date else None,
                triggers=json.dumps(triggers), group_id=group_id, task_links=task_links, conn=db)
            db.commit()
    except (LookupError, ValueError, service.ReadOnly) as e:
        return f"Error: {e}"
    except Exception as e:
        logger.error(f"Error adding task: {e}", exc_info=True)
        return f"Error: Failed to add the task: {e}"

    created = undoable.row("tasks", "id", task_id, service.TASK_COLUMNS)
    if created:
        undoable.delete_created_row(f"Added task “{title_sanitized}”", "tasks", "id", task_id, created,
                                    service.TASK_COLUMNS, "add_task", cascade=(("task_links", "task_id"),),
                                    guard=lambda: service.check_still_writable(user, task_id))
    g = groups.get_group(user, group_id)
    when = _trigger_words(json.dumps(triggers))
    picked = (f" No time was given, so the reminder is {moment.words} (from their habits): tell them, one word "
              "changes it (update_task).") if moment else ""
    return (f"Added task '{title_sanitized}' (ID: {task_id}) to {g['name'] if g else 'General'}"
            + (f", {', '.join(when)}" if when else "") + call_note + "." + picked)


@addon.tool(is_write=True, describe=approvals.update_task, standing=_nobody_else_updates, connector=Connector(
    "update_task", "Update a task", stores={"summary": "tasks.title", "description": "tasks.description", "group": "", "location": "", "item": "", "time_trigger": "", "car_trigger": "", "train_trigger": "", "priority": ""}, gives="changing and completing your tasks", others_text=True, model=True,
    pin=lambda user, args: _pin_task(user, args),
    description=("Change one of the user's tasks in Dana: complete or reopen it, rename it, or change its details, "
                 "group or reminders. Only what you pass changes; '' removes a field.")))
async def update_task(
    conn: Connection,
    item: str,
    summary: Optional[str] = None,
    location: Optional[str] = None,
    location_event: Optional[Literal["arrive", "leave"]] = None,
    time_trigger: Optional[str] = None,
    car_trigger: Optional[str] = None,
    train_trigger: Optional[str] = None,
    wake_trigger: Optional[bool] = None,
    description: Optional[str] = None,
    status: Optional[Literal["needs_action", "completed"]] = None,
    priority: Optional[str] = None,
    due_date: Optional[str] = None,
    group: Optional[str] = None
) -> str:
    """Change a task: complete or reopen it, rename it, or change its details, group or triggers. Only what you pass changes; '' removes a field.

    Args:
        item: The task's ID (from list_tasks) or its title.
        summary: The new title.
        location: A zone to remind at (see get_zones); '' removes the location trigger.
        location_event: 'arrive' or 'leave'.
        time_trigger: 'YYYY-MM-DD HH:MM' (compute it with get_current_time); '' removes it.
        car_trigger: 'enter' or 'leave'; '' removes it.
        train_trigger: 'enter' (on the train) or 'leave' (off it); '' removes it.
        wake_trigger: True to remind on waking, False to stop.
        description: The new details (replaces them); '' clears them.
        status: 'completed' (done) or 'needs_action' (open again).
        priority: 'low', 'medium' or 'high'.
        due_date: YYYY-MM-DD; '' removes it.
        group: Move it to this task group by name; '' moves it to General.
    """
    user = conn.user
    error = _bad_choice(location_event, car_trigger, priority) or _no_trains(user, train_trigger)
    if status not in (None, "", "needs_action", "completed"):
        error = "Error: status must be 'completed' or 'needs_action'."
    if error:
        return error
    try:
        before, error = _task_or_error(user, item)
        if before is None:
            return error
        if service.level_of(user, before) == sharing.READ:
            return f"Error: {service.ReadOnly()}"
        task_id = before["id"]
        new: Dict[str, Any] = {}
        if group is not None:
            g = groups.find_group(user, group) if group else None
            if group and g is None:
                return _no_group(user, group)
            new["group_id"] = g["id"] if g else groups.default_group_id(user)

        try:
            old_triggers = json.loads(before["triggers"] or "{}")
        except ValueError:
            old_triggers = {}
        triggers = json.loads(json.dumps(old_triggers))
        if location == "":
            triggers.pop("location", None)
        elif location:
            event = location_event or (triggers.get("location") or {}).get("event") or "arrive"
            triggers["location"] = {"location": service.resolve_zone(user, location).strip().lower(), "event": event}
        elif location_event and "location" in triggers:
            triggers["location"]["event"] = location_event
        for key, value in (("time", time_trigger), ("car", car_trigger), ("train", train_trigger)):
            if value == "":
                triggers.pop(key, None)
            elif value:
                triggers[key] = _time_trigger(value) if key == "time" else value
        if wake_trigger is not None:
            triggers.pop("wake", None)
            if wake_trigger:
                triggers["wake"] = True
        if triggers != old_triggers:
            new["triggers"] = json.dumps(triggers)

        if summary:
            new["title"] = await task_titles.sanitize_task_title(summary)
        if description is not None:
            new["description"] = description.strip() or None
        if priority is not None:
            new["priority"] = priority.strip().lower() or "medium"
        if due_date is not None:
            new["due_date"] = _due(due_date)
        if status:
            new["status"] = status
        new = {k: v for k, v in new.items() if undoable.norm(v) != undoable.norm(before.get(k))}
        title = new.get("title", before["title"])
        if not new:
            return (f"Nothing to change: '{authorship.for_prompt(before, 'title', 'a task title')}' (ID: {task_id}) "
                    "is already like that.")
        service.save_task(user, task_id, new)
    except (LookupError, ValueError, service.ReadOnly) as e:
        return f"Error: {e}"
    except Exception as e:
        logger.error(f"Error updating task: {e}", exc_info=True)
        return f"Error: Failed to update the task: {e}"

    if new.get("status") == "completed":
        label = f"Completed “{title}”"
    elif new.get("status") == "needs_action":
        label = f"Reopened “{title}”"
    else:
        label = f"Changed task “{title}”"
    after = undoable.row("tasks", "id", task_id, service.TASK_COLUMNS)
    if after:
        service.record_change_undo(user, label, task_id, before, after, "update_task")
    changed = ", ".join({"group_id": "group", "title": "title"}.get(k, k) for k in new)
    shown = title if "title" in new else authorship.for_prompt(before, "title", "a task title")
    return f"Updated task '{shown}' (ID: {task_id}): {changed}."


def _pin_task(user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    """``delete_task``'s arguments with the task pinned to its id (``Connector(pin=)``): the card and the run
    name the same task, even when tasks are renamed in between (several or none: an error, never a guess)."""
    item = str(args.get("item") or "")
    task, error = _task_or_error(user, item)
    if task is None:
        candidates = service.find_task(user, item)[1] if item.strip() else []
        if candidates:  # titles anyone with the list (or an app) may have written: framed
            raise ValueError("Several open tasks match: call again with the ID of the one meant. " + untrusted(
                "the tasks that match", "\n".join(f"{c['title']} (ID: {c['id']})" for c in candidates[:8])))
        raise ValueError(error.removeprefix("Error: "))
    return {**args, "item": task["id"]}


@addon.tool(is_write=True, confirm=True, describe=approvals.delete_task, connector=Connector(
    "delete_task", "Delete a task", stores={"item": ""}, gives="deleting a task", pin=_pin_task, others_text=True,
    description=("Delete one of the user's tasks for good; the user approves it in the Dana app first. A finished "
                 "task is completed with update_task instead.")))
async def delete_task(conn: Connection, item: str) -> str:
    """Delete a task for good (the user is asked first). A finished task is completed with update_task instead.

    Args:
        item: The task's ID (from list_tasks) or its title.
    """
    try:
        task, error = _task_or_error(conn.user, item)
        if task is None:
            return error
        deleted = service.delete_task(conn.user, task["id"])
        return f"Deleted task '{authorship.for_prompt(deleted, 'title', 'a task title')}' (ID: {deleted['id']})."
    except (LookupError, service.ReadOnly) as e:
        return f"Error: {e}"
    except Exception as e:
        logger.error(f"Error deleting task: {e}", exc_info=True)
        return f"Error: Failed to delete the task: {e}"


@addon.tool(connector=Connector(
    "list_places", "List saved places", gives="the names of your saved places (Home, work…)",
    description=("The user's places in Dana (Home and the others they added): the names a location reminder of "
                 "add_task or update_task can use. Map what the user said ('work', 'my parents') to one of them; "
                 "new places are added in Dana's settings.")))
async def get_zones(conn: Connection) -> str:
    """List the user's zones: the places a location reminder can name (Home and the others they added).

    Call this before add_task or update_task with a location, to map what the user said
    ('work', 'my parents') to one of these names. If none matches, show them the list and ask;
    new zones are added in Settings → Zones.
    """
    found = zones.list_zones(conn.user)
    if not found:
        return "You have no zones yet. Add your places in Settings → Zones to use location reminders."
    return "Your zones:\n" + "\n".join(f"- {z.name}{' (Home)' if z.is_home else ''}" for z in found)


def _day_or_none(value: Optional[str]) -> Optional[datetime.date]:
    """A stored due date's day (None when there is none or it does not parse)."""
    try:
        return datetime.date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


# Titles can be others' words (a task made from a call's or a notification's suggestion): framed over the connector.
@addon.tool(connector=Connector(
    "list_tasks", "List tasks", gives="your tasks and reminders: titles, notes, due dates, lists, and their time and place triggers", others_text=True,
    description=("List the user's open tasks in Dana (or completed ones, latest first) with their ids, groups, due "
                 "dates and reminders. The first line says how many there are in all, also when the list is cut.")))
async def list_tasks(conn: Connection, completed: bool = False, group: Optional[str] = None, limit: int = 50) -> str:
    """List open tasks (or completed ones, latest first) with their IDs, groups, due dates and triggers. Not needed before update_task / delete_task when you know the title.

    Args:
        completed: True for completed tasks instead of open ones.
        group: Only this task group, by name (e.g. 'Work').
        limit: At most this many (default 50).
    """
    user = conn.user
    where, args = service.visible_sql(user)
    if group:
        g = groups.find_group(user, group)
        if g is None:
            return _no_group(user, group)
        where, args = f"{where} AND t.group_id = ?", [*args, g["id"]]
    limit = max(1, min(int(limit or 50), 200))
    state = "completed" if completed else "open"
    status = "completed" if completed else "needs_action"
    try:
        with connection() as db:
            rows = db.execute(
                f"""
                SELECT t.id, t.title, t.description, t.priority, t.due_date, t.triggers, t.group_id, t.user_id,
                       t.written_by_app, t.app_text, tg.name AS group_name
                FROM tasks t LEFT JOIN task_groups tg ON t.group_id = tg.id
                WHERE t.status = ? AND {where}
                ORDER BY {'t.updated_at' if completed else 't.created_at'} DESC, t.rowid DESC LIMIT ?
                """, (status, *args, limit)).fetchall()
            total = db.execute(f"SELECT COUNT(*) FROM tasks t WHERE t.status = ? AND {where}",
                               (status, *args)).fetchone()[0]
    except Exception as e:
        logger.error(f"Error listing tasks: {e}", exc_info=True)
        return f"Error: Failed to read the tasks: {e}"
    if not rows:
        return f"You have no {state} tasks{f' in {group}' if group else ''}."

    answer_ui.offer(f"{state.capitalize()} tasks" + (f" in {group}" if group else ""),
                    [{"title": r["title"], "group": r["group_name"] or "General", "due": _day_or_none(r["due_date"]),
                      "priority": r["priority"] or ""} for r in rows],
                    fields=[answer_ui.Field("title", "Task"), answer_ui.Field("group", "List"),
                            answer_ui.Field("due", "Due", "date"), answer_ui.Field("priority", "Priority")])
    levels = groups.shared_lists(user)
    owners: Dict[str, str] = {}
    where_shown = f" in {group}" if group else ""
    lines = [f"You have {total} {state} task{'' if total == 1 else 's'}{where_shown}"
             + (":" if total <= limit else f"; the {'latest' if completed else 'newest'} {len(rows)} of them:")]
    for r in rows:
        place = r["group_name"] or "General"
        level = levels.get(r["group_id"] or "") if r["user_id"] != user.id else None
        if level:
            if r["user_id"] not in owners:
                owner = users.get(r["user_id"])
                owners[r["user_id"]] = owner.name if owner else ""
            place += f" · shared by {owners[r['user_id']]}" + (", read-only" if level == sharing.READ else "")
        bits = [f"{r['priority']} priority"] if r["priority"] in ("low", "high") else []
        bits += ([f"due {r['due_date']}"] if r["due_date"] else []) + _trigger_words(r["triggers"])
        desc = r["description"] or ""
        if len(desc) > DESCRIPTION_SHOWN:
            desc = desc[:DESCRIPTION_SHOWN] + "… (cut)"
        # A task a connected app wrote: its words framed, naming the app (core/authorship.py).
        title, desc = authorship.for_prompt(r, "title", "a task's title"), authorship.for_prompt(r, "description", "a task's note", desc)
        lines.append(f"- {title} [{place}]" + (f" ({' · '.join(bits)})" if bits else "")
                     + (f" — {desc}" if desc else "") + f" (ID: {r['id']})")
    if total > len(rows):
        lines.append(f"(Cut: {len(rows)} of {total} shown; there are {total - len(rows)} more: pass a group"
                     + (" or a higher limit, up to 200.)" if limit < 200 else ".)"))
    return "\n".join(lines)


@addon.tool(connector=Connector("list_task_groups", "List task groups",
            gives="your task lists"))
async def list_task_groups(conn: Connection) -> str:
    """List the task groups the user can see (their own and shared ones) with emoji and task count."""
    try:
        found = groups.list_groups(conn.user)
        if not found:
            return "No task groups defined."
        where, args = service.visible_sql(conn.user)
        with connection() as db:
            open_by_group = {r[0]: r[1] for r in db.execute(
                f"SELECT t.group_id, COUNT(*) FROM tasks t WHERE t.status = 'needs_action' AND {where} "
                "GROUP BY t.group_id", args).fetchall()}
        total = sum(open_by_group.values())
        result = f"Available task groups ({total} open task{'' if total == 1 else 's'} in all):\n"
        for g in found:
            desc = g.get("description", "")
            shared_str = ""
            if g.get("shared_by") is not None:
                shared_str = f" [shared by {g['shared_by']}{', read-only' if g['access'] == sharing.READ else ''}]"
            result += (f"- {g.get('emoji', '📁')} **{g['name']}** ({open_by_group.get(g['id'], 0)} open){shared_str}"
                       f"{f' — {desc}' if desc else ''}\n")
        return result
    except Exception as e:
        logger.error(f"Error listing task groups: {e}", exc_info=True)
        return f"Error: Failed to list task groups: {e}"


@addon.tool(stores={"name": "task_groups.name", "description": "task_groups.description"}, is_write=True)
async def add_task_group(conn: Connection, name: str, emoji: Emoji = "📁", color: Color = "#6366f1", description: str = "") -> str:
    """Add a new task group for organizing tasks.

    Args:
        name: The display name for the group (e.g. 'Fitness', 'Finance').
        emoji: One emoji for the group (e.g. '💪', '💰').
        color: A hex color for the group (e.g. '#ff6b6b'), or a color's name.
        description: Optional description of what this group is for.
    """
    user = conn.user
    try:
        group_id = groups.create_group(user, name, emoji, color, description)
    except ValueError as e:
        return f"Error: {e}"
    except sqlite3.IntegrityError:
        return f"Error: you already have a task group called '{name.strip()}'."
    except Exception as e:
        logger.error(f"Error adding task group: {e}", exc_info=True)
        return f"Error: Failed to add the task group: {e}"
    cols = ("name", "emoji", "color", "description")
    created = undoable.row("task_groups", "id", group_id, cols)
    if created:
        def _undo_group():
            with connection() as c:
                # scoped: undo of the list this user just created: tasks added since keep it
                if c.execute("SELECT 1 FROM tasks WHERE group_id = ?", (group_id,)).fetchone():
                    raise undoable.UndoConflict("Tasks were added to the group since, so it was kept.")
            current = undoable.row("task_groups", "id", group_id, cols)
            if current is None:
                return
            if not undoable.same(current, created, cols):
                raise undoable.UndoConflict("The group was changed since, so it was kept.")
            with connection() as c:
                # scoped: the list this user just created, unchanged since (checked above)
                c.execute("DELETE FROM task_groups WHERE id = ?", (group_id,))
                c.commit()
            sharing.forget(groups.ITEM_TYPE, group_id)
        undoable.safe_record(f"Added group “{name.strip()}”", _undo_group, "add_task_group")
    return f"Added task group '{emoji} {name.strip()}'."


@addon.tool(stores={"name": ""}, is_write=True, confirm=True, describe=approvals.remove_task_group)
async def remove_task_group(conn: Connection, name: str) -> str:
    """Remove a task group (the user is asked first). Its tasks move to 'General'.

    Args:
        name: The name of the group to remove (e.g. 'Fitness').
    """
    user = conn.user
    try:
        group = groups.find_group(user, name)
        if not group:
            return _no_group(user, name)
        if group["id"] == groups.default_group_id(user):
            return "Error: Cannot remove the default 'General' group."
        if group.get("shared_by") is not None:
            return f"Error: Only {group['shared_by'] or 'its owner'} can remove the group '{group['name']}'."
        groups.delete_group(user, group["id"])
        return f"Removed group '{group['name']}'. Its tasks moved to 'General'."
    except Exception as e:
        logger.error(f"Error removing task group: {e}", exc_info=True)
        return f"Error: Failed to remove task group: {e}"
