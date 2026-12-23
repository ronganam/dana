"""The Home Assistant home map: the entities exposed to the assistant (ids,
names, aliases; no state) and the media players with their sources and apps
(:mod:`.players`; no state), cached per connection for the user's system
prompt (the addon's prompt section)."""

import asyncio
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from core import users
from core.users import User
from core.addons import Connection, store
from addons.homeassistant import client as ha_api, players as ha_players
from addons.homeassistant.config import ADDON

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Home map — the exposed entities for the agent's system prompt
# ---------------------------------------------------------------------------
# A stable listing (entity_id, name, aliases; no state) so the model can call
# call_ha_service without a discovery round trip. Reading it never waits on HA:
# get_home_map() returns the cached text at once and refreshes in the
# background once it is older than HA_HOME_MAP_TTL_SECONDS. One cache per
# connection (user + host + token): a user never sees another user's map.

HOME_MAP_TTL_SECONDS = float(os.getenv("HA_HOME_MAP_TTL_SECONDS", "600"))
# After a failed refresh, wait at most this long before trying again.
HOME_MAP_RETRY_SECONDS = 60.0
# Upper bound for one refresh, so a hung HA connection cannot block later ones.
HOME_MAP_FETCH_TIMEOUT = 30.0
# What a person names when they ask for something at home (core/spoken_words.py): not its sensors.
SPOKEN_DOMAINS = ("light", "switch", "fan", "cover", "climate", "media_player", "lock", "vacuum", "scene", "script")


@dataclass
class HomeMapCache:
    """One connection's cached map."""
    text: str = ""
    players: str = ""  # players.summary of the media players
    devices: Dict[str, Tuple[str, str]] = field(default_factory=dict)  # entity id -> (name, area); not in the prompt
    next_refresh: float = 0.0  # time.monotonic(); 0 = refresh on first read
    task: Optional["asyncio.Task[str]"] = None


_caches: Dict[Tuple[str, str, str], HomeMapCache] = {}


def cache_for(conn: Connection) -> HomeMapCache:
    """The cache of ``conn``'s Home Assistant (a new token or host starts empty)."""
    key = ha_api.signature(conn)
    cache = _caches.get(key)
    if cache is None:
        for old in [k for k in _caches if k[0] == conn.user.id]:
            del _caches[old]  # the user's previous host / token
        cache = _caches[key] = HomeMapCache()
    return cache


def _name(eid: str, registry_map: Dict[str, Dict[str, Any]], states_map: Dict[str, Dict[str, Any]]) -> str:
    """An entity's name as the map shows it: the registry's, else its friendly name, else its id."""
    name = (registry_map.get(eid) or {}).get("name") or eid
    if name == eid:
        name = (states_map.get(eid) or {}).get("attributes", {}).get("friendly_name") or eid
    return str(name)


def device_names(exposed_ids: Set[str], registry_map: Dict[str, Dict[str, Any]],
                 states_map: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Tuple[str, str]]:
    """Each exposed entity's (name, area) as the map knows them; the name is "" when it has none but its
    id, the area "" when Home Assistant gave none. For words a person reads (an approval card), never
    for the prompt."""
    states_map = states_map or {}
    out: Dict[str, Tuple[str, str]] = {}
    for eid in exposed_ids:
        name = _name(eid, registry_map, states_map)
        out[eid] = ("" if name == eid else name.strip(), str((registry_map.get(eid) or {}).get("area") or "").strip())
    return out


def format_home_map(exposed_ids: Set[str], registry_map: Dict[str, Dict[str, Any]],
                    states_map: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    """Render exposed entities as `entity_id | name  aliases: ...` lines grouped
    by domain. States are used only for the friendly-name fallback, never shown."""
    states_map = states_map or {}
    by_domain: Dict[str, List[str]] = {}
    for eid in sorted(exposed_ids):
        reg = registry_map.get(eid, {"name": eid, "aliases": []})
        name = _name(eid, registry_map, states_map)
        line = f"{eid} | {name}"
        if reg["aliases"]:
            line += f"  aliases: {', '.join(reg['aliases'])}"
        by_domain.setdefault(eid.split(".")[0], []).append(line)

    lines: List[str] = []
    for domain in sorted(by_domain):
        lines.append(f"[{domain}]")
        lines.extend(f"  {line}" for line in by_domain[domain])
    return "\n".join(lines)


async def refresh_home_map(conn: Connection) -> str:
    """Fetch ``conn``'s home map from its HA and cache it. A failure keeps the
    old map and is logged, never raised. Returns the cached map."""
    cache = cache_for(conn)
    started = time.monotonic()
    try:
        registry_result, states_result = await asyncio.wait_for(
            asyncio.gather(ha_api.fetch_registry(conn), ha_api.fetch_all_states(conn), return_exceptions=True),
            timeout=HOME_MAP_FETCH_TIMEOUT,
        )
        if isinstance(registry_result, BaseException):
            raise registry_result
        exposed_ids, registry_map = registry_result
        # States only supply friendly-name fallbacks; the map works without them.
        states_map = states_result if isinstance(states_result, dict) else None
        new_map = format_home_map(exposed_ids, registry_map, states_map)
        devices = device_names(exposed_ids, registry_map, states_map)
        if states_map is not None:
            cache.players = ha_players.summary(await ha_players.load(conn, list(states_map.values())))
    except asyncio.CancelledError:
        raise
    except Exception as e:
        cache.next_refresh = time.monotonic() + min(HOME_MAP_TTL_SECONDS, HOME_MAP_RETRY_SECONDS)
        err_msg = str(e).strip() or type(e).__name__
        logger.warning(f"[HA] Home map refresh for user {conn.user.id} failed, keeping the cached one: {err_msg}")
        return cache.text

    if new_map != cache.text:
        logger.info(f"[HA] Home map of user {conn.user.id} updated: {len(exposed_ids)} entities, "
                    f"{len(new_map)} chars ({time.monotonic() - started:.1f}s).")
    cache.text = new_map
    cache.devices = devices
    cache.next_refresh = time.monotonic() + HOME_MAP_TTL_SECONDS
    return cache.text


def _schedule_refresh(conn: Connection) -> Optional["asyncio.Task[str]"]:
    """Start a background refresh unless one is running or there is no loop."""
    cache = cache_for(conn)
    if cache.task is not None and not cache.task.done():
        return cache.task
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    with users.acting_as(conn.user):
        cache.task = loop.create_task(refresh_home_map(conn))
    return cache.task


def get_home_map(conn: Connection) -> str:
    """``conn``'s cached home map ("" when nothing is cached yet). Never
    waits: a stale map is returned as is and refreshed in the background."""
    cache = cache_for(conn)
    if time.monotonic() >= cache.next_refresh:
        _schedule_refresh(conn)
    return cache.text


_MAP_LINE = re.compile(r"^\s+([a-z0-9_]+\.[a-z0-9_]+) \|", re.MULTILINE)


def exposed_ids(conn: Connection) -> List[str]:
    """The entity ids in ``conn``'s cached home map, in its order (never fetches)."""
    return _MAP_LINE.findall(cache_for(conn).text)


def cached_text(user: Optional[User]) -> str:
    """``user``'s cached home map ("" without the addon)."""
    conn = store.get(user, ADDON) if user is not None else None
    return get_home_map(conn) if conn is not None else ""


def known_devices(user: Optional[User]) -> Dict[str, Tuple[str, str]]:
    """``user``'s exposed entities as (name, area) from the cached map ({} without the addon or before the
    first read; never fetches). A map cached without areas (an older read) gives its names with no area."""
    conn = store.get(user, ADDON) if user is not None else None
    if conn is None:
        return {}
    get_home_map(conn)  # refreshes in the background when stale
    cache = cache_for(conn)
    if cache.devices:
        return dict(cache.devices)
    out: Dict[str, Tuple[str, str]] = {}
    for line in cache.text.splitlines():
        eid, _, rest = line.strip().partition(" | ")
        if rest:
            name = rest.split("  aliases:")[0].strip()
            out[eid] = ("" if name == eid else name, "")
    return out


def prompt_section(user: User) -> str:
    """The addon's section of ``user``'s system prompt: their home map and media
    players ("" when nothing is cached yet). Never waits on HA."""
    text = cached_text(user)
    if not text:
        return ""
    conn = store.get(user, ADDON)
    players = cache_for(conn).players if conn is not None else ""
    out = (
        "\n\n--- HOME DEVICES (Home Assistant) ---\n"
        "The smart-home entities exposed to you, as `entity_id | name  aliases`. These ids are verified: "
        "use them directly with call_ha_service. Call get_ha_exposed_entities only when you need a "
        "device's current state, or when the device asked for is not in this list.\n"
        f"{text}\n"
    )
    if players:
        out += (
            "TV and media players, as `entity_id | name (integration) | what it can do | sources | apps`: "
            "open an app, a source / input or a link with tv_open (it picks the service, turns the TV on and "
            "says what is on after); volume with tv_volume (level, or change for louder / quieter); "
            "get_media_players for what is playing now. These are their real sources and apps: never guess "
            "other names.\n"
            f"{players}\n"
        )
    return out + "-----------------------------------"


def warm_home_map(conn: Connection) -> Optional["asyncio.Task[str]"]:
    """Fill ``conn``'s cache in the background."""
    return _schedule_refresh(conn)
