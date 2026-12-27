"""The day line (docs/day.md): GET /api/now's ``line`` at a fixed Tuesday 17:00 at work.

Covers: the queue (what asks, what can wait, a card the day already tells left out), the day so far (events, calls,
finished by the user and by Dana with its way back, a watch's fire), what comes in one order (events and reminders at
their time, when to leave for one, moments where the routine puts them and said only when firm, once each), what Dana
noticed with its answers, today without a time, tomorrow,
the day turning at 04:00, usual times out of noisy transitions; Someday's one offer a day with its actions and undos;
the same day for a model. WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/day_web.json (read by the web's and the
Android app's tests).

Run: bin/test test_day
"""
import asyncio
import datetime
import json
import os
import sys
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("day_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"
os.environ.setdefault("GEMINI_API_KEY", "test-key")

from core import clock, day as day_mod, db, now as now_mod, now_hidden, routine, speak_store, undo, users, zones
from core.db import get_db_connection
from addons import bootstrap as addons_bootstrap
from addons.tasks.groups import ensure_default_groups_for_everyone

db.migrate()
users.bootstrap()
addons_bootstrap.bootstrap()
testenv.connect_admin("calendar", credentials={"refresh_token": "test-refresh-token"})  # Google is mocked
OWNER = users.first_admin()
ensure_default_groups_for_everyone()
from core.addons import store  # noqa: E402
from addons.calendar import events as calendar_events, today as calendar_today  # noqa: E402
from addons.shopping import items as shopping_items, lists as shopping_lists  # noqa: E402
from addons.shopping.names import ItemInput  # noqa: E402
from addons.travel import plan as travel_plan, store as travel_store  # noqa: E402
for name in ("tasks", "phone", "watches", "shopping", "travel"):
    if not store.is_connected(OWNER, name):
        store.connect(OWNER, name)

FIXTURE = testenv.FIXTURES / "day_web.json"
TZ = clock.get_timezone()
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


def at(day, hour, minute=0):
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def utc(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def stand(when):
    clock.now = lambda: when
    now_hidden.utc_iso = lambda dt=None: (dt or when).astimezone(datetime.timezone.utc).isoformat(timespec="seconds")
    calendar_today._cache.clear() if hasattr(calendar_today, "_cache") else None


def event(eid, title, start, minutes=30, **more):
    return {"id": eid, "title": title, "start": start.isoformat(),
            "end": (start + datetime.timedelta(minutes=minutes)).isoformat(), **more}


EVENTS = [event("e-sync", "Team sync", at(15, 10)), event("e-one", "1:1 with Noa", at(15, 17, 30), location="Room 4"),
          event("e-now", "Planning", at(15, 16, 30), 60), event("e-late", "Stand-up", at(16, 9, 30)),
          event("e-old", "Yesterday's lunch", at(14, 13)),
          event("e-dent", "Dentist", at(15, 20), 45, location="12 Harbour Street, Rivertown"),
          {"id": "e-day", "title": "Gal's birthday", "start": "2026-12-15", "end": "2026-12-16", "all_day": True}]


def fake_list_events(conn, time_min, time_max, limit=50):
    return list(EVENTS)


calendar_events.list_events = fake_list_events


def task(conn, tid, title, triggers=None, *, due=None, created=at(10, 9), updated=None, status="needs_action", done_by="",
         snoozed=0):
    group = conn.execute("SELECT id FROM task_groups WHERE user_id = ? AND name = 'Personal'", (OWNER.id,)).fetchone()["id"]
    conn.execute("INSERT INTO tasks (id, user_id, created_by, title, triggers, due_date, status, group_id, created_at, "
                 "updated_at, done_by, snooze_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (tid, OWNER.id, OWNER.id, title, json.dumps(triggers or {}), due, status, group, utc(created),
                  utc(updated or created), done_by, snoozed))


def seed():
    zones.create(OWNER, "Home", 32.1, 34.8, is_home=True)
    zones.create(OWNER, "Work", 32.2, 34.9)
    with get_db_connection() as conn:
        def moved(when, action, zone):
            conn.execute("INSERT INTO signal_history (user_id, signal, action, zone, at, source, late) "
                         "VALUES (?, 'location', ?, ?, ?, 'phone', 0)", (OWNER.id, action, zone, when.astimezone(
                             datetime.timezone.utc).isoformat(timespec="seconds")))
        # Five work days: leaving work always about 18:30, home at very different hours; a lost position at 05:00
        # "leaves" Work every night, and a short trip to the car leaves Home every morning.
        for n, (day, home) in enumerate(((7, 19), (8, 23), (9, 21), (10, 20), (14, 23))):
            moved(at(day, 4, 50), "arrive", "Work")
            moved(at(day, 5, 5), "leave", "Work")
            moved(at(day, 7), "leave", "Home")
            moved(at(day, 7, 10), "arrive", "Home")
            moved(at(day, 8, 30), "leave", "Home")
            moved(at(day, 9, 10), "arrive", "Work")
            moved(at(day, 18, 20 + 5 * n), "leave", "Work")
            moved(at(day, home, 15), "arrive", "Home")
        moved(at(15, 8, 30), "leave", "Home")
        moved(at(15, 9, 5), "arrive", "Work")
        task(conn, "t-fired", "Send the signed form", {"time": "2026-12-15 16:30"})
        task(conn, "t-timed", "Call the garage", {"time": "2026-12-15 18:00"})
        task(conn, "t-work", "Take the parcel from the desk", {"location": {"location": "Work", "event": "leave"}})
        task(conn, "t-home", "Water the plants", {"location": {"location": "Home", "event": "arrive"}, "wake": True})
        task(conn, "t-car", "Check the tyre pressure", {"car": "enter"})
        task(conn, "t-wake", "Weigh yourself", {"wake": True})
        task(conn, "t-due", "Pay the building fee", due="2026-12-15")
        task(conn, "t-some", "Sort the photos")
        task(conn, "t-worn", "Fix the shelf", created=at(1, 9) - datetime.timedelta(days=80))
        task(conn, "t-mine", "Order dog food", status="completed", updated=at(15, 12, 5))
        task(conn, "t-dana", "Pay the plumber", status="completed", updated=at(15, 14), done_by="dana")
        conn.execute("INSERT INTO task_evidence (id, user_id, task_id, at, source, state, about, done) VALUES "
                     "('ev1', ?, 't-dana', ?, 'bank transaction', 'completed', 0.99, 0.99)",
                     (OWNER.id, at(15, 14).isoformat()))
        conn.execute("INSERT INTO phone_calls (id, user_id, filename, caller, receiver, call_timestamp, created_at, title, "
                     "summary, status, duration_seconds) VALUES ('call1', ?, 'a.m4a', 'Maya', 'Me', ?, ?, "
                     "'Dinner on Friday', 'Dinner', 'ready', 240)",
                     (OWNER.id, at(15, 13).strftime("%Y-%m-%d %H:%M:%S"), utc(at(15, 13, 4))))

        def notif(nid, app, package, title, text, posted, **more):
            conn.execute("INSERT INTO notifications (id, user_id, device_key, package, app_name, title, text, sender, posted_at, "
                         "content_hash, status, bucket, triage_status, actions, category, priority) VALUES (?, ?, ?, ?, ?, ?, ?, "
                         "?, ?, ?, 'active', 'needs_you', 'done', ?, ?, 'normal')",
                         (nid, OWNER.id, f"k-{nid}", package, app, title, text, more.get("sender", ""),
                          posted.isoformat(timespec="seconds"), nid, json.dumps(more.get("actions") or []),
                          more.get("category", "")))
        notif("n-gal", "WhatsApp", "com.whatsapp", "Gal", "When are you home?", at(15, 16, 50), sender="Gal",
              actions=[{"title": "Reply", "reply": True}])
        notif("n-ha", "Home", "app.home", "Washing machine", "Finished", at(15, 9))
        spec = {"title": "Trains home", "triggers": [
            {"id": "a", "kind": "event", "event_type": "core.signal.location", "where": [
                {"field": "action", "op": "eq", "value": "leave"}, {"field": "zone", "op": "eq", "value": "Work"}]}],
            "on_match": [{"type": "notify", "text": "x"}]}
        for wid, title, sp in (("w-train", "Trains home", spec), ("w-news", "Morning summary", {**spec, "triggers": []})):
            conn.execute("INSERT INTO watches (id, user_id, title, spec, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                         (wid, OWNER.id, title, json.dumps(sp), at(1, 9).isoformat(), at(1, 9).isoformat()))
        for n, hour in enumerate((8, 11)):
            conn.execute("INSERT INTO watch_fires (id, watch_id, user_id, at, actions) VALUES (?, 'w-news', ?, ?, ?)",
                         (f"f{n}", OWNER.id, at(15, hour, 45).isoformat(), json.dumps(
                             [{"type": "agent", "status": "done", "reply": "**Rain** after nine\n- [Trains](https://x.example) on time"}])))
        conn.commit()
    lst = shopping_lists.active_list(OWNER)
    shopping_items.add(OWNER, lst, [ItemInput("Milk"), ItemInput("Eggs")])

    with speak_store.write() as conn:
        def noticed(when, kind, title, text, link, state, answer=None):
            said = speak_store.add(conn, OWNER, kind=kind, key=title, title=title, text=text, why="", link=link, data={},
                                   message=None, state=state, reason="", moment="midday", by=None, until=None, now=when)
            conn.execute("UPDATE says SET said_at = ?, answer = ?, answered_at = ? WHERE id = ?",
                         (speak_store.utc(when), answer, speak_store.utc(when) if answer else None, said))
        noticed(at(15, 12, 30), "money.renewal", "The home insurance renews soon", "On 29 December, 1,200 ₪", "/money",
                speak_store.SAID)
        noticed(at(15, 15, 20), "money.price", "The music service costs more", "25 ₪, it was 20 ₪", "", speak_store.QUIET,
                "useful")


def way_to_dentist():
    """The way to it is known: 35 minutes from Work, by the user's own drives."""
    trip = next(t for t in travel_plan.trips(OWNER, EVENTS, clock.now()) if t.event.id == "e-dent")
    travel_store.save(OWNER, travel_store.Known(trip.event.key, trip.event.start, trip.place.key, trip.trip, 35, "drives"))


async def line():
    return (await now_mod.build(OWNER))["line"]


def titles(point):
    return [i["title"] for i in point["items"]]


async def test_line():
    stand(at(15, 17))
    way_to_dentist()
    l = await line()
    check("queue: people and what just fired ask; an old app notice can wait",
          sorted(l["queue"]["first"]) == ["notif:n-gal", "task:t-fired"] and l["queue"]["rest"] == ["notif:n-ha"], l["queue"])
    e = {x["title"]: x for x in l["earlier"]["entries"]}
    check("earlier: today's event, call, finished reminders and the watch, oldest first; nothing of yesterday or still on",
          [x["title"] for x in l["earlier"]["entries"]] == ["Team sync", "Morning summary", "Order dog food",
                                                           "The home insurance renews soon", "Call with Maya",
                                                           "Pay the plumber", "The music service costs more"], list(e))
    check("earlier: Dana's own work says so, in plain words, and what she closed can be taken back",
          e["Morning summary"]["by"] == "dana" and e["Morning summary"]["note"] == "2 times, last: Rain after nine - Trains on time"
          and e["Pay the plumber"]["act"] == {"id": "taskauto:t-dana", "action": "undo", "label": "Not done"}
          and "taskauto:t-dana" not in l["queue"]["first"] + l["queue"]["rest"], e)
    told, answered = e["The home insurance renews soon"], e["The music service costs more"]
    check("earlier: what Dana noticed has its answers and where it leads; once answered, the answer and no buttons",
          [(a["action"], a["label"]) for a in told["answers"]] == [("useful", "Useful"), ("knew", "I knew"), ("less", "Less like this")]
          and told["act"] == told["answers"][-1] and told["open"] == "/money" and told["note"] == "On 29 December, 1,200 ₪"
          and answered["note"] == "Useful · 25 ₪, it was 20 ₪" and not answered.get("answers") and not answered.get("open"), (told, answered))
    check("earlier: one sentence", l["earlier"]["summary"] == "Dana did 2 things, noticed 2, you finished 1, 1 call, 1 event",
          l["earlier"]["summary"])
    check("now: the event going on, with its end", [(x["title"], x["until"]) for x in l["happening"]] == [("Planning", "17:30")],
          l["happening"])
    ahead = [(p.get("time"), bool(p.get("about")), p.get("label"), titles(p)) for p in l["ahead"]]
    check("ahead: one order, work's moment said (firm), home's not; each reminder once, at its first moment",
          ahead == [("17:30", False, None, ["1:1 with Noa"]), ("18:00", False, None, ["Call the garage"]),
                    ("18:30", True, "When you leave Work", ["Take the parcel from the desk", "Trains home",
                                                            "Shopping: 2 things to buy"]),
                    ("19:20", False, None, ["Leave for Dentist"]), ("20:00", False, None, ["Dentist"]),
                    (None, False, "When you get in the car", ["Check the tyre pressure"])], ahead)
    leaving = l["ahead"][3]["items"][0]
    check("ahead: when to leave says how long and from where, and opens the event",
          leaving == {"title": "Leave for Dentist", "kind": "leave", "ref": {"type": "event", "id": "e-dent"},
                      "note": "35 min from Work", "by": "dana"}, leaving)
    check("anytime: all-day and due today", [x["title"] for x in l["anytime"]] == ["Gal's birthday", "Pay the building fee"],
          l["anytime"])
    t = l["tomorrow"]
    check("tomorrow: waking first, then its events; closed while today still has times",
          [x["title"] for x in t["items"]] == ["Water the plants", "Weigh yourself", "Stand-up"]
          and t["first"] == "09:30 Stand-up" and not t["open"], t)
    return l


async def test_times():
    stand(at(16, 1))
    l = await line()
    check("01:00 is still the evening before, tomorrow open", l["day"] == "2026-12-15" and l["tomorrow"]["open"]
          and l["tomorrow"]["date"] == "2026-12-16", (l["day"], l["tomorrow"]))
    stand(at(16, 6))
    l = await line()
    check("06:00 is a new day: nothing earlier, waking still ahead",
          l["day"] == "2026-12-16" and l["earlier"]["count"] == 0
          and (l["ahead"][0].get("label"), titles(l["ahead"][0])) == ("When you wake up", ["Water the plants", "Weigh yourself"]),
          l["ahead"])
    stand(at(15, 17))
    rows = routine.history(OWNER, clock.now())
    leave, home = (routine.usual(rows, z, a, at(15, 12).date()) for z, a in (("Work", "leave"), ("Home", "arrive")))
    check("usual: a lost position and a trip to the car change nothing; firm only when it repeats",
          leave.at == at(15, 18, 30) and leave.firm and home.at == at(15, 21, 15) and not home.firm, (leave, home))
    said = now_mod.day.overview(await line())
    check("a model reads the same day", {"when": "When you leave Work, about 18:30", "items": [
        "Take the parcel from the desk", "Trains home (Dana does this by herself)", "Shopping: 2 things to buy"]} in said, said)


async def test_someday():
    stand(at(15, 17))
    s = (await line())["someday"]
    card = s["suggestion"]
    check("someday: one offered with the next natural moment (the phone reports no places here: this evening)",
          s["count"] == 2 and card["id"] == "someday:t-worn" and card["worn"] and "Still want it?" in card["why"]
          and card["primary"]["args"]["triggers"] == {"time": "2026-12-15 19:00"}, s)

    def row(tid):
        with get_db_connection() as conn:
            r = conn.execute("SELECT triggers, snooze_count FROM tasks WHERE id = ?", (tid,)).fetchone()
        return dict(r) if r else None

    async def act(action, args=None):
        return await now_mod.act(OWNER, "someday:t-worn", action, args)
    res = await act("accept", card["primary"]["args"])
    l = await line()
    check("accept: it has its moment, is not counted as put off, and nothing more is offered today",
          row("t-worn")["snooze_count"] == 0 and "Fix the shelf" in sum((titles(p) for p in l["ahead"]), [])
          and l["someday"]["count"] == 1 and l["someday"]["suggestion"] is None, (row("t-worn"), l["someday"]))
    await undo.run(res["undo_id"])
    check("accept, undone: as it was, offered again", row("t-worn")["triggers"] == "{}"
          and (await line())["someday"]["suggestion"], row("t-worn"))
    res = await act("later")
    check("later: tomorrow offers another one", (await line())["someday"]["suggestion"] is None)
    stand(at(16, 19))
    check("later: not this one for a week", (await line())["someday"]["suggestion"]["id"] != "someday:t-worn")
    stand(at(15, 17))
    await undo.run(res["undo_id"])
    res = await act("drop")
    check("drop: deleted", row("t-worn") is None)
    await undo.run(res["undo_id"])
    check("drop, undone: back with today's offer", row("t-worn") and (await line())["someday"]["suggestion"])


def test_trains():
    """An add-on's train (@addon.day_items): kept while it is under way, and the moment of what waits for one."""
    stand(at(15, 9, 30))
    now = clock.now()
    ride = lambda title, a, b, **more: day_mod.DayItem(title, "train", at=a, fields={"until": b, "open": "/trains", **more})  # noqa: E731
    items = [ride("Train to work", at(15, 9, 18), at(15, 9, 57)), ride("Train home", at(15, 18, 27), at(15, 19, 11)),
             day_mod.DayItem("Read the report", "reminder", slot="train:enter", fields={"task_id": "t-on"}),
             day_mod.DayItem("Get milk", "reminder", slot="train:leave", fields={"task_id": "t-off"})]
    with patch.object(day_mod, "_day_items", lambda user, ctx: items):
        shown = day_mod.ahead(OWNER, now, [], None, set())
        happening = shown["happening"][0]
        points = {p["items"][0]["title"]: (p.get("label", ""), p.get("time")) for p in shown["ahead"]}
        check("a train under way is what is happening, with its times and its page",
              (happening["title"], happening["start"][11:16], happening["until"], happening["open"]) == ("Train to work", "09:18", "09:57", "/trains"), happening)
        check("on the train: at the next departure; off the train: when this one arrives", points == {
            "Train home": ("", "18:27"), "Read the report": ("When you're on the train", "18:27"),
            "Get milk": ("When you get off the train", "09:57")}, points)
        items[:] = items[2:]
        shown = day_mod.ahead(OWNER, now, [], None, set())
        check("without a train today they still wait for one", [(p["label"], p.get("time")) for p in shown["ahead"]] == [
            ("When you're on the train", None), ("When you get off the train", None)], shown["ahead"])


async def main():
    seed()
    shown = await test_line()
    shown["someday"]["suggestion"] = None  # whose turn it is changes with the seed: the clients' tests make their own
    n = 0
    for e in shown["earlier"]["entries"]:  # their ids are random
        if e.get("answers"):
            n += 1
            for a in e["answers"] + [e["act"]]:
                a["id"] = f"say:s{n}"
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps({"line": shown}, ensure_ascii=False, indent=1) + "\n")
    check("fixture: tests/fixtures/day_web.json is this day (WRITE_WEB_FIXTURE=1 rewrites it)",
          FIXTURE.exists() and json.loads(FIXTURE.read_text()) == {"line": shown})
    await test_times()
    await test_someday()
    test_trains()
    passed = sum(1 for _, ok in results if ok)
    print(f"\n{passed}/{len(results)} passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    with users.acting_as(OWNER):
        asyncio.run(main())
