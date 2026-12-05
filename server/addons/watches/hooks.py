"""The watches addon's background work and Now card: the 30-second time pass,
the daily prune of old fires and trace rows, the interest hints at start-up, and "Done?" cards when evidence suggests a
reminder's task got done by itself (closing it is always the user's call); the ``watch_create`` provider, through
which another add-on stores a watch it made from a spec (its default watches: money's alerts)."""

import datetime as dt
from typing import Any, Dict, List, Optional

from core import cards, clock, live
from core.addons import BriefingContext, Card, NowContext, Section
from core.users import User
from addons.watches import actions, compiler, engine, interest, offers, service, store, suggest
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
                               status: str = store.ACTIVE) -> Optional[str]:
    """Store a watch an add-on made from ``spec`` (validated like the page's editor; ``status`` active or
    paused) for ``user``; returns its id. Raises ``service.Invalid`` when the spec is refused."""
    row = await service.save_new(user, service.validate(user, spec), request)
    if status == store.PAUSED:
        row = service.set_status(user, row, store.PAUSED)
    return row["id"]


@addon.job(daily="04:20")
async def scan_offers(user: User) -> int:
    """Offer a repeating watch for a request the user keeps making (``offers.py``)."""
    return 1 if offers.scan(user) else 0


@addon.briefing("watches", rank=48)
def briefing_watches(user: User, ctx: BriefingContext) -> Optional[Section]:
    """What the user's watches did since yesterday (fires, actions waiting for them) and which end today."""
    since = ctx.now - dt.timedelta(hours=24)
    fired: List[Dict[str, Any]] = []
    held: List[str] = []
    ending: List[str] = []
    for w in store.list_for(user, [store.ACTIVE, store.DONE, store.EXPIRED]):
        recent = [f for f in store.fires(user, w["id"], 20)
                  if (S.parse_local(f["at"]) or since) > since and f["trigger_id"] != "evidence"]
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
    pts += [f"Watch fired: {f['title']}" + (f" ({f['times']}×)" if f["times"] > 1 else "") for f in fired[:2]]
    pts += [f"Ends today: {t}" for t in ending[:2]]
    return Section({"fired": fired[:5], "waiting": held[:5], "ending_today": ending[:5]}, points=pts)


def _held_evidence(user: User) -> List[Dict[str, Any]]:
    """(watch, fire) pairs of open reminders whose evidence waits for the user's answer."""
    out = []
    for w in store.list_for(user, [store.ACTIVE, store.PAUSED]):
        if w["kind"] != "reminder":
            continue
        for f in store.fires(user, w["id"], 50):
            if f["trigger_id"] == "evidence" and f["actions"] and f["actions"][0].get("status") == actions.HELD:
                out.append({"watch": w, "fire": f})
                break
    return out


@addon.now_cards(order=40)
def evidence_cards(user: User, ctx: NowContext) -> List[Card]:
    """A "Done?" card per reminder whose task an event suggests is done."""
    out = []
    for item in _held_evidence(user):
        w, f = item["watch"], item["fire"]
        out.append(Card(id=f"watch:{f['id']}", kind="watch", source="Watches",
                        title=f"Done? {w['spec'].get('task_title') or w['title']}",
                        why=f"Looks done: {S.summary(f['event_type'], f['event'])}",
                        primary=cards.action("close", "Done"), secondary=[cards.action("dismiss", "Not yet")],
                        schedulable=False))
    return out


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
                        secondary=[cards.action("dismiss", "No thanks")], schedulable=False))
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
        raise cards.ActError(f"Could not build the watch: {e}")
    return cards.result(f"Watching: {offer['title']}")


def _set_evidence(user: User, fire: Dict[str, Any], status: str, detail: str) -> None:
    acts = fire["actions"] or [actions.result("suggest_complete", status)]
    acts[0]["status"], acts[0]["detail"] = status, detail
    store.set_fire_actions(user, fire["id"], acts)


@addon.now_action("watch")
async def act(user: User, ref: str, action: str, args: Dict[str, Any], now: dt.datetime) -> Dict[str, Any]:
    """``close`` on a "Done?" card completes the reminder's task and ends the watch; ``dismiss`` keeps it."""
    fire = store.get_fire(user, ref)
    watch = store.get(user, fire["watch_id"]) if fire else None
    if fire is None or watch is None:
        raise cards.ActError("No such watch.", 404)
    if action == "dismiss":
        _set_evidence(user, fire, actions.SKIPPED, "you said not yet")
        return cards.result("Kept open")
    if action != "close":
        raise cards.ActError(f"'{action}' isn't an action for a watch")
    if watch.get("task_id"):
        await actions.complete_task(user, watch["task_id"])
    store.close(user, watch["id"], store.DONE)
    _set_evidence(user, fire, actions.DONE, "closed by you")
    return cards.result(f"Closed “{watch['title']}”")


@addon.live_action
async def live_act(user: User, current: live.Current, action: str, choice: str) -> live.HookResult:
    """Approve / Deny on a watch agent run's live activity: answer it; the resumed run gets its own activity."""
    if action not in ("approve", "deny"):
        return None
    why = await actions.answer(user, current, action)
    if why == "busy":
        return None  # Dana is busy in that chat: the card stays, try again
    return live.END
