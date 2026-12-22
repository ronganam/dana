# Add-on screens

An addon can give Dana's phone app a screen of its own without any code on the phone: it describes the screen as data (`core/screens.py`), the server validates it and the app draws it with its own components, in Dana's look (`../../docs/design.md`). The phone lists every screen of the user's addons in **More → Add-ons**; none is named in the app. The web shows an addon's own pages (`../../docs/addons.md`, "Web"), not these.

A screen is deliberately small: what Dana's own list screens are made of, nothing an addon could use to look or behave unlike Dana.

- a header: `title`, one `subtitle` line, at most one **primary** (filled) button;
- **filters** (optional, version 2): what the screen shows, chosen right under the header, applied the moment one changes (below);
- **sections** in order, each with a title and any of: a paragraph (`text`), **rows** in one tonal group (`empty` says what it means when there are none), a **form** (inputs and its submit);
- a **row**: a leading icon (Dana's live-activity icons, `core.live.ICONS`) *or* initials, a title, one supporting line, and **one** trailing thing: a value, a state word coloured by its tone (`neutral`, `good`, `warn`, `bad`, `muted`), one button, or a chevron when it opens a screen; plus up to 4 more actions in its overflow menu;
- **inputs**: `text`, `multiline` (a long text, up to 4,000 characters), `number`, `choice` (a picker with a search field past 8 options; an option can carry a `hint`, shown under it and searched too), `toggle`, `date` (`YYYY-MM-DD`), `time` (`HH:MM`);
- **actions** do exactly one of: call the addon's `@addon.screen_action(name)`, run one of the addon's own tools (Dana's confirmation rule applies: a `confirm` tool asks first, with Dana's words for it), or open another of the addon's screens with params. `confirm="…"` asks before any action; `destructive=True` colours it as one.

Two levels only, like the rest of the app: a screen listed in More (`nav=True`) and screens its rows open (`nav=False`, given params). Opening the screen that is already shown replaces it (a form searching the same screen), so Back always goes one level up.

## Filters

A screen that shows a search's answer (trains between two stations, spending in a month) puts the question in `filters`, not in a form at the bottom:

```python
Screen("Trains", sections=[...], filters=screens.Filters([
    Input("from", "From", type="choice", value=frm, options=stations),
    Input("to", "To", type="choice", value=to, options=stations),
    Input("arrive_by", "Leave or arrive", type="choice", value="0",
          options=[Option("0", "Leave at"), Option("1", "Arrive by")]),
    Input("date", "Day", type="date", value=day),
    Input("time", "Time", type="time", value=at),
], swap=("from", "to")))
```

The app draws them under the header, compactly: a choice of more than four options as a field (its label small, the picked option large) that opens a tall searchable sheet; the `swap` pair in one card with ⇅ beside it; a choice of up to four as a segmented row; dates ("Today", "Tomorrow", "Tue 9 Dec") and times as tonal buttons, toggles as switch chips, in one wrapping row. Changing one opens the same screen again at once with **every** filter's value merged over its current params (no submit button; the old answer stays, dimmed, until the new one comes). The screen function reads them in `ctx.params` like any params and draws the filters with the values it used, so a refresh keeps the choice. Validation: 1 to 12 inputs, names differ, `swap` names two of them of the same type.

## What an addon writes

```python
from core import screens, undo
from core.screens import Action, Done, Input, Open, Row, Screen, ScreenContext, Section

@addon.screen("plants", title="Plants", icon="sprout", description="What needs water", order=85)
def plants(user, ctx: ScreenContext) -> Screen:          # sync (a worker thread) or async
    due = [...]
    return Screen("Plants", subtitle=f"{len(due)} need water", sections=[
        Section("Need water", empty="Nothing needs water.", rows=[
            Row(p["name"], f"Every {p['every']} days", icon="droplets",
                action=Action("Watered", tool="showcase_water", args={"plant": p["name"]})) for p in due]),
        Section("All plants", rows=[
            Row(p["name"], p["last"], icon="sprout", value=f"Every {p['every']} d",
                open=Open("plant", {"id": str(p["id"])})) for p in all_plants]),
        Section("Add a plant", inputs=[Input("name", "Name", required=True),
                                       Input("every_days", "Water every (days)", type="number", value=3)],
                submit=Action("Add", action="add")),
    ], primary=Action("Water all", action="water_all") if due else None)

@addon.screen_action("add")                              # always async
async def add(user, args) -> Done:
    plant_id = store.add(user, args["name"], int(args.get("every_days") or 3))
    return Done(f"Added {args['name']}", undo.record(f"Add {args['name']}", lambda: store.remove(user, plant_id)))
```

- `ctx.params` are the screen's params (text, from a row's `Open` or a form that opens a screen); `ctx.now` is Dana's clock.
- A form's submit with `action=` gets the inputs typed (numbers as numbers, toggles as booleans) merged over its own `args`; with `open=` the values become the opened screen's params as text (a toggle `"1"` / `"0"`).
- An action answers `Done(message, undo=undo_id, open=Open(...))`: the message shows in a snackbar, with Undo when it gave an undo id; then the app opens `open` or draws the screen again. `raise screens.Refused("plain words", status)` refuses (the message is shown); in a screen function it is a 404-style "not there any more" (the app goes back a level).
- `refresh=` (seconds, at least 15) redraws it while it is on screen (a train's delay); 0: when it is opened and after each action.
- Everything is validated before it leaves the server (`screens.ScreenError`, logged; the app is told `screen_invalid`): lengths (title 80, text 200, label 40, value 24, paragraph 1000), counts (20 sections, 200 rows, 12 inputs, 400 options, 4 menu actions, 12 params), one trailing thing per row, an icon or initials, a tool that belongs to the addon, args that are JSON (4 KB).

Every field with an example: `addon-reference.md`, "Screens" (the showcase's Plants screen, `examples/addons/showcase/screens.py`). Tests run a screen without a phone: `await screens.render(user, addon, id, params)` gives the wire form, `await screens.act(user, addon, action=…, args=…)` the answer (`tests/test_screens.py`).

## The API

Each needs the addon active for the caller (else 403 `not_connected`); `core/screens_api.py`.

| Route | Answer |
|---|---|
| `GET /api/screens` | `{version, screens: [{addon, id, title, icon, text, order}]}`: the `nav` screens of the caller's active addons, by `order` then title |
| `GET /api/screens/{addon}/{id}?<params>` | the screen (below); 404 `not_found` (no such screen, or it refused), 502 `screen_invalid` |
| `POST /api/screens/{addon}/act` `{action \| tool, args, confirmed}` | `{ok, message, undo_id?, open?: {screen, params}}`; 409 `{error: "needs_confirmation", confirm}` for a tool that asks first (send it again with `confirmed: true`); `{error: "refused", message}` with the action's status |

The wire form (version 2: version 1 plus `filters` and option `hint`s; `tests/fixtures/screens_web.json`, which the Android contract test reads):

```json
{"version": 2, "addon": "garden", "id": "beds", "title": "Garden", "subtitle": "Season: spring", "icon": "sprout",
 "refresh": 60, "primary": {"label": "Add a bed", "action": "add", "args": {"kind": "raised"}},
 "sections": [
   {"title": "Beds", "empty": "No beds yet.", "rows": [
     {"title": "Tomatoes", "text": "Watered today", "icon": "sprout",
      "trailing": {"state": "Fine", "tone": "good"}, "open": {"screen": "bed", "params": {"id": "1"}}},
     {"title": "Herbs", "initials": "HB", "trailing": {"value": "3 plants"},
      "menu": [{"label": "Dig up", "tool": "garden_dig_up", "args": {"bed": "Herbs"},
                "confirm": "Garden dig up. Go ahead?", "destructive": true}]},
     {"title": "Back bed", "icon": "flame", "trailing": {"action": {"label": "Weed", "tool": "garden_weed"}}}]},
   {"title": "Notes", "text": "Water before nine.", "rows": []},
   {"title": "Show", "rows": [], "form": {"inputs": [
       {"name": "season", "label": "Season", "type": "choice", "value": "spring",
        "options": [{"value": "spring", "label": "Spring"}]}],
     "submit": {"label": "Show", "open": {"screen": "beds", "params": {}}}}}],
 "filters": {"inputs": [
     {"name": "from_bed", "label": "From", "type": "choice", "value": "north",
      "options": [{"value": "north", "label": "North bed", "hint": "ערוגה צפונית"}, {"value": "south", "label": "South bed"}]},
     {"name": "to_bed", "label": "To", "type": "choice", "value": "south", "options": ["…"]}],
   "swap": ["from_bed", "to_bed"]}}
```

**Versions.** A client draws what it knows and drops the rest: a row, input or action of a kind it does not know is left out, never an error. A new kind of part raises `VERSION`; removing or changing the meaning of a field is not done.

## The phone

`ui/screens/addons/AddonScreenView.kt` draws a screen (`PageHeader`, the filters (`ScreenFilterBar.kt`, with the searchable `ChoiceSheet` every choice of many uses), `SectionHeader`, `GroupedSection` of `NowRowLayout` rows, an M3 `Button` for the primary, tonal buttons, the overflow menu, pickers for choice / date / time); `ui/viewmodels/AddonScreensController.kt` keeps the list, the stack of opened screens, the question before an action and Undo; `data/screens/` the API, the form values and the kept answers (`ScreenCache`: each screen's last answer per user and params, in memory and the app's cache folder, up to 12 hours). A screen opens at once with its kept answer, drawn as it is and usable, with the thin loading bar, while the fresh one comes (older than 15 minutes: dimmed, like another question's answer); the Library's list reads each screen ahead, so the first look is already current. So a screen function may take a moment, but should never keep its user waiting on a slow service: show what you have and fetch on in the background (the israel_rail add-on waits at most 1.5 s for a fresh answer when it has an older one). The Library lists the screens under "Add-ons" (`ui/shell/destinations/LibraryDestination.kt`); a link `/screens/<addon>/<id>` (a live activity's or a push's `open`) opens one. Unfolded, the screen opens in the Library's right pane.
