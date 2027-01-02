"""What Dana says unasked (core/speak.py, core/speak_choices.py, addons/essentials/noticed.py; docs/speak.md).

The rules as a table (``decide``: each rule, and the one before it winning). Then the flows, with an add-on
``probe`` that declares three kinds, for Robin (a paired phone: briefings and a wake) and Gal (Telegram only, no
briefing), who have it, and Maya, who does not: held at night → in the morning's briefing once and not pushed;
no briefing → said at the wake or the first moment; no longer true, or nobody can tell → no message; three held →
one message and one count; the day's number, also with two things at once; a car, a deadline; answers, lowering a
kind, the offer to raise it, each with its Undo; a delivery that reaches nobody; a restart in between (nothing
but the database is kept); the push's data; links and words that are refused or cleaned; the day's line, the
weekly line, the page and the API, per user.

Run: bin/test test_speak
"""

import asyncio
import datetime
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch
from typing import Any, Dict, List, Optional, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("speak_test")
os.environ["API_TOKEN"] = "speak-test-env-token"  # a test value: the first admin's token
os.environ["TIMEZONE"] = "Asia/Jerusalem"
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import (briefing, clock, devices, notify, now as now_screen, screens, signal_history, speak,  # noqa: E402
                  speak_api, speak_choices, speak_store, undo, wake, webpush)
from core.addons import Addon, NowContext, SayKind, store  # noqa: E402
from core.addons import loader, registry  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.speak import Facts, Say, decide  # noqa: E402
from addons.essentials import noticed  # noqa: E402
from addons.phone import push as phone_push  # noqa: E402

FIXTURE = testenv.FIXTURES / "say_push_web.json"  # read by the Android app's tests
results: List[Tuple[str, bool]] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


TRUE: Dict[str, Any] = {}  # key → what still_true answers (True by default; an exception is raised)
probe = Addon("probe", title="Probe", description="Says things", says=(
    SayKind("late", "A refund or delivery is late", level="moment"), SayKind("urgent", "A door is open", level="now"),
    SayKind("news", "A page changed"), SayKind("reply", "An answer is ready", level="now", per_day=4, counted="Prepared answers")))


async def _true(user: Any, key: str, data: Dict[str, Any]) -> Any:
    answer = TRUE.get(key, True)
    if isinstance(answer, Exception):
        raise answer
    return answer

for _name in ("late", "urgent", "news", "reply"):
    probe.still_true(_name)(_true)

ROBIN = users.first_admin()
GAL = users.create("Gal")
MAYA = users.create("Maya")
for _u in (ROBIN, GAL):
    store.connect(_u, "probe")
    for _a in registry.all_addons():
        if _a.says and not _a.everyone and _a.name not in ("probe", "phone") and store.is_connected(_u, _a.name):
            store.disconnect(_u, _a.name)  # only the kinds of this test (and the phone, which the briefing reaches)
phone_push.register(ROBIN, devices.create(ROBIN, "phone", "Robin's phone")[1], "unifiedpush", "https://push.invalid/up/robin")

SENT: List[Tuple[str, notify.Message]] = []
REACHED = {"push": True}


async def fake_send(user: Any, message: notify.Message) -> Dict[str, bool]:
    if message.kind != "shade":  # the state its devices get besides (core/shade.py)
        SENT.append((user.id, message))
    await asyncio.sleep(0)
    return dict(REACHED)

notify.send = fake_send
TZ = clock.get_timezone()
DAY = datetime.datetime.now(TZ).date() + datetime.timedelta(days=1)
_now = [datetime.datetime.combine(DAY, datetime.time(9), tzinfo=TZ)]
clock.now = lambda: _now[0]


def at(hhmm: str, days: int = 0) -> datetime.datetime:
    """The clock set to this time of the test's day (``days`` later)."""
    _now[0] = t(hhmm, days)
    return _now[0]


def t(hhmm: str, days: int = 0) -> datetime.datetime:
    """A time of the test's day; the clock stays."""
    return datetime.datetime.combine(DAY + datetime.timedelta(days=days), datetime.time.fromisoformat(hhmm), tzinfo=TZ)


def fresh(hhmm: str = "09:00") -> datetime.datetime:
    """An empty start at this time."""
    with db.get_db_connection() as conn:
        for table in ("says", "say_kinds", "say_settings", "say_numbers", "signal_history", "wake_log", "briefings", "now_hidden"):
            conn.execute(f"DELETE FROM {table}")  # scoped: a clean start of the test's own database
        conn.execute("DELETE FROM system_marks WHERE key LIKE 'speak:%'")
        conn.commit()
    SENT.clear()
    TRUE.clear()
    REACHED["push"] = True
    return at(hhmm)


def sent(user: Any) -> List[Dict[str, Any]]:
    return [m.data for uid, m in SENT if uid == user.id and m.kind == "notify"]


def rows(user: Any, *states: str) -> List[Dict[str, Any]]:
    return speak_store.listed(user, states=states or speak_store.STATES)


def signal(user: Any, name: str, action: str, when: datetime.datetime, zone: str = "") -> None:
    signal_history.remember(user, name, action, when, zone=zone, source="test")


async def say(user: Any, kind: str = "late", key: str = "k", title: str = "", **more: Any) -> speak.Decision:
    return await speak.say(user, Say(f"probe.{kind}", key, title or f"Thing {key}", **more))


# --- The rules ------------------------------------------------------------------------------

def test_decide() -> None:
    now = at("15:00")
    next_ = at("18:30")
    m = lambda n: now + datetime.timedelta(minutes=n)  # noqa: E731
    table = [
        ("never", dict(level="never", known=True), {}, "dropped", ""),
        ("told before", dict(known=True), dict(until=m(-1)), "dropped", ""),
        ("past until", dict(level="quiet"), dict(until=m(0)), "dropped", ""),
        ("quiet", dict(level="quiet", asleep=True), dict(by=m(5)), "quiet", ""),
        ("no messages wanted", dict(level="now", per_day=0), dict(by=m(5)), "quiet", ""),
        ("past by", dict(level="now"), dict(by=m(-5)), "quiet", ""),
        ("asleep", dict(level="now", asleep=True, driving=True), {}, "held", "morning"),
        ("asleep, by after the morning", dict(asleep=True), dict(by=m(300)), "held", "morning"),
        ("asleep, by before the morning", dict(level="now", asleep=True), dict(by=m(60)), "quiet", ""),
        ("driving", dict(level="now", driving=True), {}, "held", "drive"),
        ("driving, an hour left", dict(level="now", driving=True), dict(by=m(60)), "held", "drive"),
        ("driving, 20 minutes left", dict(driving=True), dict(by=m(20)), "said", "now"),
        ("by before the next moment: one of the day's number", dict(said_today=2, hard_today=3), dict(by=m(60)), "said", "now"),
        ("by before the next moment, number used up", dict(said_today=3), dict(by=m(60)), "said", "deadline"),
        ("the fourth that could not wait after the number", dict(level="now", said_today=6, hard_today=3), dict(by=m(60)), "quiet", ""),
        ("the fourth of six a day", dict(per_day=6, said_today=3), dict(by=m(60)), "said", "now"),
        ("now", dict(level="now", said_today=2), {}, "said", "now"),
        ("now, number used up", dict(level="now", said_today=3), {}, "quiet", ""),
        ("now, number used up, by after the next moment", dict(level="now", said_today=3), dict(by=m(300)), "held", "next"),
        ("moment", dict(said_today=3), {}, "held", "next"),
        ("moment, by after the next one", {}, dict(by=m(300)), "held", "next"),
    ]
    for name, facts, extra, state, moment in table:
        d = decide(Say("probe.late", "k", "T", **extra), Facts(**{"now": now, "level": "moment", "next_moment": next_, **facts}))
        check(f"rule: {name} → {state}" + (f" ({moment})" if moment else ""),
              (d.state, d.moment) == (state, moment) and d.reason, d)


# --- What is refused and cleaned -----------------------------------------------------------------

async def test_declared() -> None:
    fresh()
    for name, make in (("an undeclared kind", lambda: Say("probe.other", "k", "T")),
                       ("another add-on's kind", lambda: Say("nobody.late", "k", "T")),
                       ("a link to another site", lambda: Say("probe.late", "k", "T", link="https://evil.example/x")),
                       ("a link without a scheme but a host", lambda: Say("probe.late", "k", "T", link="//evil.example")),
                       ("a script link", lambda: Say("probe.late", "k", "T", link="javascript:alert(1)")),
                       ("a naive time", lambda: Say("probe.late", "k", "T", by=datetime.datetime(2030, 1, 1))),
                       ("no words", lambda: Say("probe.late", "k", "\u202e\n")),
                       ("data that is not JSON", lambda: Say("probe.late", "k", "T", data={"x": object()}))):
        try:
            await speak.say(ROBIN, make())
            refused = False
        except ValueError:
            refused = True
        check(f"say: {name} raises, nothing kept", refused and not rows(ROBIN))
    await say(ROBIN, "urgent", title="Shop\u202egnp.exe\n\x07 *bold* " + "x" * 300, link="/money")
    d = sent(ROBIN)[0]
    check("others' words: one line, no control or bidi characters, cut, as plain text (no Markdown mode)",
          d["title"].startswith("Shopgnp.exe *bold* xxx") and len(d["title"]) == 120 and SENT[0][1].parse_mode is None, d)
    check("Maya (without the add-on): nothing kept, nothing sent",
          (await say(MAYA, "urgent")).state == "dropped" and not rows(MAYA) and not sent(MAYA))
    try:
        probe.still_true("other")(_true)
        refused = False
    except ValueError:
        refused = True
    bare = SimpleNamespace(says=probe.says, hooks=[h for h in probe.hooks if h.key != "news"])
    check("still_true: only for a declared kind; the loader refuses a kind without one",
          refused and "news" in (loader._check_says(bare) or "") and loader._check_says(probe) is None)


async def test_push() -> None:
    fresh()
    d = await say(ROBIN, "urgent", key="door", title="The door is open", text="Since 08:40", link="/cameras")
    data = sent(ROBIN)[0]
    check("now: said at once; a normal notification with its link and three answers", d.state == "said" and data == {
        "title": "The door is open", "text": "Since 08:40", "tag": f"say-{d.id}", "channel": "messages", "open": "/cameras",
        "say": {"id": d.id, "answers": [{"answer": "useful", "label": "Useful"}, {"answer": "knew", "label": "I knew"},
                                        {"answer": "less", "label": "Less like this"}]}}, data)
    shown = webpush.render("notify", data)
    check("a browser gets the id and two of the answers, and opens the link",
          shown["data"] == {"say": {"id": d.id}} and shown["url"] == "/cameras"
          and [a["action"] for a in shown["actions"]] == ["say:useful", "say:less"], shown)
    seen: List[Dict[str, Any]] = []

    async def capture(user: Any, type_: str, data: Dict[str, Any], **kw: Any) -> bool:
        seen.append(data)
        return True
    real, phone_push.send = phone_push.send, capture
    try:
        from addons.phone import hooks as phone_hooks
        await phone_hooks.push_channel(ROBIN, SENT[0][1])
    finally:
        phone_push.send = real
    check("the phone's event carries the answers and the link too", seen[0]["say"] == data["say"] and seen[0]["open"] == "/cameras", seen)
    shown_once = {"with_link": {**seen[0], "tag": "say-s1", "say": {**seen[0]["say"], "id": "s1"}}}
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(shown_once, ensure_ascii=False, indent=1) + "\n")
    check("fixture: tests/fixtures/say_push_web.json is this push (WRITE_WEB_FIXTURE=1 rewrites it)",
          FIXTURE.exists() and json.loads(FIXTURE.read_text()) == shown_once, shown_once)
    own = notify.Message(text="Own", kind="context_card", data={"minutes": 5})
    await say(ROBIN, "urgent", key="own", message=own)
    m = SENT[-1][1]
    check("a kind's own message is sent as it is, with the answers", (m.kind, m.text, m.data["minutes"]) == ("context_card", "Own", 5)
          and len(m.data["say"]["answers"]) == 3, m)


# --- Waiting --------------------------------------------------------------------------------------

async def test_night_briefing() -> None:
    fresh("23:30")
    d = await say(ROBIN, key="refund", title="A refund is late", data={"id": 7})
    check("at night: held for the morning, not sent", (d.state, d.moment) == ("held", "morning") and not SENT, d)
    check("the same thing again: left out, once in the list", (await say(ROBIN, key="refund")).state == "dropped"
          and len(rows(ROBIN)) == 1)
    await say(ROBIN, "news", key="page", title="A page changed its price")
    at("03:00", 1)
    await speak.tick(ROBIN)
    now = at("07:10", 1)
    await speak.tick(ROBIN)
    check("before the wake: nothing", not SENT)
    await wake._fire_wake(ROBIN, now.date().isoformat(), "test")
    b = briefing.get_today(ROBIN)
    pushed = [m for _, m in SENT]
    check("the wake: one push, the briefing, saying it word for word first and the quiet one last",
          [m.kind for m in pushed] == ["briefing"] and b["points"][0] == "A refund is late"
          and b["points"][-1] == "Also noticed: A page changed its price", (pushed, b and b["points"]))
    check("its points say what they are about", b["about"][0] == {"section": "noticed", "id": d.id}
          and b["about"][-1] == {"section": "noticed", "id": ""}, b["about"])
    at("07:11", 1)
    await speak.tick(ROBIN)
    at("12:30", 1)
    await speak.tick(ROBIN)
    row = rows(ROBIN, "said")[0]
    check("told once: said by the briefing, not pushed again, the quiet one seen, and not one of the day's messages",
          len(SENT) == 1 and (row["moment"], bool(row["seen_at"])) == ("briefing", True) and rows(ROBIN, "quiet")[0]["seen_at"]
          and speak_store.counts(db.get_db_connection(), ROBIN, speak._day_start(_now[0])) == (0, 0), rows(ROBIN))
    again = await briefing.build_and_store(ROBIN, "manual")
    check("made again, the briefing says the same", again["points"][0] == "A refund is late", again["points"])
    prompt = briefing.briefing_prompt(await briefing.gather(ROBIN), ROBIN)
    check("its words never reach the model", "refund" not in prompt and "noticed" not in prompt)
    at("06:59", 2)
    tomorrow = await briefing.gather(ROBIN)
    check("nor tomorrow's", "refund" not in briefing.briefing_prompt(tomorrow, ROBIN))
    at("07:00", 2)
    await wake._fire_wake(ROBIN, _now[0].date().isoformat(), "test")
    check("the next morning says neither again", not any("refund" in p or "noticed" in p for p in briefing.get_today(ROBIN)["points"]))


async def test_night_without_briefing() -> None:
    fresh("23:30")
    REACHED["push"] = False
    await say(ROBIN, key="r", title="A refund is late")
    now = at("07:00", 1)
    await wake._fire_wake(ROBIN, now.date().isoformat(), "test")
    await speak.tick(ROBIN)
    check("a briefing that reached nobody told nothing: it still waits", [r["state"] for r in rows(ROBIN)] == ["held"]
          and briefing.get_today(ROBIN)["delivered_at"] is None)
    REACHED["push"] = True
    SENT.clear()
    at("12:30", 1)
    await speak.tick(ROBIN)
    check("then it is said at the first moment", [d["title"] for d in sent(ROBIN)] == ["A refund is late"])
    fresh("23:30")
    await say(GAL, key="g", title="Gal's delivery is late")
    at("08:30", 1)
    await speak.tick(GAL)
    check("no briefing for Gal: nothing in the morning before a moment", not SENT)
    await noticed.up(GAL, {})
    check("no briefing for Gal: said when they wake", [d["title"] for d in sent(GAL)] == ["Gal's delivery is late"] and not sent(ROBIN))


async def test_moments() -> None:
    fresh("16:00")
    for k in ("a", "b", "c"):
        check(f"{k} waits", (await say(ROBIN, key=k)).state == "held")
    await say(GAL, key="a", title="Gal's own")
    signal(ROBIN, "location", "arrive", at("17:00"), zone="home")
    at("17:03")
    await speak.tick(ROBIN)
    check("just home: not yet", not SENT)
    at("17:05")
    await asyncio.gather(speak.tick(ROBIN), speak.tick(ROBIN))
    got = sent(ROBIN)
    check("home: three things in one message, once, though two events came together", len(got) == 1 and got[0]["title"] == "3 things"
          and got[0]["text"].splitlines() == ["• Thing a", "• Thing b", "• Thing c"] and "say" not in got[0], got)
    check("counted once; Gal's waits for Gal", speak_store.counts(db.get_db_connection(), ROBIN, speak._day_start(_now[0])) == (1, 0)
          and rows(GAL)[0]["state"] == "held" and not sent(GAL))
    await say(ROBIN, key="d")
    at("17:10")
    await speak.tick(ROBIN)
    check("something new does not use the same homecoming", len(sent(ROBIN)) == 1)
    at("18:31")
    await speak.tick(ROBIN)
    await speak.tick(GAL)
    check("evening: the rest, for each their own", sent(ROBIN)[-1]["title"] == "Thing d" and [d["title"] for d in sent(GAL)] == ["Gal's own"])


async def test_counted_apart() -> None:
    def titles() -> List[str]:
        return [d["title"] for d in sent(ROBIN)]
    fresh("10:00")
    for i in range(3):
        await say(ROBIN, "urgent", key=f"u{i}")
    got = [(await say(ROBIN, "reply", key=f"r{i}")).state for i in range(5)]
    check("a kind counted by itself is told though the day's messages are used up, up to its own number", got == ["said"] * 4 + ["quiet"], got)
    fresh("10:00")
    for i in range(4):
        await say(ROBIN, "reply", key=f"r{i}")
    check("… and takes none of the messages", [(await say(ROBIN, "urgent", key=f"u{i}")).state for i in range(4)] == ["said"] * 3 + ["quiet"])
    fresh("16:00")
    signal(ROBIN, "car", "enter", t("15:50"))
    for k in ("r1", "r2"):
        await say(ROBIN, "reply", key=k)
    for k in ("a", "b"):
        await say(ROBIN, key=k)
    signal(ROBIN, "car", "leave", at("16:10"))
    await speak.tick(ROBIN)
    check("parked: each of them by itself, the rest together", titles() == ["Thing r1", "Thing r2", "2 things"], titles())
    fresh("02:00")
    held = await say(ROBIN, "reply", key="night")
    await say(ROBIN, key="other")
    at("07:30")
    with patch.object(speak.briefing, "composing", lambda user: True):
        await wake._fire_wake(ROBIN, _now[0].date().isoformat(), "test")
    SENT.clear()
    first = (await speak.for_briefing(ROBIN) or {}).get("first")
    await speak.tick(ROBIN)
    check("it came at night: not a line of the briefing, a message of its own once they are up", held.moment == "morning" and first == ["Thing other"]
          and titles() == ["Thing night"], (held, first, titles()))
    for during in (False, True):
        fresh("23:30")
        await say(ROBIN, "late", "k1")
        at("07:10", 1)

        async def nobody(user: Any, message: notify.Message) -> Dict[str, bool]:
            if message.kind == "briefing" and during:
                await speak.tick(user)  # the every-minute look, while the push is under way
            return {"push": False}

        with patch.object(notify, "send", nobody):
            await wake._fire_wake(ROBIN, _now[0].date().isoformat(), "test")
        check(f"a briefing that reached nobody told nothing (a tick during its push: {during})",
              [r["state"] for r in rows(ROBIN)] == ["held"] and not briefing.composing(ROBIN), rows(ROBIN))
    fresh("10:00")
    undone = speak_choices.choose(ROBIN, {}, {"probe.reply": 1, "urgent": 0})
    check("both numbers are the user's to choose", [(await say(ROBIN, "reply", key=k)).state for k in "ab"] == ["said", "quiet"]
          and {n["name"]: n["value"] for n in speak_choices.numbers(ROBIN)} == {"probe.reply": 1, "messages": 3, "urgent": 0, "phone.answer_ready": 10, "phone.loop_done": 20, "phone.call_suggestions": 20}
          and {n["name"]: n["value"] for n in speak_choices.numbers(GAL)}["probe.reply"] == 4, speak_choices.numbers(ROBIN))
    await undo.run(undone)
    check("… with an Undo", {n["name"]: n["value"] for n in speak_choices.numbers(ROBIN)}["probe.reply"] == 4)
    how = await screens.render(ROBIN, "essentials", "noticed_how", {})
    form = how["sections"][0]["form"]
    boxes = {i["label"]: i["name"] for i in form["inputs"]}
    with users.acting_as(ROBIN):
        await screens.act(ROBIN, addon="essentials", action="say_number", args={boxes["Prepared answers"]: "7", boxes["Other messages"]: 12})
        refused = []
        for args in ({boxes["Other messages"]: 51}, {boxes["Other messages"]: "many"}, {}):
            try:
                await screens.act(ROBIN, addon="essentials", action="say_number", args=args)
            except screens.Refused as e:
                refused.append(e.status)
    check("the screen sets them, and refuses what is no number of 0 to 50", refused == [400] * 3
          and {n["name"]: n["value"] for n in speak_choices.numbers(ROBIN)}["messages"] == 12, (refused, speak_choices.numbers(ROBIN)))


async def test_still_true() -> None:
    fresh("11:00")
    for k, answer in (("gone", False), ("broken", RuntimeError("no source")), ("silent", None), ("true", True)):
        TRUE[k] = answer
        await say(ROBIN, key=k)
    at("12:30")
    await speak.tick(ROBIN)
    check("only what still holds is said", [d["title"] for d in sent(ROBIN)] == ["Thing true"])
    check("no longer true: left out; nobody could tell: only shown", {r["key"]: r["state"] for r in rows(ROBIN)}
          == {"gone": "dropped", "broken": "quiet", "silent": "quiet", "true": "said"}, rows(ROBIN))
    at("18:30")
    await speak.tick(ROBIN)
    check("and never later", len(SENT) == 1)


async def test_drive_and_deadline() -> None:
    fresh("16:00")
    signal(ROBIN, "car", "enter", t("15:50"))
    check("driving: even a kind said at once waits", (await say(ROBIN, "urgent", key="u")).moment == "drive")
    await say(ROBIN, key="soon", by=t("16:40"))
    at("16:10")
    await say(ROBIN, key="soon2", by=t("16:50"))
    await speak.tick(ROBIN)
    check("nothing while it can wait", not SENT)
    at("16:25")
    await speak.tick(ROBIN)
    check("20 minutes left: said in the car, alone", [d["title"] for d in sent(ROBIN)] == ["Thing soon"])
    signal(ROBIN, "car", "leave", at("16:28"))
    await noticed.parked(ROBIN, {"action": "leave"})
    check("parked: the rest at once", sent(ROBIN)[-1]["title"] == "2 things", sent(ROBIN))
    fresh("15:00")
    for k in "1234567":
        await say(ROBIN, key=k, by=t("16:00"))
        at("15:01")
    check("what cannot wait uses the day's number, then three more; the next is only shown", len(SENT) == 6
          and [r["key"] for r in rows(ROBIN, "quiet")] == ["7"])
    fresh("09:00")
    for k in "123":
        await say(ROBIN, "urgent", key=k)
    for n, (start, stop) in enumerate((("09:30", "09:40"), ("10:20", "10:30"), ("11:10", "11:20"), ("13:00", "13:10"))):
        signal(ROBIN, "car", "enter", at(start))
        await say(ROBIN, key=f"d{n}", by=at(start) + datetime.timedelta(minutes=50))
        signal(ROBIN, "car", "leave", at(stop))
        await speak.tick(ROBIN)
    at("13:30")
    await say(ROBIN, key="late", by=t("14:30"))
    check("… also when they were said at a moment (the end of a drive), not at once", len(SENT) == 6
          and speak_store.counts(db.get_db_connection(), ROBIN, speak._day_start(_now[0])) == (6, 3)
          and {r["key"] for r in rows(ROBIN, "quiet")} == {"d3", "late"}, (len(SENT), [(r["key"], r["state"], r["moment"]) for r in rows(ROBIN)]))
    fresh("16:00")
    await say(ROBIN, key="v", until=t("18:00"))
    await say(ROBIN, key="w", by=t("18:29", 1), until=t("20:00", 1))
    at("18:30")
    check("until passed before the moment: left out", await speak.tick(ROBIN) == 1 and sent(ROBIN)[0]["title"] == "Thing w"
          and rows(ROBIN, "dropped")[0]["key"] == "v")


async def test_number() -> None:
    fresh("10:00")
    got = await asyncio.gather(*(say(ROBIN, "urgent", key=str(i)) for i in range(6)))
    check("six at once: three said, three only shown", sorted(d.state for d in got) == ["quiet"] * 3 + ["said"] * 3 and len(SENT) == 3)
    twins = await asyncio.gather(*(say(GAL, "urgent", key="twin") for _ in range(2)))
    check("the same thing twice at once: said once", sorted(d.state for d in twins) == ["dropped", "said"] and len(sent(GAL)) == 1)
    SENT[:] = [s for s in SENT if s[0] == ROBIN.id]
    await say(ROBIN, key="later1")
    at("12:30")
    await speak.tick(ROBIN)
    check("the number used up: what waits gets one more moment", len(SENT) == 3 and rows(ROBIN, "held")[0]["moment"] == "last")
    at("18:30")
    await speak.tick(ROBIN)
    check("a second moment past: only shown", len(SENT) == 3 and not rows(ROBIN, "held"))
    fresh("08:30")
    for i in range(3):
        await say(ROBIN, "urgent", key=str(i))
    await say(ROBIN, "urgent", key="now", by=t("22:30"))
    await say(ROBIN, key="moment", by=t("22:40"))
    await say(ROBIN, key="none")
    at("12:30")
    await speak.tick(ROBIN)
    waits = {r["key"] for r in rows(ROBIN, "held")}
    at("18:30")
    moments = len(SENT)
    await speak.tick(ROBIN)
    check("the number used up, with a time it must be known by: no moment makes it quiet, and it is said when no other comes before",
          waits == {"now", "moment", "none"} and moments == 3 and len(SENT) == 4 and SENT[-1][1].data["title"] == "2 things"
          and [r["key"] for r in rows(ROBIN, "quiet")] == ["none"], (waits, [m.data["title"] for _, m in SENT], rows(ROBIN, "quiet")))
    fresh("08:30")
    for i in range(3):
        await say(ROBIN, "urgent", key=str(i))
    await say(ROBIN, "urgent", key="tomorrow", by=t("16:00", 1))
    for hour, day in (("12:30", 0), ("18:30", 0)):
        at(hour, day)
        await speak.tick(ROBIN)
    check("one for tomorrow outlives both of today's moments", [r["key"] for r in rows(ROBIN, "held")] == ["tomorrow"] and len(SENT) == 3)
    at("12:30", 1)
    await speak.tick(ROBIN)
    check("and is said the next day", len(SENT) == 4)
    fresh("10:00")
    for i in range(3):
        await say(ROBIN, "urgent", key=str(i))
    at("03:59", 1)
    check("until 04:00 it is the same day", speak_store.counts(db.get_db_connection(), ROBIN, speak._day_start(_now[0]))[0] == 3)
    at("08:00", 1)
    check("a new day", (await say(ROBIN, "urgent", key="new")).state == "said")
    speak_choices.choose(ROBIN, {}, {"messages": 0})
    check("0 a day: everything only shown, for Robin alone", (await say(ROBIN, "urgent", key="none")).state == "quiet"
          and (await say(GAL, "urgent", key="none")).state == "said")


async def test_briefing_begins() -> None:
    """A briefing begins to be written while a moment asks whether what waits still holds: only one of them says it."""
    fresh("09:00")
    await say(ROBIN, key="k")
    lock = briefing._build_locks.setdefault(ROBIN.id, asyncio.Lock())
    hook = next(h for h in probe.hooks if h.kind == "still_true" and h.key == "late")

    async def begins(user: Any, key: str, data: Dict[str, Any]) -> bool:
        await lock.acquire()
        return True
    object.__setattr__(hook, "func", begins)
    at("12:30")
    try:
        said = await speak.tick(ROBIN)
    finally:
        object.__setattr__(hook, "func", _true)
        lock.release()
    check("a briefing began meanwhile: the moment leaves it to the briefing", said == 0 and not SENT and rows(ROBIN)[0]["state"] == "held", SENT)


async def test_restart() -> None:
    fresh("16:00")
    await say(ROBIN, key="kept", data={"id": 9}, message=notify.Message(text="Own words", kind="notify", data={"title": "Own"}))
    asked: List[Any] = []

    async def remember(user: Any, key: str, data: Dict[str, Any]) -> bool:
        asked.append((user.id, key, data))
        return True
    hook = next(h for h in probe.hooks if h.kind == "still_true" and h.key == "late")
    object.__setattr__(hook, "func", remember)
    code = ("import asyncio, sys; sys.path[:0] = ['.']\nfrom core.db import get_db_connection\n"
            "print(get_db_connection().execute(\"SELECT count(*) FROM says WHERE state = 'held'\").fetchone()[0])")
    out = await (await asyncio.create_subprocess_exec(sys.executable, "-c", code, cwd=testenv.SERVER, stdout=-1)).communicate()
    briefing._build_locks.clear()
    wake._active.clear()
    at("18:30")
    await speak.tick(ROBIN)
    object.__setattr__(hook, "func", _true)
    check("after a restart: read from the database, asked by its name with its data, its own message sent",
          out[0].strip() == b"1" and asked == [(ROBIN.id, "kept", {"id": 9})] and SENT[0][1].text == "Own words", (out, asked, SENT))
    check("the evening is not used twice", await speak.tick(ROBIN) == 0 and not speak_store.claim(ROBIN, "evening", DAY.isoformat()))


def test_removed_user() -> None:
    fresh("16:00")
    noa, other = users.create("Noa"), users.create("Tal")
    for user in (noa, other):
        speak_store.claim(user, "evening", DAY.isoformat())
        with db.get_db_connection() as conn:
            for key in (f"calendar:{user.id}", f"push:{user.id}"):
                conn.execute("INSERT INTO system_marks (key, last_at, ok) VALUES (?, ?, 1)", (key, DAY.isoformat()))
            conn.commit()

    def marks(user: Any) -> List[str]:
        with db.get_db_connection() as conn:
            return sorted(r[0] for r in conn.execute("SELECT key FROM system_marks WHERE instr(key, ?) > 0", (user.id,)))
    users.remove(noa.id)
    check("a user removed takes their marks along, nobody else's", marks(noa) == [] and len(marks(other)) == 3, (marks(noa), marks(other)))
    with db.get_db_connection() as conn:
        jobs = conn.execute("SELECT COUNT(*) FROM system_marks WHERE key = 'addons:first_admin_defaults'").fetchone()[0]
    check("the server's own marks stay", jobs == 1, jobs)
    users.remove(other.id)


async def test_unreached() -> None:
    fresh("10:00")
    REACHED["push"] = False
    d = await say(ROBIN, "urgent", key="x")
    check("no channel delivered: only shown, not one of the day's", d.state == "quiet" and rows(ROBIN)[0]["state"] == "quiet"
          and speak_store.counts(db.get_db_connection(), ROBIN, speak._day_start(_now[0]))[0] == 0, d)
    check("and not tried again", (await say(ROBIN, "urgent", key="x")).state == "dropped" and len(SENT) == 1)


# --- Answers -----------------------------------------------------------------------------------------

def level(user: Any, kind: str) -> str:
    return next(k["level"] for k in speak_choices.choices(user)[1] if k["kind"] == kind)


async def test_answers() -> None:
    fresh("10:00")
    speak_choices.choose(ROBIN, {}, {"messages": 6})
    ids = [(await say(ROBIN, "urgent", key=str(i))).id for i in range(4)]
    with users.acting_as(ROBIN):
        speak_choices.answer(ROBIN, ids[0], "knew")
        at("10:01")
        check("one that was known changes nothing", level(ROBIN, "probe.urgent") == "now")
        second = speak_choices.answer(ROBIN, ids[1], "knew")
        why = next(k["why"] for k in speak_choices.choices(ROBIN)[1] if k["kind"] == "probe.urgent")
        check("two in a row lower it one level, and the page says why", level(ROBIN, "probe.urgent") == "moment" and why, second)
        await undo.run(second["undo_id"])
        row = next(r for r in rows(ROBIN) if r["id"] == ids[1])
        check("Undo: the answer and the level are back", level(ROBIN, "probe.urgent") == "now" and row["answer"] is None and not row["seen_at"])
        speak_choices.answer(ROBIN, ids[1], "useful")
        at("10:02")
        speak_choices.answer(ROBIN, ids[2], "knew")
        check("a useful one in between: nothing lowered", level(ROBIN, "probe.urgent") == "now")
        less = speak_choices.answer(ROBIN, ids[3], "less")
        check("less like this: quiet from now on, for Robin alone", level(ROBIN, "probe.urgent") == "quiet"
              and level(GAL, "probe.urgent") == "now" and (await say(ROBIN, "urgent", key="q")).state == "quiet", less)
        await undo.run(less["undo_id"])
        opened = speak_choices.answer(ROBIN, ids[0], "open")
        check("opening it is no opinion and keeps the answer", "undo_id" not in opened
              and next(r for r in rows(ROBIN) if r["id"] == ids[0])["answer"] == "knew")
        later = speak_choices.answer(ROBIN, ids[2], "later")
        at("12:30")
        await speak.tick(ROBIN)
        check("later: said once more at the next moment", [m.data["title"] for _, m in SENT].count("Thing 2") == 2, later)
        again = next(r for r in rows(ROBIN, "said") if r["key"] == "2" and r["id"] != ids[2])
        try:
            speak_choices.answer(ROBIN, again["id"], "later")
            refused = False
        except speak_choices.Refused:
            refused = True
        check("but only once", refused)
        fresh("10:00")
        first = await say(ROBIN, "urgent", key="u")
        await undo.run(speak_choices.answer(ROBIN, first.id, "later")["undo_id"])
        check("Undo of later: it no longer waits", not rows(ROBIN, "held"))


async def test_offer() -> None:
    fresh("10:00")
    ctx = NowContext(now=_now[0], hidden={}, since=None)
    with users.acting_as(ROBIN):
        for i, given in enumerate(("useful", "useful", "knew", "useful", "useful")):
            speak_choices.answer(ROBIN, (await say(ROBIN, "news", key=str(i))).id, given)
            at(f"10:0{i + 1}")
        check("four useful: no offer", not noticed.say_more_cards(ROBIN, ctx))
        speak_choices.answer(ROBIN, (await say(ROBIN, "news", key="5")).id, "useful")
        cards = noticed.say_more_cards(ROBIN, ctx)
        check("five of the last seven: a card asks, the level stays quiet; none for Gal", len(cards) == 1 and cards[0].can_wait
              and level(ROBIN, "probe.news") == "quiet" and not noticed.say_more_cards(GAL, ctx), cards)
        done = await now_screen.act(ROBIN, cards[0].id, "moment", {})
        check("yes: at a good moment from now on, and the card goes", level(ROBIN, "probe.news") == "moment"
              and not noticed.say_more_cards(ROBIN, ctx), done)
        await undo.run(done["undo_id"])
        check("Undo: quiet again", level(ROBIN, "probe.news") == "quiet")


# --- Where it shows --------------------------------------------------------------------------------------

async def test_surfaces() -> None:
    fresh("10:00")
    said = await say(ROBIN, "urgent", key="s", title="A door is open", link="/cameras")
    await say(ROBIN, "news", key="n", title="A page changed", text="Now 12")
    await say(ROBIN, key="h", title="Still waiting")
    at("10:05")
    screen = await now_screen.build(ROBIN)
    e = screen["line"]["earlier"]
    entry = next(x for x in e["entries"] if x["title"] == "A door is open")
    check("the day's line: what was told and shown, with the answers, one of them as the single act, and its link",
          e["summary"] == "Dana noticed 2 things" and [x["kind"] for x in e["entries"]] == ["noticed"] * 2
          and [a["action"] for a in entry["answers"]] == ["useful", "knew", "less"] and entry["act"]["action"] == "less"
          and entry["open"] == "/cameras", e)
    with users.acting_as(ROBIN):
        done = await now_screen.act(ROBIN, entry["answers"][0]["id"], "useful", {})
    entry = next(x for x in (await now_screen.build(ROBIN))["line"]["earlier"]["entries"] if x["title"] == "A door is open")
    check("answered there: no buttons any more, it says so", done["ok"] and "answers" not in entry and "act" not in entry
          and entry["note"].startswith("Useful"), entry)
    page = await screens.render(ROBIN, "essentials", "noticed", {})
    text = json.dumps(page, ensure_ascii=False)
    probes = {k.label for k in probe.says}
    how = await screens.render(ROBIN, "essentials", "noticed_how", {})
    inputs = [i for s in how["sections"] if s.get("form") for i in s["form"]["inputs"] if i["label"] in probes]
    check("the page: waiting, told, quiet, each with why; on its own page a choice for each kind",
          [s.get("title") for s in page["sections"]][:3] == ["Waiting", "Told you", "Shown quietly"]
          and "Waits for a good moment" in text and [i["value"] for i in inputs] == ["moment", "now", "quiet", "now"], page)
    with users.acting_as(ROBIN):
        await screens.act(ROBIN, addon="essentials", action="say_levels", args={i["name"]: "never" for i in inputs[:1]})
    check("chosen on the page: never", level(ROBIN, "probe.late") == "never" and (await say(ROBIN, key="z")).state == "dropped")
    changed = next(s for s in (await screens.render(ROBIN, "essentials", "noticed", {}))["sections"] if s.get("title") == "Changed")
    back = next(r for r in changed["rows"] if "Never now" in r["text"])["trailing"]["action"]
    with users.acting_as(ROBIN):
        await screens.act(ROBIN, addon="essentials", action=back["action"], args=back["args"])
    left = [r for s in (await screens.render(ROBIN, "essentials", "noticed", {}))["sections"] if s.get("title") == "Changed" for r in s["rows"]]
    check("what changed is put back where it started, and is no change any more",
          level(ROBIN, "probe.late") == "moment" and not any("Never now" in r["text"] for r in left), left)
    check("and it lists what was left out", any(s.get("title") == "Left out" for s in (await screens.render(ROBIN, "essentials", "noticed", {}))["sections"]))
    one = await screens.render(ROBIN, "essentials", "noticed_one", {"id": said.id})
    check("one thing's own screen opens what it is about", one["title"] == "A door is open" and one["primary"]["link"] == "/cameras", one)
    try:
        await screens.render(GAL, "essentials", "noticed_one", {"id": said.id})
        refused = 0
    except screens.Refused as x:
        refused = x.status
    check("not for Gal", refused == 404)
    app = web.Application()
    setup_auth(app)
    speak_api.setup(app)
    auth = {u.id: {"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ROBIN, GAL)}
    quiet = rows(ROBIN, "quiet")[0]["id"]
    async with TestClient(TestServer(app)) as client:
        async def post(u: Any, i: str, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
            r = await client.post(f"/api/says/{i}", json=body, headers=auth[u.id])
            return r.status, await r.json()
        check("POST /api/says/{id}: another user's is not there", (await post(GAL, quiet, {"answer": "useful"}))[0] == 404)
        check("an unknown answer: 400", (await post(ROBIN, quiet, {"answer": "great"}))[0] == 400)
        status, body = await post(ROBIN, quiet, {"answer": "useful"})
        check("an answer: ok, words, an undo", status == 200 and body["ok"] and body["message"] and body["undo_id"], body)
        check("signed out: 401", (await client.post(f"/api/says/{quiet}", json={"answer": "useful"})).status == 401)


async def main() -> None:
    test_decide()
    test_removed_user()
    for test in (test_declared, test_push, test_night_briefing, test_night_without_briefing, test_moments, test_counted_apart, test_still_true,
                 test_drive_and_deadline, test_number, test_briefing_begins, test_restart, test_unreached, test_answers, test_offer, test_surfaces):
        await test()


asyncio.run(main())
bad = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
