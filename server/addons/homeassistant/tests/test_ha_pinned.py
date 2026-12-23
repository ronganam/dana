"""Pinned home controls (addons/homeassistant/pinned.py): GET / PUT /api/ha/pinned and the tile toggle, the defaults (exposed lights, media players, climate, covers, and a switch only once used; the most used first; up to 8), Now's ``home`` section; per user (Robin and Gal each with their own fake Home Assistant, Maya without: 403 not_connected, no ``home``). Writes / compares tests/fixtures/ha_pinned_web.json (WRITE_WEB_FIXTURE=1 rewrites it).

Run: bin/test test_ha_pinned
"""

import asyncio
import json
import os
from typing import Any, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("ha_pinned_test")
os.environ["API_TOKEN"] = "ha-pinned-test-env-token"  # a test value: the first admin's token
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from addons.homeassistant import api as homeassistant_api, client as ha_client, home_map, pinned  # noqa: E402
from core import now as now_mod  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.addons import registry, store  # noqa: E402
from testfakes import FakeHA  # noqa: E402

FIXTURE = testenv.FIXTURES / "ha_pinned_web.json"
results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


HA_R = FakeHA("R", "tok-r", {
    "light.kitchen": ("on", {"friendly_name": "Kitchen", "brightness": 200}),
    "light.hall": ("off", {"friendly_name": "Hall"}),
    "switch.kettle": ("off", {"friendly_name": "Kettle", "icon": "mdi:kettle"}),
    "media_player.living_tv": ("playing", {"friendly_name": "Living room TV"}),
    "cover.blinds": ("open", {"friendly_name": "Blinds"}),
    "climate.ac": ("cool", {"friendly_name": "AC", "current_temperature": 25.5, "temperature": 23}),
    "sensor.temp": ("21.5", {"friendly_name": "Temperature", "unit_of_measurement": "°C"}),
    "light.secret": ("on", {"friendly_name": "Not exposed"}),
    "light.broken": ("unavailable", {"friendly_name": "Broken"}),
}, {"light.kitchen": "Kitchen", "light.hall": "Hall", "switch.kettle": "Kettle", "media_player.living_tv": "TV",
    "cover.blinds": "Blinds", "climate.ac": "AC", "sensor.temp": "Temperature", "light.broken": "Broken"},
    "Asia/Jerusalem")
HA_G = FakeHA("G", "tok-g", {
    "light.gal_desk": ("off", {"friendly_name": "גל desk"}),
    "fan.gal_fan": ("on", {"friendly_name": "Fan"}),
}, {"light.gal_desk": "Desk", "fan.gal_fan": "Fan"}, "Asia/Jerusalem")


def flipper(ha: FakeHA):
    def flip(body):
        s = ha.states[body["entity_id"]]
        s["state"] = "off" if s["state"] == "on" else "on"
    return flip


ROBIN = users.first_admin()
GAL = users.create("Gal")
MAYA = users.create("Maya")  # no Home Assistant
GAL_TOKEN, _ = users.issue_token(GAL.id, "test gal")
MAYA_TOKEN, _ = users.issue_token(MAYA.id, "test maya")
AUTH = {ROBIN.id: {"Authorization": "Bearer ha-pinned-test-env-token"},
        GAL.id: {"Authorization": f"Bearer {GAL_TOKEN}"}, MAYA.id: {"Authorization": f"Bearer {MAYA_TOKEN}"}}


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    homeassistant_api.setup(app)
    return app


async def warm(user) -> None:
    await home_map.refresh_home_map(store.require(user, "homeassistant"))


async def test(client: TestClient) -> None:
    async def get(user):
        r = await client.get("/api/ha/pinned", headers=AUTH[user.id])
        return r.status, await r.json()

    async def put(user, body):
        r = await client.put("/api/ha/pinned", headers=AUTH[user.id], json=body)
        return r.status, await r.json()

    # Defaults before the home map is known: every entity of the default domains that is not unavailable.
    status, body = await get(ROBIN)
    ids = [t["entity_id"] for t in body["pinned"]]
    check("defaults: the default domains only, in domain then name order, no unused switch (before the home map is known)",
          status == 200 and body["custom"] is False and body["reachable"] is True
          and ids == ["light.hall", "light.kitchen", "light.secret", "media_player.living_tv",
                      "climate.ac", "cover.blinds"], body)
    await warm(ROBIN)
    await warm(GAL)
    status, body = await get(ROBIN)
    ids = [t["entity_id"] for t in body["pinned"]]
    check("defaults: only what is exposed to Dana once the home map is known (no sensor, nothing unavailable)",
          "light.secret" not in ids and "sensor.temp" not in ids and "light.broken" not in ids and "switch.kettle" not in ids and len(ids) == 5, ids)
    kitchen = next(t for t in body["pinned"] if t["entity_id"] == "light.kitchen")
    check("tile: name, domain, state, is_on, can_toggle",
          kitchen == {"entity_id": "light.kitchen", "name": "Kitchen", "domain": "light", "state": "on",
                      "is_on": True, "can_toggle": True}, kitchen)
    ac = next(t for t in body["pinned"] if t["entity_id"] == "climate.ac")
    check("tile: climate is not a toggle and carries its temperature",
          ac["can_toggle"] is False and ac["current_temperature"] == 25.5, ac)

    # The most used first: the chat's call_ha_service and the service route count.
    with users.acting_as(ROBIN):
        await registry.execute(ROBIN, "call_ha_service", {"domain": "cover", "service": "close_cover",
                                                          "entity_id": "cover.blinds"})
        await registry.execute(ROBIN, "call_ha_service", {"domain": "cover", "service": "open_cover",
                                                          "entity_id": "cover.blinds"})
    await client.post("/api/ha/service", headers=AUTH[ROBIN.id],
                      json={"domain": "switch", "service": "turn_on", "entity_id": "switch.kettle"})
    r = await client.post("/api/ha/service", headers=AUTH[ROBIN.id],
                          json={"domain": "climate", "service": "turn_off", "entity_id": "climate.ac"})
    status, body = await get(ROBIN)
    ids = [t["entity_id"] for t in body["pinned"]]
    check("defaults: the most controlled first (2 × blinds from chat, then the AC and the kettle from the route)",
          r.status == 200 and ids[:3] == ["cover.blinds", "climate.ac", "switch.kettle"], ids)
    kettle = next((t for t in body["pinned"] if t["entity_id"] == "switch.kettle"), {})
    check("defaults: a switch once used; an icon when HA has one", kettle.get("icon") == "mdi:kettle", kettle)
    check("use: counted for Robin only", set(pinned.uses(ROBIN)) == {"cover.blinds", "climate.ac", "switch.kettle"}
          and pinned.uses(GAL) == {}, pinned.uses(ROBIN))

    # The car's Home tab: the way in first, then the air that was used; the AC is a switch there.
    HA_R.states["cover.gate"] = {"entity_id": "cover.gate", "state": "closed",
                                 "attributes": {"friendly_name": "Gate", "device_class": "gate"}}
    HA_R.exposed["cover.gate"] = "Gate"
    ha_client.forget_cached_states(store.require(ROBIN, "homeassistant"))
    await warm(ROBIN)
    r = await client.get("/api/ha/car", headers=AUTH[ROBIN.id])
    car = await r.json()
    check("car: a gate first though never used, then the used cover and AC, then the rest, up to 8",
          r.status == 200 and [t["entity_id"] for t in car["pinned"]][:4]
          == ["cover.gate", "cover.blinds", "climate.ac", "switch.kettle"] and len(car["pinned"]) <= 8, car)
    check("car: a tap switches the AC there, not on the phone's tiles",
          next(t for t in car["pinned"] if t["entity_id"] == "climate.ac")["can_toggle"] is True)
    HA_R.service_calls.clear()
    r = await client.post("/api/ha/pinned/toggle", headers=AUTH[ROBIN.id], json={"entity_id": "climate.ac"})
    check("car: the AC's tap calls climate.toggle", r.status == 200
          and HA_R.service_calls[-1] == ("climate.toggle", {"entity_id": "climate.ac"}), HA_R.service_calls)
    for eid, on, service in (("cover.gate", True, "cover.open_cover"), ("cover.gate", False, "cover.close_cover"),
                             ("light.kitchen", False, "light.turn_off"), ("climate.ac", True, "climate.turn_on")):
        r = await client.post("/api/ha/pinned/toggle", headers=AUTH[ROBIN.id], json={"entity_id": eid, "on": on})
        check(f"toggle: on={on} for {eid} is {service}, whatever it was", r.status == 200
              and HA_R.service_calls[-1] == (service, {"entity_id": eid}), HA_R.service_calls[-1])
    r = await client.post("/api/ha/pinned/toggle", headers=AUTH[ROBIN.id], json={"entity_id": "light.kitchen", "on": "yes"})
    check("toggle: on is a boolean", r.status == 400)

    # PUT: exactly these, in this order; bad input refused.
    status, body = await put(ROBIN, {"entity_ids": ["sensor.temp", "light.kitchen", "sensor.temp", "light.gone"]})
    check("PUT: pinned in order, duplicates dropped, an unknown entity shown unavailable, custom",
          status == 200 and body["custom"] is True
          and [t["entity_id"] for t in body["pinned"]] == ["sensor.temp", "light.kitchen", "light.gone"]
          and body["pinned"][0]["unit"] == "°C" and body["pinned"][0]["is_on"] is None
          and body["pinned"][2]["state"] == "unavailable" and body["pinned"][2]["can_toggle"] is False, body)
    car = await (await client.get("/api/ha/car", headers=AUTH[ROBIN.id])).json()
    check("car: what the user pinned, exactly, in their order", car["custom"] is True
          and [t["entity_id"] for t in car["pinned"]] == ["sensor.temp", "light.kitchen", "light.gone"], car)
    status, body = await put(ROBIN, {"entity_ids": ["not an id"]})
    check("PUT: something that is not an entity id → 400 naming the field", status == 400
          and body.get("field") == "entity_ids", body)
    status, body = await put(ROBIN, {"entity_ids": [f"light.l{i}" for i in range(pinned.MAX_PINNED + 1)]})
    check("PUT: too many → 400", status == 400, body)
    status, body = await put(ROBIN, {})
    check("PUT: entity_ids missing → 400", status == 400, body)
    status, body = await get(ROBIN)
    check("GET: the pinned list stays after refused PUTs", [t["entity_id"] for t in body["pinned"]]
          == ["sensor.temp", "light.kitchen", "light.gone"])

    # Gal: her own Home Assistant, her own defaults, never Robin's pins.
    HA_R.requests.clear()
    status, body = await get(GAL)
    check("Gal: her defaults from her own Home Assistant (Robin's pins never)",
          status == 200 and body["custom"] is False and [t["entity_id"] for t in body["pinned"]] == ["light.gal_desk"]
          and not HA_R.requests, body)
    status, body = await put(GAL, {"entity_ids": []})
    check("Gal: an empty list pins nothing (and stays so), Robin's untouched",
          status == 200 and body == {"pinned": [], "custom": True, "reachable": True}
          and [i for i in (pinned.chosen(ROBIN) or [])] == ["sensor.temp", "light.kitchen", "light.gone"], body)
    status, body = await put(GAL, {"entity_ids": ["fan.gal_fan", "light.gal_desk"]})

    # Toggle.
    HA_G.on_service["light.toggle"] = flipper(HA_G)
    HA_R.service_calls.clear()
    r = await client.post("/api/ha/pinned/toggle", headers=AUTH[GAL.id], json={"entity_id": "light.gal_desk"})
    body = await r.json()
    check("toggle: Gal's light on her Home Assistant only, its tile afterwards",
          r.status == 200 and body["ok"] and body["tile"]["state"] == "on" and body["tile"]["is_on"] is True
          and body["tile"]["name"] == "גל desk" and HA_G.service_calls[-1] == ("light.toggle", {"entity_id": "light.gal_desk"})
          and not HA_R.service_calls, body)
    r = await client.post("/api/ha/pinned/toggle", headers=AUTH[GAL.id], json={"entity_id": "sensor.temp"})
    check("toggle: a domain without a toggle → 400", r.status == 400, await r.json())
    r = await client.post("/api/ha/pinned/toggle", headers=AUTH[GAL.id], json={"entity_id": "../x"})
    check("toggle: not an entity id → 400", r.status == 400)
    HA_G.down = True
    r = await client.post("/api/ha/pinned/toggle", headers=AUTH[GAL.id], json={"entity_id": "light.gal_desk"})
    body = await r.json()
    check("toggle: Home Assistant down → 502 with a plain sentence", r.status == 502 and body["error"] == "unreachable"
          and body["detail"].startswith("Home Assistant"), body)
    status, body = await get(GAL)
    check("GET: Home Assistant down → the last states read, reachable false",
          status == 200 and body["reachable"] is False and [t["entity_id"] for t in body["pinned"]]
          == ["fan.gal_fan", "light.gal_desk"], body)
    HA_G.down = False

    # Maya: no addon.
    for method, path in (("GET", "/api/ha/pinned"), ("GET", "/api/ha/car"), ("PUT", "/api/ha/pinned"), ("POST", "/api/ha/pinned/toggle")):
        r = await client.request(method, path, headers=AUTH[MAYA.id], json={"entity_ids": [], "entity_id": "light.x"})
        body = await r.json()
        check(f"Maya without the addon: {method} {path} → 403 not_connected", r.status == 403
              and body == {"error": "not_connected", "addon": "homeassistant"}, (r.status, body))

    # Now's home section.
    r_now, g_now, m_now = (await now_mod.build(ROBIN), await now_mod.build(GAL), await now_mod.build(MAYA))
    check("Now: home.pinned for each user with Home Assistant, their own",
          [t["entity_id"] for t in r_now["home"]["pinned"]] == ["sensor.temp", "light.kitchen", "light.gone"]
          and [t["entity_id"] for t in g_now["home"]["pinned"]] == ["fan.gal_fan", "light.gal_desk"], (r_now.get("home"), g_now.get("home")))
    check("Now: no home section without Home Assistant", "home" not in m_now, m_now.get("home"))

    # Back to the defaults.
    status, body = await put(ROBIN, {"entity_ids": None})
    check("PUT null: back to the defaults", status == 200 and body["custom"] is False and pinned.chosen(ROBIN) is None, body)

    # The wire form the clients read.
    status, body = await get(ROBIN)
    toggled = {"ok": True, "tile": pinned.tile("light.hall", {"state": "on", "attributes": {"friendly_name": "Hall"}})}
    sample = {"pinned": body, "toggle": toggled, "now_home": r_now["home"]}
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(sample, indent=2, ensure_ascii=False) + "\n")
    fixture = json.loads(FIXTURE.read_text())
    tile_keys = {"entity_id", "name", "domain", "state", "is_on", "can_toggle"}
    check("fixture ha_pinned_web.json: the same fields as the API",
          set(fixture) == set(sample) and set(fixture["pinned"]) == set(body)
          and all(tile_keys <= set(t) for t in fixture["pinned"]["pinned"] + fixture["now_home"]["pinned"])
          and set(fixture["toggle"]) == {"ok", "tile"}, fixture)


async def main() -> None:
    await HA_R.start()
    await HA_G.start()
    store.update(ROBIN, "homeassistant", credentials={"host": HA_R.url, "token": "tok-r"}) \
        if store.is_connected(ROBIN, "homeassistant") else \
        store.connect(ROBIN, "homeassistant", credentials={"host": HA_R.url, "token": "tok-r"})
    store.connect(GAL, "homeassistant", credentials={"host": HA_G.url, "token": "tok-g"})
    HA_R.requests.clear()
    async with TestClient(TestServer(build_app())) as client:
        await test(client)
    await HA_R.server.close()
    await HA_G.server.close()


if __name__ == "__main__":
    asyncio.run(main())
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:\n  " + "\n  ".join(failed))
        raise SystemExit(1)
