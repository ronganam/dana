"""The Home Assistant addon's background work (../docs/addons.md, "The
manifest"): at start, every user's home map fetched in the background for
their prompt; and the service that follows each user's Home Assistant state
changes as ``homeassistant.state.changed`` events (:mod:`.states`); and the rooms
and devices as words the user says (``spoken_words``: core/spoken_words.py)."""

import datetime
from typing import Any, Dict, List, Optional

from core import cards, clock, user_profile
from core.addons import Card, ContextRequest, NowContext, minutes, store
from core.text import untrusted
from core.users import User
from addons.homeassistant import home_map, left_on, pinned, states
from addons.homeassistant.addon import addon
from addons.homeassistant.config import ADDON


@addon.job(at_start=True)
async def warm_home_map(user: User) -> None:
    """Fetch ``user``'s home map into the prompt cache."""
    conn = store.get(user, ADDON)
    task = home_map.warm_home_map(conn) if conn is not None else None
    if task is not None:
        await task


@addon.service
async def follow_state_changes(app: Any) -> None:
    """One WebSocket subscription per user connection, to the entities wanted (:func:`states.run`)."""
    await states.run(app)


# --- What was left on (left_on.py) ----------------------------------------------------------------------------

@addon.job(every=minutes(1), delay=35, timeout=55.0)
async def watch_left_on(user: User) -> None:
    await left_on.tick(user, clock.now())


@addon.job(daily="04:40")
async def forget_left_on(user: User) -> None:
    left_on.prune(user, clock.now())


@addon.still_true("left_on")
async def left_on_still(user: User, key: str, data: Dict[str, Any]) -> Optional[bool]:
    return left_on.still_true(user, data)


@addon.now_cards(order=15)
def left_on_cards(user: User, ctx: NowContext) -> List[Card]:
    out = []
    for row in left_on.open_rows(user):
        ask = left_on.ask(row)
        first, *more = ask["acts"]
        out.append(Card(id=ask["key"], kind="left_on", source="Home", title=ask["title"], why=ask["text"], primary=cards.action(first["action"], first["label"]),
                        secondary=[cards.action(a["action"], a["label"]) for a in more], schedulable=False, about=left_on.KIND, asks=[ask]))
    return out


@addon.now_action("left_on")
async def act_left_on(user: User, row_id: str, action: str, args: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    return await left_on.act(user, row_id, action)


@addon.context_card("left_on")
def left_on_card(user: User, ref_id: str) -> Dict[str, Any]:
    row = left_on.get(user, ref_id)
    if row is None or not row["entities"]:
        raise LookupError("This is no longer there")
    return {"kind": "left_on", "ref_id": ref_id, "call_id": None, "emoji": "🏠", "title": left_on.title(row["entities"]),
            "subtitle": "Nobody is home", "quick_prompts": ["Turn it all off", "Leave the AC on, turn off the rest", "What else is on?"]}


@addon.context("left_on")
def left_on_prompt(user: User, ref: str, req: ContextRequest) -> Optional[str]:
    row = left_on.get(user, ref)
    if row is None:
        return None
    devices = "\n".join(f"{e['id']} | {e['name']}" for e in row["entities"])
    return ("## Opened from what was left on at home\n"
            f"{user_profile.for_user(user).first_name} just left home, nobody is there, and these were still on (some may be off by now). They are "
            "probably driving: do what they ask with call_ha_service and say it in one short sentence.\n\n" + untrusted("the devices still on", devices))


@addon.provide("now_home")
async def now_home(user: User) -> Any:
    """Now's ``home`` section: ``{pinned: [tile], custom, reachable}`` (:mod:`.pinned`), waiting
    at most :data:`pinned.NOW_WAIT_SECONDS` for Home Assistant (then the last states read)."""
    conn = store.get(user, ADDON)
    if conn is None:
        return None
    return await pinned.pinned(user, conn, wait=pinned.NOW_WAIT_SECONDS)


@addon.provide("spoken_words")
def spoken_words(user: User) -> List[str]:
    """The rooms, then the devices the user turns on and opens (a sensor is seldom asked for by name)."""
    known = home_map.known_devices(user)
    named = [name for eid, (name, _) in known.items() if eid.split(".")[0] in home_map.SPOKEN_DOMAINS]
    return [*dict.fromkeys(area for _, area in known.values()), *named]
