"""What Dana reads of the reminders when she goes over everything (docs/looks.md): every open one that matters, the ones
with a date first, and what was added, done or came close since the last look. Nothing with a date is left out for
being unanswered, quiet or old: a deadline nobody looked at is what a look is for."""

import datetime
from typing import Any, Dict, List, Optional, Tuple

from core import authorship, cards
from core.addons import News, NewsContext
from core.addons.helpers import age_days, at_most, on_day, parse_time
from core.db import connection
from core.users import User
from addons.tasks import service
from addons.tasks.addon import addon
from addons.tasks.tools import _trigger_words

AHEAD = 14                  # days: a date within these is said before what has none
OPEN_MOST = 40
CLOSE = (3, 0, -1)          # days left at which a deadline is news again: three days before, that day, the day after
NOTE_CHARS = 140


@addon.news(rank=10)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    where, args = service.visible_sql(user)
    with connection() as conn:
        # scoped: visible_sql is the tasks this user may see
        rows = [dict(r) for r in conn.execute(
            f"SELECT t.*, tg.name AS list_name FROM tasks t LEFT JOIN task_groups tg ON tg.id = t.group_id "
            f"WHERE {where} AND (t.status != 'completed' OR t.updated_at >= ?)",
            (*args, ctx.since.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))]
    opened = [t for t in rows if t["status"] != "completed"]
    due = {t["id"]: _due(t, ctx.now) for t in opened}
    opened.sort(key=lambda t: _order(t, due[t["id"]], ctx.now))
    new = []
    for t in opened:
        made = parse_time(t["created_at"])
        day = due[t["id"]]
        if made is not None and made >= ctx.since:
            new.append(f"Added: {_short(t, day, ctx.now)}")
        elif day is not None and _came_close(day, ctx):
            new.append(f"The deadline is close: {_short(t, day, ctx.now)}")
    new += [f"Done: “{cards.clip(t['title'], 120)}” [item {t['id']}]" for t in rows if t["status"] == "completed"]
    return News(new, at_most([_line(t, due[t["id"]], ctx.now) for t in opened], OPEN_MOST, "list_tasks"))


def _due(t: Dict[str, Any], now: datetime.datetime) -> Optional[datetime.date]:
    at = service._local_time(t["due_date"], now.tzinfo)
    return at.date() if at is not None else None


def _came_close(day: datetime.date, ctx: NewsContext) -> bool:
    left, before = (day - ctx.now.date()).days, (day - ctx.since.date()).days
    return any(left <= mark < before for mark in CLOSE)


def _order(t: Dict[str, Any], day: Optional[datetime.date], now: datetime.datetime) -> Tuple[Any, ...]:
    """A date within two weeks (or passed) first, soonest first; then those without, most put off and oldest first; then later dates."""
    if day is not None and (day - now.date()).days <= AHEAD:
        return 0, day.toordinal(), t["priority"] != "high"
    if day is None:
        return 1, -int(t["snooze_count"] or 0), str(t["created_at"] or "")
    return 2, day.toordinal()


def _date(t: Dict[str, Any], day: datetime.date, now: datetime.datetime) -> str:
    late = (now.date() - day).days
    if late > 0:
        return f"OVERDUE by {late} day{'s' if late > 1 else ''} (it was due {day:%a} {day.day} {day:%b})"
    at = service._local_time(t["due_date"], now.tzinfo) if len(str(t["due_date"])) > 10 else None
    return f"due {on_day(day, now.date())}" + (f" at {at:%H:%M}" if at else "")


def _short(t: Dict[str, Any], day: Optional[datetime.date], now: datetime.datetime) -> str:
    """What is new of it; its own line, among the open ones, says the rest."""
    return f"“{cards.clip(t['title'], 160)}”" + (f", {_date(t, day, now)}" if day is not None else "") + authorship.by_app(t, service.TEXT_COLUMNS) + f" [item {t['id']}]"


def _line(t: Dict[str, Any], day: Optional[datetime.date], now: datetime.datetime) -> str:
    bits: List[str] = []
    if day is not None:
        bits.append(_date(t, day, now))
    if t["priority"] == "high":
        bits.append("important")
    if t["snooze_count"]:
        bits.append(f"put off {t['snooze_count']} time{'s' if t['snooze_count'] > 1 else ''}")
    age = age_days(t["created_at"], now)
    if age:
        bits.append(f"{age} day{'s' if age > 1 else ''} old")
    bits += _triggers(t, now)
    if t["list_name"]:
        bits.append(f"list {t['list_name']}")
    note = cards.clip(t["description"], NOTE_CHARS)
    return f"“{cards.clip(t['title'], 160)}”: " + ", ".join(bits or ["no date"]) + authorship.by_app(t, service.TEXT_COLUMNS) + (f". Note: {note}" if note else "") + f" [item {t['id']}]"


def _triggers(t: Dict[str, Any], now: datetime.datetime) -> List[str]:
    at = service._local_time((cards.loads(t["triggers"], {}) or {}).get("time"), now.tzinfo)
    return [w + (" (that time passed)" if at is not None and at <= now and w.startswith("remind ") else "")
            for w in _trigger_words(t["triggers"])]
