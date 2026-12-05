"""The moment a task suggestion proposes: every task suggestion carries one
(docs/calls.md, "Suggestions").

Measured on real decisions: suggestions with a moment (a time, a place, the
car, waking up) were accepted, those without were dismissed. When the model
gave the item no trigger, :func:`propose` picks one: on the due day at the
hour the user usually picks (or in the next hour when that has passed today),
else the kind of moment the user picks most (:func:`habits`: the triggers of
their tasks and accepted suggestions of the last 90 days) among those that
mean something for them (waking needs the wake flow, home a Home zone),
else tomorrow at that hour. The payload's ``moment`` says where it came from
(``due`` | ``habit``); a trigger from the item has none.
"""
from __future__ import annotations

import collections
import datetime
import json
import statistics
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Tuple

from core import clock, wake, zones
from core.db import get_db_connection
from core.users import User
from addons.tasks import service as tasks_service

DEFAULT_HOUR = 9
LATEST_HOUR = 21
HABIT_DAYS = 90


@dataclass
class Habits:
    """How ``user`` sets reminders: how often each kind of moment, and the usual hour."""
    kinds: Dict[str, int] = field(default_factory=dict)
    hour: int = DEFAULT_HOUR


def _kinds(triggers: Mapping[str, Any]) -> list:
    out = []
    if triggers.get("time"):
        out.append("time")
    loc = triggers.get("location")
    if isinstance(loc, dict) and loc.get("location"):
        out.append("location")
    if triggers.get("car"):
        out.append("car")
    if triggers.get("wake"):
        out.append("wake")
    return out


def habits(user: Optional[User], now: Optional[datetime.datetime] = None) -> Habits:
    """``user``'s reminder habits from their tasks and accepted suggestions of the last 90 days."""
    if user is None:
        return Habits()
    now = now or clock.now()
    since = (now - datetime.timedelta(days=HABIT_DAYS)).strftime("%Y-%m-%d")
    raw = []
    with get_db_connection() as conn:
        raw += [r["payload"] for r in conn.execute(
            "SELECT payload FROM call_suggestions WHERE user_id = ? AND status = 'accepted' AND kind = 'task' "
            "AND COALESCE(resolved_at, created_at) >= ?", (user.id, since)).fetchall()]
        try:
            where, args = tasks_service.visible_sql(user, "")
            raw += [json.dumps({"triggers": json.loads(r["triggers"] or "{}")}) for r in conn.execute(
                f"SELECT triggers FROM tasks WHERE created_at >= ? AND {where}", (since, *args)).fetchall()]
        except Exception:
            pass
    kinds: collections.Counter = collections.Counter()
    hours = []
    for p in raw:
        try:
            trig = (json.loads(p or "{}") or {}).get("triggers") or {}
        except (TypeError, ValueError):
            continue
        if not isinstance(trig, dict):
            continue
        kinds.update(_kinds(trig))
        try:
            hours.append(datetime.datetime.strptime(str(trig.get("time"))[:16], "%Y-%m-%d %H:%M").hour)
        except (TypeError, ValueError):
            pass
    hour = int(statistics.median(hours)) if hours else DEFAULT_HOUR
    return Habits(kinds=dict(kinds), hour=min(max(hour, 6), LATEST_HOUR))


def _at(day: datetime.date, hour: int) -> datetime.datetime:
    return datetime.datetime(day.year, day.month, day.day, hour, 0, tzinfo=clock.get_timezone())


def _time(dt: datetime.datetime) -> Dict[str, Any]:
    return {"time": dt.strftime("%Y-%m-%d %H:%M")}


def propose(user: Optional[User], item: Mapping[str, Any], habit: Habits,
            now: Optional[datetime.datetime] = None) -> Tuple[Dict[str, Any], str]:
    """The trigger to propose for an action item without one, and why (``due`` | ``habit``)."""
    now = now or clock.now()
    due = None
    try:
        due = datetime.date.fromisoformat(str(item.get("due_date") or "")[:10]) if item.get("due_date") else None
    except ValueError:
        due = None
    if due is not None and due >= now.date():
        at = _at(due, habit.hour)
        if at > now:
            return _time(at), "due"
        nxt = (now + datetime.timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        if nxt.date() == now.date() and nxt.hour <= LATEST_HOUR:
            return _time(nxt), "due"
    available = {"time"}
    if user is not None and wake.available(user):
        available.add("wake")
    home = zones.home(user) if user is not None else None
    if home is not None:
        available.add("location")
    if habit.kinds.get("car"):
        available.add("car")
    ranked = sorted(((n, k) for k, n in habit.kinds.items() if k in available), reverse=True)
    kind = ranked[0][1] if ranked and ranked[0][0] > habit.kinds.get("time", 0) else "time"
    if kind == "wake":
        return {"wake": True}, "habit"
    if kind == "location" and home is not None:
        return {"location": {"location": home.name.lower(), "event": "arrive"}}, "habit"
    if kind == "car":
        return {"car": "enter"}, "habit"
    return _time(_at(now.date() + datetime.timedelta(days=1), habit.hour)), "habit"
