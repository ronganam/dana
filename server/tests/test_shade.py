"""What reaches the user's notifications and what it asks of them (core/shade.py, docs/shade.md).

For Robin (a paired phone) and Gal (none): where a kind goes and the user's own choice for it, with its Undo; one thing
is one entry however often it is told; what needs them, counted once each, on the day and in the state their phone gets;
what is told quietly until it is seen; settled from anywhere; the state is sent once per change, and again when it did
not arrive; several things as one message keep their own lanes; the two screens; the API, per user.

Run: bin/test test_shade
"""

import asyncio
import datetime
import json
import os
import sys
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("shade_test")
os.environ["API_TOKEN"] = "shade-test-env-token"  # a test value: the first admin's token
os.environ["TIMEZONE"] = "Asia/Jerusalem"
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import clock, devices, live, notify, now as now_screen, screens, shade, shade_api, undo  # noqa: E402
from core.addons import registry  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.notify import Message  # noqa: E402
from addons.phone import push as phone_push  # noqa: E402

FIXTURE = testenv.FIXTURES / "shade_web.json"  # read by the Android app's tests
results: List[Tuple[str, bool]] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
GAL = users.create("Gal")
phone_push.register(ROBIN, devices.create(ROBIN, "phone", "Robin's phone")[1], "unifiedpush", "https://push.invalid/up/robin")

PUSHED: List[Tuple[str, str, Dict[str, Any]]] = []
ARRIVES = {"yes": True}


async def fake_push(user: Any, kind: str, data: Dict[str, Any], **_: Any) -> bool:
    PUSHED.append((user.id, kind, data))
    return ARRIVES["yes"]

phone_push.send = fake_push
TZ = clock.get_timezone()
_now = [datetime.datetime.combine(datetime.date.today() + datetime.timedelta(days=1), datetime.time(10), tzinfo=TZ)]
clock.now = lambda: _now[0]
shade.SETTLE_SECONDS = 0.3


def fresh() -> None:
    _now[0] = _now[0].replace(hour=10, minute=0)
    with db.get_db_connection() as conn:
        for table in ("shade_notes", "shade_kinds", "live_activities"):
            conn.execute(f"DELETE FROM {table}")  # scoped: a clean start of the test's own database
        conn.commit()
    PUSHED.clear()
    shade._sent.clear()
    ARRIVES["yes"] = True


def later(**by: int) -> None:
    _now[0] += datetime.timedelta(**by)


async def tell(user: Any, title: str, about: str = "watch.1", lane: str = shade.NEED, **more: Any) -> Dict[str, Any]:
    """Send one message; the data the phone got for it (its last event but the state's)."""
    message = {k: more.pop(k) for k in ("card", "hours", "ref", "label") if k in more}
    before = len(PUSHED)
    out = await notify.send(user, Message(kind="notify", data={"title": title, **more}, about=about, lane=lane,
                                          **{"label": "Train to work", **message}))
    return next((d for u, k, d in PUSHED[before:] if k == "notify"), {"out": out})


async def back(user: Any, undo_id: str) -> None:
    with users.acting_as(user):
        await undo.run(undo_id)


async def needs(user: Any) -> List[Dict[str, Any]]:
    return (await shade.state(user))["needs"]


def states() -> List[Dict[str, Any]]:
    return [d for u, k, d in PUSHED if k == shade.EVENT]


async def test_lanes() -> None:
    fresh()
    got = await tell(ROBIN, "Platform changed", text="Now 3", open="/", tag="w1")
    now_needs = await needs(ROBIN)
    check("what asks for the user: its push says so and names its entry", got["lane"] == "need" and got["need"] == now_needs[0]["key"], got)
    check("one entry with what to do, its words, and how to settle it", len(now_needs) == 1 and now_needs[0]["title"] == "Platform changed"
          and now_needs[0]["acts"][0]["action"] == "done" and now_needs[0]["rev"] == 1, now_needs)
    again = await tell(ROBIN, "Platform changed again", tag="w1")
    now_needs = await needs(ROBIN)
    check("told again under the same tag: the same entry, newer", len(now_needs) == 1 and again["need"] == got["need"]
          and now_needs[0]["title"] == "Platform changed again" and now_needs[0]["rev"] == 2, now_needs)
    quiet = await tell(ROBIN, "You arrived", about="live.travel", lane=shade.KNOW, label="Trips")
    state = await shade.state(ROBIN)
    check("told quietly: a notification of its own, never counted as something that needs them",
          quiet["lane"] == "know" and "need" not in quiet and state["count"] == 1
          and [(n["title"], n["rev"]) for n in state["news"]] == [("You arrived", 1)] and state["news"][0]["open"].endswith(state["news"][0]["id"]), state)
    quiet = await tell(ROBIN, "Session ended", about="live.phone", lane=shade.LOG, label="Sessions")
    check("only in Dana: no notification on any device, there to look back on", quiet["lane"] == "know"
          and len((await shade.state(ROBIN))["news"]) == 1 and shade.known(ROBIN)["count"] == 1
          and any(n["title"] == "Session ended" for n in shade.notes(ROBIN, open_only=False)), quiet)
    await tell(ROBIN, "Trains", text="**Two** trains:\n- 19:27 [platform 2](https://x.y)", about="live.watches", lane=shade.KNOW)
    check("its words are plain: a notification draws no Markdown",
          [n["text"] for n in (await shade.state(ROBIN))["news"] if n["title"] == "Trains"] == ["Two trains:\n• 19:27 platform 2"])
    carded = await tell(ROBIN, "Reply to Maya", about="phone.loop_due", card="loop:9")
    check("about something Now has a card for: named, no entry of its own", carded["need"] == "loop:9" and len(await needs(ROBIN)) == 1, carded)
    check("a message in no lane is as before", "lane" not in await tell(ROBIN, "x", about="", lane=""))
    check("none of it is Gal's", (await shade.state(GAL))["count"] == 0 and not shade.notes(GAL))
    later(hours=25)
    state = await shade.state(ROBIN)
    check("a day later nothing of it counts any more", state["count"] == 0 and not state["news"], state)
    await tell(ROBIN, "Leave now", hours=1)
    later(hours=2)
    check("what counts for an hour is gone after two", not await needs(ROBIN))


async def test_choice() -> None:
    fresh()
    await tell(ROBIN, "Platform changed")
    with users.acting_as(ROBIN):
        undo_id = shade.choose(ROBIN, {"watch.1": shade.KNOW})
    got = await tell(ROBIN, "Platform changed twice")
    check("moved to the quiet ones: the next one is", got["lane"] == "know" and "need" not in got, got)
    check("choosing what it is already changes nothing", shade.choose(ROBIN, {"watch.1": shade.KNOW}) is None)
    shade.choose(ROBIN, {"watch.1": shade.OFF})
    before = len(PUSHED)
    got = await tell(ROBIN, "Not this")
    check("not at all: nothing is sent, and the sender hears that it is dealt with", got == {"out": {"shade": True}}
          and len([k for _, k, _ in PUSHED[before:] if k == "notify"]) == 0
          and not any(n["title"] == "Not this" for n in shade.notes(ROBIN, open_only=False)), got)
    await back(ROBIN, undo_id)
    check("Undo: where it was", next(k for k in shade.kinds(ROBIN) if k["kind"] == "watch.1")["lane"] == shade.NEED)
    for bad in ({"watch.nothing": shade.KNOW}, {"watch.1": "loud"}):
        try:
            shade.choose(ROBIN, bad)
            refused = False
        except ValueError:
            refused = True
        check(f"refused: {bad}", refused)
    try:
        shade.choose(GAL, {"watch.1": shade.OFF})
        refused = False
    except ValueError:
        refused = True
    check("Gal has no such kind to move", refused)
    later(days=61)
    check("a kind nothing came of for two months is no choice any more", "watch.1" not in {k["kind"] for k in shade.kinds(ROBIN)})


async def test_cards() -> None:
    fresh()
    cards = [{"id": "loop:1", "title": "Reply to Maya", "why": "She asked", "about": "phone.loop_due"},
             {"id": "sug:1", "title": "Call Dan", "asks": [{"key": "call:7", "title": "2 things from your call"}]},
             {"id": "sug:2", "title": "Buy milk", "asks": [{"key": "call:7", "title": "2 things from your call"}]},
             {"id": "loops", "title": "Open loops", "asks": [{"key": "loop:2", "title": "Call back Noa", "phone": "+10000000"},
                                                             {"key": "loop:3", "title": "Answer Gal", "answer": {"id": "a"}}]}]
    got = shade.needs(ROBIN, cards, [c["id"] for c in cards])
    check("one entry per thing: a card's own, each ask of a card, several cards about one call once",
          [n["key"] for n in got] == ["loop:1", "call:7", "loop:2", "loop:3"] and got[1]["card"] == "sug:1", got)
    shade.route(ROBIN, about="phone.answer_ready", label="Answers", lane=shade.NEED, card="x")
    shade.choose(ROBIN, {"phone.answer_ready": shade.KNOW})
    mixed = [{"id": "loops", "title": "Open loops", "asks": [{"key": "loop:2", "title": "Call", "about": "phone.loop_due"},
                                                             {"key": "loop:3", "title": "Answer", "about": "phone.answer_ready"}]}]
    check("one kind of a card's asks moved away: the others still ask", [n["key"] for n in shade.needs(ROBIN, mixed, ["loops"])] == ["loop:2"]
          and not shade.waits(mixed[0], {"phone.answer_ready"}) and shade.waits(mixed[0], {"phone.answer_ready", "phone.loop_due"}))
    check("only what asks is counted", [n["key"] for n in shade.needs(ROBIN, cards, ["sug:2"])] == ["call:7"])
    await live.start(ROBIN, registry.get_addon("watches"), "w", live.Activity(title="Waits for you", needs=True, open="/chat/1"))
    await live.start(ROBIN, registry.get_addon("watches"), "v", live.Activity(title="Runs"))
    got = await needs(ROBIN)
    check("what runs and waits for them is there, what only runs is not", [n["title"] for n in got] == ["Waits for you"]
          and got[0]["key"].startswith("live:"), got)
    from core import day
    q = day.queue(cards, [], _now[0], None, {"phone.loop_due"})
    check("a kind they moved away waits on the day too", "loop:1" in q["rest"] and "loop:1" not in q["first"], q)


async def test_settled() -> None:
    fresh()
    got = await tell(ROBIN, "Platform changed", tag="w1", ref="watch:1")
    await tell(ROBIN, "Platform changed again", tag="w1", ref="watch:1")
    try:
        await now_screen.act(ROBIN, got["need"], "done", {"rev": got["rev"]})
        refused = False
    except Exception as e:
        refused = getattr(e, "status", 0) == 409
    check("a Got it that comes late, about what it said before: the newer one still asks", refused and len(await needs(ROBIN)) == 1, (refused, got, await needs(ROBIN)))
    act = (await needs(ROBIN))[0]["acts"][0]
    done = await now_screen.act(ROBIN, act["id"], act["action"], {})
    check("Got it: gone, with an Undo", not await needs(ROBIN) and done["undo_id"], done)
    await back(ROBIN, done["undo_id"])
    check("Undo: it asks again", len(await needs(ROBIN)) == 1)
    try:
        await now_screen.act(GAL, got["need"], "done", {})
        refused = False
    except Exception:
        refused = True
    check("Gal can't settle Robin's", refused and len(await needs(ROBIN)) == 1)
    check("handled elsewhere: gone by what it is about", shade.settle(ROBIN, ref="watch:1") == 1 and not await needs(ROBIN))
    check("nothing named: nothing settled", shade.settle(ROBIN) == 0)
    fresh_note = await tell(ROBIN, "Again", tag="w1")
    check("told again after that: a new entry", fresh_note["need"] != got["need"])
    await tell(ROBIN, "Arrived", about="live.travel", lane=shade.KNOW)
    ids = shade.known(ROBIN)["ids"]
    check("seen: counted once, and never what asks for them", shade.seen(ROBIN, [*ids, fresh_note["need"].split(":")[1]]) == 1
          and not (await shade.state(ROBIN))["news"] and len(await needs(ROBIN)) == 1)
    check("what was seen is still there to look back on", any(n["title"] == "Arrived" for n in shade.notes(ROBIN, open_only=False)))


async def test_state() -> None:
    fresh()
    await shade.push(ROBIN)
    PUSHED.clear()
    await tell(ROBIN, "One")
    await tell(ROBIN, "Two", about="watch.2")
    await shade.drain()
    check("two changes close together: one state, with both", [s["count"] for s in states()] == [2], states())
    await shade.push(ROBIN)
    await shade.tick()
    check("nothing changed: nothing sent, also not for Gal, who has no device", len(states()) == 1)
    before = len(states())
    _now[0] = _now[0].replace(minute=7)
    await shade.tick()
    check("minutes pass: no state for that alone", len(states()) == before)
    got = await tell(ROBIN, "Three", about="watch.3", card="loop:gone")
    await shade.drain()
    check("a push that asks is always followed by the state, also when the list is as before: it may be settled already",
          len(states()) == before + 1 and got["need"] not in [n["key"] for n in states()[-1]["needs"]], states()[-1])
    PUSHED[:] = [p for p in PUSHED if p[1] == shade.EVENT][:1]
    later(hours=25)
    ARRIVES["yes"] = False
    await shade.tick()
    ARRIVES["yes"] = True
    await shade.tick()
    check("a time that passed: sent by itself, and again when it did not arrive", [s["count"] for s in states()] == [2, 0, 0], states())
    bundle = Message(kind="notify", data={"title": "2 things", "items": []})
    check("a state is the whole state, so a phone that was away needs the newest only", not bundle.replace)


async def test_whole() -> None:
    """Nothing is taken from the devices because a list is long, or could not be read."""
    fresh()
    for n in range(30):
        later(seconds=1)
        await tell(ROBIN, f"Thing {n}", tag=f"t{n}")
    got = await shade.state(ROBIN)
    check("many at once: all counted, the newest in full, the others by their key", got["count"] == 30
          and len(got["needs"]) == shade.NEEDS_MAX and len(got["more"]) == 6 and got["needs"][0]["title"] == "Thing 29"
          and not {n["key"] for n in got["needs"]} & set(got["more"]), got.get("more"))
    check("all of it is whole", "partial" not in got)
    real = now_screen._hook_cards

    def failing(user: Any, ctx: Any, addons: Any = None, failed: Any = None) -> List[Dict[str, Any]]:
        if failed is not None:
            failed.append("tasks")
        return []
    now_screen._hook_cards = failing
    try:
        got = await shade.state(ROBIN)
    finally:
        now_screen._hook_cards = real
    check("something that could not be read: the state says it is not whole", got["partial"] is True, got.get("partial"))


async def test_failed_ends() -> None:
    fresh()
    watches = registry.get_addon("watches")
    for key, told in (("a", False), ("b", True)):
        await live.start(ROBIN, watches, key, live.Activity(title="Runs"))
        await live.end(ROBIN, watches, key, live.Final(f"Failed {key}", tone="bad", told=told))
    for key, news in (("c", ""), ("d", "**Two** parcels")):
        await live.start(ROBIN, watches, key, live.Activity(title="Runs"))
        await live.end(ROBIN, watches, key, live.Final(f"Ended {key}", news=news))
    check("what an end brought is told quietly; that it only ended is kept in Dana",
          [(n["title"], n["text"]) for n in shade.news(ROBIN)] == [("Ended d", "Two parcels")])
    check("how something failed is told once: not beside what its add-on says itself", [n["title"] for n in await needs(ROBIN)] == ["Failed a"])


async def test_every_kind_can_move() -> None:
    """A push about a card names the card's own kind, else the user's choice for the kind would not move the card."""
    import re
    cards_ = {k for p in (testenv.SERVER / "addons").rglob("*.py") if "tests" not in p.parts
              for k in re.findall(r"about(?:\"\] ?)?=\"([a-z_]+\.[a-z_]+)\"", p.read_text())}
    check("the kinds of the cards that are pushed", {"tasks.reminder", "jobs.waiting", "money.unusual", "phone.call_suggestions"} <= cards_, cards_)


async def test_reminders() -> None:
    fresh()
    await notify.send(ROBIN, Message(kind="reminder", about="tasks.reminder", label="Reminders", lane=shade.NEED, card="task:5",
                                     data={"task_id": "5", "task_title": "Buy milk"}))
    got = next(d for _, k, d in PUSHED if k == "reminder")
    one = notify.reminder_entries(got)
    check("a reminder says where it goes, for the phone that shows it", one[0]["lane"] == "need" and one[0]["need"] == "task:5", got)


async def test_screens() -> None:
    fresh()
    got = await tell(ROBIN, "Platform changed", text="Now 3")
    await tell(ROBIN, "You arrived", about="live.travel", lane=shade.KNOW, label="Trips", open="/screens/travel/leave")
    page = await screens.render(ROBIN, "essentials", "told", {})
    rows = [r for s in page["sections"] for r in s.get("rows") or []]
    check("What Dana told you: new, but not what still needs them",
          [r["title"] for r in rows][:1] == ["You arrived"] and "New" in json.dumps(rows[0]) and "Platform changed" not in json.dumps(page), page)
    check("reading it marks nothing: a client reads screens ahead", shade.known(ROBIN)["count"] == 1)
    with users.acting_as(ROBIN):
        await screens.act(ROBIN, addon="essentials", action="told_seen", args={})
    page = await screens.render(ROBIN, "essentials", "told", {})
    check("Mark all as seen", shade.known(ROBIN)["count"] == 0 and not page.get("primary"), page)
    await now_screen.act(ROBIN, got["need"], "done", {})
    page = json.dumps(await screens.render(ROBIN, "essentials", "told", {}))
    check("what needed them and is settled stays to look back on", "Platform changed" in page)
    one = await screens.render(ROBIN, "essentials", "told_one", {"id": got["need"].split(":")[1]})
    check("one thing: its words and where it shows", "Now 3" in json.dumps(one) and "Needs you" in json.dumps(one), one)
    try:
        await screens.render(GAL, "essentials", "told_one", {"id": got["need"].split(":")[1]})
        refused = 0
    except screens.Refused as e:
        refused = e.status
    check("not for Gal", refused == 404)
    where = await screens.render(ROBIN, "essentials", "told_where", {})
    check("the menu: the groups, each kind in its own", [s["title"] for s in where["sections"]] == list(shade.LANES.values())
          and "Train to work" in json.dumps(where["sections"][0]) and "Trips" in json.dumps(where["sections"][1]), where)
    with users.acting_as(ROBIN):
        done = await screens.act(ROBIN, addon="essentials", action="told_move", args={"kind": "watch.1", "lane": "off"})
    where = await screens.render(ROBIN, "essentials", "told_where", {})
    check("moved, with an Undo, and it says where it was", (done.get("undo_id") or done.get("undo")) and "Train to work" in json.dumps(where["sections"][3])
          and "You moved it from Needs you" in json.dumps(where), done)


async def test_api() -> None:
    fresh()
    await tell(ROBIN, "Your train changed platform", text="The 17:59 leaves from platform 3", open="/", tag="watch-1")
    await tell(ROBIN, "Arrived at Work", about="live.travel", lane=shade.KNOW, label="Trips")
    await tell(ROBIN, "Coding session finished", about="live.phone", lane=shade.KNOW, label="Coding sessions", open="/")
    app = web.Application()
    setup_auth(app)
    shade_api.setup(app)
    auth = {u.id: {"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ROBIN, GAL)}
    async with TestClient(TestServer(app)) as client:
        body = await (await client.get("/api/shade", headers=auth[ROBIN.id])).json()
        check("GET /api/shade: the count, what needs them, what is told quietly", body["count"] == 1 == len(body["needs"])
              and len(body["news"]) == 2, body)
        ids = [n["id"] for n in body["news"]]
        r = await client.post("/api/shade/seen", json={"ids": ids}, headers=auth[GAL.id])
        check("another user's ids: none of them", r.status == 200 and (await r.json())["count"] == 0)
        r = await client.post("/api/shade/seen", json={"ids": ids}, headers=auth[ROBIN.id])
        check("seen: both", (await r.json())["count"] == 2)
        r = await client.post("/api/shade/seen", json={"ids": "all"}, headers=auth[ROBIN.id])
        check("ids that are no list: 400", r.status == 400)
        check("signed out: 401", (await client.get("/api/shade")).status == 401)


def fixture() -> None:
    """The state as the phone reads it: a need of each sort, made-up."""
    data = {"at": "2030-01-01T10:00:00+00:00", "count": 5, "needs": [
        {"key": "task:7", "card": "task:7", "title": "Water the plants", "text": "Due 10:00", "open": "/", "tag": "reminder-7",
         "acts": [{"id": "task:7", "action": "done", "label": "Done"}]},
        {"key": "loop:3", "card": "loops", "title": "Answer Maya", "text": "Are you coming on Friday?", "open": "/loops/3", "tag": "answer-3"},
        {"key": "loop:4", "card": "loops", "title": "Call back Gal", "text": "Missed call at 09:40", "open": "/", "phone": "+10000000000"},
        {"key": "note:abc", "card": "note:abc", "title": "Your train changed platform", "text": "The 17:59 leaves from platform 3",
         "open": "/", "tag": "watch-1", "rev": 2, "acts": [{"id": "note:abc@2", "action": "done", "label": "Got it"}]},
        {"key": "notif:n1", "card": "notif:n1", "title": "Reply to Noa", "text": "Chat", "open": "/", "elsewhere": True}],
        "news": [
            {"id": "k1", "rev": 1, "at": "2030-01-01T09:00:00+00:00", "title": "Trains to Oak Street", "text": "19:27 from platform 2, 17 min late", "open": "/chat/watch-1"},
            {"id": "k2", "rev": 2, "at": "2030-01-01T08:00:00+00:00", "title": "Maya: voice message", "text": "I'm leaving now", "open": f"{shade.SCREEN}_one?id=k2"}]}
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    check("the Android app's fixture is this state", json.loads(FIXTURE.read_text()) == data)
    keys = {"key", "card", "live", "title", "text", "open", "tag", "rev", "answer", "phone", "elsewhere", "acts"}
    check("with only the fields a need has", all(set(n) <= keys for n in data["needs"]))


async def main() -> None:
    for test in (test_lanes, test_choice, test_cards, test_settled, test_state, test_whole, test_failed_ends, test_every_kind_can_move, test_reminders, test_screens, test_api):
        await test()
        await shade.drain()
    fixture()


asyncio.run(main())
bad = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
