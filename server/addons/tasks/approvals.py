"""The words of the Approve card of the tasks tools that can ask first
(``@addon.tool(describe=...)``: ``f(user, args)``; core/approval_text.py shows them)."""

import datetime
from typing import Any, Dict, Optional

from core import clock
from core.addons import Approval, helpers
from core.addons.hooks import clean, quoted
from core.users import User
from addons.tasks import service


def _quote(text: Any, limit: int = 80) -> str:
    return quoted(text, limit)


def _title(user: Optional[User], item: Any) -> str:
    """The task an ``item`` argument names, as the tool will find it: its title
    when it is the id (or the title) of one task ``user`` can see, else the
    argument itself when it is words ("" for an unseen id)."""
    raw = clean(item, 200)
    m = service.TASK_ID.search(raw)
    if m:
        task = service.get_task(user, m.group(0))
        return (task.get("title") or "") if task else ""
    if user is not None and raw:
        try:
            task, _ = service.find_task(user, raw)
            if task:
                return task.get("title") or raw
        except Exception:
            pass
    return raw


def _when(value: Any) -> str:
    """ISO time → 'tomorrow 19:00' (the Now screen's wording); the raw value when unparsable."""
    raw = clean(value, 40)
    if not raw:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        return raw
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=clock.get_timezone())
    return helpers.when_phrase(dt)


def _day(value: Any) -> str:
    return helpers.fmt_date(clean(value, 40)) if value else ""


def _removed(a: Dict[str, Any], key: str) -> str:
    """"removed" for an argument given empty, which clears what was there."""
    return "removed" if a.get(key) == "" else ""


def delete_task(user: Optional[User], a: Dict[str, Any]) -> Approval:
    name = _title(user, a.get("item"))
    title = f"Delete the reminder {_quote(name)}" if name else "Delete a reminder"
    return Approval(title, "Delete reminder", "❌", title + "?", yes="Delete", no="Keep it")


def remove_task_group(user: Optional[User], a: Dict[str, Any]) -> Approval:
    title = f"Remove the list {_quote(a.get('name'))}" if clean(a.get("name")) else "Remove a list"
    return Approval(title, "Remove list", "❌", title + "?", facts=[("Its reminders", "move to General")],
                    yes="Remove", no="Keep it")


def add_task(user: Optional[User], a: Dict[str, Any]) -> Approval:
    loc = a.get("location")
    title = f"Add the reminder {_quote(a.get('title') or 'Untitled')}"
    return Approval(title, "New reminder", "📋", title + "?", yes="Add", no="Don't add", body_label="Note", body=a.get("description"),
                    facts=[("Due", _day(a.get("due_date"))), ("Remind", _when(a.get("time_trigger"))),
                           ("Place", f"{loc} ({a.get('location_event') or 'arrive'})" if loc else ""),
                           ("Car", a.get("car_trigger")), ("Train", a.get("train_trigger")), ("On waking", "yes" if a.get("wake_trigger") else ""),
                           ("Priority", a.get("priority"))])


def update_task(user: Optional[User], a: Dict[str, Any]) -> Approval:
    name = _title(user, a.get("item"))
    title = f"Change the reminder {_quote(name)}" if name else "Change a reminder"
    if name and a.get("status") == "completed" and not any(v is not None for k, v in a.items() if k not in ("item", "status")):
        title = f"Mark {_quote(name)} done"
        return Approval(title, "Reminder done", "✅", title + "?", yes="Mark done", no="Leave it")
    return Approval(title, "Change reminder", "🔄", title + "?", yes="Change", no="Leave it", body_label="Note", body=a.get("description"),
                    facts=[("New title", a.get("summary") or a.get("title")),
                           ("Status", {"completed": "done", "needs_action": "open again"}.get(str(a.get("status")), a.get("status"))),
                           ("Note", _removed(a, "description")), ("Remind", _removed(a, "time_trigger") or _when(a.get("time_trigger"))),
                           ("Due", _removed(a, "due_date") or _day(a.get("due_date"))),
                           ("Place", _removed(a, "location") or " ".join(x for x in (a.get("location"), f"({a['location_event']})" if a.get("location_event") else "") if x)),
                           ("Car", _removed(a, "car_trigger") or a.get("car_trigger")), ("Train", _removed(a, "train_trigger") or a.get("train_trigger")),
                           ("On waking", None if a.get("wake_trigger") is None else "yes" if a["wake_trigger"] else "no"),
                           ("Priority", a.get("priority")), ("List", "General" if a.get("group") == "" else a.get("group"))])
