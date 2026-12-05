"""The day ends when the user sleeps (core/clock.py ``late_night`` / ``tomorrow`` / ``describe_now``,
core/wake_window.py ``still_up``), with fixed clocks.

After midnight and before the user's wake window starts, with no wake confirmed today and no sleep
of three hours ending today, it is still last evening's night: the prompt says so and "tomorrow"
is today's date; a confirmed wake, a real sleep, the window's start or another user's signals each
end (or do not end) it as they should. The tasks addon resolves "tomorrow at 11" the same way.

Run: bin/test test_late_night
"""

import datetime
import zoneinfo

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("late_night_test")

from core import clock, db, users, wake_window  # noqa: E402

db.migrate()
users.bootstrap()

from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core.agent import system_prompt  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.tasks import tools as task_tools  # noqa: E402

failures = 0


def check(name: str, cond: object, detail: object = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


TZ = zoneinfo.ZoneInfo("Asia/Jerusalem")
clock._timezone = TZ
CLOCK = {"t": datetime.datetime(2026, 12, 5, 2, 8, tzinfo=TZ)}  # Saturday 02:08
clock.now = lambda: CLOCK["t"]

ROBIN = users.first_admin()
GAL = users.create("Gal Cohen")


def at(day: int, hour: int, minute: int = 0) -> datetime.datetime:
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def woke(user: users.User, day: str, hhmm: str) -> None:
    with get_db_connection() as conn:
        conn.execute("INSERT INTO wake_log (user_id, date, at, why) VALUES (?, ?, ?, 'test')",
                     (user.id, day, f"{day}T{hhmm}:00+02:00"))
        conn.commit()


def slept(user: users.User, start: str, end_local: datetime.datetime) -> None:
    with get_db_connection() as conn:
        conn.execute("INSERT INTO signal_sources (user_id, signal, source, last_at, detail) VALUES (?, 'sleep', 'phone', ?, ?) "
                     "ON CONFLICT(user_id, signal, source) DO UPDATE SET last_at = excluded.last_at, detail = excluded.detail",
                     (user.id, end_local.astimezone(datetime.timezone.utc).isoformat(timespec="seconds"),
                      f"{start}–{end_local:%H:%M}"))
        conn.commit()


def test_late_night() -> None:
    night = clock.late_night(ROBIN)
    check("02:08 without sleep: late night of Friday, tomorrow is Saturday",
          night == clock.Night(datetime.date(2026, 12, 4), datetime.date(2026, 12, 5)), night)
    check("tomorrow() is today's date then", clock.tomorrow(ROBIN) == datetime.date(2026, 12, 5))
    text = clock.describe_now(ROBIN)
    check("the prompt's time line says late night of Friday, tonight, and tomorrow = Saturday",
          text.startswith("Saturday, December 05, 2026, 02:08:00 AM (Asia/Jerusalem, UTC+02:00)")
          and "late night of Friday, December 4" in text and "\"tonight\" still means this night" in text
          and "\"tomorrow\" means Saturday, December 5" in text, text)
    check("the system prompt the agent sends carries it", "late night of Friday, December 4" in system_prompt(ROBIN, "x"))
    check("no user: the plain time, the calendar's tomorrow",
          "late night" not in clock.describe_now() and clock.tomorrow(None) == datetime.date(2026, 12, 6))

    CLOCK["t"] = at(5, 23, 30)
    check("23:30: an ordinary evening (tomorrow is the next date)",
          clock.late_night(ROBIN) is None and clock.tomorrow(ROBIN) == datetime.date(2026, 12, 6)
          and "late night" not in clock.describe_now(ROBIN))
    CLOCK["t"] = at(5, 5, 0)
    check("05:00, the default window's start: the day has begun", clock.late_night(ROBIN) is None)
    CLOCK["t"] = at(5, 4, 59)
    check("04:59: still the night", clock.late_night(ROBIN) is not None)


def test_signals_end_the_night() -> None:
    CLOCK["t"] = at(5, 4, 30)
    slept(ROBIN, "02:45", at(5, 3, 40))
    check("a 55-minute nap ending today does not end the night", clock.late_night(ROBIN) is not None)
    slept(ROBIN, "23:10", at(5, 4, 15))
    check("a five-hour sleep ending today does: tomorrow is the next date",
          clock.late_night(ROBIN) is None and clock.tomorrow(ROBIN) == datetime.date(2026, 12, 6))
    check("another user's sleep is not Gal's: Gal is still up", clock.late_night(GAL) is not None)
    slept(ROBIN, "23:10", at(5, 4, 45))
    check("a sleep that ends later than now does not count yet", clock.late_night(ROBIN) is not None)

    wake_window.set_window(GAL, {"start": "03:30", "end": "09:00"})
    CLOCK["t"] = at(5, 3, 45)
    check("Gal's own window starts at 03:30: 03:45 is the day", clock.late_night(GAL) is None)
    wake_window.set_window(GAL, {"start": "07:00", "end": "11:00"})
    CLOCK["t"] = at(5, 6, 0)
    check("window from 07:00: 06:00 is still the night", clock.late_night(GAL) is not None)
    woke(GAL, "2026-12-05", "05:50")
    check("a wake confirmed today ends it", clock.late_night(GAL) is None)
    woke(GAL, "2026-12-04", "07:10")
    CLOCK["t"] = at(6, 1, 0)
    check("yesterday's wake does not end tonight's night", clock.late_night(GAL) is not None)


def test_tasks_tomorrow() -> None:
    with users.acting_as(ROBIN):
        CLOCK["t"] = at(7, 2, 8)
        late = task_tools._parse_relative_time("tomorrow at 11:00")
        CLOCK["t"] = at(7, 21, 0)
        evening = task_tools._parse_relative_time("tomorrow at 11:00")
    check("tasks: 'tomorrow at 11' at 02:08 before sleeping is the same calendar day",
          late == "2026-12-07 11:00", late)
    check("tasks: at 21:00 it is the next day", evening == "2026-12-08 11:00", evening)


test_late_night()
test_signals_end_the_night()
test_tasks_tomorrow()
print(f"\n{'All passed' if not failures else f'{failures} FAILED'}")
raise SystemExit(1 if failures else 0)
