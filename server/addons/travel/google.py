"""How long the way takes, from Google's Routes API (docs/travel.md, "Google").

``POST https://routes.googleapis.com/directions/v2:computeRoutes`` with the key in ``X-Goog-Api-Key`` and the fields to
answer in ``X-Goog-FieldMask``: only ``routes.duration``, and the first time an address is asked about also which place
Google takes it for (kept 90 days, so it is asked once). It gets the two places and the time, never an event's title or
who asks. By car the time is with the traffic expected at the leaving time.
"""
from __future__ import annotations

import datetime
import logging
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import httpx

from core.zones import Zone
from addons.travel.places import UTC, Place, zone_at
from addons.travel.store import CAR, TRANSIT, WALKING, Found

logger = logging.getLogger(__name__)

URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
# The transport requests go through (tests set an httpx.MockTransport; None: the network).
transport: Optional[httpx.AsyncBaseTransport] = None

TRAVEL = {CAR: "DRIVE", TRANSIT: "TRANSIT", WALKING: "WALK"}
DURATION = "routes.duration"
# Which place an address was taken for, and where that is (to see whether it is one of the user's own).
ADDRESSES = ("geocodingResults", "routes.legs.startLocation", "routes.legs.endLocation")
# A bus leaves at its time: when the first one goes, and the walk to it.
TIMETABLE = ("routes.legs.steps.staticDuration", "routes.legs.steps.transitDetails.stopDetails.departureTime")
# An address Google only takes for a town, an area or a post code is not a place to go to.
AREAS = {"political", "postal_code", "postal_code_prefix", "postal_town"}

KEY_REFUSED = "Google did not accept the key"
NO_ANSWER = "Google did not answer"
BUSY = "Google's limit for the key is used up"


class Failed(Exception):
    """Google gave no answer; the message is why, for the user."""


@dataclass(frozen=True)
class Answer:
    """``minutes``: how long before the time to be there one has to leave (None: no way found, or an address it is not
    sure of). ``found``: what the addresses asked about for the first time are, by place key. ``stale``: a place it
    knew before is not known any more."""
    minutes: Optional[int] = None
    found: Dict[str, Found] = field(default_factory=dict)
    stale: bool = False


def _waypoint(p: Place) -> Dict[str, Any]:
    if p.zone is not None:
        return {"location": {"latLng": {"latitude": p.zone.latitude, "longitude": p.zone.longitude}}}
    return {"placeId": p.place_id} if p.place_id else {"address": p.address}


def _stamp(at: datetime.datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seconds(value: Any) -> float:
    return float(str(value).removesuffix("s"))


def _why(r: httpx.Response) -> str:
    """Why Google refused, in words for the user."""
    if r.status_code in (401, 403) or (r.status_code == 400 and "API_KEY_INVALID" in r.text):
        return KEY_REFUSED
    return BUSY if r.status_code == 429 else NO_ANSWER


def _which(waypoint: Any, leg_end: Any, zones: Sequence[Zone]) -> Found:
    """What an address was taken for; an empty one when Google is not sure."""
    w = waypoint if isinstance(waypoint, dict) else {}
    if (w.get("geocoderStatus") or {}).get("code") or w.get("partialMatch") or not w.get("placeId") \
            or AREAS & set(w.get("type") or []):
        return Found()
    point = (leg_end or {}).get("latLng") or {}
    zone = zone_at(float(point["latitude"]), float(point["longitude"]), zones) if {"latitude", "longitude"} <= set(point) else None
    return Found(str(w["placeId"]), zone.id if zone else "")


def _lead(route: Dict[str, Any], mode: str, arrive: datetime.datetime) -> float:
    """Seconds before ``arrive`` to leave: how long the way takes, or since when, where it waits for a timetable."""
    whole = _seconds(route["duration"])
    if mode != TRANSIT:
        return whole
    walked = 0.0
    for step in (s for leg in route.get("legs") or [] for s in leg.get("steps") or []):
        goes = ((step.get("transitDetails") or {}).get("stopDetails") or {}).get("departureTime")
        if goes:
            first = datetime.datetime.fromisoformat(str(goes).replace("Z", "+00:00"))
            return max(whole, (arrive - first).total_seconds() + walked)
        walked += _seconds(step.get("staticDuration") or "0s")
    return whole


async def ask(key: str, origin: Place, to: Place, mode: str, *, arrive: datetime.datetime, leave: datetime.datetime,
              zones: Sequence[Zone], now: datetime.datetime) -> Answer:
    """How long before ``arrive`` to leave ``origin`` for ``to``. ``leave``: about when that will be (for the traffic).

    Raises:
        Failed: Google refused, did not answer, or answered with something else.
    """
    new: List[Place] = [p for p in (origin, to) if p.zone is None and not p.place_id]
    fields = [DURATION, *(ADDRESSES if new else ()), *(TIMETABLE if mode == TRANSIT else ())]
    body: Dict[str, Any] = {"origin": _waypoint(origin), "destination": _waypoint(to), "travelMode": TRAVEL[mode]}
    if mode == CAR:
        body["routingPreference"] = "TRAFFIC_AWARE"
        if leave > now + datetime.timedelta(minutes=1):  # a time that passed is refused; none is now
            body["departureTime"] = _stamp(leave)
    elif mode == TRANSIT:
        body["arrivalTime"] = _stamp(arrive)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport, follow_redirects=False) as client:
            r = await client.post(URL, json=body, headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": ",".join(fields)})
        if r.status_code == 404:  # one of the places is not known (any more)
            return Answer(found={new[0].key: Found()} if len(new) == 1 else {}, stale=not new)
        if r.status_code != 200:
            logger.warning(f"Google Routes answered {r.status_code}")
            raise Failed(_why(r))
        data = r.json()
        route = (data.get("routes") or [None])[0]
        legs = (route or {}).get("legs") or [{}]
        taken = data.get("geocodingResults") or {}
        found: Dict[str, Found] = {}
        for p, name, point in ((origin, "origin", legs[0].get("startLocation")), (to, "destination", legs[-1].get("endLocation"))):
            if p in new and (route is not None or name in taken):
                found[p.key] = _which(taken.get(name), point, zones)
        if route is None or not all(f.place_id for f in found.values()):
            return Answer(found=found)
        return Answer(math.ceil(_lead(route, mode, arrive) / 60), found)
    except httpx.HTTPError as e:
        logger.warning(f"Google Routes failed ({type(e).__name__})")
        raise Failed(NO_ANSWER) from None
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        logger.warning(f"Google Routes answered in a form Dana does not know ({type(e).__name__})")
        raise Failed(NO_ANSWER) from None
