"""What every user gets from the essentials addon beyond its tools:

- the ``weather`` provider (rank 10, source ``open_meteo``): Open-Meteo at
  their Home zone (addons/essentials/weather.py); and the
  ``signal.weather`` source for it (docs/signals.md);
- the morning briefing's ``weather`` section, from whichever weather
  provider answers first (``core.briefing.weather``);
- the dashboard widgets every user has (docs/dashboard.md): the clock with
  the weather, Now (what needs the user, each row with its actions) and Live
  (the user's live activities with their buttons), drawn by ``web/widgets.js``;
- the ``file`` provider for images sent in chat (``image:<name>`` or their
  ``/api/images/`` URL; ``core/images.py``), which a send-file tool sends.
"""

from typing import Any, Dict, List, Optional

import mimetypes

from core import briefing, images, live, now as now_screen, zones
from core.addons import BriefingContext, Section, WidgetContext
from core.users import User
from addons.essentials import weather
from addons.essentials.addon import addon

OPEN_METEO = {"rank": 10, "source": "open_meteo", "label": "Open-Meteo"}

# How many Now items each widget size lists.
NOW_ITEMS = {"small": 3, "medium": 5, "large": 8}


@addon.provide("weather", **OPEN_METEO)
async def open_meteo_weather(user: User) -> Optional[Dict[str, Any]]:
    """Today's weather at ``user``'s Home zone (None without one or when Open-Meteo fails)."""
    return await weather.for_user(user)


@addon.provide("signal.weather", **OPEN_METEO)
def open_meteo_source(user: User) -> str:
    """What Open-Meteo needs before it can tell ``user``'s weather ("" when nothing)."""
    return "" if zones.home(user) is not None else "Set your Home zone (Settings → Zones)"


@addon.briefing("weather", default=None, rank=10)
async def briefing_weather(user: User, ctx: BriefingContext) -> Section:
    w = await briefing.weather(user)
    points = []
    if w and w.get("temperature") is not None:
        hi = f", high {w['high']}°" if w.get("high") is not None else ""
        points.append(f"{w['condition'].capitalize()}, {w['temperature']}°{hi}")
    return Section(w, points=points)


@addon.widget("clock", title="Clock and weather", script="widgets.js", icon="clock", refresh=900,
              sizes=("medium", "small", "large"),
              description="The time and date in large type, with the weather at your Home zone")
async def clock_widget(user: User, ctx: WidgetContext) -> Dict[str, Any]:
    """The weather (``condition``, ``temperature``, ``unit``, ``high``, ``low``,
    ``rain_chance``) or None; the page draws the time from its own clock."""
    return {"weather": await briefing.weather(user)}


@addon.widget("now", title="Today", script="widgets.js", icon="inbox", refresh=60,
              description="What asks for you now, what is ahead today and tomorrow")
async def now_widget(user: User, ctx: WidgetContext) -> Dict[str, Any]:
    """The user's day for a room (docs/day.md): the lede, what asks now, what is ahead and tomorrow, titles only."""
    screen = await now_screen.build(user)
    line = screen.get("line") or {}
    cards = {i.get("id"): i for i in screen.get("items") or []}
    first = (line.get("queue") or {}).get("first")
    items = list(cards.values()) if first is None else [cards[i] for i in first if i in cards]
    limit = NOW_ITEMS.get(ctx.size, 5)
    return {"lede": screen.get("lede"), "total": len(items),
            "items": [{"id": i.get("id"), "kind": i.get("kind"), "title": i.get("title"), "source": i.get("source"),
                       "why": i.get("why") or "", "actions": room_actions(i)} for i in items[:limit]],
            "day": room_day(line)}


def room_day(line: Dict[str, Any]) -> Dict[str, Any]:
    """The line as a room screen shows it, without its notes: ``happening`` and ``anytime`` (titles), ``ahead``
    (``{when, titles}``: a time, or a moment's name) and ``tomorrow`` (``{count, first}`` or None)."""
    def titles(items: Any) -> List[str]:
        return [i["title"] for i in items or [] if i.get("title")]
    tomorrow = line.get("tomorrow")
    return {"happening": titles(line.get("happening")), "anytime": titles(line.get("anytime")),
            "ahead": [{"when": p.get("label") or p.get("time") or "", "titles": titles(p.get("items"))}
                      for p in line.get("ahead") or []],
            "tomorrow": {"count": tomorrow["count"], "first": tomorrow["first"]} if tomorrow else None}


def room_actions(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The actions a room screen can take on a Now card: its primary and secondary ones the server carries out
    (``client`` ones need the phone or the web app), at most four."""
    acts = [item.get("primary"), *(item.get("secondary") or [])]
    return [{"action": a["action"], "label": a.get("label") or a["action"], "args": a.get("args") or {}}
            for a in acts if isinstance(a, dict) and a.get("action") and not a.get("client")][:4]


@addon.widget("live", title="Live", script="widgets.js", icon="activity", refresh=60,
              sizes=("medium", "small", "large", "wide"),
              description="What is going on now (a train, a timer, Dana at work), with its buttons")
async def live_widget(user: User, ctx: WidgetContext) -> Dict[str, Any]:
    """The user's live activities, the wire JSON of ``GET /api/live`` (docs/live.md)."""
    return live.payload(user)


@addon.provide("file")
def chat_image(user: User, ref: str) -> Optional[Dict[str, Any]]:
    """``user``'s image ``image:<name>`` (or its ``/api/images/<name>`` URL) as ``{name, mime, path}``;
    None for anything else or someone else's image."""
    ref = ref.strip()
    if not (ref.startswith("image:") or ref.startswith(images.URL_PREFIX)):
        return None
    path = images.get_image_path(ref.removeprefix("image:").strip(), user)
    if path is None:
        return None
    return {"name": path.name, "mime": mimetypes.guess_type(path.name)[0] or "image/jpeg", "path": str(path)}
