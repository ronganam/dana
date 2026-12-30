"""What was left on at home when the last one went out (docs/left-on.md): said once, a few minutes after the user left,
with one button that turns it all off.

Every minute :func:`tick` looks at who left home a short while ago (their phone says so). When nobody is home any more, as
Home Assistant's people say, what is on is read; nothing on: nothing said. What is still on after the wait of the setting
(an automation of the home's own may turn it off before) becomes a card, on the day, the phone and the watch. It goes by
itself once everything is off, somebody is home, or after :data:`OPEN_FOR`.
"""
from __future__ import annotations

import datetime
import json
import logging
import uuid
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from core import cards, notify, shade, signal_history, speak, undo, wrist, zones
from core.addons import Connection, store
from core.addons.helpers import parse_time
from core.db import connection
from core.users import User
from addons.homeassistant import client, home_map, pinned
from addons.homeassistant.config import (ADDON, DEFAULT_LEFT_ON_DOMAINS, DEFAULT_LEFT_ON_MINUTES, LEFT_ON_DOMAINS,
                                         LEFT_ON_KEEP, LEFT_ON_MINUTES, LEFT_ON_MINUTES_MAX, listed, setting)

logger = logging.getLogger(__name__)

KIND, ITEM = f"{ADDON}.left_on", "left_on"
OPEN, OFF, KEPT, BACK, OVER, NONE = "open", "off", "kept", "back", "over", "none"
# Who left this long ago is far, and what is on is no news: it is not looked at any more.
LOOK_FOR = datetime.timedelta(minutes=45)
# The user hears it while driving: it helps for this long.
HELPS_FOR = datetime.timedelta(minutes=15)
OPEN_FOR = datetime.timedelta(hours=2)
# What went on later than this after they left was not left on: somebody, or an automation, turned it on.
AFTER = datetime.timedelta(minutes=2)
KEEP_ROWS = datetime.timedelta(days=30)
NAMES_MAX = 2       # so many are named in the title; more are counted, and named under it
UNKNOWN = ("unknown", "unavailable", "")

Entity = Dict[str, str]     # {id, name}
States = Mapping[str, Mapping[str, Any]]


def _utc(at: datetime.datetime) -> str:
    return at.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def minutes_of(value: Any) -> Optional[int]:
    """The setting's minutes (None: not a whole number from 0 to the most)."""
    text = str(value if value is not None else "").strip()
    return int(text) if text.isascii() and text.isdigit() and int(text) <= LEFT_ON_MINUTES_MAX else None


# --- What is kept ----------------------------------------------------------------------------------------------

def _row(r: Any) -> Dict[str, Any]:
    return {**dict(r), "entities": cards.loads(r["entities"], [])}


def get(user: User, row_id: str) -> Optional[Dict[str, Any]]:
    with connection() as conn:
        r = conn.execute("SELECT * FROM ha_left_on WHERE user_id = ? AND id = ?", (user.id, row_id)).fetchone()
    return _row(r) if r else None


def open_rows(user: User) -> List[Dict[str, Any]]:
    with connection() as conn:
        return [_row(r) for r in conn.execute("SELECT * FROM ha_left_on WHERE user_id = ? AND state = ? ORDER BY left_at", (user.id, OPEN))]


def _seen(user: User, left_at: str) -> bool:
    with connection() as conn:
        return conn.execute("SELECT 1 FROM ha_left_on WHERE user_id = ? AND left_at = ?", (user.id, left_at)).fetchone() is not None


def _add(user: User, left_at: str, entities: Sequence[Entity], now: datetime.datetime) -> str:
    row_id = uuid.uuid4().hex[:12]
    with connection() as conn:
        conn.execute("INSERT INTO ha_left_on (id, user_id, left_at, entities, state, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (row_id, user.id, left_at, json.dumps(list(entities), ensure_ascii=False), OPEN if entities else NONE, _utc(now)))
        conn.commit()
    return row_id


def _set(user: User, row_id: str, *, state: str = "", entities: Optional[Sequence[Entity]] = None) -> None:
    with connection() as conn:
        if state:
            conn.execute("UPDATE ha_left_on SET state = ? WHERE user_id = ? AND id = ?", (state, user.id, row_id))
        if entities is not None:
            conn.execute("UPDATE ha_left_on SET entities = ? WHERE user_id = ? AND id = ?",
                         (json.dumps(list(entities), ensure_ascii=False), user.id, row_id))
        conn.commit()
    shade.touch(user)


def prune(user: User, now: datetime.datetime) -> None:
    with connection() as conn:
        conn.execute("DELETE FROM ha_left_on WHERE user_id = ? AND created_at < ?", (user.id, _utc(now - KEEP_ROWS)))
        conn.commit()


# --- What is on, and who is home ------------------------------------------------------------------------------

def left_home(user: User, now: datetime.datetime) -> Optional[datetime.datetime]:
    """When ``user`` left home, if that is the last their phone said of where they are, within :data:`LOOK_FOR`."""
    rows = signal_history.transitions(user, ["location"], now - LOOK_FOR, now)
    last = rows[-1] if rows else None
    home = ("home", zones.home_name(user).casefold())
    return last.at if last is not None and last.action == "leave" and last.zone.casefold() in home else None


def nobody_home(states: States) -> bool:
    """Whether everybody is out, as Home Assistant's people say. One it cannot place may be home; but a home with a single
    person has only the user, who left."""
    people = [str(s.get("state") or "") for eid, s in states.items() if eid.startswith("person.")]
    if len(people) <= 1:
        return people != ["home"]
    return not any(p == "home" or p in UNKNOWN for p in people)


def _counts(eid: str, state: Mapping[str, Any], domains: Iterable[str]) -> bool:
    """Whether a device of this kind is one to turn off. Of the media players only a TV: a speaker's or a phone's says little."""
    domain = eid.split(".", 1)[0]
    return domain in domains and (domain != "media_player" or (state.get("attributes") or {}).get("device_class") == "tv")


def on_now(user: User, conn: Connection, states: States, left_at: datetime.datetime) -> List[Entity]:
    """The devices Dana may use that were on when they left and still are, by name; a group whose own lights are among them
    only as those."""
    keep, domains = set(listed(setting(conn, LEFT_ON_KEEP) or "")), listed(setting(conn, LEFT_ON_DOMAINS) or DEFAULT_LEFT_ON_DOMAINS)
    out: List[Tuple[str, str, str, Set[str]]] = []
    for eid, (name, area) in home_map.known_devices(user).items():
        s = states.get(eid)
        if s is None or eid in keep or not _counts(eid, s, domains) or not pinned.is_on(eid.split(".", 1)[0], s.get("state")):
            continue
        since = parse_time(s.get("last_changed"))
        if since is not None and since > left_at + AFTER:
            continue
        attrs = s.get("attributes") or {}
        members = attrs.get("entity_id")
        out.append((eid, name or str(attrs.get("friendly_name") or eid), area, set(members) if isinstance(members, list) else set()))
    ids = {eid for eid, *_ in out}
    found = sorted(((eid, name, area) for eid, name, area, members in out if not members & ids), key=lambda x: (x[1].casefold(), x[0]))
    names = [name.casefold() for _, name, _ in found]
    # Two lights of one name are told apart by their rooms.
    return [{"id": eid, "name": f"{name} ({area})" if area and names.count(name.casefold()) > 1 else name} for eid, name, area in found]


async def _states(conn: Connection) -> Dict[str, Dict[str, Any]]:
    return {s["entity_id"]: s for s in await client.cached_states(conn) if s.get("entity_id")}


# --- The words --------------------------------------------------------------------------------------------------

def title(entities: Sequence[Entity]) -> str:
    names = [e["name"] for e in entities]
    if len(names) > NAMES_MAX:
        return f"{len(names)} things are still on"
    return f"{' and '.join(names)} {'is' if len(names) == 1 else 'are'} still on"


def text(entities: Sequence[Entity]) -> str:
    return ", ".join(e["name"] for e in entities) if len(entities) > NAMES_MAX else ""


def _acts(row_id: str) -> List[Dict[str, Any]]:
    return [{"id": f"{ITEM}:{row_id}", "action": action, "label": label}
            for action, label in ((OFF, "Turn off"), ("keep", "Leave on"), ("always", "Always leave on"))]


def ask(row: Mapping[str, Any]) -> Dict[str, Any]:
    """What the card asks, as the phone, the watch and the day show it."""
    return {"key": f"{ITEM}:{row['id']}", "title": cards.clip(title(row["entities"]), 160),
            "text": "\n".join(x for x in ("Nobody is home", text(row["entities"])) if x), "tag": f"{ITEM}-{row['id']}", "open": "/",
            "acts": _acts(row["id"])}


def _message(row: Mapping[str, Any], until: datetime.datetime) -> notify.Message:
    asked, names = ask(row), text(row["entities"])
    item = asked["key"]
    turn_off = wrist.act("Turn off", item, OFF)
    card = wrist.card(asked["tag"], asked["title"], names, kicker="Nobody is home", options=[turn_off],
                      no=wrist.act("Leave on", item, "keep"), talk=(ITEM, row["id"]), until=until)
    return notify.Message(text=f"{asked['title']}\n{asked['text']}", kind="notify", card=item, hours=OPEN_FOR.total_seconds() / 3600,
                          data={**{k: asked[k] for k in ("title", "text", "tag", "open")}, "channel": "messages", wrist.KEY: card})


# --- Looking ---------------------------------------------------------------------------------------------------

async def tick(user: User, now: datetime.datetime) -> None:
    conn = store.get(user, ADDON)
    if conn is None:
        return
    waiting, left_at = open_rows(user), left_home(user, now)
    due = left_at is not None and now - left_at >= datetime.timedelta(minutes=_wait(conn)) and not _seen(user, _utc(left_at))
    if not waiting and not due:
        return
    try:
        states = await _states(conn)
    except Exception as e:
        logger.info(f"Left on: Home Assistant of user {user.id} did not answer ({type(e).__name__})")
        states = {}
    for row in waiting:
        _look_again(user, row, states, left_at, now)
    if due and left_at is not None and states and nobody_home(states):
        await _tell(user, conn, states, left_at, now)


def _wait(conn: Connection) -> int:
    minutes = minutes_of(setting(conn, LEFT_ON_MINUTES))
    return DEFAULT_LEFT_ON_MINUTES if minutes is None else minutes


def _look_again(user: User, row: Mapping[str, Any], states: States, left_at: Optional[datetime.datetime], now: datetime.datetime) -> None:
    """Close what is settled by itself, and drop from the card what went off."""
    came = signal_history.transitions(user, ["location"], now - OPEN_FOR, now)
    left = parse_time(row["left_at"])
    home = ("home", zones.home_name(user).casefold())
    if left is None or now - left > OPEN_FOR:
        return _set(user, row["id"], state=OVER)
    if any(t.action == "arrive" and t.zone.casefold() in home and t.at > left for t in came) or (states and not nobody_home(states)):
        return _set(user, row["id"], state=BACK)
    # What does not answer now was on when last seen.
    still = [e for e in row["entities"] if pinned.is_on(e["id"].split(".", 1)[0], (states.get(e["id"]) or {}).get("state")) is not False]
    if not still:
        _set(user, row["id"], state=OFF)
    elif len(still) < len(row["entities"]):
        _set(user, row["id"], entities=still)


async def _tell(user: User, conn: Connection, states: States, left_at: datetime.datetime, now: datetime.datetime) -> None:
    entities = on_now(user, conn, states, left_at)
    row_id = _add(user, _utc(left_at), entities, now)
    row = get(user, row_id)
    if row is None or not entities:
        return
    until = left_at + OPEN_FOR
    await speak.say(user, speak.Say(KIND, key=row_id, title=title(entities), text=text(entities), why="You left, and nobody is home",
                                    by=now + HELPS_FOR, until=until, message=_message(row, until), data={"id": row_id}))


def still_true(user: User, data: Mapping[str, Any]) -> bool:
    row = get(user, str(data.get("id") or ""))
    return row is not None and row["state"] == OPEN


# --- What the user answers ----------------------------------------------------------------------------------------

async def act(user: User, row_id: str, action: str) -> Dict[str, Any]:
    """``off``: turn off what is still on; ``keep``: leave it; ``always``: leave it, now and from now on (the setting)."""
    row, conn = get(user, row_id), store.get(user, ADDON)
    if row is None or conn is None:
        raise cards.ActError("This is no longer there", 404)
    if row["state"] != OPEN and action != OFF:
        return cards.result("Already settled")
    entities: List[Entity] = row["entities"]
    if action == "keep":
        _set(user, row_id, state=KEPT)
        return cards.result("Left on")
    if action == "always":
        keep = listed(setting(conn, LEFT_ON_KEEP) or "")
        store.update(user, ADDON, settings={LEFT_ON_KEEP: ", ".join(dict.fromkeys([*keep, *(e["id"] for e in entities)]))})
        _set(user, row_id, state=KEPT)
        return cards.result("Left on. Dana won't ask about it again (Home Assistant's settings)")
    if action != OFF:
        raise cards.ActError(f"'{action}' isn't an action for what was left on")
    if row["state"] == BACK:
        raise cards.ActError("Somebody is home, so nothing was turned off")
    if row["state"] == OFF:
        return cards.result("Everything is off already")
    failed, done = [], []
    for e in entities:
        try:
            await pinned.toggle(user, conn, e["id"], on=False)
            done.append(e)
        except (RuntimeError, ValueError) as error:
            logger.warning(f"Left on: {e['id']} of user {user.id} was not turned off: {error}")
            failed.append(e)
    if failed:
        _set(user, row_id, entities=failed)
        raise cards.ActError(f"Home Assistant didn't turn off {_together(failed)}", 502)
    _set(user, row_id, state=OFF)

    async def back_on() -> None:
        for e in done:
            await pinned.toggle(user, conn, e["id"], on=True)
    message = f"Turned off {_together(done)}"
    return cards.result(message, undo.record(message, back_on, source=ITEM))


def _together(entities: Sequence[Entity]) -> str:
    names = [e["name"] for e in entities]
    return f"{len(names)} things" if len(names) > 3 else " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
