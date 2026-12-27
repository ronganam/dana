"""The day to scale and its one sentence (core/day_track.py): blocks and lanes, points, a trip until its event, free time
with what could go in it, tomorrow once today is over, the usual way home only when both its ends are firm, and what the
sentence says through one day (an urgent message, what starts soon, what is on, going home, free time, a packed day).

Run: bin/test test_day_track
"""
import datetime
import os
import sys

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("day_track_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"

from core import clock, day_track, routine

TZ = clock.get_timezone()
results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


def at(hour, minute=0, day=15):
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def item(title, start=None, end=None, kind="event", **more):
    ref = {"type": "event" if kind in ("event", "leave") else "task", "id": more.pop("id", title)}
    times = {k: v.isoformat(timespec="minutes") for k, v in (("start", start), ("end", end)) if v}
    return {"title": title, "kind": kind, "ref": ref, **times, **more}


def shown(points=(), on=(), tomorrow=None):
    return {"happening": list(on), "tomorrow": tomorrow, "anytime": [],
            "ahead": [{"key": f"t:{n}", "at": when.isoformat(timespec="minutes"), "items": [i], **({"about": True} if i.pop("about", 0) else {})}
                      for n, (when, i) in enumerate(points)]}


def drawn(line, now, trip=None, things=None):
    return day_track.track(line, now, at(4, day=now.day + 1), trip, things)


def event(title, start, end, **more):
    return start, item(title, start, end, **more)


def names(track):
    return [(b["title"], b["lane"], b["lanes"]) for b in track["blocks"]]


def test_trains():
    ride = lambda s, e, **more: {**item("Train to work", s, e, kind="train", note="Platform 1", open="/israel_rail", **more)}  # noqa: E731
    ahead = drawn(shown([(at(9, 18), ride(at(9, 18), at(9, 57)))]), at(9))
    b = ahead["blocks"][0]
    check("a train is a block from its departure to its arrival, and opens its page",
          (b["kind"], b["time"], b["until"], b["open"]) == ("train", "09:18", "09:57", "/israel_rail"), b)
    m = day_track.moment(shown(), ahead, [], at(9))
    check("its departure soon is what matters", (m["title"], m["text"], m["scene"]) == ("Train at 09:18", "Platform 1", "train"), m)
    on = drawn(shown(on=[ride(at(9, 18), at(9, 57))]), at(9, 30))
    m = day_track.moment(shown(), on, [], at(9, 30))
    check("on the train: still there, and when it arrives", (len(on["blocks"]), m["title"], m["text"]) == (1, "Train to work", "Arrives 09:57"), m)
    guess = drawn(shown(on=[ride(at(9, 18), at(9, 57), about=True)]), at(9, 30))
    check("one they may not be on is no headline", day_track.moment(shown(), guess, [], at(9, 30))["title"] != "Train to work")
    usual = day_track.way_home(routine.Usual(at(18), True), routine.Usual(at(19), True), shown([(at(18, 27), ride(at(18, 27), at(19, 11)))]), "Work", at(12))
    check("a train home takes the place of the usual way home", usual is None, usual)


THINGS = [{"title": f"Thing {n}", "kind": "reminder", "ref": {"type": "task", "id": str(n)}} for n in range(5)]


def test_track():
    line = shown([event("Dentist", at(17), at(18), id="d"), (at(16, 20), item("Leave for Dentist", kind="leave", id="d")),
                  event("Call", at(17, 30), at(18, 30)), (at(20), item("Bins out", kind="reminder"))])
    t = drawn(line, at(10), things=THINGS)
    check("blocks: by time, what overlaps side by side", names(t) == [
        ("Leave for Dentist", 0, 1), ("Dentist", 0, 2), ("Call", 1, 2), ("Bins out", 0, 1)], names(t))
    trip = t["blocks"][0]
    check("a departure lasts until its event", (trip["kind"], trip["time"], trip["until"]) == ("trip", "16:20", "17:00"), trip)
    free = [(f["from"][11:16], f["to"][11:16], f["words"], len(f.get("fits") or [])) for f in t["free"]]
    check("free time, with reminders in the longest first", free == [
        ("10:00", "16:20", "6 hours free", 3), ("18:30", "20:00", "1½ hours free", 0), ("20:00", "23:00", "3 hours free", 2)], free)
    late = drawn(shown([event("Party", at(22), at(1, day=16))]), at(21))
    check("a day that ends late is drawn to its end", late["to"] == at(1, 15, day=16).isoformat(timespec="minutes"), late["to"])
    tomorrow = {"first": "07:30 Gym", "items": [{**item("Gym", at(7, 30, 16), at(8, 30, 16)), "time": "07:30"}]}
    done = drawn(shown(tomorrow=tomorrow), at(21, 30))
    check("nothing left at 21:30: tomorrow", (done["today"], done["date"], done["from"][11:16], names(done)) ==
          (False, "2026-12-16", "07:00", [("Gym", 0, 1)]), done)
    check("a quiet afternoon stays today", drawn(shown(tomorrow=tomorrow), at(15))["today"])


def test_way_home():
    leave, home = routine.Usual(at(18), True), routine.Usual(at(18, 40), True)
    loose = routine.Usual(at(18, 40), False)
    now = at(12)
    check("the usual way home is drawn, marked about", (day_track.way_home(leave, home, shown(), "Work", now) or {}).get("about"))
    check("… not when an end is a guess", day_track.way_home(leave, loose, shown(), "Work", now) is None)
    busy = shown([event("Dinner", at(18, 30), at(21))])
    check("… nor when something is on then", day_track.way_home(leave, home, busy, "Work", now) is None)


def says(line, now, needs=(), **more):
    return day_track.moment(line, drawn(line, now, more.pop("trip", None)), list(needs), now, **more)


def test_moment():
    gal = {"who": "Gal", "at": at(9).isoformat(), "text": "When are you home?", "card": "c1"}
    dentist = shown([event("Dentist", at(17), at(18), note="Harbour St")])
    m = says(dentist, at(10), [{**gal, "urgent": True}])
    check("an urgent message first", "needs you now" in m["title"] and m["card"] == "c1", m)
    m = says(dentist, at(16, 40), [gal])
    check("what starts within the half hour", (m["title"], m["text"], m["scene"]) == ("\u2068Dentist\u2069 at 17:00", "Harbour St", "event"), m)
    m = says(dentist, at(12), [gal])
    check("a person who waits", "waiting for you" in m["title"], m)
    m = says(dentist, at(12), [{**gal, "at": at(20, day=14).isoformat()}])
    check("… not from yesterday: free until what comes", m["title"] == "Free until 17:00" and m["block"], m)
    on = shown(on=[item("Review", at(12), at(13))])
    check("what is on", says(on, at(12, 20))["text"] == "Until 13:00", says(on, at(12, 20)))
    trip = {"key": "way_home", "title": "The way home", "kind": "trip", "start": at(18), "end": at(18, 40), "about": True}
    m = says(shown(), at(17, 45), trip=trip, train="Train at 18:10")
    check("the way home, with the train", (m["title"], m["text"], m["scene"]) == ("Time to head home soon", "Train at 18:10", "train"), m)
    packed = shown([event("A", at(14), at(15)), event("B", at(15), at(15, 30)), event("C", at(15, 30), at(17))])
    check("a packed afternoon", says(packed, at(12))["title"] == "A packed afternoon", says(packed, at(12)))
    check("an empty day is said with the weather", says(shown(), at(11), weather="19°") ["text"] == "19°")
    check("a day that is over", says(shown(), at(22))["title"] == "That's all for today")


test_track()
test_way_home()
test_trains()
test_moment()
print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
