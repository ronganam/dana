"""The "Leave on time" page (docs/travel.md, "The page")."""
from __future__ import annotations

from typing import Any, Dict, List

from core import clock, routine, signals, undo, zones
from core.addons import store as connections
from core.cards import clip
from core.screens import MAX_TEXT, MAX_TITLE, Action, Done, Input, Option, Refused, Row, Screen, ScreenContext, Section
from core.users import User
from addons.travel import plan, store
from addons.travel.addon import addon
from addons.travel.places import local
from addons.travel.store import CAR, TRANSIT, WALKING

ICONS = {CAR: "car", TRANSIT: "bus", WALKING: "footprints"}
WAYS = {CAR: "Car", TRANSIT: "Public transport", WALKING: "Walking"}


def _row(t: plan.Trip, mode: str) -> Row:
    e = t.event
    title, icon, value = clip(e.title, MAX_TITLE), "map-pin", ""
    if t.why:
        words = t.why
    elif t.leave is not None and t.origin is not None:
        words = f"From {clip(t.origin.name, 80)}, {t.minutes} min by {plan.source_words(t.source, mode)}"
        icon, value = ICONS[mode], f"Leave {local(t.leave):%H:%M}"
    elif t.row is not None and t.row.trip == t.trip and not t.moved and t.row.why:
        words = t.row.why
    else:
        at = plan.first_look(e)
        words = f"Dana looks at the way from {local(at):%H:%M}" if at > clock.now() else "Dana is about to look at the way"
    # The time leads the second line: before a Hebrew title it would land at the wrong end.
    return Row(title, clip(f"{local(e.start):%H:%M} · {words}", MAX_TEXT), icon=icon, value=value)


def _missing(user: User, chosen: store.Choices, read: bool) -> List[Row]:
    rows = []
    if not read:
        rows.append(Row("Your calendar can't be read right now", "Dana tries again by herself"))
    if not signals.usable(user, "location"):
        rows.append(Row("Dana doesn't know where you are", "Let the Dana app on your phone use its location"))
    if zones.home(user) is None:
        rows.append(Row("Dana doesn't know where Home is", "Set it in Settings, Zones"))
    if not plan.google_key():
        rows.append(Row("There is no Google Maps key",
                        "Dana knows only ways you drove at least 4 times. An admin can set a key on the add-on's page"
                        if chosen.mode == CAR else "Without it Dana can't tell. An admin can set a key on the add-on's page"))
    return rows


@addon.screen("leave", title="Leave on time", icon="map-pin", order=28, description="When to leave for today's events")
async def leave_screen(user: User, ctx: ScreenContext) -> Screen:
    events, chosen = await plan.near(user), store.choices(user)
    today = [t for t in plan.trips(user, events, ctx.now) if routine.day_of(t.event.start) == routine.day_of(ctx.now)]
    sections = [Section("Today", [_row(t, chosen.mode) for t in today[:50]],
                        empty="" if today else "No more events with a time today.")]
    missing = _missing(user, chosen, events is not None)
    if missing:
        sections.append(Section("What is missing", missing))
    sections.append(Section("How you go", inputs=[
        Input("mode", "How you travel", type="choice", value=chosen.mode, options=[Option(m, WAYS[m]) for m in store.MODES]),
        Input("buffer", f"Minutes to spare (0 to {store.BUFFER_MAX})", type="number", value=chosen.buffer)],
        submit=Action("Save", action="save")))
    sections.append(Section("What Google gets", text=(
        "The addresses of your events, and the place you leave from, are sent to Google Maps to ask how long the way takes. "
        "Titles, names and notes are not. Where you drove at least 4 times yourself, Google is not asked."
        if plan.google_key() else
        "Nothing now. With a key, the addresses of your events and the place you leave from are sent to Google Maps; "
        "titles, names and notes are not.")))
    return Screen("Leave on time", "Said once, about 15 minutes before you need to leave. An early start is also said the evening before", sections)


@addon.screen_action("save")
async def save(user: User, args: Dict[str, Any]) -> Done:
    buffer, mode = store.minutes_of(args.get("buffer")), args.get("mode")
    if buffer is None:
        raise Refused(f"Minutes to spare are a whole number, 0 to {store.BUFFER_MAX}.")
    if mode not in store.MODES:
        raise Refused("Pick how you travel.")
    old = store.choices(user)

    def put(c: store.Choices) -> None:
        connections.update(user, store.ADDON, settings={"mode": c.mode, "buffer": c.buffer}, by=user)

    put(store.Choices(mode, buffer))
    return Done("Saved", undo=undo.record("Changed how you travel", lambda: put(old), source=store.ADDON))
