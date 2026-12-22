# Browser (phone)

The phone's screen for the official `browser` add-on: watch Dana browse, take over, answer what a task asks, and browse yourself. The contract is the server's `docs/browser.md` ("Dana's API", "Live view WebSocket", "Clients → Phone / Chat") and its wire fixture `server/tests/fixtures/browser_web.json`.

## Where it is

- **Library → Browser** (`LibraryItem.BROWSER`, route `"browser"`), shown when `/api/me`'s addons include `browser`. It takes over Library like Shopping and Money (`ui/shell/destinations/BrowserDestination.kt`, `wide = true`).
- **Opened from**: the live activity of a task (`open: "/browser"`, `LiveActivities.SCREENS`; its icon `globe` → `res/drawable/ic_live_globe.xml`, Lucide), a push of kind `browser` (`PhoneEvents`: a notification with the message's `title` / `text` that opens the screen; it also pings `LiveRefresh` so an open screen reads the lists again), and the chat: a running `browse` / `browser_continue` step shows **Watch** (`WATCH_ROUTES` in `ui/screens/chat/ToolCards.kt`, a tool name → route map; `ToolTurn(onWatch)`), in the thread and in the long-press assistant sheet (`FloatingAssistantOverlay(onWatch)` → `DanaVoiceInteractionSession.moveToApp("browser")`; the kiosk passes none). Every `"browser"` route counts up `ShellController.browserFocus`; the screen then opens the session whose task waits on the user, else one that runs (`BrowserOverview.active()`).

## Layout

- **List** (`ui/screens/browser/BrowserSide.kt`): `PageHeader` "Browser" (back to Library); **Open sessions** with "New session" (a sheet: each profile, or "Sandbox (nothing kept)"), each row the page's title, the profile and what it is doing ("Asks: …" / "Needs you: …" in warm on the warm surface), ⋯ Close session; **Recent tasks** (status lead: running accent, waiting warm, done sage, failed error, stopped mute; a tap opens its session while it is open); **Settings → Profiles and defaults**: the ask mode as radio rows, "Reach your home network" (LAN), "Dana browses in" (the first profile / a profile / a sandbox: `default_session`), the profiles (⋯ Rename / Delete, "Add profile" in the header).
- **Stage** (`BrowserStage.kt`): the toolbar (back to the list on the cover; the address, editable while you drive — a host gets `https://`, words become a search; the tabs as a count opening a menu; ⋯ Close session; then back, forward, reload, Fit to screen, the keyboard, and **Take over** / **Hand back**), the page's loading line, what the task waits on above the view (warm: "Dana asks first" with the step, its page, **Allow** / Deny; "Needs you" with **Continue**), the live view, and the task: under the view on a narrow stage (one line, opened for its details), beside it in a 340dp column from a 720dp stage. Details: the request, the result, "When Dana asks first" as a three-way M3 segmented button (Never / When it matters / Every step, with the mode's line under it), the steps (a glyph per kind, the time), Stop. "Ask Dana to…" starts a task in the open session.
- **Cover**: the list; an open session full screen, Back returns to the list. **Unfolded**: the list beside the stage, the first session that needs you (else runs, else the first) opened by itself.

## Live view

- `data/browser/BrowserLiveView.kt`: `GET /api/browser/sessions/{id}/view` as a WebSocket on `HttpClients.liveView` (the shared pool, Bearer token through `ApiClient.request`, pings every 20 s, no read timeout: a quiet page sends nothing). Binary → JPEG decoded with `BitmapFactory` on `Dispatchers.Default`, only the newest kept (frames that come while one decodes are dropped but the last). Text → `BrowserViewMessage` (`viewport`, `page`, `closed`, Dana's `session` / `task`), which `BrowserController` folds into the overview. A dropped socket comes back after 1 s doubling to 15 s; `closed`, 403 and 404 end it. It runs only while the screen is started (`pause` / `resume` from the lifecycle).
- `ui/screens/browser/BrowserLiveCanvas.kt`: the frame on a `Canvas`, fit to the width at zoom 1 (centred when narrower, at the top when shorter), pinch to zoom (1–5×) and two-finger pan; the mapping is `data/browser/BrowserGeometry.kt` (pure, view px ↔ CSS px with zoom and pan). The page size is the last `viewport` message, else the session's, else the frame's.
- **Input** (`data/browser/BrowserInput.kt`, the fixture's `input_messages`), only while the session's control is `user`: tap → mouse down + up (left, clicks 1) at the CSS point; drag → `wheel` (dragging up scrolls down, the drag in CSS px); long press → right click; the toolbar's back / forward / reload / tab / address → `back` / `forward` / `reload` / `tab` / `navigate`; Fit to screen → `resize` with the view in dp (one CSS px per dp, 320–1920 × 320–1600) and back to fit width. While Dana drives, a tap or long press shows "Dana is using the browser · Take over" for 4 s and a drag pans a zoomed view; nothing is sent.
- **Keyboard**: the keyboard button focuses an invisible `View` (`BrowserKeyboard`) whose `InputConnection` sends committed text as `text` (Hebrew, IME, paste; no suggestions, so the keyboard commits as you type; composing text goes when it is finished), and Backspace / Delete / Enter / Tab / Escape / arrows / Home / End / Page up/down as `key` down + up with the browser's `key` / `code` names (`BrowserInput.keyFor`; Enter's text "\r"); a hardware keyboard too, Ctrl / Meta + a letter as a key with modifiers (CDP bits).

## Code

| Part | File |
|---|---|
| Models | `data/browser/BrowserModels.kt` (`AskMode`, `BrowserSession`, `BrowserTask`, `BrowserPending`, `BrowserOverview`, `BrowserViewMessage`) |
| REST | `data/browser/BrowserApi.kt` (`api.browser`: every route of "Dana's API"; wire classes private, `toModel()`; failures throw `ApiException` with the server's `error` code) |
| Controller | `ui/viewmodels/BrowserController.kt` (`viewModel.browserController`; mutations through `ControllerContext.action`) |
| Screen | `ui/shell/destinations/BrowserDestination.kt`, `ui/screens/browser/` |

## Tests

- `app/src/test/.../browser/BrowserContractTest.kt`: every object of `browser_web.json` decoded and mapped (overview, view messages, Dana's `session` / `task` messages), and the input messages written exactly as the fixture's.
- `BrowserGeometryTest.kt`: fit width, zoom about a point, pan limits, drag → wheel, Fit to screen size, the key mapping, modifiers, addresses, resize limits.
- `push/LiveActivitiesTest.kt`: `globe` is a live icon, `/browser` opens the screen.

Checked on an emulator against a mock of the API and the WebSocket (frames streamed, input logged): the list, a session with a step that asks, Take over, a tap landing on the expected CSS point, drag → wheel, long press → right click, typed text and Enter, the task panel, Allow, Fit to screen, Needs you, and the unfolded layout.
