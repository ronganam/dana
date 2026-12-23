"""HTTP routes of the homeassistant addon: proxies to the caller's own Home
Assistant for the web UI, the tablet and the TV (docs/dashboard.md).

- ``POST /api/ha/zones/import`` — copy their Home Assistant zones into their Dana zones
  (core/zones.py) → ``{added: [zone], skipped: [name]}``; 502 ``unreachable`` when HA fails
- ``GET /api/ha/state/{entity_id}``, ``GET /api/ha/states?ids=|domains=`` (compact tiles)
- ``POST /api/ha/service {domain, service, entity_id, service_data?}``
- ``GET /api/ha/pinned`` → ``{pinned: [tile], custom, reachable}`` (the caller's pinned home
  controls, or the defaults: addons/homeassistant/pinned.py); ``PUT /api/ha/pinned
  {entity_ids: [...]}`` pins exactly those, in that order (``{entity_ids: null}`` back to the
  defaults) → the same payload; ``POST /api/ha/pinned/toggle {entity_id, on?}`` → ``{ok, tile}``
- ``GET /api/ha/car`` → the same payload for the car's Home tab: until the user pinned their own,
  the gate and the garage first, then the air conditioning, which a tap switches there

403 ``not_connected`` without ``homeassistant``. Camera proxies are the cameras
addon's (addons/cameras/api.py).
"""

import logging

from aiohttp import web

from core import zones
from core.auth import request_user
from core.addons import store
from core.same_origin import json_body
from addons.homeassistant import client as ha_client, config as ha_config, pinned as ha_pinned

logger = logging.getLogger(__name__)


def _ha_conn(request: web.Request) -> store.Connection:
    """The request's user's Home Assistant connection (else the middleware
    answers 403 ``not_connected``)."""
    return store.require(request_user(request), ha_config.ADDON)


async def import_zones_api(request: web.Request) -> web.Response:
    """POST /api/ha/zones/import — the caller's Home Assistant zones copied
    into their own (a name they already have is skipped)."""
    user = request_user(request)
    conn = _ha_conn(request)
    try:
        found = await ha_client.zones(conn)
    except Exception as e:
        logger.warning(f"Zone import: Home Assistant failed for {user.name}: {type(e).__name__}")
        return web.json_response({"error": "unreachable", "detail": "Home Assistant could not be reached."},
                                 status=502)
    added, skipped = zones.import_zones(user, found)
    return web.json_response({"added": [z.to_dict() for z in added], "skipped": skipped})


async def ha_entity_state_api(request: web.Request) -> web.Response:
    """GET /api/ha/state/{entity_id} — proxy entity state from HA REST API."""
    entity_id = request.match_info.get("entity_id")
    if not entity_id:
        return web.json_response({"error": "entity_id is required"}, status=400)

    conn = _ha_conn(request)
    if not ha_client.valid_entity_id(entity_id):
        return web.json_response({"error": "not an entity id"}, status=400)
    try:
        r = await ha_client.get(conn, f"/api/states/{entity_id}", timeout=5.0)
        if r.status_code != 200:
            return web.json_response({"error": f"HA returned {r.status_code}"}, status=502)
        return web.json_response(r.json())
    except Exception as e:
        logger.error(f"Error fetching HA state for {entity_id}: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


# Attributes a client tile needs; everything else (entity pictures, long lists of
# effects, etc.) stays on the server so a TV polling every few seconds gets ~1 KB.
_HA_TILE_ATTRS = (
    "unit_of_measurement", "device_class", "icon",
    "current_temperature", "temperature", "target_temp_step", "min_temp", "max_temp",
    "hvac_modes", "hvac_action", "fan_mode",
    "brightness", "color_mode", "current_position", "battery_level",
    "media_title", "app_name", "source",
)


def compact_ha_states(states: list, ids: list[str] | None = None, domains: list[str] | None = None) -> list:
    """Filter HA /api/states to the requested ids (kept in request order) or domains,
    trimmed to what a control tile shows. Unknown ids come back as `unavailable`."""
    def compact(s: dict) -> dict:
        attrs = s.get("attributes") or {}
        entity_id = s.get("entity_id", "")
        return {
            "entity_id": entity_id,
            "domain": entity_id.split(".", 1)[0],
            "state": s.get("state"),
            "name": attrs.get("friendly_name") or entity_id,
            "attributes": {k: attrs[k] for k in _HA_TILE_ATTRS if k in attrs},
            "last_changed": s.get("last_changed"),
        }

    if ids:
        by_id = {s.get("entity_id"): s for s in states}
        out = []
        for entity_id in ids:
            s = by_id.get(entity_id)
            out.append(compact(s) if s else {
                "entity_id": entity_id, "domain": entity_id.split(".", 1)[0],
                "state": "unavailable", "name": entity_id, "attributes": {}, "last_changed": None,
            })
        return out
    wanted = set(domains or [])
    picked = [compact(s) for s in states if s.get("entity_id", "").split(".", 1)[0] in wanted]
    return sorted(picked, key=lambda s: (s["domain"], s["name"].lower()))


async def ha_states_api(request: web.Request) -> web.Response:
    """GET /api/ha/states?ids=a,b,c | ?domains=light,climate — compact entity states.

    `ids` returns exactly those entities in that order (control tiles); `domains`
    lists every entity of those domains (entity pickers)."""
    split = lambda v: [x.strip() for x in (v or "").split(",") if x.strip()]
    ids, domains = split(request.query.get("ids")), split(request.query.get("domains"))
    if not ids and not domains:
        return web.json_response({"error": "ids or domains is required"}, status=400)
    conn = _ha_conn(request)
    try:
        states = await ha_client.cached_states(conn)
    except Exception as e:
        logger.warning(f"HA states proxy failed: {e}")
        return web.json_response({"error": str(e)}, status=502)
    return web.json_response(compact_ha_states(states, ids=ids, domains=domains))


async def ha_call_service_api(request: web.Request) -> web.Response:
    """POST /api/ha/service — call a HA service (climate.set_temperature, etc.)."""
    try:
        data = await json_body(request)
    except Exception:
        return web.json_response({"error": "Invalid JSON body"}, status=400)

    domain = (data.get("domain") or "").strip()
    service = (data.get("service") or "").strip()
    entity_id = (data.get("entity_id") or "").strip()
    service_data = data.get("service_data") or {}

    if not domain or not service or not entity_id:
        return web.json_response({"error": "domain, service, and entity_id are required"}, status=400)

    conn = _ha_conn(request)
    try:
        path = ha_client.service_path(domain, service)
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    if not isinstance(service_data, dict):
        return web.json_response({"error": "service_data must be an object"}, status=400)
    payload = {"entity_id": entity_id}
    payload.update(service_data)

    logger.info(f"HA proxy: {domain}.{service} on {entity_id} — {service_data}")
    try:
        r = await ha_client.post(conn, path, json_body=payload, timeout=10.0)
        if r.status_code not in (200, 201):
            return web.json_response({"error": f"HA returned {r.status_code}: {r.text[:200]}"}, status=502)
        ha_client.forget_cached_states(conn)  # the next /api/ha/states poll shows the change
        ha_pinned.record_use(conn.user, entity_id)
        return web.json_response({"status": "ok"})
    except Exception as e:
        logger.error(f"Error calling HA service {domain}.{service}: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


async def pinned_get_api(request: web.Request) -> web.Response:
    """GET /api/ha/pinned — the caller's pinned home controls (or the defaults) with their states."""
    conn = _ha_conn(request)
    return web.json_response(await ha_pinned.pinned(conn.user, conn))


async def car_api(request: web.Request) -> web.Response:
    """GET /api/ha/car — the controls of the car's Home tab with their states (the shape of GET /api/ha/pinned)."""
    conn = _ha_conn(request)
    return web.json_response(await ha_pinned.car(conn.user, conn))


async def pinned_put_api(request: web.Request) -> web.Response:
    """PUT /api/ha/pinned {entity_ids: [...] | null} — pin exactly these, in this order (null: the defaults)."""
    conn = _ha_conn(request)
    try:
        data = await json_body(request)
    except Exception:
        return web.json_response({"error": "Invalid JSON body"}, status=400)
    if not isinstance(data, dict) or "entity_ids" not in data:
        return web.json_response({"error": "entity_ids is required", "field": "entity_ids"}, status=400)
    if data["entity_ids"] is None:
        ha_pinned.reset(conn.user)
    else:
        try:
            ids = ha_pinned.clean_ids(data["entity_ids"])
        except ValueError as e:
            return web.json_response({"error": str(e), "field": "entity_ids"}, status=400)
        ha_pinned.save(conn.user, ids)
    return web.json_response(await ha_pinned.pinned(conn.user, conn))


async def pinned_toggle_api(request: web.Request) -> web.Response:
    """POST /api/ha/pinned/toggle {entity_id, on?} — switch it on / off (``on``: to that, else to the other); its tile
    afterwards."""
    conn = _ha_conn(request)
    try:
        data = await json_body(request)
    except Exception:
        return web.json_response({"error": "Invalid JSON body"}, status=400)
    entity_id = str((data or {}).get("entity_id") or "").strip() if isinstance(data, dict) else ""
    on = data.get("on") if isinstance(data, dict) else None
    if on is not None and not isinstance(on, bool):
        return web.json_response({"error": "on must be true or false", "field": "on"}, status=400)
    try:
        tile = await ha_pinned.toggle(conn.user, conn, entity_id, on)
    except ValueError as e:
        return web.json_response({"error": str(e), "field": "entity_id"}, status=400)
    except RuntimeError as e:
        return web.json_response({"error": "unreachable", "detail": str(e)}, status=502)
    return web.json_response({"ok": True, "tile": tile})


def setup(app: web.Application) -> None:
    """Register the Home Assistant routes."""
    app.router.add_post("/api/ha/zones/import", import_zones_api)
    app.router.add_get("/api/ha/state/{entity_id}", ha_entity_state_api)
    app.router.add_get("/api/ha/states", ha_states_api)
    app.router.add_post("/api/ha/service", ha_call_service_api)
    app.router.add_get("/api/ha/pinned", pinned_get_api)
    app.router.add_get("/api/ha/car", car_api)
    app.router.add_put("/api/ha/pinned", pinned_put_api)
    app.router.add_post("/api/ha/pinned/toggle", pinned_toggle_api)
