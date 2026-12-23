"""The ``showcase`` screens (a module the manifest names in ``modules=``): the Plants
screen the phone's Library lists (``web=False``: the web's has the addon's own Plants
page), a plant's own screen opened from a row, and the actions their buttons call.

A screen is data: Dana draws it, on the phone and on the web (server/docs/screens.md).
No code of the addon runs there.
"""

import datetime
from typing import Any, Dict, Optional

from core import clock, screens, undo
from core.screens import Action, Done, Input, Open, Row, Screen, ScreenContext, Section
from core.users import User
from addons.showcase import store
from addons.showcase.addon import addon


def _last(p: Dict[str, Any], now: datetime.datetime) -> str:
    if not p["last_watered"]:
        return "never watered"
    days = (now - datetime.datetime.fromisoformat(p["last_watered"])).days
    return "watered today" if days <= 0 else f"watered {days} day{'s' if days > 1 else ''} ago"


# --- reference: screen ---
@addon.screen("plants", title="Plants", icon="sprout", description="What needs water, every plant, add one",
              order=85, web=False)
def plants_screen(user: User, ctx: ScreenContext) -> Screen:
    """The user's plants: those that need water (a tool button each), all of them, and a form to add one."""
    plants, due = store.plants(user), store.due(user, ctx.now)
    thirsty = [Row(p["name"], f"Every {p['every_days']} days · {_last(p, ctx.now)}", icon="droplets",
                   action=Action("Watered", tool="showcase_water", args={"plant_id": p["id"]}),
                   open=Open("plant", {"id": p["id"]}))
               for p in due]
    every = [Row(p["name"], _last(p, ctx.now).capitalize(), icon="sprout", value=f"Every {p['every_days']} d",
                 open=Open("plant", {"id": p["id"]}))
             for p in plants]
    return Screen(
        "Plants",
        f"{len(plants)} plant{'s' if len(plants) != 1 else ''} · {len(due)} need water",
        sections=[
            Section("Need water", rows=thirsty, empty="Every plant has water."),
            Section("All plants", rows=every, empty="No plants yet: add one below."),
            Section("Add a plant", inputs=[
                Input("name", "Name", placeholder="Basil", required=True),
                Input("every_days", "Water every (days)", type="number", value=3),
            ], submit=Action("Add", action="add")),
        ],
        primary=Action("Water all", action="water_all") if due else None,
    )


@addon.screen_action("add")
async def add(user: User, args: Dict[str, Any]) -> Done:
    """The form's values: a new plant (values come from the client: checked here)."""
    name = str(args.get("name") or "").strip()
    try:
        every = int(args.get("every_days") or 3)
    except (TypeError, ValueError):
        raise screens.Refused("Water every: give a number of days.")
    if not name or not 1 <= every <= 60:
        raise screens.Refused("Give the plant a name, watered every 1 to 60 days.")
    plant_id = store.add_plant(user, name[:60], every)
    return Done(f"Added {name}", undo.record(f"Add {name}", lambda: store.remove(user, plant_id), source="showcase"))
# --- end ---


@addon.screen_action("water_all")
async def water_all(user: User, args: Dict[str, Any]) -> Done:
    """Every plant that needs water is watered now (one Undo puts all of them back)."""
    now = clock.now()
    before = [(p["id"], p["last_watered"]) for p in store.due(user, now)]
    for plant_id, _ in before:
        store.water(user, plant_id, now)

    def put_back() -> None:
        for plant_id, last in before:
            store.unwater(user, plant_id, last)
    return Done(f"Watered {len(before)}", undo.record("Water all", put_back, source="showcase"))


def _plant(user: User, params: Dict[str, str]) -> Optional[Dict[str, Any]]:
    raw = params.get("id", "")
    return store.plant(user, int(raw)) if raw.isdigit() else None


@addon.screen("plant", title="A plant", nav=False)
def plant_screen(user: User, ctx: ScreenContext) -> Screen:
    """One plant (``id`` in the params, never trusted): its care, Watered, Forget (the tool asks first)."""
    p = _plant(user, dict(ctx.params))
    if p is None:
        raise screens.Refused("No such plant.", 404)
    thirsty = any(d["id"] == p["id"] for d in store.due(user, ctx.now))
    return Screen(p["name"], _last(p, ctx.now).capitalize(), sections=[
        Section("Care", rows=[
            Row("Water every", icon="droplets", value=f"{p['every_days']} days"),
            Row("Needs water", icon="sprout", state="Yes" if thirsty else "No",
                tone="warn" if thirsty else "good"),
            Row("Remind me", "In your reminders", icon="bell", action=Action("Open", link="/tasks")),
        ]),
        Section("", rows=[Row("Forget this plant", "Its watering history goes too",
                              action=Action("Forget", tool="showcase_forget", args={"plant_id": p["id"]},
                                            destructive=True))]),
    ], primary=Action("Watered", tool="showcase_water", args={"plant_id": p["id"]}))
