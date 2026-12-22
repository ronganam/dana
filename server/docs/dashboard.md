# Dashboards (tablets and TVs)

A tablet or a TV shows a **dashboard**: widgets that addons declare, laid out from a **preset** (Kitchen,
Bedroom, Hall, Living room) plus the edits made on the web (Devices → the device's dashboard button). The
tablet runs the Android `kiosk` flavor and the TV its `tv` flavor (`android/docs/kiosk.md`, `android/docs/tv.md`).

Code: `core/dashboard.py` (presets, layouts, who reads what, the payload), `core/dashboard_api.py` (the page and
the API), the table `dashboards` (`core/db/migrations/`), the page `static/dashboard.{html,css,js}`, the editor
`static/dashboard-editor.js` (on the Devices page, `static/devices.js`), the widget hook `@addon.widget`
(`core/addons/addon.py`, `docs/addon-reference.md`) and the renderers' SDK `Dana.widget` (`static/dana.js`).
Tests: `tests/test_dashboard.py`, `tests/test_web_dashboard_editor.mjs`; the payloads clients read are
captured in `tests/fixtures/dashboard_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_dashboard`).

## Widgets

A widget is an addon's: `@addon.widget(key, title=, script=, sizes=, settings=, description=, icon=, refresh=)`
on a function `f(user, ctx: WidgetContext) -> dict` (or async) giving its data for a user, and a script in the
addon's `web/` folder that draws it with `Dana.widget(key, {mount, update?, unmount?, style?, bare?})`
(`docs/writing-an-addon.md`, "Dashboard widgets"). `ctx` holds the placed widget's `settings` (every setting
it declares, defaults filled in), the `size` it is drawn at and `now`. Like every hook it runs only for a user
who has the addon: on the dashboard of one who does not it answers `not_connected` (and the editor does not
offer it). Sizes: `small` (one cell), `medium` (one column, two rows), `large` (two columns, three rows), `wide` (the whole row, three rows; only a widget that names it) of a
four-column grid (two on a narrow screen): each widget in order takes the first place it fits, then widgets grow into
the empty cells beside them until none is left (`pack()` in `static/dashboard.js`), so any mix fills the screen.

| Widget | Addon | Data | Settings |
|---|---|---|---|
| `clock` Clock and weather | essentials | `weather` from the highest-ranked `weather` provider that answers (`core.briefing.weather`: Open-Meteo at the Home zone), or null; the time is the page's own clock | |
| `now` Today | essentials | the user's day (`docs/day.md`): `lede`, `total`, `items` (what asks now, `line.queue.first`; 3 / 5 / 8 by size), each with `actions` `[{action, label, args}]` (its server actions, at most 4: Done, Snooze, Approve / Deny…). A row is a button (touch or D-pad: arrows move, Enter / OK opens it) that shows its actions as pills; one posts `POST /api/now/act {id, action, args}` and the widget reads again. Under them `day` `{happening, anytime, ahead: [{when, titles}], tomorrow: {count, first} \| null}`, titles only (never a note): what is going on, then as many points ahead as fit, the rest as "+N later today", then tomorrow's first | |
| `live` Live | essentials | the user's live activities, `GET /api/live`'s JSON (docs/live.md): each with its icon, title, text, timer, its server actions (`POST /api/live/{id}/act`) and Stop (`DELETE`); read again on a live change (see "Events") | |
| `shopping` Shopping list | shopping | the active list: `list`, `to_buy`, `items` (6 / 12 / 30); live: the script follows `/api/shopping/events` | |
| `calendar` Calendar | calendar | `days`: today and tomorrow with their events (the user's Google Calendar); `weeks`: the 14 days from the start of this week (`clock.week_start`). With room (wide, large, or a box ≥ 480 px) a week grid with a 1W / 2W switch that shows one or two weeks on the spot (remembered per widget); narrower, today and tomorrow. A tap anywhere on it but the switch opens the full-screen calendar (two weeks at first, the same switch; keys 1 / 2); a tap anywhere on that but the switch, Escape, or 3 idle minutes close it. It is drawn ahead in idle time and kept in the page (hidden), so opening and closing is a class, not a redraw; a day's "fit" resets every day first and measures them all in one layout | `weeks` (1 or 2: what the grid starts on) |
| `reminders` Reminders | tasks | due today and overdue, high priority, today's timed reminders, and before noon today's briefing (`headline`, three `points`) | |
| `cameras` Camera | cameras | `camera`, `title`, `webrtc` (`/api/frigate/webrtc/<stream>`: the main stream at the large size, else its sub stream), at the large size the latest 3 events | `camera` (one of the Frigate cameras; matched by name, stream or title in any case; empty: the first) |
| `ha_climate` Climate | homeassistant | an AC / thermostat: modes, fan modes, current / target temperature, humidity; controls call `POST /api/ha/service` | `entity` (one of the `climate.*`; empty: the first) |
| `ha_room` Room | homeassistant | one room's controls in one card: `climate` (as Climate's data) and `controls`, the chosen lights, fans and switches (`{entity_id, name, on, available}`, a light's `brightness`, a fan's `speed` of `speeds`: its steps from `percentage_step`, 0 when it has no set speed). The AC: the room's reading, the target with − / +, the modes, the AC's fan; each control a row that a tap switches, a fan with speeds − / + beside it (`fan.set_percentage`; at 0 `fan.turn_off`). A press shows at once and wins over reads for 6 s (a failed call lets go at once); presses in a row (− / +) send one call, and an Off press cancels a temperature or speed still waiting to go. Focus stays on the control across redraws. `climate` `none`: no AC (a room of lights and fans). Rows drop the first word every name shares ("Bedroom") | `climate` (one `climate.*`; empty: the first; `none`: none), `entities` (several lights, fans, switches) |
| `ha_lights` Lights | homeassistant | lights on / off and brightness, a tap toggles | `entities` (several of the lights; empty: every light, up to 12) |
| `ha_entities` Home Assistant | homeassistant | the chosen entities' states; switches toggle | `entities` (several of the entities worth showing: sensors, switches, covers…) |
| `ha_batteries` Batteries | homeassistant | battery levels | `sensors` (several `battery` sensors; empty: the phone battery sensor of the Home Assistant settings) |
| `money` Money | money | this month so far: `spent`, `typical`, `on_track`, the forecast's `balance` / `low` | |

A setting that lists its **choices** (`@addon.widget(choices={setting: f(user)}, multiple=(…))`: `f` gives
`[{value, label}]` for the dashboard's owner, sync or async) is picked, never typed: a select on the editor (Automatic
= empty), a checklist when it takes several (stored separated by commas), and the values Dana's `get_dashboard`
lists. A list that cannot be read (Home Assistant down) falls back to a text box. A deployment's own ids are never in
the presets.

## Presets

| | Kitchen | Bedroom | Hall | Living room |
|---|---|---|---|---|
| Clock and weather | medium | medium | medium | medium |
| Today | medium | | medium | medium |
| Shopping list | large | | | |
| Calendar | medium | wide (one week) | medium | medium |
| Reminders | medium | | medium | |
| Camera | | large | medium | medium |
| Home Assistant | Lights (small) | Room (medium) | | Lights (medium) |
| Money | | | | medium |

The order is the table's (Bedroom: clock, camera, room, calendar: on a tablet the time, the camera and the room's AC,
lights and fans above, the week under them). A device starts from the preset of
its household role (`devices.role`: kitchen, bedroom, hall, living_room), else a tablet from Kitchen and a TV from
Living room. Saving a dashboard stores the chosen preset and, once edited, the whole widget list
(`dashboards.widgets`, JSON: `[{id, widget, size, settings}]`; null = the preset's own). Each placed widget has an
id (`<widget>-<n>`) kept across edits. A saved widget whose addon its owner no longer has stays listed (it shows
`not_connected`); only widgets of an enabled addon can be saved. At most 24 widgets; setting values up to 300
characters. Removing the device removes its dashboard.

## Who reads and edits a dashboard

- **The device itself** (a tablet or TV token, or the session cookie it got from it at `GET /login/device`) reads only
  its own dashboard; `device` may be left out. It cannot change it (403 `forbidden`).
- **A user who may manage the device** (`devices.may_manage`: its owner, or an admin with `manage_users`) reads
  and edits it from any other credential.
- Anyone else, and any id that is not a tablet or TV, gets 404 `not_found`, as for a missing id.
- The **data** is the device owner's (the user who paired it; a household tablet shows that user's tasks, list,
  Home Assistant…), read when the device itself or its owner asks. An admin managing someone else's device gets
  the layout with every widget's data withheld (`"error": "private"`).

## API

- `GET /dashboard[?device=<id>]` — the page (no-cache; its own CSS / JS and `dana.js` carry `?v=<web release>`, so a
  kiosk WebView picks up each release). Without `device` it shows the requesting tablet / TV's dashboard, else a
  list of the user's tablets and TVs. An id the caller may not read: 404.
- `GET /api/dashboard[?device=<id>]` — the layout and every widget's data:

  ```json
  {"device": {"id": "…", "name": "Bedroom tablet", "kind": "tablet", "role": "bedroom", "room": ""},
   "preset": "bedroom", "edited": false, "release": "…", "time": "2026-11-22T08:00:00+00:00",
   "widgets": [{"id": "clock-1", "widget": "clock", "size": "medium", "settings": {}, "addon": "essentials",
                "title": "Clock and weather", "script": "/addons/essentials/web/widgets.js?v=…", "refresh": 900,
                "data": {"weather": {"condition": "sunny", "temperature": 27, "unit": "°C"}}},
               {"id": "cameras-1", "widget": "cameras", "size": "large", "settings": {"camera": ""},
                "addon": "cameras", "…": "…", "data": null, "error": "not_connected"}]}
  ```

  `error` (with `data` null): `not_connected` (its addon is not the owner's), `unavailable` (no enabled addon
  declares it), `private` (see above), `failed` (it raised or took over 8 s). Without `device` from anything but a
  tablet / TV: 400 `device_required`.
- `GET /api/dashboard/widget?device=<id>&id=<widget id>` — `{id, data[, error]}` of one widget (its `refresh`
  timer); 403 `not_connected` for an addon the owner lacks, 404 for an id not on the dashboard.
- `GET /api/dashboard/catalog?device=<id>` — `{presets: [{key, title, widgets}], widgets: [{key, addon, title,
  description, icon, sizes, refresh, settings: [{name, label, help, placeholder, default, choices, multiple}]}], sizes,
  default_preset}`: what the editor offers (the owner's widgets; `choices` `[{value, label}]` read for the owner, at
  most 200, or null for a free-text setting or a list that could not be read).
- `PUT /api/dashboard?device=<id>` `{preset, widgets: [{id?, widget, size?, settings?}] | null}` — choose a preset
  (`widgets` null) or save the edited list; answers the layout (no data). 400 `invalid` names what is wrong.
- `GET /api/dashboard/events[?device=<id>]` — Server-Sent Events for the owner's screens (`core/dashboard_events.py`,
  in memory; a comment every 25 s keeps it open). Read like the data: the tablet / TV itself or its owner; anyone
  else who may manage it 403 `private`. Events:
  - `glance` `{kind, title, body, tag, url, …}`: a message Dana sent the owner (`core.notify.send`) of a kind they
    chose for room screens (Settings → Notifications, "On tablets and TVs"; reminders and Dana's notes by default;
    reminders that ring together are one glance, "2 reminders" with the titles in the body;
    never with a push's action token);
  - `live` `{count}`: their live activities changed, the Live widgets read again.

## Dana changes it

Two tools every user has (`addons/essentials/tools.py`): `get_dashboard(device)` lists a tablet's or TV's widgets
in order with their sizes and settings, the widgets that can go on it and each setting's choices (40 at most per
setting); `set_dashboard(widgets, device, preset)` saves the whole list (or a preset's own with an empty list),
checked like the editor's save, and registers an undo. `device` is the device's name or room, empty when the user
has one. So "put the front camera big on the TV and drop the money card" is a voice request on the TV itself.

## The page

`static/dashboard.js` loads each widget's script once, draws the widgets in order (a title line unless the
renderer is `bare`), reads each widget again every `refresh` seconds and the whole layout every 5 minutes and
when the page becomes visible (an edit made on the web reaches the wall). A widget renderer's `api` adds to a
page's: `size`, `settings`, `refresh()`, `night()`, `kiosk` (`window.DanaKiosk` or null) and `setValue(el, text)`
(the only motion: a changed value crossfades).

- **Zoom**: `?zoom=` (20-300); the kiosk loads `/dashboard?zoom=98`.
- **Night mode**: inside the kiosk app (`window.DanaKiosk`) the tablet's light sensor (`DanaKiosk.lux()`, polled
  every 10 s, dark below `?nightlux=5` lx, bright again at 3×, 2 readings in a row) decides, and night dims the real
  backlight (`DanaKiosk.setBacklight(?backlight=6)`; by day `setBacklight(-1)`, the system's adaptive brightness).
  Elsewhere, or without a reading, the 22-7 schedule decides and a black overlay dims (`?nightdim=0.55`).
  `?night=23-6` forces a schedule, `?night=off` turns it off. At night the clock drops its seconds, the layout
  drifts a few pixels (burn-in) and a tap restores full brightness for 2 minutes and does nothing else (the press is
  swallowed, so a half-asleep touch changes no setting).
- **Ask Dana** (`#ask-dana`, kiosk only) calls `DanaKiosk.openAssistant()`.
- **Glance**: a `glance` event shows as a card over the dashboard for 45 s (OK, or any key, closes it; at night it
  wakes the screen). `?glance=off` turns them off for that screen.
- **Screensaver**: `?screensaver=1` (the kiosk's or TV's idle mode): low power, the layout dimmed and drifting slowly
  (up to 18 px, once a minute) against burn-in, widgets read half as often. A tap or key leaves it
  (`DanaKiosk.exitScreensaver()` in the app, else the page without the parameter).
- **Look** (`docs/web-design.md`, "Dashboards"): the web tokens at room scale, dark only, packed tight (10 px between
  widgets and around them, 20 px corners, a title line of 17 px in sentence case on 14 px of padding). Rows 20 px
  (`.dw-item`, at least 56 px tall); values 56 px (`.dw-big`); the clock's time fills its widget's width where the
  browser has container queries (else up to 96 px, 168 px large); Climate and Room share every row's height out of
  what the widget is given (each row takes its share between a floor and a cap, presses at least 40 px; a short widget drops the AC's fan row
  first; the chosen mode in its hue: cool sky, heat ember, fan teal); every other press (an action pill, a Home Assistant
  tile) at least 64 px, the calendar's switch 40 px (52 px full-screen). Home Assistant's lights and entities are tiles with their domain's hue as a 3 px start bar, as on the TV
  (lights amber, switches and fans teal, covers sage, locks and alarms rose, media plum, the rest sky; full when on,
  half when off, the hue's tint filling a tile that is on). Today in the calendar is the accent; late in the warm
  role; a camera's badge says Live / Connecting / Frozen in words, with a still dot (no pulse).

## Cameras

The `cameras` widget plays a camera of the owner's Frigate through go2rtc WebRTC (`/api/frigate/webrtc/{camera}`)
**over TCP** (the page keeps only the answer's TCP ICE candidates, go2rtc's passive LAN address on port 8555;
`?camtcp=0` turns this off): a tablet's Wi-Fi loses packets that go2rtc does not resend, and a 1440p keyframe is
~420 packets, so over UDP nothing decoded. A watchdog reconnects a frozen stream with backoff. One finger drags,
two pinch, the wheel zooms at the cursor, a double tap resets; the pan always keeps the picture covering the frame.
At the large size a rail beside it (under it when that draws the picture bigger) shows the latest 3 events (refreshed with the widget); a tap plays the clip
full-screen.

**Per user** (`addons/cameras/`: `config` the setting, `client` the Frigate logic: events, previews / clips,
go2rtc WebRTC; handlers in `api.py`). Every `/api/frigate/*` endpoint (WebRTC signaling and the MJPEG stream
included) and `/api/camera/{entity}/proxy` work for the caller's own `cameras` addon: its `url` setting is their
Frigate; without it they answer 403 `{"error": "not_connected", "addon": "cameras"}` before anything else. The two
that go through Home Assistant (`/api/camera/{entity}/proxy`, the MJPEG `/api/frigate/{camera}`) need the caller's
`homeassistant` too (checked first). Events / clip caches are per connection (the clip LRU keeps 4 clips in all).
Upstream paths are fixed templates: camera names match `[A-Za-z0-9_-]{1,64}`, event ids `[A-Za-z0-9._-]{1,64}` and
not only dots, motion windows are integers ≤ 60 s, and the WebRTC stream name is sent as an encoded `src` query
parameter.

**Events**: non-audio Frigate object events, plus optional **plain motion** cards (off unless
`FRIGATE_MOTION_THRESHOLD` > 0, a server-wide env value). Motion is camera-wide: the server reads
`/api/review/activity/motion` (30 s buckets, % of frame moving, last 24 h), joins buckets above the threshold into
segments and drops any within 10 s of an object event; a motion card's GIF and clip cover the segment's first
minute (`/api/frigate/motion/{camera}/{start}/{end}/preview.gif|clip.mp4`). Each item of
`GET /api/frigate/events/{camera}` carries `type` (`object` / `motion`), `preview_url` and `clip_url`; object media
is `/api/frigate/event/{id}/preview.gif|clip.mp4`.

## The kiosk and the TV

- **Kiosk** (`io.github.ronganam.dana.kiosk`): pairs as a `tablet` (its role picks the preset), exchanges its
  device token (a Bearer header) for the session cookie at `GET /login/device`, and loads `/dashboard?zoom=98`: with that cookie the page
  shows the tablet's own dashboard, no `device` needed. It listens for "Hey Dana" and opens the native assistant
  sheet over the page (`/api/assistant/voice_stream`).
- **TV** ("Dana TV"): can load the same page (`/dashboard`, its own cookie) or read `GET /api/dashboard` with its
  Bearer device token. Its own home screen keeps using `GET /api/ha/states` + `POST /api/ha/service` for Home
  Assistant tiles and `/api/camera/{entity}/proxy` for snapshots; camera picture-in-picture plays go2rtc RTSP
  directly (`rtsp://<frigate host>:8554/<camera>`).
- **Home Assistant endpoints** (`/api/ha/state/{entity}`, `/api/ha/states`, `POST /api/ha/service`,
  `/api/camera/{entity}/proxy`, the MJPEG `/api/frigate/{camera}`) each go to the caller's own Home Assistant; without
  the addon: 403 `{"error": "not_connected", "addon": "homeassistant"}`.
