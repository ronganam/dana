# Add-on screens

An addon can give Dana a screen of its own without any client code: it describes the screen as data (`core/screens.py`), the server validates it, and the phone app and the web draw it with their own components, in Dana's look (`../../docs/design.md`). A page is written once and works on both. Each lists the screens of the user's addons in its **Library**; none is named in a client. An addon that needs more than this on the web writes a page (`../../docs/addons.md`, "Web"); when that page shows the same thing, the web's Library lists only the page: by itself when both have the same name, else the screen says `web=False`.

A screen is deliberately small: what Dana's own list screens are made of, nothing an addon could use to look or behave unlike Dana.

- a header: `title`, one `subtitle` line, at most one **primary** (filled) button;
- **filters** (optional, version 2): what the screen shows, chosen right under the header, applied the moment one changes (below);
- **sections** in order, each with a title and any of: a paragraph (`text`), **rows** in one tonal group (`empty` says what it means when there are none), a **form** (inputs and its submit);
- a **row**: a leading icon (Dana's live-activity icons, `core.live.ICONS`) *or* initials, a title, one supporting line, and **one** trailing thing: a value, a state word coloured by its tone (`neutral`, `good`, `warn`, `bad`, `muted`), one button, or a chevron when it opens a screen; plus up to 4 more actions in its overflow menu;
- **inputs**: `text` (one line, up to 200 characters), `multiline` (version 3: a long text, up to 4,000 characters, its line breaks kept; for a form that calls an action or a tool, not for filters nor a form that opens a screen), `number`, `choice` (a picker with a search field past 8 options; an option can carry a `hint`, shown under it and searched too), `toggle`, `date` (`YYYY-MM-DD`), `time` (`HH:MM`);
- **actions** do exactly one of: call the addon's `@addon.screen_action(name)`, run one of the addon's own tools (Dana's confirmation rule applies: a `confirm` tool asks first, with Dana's words for it), open another of the addon's screens with params, or go to another place in Dana (`link="/money"`, version 4: a path inside Dana only, an address outside is refused; not on a form). `confirm="…"` asks before any action; `destructive=True` colours it as one.

Two levels only, like the rest of the app: a screen listed in the Library (`nav=True`) and screens its rows open (`nav=False`, given params). Opening the screen that is already shown replaces it (a form searching the same screen), so Back always goes one level up.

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

They are drawn under the header, compactly: a choice of more than four options as a field (its label small, the picked option large) that opens a searchable list; the `swap` pair in one card with ⇅ beside it; a choice of up to four as a segmented row; dates ("Today", "Tomorrow", "Tue 9 Dec") and times as tonal buttons, toggles as switch chips, in one wrapping row. Changing one opens the same screen again at once with **every** filter's value merged over its current params (no submit button; the old answer stays, dimmed, until the new one comes). The screen function reads them in `ctx.params` like any params and draws the filters with the values it used, so a refresh keeps the choice. Validation: 1 to 12 inputs, names differ, `swap` names two of them of the same type.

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
- A form's submit with `action=` gets the inputs typed (numbers as numbers, toggles as booleans, a `multiline` text with its line breaks) merged over its own `args`; with `open=` the values become the opened screen's params as text (a toggle `"1"` / `"0"`).
- An action answers `Done(message, undo=undo_id, open=Open(...))`: the message shows in a snackbar, with Undo when it gave an undo id; then the client opens `open` or draws the screen again. `raise screens.Refused("plain words", status)` refuses (the message is shown); in a screen function it is a 404-style "not there any more" (the client goes back a level).
- `refresh=` (seconds, at least 15) redraws it while it is on screen (a train's delay); 0: when it is opened and after each action.
- Everything is validated before it leaves the server (`screens.ScreenError`, logged; the client is told `screen_invalid`): lengths (title 80, text 200, label 40, value 24, paragraph 1000, a `multiline` value 4000), counts (20 sections, 200 rows, 12 inputs, 400 options, 4 menu actions, 12 params), one trailing thing per row, an icon or initials, a tool that belongs to the addon, args that are JSON (4 KB). What a client sends back is checked too: a text over 4,000 characters is refused with those words.

Every field with an example: `addon-reference.md`, "Screens" (the showcase's Plants screen, `examples/addons/showcase/screens.py`). Tests run a screen without a client: `await screens.render(user, addon, id, params)` gives the wire form, `await screens.act(user, addon, action=…, args=…)` the answer (`tests/test_screens.py`).

## The API

Each needs the addon active for the caller (else 403 `not_connected`); `core/screens_api.py`.

| Route | Answer |
|---|---|
| `GET /api/screens` | `{version, screens: [{addon, id, title, icon, text, order, web}]}`: the `nav` screens of the caller's active addons, by `order` then title; `web` false: the addon has its own web page for it |
| `GET /api/screens/{addon}/{id}?<params>` | the screen (below); 404 `not_found` (no such screen, or it refused), 502 `screen_invalid` |
| `POST /api/screens/{addon}/act` `{action \| tool, args, confirmed}` | `{ok, message, undo_id?, open?: {screen, params}}`; 409 `{error: "needs_confirmation", confirm}` for a tool that asks first (send it again with `confirmed: true`); `{error: "refused", message}` with the action's status |

The wire form (version 2 added `filters` and option `hint`s, version 3 the `multiline` input, version 4 an action's `link`; `tests/fixtures/screens_web.json`, which the Android contract test and the web's test read):

```json
{"version": 4, "addon": "garden", "id": "beds", "title": "Garden", "subtitle": "Season: spring", "icon": "sprout",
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
     "submit": {"label": "Show", "open": {"screen": "beds", "params": {}}}}},
   {"title": "Write it down", "rows": [], "form": {"inputs": [
       {"name": "notes", "label": "Notes", "type": "multiline", "value": "Stake the tall ones.\nWater before nine."}],
     "submit": {"label": "Save", "action": "note"}}}],
 "filters": {"inputs": [
     {"name": "from_bed", "label": "From", "type": "choice", "value": "north",
      "options": [{"value": "north", "label": "North bed", "hint": "ערוגה צפונית"}, {"value": "south", "label": "South bed"}]},
     {"name": "to_bed", "label": "To", "type": "choice", "value": "south", "options": ["…"]}],
   "swap": ["from_bed", "to_bed"]}}
```

**Versions.** A client draws what it knows and drops the rest: a row, input or action of a kind it does not know is left out, never an error; a form with a *required* input it does not know shows "Update the app to edit this" (the web: "Reload the page to edit this.") in place of its fields. A new kind of part raises `VERSION`; removing or changing the meaning of a field is not done.

## The web

`static/addon-screen.js` (+ `addon-screen.css`) draws the same payload in the core screen `screens` (`#panel-screens`), with the kit's classes (`web-design.md`). `/screens/<addon>/<id>?<params>` opens one, from the address bar, a link, a push, a chat's `open` button or `api.open("screens/<addon>/<id>")` in an addon's page. The Library lists the `nav` screens beside the pages, except those with `web=False` and those named like one of their add-on's own pages; such a screen still opens by its link.

- **Text**: every value goes in with `textContent` or `setAttribute`, never as HTML; an icon is only a name. Titles, texts and fields are `dir="auto"`.
- **A link** (`{"label": "Open", "link": "/money"}`): another described screen opens over this one, a page opens as from the navigation; Back returns here.
- **History**: each screen opened is an entry (`history.state.depth`), so the browser's Back and the header's arrow go one level up and come back to the same place and control. A filter replaces the address. Back past the first screen is the place it was opened from.
- **Refresh**: a part that did not change keeps its elements, so what is being typed survives `refresh`; a value the user changed stays until the form is sent. It refreshes only while the tab is visible. Answers are kept in memory, usable for 15 minutes and dimmed after that until the new one comes.
- **What goes wrong**: a refusal shows beside the form it came from, else in a snackbar that stays until dismissed; a filter the screen refuses goes back to the last one that worked; a screen that is gone (404) goes one level up, with its words.

The pure part (`DanaScreensCore`: routes, form values, filters, the option search) and the drawing are tested by `tests/test_web_screens.mjs` on the shared fixture.

## The phone

`ui/screens/addons/AddonScreenView.kt` draws a screen (`PageHeader`, the filters (`ScreenFilterBar.kt`, with the searchable `ChoiceSheet` every choice of many uses), `SectionHeader`, `GroupedSection` of `NowRowLayout` rows (a row's words take up to three lines; each screen keeps its scroll place), an M3 `Button` for the primary, tonal buttons, the overflow menu, a text field of several lines for `multiline`, pickers for choice / date / time); `ui/viewmodels/AddonScreensController.kt` keeps the list, the stack of opened screens, the question before an action and Undo; `data/screens/` the API, the form values and the kept answers (`ScreenCache`: each screen's last answer per user and params, in memory and the app's cache folder, up to 12 hours). A screen opens at once with its kept answer, drawn as it is and usable, with the thin loading bar, while the fresh one comes (older than 15 minutes: dimmed, like another question's answer); the Library's list reads each screen ahead, so the first look is already current. So a screen function may take a moment, but should never keep its user waiting on a slow service: show what you have and fetch on in the background (the israel_rail add-on waits at most 1.5 s for a fresh answer when it has an older one). The Library lists the screens among its other rows, in the web's order and with their `text` (`ui/shell/LibraryPlaces.kt`); an action's `link` opens another described screen over this one and any other place as a push's `open` does (a path the app doesn't have is ignored); a link `/screens/<addon>/<id>` (a live activity's or a push's `open`) opens one. Unfolded, the screen opens in the Library's right pane.
