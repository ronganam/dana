"""Home Assistant tools (the connection is in :mod:`.client`, the prompt's
home map in :mod:`.home_map`).

Tools exposed to the agent:
1. get_ha_exposed_entities  — the voice-exposed entities with names, aliases and live
                              state in one call (optionally only those matching a word).
2. call_ha_service          — controls a device by calling any HA service.
3. get_media_players        — the TVs / media players now, with their real sources and apps.
4. tv_open                  — an app, source, link or title on a player in one call (:mod:`.players`).
5. tv_volume                — a level, a relative change or mute in one call.
6. control_android_tv       — the Android TV over ADB (channels, remote keys, shell commands).

The agent's system prompt also carries a cached "home map" of the exposed
entities (ids, names, aliases, no state; see home_map.get_home_map), so most commands
go straight to call_ha_service.
"""

import asyncio
import logging
import re
from urllib.parse import urlsplit
from typing import Any, Dict, FrozenSet, List, Literal, Optional, Tuple, get_args

from core.addons import Approval, Connection, Connector, isolate, quoted, store
from core.text import untrusted
from core import users
from core.users import User
from addons.homeassistant import (client as ha_api, home_map, pinned as ha_pinned, players as ha_players,
                                  states as ha_states)
from addons.homeassistant.addon import addon
from addons.homeassistant.config import (ADDON, APP_COVERS, APP_DOMAINS, DEFAULT_APP_COVERS, DEFAULT_APP_DOMAINS, TV,
                                         TV_CHANNEL, setting)

logger = logging.getLogger(__name__)

MAX_LIST_CHARS = 10_000


# ---------------------------------------------------------------------------
# Internal: format a single entity for AI consumption
# ---------------------------------------------------------------------------

def _fmt_attrs(domain: str, state: str, attrs: Dict[str, Any]) -> str:
    """Return a compact, AI-readable attribute string for a given domain."""
    parts: List[str] = []

    if domain == "climate":
        cur = attrs.get("current_temperature")
        tgt = attrs.get("temperature")
        unit = attrs.get("temperature_unit", "°C")
        mode = attrs.get("hvac_mode") or state
        if cur is not None:
            parts.append(f"current:{cur}{unit}")
        if tgt is not None:
            parts.append(f"target:{tgt}{unit}")
        if mode and mode != state:
            parts.append(f"mode:{mode}")

    elif domain == "light" and state == "on":
        brightness = attrs.get("brightness")
        if brightness is not None:
            parts.append(f"brightness:{round(brightness / 255 * 100)}%")
        ct = attrs.get("color_temp_kelvin") or attrs.get("color_temp")
        if ct is not None:
            parts.append(f"color_temp:{ct}")

    elif domain == "media_player":
        vol = attrs.get("volume_level")
        if vol is not None:
            parts.append(f"vol:{round(vol * 100)}%")
        title = attrs.get("media_title")
        artist = attrs.get("media_artist")
        if title:
            # Whoever published the media chose its title: framed, so a turn that read it asks
            # before acting outside Dana (core/agent.py); a listing with nothing playing does not.
            parts.append("playing: " + untrusted("a media player's title", f"{title}{(' – ' + artist) if artist else ''}"))

    elif domain == "sensor":
        unit = attrs.get("unit_of_measurement", "")
        # state already IS the value; append unit only
        return f"{state}{unit}"

    elif domain == "cover":
        pos = attrs.get("current_position")
        if pos is not None and state not in ("open", "closed"):
            parts.append(f"position:{pos}%")

    elif domain in ("button", "scene", "calendar"):
        # These entities' state is a raw ISO timestamp — not useful for AI context
        return ""

    return " ".join(parts)


def _build_entity_line(eid: str, name: str, aliases: List[str],
                       state_obj: Optional[Dict[str, Any]]) -> str:
    """Build a single pipe-separated entity line for the AI context."""
    domain = eid.split(".")[0]
    state = "unknown"
    attrs: Dict[str, Any] = {}

    if state_obj:
        state = state_obj.get("state", "unknown")
        attrs = state_obj.get("attributes", {})
        # Prefer HA's friendly_name if our registry name is just the entity_id fallback
        if name == eid:
            name = attrs.get("friendly_name", eid)

    attr_str = _fmt_attrs(domain, state, attrs)
    alias_str = f"  aliases: {', '.join(aliases)}" if aliases else ""

    # Pipe-separated: entity_id | name | state[unit or attrs] [| aliases: ...]
    # For sensor, attr_str IS the "state+unit" combined string; for others it's extra info.
    if domain == "sensor":
        display_state = attr_str if attr_str else state  # e.g. "89%"
        parts = [eid, name, display_state]
    elif domain in ("button", "scene", "calendar"):
        parts = [eid, name]  # no useful state to show
    else:
        parts = [eid, name, state]
        if attr_str:
            parts.append(attr_str)

    line = " | ".join(parts)
    if alias_str:
        line += alias_str
    return line


# ---------------------------------------------------------------------------
# Tool 1 — get_ha_exposed_entities
# ---------------------------------------------------------------------------

# Device names and what a player plays are others' words: framed over the connector.
@addon.tool(shortcut_prep=True, connector=Connector(
    "list_home_devices", "List home devices", gives="your home's devices and their state, room by room (lights, locks, the alarm)", others_text=True,
    description=("Live state of the user's Home Assistant devices (the entities exposed to its voice assistant): state, "
                 "key attributes and aliases, grouped by domain; with search, only those matching a word. The entity "
                 "ids control_home_device takes come from here.")))
async def get_ha_exposed_entities(conn: Connection, search: Optional[str] = None) -> str:
    """Live state of the Home Assistant entities exposed to the voice assistant (state, key attributes, aliases), grouped by domain. Use it for a device's current state (is it on, the temperature, what is playing) or a device missing from the Home Devices list; never just to look up ids that list already has, and never guess ids.

    Args:
        search: Only entities whose id, name, alias or domain contains this, e.g. "light", "kitchen", "AC"; default all.
    """
    try:
        (exposed_ids, registry_map), states_map = await asyncio.gather(
            ha_api.fetch_registry(conn),
            ha_api.fetch_all_states(conn),
        )
    except Exception as e:
        logger.error(f"Failed to fetch HA context: {e}", exc_info=True)
        err_msg = str(e).strip() or type(e).__name__
        return f"Error: Could not retrieve Home Assistant entities: {err_msg}"

    if not exposed_ids:
        return (
            "No entities are currently exposed to the voice assistant in Home Assistant. "
            "Go to Settings → Voice Assistants → Expose to enable devices."
        )

    needle = (search or "").strip().lower()
    by_domain: Dict[str, List[str]] = {}
    for eid in sorted(exposed_ids):
        reg = registry_map.get(eid, {"name": eid, "aliases": []})
        state_obj = states_map.get(eid)
        if needle:
            friendly = str(((state_obj or {}).get("attributes") or {}).get("friendly_name") or "")
            if needle not in " ".join([eid, reg["name"], friendly, *reg["aliases"]]).lower():
                continue
        line = _build_entity_line(eid=eid, name=reg["name"], aliases=reg["aliases"], state_obj=state_obj)
        by_domain.setdefault(eid.split(".")[0], []).append(line)
    if not by_domain:
        return f"No exposed entity matches '{search}' ({len(exposed_ids)} exposed): search by another word or none."

    count = sum(len(v) for v in by_domain.values())
    lines = [f"Home Assistant — {count} of {len(exposed_ids)} exposed entities" + (f" matching '{search}'" if needle else "")]
    for domain in sorted(by_domain):
        lines.append(f"[{domain}]")
        lines.extend(f"  {line}" for line in by_domain[domain])
    text = "\n".join(lines)
    if len(text) > MAX_LIST_CHARS:
        text = text[:MAX_LIST_CHARS] + "\n[cut: more entities; pass search (a domain, room or name) to narrow]"
    return text


# ---------------------------------------------------------------------------
# Tool 2 — call_ha_service
# ---------------------------------------------------------------------------

def _entity_name(user: Optional[User], entity_id: str) -> str:
    for line in home_map.cached_text(user).splitlines():
        eid, _, rest = line.partition("|")
        if eid.strip() == entity_id and rest.strip():
            return rest.strip().split("  ")[0].strip()
    return entity_id


def _shortcut_ha_service(user: Optional[User], args: Dict[str, Any]) -> str:
    service = str(args.get("service") or "").replace("_", " ")
    what = _entity_name(user, str(args.get("entity_id") or ""))
    extra = args.get("service_data")
    text = f"{service.capitalize()} {what}".strip()
    if extra:
        text += " (" + ", ".join(f"{k} {v}" for k, v in dict(extra).items()) + ")"
    return text


def _devices(user: Optional[User]) -> Dict[str, Tuple[str, str]]:
    """What Dana knows of ``user``'s devices, entity id -> (name, area): the home map's exposed entities
    with their rooms, then any other entity the states tracker has read (a name, no room). Never calls
    Home Assistant."""
    known = home_map.known_devices(user)
    for eid, ent in (ha_states.known_entities(user) if user is not None else {}).items():
        if eid not in known and ent.name and ent.name != eid:
            known[eid] = (ent.name.strip(), "")
    return known


def _in_words(name: str, area: str) -> str:
    """The device as a person names it: its name, and its room unless the name says it already."""
    return f"{name} in {area}" if area and area.casefold() not in name.casefold() else name


def device_label(user: Optional[User], entity: str) -> Tuple[str, bool]:
    """``entity`` in words for an approval card, and whether the words alone name exactly one device.
    Its name and room as Dana knows them ("Ceiling light in Living room"); with no name, the words of its
    id ("garage door"), which never name it alone; when another device reads the same, not unique."""
    devices = _devices(user)
    name, area = devices.get(entity, ("", ""))
    if not name:
        words = entity.split(".", 1)[1].replace("_", " ").strip() if ha_api.valid_entity_id(entity) else ""
        return words, False
    shown = _in_words(name, area).casefold()
    twins = sum(1 for n, r in devices.values() if n and _in_words(n, r).casefold() == shown)
    return _in_words(name, area), twins == 1


def _describe_ha_service(user: Optional[User], a: Dict[str, Any]) -> Approval:
    """The card names the device in words (its name and room); its id is a fact only when those words could
    be another device or Dana has no name for it. The call runs on the exact entity id either way. The service
    that runs is a fact, exactly (``domain.service``); a service of another domain than the device's says so in
    the title ("Run homeassistant.restart on …")."""
    entity = str(a.get("entity_id") or "")
    called = str(a.get("domain") or "").lower()
    words = str(a.get("service") or "use").lower().split("_")
    domain = entity.split(".", 1)[0].lower() if "." in entity else called
    if len(words) > 1 and domain in words:  # "open cover" of a cover reads "open"
        words.remove(domain)
    service = " ".join(w for w in words if w) or "use"
    exact = f"{called}.{str(a.get('service') or '').lower()}"
    label, unique = device_label(user, entity) if entity else ("", False)
    device = isolate(label) if label else "a device"
    if called and called != domain:
        title, yes = f"Run {exact} on {device}", "Run it"
    else:
        title, yes = f"{service[:1].upper()}{service[1:]} {device}", service[:1].upper() + service[1:]
    return Approval(title, "Home", "🏠", title + "?", yes=yes, no="Don't",
                    facts=[("Device", "" if unique else entity), ("Service", exact),
                           *_setting_facts(a.get("service_data"))])


def _setting_facts(data: Any) -> List[Tuple[str, Any]]:
    """What is sent with the service, one line per setting in words ("Brightness pct", 40), so the card
    reads as a list and never as JSON; a list of plain values is joined with commas."""
    if not isinstance(data, dict):
        return [("Data", data)] if data else []
    return [(str(k).replace("_", " ").strip().capitalize() or str(k),
             ", ".join(str(x) for x in v) if isinstance(v, (list, tuple)) and not any(
                 isinstance(x, (dict, list, tuple)) for x in v) else v)
            for k, v in data.items()]


def _names(text: Optional[str], default: str) -> FrozenSet[str]:
    return frozenset(n.strip().lower() for n in (text or default).split(",") if n.strip())


# Keys of service_data that make Home Assistant act on more than (or other than) entity_id.
_MORE_TARGETS = ("area_id", "device_id", "floor_id", "label_id", "entity_id")
_SWITCHING = frozenset({"turn_on", "turn_off", "toggle"})
# The ordinary state services of each domain a connected app may call without asking (when its
# domain is in the connection's connector_domains): switching, setting a level, a temperature, a
# mode, a speed, a position, a volume or a source, and the media transport. Never play_media (any
# link), a script, a scene, an automation, a button, a lock or an alarm.
APP_SERVICES: Dict[str, FrozenSet[str]] = {
    "light": _SWITCHING,
    "switch": _SWITCHING,
    "fan": _SWITCHING | {"set_percentage", "increase_speed", "decrease_speed", "oscillate", "set_direction",
                         "set_preset_mode"},
    "climate": _SWITCHING | {"set_temperature", "set_hvac_mode", "set_fan_mode", "set_humidity", "set_preset_mode",
                             "set_swing_mode"},
    "media_player": _SWITCHING | {"volume_set", "volume_up", "volume_down", "volume_mute", "select_source",
                                  "media_play", "media_pause", "media_play_pause", "media_stop", "media_next_track",
                                  "media_previous_track", "shuffle_set", "repeat_set"},
    "cover": frozenset({"open_cover", "close_cover", "stop_cover", "toggle", "set_cover_position", "open_cover_tilt",
                        "close_cover_tilt", "stop_cover_tilt", "set_cover_tilt_position", "toggle_cover_tilt"}),
}


def runs_without_asking(user: User, args: Dict[str, Any]) -> bool:
    """A call_ha_service a connected app allowed to control the home may make without the user's OK
    (an allow list; Dana's own agent is not changed): its one entity's domain is in the connection's
    ``connector_domains``, the service is that domain's and one of its ordinary state services
    (:data:`APP_SERVICES`), ``service_data`` names no other target, and a cover is one Dana has read
    with a device class in ``connector_cover_classes``."""
    conn = store.get(user, ADDON)
    if conn is None:
        return False
    data = args.get("service_data") or {}
    entity = str(args.get("entity_id") or "")
    if not isinstance(data, dict) or any(k in data for k in _MORE_TARGETS) or not ha_api.valid_entity_id(entity):
        return False
    kind = entity.split(".", 1)[0].lower()
    domain, service = str(args.get("domain") or "").lower(), str(args.get("service") or "").lower()
    if domain != kind:
        return False
    if kind not in _names(setting(conn, APP_DOMAINS), DEFAULT_APP_DOMAINS) or service not in APP_SERVICES.get(kind, ()):
        return False
    if unusual_data(kind, data):
        return False
    if kind != "cover":
        return True
    known = ha_states.known_entities(user).get(entity)
    return known is not None and known.device_class.lower() in _names(setting(conn, APP_COVERS), DEFAULT_APP_COVERS)


# The values an ordinary call sets (finding A4): a set point people live with (°C, or °F on an imperial Home Assistant)
# and a volume short of loud. Beyond them a call asks, as anything outside the allow list does.
COMFORT_C, COMFORT_F, LOUD = (16.0, 30.0), (60.0, 86.0), 0.7
LOUDER = 20  # points a relative step up may be without counting as loud


def unusual_data(kind: str, data: Dict[str, Any]) -> bool:
    """``data`` (a call's ``service_data``) sets a value an ordinary call would not: a climate set point outside
    :data:`COMFORT_C` / :data:`COMFORT_F`, a media player's volume above :data:`LOUD`, or a value that is no number."""
    if kind == "climate":
        for key in ("temperature", "target_temp_high", "target_temp_low"):
            if key not in data:
                continue
            try:
                value = float(data[key])
            except (TypeError, ValueError):
                return True
            if not (COMFORT_C[0] <= value <= COMFORT_C[1] or COMFORT_F[0] <= value <= COMFORT_F[1]):
                return True
    if kind == "media_player" and "volume_level" in data:
        try:
            return not 0.0 <= float(data["volume_level"]) <= LOUD
        except (TypeError, ValueError):
            return True
    return False


def pin_service(user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    """``Connector(pin=)`` of control_home_device: for a connected app, exactly one entity and the service of
    that entity's own domain, nothing else (refused, never held: a ``homeassistant.restart``, a ``hassio`` or a
    ``script`` call named on a light cannot even be asked for), and no other target in ``service_data``
    (``entity_id``, ``area_id``, ``device_id``, ``floor_id``, ``label_id``). What the card shows is then what
    runs. Dana's own agent is not changed.

    Raises:
        ValueError: the call does not name one device and a service of its own domain (the sentence says why).
    """
    entity = str(args.get("entity_id") or "").strip()
    if not ha_api.valid_entity_id(entity) or "," in entity:
        raise ValueError("entity_id must be exactly one entity id (domain.object_id) from list_home_devices.")
    kind = entity.split(".", 1)[0].lower()
    domain = str(args.get("domain") or "").strip().lower()
    service = str(args.get("service") or "").strip().lower()
    if domain != kind:
        raise ValueError(f"The service's domain must be the device's own ({kind}): call {kind}.<service> on "
                         f"{entity}, nothing else.")
    if not re.fullmatch(r"[a-z0-9_]+", service):
        raise ValueError("service must be the name of one service of the device's domain (turn_on, set_temperature…).")
    data = args.get("service_data")
    if data is not None and not isinstance(data, dict):
        raise ValueError("service_data must be an object of the service's settings.")
    targets = sorted(str(k) for k in (data or {}) if str(k).lower() in _MORE_TARGETS)
    if targets:
        raise ValueError(f"service_data may not name another target ({', '.join(targets)}): one call acts on "
                         "entity_id alone.")
    return {**args, "entity_id": entity, "domain": domain, "service": service}


def always_asks(user: User, args: Dict[str, Any]) -> bool:
    """``Connector(ask=)`` of control_home_device: every call but those :func:`runs_without_asking`."""
    return not runs_without_asking(user, args)


def matters(args: Dict[str, Any]) -> bool:
    """``wary=`` of call_ha_service: in a turn of Dana's own agent that carries others' words (read now, or in
    an earlier turn still in the conversation), the calls a connected app could not make without its card ask
    first (:func:`always_asks`: a lock, the alarm, a garage door or a cover of another class, a script, a
    scene, an automation, a switch outside the domains the user lets apps use; core/trust.py)."""
    user = users.current()
    return user is None or always_asks(user, args)


# The covers a watch may be allowed to move without asking: blinds, never a way in (a door, a gate, a garage, a window).
_BLINDS = frozenset({"awning", "blind", "curtain", "shade", "shutter"})


def calm_ha_service(args: Dict[str, Any]) -> bool:
    """``calm=`` of call_ha_service: the ordinary calls an app may make without a card (:func:`runs_without_asking`:
    a light, a fan, the AC within a comfortable set point, a media player, a blind) run at once in a turn that
    carries others' words too (a shared screen, a web search): switching the user's own light is not what the
    taint guards against. A lock, the alarm, a script or a scene still ask."""
    user = users.current()
    return user is not None and runs_without_asking(user, args)


def may_stand(user: User, args: Dict[str, Any]) -> bool:
    """``standing=`` of call_ha_service, an allow list of its own (what the user lets connected apps do does not
    widen it): one device of a harmless kind (a light, a fan, the climate, a media player, a cover Dana has read
    as a blind), an ordinary service of that kind with ordinary values. A switch may be a gate's relay, so never
    one; nor a lock, the alarm, a script, a scene, or a device Dana does not know."""
    entity, data = str(args.get("entity_id") or "").lower(), args.get("service_data") or {}
    kind = entity.split(".", 1)[0]
    if (kind not in ("light", "fan", "climate", "media_player", "cover") or not ha_api.valid_entity_id(entity)
            or "," in entity or not isinstance(data, dict) or any(k in data for k in _MORE_TARGETS)
            or str(args.get("domain") or "").lower() != kind
            or str(args.get("service") or "").lower() not in APP_SERVICES[kind] or unusual_data(kind, data)):
        return False
    known = ha_states.known_entities(user).get(entity)
    return known is not None and (kind != "cover" or known.device_class.lower() in _BLINDS)


@addon.tool(acts_outside=True, describe=_describe_ha_service, shortcut=True, shortcut_describe=_shortcut_ha_service,
            standing=may_stand, wary=matters, calm=calm_ha_service, connector=Connector(
                "control_home_device", "Control a home device", stores={"service_data": ""}, gives="switching devices: lights and plugs, climate, and also locks, the garage and the alarm", ask=always_asks, pin=pin_service, others_text=True,
                description=("Call a Home Assistant service on one device: turn a light or switch on or off, set the "
                             "AC's temperature or mode, open or close a cover, play or pause media, run a script or "
                             "scene (e.g. light / turn_on with brightness 0-255, climate / set_temperature, cover / "
                             "set_cover_position with position 0-100). The entity id comes from list_home_devices; "
                             "the domain is always the entity's own and service_data names no other target. "
                             "The user approves the call in the Dana app unless they let this app control the home "
                             "without asking, and even then only switching, setting and playing lights, switches, "
                             "fans, climate, media players and blinds run at once; anything else always asks."),
                params={"entity_id": "The target entity ID (from list_home_devices)."}))
async def call_ha_service(
    conn: Connection,
    domain: str,
    service: str,
    entity_id: str,
    service_data: Optional[Dict[str, Any]] = None,
) -> str:
    """Call a Home Assistant service to control a device or trigger an automation.

    Use an entity_id from the Home Devices list in the system prompt, from this
    conversation, or from get_ha_exposed_entities. Never guess or make up entity_id values.

    Common domain/service combinations:
      - light        / turn_on (brightness 0-255, color_temp_kelvin), turn_off, toggle
      - switch       / turn_on, turn_off, toggle
      - climate      / set_temperature (temperature: float), set_hvac_mode (hvac_mode: str)
      - lock         / lock, unlock
      - cover        / open_cover, close_cover, stop_cover, set_cover_position (position: 0-100)
      - media_player / media_play, media_pause, media_stop, volume_set (volume_level: 0.0-1.0)
      - vacuum       / start, pause, stop, return_to_base
      - script       / turn_on
      - automation   / trigger, turn_on, turn_off
      - scene        / turn_on

    Args:
        domain: The HA service domain (e.g. 'light', 'switch', 'climate', 'cover').
        service: The service name (e.g. 'turn_on', 'set_temperature', 'open_cover').
        entity_id: The target entity ID (from the Home Devices list or get_ha_exposed_entities).
        service_data: Optional extra parameters (e.g. {'temperature': 22.5} or {'brightness': 200}).
    """
    if not ha_api.valid_entity_id(entity_id):
        return (f"Error: '{entity_id}' is not an entity id (domain.object_id): take one from the Home Devices "
                "list or get_ha_exposed_entities.")
    payload: Dict[str, Any] = {**(service_data or {}), "entity_id": entity_id}
    logger.info(f"Calling HA service {domain}.{service} on {entity_id} — {service_data}")
    try:
        r = await ha_api.post(conn, ha_api.service_path(domain, service), json_body=payload, timeout=30.0)
    except Exception as e:
        logger.error(f"Error calling HA service {domain}.{service}: {e}", exc_info=True)
        return f"Error: Failed to call Home Assistant service: {str(e).strip() or type(e).__name__}"
    if r.status_code not in (200, 201):
        return f"Error: HA returned HTTP {r.status_code} for {domain}.{service} on '{entity_id}': {r.text[:300]}"
    ha_pinned.record_use(conn.user, entity_id)
    extra = f" with {service_data}" if service_data else ""
    try:  # Home Assistant answers with the states the call changed
        now = next((c.get("state") for c in r.json() if c.get("entity_id") == entity_id), None)
    except (ValueError, TypeError, AttributeError):
        now = None
    return f"Done: called {domain}.{service} on '{entity_id}'{extra}." + (f" It is now {now}." if now else "")


# ---------------------------------------------------------------------------
# Tool 3 — get_media_players: what each player is doing and can do
# ---------------------------------------------------------------------------

@addon.tool(shortcut_prep=True, connector=Connector("list_media_players", "List TVs and media players", gives="your TVs and speakers and what they play",
                                                    others_text=True))
async def get_media_players(conn: Connection, player: Optional[str] = None) -> str:
    """The TVs and media players now: state, app or source, volume, what is playing, and what each can do (its real sources and apps). Use it before guessing a source or app name, or to answer what is on.

    Args:
        player: Only this player (entity id or name); default all.
    """
    try:
        found = await ha_players.load(conn)
    except Exception as e:
        return f"Error: Could not read the media players: {str(e).strip() or type(e).__name__}"
    if player:
        chosen = ha_players.pick(found, player, None)
        if isinstance(chosen, str):
            return chosen
        found = ha_players.siblings(found, chosen)
    if not found:
        return "No media players in Home Assistant."
    lines = []
    for p in found:
        head = f"{p.entity_id} | {p.name}" + (f" ({p.platform})" if p.platform else "")
        lines.append(f"{head}: {ha_players.describe_now(p)}"
                     + (" | playing: " + untrusted("a media player's title", p.title) if p.title else ""))
        if not p.available:
            continue
        same = [s.entity_id for s in ha_players.siblings(found, p)[1:]]
        if same:
            lines.append("  same device as " + ", ".join(same))
        if p.abilities():
            lines.append("  can: " + ", ".join(p.abilities()))
        if p.can(ha_players.SELECT_SOURCE) and p.sources:
            lines.append("  sources: " + ", ".join(p.sources))
        if p.apps:
            lines.append("  apps: " + ", ".join(a.title for a in p.apps))
    text = "\n".join(lines)
    return text if len(text) <= MAX_LIST_CHARS else text[:MAX_LIST_CHARS] + "\n[cut: pass player to narrow]"


# ---------------------------------------------------------------------------
# Tool 4 — tv_open: an app, a source, a link or a title on a TV / player
# ---------------------------------------------------------------------------

# How long tv_open waits for a TV to turn on, and for what it opened to show.
WAKE_SECONDS = 20.0
READBACK_SECONDS = 8.0
POLL_SECONDS = 1.0
LOST_SECONDS = 1.5  # a dead connection shows at once
APP_SECONDS = 5.0


async def _players_for(conn: Connection, target: Optional[str]) -> "Tuple[List[ha_players.Player], str]":
    """(the chosen player first, then its device's other players; or [] and the error)."""
    try:
        found = await ha_players.load(conn)
    except Exception as e:
        return [], f"Error: Could not read the media players: {str(e).strip() or type(e).__name__}"
    chosen = ha_players.pick(found, target, setting(conn, TV))
    if isinstance(chosen, str):
        return [], chosen
    return ha_players.siblings(found, chosen), ""


async def _turn_on(conn: Connection, group: List[ha_players.Player]) -> List[ha_players.Player]:
    """The group read again after turning it on, when it is off and one of them can (else as it was)."""
    if not all(p.off for p in group):
        return group
    starter = next((p for p in group if p.can(ha_players.TURN_ON)), None)
    if starter is None:
        return group
    await call_ha_service(conn, "media_player", "turn_on", starter.entity_id)
    deadline = asyncio.get_running_loop().time() + WAKE_SECONDS
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(POLL_SECONDS)
        group = await ha_players.reload(conn, group)
        if any(not p.off and p.available for p in group):
            break
    return group


async def _read_back(conn: Connection, group: List[ha_players.Player], acted: ha_players.Player) -> str:
    """What the group shows once something changed (at most READBACK_SECONDS), in words."""
    before = {p.entity_id: p.now() for p in group}
    deadline = asyncio.get_running_loop().time() + READBACK_SECONDS
    fresh = group
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(POLL_SECONDS)
        fresh = await ha_players.reload(conn, group)
        if any(p.now() != before[p.entity_id] for p in fresh):
            break
    changed = [p for p in fresh if p.now() != before[p.entity_id]]
    shown = next((p for p in changed if p.entity_id == acted.entity_id), None) or (changed[0] if changed else None)
    if shown is None:
        now = next(p for p in fresh if p.entity_id == acted.entity_id)
        return f"Nothing changed on the TV yet (it shows: {ha_players.describe_now(now)})."
    return f"Now: {shown.name} — {ha_players.describe_now(shown)}."


async def _connection_lost(conn: Connection, acted: ha_players.Player) -> bool:
    """Whether the player's connection turned out dead when it was used: Home Assistant (its Android TV Remote) then says
    the call was fine, drops the entity for a moment and connects again, and what was sent is gone."""
    before = (await ha_players.reload(conn, [acted]))[0] if not acted.since else acted
    deadline = asyncio.get_running_loop().time() + LOST_SECONDS
    lost = False
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(POLL_SECONDS / 2)
        now = (await ha_players.reload(conn, [acted]))[0]
        lost = lost or not now.available or (now.since != before.since and now.state == before.state)
        if lost and now.available:
            return True
        if now.now() != before.now() and now.available:
            return False
    return lost


async def _wait_for_app(conn: Connection, player: ha_players.Player, package: str) -> bool:
    deadline = asyncio.get_running_loop().time() + APP_SECONDS
    while True:
        if ha_players.shows((await ha_players.reload(conn, [player]))[0], package):
            return True
        if asyncio.get_running_loop().time() >= deadline:
            return False
        await asyncio.sleep(POLL_SECONDS)


async def _send(conn: Connection, plan: ha_players.Plan) -> str:
    """Do ``plan``, and see it arrive: again when the connection was dead, an app then over the TV's ADB."""
    res = await call_ha_service(conn, plan.domain, plan.service, plan.player.entity_id, plan.data)
    if not res.startswith("Error") and not plan.player.adb and await _connection_lost(conn, plan.player):
        logger.info(f"[HA] {plan.player.entity_id} was disconnected: sending again")
        res = await call_ha_service(conn, plan.domain, plan.service, plan.player.entity_id, plan.data)
    if not plan.package or plan.player.adb:
        return res
    if not res.startswith("Error") and await _wait_for_app(conn, plan.player, plan.package):
        return res
    adb = ha_players.adb_of(await ha_players.load(conn, with_apps=False), plan.player)
    if adb is None:
        return res
    logger.info(f"[HA] {plan.package} did not open through {plan.player.entity_id}: opening it over ADB")
    return await call_ha_service(conn, "media_player", "select_source", adb.entity_id, {"source": plan.package})


async def _search_and_play(conn: Connection, plan: ha_players.Plan) -> str:
    """media_player.search_media for the plan's title, then play_media of the first playable result."""
    try:
        r = await ha_api.post(conn, ha_api.service_path("media_player", "search_media"), timeout=30.0,
                              json_body={"entity_id": plan.player.entity_id, "search_query": plan.search},
                              flag="return_response")
        answer = (r.json().get("service_response") or {}).get(plan.player.entity_id) or {}
    except Exception as e:
        return f"Error: searching failed: {str(e).strip() or type(e).__name__}"
    hit = next((x for x in answer.get("result") or [] if x.get("can_play") and x.get("media_content_id")), None)
    if hit is None:
        return f"Error: {plan.player.name} found nothing playable for “{plan.search}”."
    plan.did = f"played “{hit.get('title') or plan.search}”"
    return await call_ha_service(conn, "media_player", "play_media", plan.player.entity_id,
                                 {"media_content_id": hit["media_content_id"],
                                  "media_content_type": hit.get("media_content_type") or "video"})


def _shortcut_open(user: Optional[User], args: Dict[str, Any]) -> str:
    return f"TV: open {args.get('what') or ''}".strip() + (f" in {args['app']}" if args.get("app") else "")


def _describe_open(user: Optional[User], a: Dict[str, Any]) -> Approval:
    """What opens, whole (a link's every character: what plays is all of it), in which app and on which player."""
    title = f"Open {quoted(a.get('what') or '')} on the TV" + (f" in {isolate(a['app'], 40)}" if a.get("app") else "")
    return Approval(title, "TV", "📺", title + "?", yes="Open", no="Don't",
                    facts=[("Opens", a.get("what")), ("In app", a.get("app")), ("Player", a.get("target_player"))])


# A link or an app's deep link: a scheme ("https://…", "netflix://…", "intent:…") or a bare "www." address.
_LINK_RE = re.compile(r"^\s*([a-z][a-z0-9+.\-]*:\S|www\.)", re.IGNORECASE)


def _known_player(user: User, target: Optional[str]) -> bool:
    """``target`` (an entity id or a name; none: the user's own TV) is one of the user's media players as
    Dana last read them from Home Assistant."""
    if not (target or "").strip():
        return True
    wanted = str(target).strip().lower()
    return any(entity_id.split(".", 1)[0] == "media_player" and wanted in (entity_id.lower(), e.name.strip().lower())
               for entity_id, e in ha_states.known_entities(user).items())


def pin_open(user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    """``Connector(pin=)`` of open_on_tv: for a connected app a link is a web link (``http`` or ``https``, or a
    bare ``www.`` address); an app's deep link or any other scheme (``intent:``, ``netflix://``, ``file:``) in
    ``what`` or ``app`` is refused, never held. Dana's own agent is not changed.

    Raises:
        ValueError: a link of another scheme.
    """
    for key in ("what", "app"):
        m = _LINK_RE.match(str(args.get(key) or ""))
        if m and m.group(1).lower() != "www." and m.group(1).split(":", 1)[0].lower() not in ("http", "https"):
            raise ValueError(f"{key}: only a web link (http or https) can be opened on the TV from a connected app.")
    return args


def opens_unknown(user: User, args: Dict[str, Any]) -> bool:
    """``Connector(ask=)`` of open_on_tv: a link or a deep link plays whatever it points at (``play_media``, which
    control_home_device never allows without asking), and a player Dana does not know is not the user's TV."""
    return any(bool(_LINK_RE.match(str(args.get(k) or ""))) for k in ("what", "app")) \
        or not _known_player(user, args.get("target_player"))


# Where a link to a title may point without asking: the big streaming services' own pages. Opening one on the
# user's own TV shows a title and does nothing else; any other address (an unknown site, an app's deep link) asks.
STREAMING_HOSTS = ("tv.apple.com", "netflix.com", "youtube.com", "youtu.be", "disneyplus.com", "max.com",
                   "hbomax.com", "primevideo.com", "hulu.com", "paramountplus.com", "peacocktv.com", "tv.youtube.com")


def streaming_link(value: Any) -> bool:
    """``value`` is an https link to a streaming service's own page (:data:`STREAMING_HOSTS`, with its subdomains)."""
    try:
        parts = urlsplit(str(value or "").strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in STREAMING_HOSTS)


def _asks_as_link(args: Dict[str, Any]) -> bool:
    """A link in ``what`` / ``app`` that is not a streaming service's page."""
    return any(bool(_LINK_RE.match(str(args.get(k) or ""))) and not streaming_link(args.get(k)) for k in ("what", "app"))


def opens_link(args: Dict[str, Any]) -> bool:
    """``wary=`` of open_on_tv: a link (an address someone else may have chosen) asks first in a turn of Dana's
    own agent carrying others' words, also read in an earlier turn (core/trust.py), unless it is a streaming
    service's own page (:data:`STREAMING_HOSTS`)."""
    return _asks_as_link(args)


def calm_open(args: Dict[str, Any]) -> bool:
    """``calm=`` of open_on_tv: an app, a source or a title, or a streaming service's page, on a player Dana knows
    (the user's own TV) runs at once in a turn that carries others' words too."""
    user = users.current()
    return user is not None and not _asks_as_link(args) and _known_player(user, args.get("target_player"))


@addon.tool(acts_outside=True, describe=_describe_open, shortcut=True, shortcut_describe=_shortcut_open,
            standing=lambda user, args: not opens_unknown(user, args), wary=opens_link, calm=calm_open, connector=Connector("open_on_tv", "Open something on the TV", stores={"what": "", "target_player": "", "app": ""}, gives="opening an app or a link on a TV", others_text=True, ask=opens_unknown,
                                pin=pin_open, params={
                "what": ("The app, source, link or title, as the user said it (names as list_media_players "
                         "gives them).")}))
async def tv_open(conn: Connection, what: str, target_player: Optional[str] = None, app: Optional[str] = None) -> str:
    """Open something on a TV or media player in one step: an app ('Netflix', 'YouTube', a package id), a source or input ('HDMI 1', 'Live TV'), a link (a title's URL on a streaming service, a YouTube link, an app deep link), or a title to find. It turns the TV on, picks the right service from what the player supports (source, app, link, search) and says what is on after. For a title the player cannot search, look up its link online and pass the URL.

    Args:
        what: The app, source, link or title, as the user said it (names from the prompt's player list).
        target_player: The player's entity id or name; default the user's TV.
        app: When `what` is a title to find inside an app, that app (e.g. what='Severance', app='Apple TV').
    """
    group, error = await _players_for(conn, target_player)
    if error:
        return error
    try:
        group = await _turn_on(conn, group)
    except Exception as e:
        logger.warning(f"Turning on {group[0].entity_id} failed: {e}", exc_info=True)
    plan = ha_players.plan_open(group, what, app)
    note = ""
    if isinstance(plan, str) and app:
        opened = ha_players.plan_open(group, app)  # cannot search inside it: open the app at least
        if isinstance(opened, ha_players.Plan):
            plan, note = opened, f" It cannot search inside {app} from here: find “{what}” there, or pass its link."
    if isinstance(plan, str):
        return plan
    if plan.search:
        res = await _search_and_play(conn, plan)
    else:
        res = await _send(conn, plan)
    if res.startswith("Error"):
        return res
    if plan.package and await _wait_for_app(conn, plan.player, plan.package):
        now = (await ha_players.reload(conn, [plan.player]))[0]
        return f"Done on {plan.player.entity_id}: {plan.did}. Now: {now.name} — {ha_players.describe_now(now)}." + note
    return f"Done on {plan.player.entity_id}: {plan.did}. " + await _read_back(conn, group, plan.player) + note


# ---------------------------------------------------------------------------
# Tool 5 — tv_volume: a level, a change, mute, in one call
# ---------------------------------------------------------------------------

MAX_STEPS = 30


def _shortcut_volume(user: Optional[User], args: Dict[str, Any]) -> str:
    if args.get("mute") is not None:
        return "TV: mute" if args["mute"] else "TV: unmute"
    if args.get("level") is not None:
        return f"TV: volume {args['level']}%"
    return f"TV: volume {int(args.get('change') or 0):+d}"


def _describe_volume(user: Optional[User], a: Dict[str, Any]) -> Approval:
    """Every change the call makes (mute, a level, a step), not only the first."""
    did = []
    if a.get("mute") is not None:
        did.append("mute" if a["mute"] else "unmute")
    if a.get("level") is not None:
        did.append(f"volume {a['level']}%")
    elif a.get("change"):
        did.append(f"volume {int(a['change']):+d}")
    title = "TV: " + (" and ".join(did) or "volume")
    return Approval(title, "TV", "📺", title + "?", yes="Go ahead", no="Don't", facts=[("Player", a.get("target_player"))])


def _loud(args: Dict[str, Any]) -> bool:
    """``wary=`` of tv_volume: a level above :data:`LOUD` (finding A4), or a step up of more than :data:`LOUDER`
    (the volume it starts from is not known here)."""
    try:
        return int(args.get("level") or 0) > LOUD * 100 or int(args.get("change") or 0) > LOUDER
    except (TypeError, ValueError):
        return True


@addon.tool(acts_outside=True, describe=_describe_volume, shortcut=True, shortcut_describe=_shortcut_volume,
            standing=lambda user, args: not _loud(args) and _known_player(user, args.get("target_player")),
            wary=_loud, connector=Connector("set_tv_volume", "Set the TV volume", stores={"target_player": ""},
            gives="a TV's volume"))
async def tv_volume(conn: Connection, target_player: Optional[str] = None, level: Optional[int] = None,
                    change: Optional[int] = None, mute: Optional[bool] = None) -> str:
    """Set a TV's or player's volume at once: an exact level, a relative change (louder / quieter), or mute. Says the volume after.

    Args:
        target_player: The player's entity id or name; default the user's TV.
        level: The volume, 0-100.
        change: Up (+) or down (-) by this many points, e.g. +10 for "louder", -5 for "a bit quieter"; on a player that reports no level each point is one press of volume up / down (at most 30).
        mute: True to mute, False to unmute.
    """
    if level is None and change is None and mute is None:
        return "Error: pass level, change or mute."
    group, error = await _players_for(conn, target_player)
    if error:
        return error
    did = []
    if mute is not None:
        p = next((x for x in group if x.can(ha_players.VOLUME_MUTE)), None)
        if p is None:
            return f"Error: {group[0].name} cannot be muted from Home Assistant."
        res = await call_ha_service(conn, "media_player", "volume_mute", p.entity_id, {"is_volume_muted": bool(mute)})
        if res.startswith("Error"):
            return res
        did.append("muted" if mute else "unmuted")
    if level is not None or change:
        settable = next((x for x in group if x.can(ha_players.VOLUME_SET) and (x.volume is not None or level is not None)),
                        None)
        stepper = next((x for x in group if x.can(ha_players.VOLUME_STEP)), None)
        if settable is not None:
            target = level if level is not None else round((settable.volume or 0) * 100) + int(change or 0)
            target = max(0, min(100, int(target)))
            res = await call_ha_service(conn, "media_player", "volume_set", settable.entity_id,
                                        {"volume_level": round(target / 100, 2)})
            if res.startswith("Error"):
                return res
            did.append(f"volume set to {target}%")
        elif stepper is not None and change:
            presses = min(abs(int(change)), MAX_STEPS)
            service = "volume_up" if change > 0 else "volume_down"
            for _ in range(presses):
                res = await call_ha_service(conn, "media_player", service, stepper.entity_id)
                if res.startswith("Error"):
                    return res
            did.append(f"volume {'up' if change > 0 else 'down'} {presses} step{'s' if presses != 1 else ''}")
        else:
            return (f"Error: {group[0].name} cannot " + ("set an exact level" if level is not None else "change volume")
                    + " from Home Assistant" + (" (try change, it steps the volume)" if stepper and level is not None
                                                else "") + ".")
    fresh = await ha_players.reload(conn, group)
    shown = next((p for p in fresh if p.volume is not None), fresh[0])
    return f"Done: {', '.join(did)} on {shown.entity_id}. Now: {ha_players.describe_now(shown)}."


# ---------------------------------------------------------------------------
# Tool 6 — control_android_tv: ADB (channels, remote keys, shell commands)
# ---------------------------------------------------------------------------

NOT_READY = ("off", "standby", "unavailable", "unknown")
TvAction = Literal["watch_channel", "send_key", "run_command"]
TV_ACTIONS = get_args(TvAction)


def _tv_entities(entity_id: str) -> Tuple[str, str]:
    """(the ADB media_player, the base name) of a TV entity (``media_player.x`` or ``media_player.x_adb``)."""
    base = entity_id.split(".")[-1].removesuffix("_adb")
    return f"media_player.{base}_adb", base


async def _wake_tv(conn: Connection, entity_id: str, timeout: float = 30.0) -> None:
    """Turn the TV on when its ADB entity is off, then wait (at most ``timeout``) until ADB answers."""
    adb, base = _tv_entities(entity_id)
    state = await ha_api.fetch_state(conn, adb) or await ha_api.fetch_state(conn, entity_id)
    if state and state.get("state") not in NOT_READY:
        return
    main = f"media_player.{base}"
    await call_ha_service(conn, "media_player", "turn_on", main if await ha_api.fetch_state(conn, main) else entity_id)
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(1.5)
        state = await ha_api.fetch_state(conn, adb) or await ha_api.fetch_state(conn, entity_id)
        if state and state.get("state") not in NOT_READY:
            return
    logger.warning(f"[HA] the TV's ADB entity {adb} was not ready after {timeout:.0f}s")


def _tv_command(action: str, channel_command: Optional[str], channel: Optional[str],
                command: Optional[str]) -> Tuple[Optional[str], str]:
    """(the ADB command, what it does) for an action, or (None, an error) when an argument is missing or wrong."""
    if action == "watch_channel":
        if not channel_command:
            return None, ("Error: no channel command is set up (the Home Assistant addon's TV channel command "
                          "setting); use tv_open or send_key instead.")
        if not channel or not re.fullmatch(r"\d{1,5}", str(channel).strip()):
            return None, "Error: 'channel' must be a channel number for action 'watch_channel'."
        return channel_command.replace("{channel}", str(channel).strip()), f"tuned to channel {str(channel).strip()}"
    if not command:
        return None, f"Error: 'command' is required for action '{action}'."
    return command, f"sent key {command}" if action == "send_key" else "ran the command"


def _shortcut_tv_allowed(args: Dict[str, Any]) -> bool:
    return str(args.get("action") or "").lower() != "run_command"


def _shortcut_tv_describe(user: Optional[User], args: Dict[str, Any]) -> str:
    action = str(args.get("action") or "").replace("_", " ")
    detail = next((str(args[k]) for k in ("channel", "command") if args.get(k)), "")
    return f"TV: {action} {detail}".strip()


def _describe_tv(user: Optional[User], a: Dict[str, Any]) -> Approval:
    detail = a.get("channel") or a.get("command") or ""
    title = f"TV: {str(a.get('action') or 'command').replace('_', ' ')}" + (f" {quoted(detail)}" if detail else "")
    return Approval(title, "TV", "📺", title + "?", yes="Go ahead", no="Don't", facts=[("Device", a.get("entity_id"))])


_REMOTE_KEY = re.compile(r"[A-Z][A-Z0-9_]{0,30}")  # HOME, VOLUME_UP: never a shell command, which is lower case


def _tv_matters(args: Dict[str, Any]) -> bool:
    """``wary=`` of control_android_tv: everything but what a remote does (a channel by its number, one key), so a
    shell command asks in a conversation that read others' words, and "put on channel 15" does not."""
    action = str(args.get("action") or "").strip().lower()
    if action == "watch_channel":
        return not re.fullmatch(r"\d{1,5}", str(args.get("channel") or "").strip(), re.ASCII)
    return action != "send_key" or not _REMOTE_KEY.fullmatch(str(args.get("command") or ""))


@addon.tool(stores={"channel": "", "command": ""}, acts_outside=True, wary=_tv_matters, describe=_describe_tv, shortcut=_shortcut_tv_allowed,
            shortcut_describe=_shortcut_tv_describe)
async def control_android_tv(
    conn: Connection,
    action: TvAction,
    entity_id: Optional[str] = None,
    channel: Optional[str] = None,
    command: Optional[str] = None,
) -> str:
    """Android / Google TV over ADB: tune a channel, press a remote key, or run an ADB shell command and get its output. Turns the TV on first. Apps, sources and links: tv_open; volume: tv_volume.

    Args:
        action: watch_channel (channel; needs the user's tv_channel_command setting), send_key (command), run_command (command).
        entity_id: The TV's ADB media_player entity; default the user's TV (tv_entity setting).
        channel: Channel number.
        command: A key for send_key ('HOME', 'BACK', 'UP', 'ENTER'), or an ADB shell command for run_command ('dumpsys battery').
    """
    action = (action or "").strip().lower()
    if action not in TV_ACTIONS:
        return f"Error: Unknown action '{action}'. Use one of: {', '.join(TV_ACTIONS)} (apps and links: tv_open)."
    entity_id = entity_id or setting(conn, TV)
    if not entity_id:
        return ("Error: no TV given and none set up: pass entity_id (a media_player entity) or set "
                "the TV entity in the Home Assistant addon's settings.")
    adb_cmd, did = _tv_command(action, setting(conn, TV_CHANNEL), channel, command)
    if adb_cmd is None:
        return did
    try:
        await _wake_tv(conn, entity_id)
    except Exception as e:
        logger.warning(f"Error waking the TV: {e}", exc_info=True)

    res = await call_ha_service(conn, "androidtv", "adb_command", entity_id, {"command": adb_cmd})
    if res.startswith("Error"):
        return res
    if action == "run_command":
        await asyncio.sleep(1.0)
        adb, _ = _tv_entities(entity_id)
        s = await ha_api.fetch_state(conn, adb) or await ha_api.fetch_state(conn, entity_id) or {}
        output = str((s.get("attributes") or {}).get("adb_response") or "")
        if not output:
            return "Command sent; it returned no output (yet)."
        return "Command output:\n" + (output if len(output) <= MAX_LIST_CHARS
                                       else output[:MAX_LIST_CHARS] + "\n[cut: narrow the command, e.g. with | head]")
    return f"Done on '{entity_id}': {did}."
