"""Media players: get_media_players, tv_open and tv_volume over a fake Home Assistant (addons/homeassistant/players.py).
Run: bin/test test_ha_media_players

Robin (the first admin) has a Home Assistant with a living-room TV seen
through two integrations (one device: an app-listing remote entity and an
ADB entity with sources), a bedroom TV whose apps sit in an "Apps" folder of
its media browser, a den player that switches between named sources and a
speaker that searches titles. Checked: the player view names the real
sources and apps and what each can do; tv_open turns an off TV on, then
picks the service from the capabilities (a listed app → play_media with its
id on the sibling that lists it, a source → select_source, a link →
play_media url on the app-listing entity, a title → search_media then
play_media, a title inside an app → an ADB search intent with that app's
package, one quoted shell word), and says what the TV shows after; a title
nothing can search answers with the player's sources and apps and the
link hint; tv_volume sets a level, changes it relatively in one call
(volume_set, or volume_down presses where no level is reported) and mutes;
the prompt carries each user's own players. Bob's calls reach only his Home
Assistant; Carl (no addon) has none of the tools. No network beyond localhost.
"""

import asyncio
import os
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("ha_media_players_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core.addons import registry, store  # noqa: E402
from addons.homeassistant import home_map, players as ha_players, tools as ha_tools  # noqa: E402
from testfakes import FakeHA  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


F = ha_players
REMOTE = F.TURN_ON | F.PLAY_MEDIA | F.BROWSE_MEDIA | F.VOLUME_STEP | F.VOLUME_MUTE
ADB = F.SELECT_SOURCE | F.VOLUME_SET | F.VOLUME_STEP | F.VOLUME_MUTE
BEDROOM = F.TURN_ON | F.PLAY_MEDIA | F.BROWSE_MEDIA | F.SELECT_SOURCE | F.VOLUME_STEP | F.VOLUME_MUTE
DEN = F.SELECT_SOURCE | F.PLAY_MEDIA | F.VOLUME_SET
SPEAKER = F.SEARCH_MEDIA | F.PLAY_MEDIA | F.VOLUME_SET

HA_A = FakeHA("A", "tok-a", {
    "light.a_kitchen": ("on", {"friendly_name": "A Kitchen"}),
    "media_player.living_tv": ("off", {"friendly_name": "Living TV", "device_class": "tv",
                                       "supported_features": REMOTE}),
    "media_player.living_tv_adb": ("off", {"friendly_name": "Living TV ADB", "device_class": "tv",
                                           "supported_features": ADB, "volume_level": 0.2,
                                           "source_list": ["Live TV", "Settings"]}),
    "media_player.bedroom_tv": ("on", {"friendly_name": "Bedroom TV", "device_class": "tv",
                                       "supported_features": BEDROOM, "source_list": ["TV", "HDMI"],
                                       "source": "TV"}),
    "media_player.den_box": ("idle", {"friendly_name": "Den Box", "supported_features": DEN,
                                      "source_list": ["Apple TV+", "Netflix", "YouTube"], "volume_level": 0.4}),
    "media_player.kitchen_speaker": ("idle", {"friendly_name": "Kitchen Speaker", "supported_features": SPEAKER,
                                              "volume_level": 0.5}),
    "media_player.old_cast": ("unavailable", {"friendly_name": "Old Cast"}),
}, {"light.a_kitchen": "A Kitchen"}, "Asia/Jerusalem")
HA_A.registry = {
    "media_player.living_tv": {"platform": "androidtv_remote", "device_id": "dev-living"},
    "media_player.living_tv_adb": {"platform": "androidtv", "device_id": "dev-living"},
    "media_player.bedroom_tv": {"platform": "samsungtv", "device_id": "dev-bedroom"},
    "media_player.den_box": {"platform": "apple_tv", "device_id": "dev-den"},
    "media_player.kitchen_speaker": {"platform": "music_assistant", "device_id": "dev-kitchen"},
}
HA_A.browse = {
    "media_player.living_tv": {"title": "Apps", "children": [
        {"title": "YouTube", "media_class": "app", "media_content_type": "app",
         "media_content_id": "com.google.android.youtube.tv"},
        {"title": "Netflix", "media_class": "app", "media_content_type": "app", "media_content_id": "com.netflix.ninja"}]},
    "media_player.bedroom_tv": {"title": "Bedroom", "children": [
        {"title": "Apps", "media_class": "directory", "media_content_type": "apps", "media_content_id": "apps",
         "can_expand": True}]},
    ("media_player.bedroom_tv", "apps"): {"title": "Apps", "children": [
        {"title": "Disney+", "media_class": "app", "media_content_type": "app", "media_content_id": "3201901017640"},
        {"title": "Netflix", "media_class": "app", "media_content_type": "app", "media_content_id": "3201907018807"}]},
}
APP_NAMES = {"com.google.android.youtube.tv": "YouTube", "com.netflix.ninja": "Netflix", "3201901017640": "Disney+"}


def _attrs(eid: str) -> Dict[str, Any]:
    return HA_A.states[eid]["attributes"]


def _turn_on(body: Dict[str, Any]) -> None:
    for eid in ("media_player.living_tv", "media_player.living_tv_adb"):
        HA_A.states[eid]["state"] = "on"


def _play(body: Dict[str, Any]) -> None:
    eid, cid = body["entity_id"], body["media_content_id"]
    HA_A.states[eid]["state"] = "playing"
    _attrs(eid)["app_name"] = APP_NAMES.get(cid, "Browser" if cid.startswith("http") else cid)


def _source(body: Dict[str, Any]) -> None:
    _attrs(body["entity_id"])["source"] = body["source"]


def _volume(body: Dict[str, Any]) -> None:
    _attrs(body["entity_id"])["volume_level"] = body["volume_level"]


def _search(body: Dict[str, Any]) -> Dict[str, Any]:
    return {body["entity_id"]: {"result": [
        {"title": "A folder", "media_content_id": "lib://folder", "can_play": False},
        {"title": "Morning Song", "media_content_id": "lib://track/7", "media_content_type": "track", "can_play": True}]}}


HA_A.on_service = {"media_player.turn_on": _turn_on, "media_player.play_media": _play,
                   "media_player.select_source": _source, "media_player.volume_set": _volume,
                   "media_player.search_media": _search}

HA_B = FakeHA("B", "tok-b", {
    "light.b_den": ("off", {"friendly_name": "B Den"}),
    "media_player.b_tv": ("on", {"friendly_name": "B TV", "device_class": "tv",
                                 "supported_features": F.SELECT_SOURCE, "source_list": ["HDMI 2"]}),
}, {"light.b_den": "B Den"}, "Europe/London")

ROBIN = users.first_admin()
BOB = users.create("Bob Builder")
CARL = users.create("Carl")  # no Home Assistant


async def tool(user, name: str, **args) -> Any:
    with users.acting_as(user):
        return await registry.execute(user, name, args)


def calls(ha: FakeHA) -> List[Tuple[str, Dict[str, Any]]]:
    out = list(ha.service_calls)
    ha.service_calls.clear()
    return out


async def test_view() -> None:
    out = await tool(ROBIN, "get_media_players")
    check("view: each player's real sources and apps (an Apps folder opened one level)",
          "sources: Live TV, Settings" in out and "apps: YouTube, Netflix" in out and "apps: Disney+, Netflix" in out
          and "sources: Apple TV+, Netflix, YouTube" in out, out)
    check("view: integration, device siblings and abilities from the capabilities",
          "media_player.living_tv | Living TV (androidtv_remote): off" in out
          and "same device as media_player.living_tv_adb" in out and "searches titles" in out
          and "opens links" in out, out)
    check("view: an unavailable player listed by state only", "media_player.old_cast | Old Cast: unavailable" in out
          and out.count("Old Cast") == 1, out)
    out = await tool(ROBIN, "get_media_players", player="Bedroom TV")
    check("view: one player by name", out.startswith("media_player.bedroom_tv") and "Living" not in out, out)


async def test_open() -> None:
    calls(HA_A)
    out = await tool(ROBIN, "tv_open", what="YouTube")
    sent = calls(HA_A)
    check("open: an off TV is turned on first, through the entity that can",
          sent[:1] == [("media_player.turn_on", {"entity_id": "media_player.living_tv"})], sent)
    check("open: an app the sibling lists → play_media with its id there (the TV setting is the ADB entity)",
          ("media_player.play_media", {"entity_id": "media_player.living_tv",
                                       "media_content_id": "com.google.android.youtube.tv",
                                       "media_content_type": "app"}) in sent, sent)
    check("open: says what the TV shows after", "Now: Living TV — playing, app YouTube" in out, out)

    out = await tool(ROBIN, "tv_open", what="live tv")
    sent = calls(HA_A)
    check("open: a source (any case) → select_source with its exact name, nothing else",
          sent == [("media_player.select_source", {"entity_id": "media_player.living_tv_adb", "source": "Live TV"})]
          and "source Live TV" in out, (out, sent))

    out = await tool(ROBIN, "tv_open", what="https://www.netflix.com/title/80100172")
    sent = calls(HA_A)
    check("open: a link → play_media url on the player that lists apps",
          sent == [("media_player.play_media", {"entity_id": "media_player.living_tv", "media_content_type": "url",
                                                "media_content_id": "https://www.netflix.com/title/80100172"})], sent)

    out = await tool(ROBIN, "tv_open", what="lofi beats; reboot", app="YouTube")
    sent = calls(HA_A)
    check("open: a title inside an app → an ADB search intent with the app's package, the query one quoted word",
          sent == [("androidtv.adb_command", {"entity_id": "media_player.living_tv_adb", "command":
                    "am start -a android.intent.action.SEARCH -e query 'lofi beats; reboot' "
                    "-p com.google.android.youtube.tv"})], (out, sent))

    out = await tool(ROBIN, "tv_open", what="disney", target_player="bedroom tv")
    sent = calls(HA_A)
    check("open: by player name; an app in the Apps folder → play_media with its id",
          sent == [("media_player.play_media", {"entity_id": "media_player.bedroom_tv",
                                                "media_content_id": "3201901017640", "media_content_type": "app"})]
          and "app Disney+" in out, (out, sent))

    out = await tool(ROBIN, "tv_open", what="Netflix", target_player="media_player.den_box")
    sent = calls(HA_A)
    check("open: a named source wins over a guess → select_source",
          sent == [("media_player.select_source", {"entity_id": "media_player.den_box", "source": "Netflix"})], sent)

    out = await tool(ROBIN, "tv_open", what="Morning Song", target_player="Kitchen Speaker")
    sent = calls(HA_A)
    check("open: a title on a player that searches → search_media, then play_media of the first playable",
          [n for n, _ in sent] == ["media_player.search_media", "media_player.play_media"]
          and sent[1][1]["media_content_id"] == "lib://track/7" and "Morning Song" in out, (out, sent))

    out = await tool(ROBIN, "tv_open", what="Some Series", target_player="bedroom tv")
    check("open: a title nothing can search → its sources and apps and the link hint, nothing sent",
          out.startswith("Error:") and "Sources: TV, HDMI" in out and "Apps: Disney+, Netflix" in out
          and "pass the URL" in out and not calls(HA_A), out)

    out = await tool(ROBIN, "tv_open", what="x", target_player="garage tv")
    check("open: an unknown player → the players to choose from", out.startswith("Error: no media player")
          and "media_player.den_box (Den Box)" in out and "old_cast" not in out, out)


async def test_volume() -> None:
    calls(HA_A)
    out = await tool(ROBIN, "tv_volume", change=10)
    sent = calls(HA_A)
    check("volume: a relative change in one call → volume_set from the reported level",
          sent == [("media_player.volume_set", {"entity_id": "media_player.living_tv_adb", "volume_level": 0.3})]
          and "volume 30%" in out, (out, sent))
    out = await tool(ROBIN, "tv_volume", level=55)
    check("volume: an exact level", calls(HA_A) == [("media_player.volume_set", {
        "entity_id": "media_player.living_tv_adb", "volume_level": 0.55})], out)
    out = await tool(ROBIN, "tv_volume", target_player="Bedroom TV", change=-3, mute=True)
    sent = calls(HA_A)
    check("volume: no reported level → that many volume_down presses; mute in the same call",
          sent == [("media_player.volume_mute", {"entity_id": "media_player.bedroom_tv", "is_volume_muted": True})]
          + [("media_player.volume_down", {"entity_id": "media_player.bedroom_tv"})] * 3
          and "volume down 3 steps" in out, (out, sent))
    out = await tool(ROBIN, "tv_volume", target_player="Bedroom TV", level=20)
    check("volume: a level where none can be set → an error pointing at change, nothing sent",
          out.startswith("Error:") and "try change" in out and not calls(HA_A), out)


async def test_users() -> None:
    out = await tool(BOB, "tv_open", what="HDMI 2")
    check("bob: his own Home Assistant only", calls(HA_B) == [("media_player.select_source", {
        "entity_id": "media_player.b_tv", "source": "HDMI 2"})] and not calls(HA_A), out)
    names = {s["function"]["name"] for s in registry.tool_schemas(CARL)}
    check("carl: no addon → none of the media tools", not names & {"tv_open", "tv_volume", "get_media_players"})
    await home_map.refresh_home_map(store.require(ROBIN, "homeassistant"))
    await home_map.refresh_home_map(store.require(BOB, "homeassistant"))
    robin, bob = home_map.prompt_section(ROBIN), home_map.prompt_section(BOB)
    check("prompt: Robin's players with their sources and apps, never their state",
          "media_player.living_tv_adb | Living TV ADB (androidtv)" in robin and "apps: Disney+, Netflix" in robin
          and "tv_open" in robin and "app YouTube" not in robin and "volume 55%" not in robin and "Old Cast" not in robin,
          robin)
    check("prompt: Bob's own players only", "media_player.b_tv" in bob and "living_tv" not in bob
          and "b_tv" not in robin, bob)
    check("prompt: none without the addon", home_map.prompt_section(CARL) == "")


async def main() -> None:
    ha_tools.POLL_SECONDS, ha_tools.READBACK_SECONDS, ha_tools.WAKE_SECONDS = 0.01, 0.3, 0.5
    await HA_A.start()
    await HA_B.start()
    store.connect(ROBIN, "homeassistant", credentials={"host": HA_A.url, "token": "tok-a"},
                  settings={"tv_entity": "media_player.living_tv_adb"})
    store.connect(BOB, "homeassistant", credentials={"host": HA_B.url, "token": "tok-b"})
    await test_view()
    await test_open()
    await test_volume()
    await test_users()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
