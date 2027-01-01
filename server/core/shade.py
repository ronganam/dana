"""What reaches the user's notifications, and what it asks of them (docs/shade.md).

Everything Dana tells a user goes in one **lane**: ``need`` (it asks for them: it makes a sound and stays until it is
handled), ``know`` (something they wanted to hear: a quiet notification of its own, which says it) or ``log`` (it only
happened: no notification, kept in Dana to look back on). A message names its kind and lane
(``notify.Message(about=, label=, lane=)``); the user's own choice for the kind wins (:func:`choose`), also ``off``.

- :func:`route` decides the lane of one message and writes it down (``shade_notes``). A message about something Now has
  a card for names it (``Message.card``) and gets no note of its own.
- :func:`needs` is **the** list of what needs the user: the cards that ask on the day (core/day.py), one entry per
  thing, and what runs and waits for them (``live.Activity.needs``). The day, the phone and the watch show this list
  and its count.
- :func:`touch` sends the whole state to the user's devices when it changed (the ``shade`` event): a device takes away
  what is settled or seen and silently shows what it misses.
"""

import asyncio
import datetime
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from core import clock, users, webpush
from core.addons.hooks import one_line
from core.addons.helpers import ago
from core.cards import action, clip
from core.db import connection
from core.text import without_markdown
from core.users import User

logger = logging.getLogger(__name__)

NEED, KNOW, LOG, OFF = "need", "know", "log", "off"
LANES = {NEED: "Needs you", KNOW: "Quiet notification", LOG: "Only in Dana", OFF: "Not at all"}
EVENT = "shade"
SCREEN = "/screens/essentials/told"  # everything told, new and seen (addons/essentials/shade_screens.py)
CARD = "note"                      # a note's Now card: note:<id>
TITLE_MAX, TEXT_MAX, SAID_MAX = 160, 600, 200
# How long a note without a time of its own counts, and how long it is kept to look back on.
NEED_FOR, KNOW_FOR = datetime.timedelta(hours=24), datetime.timedelta(hours=24)
KEEP = datetime.timedelta(days=14)
KIND_KEPT = datetime.timedelta(days=60)  # how long a kind nothing came of is still offered as a choice
# The state a device gets: at most this many things in full (the keys of the others follow), and quiet notifications.
NEEDS_MAX, NEWS_MAX = 24, 6
LINES_MAX = 6                             # titles on the day
SETTLE_SECONDS = 1.5
TICK_SECONDS = 60


@dataclass(frozen=True)
class Routed:
    """Where a message goes: its ``lane`` ("" for one that belongs in none) and ``need``, the key of what it is about in
    :func:`needs` ("" for one that asks nothing). ``rev``: which telling of a note this is."""
    lane: str = ""
    need: str = ""
    rev: int = 0

    def mark(self) -> Dict[str, Any]:
        """What a push says about where it belongs. What asks nothing is no notification by its push (the state draws the
        quiet ones), so a device hears one word for both."""
        return {"lane": KNOW if self.lane == LOG else self.lane, **({"need": self.need} if self.need else {}), **({"rev": self.rev} if self.rev else {})}


def _iso(at: datetime.datetime) -> str:
    return at.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")


def _when(value: Any) -> Optional[datetime.datetime]:
    try:
        return datetime.datetime.fromisoformat(str(value)).astimezone(clock.get_timezone()) if value else None
    except ValueError:
        return None


# --- Kinds and their lanes ------------------------------------------------------------------

def _known(conn: Any, user: User) -> Dict[str, Dict[str, Any]]:
    return {r["kind"]: dict(r) for r in conn.execute("SELECT * FROM shade_kinds WHERE user_id = ?", (user.id,))}


def _in_use(r: Mapping[str, Any], now: datetime.datetime) -> bool:
    """Whether a kind came lately (a watch that is long over is no choice any more)."""
    at = _when(r["last_at"])
    return at is not None and now - at < KIND_KEPT


def put_away(user: User) -> Set[str]:
    """The kinds the user does not want under "Needs you"."""
    with connection() as conn:
        return {k for k, r in _known(conn, user).items() if (r["choice"] or r["lane"]) != NEED}


def kinds(user: User) -> List[Dict[str, Any]]:
    """Every kind ``user`` may get, by its words: ``{kind, label, lane, default}``: those that reached them, and what
    their add-ons may say (core/speak.py)."""
    from core import speak
    with connection() as conn:
        known = _known(conn, user)
    out = {name: {"kind": name, "label": k.label, "lane": NEED if k.needs else KNOW,
                  "default": NEED if k.needs else KNOW} for name, k in speak.kinds(user).items() if not k.own_place}
    now = clock.now()
    for name, r in known.items():
        if name not in out and not _in_use(r, now):
            continue
        out[name] = {"kind": name, "label": out.get(name, r)["label"], "lane": r["choice"] or r["lane"], "default": r["lane"]}
    return sorted(out.values(), key=lambda k: k["label"].casefold())


def choose(user: User, lanes: Mapping[str, str]) -> Optional[str]:
    """Put kinds in the lanes ``user`` wants. Returns the undo id, None when nothing changed.

    Raises:
        ValueError: a kind they do not have, or no such lane.
    """
    from core import undo
    have = {k["kind"]: k for k in kinds(user)}
    if any(k not in have or lane not in LANES for k, lane in lanes.items()):
        raise ValueError("That choice is not here any more")
    changed = {k: lane for k, lane in lanes.items() if have[k]["lane"] != lane}
    if not changed:
        return None

    def put(to: Mapping[str, str]) -> None:
        with connection() as conn:
            for kind, lane in to.items():
                k = have[kind]
                conn.execute("INSERT INTO shade_kinds (user_id, kind, label, lane, choice, last_at) VALUES (?, ?, ?, ?, ?, ?) "
                             "ON CONFLICT(user_id, kind) DO UPDATE SET choice = excluded.choice",
                             (user.id, kind, k["label"], k["default"], None if lane == k["default"] else lane, _iso(clock.now())))
            conn.commit()
        touch(user)

    put(changed)
    return undo.record("Where notifications show", lambda: put({k: have[k]["lane"] for k in changed}), source="shade.choose")


# --- Writing down ---------------------------------------------------------------------------

def _words(data: Mapping[str, Any]) -> Tuple[str, str]:
    title = next((data[k] for k in ("title", "headline", "heading", "event_title", "task_title") if data.get(k)), "")
    text = data.get("text") or "\n".join(str(p) for p in data.get("points") or data.get("summary") or ())
    text = without_markdown(str(text))  # its lines stay
    return clip(one_line(without_markdown(str(title))), TITLE_MAX), text if len(text) <= TEXT_MAX else text[:TEXT_MAX - 1].rstrip() + "…"


def route(user: User, *, about: str, label: str = "", lane: str = KNOW, data: Optional[Mapping[str, Any]] = None,
          card: str = "", hours: float = 0, link: str = "", ref: str = "") -> Routed:
    """Decide where something of kind ``about`` goes for ``user`` and write it down. ``card``: the Now card that already
    is about it (then a need gets no note). ``hours``: how long it counts. ``ref``: what it is about, for :func:`settle`."""
    if not about:
        return Routed()
    data = data or {}
    now = clock.now()
    title, text = _words(data)
    tag = str(data.get("tag") or "")
    link = webpush.dana_path(link or data.get("open")) or ""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO shade_kinds (user_id, kind, label, lane, last_at) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(user_id, kind) DO UPDATE SET label = excluded.label, lane = excluded.lane, "
                     "last_at = excluded.last_at", (user.id, about, clip(one_line(label or about), 80), lane, _iso(now)))
        r = conn.execute("SELECT choice FROM shade_kinds WHERE user_id = ? AND kind = ?", (user.id, about)).fetchone()
        lane = r["choice"] or lane
        found, need, rev = None, "", 0
        if lane == NEED and card:
            need = card
        elif lane != OFF and title:
            until = now + (datetime.timedelta(hours=hours) if hours else NEED_FOR if lane == NEED else KNOW_FOR)
            if tag:
                found = conn.execute("SELECT id, rev FROM shade_notes WHERE user_id = ? AND tag = ? AND settled_at IS NULL "
                                     "ORDER BY created_at DESC LIMIT 1", (user.id, tag)).fetchone()
            note = found["id"] if found else uuid.uuid4().hex[:12]
            if found:
                conn.execute("UPDATE shade_notes SET kind = ?, lane = ?, title = ?, text = ?, link = ?, about = ?, "
                             "rev = rev + 1, created_at = ?, until_at = ?, seen_at = NULL WHERE id = ? AND user_id = ?",
                             (about, lane, title, text, link, ref, _iso(now), _iso(until), note, user.id))
            else:
                conn.execute("INSERT INTO shade_notes (id, user_id, kind, lane, tag, title, text, link, about, created_at, "
                             "until_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (note, user.id, about, lane, tag, title, text, link, ref, _iso(now), _iso(until)))
            if lane == NEED:
                need, rev = f"{CARD}:{note}", found["rev"] + 1 if found else 1
        conn.execute("DELETE FROM shade_notes WHERE user_id = ? AND created_at < ?", (user.id, _iso(now - KEEP)))
        conn.commit()
    touch(user)
    return Routed(lane, need, rev)


def notes(user: User, lane: str = "", *, open_only: bool = True, limit: int = 100) -> List[Dict[str, Any]]:
    """``user``'s notes, newest first. ``open_only``: still counting: not seen, not settled, within their time."""
    where, args = "user_id = ?", [user.id]
    if lane:
        where += " AND lane = ?"
        args.append(lane)
    if open_only:
        where += " AND seen_at IS NULL AND settled_at IS NULL AND until_at > ?"
        args.append(_iso(clock.now()))
    with connection() as conn:
        # scoped: where starts with user_id = ?
        rows = conn.execute(f"SELECT * FROM shade_notes WHERE {where} ORDER BY created_at DESC, id LIMIT ?",
                            (*args, limit)).fetchall()
    return [{**dict(r), "at": _when(r["created_at"])} for r in rows]


def note(user: User, note_id: str) -> Optional[Dict[str, Any]]:
    with connection() as conn:
        r = conn.execute("SELECT * FROM shade_notes WHERE id = ? AND user_id = ?", (note_id, user.id)).fetchone()
    return dict(r) if r else None


def _mark(user: User, column: str, where: str, args: Sequence[Any], value: Optional[str]) -> int:
    with connection() as conn:
        n = conn.execute(f"UPDATE shade_notes SET {column} = ? WHERE user_id = ? AND {where}", (value, user.id, *args)).rowcount
        conn.commit()
    if n:
        touch(user)
    return n


def done(user: User, note_id: str, back: bool = False, rev: int = 0) -> bool:
    """The user handled one note (``back``: not after all). ``rev``: the telling they saw; one that was told again since
    still asks."""
    where, args = "id = ? AND settled_at IS " + ("NOT NULL" if back else "NULL"), [note_id]
    if rev:
        where, args = f"{where} AND rev = ?", [*args, rev]
    return bool(_mark(user, "settled_at", where, args, None if back else _iso(clock.now())))


def settle(user: User, *, tag: str = "", ref: str = "") -> int:
    """What was told under ``tag``, or about ``ref``, is over: it goes from every device."""
    if not tag and not ref:
        return 0
    where, arg = ("tag = ?", tag) if tag else ("about = ?", ref)
    return _mark(user, "settled_at", f"{where} AND settled_at IS NULL", (arg,), _iso(clock.now()))


def seen(user: User, ids: Iterable[str]) -> int:
    """``user`` saw these notes (what asks for them is settled by :func:`done`)."""
    ids = [str(i) for i in ids][:200]
    if not ids:
        return 0
    return _mark(user, "seen_at", f"seen_at IS NULL AND lane != '{NEED}' AND id IN ({','.join('?' * len(ids))})", ids,
                 _iso(clock.now()))


# --- What needs the user ----------------------------------------------------------------------

HEADLINE = ("who", "at", "urgent")        # only on the day line: a device's shade has no use for them


def waits(item: Mapping[str, Any], away: Iterable[str]) -> bool:
    """Whether the user keeps everything a card asks out of "Needs you" (``away``: :func:`put_away`): by the kind of the
    card (``about``), or of each thing it asks."""
    asks = item.get("asks") or ()
    return item.get("about") in away or bool(asks) and all(a.get("about") in away for a in asks)


def _of_card(item: Mapping[str, Any], away: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """What one card asks: its own ``asks`` (but the kinds put ``away``), else the card itself."""
    asks = item.get("asks")
    if asks:
        return [{k: v for k, v in a.items() if k != "about"} for a in asks if a.get("about") not in away]
    ref = item.get("ref") or {}
    path = {"thread": "/chat/{}", "job": "/jobs/{}"}.get(str(ref.get("type")), "/").format(ref.get("id"))
    # A card's ``source`` says how long ago it came, which changes by itself: not in here.
    return [{"key": str(item["id"]), "title": item.get("title") or "", "text": item.get("why") or "", "open": path}]


def note_cards(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    """A Now card for each note that asks for ``user`` and has no card of its own."""
    rows = notes(user, NEED)
    if not rows:
        return []
    with connection() as conn:
        labels = {k: r["label"] for k, r in _known(conn, user).items()}
    out = []
    for r in rows:
        # Its buttons name the telling they answer (``@<rev>``): one pressed late never settles a newer one.
        key, got = f"{CARD}:{r['id']}", action("done", "Got it", {"rev": r["rev"]})
        go = action("go", "Open", {"path": r["link"]}, client=True) if r["link"] and r["link"] != "/" else None
        out.append({
            "id": key, "kind": "note", "source": " · ".join(x for x in (labels.get(r["kind"], ""), ago(r["at"], now)) if x),
            "title": r["title"], "why": r["text"], "primary": go or got, "secondary": [got] if go else [],
            "schedulable": False, "ref": None, "blocks": [],
            "asks": [{"key": key, "title": r["title"], "text": r["text"], "open": r["link"] or "/", "tag": r["tag"], "rev": r["rev"],
                      "acts": [{"id": f"{key}@{r['rev']}", "action": "done", "label": "Got it"}]}]})
    return out


def needs(user: User, cards: Iterable[Mapping[str, Any]], first: Sequence[str]) -> List[Dict[str, Any]]:
    """What needs ``user`` now, one entry per thing: ``{key, card, title, text, open?, tag?, rev?,
    answer?, phone?, elsewhere?, acts?, who?, at?, urgent?}`` (the last three, :data:`HEADLINE`: the person who waits for
    an answer, since when, and whether it is urgent, for the day's one sentence, core/day_track.py).

    ``first``: the ids of the ``cards`` that ask (core/day.py ``queue``). ``elsewhere``: another app's own notification is
    there for it, so a device counts it and shows none of its own. ``acts``: Now actions that settle it (``POST /api/now/act``)."""
    from core import live
    by_id = {str(c.get("id")): c for c in cards}
    away = put_away(user)
    out: List[Dict[str, Any]] = []
    taken: Set[str] = set()

    def add(entry: Dict[str, Any]) -> None:
        if entry["key"] not in taken:
            taken.add(entry["key"])
            out.append({k: v for k, v in entry.items() if v not in (None, "", False)})

    for card_id in first:
        for ask in _of_card(by_id[card_id], away) if card_id in by_id else ():
            add({**ask, "card": card_id, "title": clip(one_line(str(ask.get("title") or "")), TITLE_MAX),
                 "text": clip(str(ask.get("text") or ""), TEXT_MAX)})
    for c in live.active(user):
        if c.activity.needs and f"{c.addon}.asks" not in away:  # an add-on's own word for "it asks" (browser.asks)
            add({"key": f"live:{c.id}", "live": c.id, "title": c.activity.title, "text": clip(c.activity.text, TEXT_MAX),
                 "open": c.activity.open})
    return out


def known(user: User) -> Dict[str, Any]:
    """What Dana told quietly and the user has not seen yet, for the day: ``{count, ids, open, lines: [{title, text,
    open?}]}``, newest first; ``open``: the page with all of it."""
    rows = notes(user, KNOW)
    return {"count": len(rows), "ids": [r["id"] for r in rows], "open": SCREEN,
            "lines": [{"title": r["title"], "text": clip(one_line(r["text"]), SAID_MAX), **({"open": r["link"]} if r["link"] else {})}
                      for r in rows[:LINES_MAX]]}


def news(user: User) -> List[Dict[str, Any]]:
    """The quiet notifications: ``[{id, rev, at, title, text, open}]``, newest first; ``open``: what it is about, else its own
    page. Older ones than :data:`NEWS_MAX` are only in Dana."""
    return [{"id": r["id"], "rev": r["rev"], "title": r["title"], "text": r["text"], "at": r["created_at"], "open": r["link"] or f"{SCREEN}_one?id={r['id']}"}
            for r in notes(user, KNOW, limit=NEWS_MAX)]


# --- Telling the devices --------------------------------------------------------------------

_sent: Dict[str, str] = {}                 # user id → the state their devices have
_sending: Dict[str, asyncio.Lock] = {}
_waiting: Dict[str, "asyncio.Task[None]"] = {}
_told: Dict[str, int] = {}                 # user id → how many pushes that ask for them went out


def touch(user: User) -> None:
    """Something changed: send the state shortly (once for several changes; nothing when it is the same)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:                   # a worker thread: the loop's next tick sends it
        _dirty.add(user.id)
        return
    if user.id in _waiting:
        return
    task = loop.create_task(_soon(user), name=f"shade-{user.id}")
    _waiting[user.id] = task


def told(user: User) -> None:
    """A push that asks for ``user`` went out, so their devices show more than the last state said: they get the state
    again, also when it is the same as the last one (it may be settled already)."""
    _told[user.id] = _told.get(user.id, 0) + 1
    _sent.pop(user.id, None)
    touch(user)


_dirty: Set[str] = set()


async def _soon(user: User) -> None:
    try:
        await asyncio.sleep(SETTLE_SECONDS)
    finally:
        _waiting.pop(user.id, None)        # a change from here on is another round
    try:
        await push(user)
    except Exception:
        logger.exception(f"The notification state of user {user.id} was not sent")


async def state(user: User) -> Dict[str, Any]:
    """The whole state for ``user``'s devices: ``{at, count, needs, news, more?, partial?}`` (tests/fixtures/shade_web.json).
    ``more``: the keys of what needs them beyond :data:`NEEDS_MAX`. ``partial``: something could not be read just now, so
    what is missing here is not settled."""
    from core import now as now_screen
    at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")  # before reading: what comes meanwhile is newer
    line = (await now_screen.build(user, fresh=True))["line"]
    needs_ = line["needs"]
    more = [n["key"] for n in needs_["items"][NEEDS_MAX:]]
    return {"at": at, "count": needs_["count"], "needs": [{k: v for k, v in n.items() if k not in HEADLINE} for n in needs_["items"][:NEEDS_MAX]], "news": news(user),
            **({"more": more} if more else {}), **({"partial": True} if needs_.get("partial") else {})}


async def push(user: User) -> bool:
    """Send :func:`state` when it differs from what the devices have. True when it was sent."""
    async with _sending.setdefault(user.id, asyncio.Lock()):  # a change and the tick at once: one of them sends it
        return await _push(user)


async def _push(user: User) -> bool:
    from core import notify
    if not notify.device_reaches(user):
        _sent.pop(user.id, None)
        return False
    before = _told.get(user.id, 0)
    data = await state(user)
    shown = json.dumps({k: v for k, v in data.items() if k != "at"}, sort_keys=True, ensure_ascii=False)
    if _sent.get(user.id) == shown:
        return False
    if not any((await notify.send(user, notify.Message(kind=EVENT, data=data, replace=True))).values()):
        return False                       # not taken: tried again at the next change or tick
    if _told.get(user.id, 0) == before:    # else one was told meanwhile: the round it asked for sends the state again
        _sent[user.id] = shown
    return True


async def tick() -> None:
    """Every user's state, for what changes by itself (a time that passed, an app's own notification gone)."""
    for user in users.list_users():
        try:
            await push(user)
        except Exception:
            logger.exception(f"The notification state of user {user.id} was not sent")


async def run_loop() -> None:
    """Send what changed by itself: each :data:`TICK_SECONDS`, and soon after a change made in a worker thread."""
    since = 0.0
    while True:
        await asyncio.sleep(2)
        since += 2
        try:
            if since >= TICK_SECONDS:
                since = 0.0
                _dirty.clear()
                await tick()
                continue
            while _dirty:
                user = users.get(_dirty.pop())
                if user is not None:
                    touch(user)
        except Exception:
            logger.exception("Notification state: a pass failed; the loop goes on")


async def drain() -> None:
    """Wait for the states under way (tests)."""
    while _waiting:
        await asyncio.gather(*list(_waiting.values()), return_exceptions=True)
