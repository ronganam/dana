"""Reminders without a time: the next natural moment from the user's habits
(addons/tasks/moments.py; docs/tasks-and-triggers.md, "No time given").
Run: bin/test test_task_moments

Robin and Bob have tasks; Carl has none. Checked, per user:
at a place that is not Home → when they leave it; just left one → when they
get home; their location reported but where unknown, place reminders their
habit → when they get home; daytime → this evening at their usual arrival home
(19:00 without one); late → when they wake up (wake reported), else tomorrow
half an hour after their usual wake-up; one user's transitions never move
another's moment. add_task with no time stores that moment's trigger and
names it in the result; remind=false and a due date leave it without one.
Carl has no
add_task. Only the model (titles, groups) is faked.
"""

import asyncio
import datetime
import json
import os
from typing import Any, List, Tuple
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("task_moments_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import clock, zones  # noqa: E402
from core.addons import registry, store  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.tasks import groups, moments, service, titles  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


async def _plain(title: str) -> str:
    return title.strip()


async def _group(user, group, title) -> str:
    return groups.default_group_id(user)


titles.sanitize_task_title = _plain
titles.resolve_task_group = _group

ROBIN = users.first_admin()
BOB = users.create("Bob Builder")
CARL = users.create("Carl")  # no tasks
TZ = clock.get_timezone()
TODAY = clock.now().date()


def at(hour: int, minute: int = 0, days: int = 0) -> datetime.datetime:
    return datetime.datetime.combine(TODAY + datetime.timedelta(days=days), datetime.time(hour, minute), tzinfo=TZ)


def mark(user, key: str, when: datetime.datetime) -> None:
    with get_db_connection() as conn:
        conn.execute("INSERT OR REPLACE INTO task_trigger_marks (user_id, key, at) VALUES (?, ?, ?)",
                     (user.id, key, when.astimezone(datetime.timezone.utc).isoformat()))
        conn.commit()


def clear_marks(user) -> None:
    with get_db_connection() as conn:
        conn.execute("DELETE FROM task_trigger_marks WHERE user_id = ?", (user.id,))
        conn.commit()


SIGNALS = {"location": True, "wake": True}


def usable(user, signal: str) -> bool:
    return SIGNALS.get(signal, False)


def test_moments() -> None:
    now = at(11)
    mark(ROBIN, "last_event_v2_location_arrive_work", at(9))
    m = moments.next_moment(ROBIN, now)
    check("at a place that is not Home → when they leave it", m.words == "when you leave Work"
          and m.triggers == {"location": {"location": "work", "event": "leave"}}, m)
    check("another user's transitions never move theirs", moments.next_moment(BOB, now).kind != "leave_place",
          moments.next_moment(BOB, now))
    mark(ROBIN, "last_event_v2_location_leave_work", at(10, 30))
    m = moments.next_moment(ROBIN, now)
    check("just left a place → when they get home", m.words == "when you get home"
          and m.triggers == {"location": {"location": "home", "event": "arrive"}}, m)
    mark(ROBIN, "last_event_v2_location_arrive_home", at(10, 50))
    m = moments.next_moment(ROBIN, now)
    check("at home in the day → this evening at their usual arrival (19:00 without one)",
          m.words == "this evening at 19:00" and m.triggers == {"time": f"{TODAY.isoformat()} 19:00"}, m)
    clear_marks(ROBIN)
    mark(ROBIN, "last_event_v2_location_arrive_home", at(18, 23, days=-1))
    SIGNALS["location"] = False
    m = moments.next_moment(ROBIN, now)
    check("their usual arrival home sets the evening (rounded to 5 minutes)", m.words == "this evening at 18:20", m)
    m = moments.next_moment(ROBIN, at(20))
    check("late, waking reported → when they wake up", m.words == "when you wake up" and m.triggers == {"wake": True}, m)
    SIGNALS["wake"] = False
    m = moments.next_moment(ROBIN, at(20))
    check("late, no wake signal → tomorrow 09:00 without a usual wake-up",
          m.words == "tomorrow at 09:00" and m.triggers["time"].endswith(" 09:00"), m)
    with get_db_connection() as conn:
        for d, t in ((1, "06:40"), (2, "06:55"), (3, "07:10")):
            day = TODAY - datetime.timedelta(days=d)
            conn.execute("INSERT INTO wake_log (user_id, date, at, why) VALUES (?, ?, ?, 'unlock')",
                         (ROBIN.id, day.isoformat(), f"{day.isoformat()}T{t}:00{at(0).strftime('%z')[:3]}:"
                                                      f"{at(0).strftime('%z')[3:]}"))
        conn.commit()
    m = moments.next_moment(ROBIN, at(20))
    check("tomorrow half an hour after their usual wake-up", m.words == "tomorrow at 07:25", m)
    SIGNALS["location"], SIGNALS["wake"] = True, True
    clear_marks(ROBIN)
    for i in range(3):
        service.create_task(ROBIN, title=f"place {i}", triggers=json.dumps({"location": {"location": "home",
                                                                                          "event": "arrive"}}))
    m = moments.next_moment(ROBIN, now)
    check("where they are unknown, place reminders their habit → when they get home", m.kind == "arrive_home", m)
    check("Bob, no place habit, the same hour → this evening", moments.next_moment(BOB, now).kind == "evening",
          moments.next_moment(BOB, now))


def _triggers(task_id: str) -> dict:
    return json.loads(service.get_task(ROBIN, task_id)["triggers"] or "{}")


async def tool(user, name: str, **args) -> Any:
    with users.acting_as(user):
        return await registry.execute(user, name, args)


async def test_add_task() -> None:
    clear_marks(ROBIN)
    mark(ROBIN, "last_event_v2_location_arrive_work", clock.now() - datetime.timedelta(minutes=5))
    out = await tool(ROBIN, "add_task", title="Call the plumber")
    task_id = out.split("ID: ")[1].split(")")[0]
    check("add_task with no time stores the moment and names it",
          _triggers(task_id) == {"location": {"location": "work", "event": "leave"}}
          and "No time was given, so the reminder is when you leave Work" in out, out)
    out = await tool(ROBIN, "add_task", title="Someday: learn the guitar", remind=False)
    check("remind=false → a plain to-do", _triggers(out.split("ID: ")[1].split(")")[0]) == {}
          and "No time" not in out, out)
    out = await tool(ROBIN, "add_task", title="Pay the fee", due_date=(TODAY + datetime.timedelta(days=3)).isoformat())
    check("a due date given → no moment added", _triggers(out.split("ID: ")[1].split(")")[0]) == {}, out)
    out = await tool(ROBIN, "add_task", title="Water plants", time_trigger=f"{(TODAY + datetime.timedelta(days=1))} 08:00")
    check("a time given → that time only", _triggers(out.split("ID: ")[1].split(")")[0]).keys() == {"time"}, out)
    check("carl: no add_task", not registry.has_tool(CARL, "add_task"))


async def main() -> None:
    for user in (ROBIN, BOB):
        for name in ("tasks",):
            if not store.is_connected(user, name):
                store.connect(user, name)
        zones.create(user, "Home", 32.1, 34.8, is_home=True)
        zones.create(user, "Work", 32.0, 34.7)
    with patch.object(moments.signals, "usable", usable):
        test_moments()
        SIGNALS["location"], SIGNALS["wake"] = True, True
        await test_add_task()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
