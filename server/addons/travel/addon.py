"""The ``travel`` addon: when to leave for a calendar event at a real place (docs/travel.md)."""
from __future__ import annotations

from typing import Any, Mapping, Optional

from core.addons import Addon, Field, InvalidValue, Need, SayKind, Touches
from core.users import User
from addons.travel import store


def check_values(user: User, given: Mapping[str, Any], credentials: Mapping[str, Any], settings: Mapping[str, Any],
                 by: Optional[User]) -> None:
    """Refuse a way of travelling Dana does not know, and minutes that are not 0 to 30."""
    if settings.get("mode") not in store.MODES:
        raise InvalidValue("mode", "Pick car, transit or walking.")
    if store.minutes_of(settings.get("buffer")) is None:
        raise InvalidValue("buffer", f"A whole number of minutes, 0 to {store.BUFFER_MAX}.")


addon = Addon(
    store.ADDON, order=181, title="Leave on time", icon="map-pin",
    description="Tells you when to leave for an event at a real place. With a Google key, the addresses of your events, and "
                "where you leave from, are sent to Google to ask how long the way takes",
    features=("Says about 15 minutes before when to leave for an event with an address, and once more when it is time and "
              "you are still there",
              "A watch with Dana then shows it full screen, with a button that starts the way on the phone",
              "Says it the evening before when you need to leave before 8 in the morning",
              "Knows the way from your own drives between places you saved",
              "Asks Google about the traffic when a key is set: it then gets your event's address and where you leave "
              "from, never the event's title",
              "Says nothing when it does not know: no guesses"),
    examples=("Leave by 14:10 (35 min)", "Leave now: 50 min to the dentist"),
    needs=(Need("addon", "calendar", "Your events and their addresses"),
           Need("addon", "phone", "Knowing where you are, and your own drives", optional=True),
           Need("account", "a Google Maps key (a server setting)",
                "Travel times with traffic; without it only ways you drove yourself at least 4 times", optional=True)),
    settings=(Field("mode", "How the user gets to events: car, transit or walking", default=store.CAR, label="How you travel",
                    help="car, transit (public transport) or walking."),
              Field("buffer", "Minutes to spare before an event starts, 0 to 30", default=store.BUFFER,
                    label="Minutes to spare", help="How long before the event starts you want to be there.")),
    server_settings=(Field("google_key", "Google Maps key: travel times with traffic. The addresses of users' events, and "
                           "where they leave from, are sent to Google", required=False, env="GOOGLE_ROUTES_KEY",
                           label="Google Maps key", url="https://console.cloud.google.com/apis/library/routes.googleapis.com",
                           help="Google Cloud console: turn on Routes API, then make a key allowed to use only it."),),
    validate=check_values,
    touches=Touches(hosts=("routes.googleapis.com (gets your events' addresses and where you leave from)",),
                    reads=("calendar", "phone")),
    says=(SayKind("leave", "Time to leave for an event", level="now", needs=True, per_day=10, counted="Times to leave"),
          SayKind("early", "An early start tomorrow", level="moment")),
    on_change=store.turned_off,
    modules=("screens", "news"),
)
