"""The ``homeassistant`` addon (Home Assistant)."""

from typing import Any, Mapping, Optional

from core.addons import ADDRESS, Field, Addon, InvalidValue, PromptPart, Need, SayKind, Touches
from core.users import User
from addons.homeassistant import client, home_map, options, states
from addons.homeassistant.event_types import HOMEASSISTANT_EVENTS
from addons.homeassistant.config import (ADDON, APP_COVERS, APP_DOMAINS, BATTERY_SENSOR, DEFAULT_APP_COVERS,
                                         DEFAULT_APP_DOMAINS, DEFAULT_LEFT_ON_DOMAINS, DEFAULT_LEFT_ON_MINUTES,
                                         LEFT_ON_DOMAINS, LEFT_ON_KEEP, LEFT_ON_MINUTES, LEFT_ON_MINUTES_MAX, TV,
                                         TV_CHANNEL)


def check_values(user: User, given: Mapping[str, Any], credentials: Mapping[str, Any], settings: Mapping[str, Any],
                 by: Optional[User]) -> None:
    """Refuse a wait that is not a whole number of minutes."""
    value = str(settings.get(LEFT_ON_MINUTES) if settings.get(LEFT_ON_MINUTES) is not None else "").strip()
    if value and not (value.isascii() and value.isdigit() and int(value) <= LEFT_ON_MINUTES_MAX):
        raise InvalidValue(LEFT_ON_MINUTES, f"A whole number of minutes, 0 to {LEFT_ON_MINUTES_MAX}.")


# Entity settings have no default: whose entities they are is the user's
# choice, set on the Addons page.
addon = Addon(
    ADDON, order=80, title="Home Assistant", icon="house",
    credentials=(
        Field("host", "Home Assistant base URL, e.g. https://home.example.com", type=ADDRESS, label="Address",
              help="The address you open Home Assistant at in a browser, with http(s):// and the port if it has one.",
              placeholder="https://home.example.com"),
        Field("token", "Long-lived access token", label="Access token",
              help="In Home Assistant: click your name at the bottom left → Security → Long-lived access tokens → "
                   "Create token, then copy it here.",
              url="https://www.home-assistant.io/docs/authentication/#your-account-profile"),
    ),
    settings=(
        Field(BATTERY_SENSOR, "Phone battery level sensor (a dashboard's Batteries widget when it names none)",
              label="Phone's battery sensor", help="From the Home Assistant phone app; shown on dashboards.",
              placeholder="sensor.pixel_battery_level"),
        Field(TV, "The TV's media_player entity: the default of tv_open / tv_volume (any brand), and of "
              "control_android_tv when it is the Android TV's ADB one", label="TV",
              help="Your TV's media player, used when you don't name one. Its other Home Assistant players "
                   "(the same device) are used too.",
              placeholder="media_player.living_room_tv"),
        Field(TV_CHANNEL, "ADB command that tunes the TV to a channel, with {channel} in it (e.g. your TV "
              "provider app's deep link); unset: no channel changes", label="TV channel command",
              help="Optional, for changing channels: a command with {channel} where the number goes."),
        Field(APP_DOMAINS, "Domains whose devices a connected app allowed to control the home may switch, set "
              "and play without asking (comma-separated; empty: the default); everything else asks",
              default=DEFAULT_APP_DOMAINS, label="Other apps may control without asking",
              help="Home Assistant domains, e.g. light, fan, climate. A switch may drive a gate or a door, so "
                   "switch is not in the default: add it if yours are safe. Scripts, scenes, locks and alarms "
                   "always ask."),
        Field(APP_COVERS, "Cover device classes a connected app allowed to control the home may move without "
              "asking (comma-separated; empty: the default); other covers, and covers with no class, ask",
              default=DEFAULT_APP_COVERS, label="Covers apps may move without asking",
              help="Cover device classes, e.g. blind, shutter, window. Covers of other classes (a door, a gate, a garage) ask."),
        Field(LEFT_ON_MINUTES, "Minutes after everybody left at which Dana says what is still on at home", default=DEFAULT_LEFT_ON_MINUTES,
              label="Left on: minutes to wait", help="Longer than your home's own automation takes to turn things off, if it has one. "
              "How it is said, or never: Settings, How Dana tells you."),
        Field(LEFT_ON_DOMAINS, "Domains that count as left on when everybody is out (comma-separated)", default=DEFAULT_LEFT_ON_DOMAINS,
              label="Left on: what counts", help="Home Assistant domains, e.g. light, climate, fan, switch. Of the media players only TVs count."),
        Field(LEFT_ON_KEEP, "Entities that may stay on when everybody is out (comma-separated); \"Always leave on\" adds to them",
              label="Left on: may stay on", help="Entity ids. \"Always leave on\" on the notification adds them here.",
              placeholder="light.porch, climate.server_room"),
    ),
    needs=(Need("hardware", "a Home Assistant server Dana's server can reach", "Lights, devices and rooms come from it"),
           Need("account", "a Home Assistant long-lived access token", "Dana signs in to Home Assistant with it")),
    touches=Touches(hosts=("your Home Assistant server",), acts_outside=True, stores_credentials=True),
    description="Lights, devices and the TV, and which room each one is in",
    features=("Turn lights, the AC, gates and other devices on and off",
              "Knows which devices are in which room",
              "Opens apps, inputs and links on the TV and sets its volume",
              "When the last one left home and something is still on: says so once, with a button that turns it off"),
    examples=("Turn off the living room lights", "Which lights are on?", "Open Netflix on the TV"),
    prompt_section=home_map.prompt_section,
    events=HOMEASSISTANT_EVENTS,
    on_change=states.poke,
    validate=check_values,
    says=(SayKind("left_on", "Something was left on at home", level="now", needs=True, per_day=5, counted="Things left on at home"),),
    modules=("widgets", "news"),
    test=client.check,
    options=options.entity_options,
    prompt_parts=(
        PromptPart("tools", "HomeAssistant control", rank=20),
        PromptPart("read_examples", "listing Home Assistant entities", rank=10),
        PromptPart("id_examples", "Home Assistant entity IDs", rank=10),
        PromptPart("prompt_ids", "the Home Devices list"),
        PromptPart("runs_at_once", "; home-device commands run immediately too"),
        PromptPart("action_examples", "open/close a gate, turn on/off lights", rank=10),
        PromptPart("choice_examples", "which AC to control", rank=20),
    ),
)
