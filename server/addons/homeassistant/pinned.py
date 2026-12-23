"""Pinned home controls: the Home Assistant entities a user keeps at hand as
tiles (Now's ``home`` section, the clients' Home page; docs/access.md, "Home
Assistant", "Pinned home controls").

Per user: the ids they pinned, in their order (``ha_pinned``), or — never
chosen — up to :data:`DEFAULT_COUNT` defaults from the entities exposed to
Dana in their Home Assistant (lights, switches, media players, covers,
climate), those they control most from Dana first (``ha_entity_use``: every
call_ha_service, ``POST /api/ha/service`` and tile toggle counts), then by
domain and name. A tile: ``{entity_id, name, domain, state, is_on, can_toggle,
icon?, unit?}``.
"""

import asyncio
import datetime
import json
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.db import get_db_connection
from core.users import User
from core.addons import Connection
from addons.homeassistant import client as ha_client, home_map

logger = logging.getLogger(__name__)

DEFAULT_COUNT = 8
MAX_PINNED = 24
# The domains the defaults come from, in the order they are offered.
DEFAULT_DOMAINS = ("light", "media_player", "climate", "cover", "switch")
# Domains whose ``toggle`` service a tile's tap calls.
TOGGLE_DOMAINS = ("light", "switch", "fan", "input_boolean", "media_player", "cover", "automation")
# The car's Home tab (Android Auto) in the order things matter on the road: the way in, then the air, then the rest.
CAR_FIRST = ("cover", "climate")
CAR_WAY_IN = ("gate", "garage", "garage_door", "door")  # a cover's device_class
OFF_STATES = ("off", "closed", "standby", "idle", "unavailable", "unknown", "locked")
# Now waits this long for Home Assistant before showing the last states it had.
NOW_WAIT_SECONDS = 1.5

# Per user: the last states read for their tiles (Now shows these when Home Assistant is slow).
_last_states: Dict[str, Dict[str, Dict[str, Any]]] = {}


def _utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


# --- Storage ---------------------------------------------------------------------

def chosen(user: User) -> Optional[List[str]]:
    """The ids ``user`` pinned, in order; None when they never chose (the defaults apply)."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT entity_ids FROM ha_pinned WHERE user_id = ?", (user.id,)).fetchone()
    if row is None:
        return None
    try:
        ids = json.loads(row["entity_ids"] or "[]")
    except ValueError:
        return []
    return [i for i in ids if isinstance(i, str) and ha_client.valid_entity_id(i)] if isinstance(ids, list) else []


def clean_ids(value: Any) -> List[str]:
    """The ``entity_ids`` of a PUT, checked: a list of entity ids (duplicates
    dropped, order kept, at most :data:`MAX_PINNED`).

    Raises:
        ValueError: not a list of entity ids, or too many.
    """
    if not isinstance(value, list):
        raise ValueError("entity_ids must be a list of entity ids")
    out: List[str] = []
    for v in value:
        if not isinstance(v, str) or not ha_client.valid_entity_id(v.strip()):
            raise ValueError(f"'{str(v)[:80]}' is not an entity id (domain.object_id)")
        if v.strip() not in out:
            out.append(v.strip())
    if len(out) > MAX_PINNED:
        raise ValueError(f"at most {MAX_PINNED} pinned controls")
    return out


def save(user: User, entity_ids: Sequence[str]) -> None:
    """Pin exactly ``entity_ids`` for ``user`` (an empty list pins nothing, and stays so)."""
    with get_db_connection() as conn:
        conn.execute("INSERT INTO ha_pinned (user_id, entity_ids, updated_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(user_id) DO UPDATE SET entity_ids = excluded.entity_ids, "
                     "updated_at = excluded.updated_at", (user.id, json.dumps(list(entity_ids)), _utc()))
        conn.commit()


def reset(user: User) -> None:
    """Back to the defaults."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM ha_pinned WHERE user_id = ?", (user.id,))
        conn.commit()


def record_use(user: Optional[User], entity_id: str) -> None:
    """``user`` controlled ``entity_id`` from Dana (orders the defaults). Never raises."""
    if user is None or not ha_client.valid_entity_id(entity_id or ""):
        return
    try:
        with get_db_connection() as conn:
            conn.execute("INSERT INTO ha_entity_use (user_id, entity_id, uses, last_used) VALUES (?, ?, 1, ?) "
                         "ON CONFLICT(user_id, entity_id) DO UPDATE SET uses = uses + 1, "
                         "last_used = excluded.last_used", (user.id, entity_id, _utc()))
            conn.commit()
    except Exception:
        logger.warning("[HA] recording a control's use failed", exc_info=True)


def uses(user: User) -> Dict[str, Tuple[int, str]]:
    """entity id → (uses, last used) for ``user``."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT entity_id, uses, last_used FROM ha_entity_use WHERE user_id = ?",
                            (user.id,)).fetchall()
    return {r["entity_id"]: (int(r["uses"]), r["last_used"]) for r in rows}


# --- Tiles ---------------------------------------------------------------------------

def is_on(domain: str, state: Any) -> Optional[bool]:
    """Whether the entity reads as on / open / playing (None for a reading: a sensor, unavailable)."""
    s = str(state or "").lower()
    if s in ("unavailable", "unknown", ""):
        return None
    if domain == "sensor":
        return None
    return s not in OFF_STATES


def tile(entity_id: str, state: Optional[Dict[str, Any]], toggles: Sequence[str] = TOGGLE_DOMAINS) -> Dict[str, Any]:
    """One tile from a Home Assistant state object (None: unknown → ``unavailable``); ``toggles``: the domains a tap
    switches."""
    domain = entity_id.split(".", 1)[0]
    attrs = (state or {}).get("attributes") or {}
    value = (state or {}).get("state") or "unavailable"
    out: Dict[str, Any] = {"entity_id": entity_id, "name": attrs.get("friendly_name") or entity_id,
                           "domain": domain, "state": value, "is_on": is_on(domain, value),
                           "can_toggle": domain in toggles and value != "unavailable"}
    if attrs.get("icon"):
        out["icon"] = attrs["icon"]
    if attrs.get("unit_of_measurement"):
        out["unit"] = attrs["unit_of_measurement"]
    if domain == "climate" and attrs.get("current_temperature") is not None:
        out["current_temperature"] = attrs["current_temperature"]
    return out


def default_ids(user: User, conn: Connection, states: Dict[str, Dict[str, Any]],
                count: Optional[int] = DEFAULT_COUNT) -> List[str]:
    """Up to ``count`` entities for a user who never chose: the
    exposed ones (all of the domains when the home map is not known yet) of
    :data:`DEFAULT_DOMAINS` that exist, most used first, then by domain and name.
    A switch is offered only once the user has used it: most switches are a
    device's settings (a robot vacuum's "Mop drying", a plug's child lock), not
    things to flip from a home screen, and Home Assistant's states don't say which."""
    exposed = set(home_map.exposed_ids(conn))
    candidates = [eid for eid in states if eid.split(".", 1)[0] in DEFAULT_DOMAINS
                  and (not exposed or eid in exposed)
                  and str(states[eid].get("state") or "") != "unavailable"]
    used = uses(user)
    candidates = [eid for eid in candidates if not eid.startswith("switch.") or used.get(eid, (0, ""))[0] > 0]

    def name(eid: str) -> str:
        return str(((states[eid].get("attributes") or {}).get("friendly_name")) or eid).lower()

    # stable sorts, last key first: most uses, the latest use breaking a tie, then the domain order and the name
    ordered = sorted(candidates, key=lambda e: (DEFAULT_DOMAINS.index(e.split(".", 1)[0]), name(e)))
    ordered.sort(key=lambda e: used.get(e, (0, ""))[1], reverse=True)
    ordered.sort(key=lambda e: used.get(e, (0, ""))[0], reverse=True)
    return ordered[:count]


async def _states(conn: Connection) -> Dict[str, Dict[str, Any]]:
    return {s.get("entity_id"): s for s in await ha_client.cached_states(conn) if s.get("entity_id")}


async def _states_or_last(user: User, conn: Connection,
                          wait: Optional[float] = None) -> Tuple[Dict[str, Dict[str, Any]], bool]:
    """The states now and True, or the last ones read and False when Home Assistant did not answer (in ``wait``)."""
    try:
        fetch = _states(conn)
        states = _last_states[user.id] = await (asyncio.wait_for(fetch, wait) if wait else fetch)
        return states, True
    except Exception as e:
        logger.info(f"[HA] pinned controls of user {user.id}: Home Assistant did not answer ({type(e).__name__})")
        return _last_states.get(user.id) or {}, False


async def pinned(user: User, conn: Connection, wait: Optional[float] = None) -> Dict[str, Any]:
    """``{pinned: [tile], custom, reachable}`` for ``user``: their pinned
    controls (``custom`` true) or the defaults, with their states. ``wait``:
    seconds to wait for Home Assistant before using the last states read
    (``reachable`` false when it did not answer)."""
    states, reachable = await _states_or_last(user, conn, wait)
    ids = chosen(user)
    custom = ids is not None
    if ids is None:
        ids = default_ids(user, conn, states)
    return {"pinned": [tile(eid, states.get(eid)) for eid in ids], "custom": custom, "reachable": reachable}


def car_ids(user: User, conn: Connection, states: Dict[str, Dict[str, Any]]) -> List[str]:
    """The controls of the car's Home tab: exactly what the user pinned, in their order; until they chose, the
    defaults with the way in first (a gate, a garage door, then other covers they opened from Dana), then the air
    conditioning they used, then the rest."""
    ids = chosen(user)
    if ids is not None:
        return ids
    used = uses(user)

    def rank(eid: str) -> int:
        domain = eid.split(".", 1)[0]
        if domain == "cover" and str((states[eid].get("attributes") or {}).get("device_class") or "") in CAR_WAY_IN:
            return 0
        return 1 + CAR_FIRST.index(domain) if domain in CAR_FIRST and eid in used else 1 + len(CAR_FIRST)

    return sorted(default_ids(user, conn, states, count=None), key=rank)[:DEFAULT_COUNT]


async def car(user: User, conn: Connection) -> Dict[str, Any]:
    """``{pinned: [tile], custom, reachable}`` for the car's Home tab (:func:`car_ids`); there a tap also switches
    the air conditioning on and off (its temperature waits for the phone)."""
    states, reachable = await _states_or_last(user, conn)
    toggles = (*TOGGLE_DOMAINS, "climate")
    return {"pinned": [tile(eid, states.get(eid), toggles) for eid in car_ids(user, conn, states)],
            "custom": chosen(user) is not None, "reachable": reachable}


def _service(domain: str, on: Optional[bool]) -> str:
    """The service of a tap: ``toggle``, or the one that gets it to ``on``."""
    if on is None:
        return "toggle"
    if domain == "cover":
        return "open_cover" if on else "close_cover"
    return "turn_on" if on else "turn_off"


async def toggle(user: User, conn: Connection, entity_id: str, on: Optional[bool] = None) -> Dict[str, Any]:
    """Toggle ``entity_id`` (``<domain>.toggle``) and return its tile afterwards. ``on``: what the user meant it to
    become (a cover: open), so a tap on a state that changed meanwhile never does the opposite.

    Raises:
        ValueError: not an entity id, or its domain has no toggle.
        RuntimeError: Home Assistant refused or could not be reached (the sentence to show).
    """
    if not ha_client.valid_entity_id(entity_id):
        raise ValueError("not an entity id")
    domain = entity_id.split(".", 1)[0]
    if domain not in TOGGLE_DOMAINS and domain != "climate":
        raise ValueError(f"a {domain} can't be switched on and off from a tile")
    try:
        r = await ha_client.post(conn, ha_client.service_path(domain, _service(domain, on)), json_body={"entity_id": entity_id},
                                 timeout=10.0)
    except Exception as e:
        logger.warning(f"[HA] toggle {entity_id} for user {user.id} failed: {type(e).__name__}: {e}")
        raise RuntimeError("Home Assistant didn't answer.")
    if r.status_code not in (200, 201):
        logger.warning(f"[HA] toggle {entity_id} for user {user.id}: HTTP {r.status_code} {r.text[:200]}")
        raise RuntimeError(f"Home Assistant refused it (HTTP {r.status_code}).")
    record_use(user, entity_id)
    ha_client.forget_cached_states(conn)
    changed = None
    try:  # Home Assistant answers with the states the call changed
        changed = next((c for c in r.json() if isinstance(c, dict) and c.get("entity_id") == entity_id), None)
    except (ValueError, TypeError):
        pass
    if changed is None:
        changed = await ha_client.fetch_state(conn, entity_id)
    return tile(entity_id, changed)
