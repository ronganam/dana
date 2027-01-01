"""The trigger engine: when a task's reminder fires, for whom, and how often
(docs/tasks-and-triggers.md).

Triggers are stored on the task (``tasks.triggers`` JSON): ``time``,
``location`` (``{location, event}``), ``car`` and ``train`` (``enter`` / ``leave``), ``wake``.
A task's triggers fire for the user who created it (``tasks.created_by``),
also when the task is on someone else's shared list, while that user can still
see the task; the reminder goes to them.

Entry points:

- :func:`fire` — "fire the triggers of type T (and target) for user U": called
  by the addon's event handlers (hooks.py) for core's location / car signals
  (``core.signal.location`` / ``core.signal.car``) and the wake flow's
  ``core.user.woke``;
- :func:`check_time_triggers` — one user's due time triggers, run for every
  user with ``tasks`` by the addon's job (hooks.py).

The tasks one event (or one time check) rings go out together as one reminder
(:func:`send_reminders`) with ``core.notify.send``: the text to Telegram, one
``reminder`` event (``core.notify.reminder_data``) to every channel the user
has (the phone's push).

Refire / flap / cooldown marks are per user (table ``task_trigger_marks``); a
place / car trigger also keeps a ring floor (``TRIGGER_MIN_GAP_MINUTES``).
"""

import asyncio
import datetime
import json
import logging
import os
from typing import Any, Dict, List, Optional, Set, Tuple

from core import authorship, clock, notify
from core.db import connection
from core.text import escape_markdown
from core.users import User
from addons.tasks import service

logger = logging.getLogger(__name__)
_background: Set["asyncio.Task[None]"] = set()  # location / car reminders being sent

TRIGGER_TYPES = ("location_arrive", "location_leave", "car_enter", "car_leave", "train_enter", "train_leave",
                 "time", "wake")

_OPPOSITE_TRIGGER = {
    "location_arrive": "location_leave",
    "location_leave": "location_arrive",
    "car_enter": "car_leave",
    "car_leave": "car_enter",
    "train_enter": "train_leave",
    "train_leave": "train_enter",
}

_TRIGGER_STYLE = {
    "time": ("⏰", "Time Reminder"),
    "location_arrive": ("📍", "Location Arrival Reminder"),
    "location_leave": ("📍", "Location Departure Reminder"),
    "car_enter": ("🚗", "Car Arrival Reminder"),
    "car_leave": ("🚗", "Car Departure Reminder"),
    "train_enter": ("🚆", "On the Train Reminder"),
    "train_leave": ("🚆", "Off the Train Reminder"),
    "wake": ("☀️", "Wake Up Reminder"),
}


def _trigger_cooldown_minutes() -> int:
    try:
        return max(0, int(os.getenv("TRIGGER_REFIRE_COOLDOWN_MINUTES", "120")))
    except ValueError:
        return 120


def _flap_minutes() -> int:
    """Max leave->return gap still considered GPS jitter (not a real visit)."""
    try:
        return max(0, int(os.getenv("TRIGGER_FLAP_MINUTES", "3")))
    except ValueError:
        return 3


def _min_gap_minutes() -> int:
    """The ring floor: a place / car trigger does not ring a task again this soon after its last ring."""
    try:
        return max(0, int(os.getenv("TRIGGER_MIN_GAP_MINUTES", "15")))
    except ValueError:
        return 15


# --- Marks (per user) ------------------------------------------------------------------

def _fire_key(trigger_type: str, uid: str) -> str:
    return f"last_trigger_v2_{trigger_type}_{uid}"


def _event_key(trigger_type: str, target: str) -> str:
    return f"last_event_v2_{trigger_type}_{target or '-'}"


def _parse_mark(value: str) -> Optional[datetime.datetime]:
    try:
        dt = datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return dt.replace(tzinfo=datetime.timezone.utc) if dt.tzinfo is None else dt


def _mark_get(user: User, key: str) -> Optional[datetime.datetime]:
    try:
        with connection() as conn:
            row = conn.execute("SELECT at FROM task_trigger_marks WHERE user_id = ? AND key = ?",
                               (user.id, key)).fetchone()
        return _parse_mark(row["at"]) if row else None
    except Exception as e:
        logger.warning(f"Trigger mark read failed for {key}: {e}")
        return None


def _mark_set_now(user: User, key: str) -> None:
    try:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with connection() as conn:
            conn.execute("INSERT OR REPLACE INTO task_trigger_marks (user_id, key, at) VALUES (?, ?, ?)",
                         (user.id, key, now))
            conn.commit()
    except Exception as e:
        logger.warning(f"Trigger mark write failed for {key}: {e}")


def should_skip_refire(user: User, uid: str, trigger_type: str, target: str) -> bool:
    """True when this firing would be an accidental repeat, not a genuine retrigger.

    Toggle triggers (arrive/leave, car enter/leave) refire only after the
    opposite transition was observed AND the return gap exceeds the flap window:
    - same event twice in a row (double-posted webhook) -> skip
    - leave + return inside the flap window (GPS jitter, never really left) -> skip
    - genuine leave + return, even minutes later -> fire
    A wake trigger keeps the plain cooldown window; a time is told apart by itself (:func:`_rang_already`).
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    last_fire = _mark_get(user, _fire_key(trigger_type, uid))
    if last_fire is None:
        return False
    opp = _OPPOSITE_TRIGGER.get(trigger_type)
    if opp is None:
        age_min = (now - last_fire).total_seconds() / 60
        return age_min < _trigger_cooldown_minutes()
    last_opp = _mark_get(user, _event_key(opp, target))
    if last_opp is None or last_opp <= last_fire:
        return True
    gap_min = (now - last_opp).total_seconds() / 60
    return gap_min < _flap_minutes()


def _rang_already(user: User, item: Dict[str, Any]) -> bool:
    """Whether the task's time already rang: it is not after its last ring by time (an old copy of the task, sent
    back by a client, brings a fired time again). A later one, a snooze of any length, is the user's own choice."""
    last, due = _mark_get(user, _fire_key("time", str(item["id"]))), _due_time(item)
    return last is not None and due is not None and due <= last


def record_transition(user: User, trigger_type: str, action: str = "", target: str = "") -> None:
    """Record a zone / car transition of ``user`` (even with no matching task)
    so the refire logic can tell a genuine leave + return from GPS flapping."""
    _mark_set_now(user, _event_key(trigger_type, target))
    # The refire check looks up the opposite transition by its full type
    # (location_leave, car_enter…): record that key too, or a toggle
    # reminder (arrive / car) could only ever fire once per task.
    if trigger_type in ("location", "car", "train") and action:
        _mark_set_now(user, _event_key(f"{trigger_type}_{action}", target))


def last_fired(user: Optional[User]) -> Dict[str, Tuple[datetime.datetime, str]]:
    """task id → (when its reminder last fired for ``user``, trigger type)."""
    out: Dict[str, Tuple[datetime.datetime, str]] = {}
    if user is None:
        return out
    with connection() as conn:
        rows = conn.execute("SELECT key, at FROM task_trigger_marks WHERE user_id = ? AND key LIKE 'last_trigger_v2_%'",
                            (user.id,)).fetchall()
    for r in rows:
        rest = r["key"][len("last_trigger_v2_"):]
        ttype = next((t for t in TRIGGER_TYPES if rest.startswith(t + "_")), None)
        at = _parse_mark(r["at"])
        if not ttype or not at:
            continue
        uid = rest[len(ttype) + 1:]
        if uid not in out or out[uid][0] < at:
            out[uid] = (at, ttype)
    return out


def last_transition(prefix: str, user: Optional[User] = None) -> Optional[datetime.datetime]:
    """When the latest ``prefix`` transition (``location``, ``car``) arrived,
    for ``user`` or for anyone (None)."""
    # scoped: user_id is added below when a user is given; None asks about every user (self-checks)
    sql = "SELECT MAX(at) AS at FROM task_trigger_marks WHERE key LIKE ?"
    args: List[Any] = [f"last_event_v2_{prefix}%"]
    if user is not None:
        sql += " AND user_id = ?"
        args.append(user.id)
    with connection() as conn:
        row = conn.execute(sql, args).fetchone()
    return _parse_mark(row["at"]) if row and row["at"] else None


# --- Times -----------------------------------------------------------------------------

def parse_trigger_time(time_str: str) -> Optional[datetime.datetime]:
    """Parse trigger time format string (localized to system/HA timezone if naive)."""
    time_str = time_str.strip()
    tz = clock.get_timezone()
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M%z",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S%z",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M%z",
        "%Y-%m-%d %H:%M",
        "%H:%M:%S",
        "%H:%M",
    ):
        try:
            dt = datetime.datetime.strptime(time_str, fmt)
            if fmt in ("%H:%M:%S", "%H:%M"):
                today = clock.now()
                dt = dt.replace(year=today.year, month=today.month, day=today.day)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=tz)
            return dt
        except ValueError:
            continue

    try:
        dt = datetime.datetime.fromisoformat(time_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt
    except ValueError:
        pass

    return None


# --- Firing ------------------------------------------------------------------------------

def _rings(user: User, item: Dict[str, Any], trigger_type: str, target: str,
           fired: Dict[str, Tuple[datetime.datetime, str]]) -> bool:
    """Whether ``item``'s reminder rings now: not an accidental repeat (a transition seen twice, GPS zone
    flapping; a genuine leave + come back rings; a time that rang already), and for a place / car trigger not
    within the ring floor of the task's last ring (``fired``: :func:`last_fired`)."""
    uid, title = str(item["id"]), item.get("title") or "Untitled Task"
    if trigger_type == "time":
        if not _rang_already(user, item):
            return True
        logger.info(f"Skipping reminder for '{title}': that time already rang.")
        _strip_time_trigger(item)  # else the 30 s check would skip it again forever
        return False
    if should_skip_refire(user, uid, trigger_type, target):
        logger.info(f"Skipping reminder for '{title}' ({trigger_type}): accidental refire, no genuine retrigger.")
        return False
    last = fired.get(uid)
    if trigger_type in _OPPOSITE_TRIGGER and last is not None:
        age_min = (datetime.datetime.now(datetime.timezone.utc) - last[0]).total_seconds() / 60
        if age_min < _min_gap_minutes():
            logger.info(f"Skipping reminder for '{title}' ({trigger_type}): it rang {age_min:.0f} min ago.")
            return False
    return True


def reminder_text(titles: List[str], trigger_type: str) -> str:
    """The Telegram text (legacy Markdown) of the reminders that ring together on one ``trigger_type``."""
    emoji, heading = _TRIGGER_STYLE.get(trigger_type, ("🔔", "Reminder"))
    if len(titles) == 1:
        return f"{emoji} *{heading}*\n\nRemember to: *{escape_markdown(titles[0])}*"
    lines = "\n".join(f"• *{escape_markdown(t)}*" for t in titles)
    return f"{emoji} *{heading}s*\n\nRemember to:\n{lines}"


async def send_reminders(user: User, items: List[Dict[str, Any]], trigger_type: str, target: str = "") -> int:
    """Ring the reminders of ``items`` (tasks whose ``trigger_type`` trigger matched) for ``user``, their
    creator: those that ring now (:func:`_rings`) go out as one message (``core.notify.send``: the text to
    Telegram, one ``reminder`` event to the phone), then each gets its fire mark and loses its time trigger.
    A task that cannot be checked is left out and logged. Returns how many rang."""
    fired = last_fired(user)
    ringing: List[Dict[str, Any]] = []
    for item in items:
        try:
            if _rings(user, item, trigger_type, target, fired):
                ringing.append(item)
        except Exception as e:
            logger.error(f"Reminder '{item.get('title')}' ({trigger_type}) failed: {e}", exc_info=True)
    if not ringing:
        return 0
    data = notify.reminder_data([{"task_id": str(i["id"]), "task_title": i.get("title") or "Untitled Task",
                                  "priority": (i.get("priority") or "medium").lower(),
                                  "trigger_type": trigger_type,
                                  "added_by_app": authorship.app_name(i.get("written_by_app"))} for i in ringing])
    # A reminder a connected app wrote says so, quietly (core/authorship.py).
    titles = [r["task_title"] + (f" (added by {r['added_by_app']})" if r.get("added_by_app") else "")
              for r in data["reminders"]]
    logger.info(f"Sending {len(titles)} reminder(s) ({trigger_type}): {', '.join(titles)}")
    # The phone's push channel counts a queued event as sent (a phone that missed the ping fetches it on
    # its next sync).
    sent = await notify.send(user, notify.Message(reminder_text(titles, trigger_type), parse_mode="Markdown",
                                                  kind="reminder", data=data, about="tasks.reminder", label="Your reminders",
                                                  lane="need", card=f"task:{data['task_id']}"))
    if not any(sent.values()):
        logger.warning(f"Reminder(s) {', '.join(titles)} not delivered now (queued for the phone's next sync, "
                       f"or no phone / chat)")
    for item in ringing:
        _mark_set_now(user, _fire_key(trigger_type, str(item["id"])))
        if trigger_type == "time":
            _strip_time_trigger(item)
    return len(ringing)


def _strip_time_trigger(item: Dict[str, Any]) -> None:
    """Remove the time of ``item`` (as it was read) from its task once it fired or was skipped, so the 30 s check
    stops seeing it; another time set since (a snooze while the reminder was being sent) stays."""
    uid, fired = str(item["id"]), (_triggers_of(item) or {}).get("time")
    logger.info(f"Removing time trigger from task '{item.get('title')}' (UID: {uid}) in local DB...")
    try:
        with connection() as conn:
            # scoped: the trigger engine's task, firing for its creator
            row = conn.execute("SELECT triggers FROM tasks WHERE id = ?", (uid,)).fetchone()
            trig = json.loads(row["triggers"] or '{}') if row else {}
            if trig.get("time") == fired:
                trig.pop("time", None)
                # scoped: the trigger engine's task, firing for its creator
                conn.execute("UPDATE tasks SET triggers = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                             (json.dumps(trig), uid))
                conn.commit()
    except Exception as e:
        logger.error(f"Failed to clear time trigger in local DB: {e}")


def _open_tasks_of(user: User) -> List[Dict[str, Any]]:
    """Open tasks ``user`` created and can still see (theirs to be reminded of)."""
    where, args = service.visible_sql(user, "")
    with connection() as conn:
        return [dict(r) for r in conn.execute(
            f"SELECT * FROM tasks WHERE status = 'needs_action' AND created_by = ? AND {where}",
            (user.id, *args)).fetchall()]


def _triggers_of(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        trig = json.loads(item.get("triggers") or "{}")
    except Exception:
        return None
    return trig if isinstance(trig, dict) else None


def _due_time(item: Dict[str, Any]) -> Optional[datetime.datetime]:
    """When ``item``'s time trigger is due (None: it has none, or one nobody can read)."""
    time_str = (_triggers_of(item) or {}).get("time")
    if not time_str:
        return None
    due = parse_trigger_time(str(time_str))
    if due is None:
        logger.warning(f"Could not parse trigger time '{time_str}' for task: '{item.get('title')}'")
    return due


def zone_renamed(user: User, old: str, new: str) -> int:
    """``user`` renamed a zone: the tasks they created that wait there, and what was seen there (the refire marks),
    take the new name. Returns how many tasks."""
    was, now = old.strip().lower(), new.strip().lower()
    n = 0
    with connection() as conn:
        # scoped: the user's own zone, so only the tasks they created
        for row in conn.execute("SELECT id, triggers FROM tasks WHERE created_by = ? AND triggers LIKE '%location%'",
                                (user.id,)).fetchall():
            trig = _triggers_of(dict(row)) or {}
            loc = trig.get("location")
            if isinstance(loc, dict) and str(loc.get("location") or "").strip().lower() == was:
                loc["location"] = new
                # scoped: the user's own zone, so only the tasks they created
                conn.execute("UPDATE tasks SET triggers = ? WHERE id = ? AND created_by = ?",
                             (json.dumps(trig), row["id"], user.id))
                n += 1
        for kind in ("location", "location_arrive", "location_leave") if was != now else ():
            conn.execute("UPDATE OR REPLACE task_trigger_marks SET key = ? WHERE user_id = ? AND key = ?",
                         (_event_key(kind, now), user.id, _event_key(kind, was)))
        conn.commit()
    return n


def _matches(trig: Dict[str, Any], trigger_type: str, action: str, target: str) -> bool:
    """Whether a task's triggers ``trig`` hold the one that just happened."""
    if trigger_type == "wake":
        return bool(trig.get("wake"))
    if trigger_type == "location":
        loc = trig.get("location")
        return bool(isinstance(loc, dict) and str(loc.get("location") or "").strip().lower() == target
                    and str(loc.get("event") or "").strip().lower() == action)
    if trigger_type in ("car", "train"):
        return bool(trig.get(trigger_type)) and str(trig[trigger_type]).strip().lower() == action
    return False


async def _send_logged(user: User, items: List[Dict[str, Any]], trigger_type: str, target: str) -> None:
    try:
        await send_reminders(user, items, trigger_type, target)
    except Exception as e:
        logger.error(f"Reminders ({trigger_type}) for user {user.id} failed: {e}", exc_info=True)


async def fire(user: User, trigger_type: str, *, action: str = "", target: str = "") -> int:
    """Fire ``user``'s triggers of ``trigger_type``: ``location`` (``action``
    ``arrive`` / ``leave`` at zone ``target``), ``car`` / ``train`` (``action`` ``enter`` /
    ``leave``) or ``wake``. A location / car transition is recorded for the
    refire logic first, whether or not a task matches. The matching tasks ring
    as one reminder (:func:`send_reminders`), sent in the background for
    location / car, awaited for wake. Returns how many tasks matched."""
    target = (target or "").strip().lower()
    action = (action or "").strip().lower()
    if trigger_type in ("location", "car", "train"):
        record_transition(user, trigger_type, action, target)
    matched = [item for item in _open_tasks_of(user)
               if _matches(_triggers_of(item) or {}, trigger_type, action, target)]
    if not matched:
        return 0
    if trigger_type == "wake":
        logger.info(f"{user.name} is up: firing {len(matched)} wake reminder(s)")
        await _send_logged(user, matched, "wake", "")
    else:
        task = asyncio.create_task(_send_logged(user, matched, f"{trigger_type}_{action}", target))
        _background.add(task)
        task.add_done_callback(_background.discard)
    return len(matched)


async def check_time_triggers(user: User) -> int:
    """Ring ``user``'s time triggers that are due, as one reminder. Returns how many rang."""
    now = clock.now()
    due: List[Dict[str, Any]] = []
    for item in _open_tasks_of(user):
        trigger_dt = _due_time(item)
        if trigger_dt is not None and now >= trigger_dt:
            logger.info(f"Time reminder due for task '{item.get('title')}' (due: {trigger_dt}, now: {now})")
            due.append(item)
    return await send_reminders(user, due, "time") if due else 0
