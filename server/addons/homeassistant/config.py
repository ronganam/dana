"""Home Assistant configuration of one user, read from their connection: the
addon's name and the setting names and what each means. Nothing here reads
env: the values are set on the Addons page or with bin/dana."""

from typing import List, Optional

from core.addons import Connection

ADDON = "homeassistant"

# Home Assistant's own default address (used when a connection has no host).
DEFAULT_HOST = "http://homeassistant.local:8123"

# Setting names (docs/access.md, "Addons").
BATTERY_SENSOR = "phone_battery_sensor"  # phone battery sensor: the Batteries widget's default
TV = "tv_entity"                         # the TV's media_player: tv_open / tv_volume / control_android_tv's default
TV_CHANNEL = "tv_channel_command"        # ADB command with {channel}: control_android_tv's watch_channel
# What a connected app (core/connector/) allowed to control the home may run without asking: the
# ordinary state services of entities of these domains, and of covers only those of these device
# classes (comma-separated). Everything else asks (addons/homeassistant/tools.py ``runs_without_asking``).
APP_DOMAINS = "connector_domains"
APP_COVERS = "connector_cover_classes"
# Not ``switch``: a switch can be wired to a gate, a boiler or a door strike (a user who knows theirs adds it).
DEFAULT_APP_DOMAINS = "light, fan, climate, media_player, cover"
DEFAULT_APP_COVERS = "awning, blind, curtain, shade, shutter, window"
# What was left on when everybody went out (addons/homeassistant/left_on.py): how long after leaving Dana looks, the
# domains that count, and the devices that may stay on.
LEFT_ON_MINUTES, LEFT_ON_DOMAINS, LEFT_ON_KEEP = "left_on_minutes", "left_on_domains", "left_on_keep"
DEFAULT_LEFT_ON_MINUTES, LEFT_ON_MINUTES_MAX = 7, 30
DEFAULT_LEFT_ON_DOMAINS = "light, climate, fan, media_player"


def listed(text: str) -> List[str]:
    """The items of a comma-separated setting."""
    return [x.strip() for x in text.split(",") if x.strip()]


def setting(conn: Connection, name: str) -> Optional[str]:
    """Setting ``name`` of ``conn`` as a stripped string (None when unset or empty)."""
    value = conn.settings.get(name)
    if value is None:
        return None
    text = str(value).strip()
    return text or None

