"""The watches addon's background work and Now card: the 30-second time pass,
the daily prune of old fires and trace rows, the interest hints at start-up, the Now card offering a standing
watch for a repeated ask, the briefing's section; the providers ``watch_create``, through which another add-on
stores a watch it made from a spec (its default watches: money's alerts), and ``watch_stop`` / ``watch_paused_why``,
through which one that follows something for the watches says it can no longer (a page that is gone)."""

import datetime as dt
from typing import Any, Dict, List, Optional

from core import cards, clock, live
from core.addons import BriefingContext, Card, DayItem, NowContext, Section
from core.users import User
from addons.watches import actions, compiler, engine, interest, offers, service, standing, store, suggest
from addons.watches import spec as S
from addons.watches.addon import addon


@addon.job(every=dt.timedelta(seconds=30), timeout=25.0)
async def tick(user: User) -> int:
    """Fire due time triggers, deadlines and window ends for the user."""
    return await engine.tick(user)


@addon.job(daily="03:40")
async def prune(user: User) -> int:
    """Forget fires older than 90 days, trace rows older than 30 days or past 2000 per watch, and "Watch this"
    proposals left off for a day."""
    now = clock.now()
    return store.prune(user, now) + store.prune_trace(user, now) + suggest.prune(user, now)


@addon.job(at_start=True)
async def hint_interest(user: User) -> int:
    """Tell the event sources which values the user's active watches can fire on (``interest.py``)."""
    interest.update(user)
    return 0


@addon.provide("watch_create")
async def provide_watch_create(user: User, spec: Dict[str, Any], request: str,
                               status: str = store.ACTIVE, say_kind: str = "") -> Optional[str]:
    """Store a watch an add-on made from ``spec`` (validated like the page's editor; ``status`` active or
    paused) for ``user``; returns its id. ``say_kind``: a kind the add-on declares (``Addon(says=)``), for a watch
    the user did not ask for: its notify goes through ``core.speak``, not straight to them (docs/watches.md).
    Raises ``service.Invalid`` when the spec or the kind is refused."""
    clean = service.validate(user, spec)
    clean[S.WORDS_BY] = "dana"
    row = await service.save_new(user, clean, request, say_kind)
    if status == store.PAUSED:
        row = service.set_status(user, row, store.PAUSED)
    return row["id"]


@addon.provide("watch_stop")
async def provide_watch_stop(user: User, event_type: str, field: str, value: str, why: str) -> List[Dict[str, str]]:
    """Pause ``user``'s active watches that follow ``value`` (a page Dana can no longer look at), each showing
    ``why``; returns ``[{id, title}]``. Turning one on again tries once more (``Follow.start``)."""
    return [{"id": w["id"], "title": w["title"]} for w in service.stop(user, event_type, field, value, why)]


@addon.provide("watch_paused_why")
async def provide_watch_paused_why(user: User, watch_id: str) -> Optional[str]:
    """Why Dana paused this watch of ``user`` herself; None when it is on, gone, or the user paused it."""
    row = store.get(user, watch_id)
    return (service.paused_why(row) or None) if row is not None else None


@addon.on("core.zones.changed")
async def on_zone_renamed(user: User, data: Dict[str, Any]) -> None:
    """A zone renamed keeps the watches on it."""
    if data.get("renamed"):
        await service.zone_renamed(user, data["renamed"]["from"], data["renamed"]["to"])


@addon.job(daily="04:20")
async def scan_offers(user: User) -> int:
    """Offer a repeating watch for a request the user keeps making (``offers.py``)."""
    return 1 if offers.scan(user) else 0


def _dana_says(fire: Dict[str, Any]) -> bool:
    """Whether all a fire did was hand its words to ``core.speak``, which shows them itself."""
    return bool(fire["actions"]) and all(a.get("said") for a in fire["actions"])


@addon.briefing("watches", rank=48)
def briefing_watches(user: User, ctx: BriefingContext) -> Optional[Section]:
    """What the user's watches did since yesterday and, to say, what of it waits for them and which end today: a watch
    that fired said so then."""
    since = ctx.now - dt.timedelta(hours=24)
    fired: List[Dict[str, Any]] = []
    held: List[str] = []
    ending: List[str] = []
    for w in store.list_for(user, [store.ACTIVE, store.DONE, store.EXPIRED]):
        recent = [f for f in store.fires(user, w["id"], 20)
                  if (S.parse_local(f["at"]) or since) > since and not _dana_says(f)]
        if recent:
            fired.append({"title": w["title"], "times": len(recent)})
        if any(a.get("status") == actions.HELD for f in recent for a in f["actions"]):
            held.append(w["title"])
        end = S.window(w["spec"])[1]
        if w["status"] == store.ACTIVE and end is not None and end.date() == ctx.now.date() \
                and (w["spec"].get("on_deadline") or w["kind"] == "watch"):
            ending.append(w["title"])
    if not (fired or held or ending):
        return None
    pts = [f"Waiting for your OK: {t}" for t in held[:2]]
    pts += [f"Ends today: {t}" for t in ending[:2]]
    return Section({"fired": fired[:5], "waiting": held[:5], "ending_today": ending[:5]}, points=pts)


@addon.now_cards(order=60)
def offer_cards(user: User, ctx: NowContext) -> List[Card]:
    """The repeated ask waiting for an answer: make it a standing watch, or not."""
    out = []
    for o in offers.list_for(user, [offers.OFFERED])[:1]:
        when = o["request"].split(": ", 1)[0]  # "Every work day at 08:00"
        out.append(Card(id=f"watchoffer:{o['id']}", kind="watch_offer", source="Watches",
                        title=f"Make it standing? {o['title']}",
                        why=f"You asked this {o['times']} times in two weeks; it would come {when[:1].lower()}{when[1:]}",
                        primary=cards.action("accept", "Make it standing"),
                        secondary=[cards.action("dismiss", "No thanks")], schedulable=False, can_wait=True))
    return out


@addon.now_cards(order=61)
def standing_cards(user: User, ctx: NowContext) -> List[Card]:
    """A call the user approved three times in a row: stop asking for exactly this one, or keep asking."""
    return [Card(id=f"watchok:{row['id']}", kind="watch_offer", source="Watches",
                 title=f"Do this without asking from now on? {standing.words(user, row)}",
                 why=" · ".join(x for x in (f"You said yes three times in a row to your watch “{watch['title']}”",
                                            standing.detail(user, row)) if x),
                 primary=cards.action("accept", "Don't ask again"), secondary=[cards.action("dismiss", "Keep asking")],
                 schedulable=False, can_wait=True)
            for row, watch in standing.offers(user)[:1]]


@addon.now_action("watchok")
async def standing_act(user: User, ref: str, action: str, args: Dict[str, Any], now: dt.datetime) -> Dict[str, Any]:
    """``accept``: the watch makes this call without asking; ``dismiss``: it keeps asking (both on the watch)."""
    found = next(((row, watch) for row, watch in standing.offers(user) if row["id"] == ref), None)
    if found is None:
        raise cards.ActError("No such offer.", 404)
    if action not in ("accept", "dismiss"):
        raise cards.ActError(f"'{action}' isn't an action for an offer")
    if not standing.choose(user, found[1], ref, action == "accept"):
        raise cards.ActError("This watch asks before doing that now.")
    return cards.result("It won't ask again; you can change it on the watch" if action == "accept"
                        else "It keeps asking; you can change it on the watch")


def _place_slot(trigger: Dict[str, Any]) -> str:
    """The day line's moment of a place, car or train trigger ("" for any other event)."""
    kind, sep, signal = str(trigger.get("event_type") or "").rpartition(".")
    if kind != "core.signal" or signal not in ("location", "car", "train"):
        return ""
    where = {str(w.get("field")): str(w.get("value") or "") for w in trigger.get("where") or [] if w.get("op") == "eq"}
    if signal in ("car", "train"):
        return f"{signal}:leave" if where.get("action") == "leave" else f"{signal}:enter"
    if where.get("action") not in ("arrive", "leave") or not where.get("zone"):
        return ""
    return f"place:{where['action']}:{where['zone']}"


@addon.day_items
def coming_up(user: User, ctx: NowContext) -> List[DayItem]:
    """What Dana will do by herself next: a watch's next time, and those that wait for a place or the car."""
    out = []
    for w in store.list_for(user, [store.ACTIVE]):
        if any(a.get("type") in S.INTERNAL_ACTIONS for a in w["spec"].get("on_match") or []):
            continue
        slots = [s for s in (_place_slot(t) for t in w["spec"].get("triggers") or []) if s]
        at = S.parse_local(w["next_time"]) if w["next_time"] else None
        fields = {"watch_id": w["id"], "by": "dana"}
        if at is not None:
            out.append(DayItem(w["title"], "watch", at=at, fields=fields))
        elif slots:
            out.append(DayItem(w["title"], "watch", slot=slots[0], fields=fields))
    return out


@addon.day_past
def fired_today(user: User, ctx: NowContext) -> List[DayItem]:
    """What the user's watches told them or did today, one per watch (its last time)."""
    since = ctx.since or ctx.now
    out = []
    for f in store.fires_since(user, since):
        said = [a for a in f["actions"] if a.get("status") in (actions.DONE, actions.FAILED) and not a.get("said")]
        if not said:
            continue
        note = next((str(a.get("reply") or a.get("detail") or "") for a in said if a.get("reply") or a.get("detail")), "")
        more = f"{f['times']} times, last: " if f["times"] > 1 else ""
        out.append(DayItem(f["title"], "failed" if all(a.get("status") == actions.FAILED for a in said) else "watch",
                           at=S.parse_local(f["at"]), fields={"watch_id": f["watch_id"], "by": "dana",
                                                              "note": cards.clip(more + note, 160)}))
    return out


@addon.now_action("watchoffer")
async def offer_act(user: User, ref: str, action: str, args: Dict[str, Any], now: dt.datetime) -> Dict[str, Any]:
    """``accept`` makes the repeating watch; ``dismiss`` declines (it stays listed on the Watches page)."""
    offer = offers.get(user, ref)
    if offer is None:
        raise cards.ActError("No such offer.", 404)
    if action == "dismiss":
        await offers.answer(user, offer, offers.DECLINED)
        return cards.result("Declined; you can change it on the Watches page")
    if action != "accept":
        raise cards.ActError(f"'{action}' isn't an action for an offer")
    try:
        await offers.answer(user, offer, offers.ACCEPTED)
    except compiler.CompileError as e:
        raise cards.ActError(e.message)
    except service.Invalid as e:
        raise cards.ActError(str(e))
    return cards.result(f"Watching: {offer['title']}")


@addon.live_action
async def live_act(user: User, current: live.Current, action: str, choice: str) -> live.HookResult:
    """Approve / Deny on a watch agent run's live activity: answer it; the resumed run gets its own activity."""
    if action not in ("approve", "deny"):
        return None
    why = await actions.answer(user, current, action)
    if why == "busy":
        return None  # Dana is busy in that chat: the card stays, try again
    if why == actions.CARD_ONLY:
        # A connected app's request: approved only on its card. The activity stays, drawn again without Approve.
        return actions.redrawn(user, current) or None
    return live.END
