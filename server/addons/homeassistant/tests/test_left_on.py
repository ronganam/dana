"""What was left on at home (addons/homeassistant/left_on.py): told once after the last one left and the wait, only what is still on and was then; turned off with one press; gone when all is off or somebody is home; what may stay on; two users.

Run: bin/test test_left_on  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/left_on_push_web.json)
"""

import asyncio
import datetime
import json
import os
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("left_on_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import cards, clock, context_chats, notify, now as now_screen, signal_history, speak, undo, zones  # noqa: E402
from core.addons import store  # noqa: E402
from core.db import connection  # noqa: E402
from addons.homeassistant import client, home_map, left_on  # noqa: E402
from addons.homeassistant.config import ADDON  # noqa: E402
from testfakes import FakeHA  # noqa: E402

FIXTURE = testenv.FIXTURES / "left_on_push_web.json"
results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


ROBIN = users.first_admin()
GAL = users.create("Gal")
MINUTE = datetime.timedelta(minutes=1)
START = clock.now().replace(hour=9, minute=0, second=0, microsecond=0)
_now = [START]
clock.now = lambda: _now[0]
TOLD: List[Tuple[str, notify.Message]] = []


async def fake_send(user: Any, message: notify.Message) -> Dict[str, bool]:
    TOLD.append((user.id, message))
    return {"push": True}

notify.send = fake_send


async def awake(user: Any, now: Any) -> bool:
    return False

speak._asleep = awake

NAMES = {"light.kitchen": "Kitchen light", "light.hall": "Hall light", "light.all": "All lights", "climate.bedroom": "Bedroom AC", "fan.office": "Office fan",
         "media_player.tv": "Living room TV", "media_player.speaker": "Speaker", "switch.boiler": "Boiler", "person.robin": "Robin", "person.maya": "Maya"}
HA = FakeHA("R", "tok-r", {eid: ("off", {"friendly_name": name}) for eid, name in NAMES.items()}
            | {"light.secret": ("on", {"friendly_name": "Not exposed"})},
            {k: v for k, v in NAMES.items() if not k.startswith("person.")}, "Asia/Jerusalem")


def switched(to: str) -> Any:
    def call(body: Dict[str, Any]) -> None:
        HA.states[body["entity_id"]]["state"] = to
    return call

for _domain in ("light", "climate", "fan", "media_player"):
    HA.on_service[f"{_domain}.turn_off"] = switched("off")
    HA.on_service[f"{_domain}.turn_on"] = switched("on")


def home(on: Dict[str, str], maya: str = "not_home", since: datetime.datetime = START - 60 * MINUTE) -> None:
    """The home: what is ``on`` (entity → its state), the rest off; Robin is out, ``maya`` where she is."""
    for eid, s in HA.states.items():
        if eid != "light.secret":
            s["state"] = on.get(eid, "off")
            s["last_changed"] = since.isoformat()
    HA.states["person.robin"]["state"], HA.states["person.maya"]["state"] = "not_home", maya
    HA.states["media_player.tv"]["attributes"]["device_class"] = "tv"
    HA.states["light.all"]["attributes"]["entity_id"] = ["light.kitchen", "light.hall"]


def fresh(on: Dict[str, str], maya: str = "not_home") -> None:
    with connection() as conn:
        for table in ("ha_left_on", "says", "signal_history", "shade_notes"):
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
    TOLD.clear()
    HA.service_calls.clear()
    home(on, maya)
    _now[0] = START
    signal_history.remember(ROBIN, "location", "leave", START, zone="Home")


async def run(minutes: int) -> None:
    for _ in range(minutes):
        _now[0] += MINUTE
        client.forget_cached_states(store.get(ROBIN, ADDON))
        for u in (ROBIN, GAL):
            await left_on.tick(u, _now[0])


def titles() -> List[str]:
    return [m.data["title"] for _, m in TOLD]


async def test_told() -> None:
    fresh({"light.kitchen": "on", "climate.bedroom": "cool"})
    await run(6)
    check("not before the wait is over", not TOLD)
    await run(30)
    check("then once, by name", titles() == ["Bedroom AC and Kitchen light are still on"], titles())
    message = TOLD[0][1]
    row = left_on.open_rows(ROBIN)[0]
    card = message.data["wrist"]
    check("the watch: a soft card with one button, no, and a chat", (card["kicker"], [o["label"] for o in card["options"]], card["no"]["label"], card.get("full"))
          == ("Nobody is home", ["Turn off"], "Leave on", None) and card["talk"] == {"kind": "left_on", "id": row["id"]}, card)
    shown = json.loads(json.dumps({k: v for k, v in message.data.items() if k != "say"}).replace(row["id"], "l1"))
    shown["wrist"]["until"] = "2026-12-30T11:00:00+02:00"
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(shown, ensure_ascii=False, indent=1) + "\n")
    check("fixture: tests/fixtures/left_on_push_web.json is this push (WRITE_WEB_FIXTURE=1 rewrites it)", FIXTURE.exists() and json.loads(FIXTURE.read_text()) == shown, shown)
    line = (await now_screen.build(ROBIN, fresh=True))["line"]["needs"]["items"]
    mine = next((n for n in line if n["key"] == f"left_on:{row['id']}"), {})
    check("it needs them, with its buttons", [a["label"] for a in mine.get("acts", [])] == ["Turn off", "Leave on", "Always leave on"] and mine["tag"] == message.data["tag"], line)
    chat = context_chats.build_chat_context(ROBIN, "left_on", row["id"])
    check("a chat about it knows which devices", "climate.bedroom | Bedroom AC" in (context_chats.context_prompt(ROBIN, chat) or ""), chat)
    check("nobody else's", left_on.get(GAL, row["id"]) is None and not [u for u, _ in TOLD if u != ROBIN.id])

    with users.acting_as(ROBIN):
        done = await left_on.act(ROBIN, row["id"], "off")
    check("turned off with one press", sorted(b["entity_id"] for _, b in HA.service_calls) == ["climate.bedroom", "light.kitchen"]
          and all(n.endswith("turn_off") for n, _ in HA.service_calls) and done["message"] == "Turned off Bedroom AC and Kitchen light", (HA.service_calls, done))
    check("and gone", not left_on.open_rows(ROBIN) and not left_on.still_true(ROBIN, {"id": row["id"]}))
    with users.acting_as(ROBIN):
        await undo.run(done["undo_id"])
    check("undo turns them on again", HA.states["light.kitchen"]["state"] == "on")


async def test_silent() -> None:
    fresh({})
    await run(30)
    check("nothing on: nothing said", not TOLD and not left_on.open_rows(ROBIN))
    fresh({"light.kitchen": "on"}, maya="home")
    await run(30)
    check("somebody is home: nothing", not TOLD)
    fresh({"light.kitchen": "on"}, maya="unknown")
    await run(30)
    check("Home Assistant does not know where one of them is: nothing", not TOLD)
    fresh({"light.kitchen": "on"})
    await run(5)
    home({})
    await run(30)
    check("the home turned it off by itself in the meantime: nothing", not TOLD)
    fresh({"media_player.speaker": "playing", "switch.boiler": "on", "light.secret": "on"})
    await run(30)
    check("a speaker, a switch and what Dana may not use don't count", not TOLD, titles())
    fresh({"light.kitchen": "on"})
    HA.states["light.kitchen"]["last_changed"] = (START + 5 * MINUTE).isoformat()
    await run(30)
    check("what went on after they left was not left on", not TOLD, titles())
    fresh({"light.kitchen": "on"})
    await run(3)
    signal_history.remember(ROBIN, "location", "arrive", _now[0], zone="Home")
    await run(30)
    check("back within minutes: nothing", not TOLD)
    fresh({"light.kitchen": "on"})
    HA.down = True
    await run(10)
    HA.down = False
    check("Home Assistant does not answer: nothing yet", not TOLD)
    await run(2)
    check("it does again: said", titles() == ["Kitchen light is still on"], titles())


async def test_settles() -> None:
    fresh({"light.kitchen": "on", "light.hall": "on", "light.all": "on", "fan.office": "on", "media_player.tv": "playing"})
    await run(8)
    check("several are counted, a group only by its own", titles() == ["4 things are still on"], titles())
    check("and all of them named under it", set(TOLD[0][1].data["wrist"]["text"].split(", ")) == {"Kitchen light", "Hall light", "Office fan", "Living room TV"}, TOLD[0][1].data)
    HA.states["light.hall"]["state"] = "off"
    await run(1)
    check("what goes off leaves the card", len(left_on.open_rows(ROBIN)[0]["entities"]) == 3)
    row = left_on.open_rows(ROBIN)[0]
    home({})
    await run(1)
    check("everything is off: it goes by itself", left_on.get(ROBIN, row["id"])["state"] == left_on.OFF)
    fresh({"light.kitchen": "on"})
    await run(8)
    row = left_on.open_rows(ROBIN)[0]
    HA.states["person.maya"]["state"] = "home"
    await run(1)
    check("somebody came home: it goes", left_on.get(ROBIN, row["id"])["state"] == left_on.BACK)
    try:
        await left_on.act(ROBIN, row["id"], "off")
        check("and an old card turns nothing off on them", False)
    except cards.ActError:
        check("and an old card turns nothing off on them", not HA.service_calls)
    fresh({"light.kitchen": "on"})
    await run(8)
    row = left_on.open_rows(ROBIN)[0]
    HA.down = True
    try:
        await left_on.act(ROBIN, row["id"], "off")
        check("Home Assistant is away: it says so and stays", False)
    except cards.ActError as e:
        check("Home Assistant is away: it says so and stays", "Kitchen light" in str(e) and left_on.open_rows(ROBIN))
    HA.down = False
    await run(120)
    check("after two hours it is over", left_on.get(ROBIN, row["id"])["state"] == left_on.OVER and len(TOLD) == 1)


async def test_choices() -> None:
    fresh({"light.kitchen": "on"})
    await run(8)
    await left_on.act(ROBIN, left_on.open_rows(ROBIN)[0]["id"], "always")
    check("always leave on is a setting they can change", store.get(ROBIN, ADDON).settings["left_on_keep"] == "light.kitchen")
    fresh({"light.kitchen": "on", "fan.office": "on"})
    await run(8)
    check("and it is not said again", titles() == ["Office fan is still on"], titles())
    store.update(ROBIN, ADDON, settings={"left_on_keep": None, "left_on_minutes": "15", "left_on_domains": "light, switch"})
    fresh({"light.kitchen": "on", "fan.office": "on", "switch.boiler": "on"})
    await run(14)
    check("the wait is theirs", not TOLD)
    await run(2)
    check("and what counts", titles() == ["Boiler and Kitchen light are still on"], titles())
    for bad in ("soon", "-1", "31"):
        try:
            store.update(ROBIN, ADDON, settings={"left_on_minutes": bad})
            check(f"a wait of {bad} is refused", False)
        except ValueError:
            check(f"a wait of {bad} is refused", True)


async def main() -> None:
    await HA.start()
    for u in (ROBIN, GAL):
        zones.create(u, "Home", 32.0, 34.8, 100, is_home=True)
        store.connect(u, ADDON, credentials={"host": HA.url, "token": "tok-r"})
        await home_map.refresh_home_map(store.get(u, ADDON))
    for test in (test_told, test_silent, test_settles, test_choices):
        await test()
    await HA.server.close()


if __name__ == "__main__":
    asyncio.run(main())
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; failed: {failed}" if failed else ""))
    raise SystemExit(1 if failed else 0)
