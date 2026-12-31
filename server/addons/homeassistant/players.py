"""The media players of one user's Home Assistant and what each can do.

A :class:`Player` is a ``media_player`` entity read with its capabilities: the
features Home Assistant reports (``supported_features``), its ``source_list``,
the apps its media browser lists (``media_player/browse_media``: the items of
class / type ``app``, one level into an "apps" folder), the integration behind
it and its device (entity registry: ``platform``, ``device_id``). Entities of
one device (a TV through several integrations) are siblings: whatever one
cannot do, another may.

:func:`plan_open` turns "open this" (an app, a source, a link, a title to find)
into the Home Assistant service that does it on the player that can; nothing
here is per brand: the only integration-specific service is ``androidtv``'s
``adb_command``, offered where the entity comes from that integration.
Registry details and app lists are cached per connection (they rarely change);
states never are."""

import asyncio
import logging
import re
import shlex
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from core.addons import Connection
from addons.homeassistant import client as ha_api

logger = logging.getLogger(__name__)

# MediaPlayerEntityFeature (Home Assistant), the bits read here.
VOLUME_SET = 4
VOLUME_MUTE = 8
TURN_ON = 128
PLAY_MEDIA = 512
VOLUME_STEP = 1024
SELECT_SOURCE = 2048
BROWSE_MEDIA = 131072
SEARCH_MEDIA = 4194304

OFF_STATES = ("off", "standby")
GONE_STATES = ("unavailable", "unknown")
ADB_PLATFORM = "androidtv"  # the integration whose players take androidtv.adb_command

REGISTRY_TTL = 1800.0   # seconds a player's platform / device stay cached
APPS_TTL = 1800.0       # seconds a listed app list stays cached
APPS_RETRY = 120.0      # seconds before asking again a player that listed none (off, refused)
LIST_CAP = 25           # sources / apps named per player in the prompt

URL_RE = re.compile(r"^[a-z][a-z0-9+.\-]*://\S+$", re.IGNORECASE)
PACKAGE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$", re.IGNORECASE)


@dataclass
class App:
    """An app a player's media browser lists, with what ``play_media`` takes to open it."""
    title: str
    content_id: str
    content_type: str


@dataclass
class Player:
    """One media_player entity, read now."""
    entity_id: str
    name: str
    state: str
    features: int = 0
    sources: List[str] = field(default_factory=list)
    source: str = ""
    app: str = ""
    app_id: str = ""
    volume: Optional[float] = None
    muted: Optional[bool] = None
    title: str = ""
    device_class: str = ""
    platform: str = ""
    device_id: str = ""
    apps: List[App] = field(default_factory=list)
    since: str = ""  # when Home Assistant last saw ``state`` change

    def can(self, feature: int) -> bool:
        return bool(self.features & feature)

    @property
    def adb(self) -> bool:
        """Takes ``androidtv.adb_command`` (an entity of the androidtv integration)."""
        return self.platform == ADB_PLATFORM

    @property
    def available(self) -> bool:
        return self.state not in GONE_STATES

    @property
    def off(self) -> bool:
        return self.state in OFF_STATES

    def now(self) -> Tuple[str, str, str, str, str]:
        """What changes when something opens: state, source, app, app id, title."""
        return (self.state, self.source, self.app, self.app_id, self.title)

    def abilities(self) -> List[str]:
        out = []
        if self.adb or self.can(PLAY_MEDIA):
            out.append("opens links")
        if self.can(SELECT_SOURCE) and self.sources:
            out.append("switches source")
        if self.apps:
            out.append("opens apps")
        if self.can(SEARCH_MEDIA):
            out.append("searches titles")
        if self.can(VOLUME_SET):
            out.append("sets volume")
        elif self.can(VOLUME_STEP):
            out.append("volume steps")
        if self.can(TURN_ON):
            out.append("turns on")
        return out


def _player(s: Dict[str, Any]) -> Player:
    a = s.get("attributes") or {}
    vol = a.get("volume_level")
    try:
        features = int(a.get("supported_features") or 0)
    except (TypeError, ValueError):
        features = 0
    return Player(
        entity_id=s["entity_id"], name=str(a.get("friendly_name") or s["entity_id"]), state=str(s.get("state") or ""),
        features=features, sources=[str(x) for x in (a.get("source_list") or []) if x],
        source=str(a.get("source") or ""), app=str(a.get("app_name") or ""), app_id=str(a.get("app_id") or ""),
        volume=float(vol) if isinstance(vol, (int, float)) else None,
        muted=a.get("is_volume_muted") if isinstance(a.get("is_volume_muted"), bool) else None,
        title=str(a.get("media_title") or ""), device_class=str(a.get("device_class") or ""), since=str(s.get("last_changed") or ""))


# ---------------------------------------------------------------------------
# Registry details and app lists (cached per connection)
# ---------------------------------------------------------------------------

_registry: Dict[Tuple[str, str, str], Dict[str, Tuple[float, str, str]]] = {}   # eid -> (at, platform, device)
_apps: Dict[Tuple[str, str, str], Dict[str, Tuple[float, List[App]]]] = {}       # eid -> (until, apps)


def _apps_of(result: Optional[Dict[str, Any]]) -> Tuple[List[App], Optional[Dict[str, Any]]]:
    """(the apps among a browse result's children, an "apps" folder to open next or None)."""
    apps: List[App] = []
    folder = None
    for c in (result or {}).get("children") or []:
        kind, cls = str(c.get("media_content_type") or ""), str(c.get("media_class") or "")
        if kind == "app" or cls == "app":
            if c.get("media_content_id") and c.get("title"):
                apps.append(App(str(c["title"]), str(c["media_content_id"]), kind or "app"))
        elif c.get("can_expand") and (kind == "apps" or str(c.get("title") or "").strip().lower() == "apps"):
            folder = c
    return apps, folder


async def _fill(conn: Connection, players: List[Player], with_apps: bool) -> None:
    """Fill platform / device (and apps) from the caches, asking Home Assistant for what is missing."""
    key = ha_api.signature(conn)
    reg = _registry.setdefault(key, {})
    apps = _apps.setdefault(key, {})
    now = time.monotonic()
    want_reg = [p for p in players if p.entity_id not in reg or now - reg[p.entity_id][0] > REGISTRY_TTL]
    want_apps = [p for p in players if with_apps and p.available and p.can(BROWSE_MEDIA)
                 and (p.entity_id not in apps or now > apps[p.entity_id][0])]
    commands = [{"type": "config/entity_registry/get", "entity_id": p.entity_id} for p in want_reg]
    commands += [{"type": "media_player/browse_media", "entity_id": p.entity_id} for p in want_apps]
    if commands:
        try:
            results = await ha_api.ws_commands(conn, commands)
            for p, r in zip(want_reg, results):
                reg[p.entity_id] = (now, str((r or {}).get("platform") or ""), str((r or {}).get("device_id") or ""))
            found: Dict[str, List[App]] = {}
            folders: List[Tuple[Player, Dict[str, Any]]] = []
            for p, r in zip(want_apps, results[len(want_reg):]):
                listed, folder = _apps_of(r)
                found[p.entity_id] = listed
                if folder is not None:
                    folders.append((p, folder))
            if folders:
                deeper = await ha_api.ws_commands(conn, [
                    {"type": "media_player/browse_media", "entity_id": p.entity_id,
                     "media_content_id": f.get("media_content_id"), "media_content_type": f.get("media_content_type")}
                    for p, f in folders])
                for (p, _), r in zip(folders, deeper):
                    found[p.entity_id] = found[p.entity_id] + _apps_of(r)[0]
            for eid, listed in found.items():
                apps[eid] = (now + (APPS_TTL if listed else APPS_RETRY), listed)
        except Exception as e:
            logger.warning(f"[HA] media player details for user {conn.user.id} failed: {type(e).__name__}: {e}")
    for p in players:
        if p.entity_id in reg:
            _, p.platform, p.device_id = reg[p.entity_id]
        if p.entity_id in apps:
            p.apps = list(apps[p.entity_id][1])


async def load(conn: Connection, states: Optional[Sequence[Dict[str, Any]]] = None, *,
               with_apps: bool = True) -> List[Player]:
    """Every media player of ``conn``'s Home Assistant, read now (``states``: already fetched ones).

    Raises:
        Exception: Home Assistant could not be read (the states).
    """
    states = states if states is not None else await ha_api.fetch_states(conn)
    players = [_player(s) for s in states if str(s.get("entity_id", "")).startswith("media_player.")]
    await _fill(conn, players, with_apps)
    return sorted(players, key=lambda p: p.entity_id)


async def reload(conn: Connection, players: Sequence[Player]) -> List[Player]:
    """``players`` read again (their own states only, cached details kept)."""
    states = await asyncio.gather(*(ha_api.fetch_state(conn, p.entity_id) for p in players))
    fresh = []
    for p, s in zip(players, states):
        if s is None:
            fresh.append(p)
            continue
        n = _player(s)
        n.platform, n.device_id, n.apps = p.platform, p.device_id, p.apps
        fresh.append(n)
    return fresh


def forget(conn: Connection) -> None:
    """Drop ``conn``'s cached details (a new token or host)."""
    key = ha_api.signature(conn)
    _registry.pop(key, None)
    _apps.pop(key, None)


# ---------------------------------------------------------------------------
# Choosing the player
# ---------------------------------------------------------------------------

def norm(text: str) -> str:
    """``text`` folded for matching: case and everything but letters and digits dropped."""
    return re.sub(r"[\W_]+", "", (text or "").casefold())


def best_match(what: str, names: Sequence[Tuple[str, Any]]) -> Optional[Any]:
    """The value whose name is ``what`` (folded), else the shortest name containing it
    (or contained in it, for names of 3+ characters); None when none matches."""
    want = norm(what)
    if not want:
        return None
    for name, value in names:
        if norm(name) == want:
            return value
    partial = [(len(norm(n)), v) for n, v in names
               if norm(n) and (want in norm(n) or (len(norm(n)) >= 3 and norm(n) in want))]
    return min(partial, key=lambda x: x[0])[1] if partial else None


def siblings(players: Sequence[Player], chosen: Player) -> List[Player]:
    """``chosen`` first, then the other available players of its device."""
    return [chosen] + [p for p in players if p is not chosen and p.available and chosen.device_id
                       and p.device_id == chosen.device_id]


def adb_of(players: Sequence[Player], chosen: Player) -> Optional[Player]:
    """The same TV over ADB, which Home Assistant has as another device: ``media_player.x_adb`` beside ``media_player.x``."""
    if chosen.adb:
        return chosen
    return next((p for p in players if p.adb and p.available and (p.device_id and p.device_id == chosen.device_id
                                                                 or p.entity_id == f"{chosen.entity_id}_adb")), None)


def shows(p: Player, app_id: str) -> bool:
    """``app_id`` is in front on the player."""
    return not p.off and p.app_id == app_id


def pick(players: Sequence[Player], target: Optional[str], default: Optional[str]) -> Union[Player, str]:
    """The player ``target`` names (an entity id or its name), else the ``default`` setting,
    else the one TV; an error to return when none fits."""
    listed = ", ".join(f"{p.entity_id} ({p.name})" for p in players if p.available) or "none"
    if target:
        by_id = next((p for p in players if p.entity_id == target.strip()), None)
        found = by_id or best_match(target, [(p.name, p) for p in players if p.available]
                                     + [(p.entity_id.split(".", 1)[1], p) for p in players if p.available])
        return found or f"Error: no media player '{target}'. Players: {listed}."
    if default:
        found = next((p for p in players if p.entity_id == default), None)
        if found:
            return found
    tvs = [p for p in players if p.available and p.device_class == "tv"]
    if len({p.device_id or p.entity_id for p in tvs}) == 1:
        return tvs[0]
    return f"Error: say which player (target_player). Players: {listed}."


# ---------------------------------------------------------------------------
# Opening something
# ---------------------------------------------------------------------------

@dataclass
class Plan:
    """A Home Assistant service call that opens what was asked, and what it does in words."""
    player: Player
    domain: str
    service: str
    data: Dict[str, Any]
    did: str
    package: str = ""  # the Android app it opens: what the TV shows once it did
    search: str = ""  # a title to find first (media_player.search_media), then play what it returns


def _adb_view(url: str) -> str:
    return f"am start -a android.intent.action.VIEW -d {shlex.quote(url)}"


def _package(players: Sequence[Player], app: str) -> str:
    """The Android package of ``app`` (given as one, or as a listed app whose id is one); ''."""
    if PACKAGE_RE.match(app.strip()):
        return app.strip()
    found = best_match(app, [(a.title, a) for p in players for a in p.apps])
    return found.content_id if found and PACKAGE_RE.match(found.content_id) else ""


def plan_open(players: Sequence[Player], what: str, app: Optional[str] = None) -> Union[Plan, str]:
    """How to open ``what`` on ``players`` (the chosen one first, then its siblings):
    a link → ``play_media`` (url) on a player that opens links (one that lists apps
    first), else an ADB VIEW intent; a source → ``select_source``; a listed app →
    ``play_media`` with its id; an Android package → ``play_media`` (app) or
    ``select_source`` over ADB; with ``app`` (or nothing else matching) a title to
    find → ``search_media`` where a player searches, an ADB search intent inside
    ``app``. An error naming what the players offer when nothing fits."""
    what = (what or "").strip()
    if not what:
        return "Error: say what to open (an app, a source, a link or a title)."
    if URL_RE.match(what):
        media = sorted((p for p in players if p.can(PLAY_MEDIA)), key=lambda p: not p.apps)
        if media:
            return Plan(media[0], "media_player", "play_media",
                        {"media_content_id": what, "media_content_type": "url"}, f"opened the link {what}")
        adb = next((p for p in players if p.adb), None)
        if adb:
            return Plan(adb, "androidtv", "adb_command", {"command": _adb_view(what)}, f"opened the link {what}")
        return f"Error: {players[0].name} cannot open links (no play_media, no ADB)."
    if not app:
        source = best_match(what, [(s, (p, s)) for p in players if p.can(SELECT_SOURCE) for s in p.sources])
        if source:
            p, s = source
            return Plan(p, "media_player", "select_source", {"source": s}, f"switched to {s}")
        listed = best_match(what, [(a.title, (p, a)) for p in players for a in p.apps]
                            + [(a.content_id, (p, a)) for p in players for a in p.apps])
        if listed:
            p, a = listed
            return Plan(p, "media_player", "play_media",
                        {"media_content_id": a.content_id, "media_content_type": a.content_type}, f"opened {a.title}",
                        package=a.content_id if PACKAGE_RE.match(a.content_id) else "")
        if PACKAGE_RE.match(what):
            media = next((p for p in players if p.can(PLAY_MEDIA) and not p.adb), None)
            if media:
                return Plan(media, "media_player", "play_media",
                            {"media_content_id": what, "media_content_type": "app"}, f"opened {what}", package=what)
            adb = next((p for p in players if p.adb), None)
            if adb:
                return Plan(adb, "media_player", "select_source", {"source": what}, f"opened {what}", package=what)
    searcher = next((p for p in players if p.can(SEARCH_MEDIA)), None)
    if searcher:
        return Plan(searcher, "media_player", "search_media", {"search_query": what},
                    f"found and played “{what}”", search=what)
    package = _package(players, app) if app else ""
    adb = next((p for p in players if p.adb), None)
    if adb and package:
        cmd = f"am start -a android.intent.action.SEARCH -e query {shlex.quote(what)} -p {package}"
        return Plan(adb, "androidtv", "adb_command", {"command": cmd}, f"searched {app} for “{what}”")
    return "Error: " + nothing_fits(players, what, app)


def nothing_fits(players: Sequence[Player], what: str, app: Optional[str]) -> str:
    """Why ``what`` could not be opened, with what the players do offer."""
    sources = list(dict.fromkeys(s for p in players if p.can(SELECT_SOURCE) for s in p.sources))
    apps = list(dict.fromkeys(a.title for p in players for a in p.apps))
    head = (f"{players[0].name} cannot search inside {app}" if app
            else f"'{what}' is not a source or app of {players[0].name}")
    lines = [head + "."]
    if sources:
        lines.append("Sources: " + ", ".join(sources[:40]) + ".")
    if apps:
        lines.append("Apps: " + ", ".join(apps[:40]) + ".")
    lines.append("For a title, find its link on the streaming service (search online) and pass the URL as `what`"
                 + (", or open the app" if apps or sources else "") + ".")
    return " ".join(lines)


def describe_now(p: Player) -> str:
    """A player's state in a few words (no media title: others chose it)."""
    parts = [p.state]
    if p.app:
        parts.append(f"app {p.app}")
    elif p.app_id:
        parts.append(f"app {p.app_id}")
    if p.source and p.source not in (p.app, p.app_id):
        parts.append(f"source {p.source}")
    if p.volume is not None:
        parts.append(f"volume {round(p.volume * 100)}%" + (" (muted)" if p.muted else ""))
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# The prompt's summary (no state: it is cached with the home map)
# ---------------------------------------------------------------------------

def _names(items: Sequence[str]) -> str:
    shown = list(items[:LIST_CAP])
    return ", ".join(shown) + (f" (+{len(items) - LIST_CAP} more)" if len(items) > LIST_CAP else "")


def summary(players: Sequence[Player]) -> str:
    """One line per available player: id, name, integration, its device's other entities,
    abilities, sources and apps ("" with none)."""
    lines = []
    for p in players:
        if not p.available:
            continue
        same = [s.entity_id for s in siblings(players, p)[1:]]
        bits = [f"{p.entity_id} | {p.name}" + (f" ({p.platform})" if p.platform else "")]
        if same:
            bits.append("same device as " + ", ".join(same))
        if p.abilities():
            bits.append(", ".join(p.abilities()))
        if p.can(SELECT_SOURCE) and p.sources:
            bits.append("sources: " + _names(p.sources))
        if p.apps:
            bits.append("apps: " + _names([a.title for a in p.apps]))
        lines.append("  " + " | ".join(bits))
    return "\n".join(lines)
