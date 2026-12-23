"""What Dana can do on the car's own screen (Android Auto; android/docs/car.md): start the navigation, open the
dialer. Offered only in a run that came from the car (``core.runs.in_car``). The tools emit the run event ``car``
and the car app opens it; Dana's server never sees a map or a call."""
from __future__ import annotations

from typing import Optional
from urllib.parse import quote

from core import zones
from core.addons import Connection
from core.runs import emit, in_car
from core.text import norm_phone, shown_phone
from core.users import User
from addons.essentials.addon import addon

DESTINATION_MAX = 200
HOME_WORDS = ("home", "my home", "בית", "הביתה", "הבית")


def _driving(user: User) -> bool:
    return in_car()


def _zone(user: User, name: str) -> Optional[zones.Zone]:
    """The user's place called ``name`` (Home in either language, whatever they called it)."""
    return zones.find(user, name) or (zones.home(user) if name.casefold() in HOME_WORDS else None)


@addon.tool(stores={}, available=_driving, lookup=False)
def start_navigation(conn: Connection, destination: str) -> str:
    """Start the navigation in the car the user is driving.

    Args:
        destination: One of the user's own places by its name (Home, Work…: get_zones lists them), or a full address, or a place's name with its town. When they mean "where she said" or "the meeting", find the address first in their messages or calendar.
    """
    where = " ".join(str(destination or "").split())[:DESTINATION_MAX]
    if not where:
        return "Error: where to?"
    zone = _zone(conn.user, where)
    if zone is not None:
        label, uri = zone.name, f"geo:{zone.latitude:.6f},{zone.longitude:.6f}"
    else:
        label, uri = where, f"geo:0,0?q={quote(where, safe='')}"
    emit({"type": "car", "action": "navigate", "uri": uri, "label": label})
    return f"The navigation to {label} is starting on the car's screen."


@addon.tool(stores={}, available=_driving, lookup=False)
def start_call(conn: Connection, number: str, name: str = "") -> str:
    """Open the car's dialer with a number, for the user to press call.

    Args:
        number: The phone number, from the user's people, contacts, messages or a search. Never a guess.
        name: Who it is.
    """
    digits = norm_phone(number)
    if not digits:
        return "Error: that is not a phone number. Look it up first (get_person, search_contacts)."
    who = " ".join(str(name or "").split())[:80] or shown_phone(digits)
    emit({"type": "car", "action": "call", "uri": f"tel:{shown_phone(digits)}", "label": who})
    return f"The dialer is open on the car's screen with {who}'s number; the user presses call."
