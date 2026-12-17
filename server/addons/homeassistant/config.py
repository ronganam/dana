"""Home Assistant configuration of one user, read from their connection: the
addon's name and the setting names and what each means. Nothing here reads
env: the values are set on the Addons page or with bin/dana."""

from typing import Optional

from core.addons import Connection

ADDON = "homeassistant"

# Home Assistant's own default address (used when a connection has no host).
DEFAULT_HOST = "http://homeassistant.local:8123"

# Setting names (docs/access.md, "Addons").
BATTERY_SENSOR = "phone_battery_sensor"  # phone battery sensor: the Batteries widget's default
TV = "tv_entity"                         # the TV's media_player: tv_open / tv_volume / control_android_tv's default
TV_CHANNEL = "tv_channel_command"        # ADB command with {channel}: control_android_tv's watch_channel
# What a connected app (core/connector/) never runs without asking, even when its user allowed it
# call_ha_service: entities of these domains, and covers of these device classes (comma-separated).
ASK_DOMAINS = "connector_ask_domains"
ASK_COVERS = "connector_ask_cover_classes"
DEFAULT_ASK_DOMAINS = "lock, alarm_control_panel"
DEFAULT_ASK_COVERS = "door, gate, garage"


def setting(conn: Connection, name: str) -> Optional[str]:
    """Setting ``name`` of ``conn`` as a stripped string (None when unset or empty)."""
    value = conn.settings.get(name)
    if value is None:
        return None
    text = str(value).strip()
    return text or None

