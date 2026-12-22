"""Signal history (docs/signals.md, "History"): the kept place, car and sleep transitions, per user.

Robin and Gal have the phone (the source of their transitions); Maya has
nothing kept. Checks: a counted transition is kept (zone name, time, source,
never coordinates) and a lower-ranked or unknown source's is not; a sleep keeps
asleep and awake; old rows are forgotten on the next insert
(``SIGNAL_HISTORY_DAYS``); the facts an event carries (stayed, away, drive
minutes, the usual time on the same kind of day and how far off it the first
arrival is); ``core.signal.location`` / ``core.signal.car`` histories for dry
runs with those facts; stays (``visits``: a missed departure, still there, one
zone without case); the ``where_was_i`` tool (offered only once something is
kept, per day with the totals); every read scoped to the user.

Run: bin/test test_signal_history
"""

import datetime
import os
import sys
from typing import Any, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("signal_history_test")
# A zone where it is around noon now (Etc/GMT-N is UTC+N), so no check runs across a local midnight.
_OFFSET = max(-12, min(14, 12 - datetime.datetime.now(datetime.timezone.utc).hour))
os.environ["TIMEZONE"] = f"Etc/GMT{-_OFFSET:+d}" if _OFFSET else "Etc/GMT"
sys.path.insert(0, str(testenv.SERVER))

import asyncio

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import clock, events, signal_history as H, signals  # noqa: E402
from core.addons import registry, store  # noqa: E402
from core.db import get_db_connection  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


ROBIN = users.create("Robin")
GAL = users.create("Gal")
MAYA = users.create("Maya")
for _u in (ROBIN, GAL):
    store.connect(_u, "phone")

NOW = clock.now()
TODAY = NOW.replace(second=0, microsecond=0)


def local(days_ago: int, hh: int, mm: int) -> datetime.datetime:
    return (TODAY - datetime.timedelta(days=days_ago)).replace(hour=hh, minute=mm)


def wipe() -> None:
    with get_db_connection() as conn:
        conn.execute("DELETE FROM signal_history")
        conn.commit()


def test_kept() -> None:
    wipe()
    emitted: List[Tuple[str, dict]] = []
    real_emit = events.emit
    events.emit = lambda name, user, **data: emitted.append((name, data))  # type: ignore[assignment]
    try:
        ok = signals.deliver(ROBIN, "location", "phone", at=local(0, 8, 0), action="arrive", target="Office")
        signals.deliver(ROBIN, "location", "phone", at=local(0, 10, 15), action="leave", target="Office")
        signals.deliver(ROBIN, "car", "phone", at=local(0, 10, 20), action="enter")
        signals.deliver(ROBIN, "car", "phone", at=local(0, 10, 50), action="leave")
        bad = signals.deliver(ROBIN, "location", "nobody", at=local(0, 11, 0), action="arrive", target="Gym")
        signals.deliver(ROBIN, "sleep", "phone", at=local(0, 6, 30), start=local(1, 23, 10))
    finally:
        events.emit = real_emit  # type: ignore[assignment]
    kept = H.transitions(ROBIN, H.HISTORY_SIGNALS, local(2, 0, 0))
    check("a counted transition is kept; an unknown source's is not", ok and not bad
          and [(t.signal, t.action, t.zone) for t in kept if t.signal != "sleep"]
          == [("location", "arrive", "Office"), ("location", "leave", "Office"), ("car", "enter", ""), ("car", "leave", "")],
          [(t.signal, t.action, t.zone) for t in kept])
    check("a sleep keeps when the user fell asleep and woke",
          [(t.action, t.at) for t in kept if t.signal == "sleep"] == [("asleep", local(1, 23, 10)), ("awake", local(0, 6, 30))],
          [(t.action, t.at) for t in kept if t.signal == "sleep"])
    with get_db_connection() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(signal_history)").fetchall()]
    check("no coordinates are kept", not any(c in cols for c in ("lat", "lon", "latitude", "longitude")), cols)
    leave = next((d for n, d in emitted if n == "core.signal.location" and d.get("action") == "leave"), {})
    car = next((d for n, d in emitted if n == "core.signal.car" and d.get("action") == "leave"), {})
    check("the leave carries how long the user stayed", leave.get("stayed_minutes") == 135, leave)
    check("the car's leave carries how long the drive was", car.get("drive_minutes") == 30, car)
    check("Gal's history is not Robin's", H.transitions(GAL, H.HISTORY_SIGNALS, local(2, 0, 0)) == []
          and not H.known(GAL) and H.known(ROBIN))


def test_forgotten() -> None:
    wipe()
    with get_db_connection() as conn:
        conn.execute("INSERT INTO signal_history (user_id, signal, action, zone, at, source, late) VALUES "
                     "(?, 'location', 'arrive', 'Home', ?, 'phone', 0)",
                     (ROBIN.id, (NOW - datetime.timedelta(days=H.HISTORY_DAYS + 2)).astimezone(datetime.timezone.utc)
                      .isoformat(timespec="seconds")))
        conn.execute("INSERT INTO signal_history (user_id, signal, action, zone, at, source, late) VALUES "
                     "(?, 'location', 'arrive', 'Home', ?, 'phone', 0)",
                     (GAL.id, (NOW - datetime.timedelta(days=H.HISTORY_DAYS + 2)).astimezone(datetime.timezone.utc)
                      .isoformat(timespec="seconds")))
        conn.commit()
    H.remember(ROBIN, "location", "leave", NOW, zone="Home", source="phone")
    with get_db_connection() as conn:
        mine = conn.execute("SELECT COUNT(*) FROM signal_history WHERE user_id = ?", (ROBIN.id,)).fetchone()[0]
        gals = conn.execute("SELECT COUNT(*) FROM signal_history WHERE user_id = ?", (GAL.id,)).fetchone()[0]
    check("rows older than the retention are forgotten on the next insert (the user's own)", mine == 1 and gals == 1,
          (mine, gals))
    try:
        H.remember(ROBIN, "screen", "on", NOW)
        check("a signal with no history is refused", False)
    except ValueError:
        check("a signal with no history is refused", True)


def test_facts() -> None:
    wipe()
    days = [d for d in range(1, 15) if H.is_workday(local(d, 8, 0).date()) == H.is_workday(TODAY.date())][:5]
    for d in days:
        H.remember(ROBIN, "location", "arrive", local(d, 8, 30), zone="Office", source="phone")
        H.remember(ROBIN, "location", "leave", local(d, 17, 0), zone="Office", source="phone")
    facts = H.place_facts(ROBIN, "location", "arrive", "Office", local(0, 9, 0))
    check("the usual time on the same kind of day, and how late the first arrival is",
          facts["usual_time"] == "08:30" and facts["vs_usual_minutes"] == 30, facts)
    gap = local(0, 9, 0) - local(days[0], 17, 0)
    want = round(gap.total_seconds() / 60) if gap <= datetime.timedelta(hours=H.MAX_STAY_HOURS) else None
    check("away since the last departure (none after more than three days)", facts["away_minutes"] == want, facts)
    H.remember(ROBIN, "location", "arrive", local(0, 9, 0), zone="Office", source="phone")
    again = H.place_facts(ROBIN, "location", "arrive", "Office", local(0, 11, 0))
    check("a second arrival of the day has no difference from the usual time", again["vs_usual_minutes"] is None
          and again["usual_time"] == "08:30", again)
    check("a new place has no usual time yet", H.place_facts(ROBIN, "location", "arrive", "Gym", local(0, 9, 0))
          == {"stayed_minutes": None, "away_minutes": None, "usual_time": "", "vs_usual_minutes": None})
    check("Gal has no usual time from Robin's days",
          H.place_facts(GAL, "location", "arrive", "Office", local(0, 9, 0))["usual_time"] == "")

    hist = H.location_history(ROBIN, local(days[0], 0, 0))
    check("location history: the arrivals and departures with the data they are emitted with",
          hist and all({"action", "zone", "target", "source", "late", "stayed_minutes", "away_minutes", "usual_time",
                        "vs_usual_minutes"} <= set(d) for _, d in hist)
          and any(d["action"] == "leave" and d["stayed_minutes"] == 510 for _, d in hist), hist[:2])
    check("the location event type reads it", events.CORE_EVENTS and any(
        e.name == "core.signal.location" and e.history is H.location_history for e in events.CORE_EVENTS))
    H.remember(ROBIN, "car", "enter", local(1, 7, 50), source="phone")
    H.remember(ROBIN, "car", "leave", local(1, 8, 25), source="phone")
    car = H.car_history(ROBIN, local(2, 0, 0))
    check("car history: the leave with its drive", [(d["action"], d["drive_minutes"]) for _, d in car]
          == [("enter", None), ("leave", 35)], car)


def test_visits() -> None:
    wipe()
    for zone, action, at in (("Home", "leave", local(1, 7, 30)), ("Office", "arrive", local(1, 8, 0)),
                             ("Office", "leave", local(1, 17, 0)), ("Gym", "arrive", local(1, 18, 0)),
                             ("Office", "arrive", local(0, 8, 15)), ("Office", "arrive", local(0, 9, 0))):
        H.remember(ROBIN, "location", action, at, zone=zone, source="phone")
    vs = H.visits(ROBIN, local(1, 0, 0))
    words = [(v.zone, v.arrived, v.left, v.ongoing) for v in vs]
    check("stays: a departure with no arrival seen, a full stay, a missed departure, still there", words == [
        ("Home", None, local(1, 7, 30), False), ("Office", local(1, 8, 0), local(1, 17, 0), False),
        ("Gym", local(1, 18, 0), None, True), ("Office", local(0, 8, 15), None, False),
        ("Office", local(0, 9, 0), None, True)], words)
    check("a stay's length (none when its start is not known)", vs[1].minutes(NOW) == 540 and vs[0].minutes(NOW) is None)
    only = H.visits(ROBIN, local(1, 0, 0), zone="office")
    check("one zone, its name without case", {v.zone for v in only} == {"Office"} and len(only) == 3)
    check("Maya has no stays", H.visits(MAYA, local(30, 0, 0)) == [])


async def test_tool() -> None:
    wipe()
    check("where_was_i is not offered before anything is kept",
          "where_was_i" not in {t.name for t in registry.tools_for(ROBIN)})
    H.remember(ROBIN, "location", "arrive", local(1, 8, 0), zone="Office", source="phone")
    H.remember(ROBIN, "location", "leave", local(1, 17, 30), zone="Office", source="phone")
    H.remember(ROBIN, "location", "arrive", local(0, 8, 30), zone="Office", source="phone")
    check("…and is once something is", "where_was_i" in {t.name for t in registry.tools_for(ROBIN)})
    with users.acting_as(ROBIN):
        out = str(await registry.execute(ROBIN, "where_was_i", {"days": 3}))
    check("where_was_i: each day's stays, still there, the totals",
          "Office: 08:00–17:30 (9 h 30 min)" in out and "08:30–now" in out and "(still there)" in out
          and "Office: 2 day(s)" in out, out)
    with users.acting_as(ROBIN):
        none = str(await registry.execute(ROBIN, "where_was_i", {"days": 3, "place": "Gym"}))
    check("where_was_i: a place never visited says so", none.startswith("No arrivals or departures at Gym"), none)
    check("where_was_i is not Gal's (nothing of hers kept)", "where_was_i" not in {t.name for t in registry.tools_for(GAL)})


test_kept()
test_forgotten()
test_facts()
test_visits()
asyncio.run(test_tool())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {failed}" if failed else ""))
sys.exit(1 if failed else 0)
