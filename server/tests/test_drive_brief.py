"""The start of a drive (core/aloud.py, addons/essentials/drive_brief.py) with a scripted model: at most three things, those of one
event together; one language, checked and corrected once, else silence; not said again on the next drive; the user's choice; what
"catch me up" gets in the car; the payload the phone reads.
Run: bin/test test_drive_brief  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/car_start_web.json)
"""
import asyncio
import datetime
import json
import os
import sys
from typing import Any, List
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("drive_brief_test")

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import aloud, clock, db, llm, speak_choices, users  # noqa: E402
from core.addons import Addon, store as addon_store  # noqa: E402
from core.aloud import Fact  # noqa: E402
from core.auth import setup_auth  # noqa: E402
import addons  # noqa: E402,F401 — registers every addon
from addons.essentials import api, drive_brief  # noqa: E402
from addons.phone import loops  # noqa: E402
from addons.phone.parties import Party  # noqa: E402

db.migrate()
users.bootstrap()
ROBIN = users.update(users.first_admin().id, languages="he,en")
FIXTURE = testenv.FIXTURES / "car_start_web.json"  # read by the Android app's tests
GOOD = "ארוחת ערב עם גל בשמונה וחצי. נועה שואלת אם תביאו יין."
results: List[bool] = []
PROMPTS: List[str] = []
SCRIPT: List[Any] = []
FACTS: List[Fact] = []
NOW = [clock.now().replace(hour=18, minute=0, second=0, microsecond=0)]

lab = Addon("lab", title="Lab", description="made up")


@lab.provide("drive_facts")
def lab_facts(user: Any, now: datetime.datetime) -> List[Fact]:
    return list(FACTS)


broken = Addon("broken", title="Broken", description="made up")


@broken.provide("drive_facts")
async def lab_breaks(user: Any, now: datetime.datetime) -> List[Fact]:
    raise RuntimeError("not today")


def check(name: str, ok: Any, detail: Any = "") -> None:
    results.append(bool(ok))
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"))


async def model(prompt: str, schema: Any, **_: Any) -> Any:
    PROMPTS.append(prompt)
    got = SCRIPT.pop(0) if SCRIPT else GOOD
    if isinstance(got, Exception):
        raise got
    return {"say": got}


async def main() -> None:
    addon_store.connect(ROBIN, "lab")
    addon_store.connect(ROBIN, "broken")
    check("what a voice stumbles on: digits, another alphabet, marks, length", all(aloud.wrong(t, "he") for t in
          ("ארוחה ב-20:30", "פגישת daily של הצוות", "• נועה", "מילה " * 60, "")) and not aloud.wrong(GOOD, "he") and not aloud.wrong("Dinner at eight", "en"))
    minutes = datetime.timedelta(minutes=1)
    check("one way to say when: how far while it is near, else the hour", [aloud.when(NOW[0] + n * minutes, NOW[0]) for n in (4, 22, 58, 76, 91, 107, 180)]
          == ["in 4 minutes", "in 20 minutes", "in an hour", "in an hour and a quarter", "in an hour and a half", "in an hour and three quarters", "at 21:00"])
    FACTS[:] = [Fact("loop:1", "Noa waits: are you bringing the cake?", 20), Fact("event:1", "At 20:30: “Dinner with Gal”", 10),
                Fact("task:1", "A reminder: water", 30), Fact("event:1", "The way takes about 25 minutes", 11), Fact("task:2", "A fourth thing", 40)]

    first = await drive_brief.at_start(ROBIN)
    said = PROMPTS[-1]
    check("a drive starts: said aloud, in their language", first == {"say": GOOD, "aloud": True} and "Say it in Hebrew" in said, first)
    check("three things at most, an event with its way, the most important first; one add-on failing stops nothing",
          said.index("Dinner with Gal") < said.index("25 minutes") < said.index("bringing the cake") and "A fourth thing" not in said)
    check("others' words are framed, clock times as they are said", "UNTRUSTED" in said and "At 8:30 PM: “Dinner" in said and "20:30" not in said)

    FACTS.pop()
    PROMPTS.clear()
    check("the next drive, minutes later: nothing new, no model", (await drive_brief.at_start(ROBIN))["say"] == "" and not PROMPTS)
    FACTS.append(Fact("loop:2", "Maya called and was not answered", 20))
    await drive_brief.at_start(ROBIN)
    check("something new since: only that", "Maya" in PROMPTS[-1] and "bringing the cake" not in PROMPTS[-1])
    asked = await drive_brief.when_asked(ROBIN)
    check("asked: also what was said already, only the words to say", asked == {"say": GOOD} and "bringing the cake" in PROMPTS[-1], asked)
    SCRIPT[:] = ["Daily", "Daily"]
    asked = await drive_brief.when_asked(ROBIN)
    check("asked and not worded: the facts themselves", any("bringing the cake" in f for f in asked.get("about", [])) and "say" not in asked, asked)
    NOW[0] += datetime.timedelta(hours=5)

    PROMPTS.clear()
    SCRIPT[:] = ["Daily ב-11:00", GOOD]
    check("a mixed text is written again, told what is wrong", (await drive_brief.at_start(ROBIN))["say"] == GOOD and "can't be said" in PROMPTS[-1] and len(PROMPTS) == 2)
    NOW[0] += datetime.timedelta(hours=5)
    SCRIPT[:] = ["Daily", "Daily"]
    check("mixed twice: silence, and the next drive tries again", (await drive_brief.at_start(ROBIN))["say"] == "" and (await drive_brief.at_start(ROBIN))["say"] == GOOD)
    NOW[0] += datetime.timedelta(hours=5)
    SCRIPT[:] = [RuntimeError("down")]
    check("no model: silence", (await drive_brief.at_start(ROBIN))["say"] == "")

    speak_choices.choose(ROBIN, {drive_brief.KIND: "quiet"})
    check("shown, not said, when they chose so", await drive_brief.at_start(ROBIN) == {"say": GOOD, "aloud": False})
    speak_choices.choose(ROBIN, {drive_brief.KIND: "never"})
    NOW[0] += datetime.timedelta(hours=5)
    PROMPTS.clear()
    check("never: nothing is even gathered", await drive_brief.at_start(ROBIN) == {"say": "", "aloud": False} and not PROMPTS)
    speak_choices.choose(ROBIN, {drive_brief.KIND: "now"})

    FACTS.clear()
    addon_store.connect(ROBIN, "phone")
    for n, (who, source, hours) in enumerate([("Noa Levi", "chat", 1), ("Noa Levi", "missed_call", 2), ("Maya", "missed_call", 3), ("Gal", "chat", 30)]):
        at = NOW[0] - datetime.timedelta(hours=hours)
        with patch.object(loops, "_fresh", lambda *_: True):
            loops.open_loop(ROBIN, direction="waiting_on_me", source=source, source_id=f"n{n}", source_key=f"k{n}", who=Party(who, who.casefold()),
                            title=f"Reply to {who}", detail="Are you bringing the cake?" if source == "chat" else "", opened_at=at, now=at, show_after=datetime.timedelta(minutes=15))
    found = [f.text for f in await drive_brief.facts(ROBIN, NOW[0])]
    check("who waits: the last ones, each person once, yesterday's not", len(found) == 2 and "bringing the cake" in found[0] and "Maya called 3 hours ago" in found[1], found)

    app = web.Application()
    setup_auth(app)
    api.setup(app)
    async with TestClient(TestServer(app)) as client:
        check("the route needs a user", (await client.post("/api/car/start")).status == 401)
        r = await client.post("/api/car/start", headers={"Authorization": f"Bearer {users.issue_token(ROBIN.id, 'test')[0]}"})
        wire = await r.json()
    if os.getenv("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(wire, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    check("the phone's fixture is what the server sends", json.loads(FIXTURE.read_text(encoding="utf-8")) == wire, wire)


if __name__ == "__main__":
    with patch.object(llm, "complete_json", model), patch.object(clock, "now", lambda: NOW[0]), \
            patch("core.checks._utc_iso", lambda: NOW[0].astimezone(datetime.timezone.utc).isoformat(timespec="seconds")):
        asyncio.run(main())
    print(f"\n{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)
