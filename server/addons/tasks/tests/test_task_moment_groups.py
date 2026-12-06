"""Which group an open reminder is listed under, the same on every client (``moment`` on GET /api/tasks:
late, on_waking, today, places, later, none; addons/tasks/service.py ``moment_of``), and Now's ``day.today``
(reminders due today without a time and all-day events). Per user: Robin and Gal with tasks, Maya without
(403 not_connected, no reminders in her day).
Run: bin/test test_task_moment_groups
"""

import asyncio
import datetime
import json
import os
from typing import Any, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("task_moment_groups_test")
os.environ["API_TOKEN"] = "task-moment-groups-test-env-token"  # a test value: the first admin's token
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import clock, now as now_mod  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.addons import store  # noqa: E402
from addons.tasks import api as tasks_api, service  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


ROBIN = users.first_admin()
GAL = users.create("Gal")
MAYA = users.create("Maya")  # no tasks
store.connect(GAL, "tasks")
if not store.is_connected(ROBIN, "tasks"):
    store.connect(ROBIN, "tasks")
GAL_TOKEN, _ = users.issue_token(GAL.id, "test gal")
MAYA_TOKEN, _ = users.issue_token(MAYA.id, "test maya")
AUTH = {ROBIN.id: {"Authorization": "Bearer task-moment-groups-test-env-token"},
        GAL.id: {"Authorization": f"Bearer {GAL_TOKEN}"}, MAYA.id: {"Authorization": f"Bearer {MAYA_TOKEN}"}}

TZ = clock.get_timezone()
NOON = datetime.datetime.combine(clock.now().date(), datetime.time(12, 0), TZ)


def task(triggers=None, due=None, status="needs_action"):
    return {"status": status, "triggers": json.dumps(triggers or {}), "due_date": due}


def hm(dt: datetime.datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M")


def test_units() -> None:
    today, yesterday, tomorrow = NOON.date().isoformat(), (NOON - datetime.timedelta(days=1)).date().isoformat(), \
        (NOON + datetime.timedelta(days=1)).date().isoformat()
    cases = [
        ("no moment, no date → none", task(), "none"),
        ("no moment, due today → today (all day)", task(due=today), "today"),
        ("no moment, due today with a time of day in the date → today", task(due=f"{today} 00:00:00"), "today"),
        ("no moment, due yesterday → late", task(due=yesterday), "late"),
        ("no moment, due tomorrow → later", task(due=tomorrow), "later"),
        ("a time later today → today", task({"time": hm(NOON + datetime.timedelta(hours=3))}), "today"),
        ("its only time passed → late", task({"time": hm(NOON - datetime.timedelta(hours=1))}), "late"),
        ("a time tomorrow → later", task({"time": hm(NOON + datetime.timedelta(days=1))}), "later"),
        ("waking → on_waking", task({"wake": True}), "on_waking"),
        ("a place → places", task({"location": {"location": "home", "event": "arrive"}}), "places"),
        ("the car → places", task({"car": "enter"}), "places"),
        ("a time later today wins over waking", task({"time": hm(NOON + datetime.timedelta(hours=1)), "wake": True}), "today"),
        ("a passed time with waking → on_waking", task({"time": hm(NOON - datetime.timedelta(hours=1)), "wake": True}), "on_waking"),
        ("a due date never overrides a moment", task({"wake": True}, due=yesterday), "on_waking"),
        ("finished → None", task(due=today, status="completed"), None),
    ]
    for name, t, want in cases:
        got = service.moment_of(t, NOON)
        check(f"moment: {name}", got == want, got)
    check("moment: every value is one of MOMENTS", all(service.moment_of(t, NOON) in (*service.MOMENTS, None)
                                                      for _, t, _ in cases))


async def test_api_and_now() -> None:
    today = clock.now().date().isoformat()
    yesterday = (clock.now() - datetime.timedelta(days=1)).date().isoformat()
    due_today = service.create_task(ROBIN, title="Pay the water bill", due_date=today)
    late = service.create_task(ROBIN, title="Return the library book", due_date=yesterday)
    wake = service.create_task(ROBIN, title="Take the vitamins", triggers=json.dumps({"wake": True}), due_date=today)
    plain = service.create_task(ROBIN, title="Someday: learn the guitar")
    gal_today = service.create_task(GAL, title="Call the plumber", due_date=today)

    app = web.Application()
    setup_auth(app)
    tasks_api.setup(app)
    async with TestClient(TestServer(app)) as client:
        r = await client.get("/api/tasks", headers=AUTH[ROBIN.id])
        body = await r.json()
        by_id = {t["id"]: t for t in body}
        check("GET /api/tasks: every open task carries its moment",
              r.status == 200 and by_id[due_today]["moment"] == "today" and by_id[late]["moment"] == "late"
              and by_id[wake]["moment"] == "on_waking" and by_id[plain]["moment"] == "none"
              and gal_today not in by_id, {k: v.get("moment") for k, v in by_id.items()})
        r = await client.get("/api/tasks", headers=AUTH[GAL.id])
        gal = await r.json()
        check("GET /api/tasks: Gal's own, with her moment", [(t["title"], t["moment"]) for t in gal]
              == [("Call the plumber", "today")], gal)
        r = await client.get("/api/tasks", headers=AUTH[MAYA.id])
        check("GET /api/tasks: Maya without tasks → 403 not_connected", r.status == 403
              and (await r.json()) == {"error": "not_connected", "addon": "tasks"})

    events = [{"id": "ev1", "title": "Gal's birthday", "all_day": True, "start": today},
              {"id": "ev2", "title": "Dentist", "start": (clock.now() + datetime.timedelta(minutes=30)).isoformat()}]
    out: list = []
    now_mod.day_slots(ROBIN, clock.now(), events, None, out)
    check("Now day.today: the all-day event first, then reminders due today without a time (not the waking one)",
          out == [{"title": "Gal's birthday", "kind": "event", "all_day": True, "event_id": "ev1"},
                  {"title": "Pay the water bill", "kind": "reminder", "task_id": due_today}], out)
    screen = await now_mod.build(ROBIN)
    check("GET /api/now: day.today carries the due-today reminder",
          [i.get("task_id") for i in screen["day"]["today"]] == [due_today], screen["day"].get("today"))
    gal_screen, maya_screen = await now_mod.build(GAL), await now_mod.build(MAYA)
    check("GET /api/now: Gal's day.today is hers, Maya's empty",
          [i.get("task_id") for i in gal_screen["day"]["today"]] == [gal_today] and maya_screen["day"]["today"] == [],
          (gal_screen["day"]["today"], maya_screen["day"]["today"]))


async def main() -> None:
    test_units()
    await test_api_and_now()


if __name__ == "__main__":
    asyncio.run(main())
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:\n  " + "\n  ".join(failed))
        raise SystemExit(1)
