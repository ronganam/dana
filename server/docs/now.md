# Now, Notifications screen, self-check, search

Server side of the **Now** screen (one queue of things that need a decision: the phone app's, and the web app's, which opens on it: `docs/web-design.md`, "Now"), the **Notifications** screen, the self-check and search. Code: `core/now.py` (composition + actions), `core/now_api.py` (routes), `addons/phone/notifications/overview.py`, `core/checks.py`, `core/search.py`. Notifications are the caller's own (the `phone` addon, docs/notifications.md): Now's needs-you cards, `notifications` counts and the notification suggestions in `quiet` are theirs, empty / zero without the addon; acting on another user's notification answers 404, on one without the addon 403 `not_connected`; search returns only their notifications. Every part of the screen is the caller's own and comes only from the addons they have connected (a composer, `core/composers.py`): suggestions and notifications need `phone`, reminders and the weekly review `tasks`, the day strip's events `calendar`, weather a Home zone (Open-Meteo: `docs/signals.md`), the "At home" slot / choice a Home zone (`docs/zones.md`), the "On waking" slot / choice the wake flow (a phone channel and a wake source: `docs/people.md`); a missing addon adds nothing, and acting on a card whose addon the caller lacks answers 403 `not_connected` (a suggestion or `quiet:all` → `phone`, a reminder or review → `tasks`). Hidden cards, undo entries and the lede's briefing are per user. Tests: `test_now.py`, `test_composers_users.py`. Undo: `core/undo.py` (route `POST /api/undo/{id}` in `core/actions_api.py`). An action that needs an addon the caller has not connected (accepting a calendar suggestion without `calendar`, or undoing it after `calendar` was disconnected) answers 403 `{"error": "not_connected", "addon": "calendar"}` (docs/access.md, "Enforcement").

Chat and voice answer "what's going on?" from the same source: the essentials tool `whats_up` (`addons/essentials/tools.py`) answers with `now.overview(user)` (core/now.py): `now.build(user)` (the items in their order, approvals apart, the day's non-empty slots, the lede), today's briefing (`briefing.get_today`), the running live activities (`live.active`) and the active jobs (provider `jobs_summary`), in a few fields each; its result is read as text others wrote (notification cards can be on it). Essentials' `guides` part tells the model to call it once for such questions. Test: `addons/essentials/tests/test_whats_up.py`.

**Connected apps** (`connector.md`): every connected app has core's `get_today_overview` (`now.overview_for(user, addons)`: the date and time, the Now cards, the rest of today and what is live from the app's own add-ons only, the weather when the add-on providing it is one of them; framed as others' text), shaped as `whats_up`'s `now.overview(user)`, which Dana's own agent keeps reading whole. Global search (`search`) for an app reaches only its add-ons' search hooks. An approval or pick asked in a connected app's session (`connector-<id>`) leaves `items` once it is older than `CONNECTOR_HOLD_MINUTES`. The essentials add-on marks two reads for other assistants, `get_weather` and `get_current_time`; `where_was_i` (`signals.md`) is not offered to connected apps: a history of where the user was needs an opt-in of its own.

The web's day also shows the user's live activities in its Now block (from `GET /api/live`, not from this payload: `docs/live.md`, "Clients").

All endpoints need the API token like every other `/api/*` route. Clients must ignore fields they don't know; optional fields may be missing.

## `GET /api/now`

Plain DB reads plus cached values; no model call. Calendar events are the caller's (their `calendar` addon's selected calendars; none without it, `day.calendar` false) and come from a per-connection cache (`addons/calendar/today.py`) refreshed in the background every 5 min (the very first request waits at most `NOW_CALENDAR_WAIT_SECONDS`, 1.5 s, then answers without events); weather from a 30-min cache (`briefing.weather`: Open-Meteo at the Home zone, else Home Assistant's weather entity; `docs/signals.md`), never awaited. The calendar, the Home section (`now_home`, bounded by its provider) and the hidden cards are read side by side; requests for the same user arriving while a build runs share that build (each gets its own copy; a caller that goes away does not cancel it for the others). Most of a warm build is the addons' cards (money's savings overview: ~0.6 s on a real book).

```json
{
  "now": "2026-11-14T18:40:00+02:00",
  "lede": "Noa at 19:30, rain after nine.",
  "briefing": {"edition": "morning", "date": "2026-11-14", "for_date": "2026-11-14", "headline": "A busy day"},
  "items": [Item],
  "held": [Item],
  "setup": [Item],
  "quiet": [QuietEntry],
  "quiet_total": 7,
  "notifications": {"total": 17, "noise": 11, "needs_you": 1},
  "day": {"slots": [Slot], "today": [DayItem], "calendar": true},
  "line": DayLine,
  "home": {"pinned": [Tile], "custom": false, "reachable": true}
}
```

- `line`: the user's day as one line, which every current client draws (**`docs/day.md`**: the contract, the queue's rules, what each surface shows); `items`, `held` and `quiet` hold the cards it names by id. `day`, `setup` and the older keys stay for clients that do not know it.
- `lede`: one line that never contradicts the queue under it. Today's briefing headline (with a final period) while it is fresh — made today, less than `LEDE_BRIEFING_HOURS` (3) ago — and `items` isn't empty; otherwise, from data at hand (no model): "<next event today> at HH:MM", else `null` — never a bare count, the queue header already has it. ", rain likely (60%)" is appended when the cached weather says so (on its own: "Rain likely (60%).").
- `briefing` (`now.briefing_row`): the briefing row the web draws under the header, which opens the full-screen briefing (`docs/web-design.md`, "Moments"). Today's evening edition once it is made (`for_date` tomorrow), else the morning's until `BRIEFING_ROW_UNTIL_HOUR` (14:00), with `headline` null while it is not made yet (the row offers to make it); `null` after that or for a user who gets no briefing (`briefing.available`). The web leaves the `lede` out when it only repeats this headline.
- `quiet`: pending suggestions that never pop up: every suggestion that came from a notification, call suggestions with `confidence` < `NOW_QUIET_CONFIDENCE` (0.7), and call suggestions beyond the queue's cap. At most 20; `quiet_total` is the full count.
- `notifications`: same numbers as `GET /api/notifications/overview` `counts` (`total` = active, not snoozed; `noise` = `dismiss` bucket + anything from a quiet app; `needs_you`; `people` = conversations waiting for the user's answer from the last 24 h: the Messages place's badge).
- `day.calendar`: false when the calendar couldn't be read (events are then missing from the slots).
- `setup`: Dana's own failing self-checks (`kind` "check", `source` "Dana check": no wake signal yet, no briefing today, no phone registered for push…), every one not hidden, in the same Item shape and with the same actions as before; they are **not** in `items` (the queue is what needs the user: approvals, notifications, loops, suggestions, late reminders, money, reconnects, the review). Clients show them after the queue as one row ("Dana needs setup · 3") that opens the list. Connections to reconnect (`kind` "reconnect") stay in `items`. Before this change the checks were the last cards of `items` (at most 3).
- `held`: the user's held calls, a connected app's calls waiting for their OK (docs/connector.md, "Held calls"), oldest first, as approval items (below, "Held calls"). Their own key, not in `items`: older clients answer every approval in `items` by its session (`/api/now/act`), and these have none; a client that does not know `held` simply does not show them. Clients show them first among what needs the user.
- `home` (only for a user with the `homeassistant` add-on): their pinned home controls, as `GET /api/ha/pinned` gives them (docs/access.md, "Pinned home controls"); Now waits at most 1.5 s for Home Assistant, then shows the last states read (`reachable` false). No `home` key without the add-on.

### Item

```json
{
  "id": "sug:12",
  "kind": "suggestion",
  "source": "Call · אמא · 20 min ago",
  "title": "להזמין טכנאי למזגן",
  "why": "Due Mon · AC in the living room",
  "primary": Action,
  "secondary": [Action],
  "schedulable": true,
  "ref": {"type": "call", "id": "…"},
  "notification": {…},
  "blocks": [Block]
}
```

- `why` is **optional**: present only when there is something specific to say (see each kind); clients show nothing when it's missing.
- `id` is stable and prefixed by kind: `approval:<session_id>`, `notif:<notification id>`, `sug:<suggestion id>`, `task:<task id>`, `taskdone:<task id>` (Dana thinks the reminder is done and asks), `taskauto:<task id>` (Dana marked it done), `check:<key>`, `review:<review id>`, `budget:<YYYY-MM>`, `money:<transaction id>`, `money_save:<saving key>`, `money_target:<saving key>:<YYYY-MM>`, `loops:open` (the Open loops section), `loop:<loop id>` (acting on one loop). Send it back as is to `/api/now/act`.
- `kind`: `approval` | `notification` | `suggestion` | `loops` | `reminder` | `money` | `check` | `reconnect` | `review` | `budget` | `note` (something Dana told that asks for the user and has no card of its own, `docs/shade.md`: `done` "Got it"; its client action `go {path}` opens a path inside Dana, and the client then sends `done`).
- `schedulable`: the card may be dropped on a day slot (`action: "schedule"`).
- `ref.type`: `thread` (approval → open the conversation), `call`, `notification`, `task`, `check`, `review` — what to open or pass as on-screen context (`POST /api/chat/context` accepts `call`, `notification`, `task`, `review`, `suggestion`, `person`).
- `notification` (notification items only): `{id, key, package, app, can_reply, on_phone, actions: [{title, reply}], suggest, draft}` — `key` is the Android shade key, so the phone can reply / open / press a button through its own notification listener. `can_reply` = still in the shade and has a reply button. `suggest` / `draft`: a reply Dana can suggest, and the one there is (`docs/notifications.md`, "Suggested replies").

### Notification cards: title, source, why

`addons/phone/notifications/format.py::notification_parts` (also used for search results and for the source of notification suggestions):

- **Chats** (the notification has a sender or a conversation — WhatsApp, Slack, SMS): `title` = the newest message (a "Name: " prefix in groups is dropped), `source` = "App · Sender · age", or "App · Sender in Group · age" for groups.
- **Everything else** (mail, GitHub, banks, …): `title` = the first meaningful line of the text (for Gmail, the subject) and the notification's title goes to `source` as the sender ("Gmail · Bright Data · 3 min ago"), unless it reads as the message itself (ends in punctuation, ≥ 5 words, or ≥ 3 words and longer than the text's first line: "Your package has arrived" over "Tap to track") — then it is the `title`. The sender is left out when it's the app's name, a count ("3 new messages") or already in the title. The rest of the text is the `text` block, labelled with the sender.
- **`why`** (from the stored triage answers and the rule; `notification_why`), first that applies: "<sender> says it's urgent" (a person says so), "<sender> is waiting for an answer" (a person asks the user for something; not their own message, not one meant for someone else), "You asked to be interrupted for <app or sender>" (rule `alert`), "You marked <app or sender> as important" (rule `important`), "Security alert", "A payment to handle" / "About your money", "A delivery needs you"; " · time-sensitive" is appended (or "Time-sensitive" alone) when it can't wait until tomorrow. Nothing specific (e.g. not triaged yet) → no `why`.

**Action**: `{"action": "accept", "label": "Remind me tomorrow 09:00", "args": {…}, "client": true}`. `args` is optional (send it as `args` to `/api/now/act`, merged with what blocks contribute). `client: true` means the client handles it itself and never posts it: `open` (expand the card's blocks, or open `ref`; for approvals open the thread) and `reply` (notification: reply through the phone's listener; the web shows it disabled).

Order of `items` (each group capped): approval (1, sessions waiting ≤ 48 h, thread `main` first) → needs-you notifications (newest, the same wording from the same app only once, `NOW_MAX_NOTIFICATIONS` 8; a missed call whose caller cannot be read has a card of its own) → the Open loops section (1, while a loop is open) → call suggestions (newest, `NOW_MAX_SUGGESTIONS` 4) → due reminders (most recent firing first, `NOW_MAX_REMINDERS` 8) → reminders Dana noticed are done (`taskdone:` proposals, then `taskauto:` for 24 h after Dana completed one; `NOW_MAX_DONE_CARDS` 3) → unusual charges of the last 3 days (`money`, 6; `insights.unusual`, docs/money.md) → ways to save (`money_save`, 2: due within 14 days, or a bill increase found in the last 7 days; open or doing) and targets (`money_target`, 2: at 80 % of this month's target, last month's result in a month's first 3 days) (docs/money.md, "Savings") → connections to reconnect (`reconnect`, 3) → weekly review (1). Failing checks are not in `items` but in `setup` (every one; not those of an addon that has a Reconnect card). Cards hidden with `snooze` / `schedule` / `ignore` / `dismiss` don't appear until their time.

### Blocks (rendered generically, in order)

| type | fields | notes |
|---|---|---|
| `lines` | `label`, `lines: [{text, who?, hit?}]` | Transcript excerpt (≤ 7 sentences) around the quoted one; `hit: true` on the line(s) the item came from. Transcripts have no speaker labels today, so `who` is usually absent. |
| `chat` | `label`, `messages: [{mine, text, who?}]` | Last ≤ 5 messages of the conversation (this and earlier notifications of the same chat in the last 12 h); on a `notification` card only the ones before the message its title says ("Earlier"). `mine` is always false today (the user's own messages aren't captured); `who` for "Name: text" lines in groups. |
| `facts` | `label`, `items: [string]` | |
| `text` | `label`, `text` | |
| `week` | `label`, `cells: [{label, value, ok}]` | 7 cells, oldest first. `ok: null` = today, not known yet. |
| `choices` | `label`, `key`, `options: [{label, value, selected, action_label?, message?}]` | Picking one changes the primary: send the chosen `value` as `args[key]` with the primary action; show `action_label` on the primary button (and `message` is what the confirmation will say). |
| `checks` | `label`, `key`, `options: [{label, value, checked}]` | Send the checked `value`s as `args[key]` (a list) with the primary action. An option may carry `detail` (the message it is about) and `draft` (a `draft` block, below), drawn under it. |
| `draft` | `loop_id`, `to`, `app`, `made_at`, `options: [{label, text}]` (one or two), `missing: [string]`, `note` | A prepared answer: "The draft block", below. |

**The draft block.** An answer the user can change and send with one tap, inside a loop's option on the Open loops card, as the `draft` of a loop in `GET /api/loops` and of a notification (there with `notification_id` in place of `loop_id` when only the notification's own Reply button can send it: `docs/notifications.md`, "Suggested replies"):

```json
{"type": "draft", "loop_id": "…", "to": "Noa", "app": "WhatsApp", "made_at": "2026-12-22T18:05:00+02:00",
 "options": [{"label": "Yes", "text": "…"}, {"label": "No", "text": "…"}], "missing": ["the address"],
 "note": "Google Calendar: Dentist with Tom, 09:00"}
```

Drawn as: the message it answers, "To Noa on WhatsApp", a text field holding the first option (editable, `dir="auto"`), a small switch between the options when there are two, the `note` (what the answer rests on and where it was found, one line each, for the user alone; never sent, "" for none), "You need to add: the address" when something is missing, **Send**, "Write another", and with something missing "Ask Dana to find it": a chat about the question (`POST /api/chat/context {kind: "loop", id}`). What the user typed stays while the screen refreshes, also when a newer block (`made_at`) comes. Send posts `send_draft` with the text of the field and the block's `made_at`; there is no Undo. The web draws it in `static/app-draft.js` (`tests/test_web_draft.mjs`). Where answers come from: `docs/notifications.md`, "Prepared answers".

### Kinds: what they carry and accept

| kind | primary | secondary | blocks |
|---|---|---|---|
| `approval` | `open` (client) "Review" / "Pick" | `approve` / `deny` with `args.call_id` (the waiting call; not on a pick), labelled with the card's `yes` / `no` words ("Send" / "Don't send", "Delete" / "Keep it"; "Approve" / "Deny" for a tool without its own) | `title` is the approval card's title, naming what it acts on ("Send a WhatsApp message to ⁨גל⁩", "Delete the reminder ‘⁨…⁩’", "Invite ⁨noa@…⁩ to ‘⁨Dinner⁩’"; names isolated with FSI…PDI); `card` = the whole card (`title`, `question`, `body`, `facts`, `yes`, `no`: docs/agent-actions.md, "The approval card"; not on a pick); `text` block = the content (label "Message" / "Caption" / "New text" / "Description"), `facts` "Details" = other "Label: value" lines; or `facts` Options for a pick. Same wording as the thread's and the Telegram Approve message (`core/approval_text.py`); an unknown tool gets its name as the title and its arguments as "Label: value". `asked` = the user's own request that led to it (raw text, when known), for clients that show it apart — never as the subtitle; there is no `why` (before this change `why` was "You asked: “…”"). |
| `notification` | `reply` (client) when `can_reply`, else `open` (client) | `snooze {minutes: 60}` "In 1 h", `dismiss` | `chat` for a chat with earlier messages, else `text` |
| `suggestion` task | `accept` "Remind me …" with `args.triggers` = proposed | `dismiss` | `lines` (or `text` summary / quote), `choices` key `triggers`: proposed (selected), Tomorrow 09:00, When I get home, When I wake (no proposed trigger → "No reminder" first) |
| `suggestion` event | `accept` "Add to calendar · Tue 19:00" | `dismiss` | `lines` / `text` |
| `suggestion` alert (security) | `dismiss` "Got it" | — | as above |
| `reminder` | `done` | `snooze {minutes: 60}` "1 h", `snooze {until}` "Tonight" (before 19:00), `snooze {slot: "home"}`, `snooze {until: tomorrow 08:00}`, `dismiss` | `facts` History (created when / from what, moved N times, due, reminded when), `text` Note |
| `money` (an unusual charge, `ref {type: "transaction", id}`) | `open` (client) "Ask Dana" (chat context kind `transaction`) | `dismiss` (sticks; `snooze` / `schedule` also accepted), with Undo; another user's charge 404, without `money` 403 `not_connected` | `facts` (amount, merchant, when, account, why it stands out) |
| `money` (a way to save or a target, `ref {type: "saving", id: <saving key>}`; "Ask Dana" opens the `saving` context chat) | `open` (client) "Ask Dana" | `dismiss`, with Undo (hides the card only: the saving's status is not changed); another user's key 404, without `money` 403 `not_connected` | `facts` Saving (the saving or the money at stake, the first step) / Target (the target, spent so far, or what was saved against the usual pace) |
| `check` | the check's fix (below, "Fixes") or else `open` (client) "Details" | `open` (client) "Details" when the primary is a fix, `ignore {days: 7}` | `week` (wake), `facts`, `text` (what it is / how to fix) |
| `reconnect` (a connection whose credentials stopped working, `id` `check:reconnect:<addon>[:<part>]`, `source` "Reconnect · <addon>[ · <source>]", `ref {type: "check", id: <key>}`) | its fix: the addon's connect flow (`connect` client, `args.addon`) or the screen its addon names (`screen` client) | `ignore {days: 1}` "Not today" (any `ignore` / `snooze` is cut to a day) | — (`why` says what was refused) |
| `budget` (admins, from 80 % of the monthly budget until it is spent; docs/usage.md, `ref {type: "usage", id: <YYYY-MM>}`) | `open` (client) "Details" | `dismiss` "Dismiss for this month" (hidden until the next month, with Undo; a past month 409, without `manage_server` 400) | `facts` This month (spent, budget, forecast) |
| `loops` (the Open loops section, id `loops:open`, `ref {type: "loops", id: "open"}`, from the phone add-on's `@addon.now_cards`: docs/notifications.md, "Open loops"; extra key `counts` = `GET /api/loops`'s counts) | `done` "Mark done" (the checked loops: `args.me` / `args.them`) | `snooze` "Tomorrow" (hides the section until tomorrow 08:00, or a time / `slot`), `open` (client) "All loops" (the Loops page) | `checks` "Waiting on you" (key `me`) and/or "Waiting on them" (key `them`): up to 5 open loops each, label = what is owed · who · count of missed calls · due · age · "<why> — done?", a proposal comes `checked`. `title`: "2 waiting on you", "Waiting on you: Gal" (else "Waiting on Noa"), `why`: "2 waiting on you · 1 answer ready · 1 waiting on others · 1 may be done". An option with a prepared answer has `detail` and `draft`; such a card asks (`can_wait` is not set). Payload: `tests/fixtures/loops_web.json` `now_card` |
| `review` | `apply` (with the `checks` block, key `items`) or `open` (client) when nothing is proposed | `skip` | `facts` This week, `facts` Money (with `money`, when there is something to say), `checks` Proposed (actions other than keep) |
| `reminder` asking (id `taskdone:<task id>`, title "Done? <task title>", `why` "Looks done: <why> · <source>", `ref {type: "task", id}`, not schedulable; docs/tasks-and-triggers.md, "Noticing it is done") | `done` "Done" | `dismiss` "Not yet" | — |
| `reminder` Dana completed (id `taskauto:<task id>`, title "Done: <task title>", `why` "<why> · <source> · Dana marked it done", `ref {type: "task", id}`, not schedulable; for 24 h) | `undo` "Not done" | `dismiss` "OK" | — |

A **due reminder** is an open task whose reminder fired (the caller's `last_trigger_v2_*` mark in `task_trigger_marks`, written by `addons/tasks/triggers.py` for time / place / car / wake triggers) within `NOW_REMINDER_MAX_HOURS` (48) and that nobody touched since (completed, snoozed, edited — `updated_at` later than the firing + 5 min — or dismissed in Now), plus open tasks whose time trigger has passed but hasn't fired yet. Older firings are left to the Reminders screen.

### QuietEntry

`{id: "sug:57", kind: "suggestion", title, source: "Slack · 2 h ago", primary: {action: "accept", label: "Add"}, secondary: [{action: "dismiss", label: "Dismiss"}], ref}` — act on it with its `id` like any card. "Dismiss all": `POST /api/now/act {id: "quiet:all", action: "dismiss"}`.

### Day slots

`day.slots`: every remaining full hour of today, from the next one through the 23:00 slot (`DAY_LAST_HOUR`), then `home` ("At home", only when the caller has a Home zone) and `wake` ("On waking", only with the wake flow: `docs/people.md`, Wake detection). Late at night: from 23:00 there are no hour slots (only `home` and `wake`); between midnight and 06:00 (`DAY_FIRST_HOUR`) the hour slots start at 06:00 instead of offering the sleeping hours:

```json
{"key": "19", "label": "19:00", "items": [{"title": "Meeting with Noa", "kind": "event", "time": "19:30", "event_id": "…"},
                                            {"title": "…", "kind": "reminder", "task_id": "…", "time": "19:45"}]}
{"key": "home", "label": "At home", "items": [{"title": "Take out the trash", "kind": "reminder", "task_id": "…"}]}
```

`day.today`: what is on today without a time — all-day events from the selected calendars (`{title, kind: "event", all_day: true, event_id}`), then open reminders due today with no time trigger (`{title, kind: "reminder", task_id}`, by title; an add-on's `DayItem(slot="today")`). Clients list them as "Today" (no time) in Next, so a reminder due today is never filed under "No moment" (its `moment` on `GET /api/tasks` is `today`: docs/tasks-and-triggers.md, "Moment groups"). One with a wake or place trigger stays in its slot instead.

Hour slots: timed events from the selected calendars (all-day ones left out) and open reminders with a time trigger in that hour; anything between now and the first slot (the rest of this hour, or the night before 06:00) is listed in the first slot with its own `time`. `home`: open reminders triggered by arriving at the home zone. `wake`: open reminders with a wake trigger.

### Held calls

An item of `held` (`now.held_items`; fixture `tests/fixtures/now_web.json`):

```json
{"id": "held:<id>", "kind": "approval", "source": "Claude · 2 min ago",
 "title": "⁨Claude⁩ asks to delete the reminder ‘⁨…⁩’", "card": {… "question": "Let ⁨Claude⁩ delete the reminder ‘⁨…⁩’?", "yes": "Delete", "no": "Keep it", "action": "…", "asker": "Claude"},
 "secondary": [{"action": "approve", "label": "Delete"}, {"action": "deny", "label": "Keep it"}], "schedulable": false,
 "ref": {"type": "held", "id": "<id>"}, "app": {"id", "name"}, "answer": "/api/connector/held/<id>", "expires_at", "blocks": […]}
```

The card is the chat approval's (docs/agent-actions.md, "The approval card"), saying which app asks; `blocks` are drawn from it as for a chat approval. Approve / Deny: `POST <answer> {action: "approve" | "deny", read?}` → `{held}` (its `status`: `approved`, `failed`, `denied`); 409 when it was answered elsewhere or expired, 404 when it is not the caller's. An approve carries `read: true`, sent only by the card's yes once its whole text showed; without it 409 `read_first` and it still waits (docs/connector.md, "Approve only on the card"). An approval of a prompt asked for a connected app takes the same flag on `/api/now/act` (`args.read`, or `read` beside `args`): without it 409 `{ok: false, error: <sentence>, code: "read_first"}`. `/api/now/act` does not take `held:` ids (400). No `primary`, no snooze or hiding: a held call waits at most `CONNECTOR_HOLD_MINUTES`, then expires (the user is told). It leaves `held` once answered anywhere.

## `POST /api/now/act`

Request `{id, action, args?}` → `200 {ok: true, message, undo_id?, …}`. `message` is the short confirmation to show ("Reminder set · tomorrow 09:00"). Undo with `POST /api/undo/{undo_id}` (15 min, lost on a server restart; `404` when expired / already used, `409` with `error` when the undo is refused — changed since, or the user can no longer change it (`core.undoable.UndoConflict`); `500` with `error` for any other failure).

Errors: `{ok: false, error}` with `400` (bad action / args, a past hour, client-only action posted), `404` (the card's object is gone), `409` (already accepted / done / applied), `500`. A refusal may carry a `code` and more keys (`send_draft` below).

Extra result fields: `device_keys` (notification dismiss: `["key"]` to cancel in the shade; notification snooze: `[{key, until_ms}]` to snooze there — same as the older endpoints), `task_id` (a reminder was created), `until` (check ignore), `applied` / `failed` (review), `count` (quiet dismiss-all).

Time args, wherever `snooze` / `schedule` take them: `{minutes}`, `{until: ISO}` (no zone = local), `{slot: "<hour>"}` (today at that hour; must be later than now), `{slot: "home"}`, `{slot: "wake"}`; reminders also take `{trigger: {…}}` (a full trigger object as in `tasks.triggers`; `"home"` as a location is mapped to the user's Home zone, `docs/zones.md`).

| id | action | args | does | undo |
|---|---|---|---|---|
| `sug:` | `accept` | `triggers`, `title`, `due_date`, `priority`, `group`, `description`, `start`, `end`, `location` (overrides), or `slot` | Same path as `POST /api/suggestions/{id}/accept`: creates the task (linked to its call / notification) or the calendar event; an alert is dismissed | ✓ deletes the task / the event (through the calendar's own undo when it registered one, else `delete_event`) and puts the suggestion back to pending; refused when the task was completed meanwhile |
| `sug:` | `dismiss` | | `dismiss_suggestion` | ✓ |
| `sug:` | `schedule` | `slot` | Task suggestions only: accept with that slot's trigger | ✓ |
| `sug:` | `snooze` | time | Hides the card until then (suggestions have no snooze of their own) | ✓ |
| `quiet:all` | `dismiss` | | Dismisses every quiet suggestion | ✓ all |
| `notif:` | `dismiss` | | `set_status(dismissed)`; returns `device_keys` | ✓ in Dana only (the phone already cancelled it in its shade) |
| `notif:` | `snooze` | `minutes` / `until` / hour `slot` | Native notification snooze; returns `device_keys [{key, until_ms}]` | ✓ in Dana only |
| `notif:` | `schedule` | hour `slot` | Snooze until that hour | ✓ |
| `notif:` | `schedule` | `slot: home \| wake` | Creates a reminder "Reply to <sender>" (or the notification title) with that trigger, linked to the notification (`task_links` ref `notification`), and archives the notification in Dana (not cancelled in the shade) | ✓ deletes the reminder, restores the notification |
| `notif:` | `open`, `reply` | | `400`: the phone does these | — |
| `task:` | `done` | | Completed + `reminder_clear` push | ✓ reopens (refused if it changed since) |
| `task:` | `snooze` | time, `slot`, or `trigger` | Same update as `POST /api/tasks/{id}/snooze` (triggers replaced, `snooze_count` + 1) + `reminder_clear` push | ✓ restores triggers, count, `updated_at` (the card comes back) |
| `task:` | `schedule` | `slot` | As snooze, message "Moved to …" | ✓ |
| `task:` | `dismiss` | | Out of Now until its next firing; the reminder stays open | ✓ |
| `taskdone:` | `done` | | Completed as the user's own Done (no `done_by`) + `reminder_clear` push; an already completed one 409 | ✓ reopens, the card asks again |
| `taskdone:` | `dismiss` | | "Not yet": the reminder and its triggers stay, the card goes, and what proposed it never proposes it again (`task_evidence.state` `not_yet`); nothing asking 404 | ✓ the card asks again |
| `taskauto:` | `undo` | | "Not done": the reminder is open again exactly as it was (status, triggers, snooze count, last change; `done_by` / `done_why` cleared), and what closed it is not used for it again (`undone`); changed since 409; not completed by Dana 404 | — (it is the undo) |
| `taskauto:` | `dismiss` | | "OK": hides the card | ✓ |
| `loops:open` | `done` | `me`, `them` (loop ids) | Marks the checked loops done (`closed_by: you`); `count` in the result; 400 when none is checked | ✓ reopens them |
| `loops:open` | `snooze` / `schedule` / `dismiss` | time / `slot` (default tomorrow 08:00) | Hides the section until then | ✓ |
| `loops:open`, `loop:` | `send_draft` | `loop_id` (on `loop:<id>` the id itself), `text` (1 to 4,000 characters), `made_at` (of the block on screen; required: without it, or with another answer's, nothing is sent) | Sends `text` to the loop's own chat and closes the loop; `loop` in the result; any `to` or `chat_id` is ignored. 409 `{ok: false, error, code: "answered"}`: the user already answered there (the loop is closed); 409 `code: "moved_on"` with `block`: they wrote more, or `made_at` is not of the answer that is there: show `error` and the new block, read the card again for their message; 409 without a code: it is being sent or may have been, or there is nothing to send; 503 `code: "maybe_sent"`: nobody knows whether it left, show `error` ("It may have been sent. Look in the chat first."; say the same when Dana's own answer never came); 503 without a code: it was not sent, the block stays; another user's loop 404 | no |
| `loops:open`, `loop:` | `redraft` | `loop_id` | Writes another answer: `{ok, message, block}`; 409 `answered` as above; 503 when none came out (the last one stays) | no |
| `loop:` | `done` / `dismiss` / `snooze` / `restore` / `reopen` / `keep` | time for `snooze` | Same as `POST /api/loops/{id}/act`; `loop` in the result; another user's loop 404 | ✓ |
| `money_save:` / `money_target:` | `dismiss` / `snooze` / `schedule` | time / `slot` | Hides the card (a target card for its month); the saving item stays as it was | ✓ |
| `check:` | `ignore` / `dismiss` | `days` (7; 0 = stop ignoring; a reconnect at most 1) | Hides the card for that long (`ignored_until` in `/api/checks`) | ✓ |
| `check:` | `fix` | `fix`: the action of the check's server fix | Runs it for the caller (`POST /api/checks/{key}/fix`); a check that is fine or offers no such fix 409 | as the fix |
| `check:` | `snooze` / `schedule` | time / `slot` (`wake` → tomorrow 06:00, `home` → 4 h) | Hides the card | ✓ |
| `review:` | `apply` | `items`: checked refs (omitted = the stored proposals) | `weekly_review.apply` with the unchecked ones disabled | **✗ not undoable** (many changes at once: deletes, completions, new tasks) |
| `review:` | `skip` / `dismiss` | | `weekly_review.dismiss` | ✓ back to pending |
| `review:` | `snooze` / `schedule` | time / `slot` | Hides the card | ✓ |
| `approval:` | `approve` / `deny` | `call_id` (the card's; `""` = whatever waits), `device`? | Resumes the session's waiting call (`core/followup.py` `answer`, as the follow-up push's Approve / Deny): `{run_id}` in the result, the outcome reaches the user like any answer (docs/live.md, "Follow-up push"); another call waits / nothing waits 409, the session still working 409; a pick 400 (choose in the thread) | — (it ran) |

## Hidden

A card hidden by `snooze` / `schedule` / `dismiss` / `ignore` keeps what it was: the server remembers the cards it last showed each user (in memory, `core/now_hidden.py` `remember`) and copies the card's `kind`, `title` and `source` into its row. The web Now lists them at the end ("Hidden"), each with **Bring back**; a row hidden before Dana kept them shows "A card you hid". Cards are back by themselves at their time (`until`; hidden for good: `null`).

**Fewer like this** (a card's menu, every kind but `approval`): Now shows one card of that kind at a time (the first in queue order) until it is turned off. It is a row `fewer:<kind>` (reason `fewer`, for good), listed under the hidden cards with **Show all**. Both come with Undo.

- `GET /api/now/hidden` → `{items: [{id, kind, title, source, reason, until, hidden_at}], fewer: [{kind, label, since}]}` (newest first; times local ISO; `tests/fixtures/now_hidden_web.json`).
- `POST /api/now/hidden/restore {id}` → `{ok, message, undo_id}`: back on Now (404 when it is not hidden: another user's id included).
- `POST /api/now/fewer {kind, on}` → `{ok, message, undo_id}` (`approval` 400).

Tests: `test_now_hidden.py`.

## Notifications screen

### `GET /api/notifications/overview`

```json
{
  "counts": {"total": 17, "noise": 11, "needs_you": 1, "snoozed": 2},
  "apps": [{"package": "com.whatsapp", "app": "WhatsApp", "rule": "normal", "rule_action": null, "count": 3,
            "needs_you": 1, "noise": 0, "summary": ["Dan is waiting for an answer", "…"], "summary_source": "ai",
            "latest_at": "2026-11-14T18:34:00+02:00"}],
  "quiet_apps": [same shape],
  "rule_suggestions": [{"package": "com.github.android", "app": "GitHub", "action": "quiet", "cleared": 14, "opened": 0,
                        "reason": "You cleared GitHub 14 times this month without opening it."}],
  "quiet_conversations": [{"package": "com.whatsapp", "app": "WhatsApp", "sender": "Book club", "since": "2026-11-20 08:00:00"}],
  "conversation_suggestions": [{"package": "com.whatsapp", "app": "WhatsApp", "sender": "Daily Headlines", "is_group": false,
                                "action": "quiet", "count": 45, "opened": 0,
                                "reason": "Daily Headlines on WhatsApp: 45 notifications this month, never opened from the notification."}],
  "alert_choices": [{"package": "com.example.home", "app": "Home", "category": "smart_home", "state": "stopped", "ignored": 5,
                     "changed_at": "2026-11-21T09:00:00+02:00",
                     "message": "Dana stopped alerting for Home (smart home): you didn't open the last 5"}],
  "summaries_refreshing": false
}
```

`?open=1`: the user just opened the screen; summaries due under the shorter floor are rewritten in the background (`docs/notifications.md`, AI summaries).

- Counts cover active, not snoozed notifications. **Noise** = `dismiss` bucket ("Suggested to dismiss") + everything from a quiet app (or a muted sender).
- `rule`: `alert` (Interrupt me) = rule `alert`; `normal` (Let Dana decide) = no rule or `important`; `quiet` (Keep quiet) = rule `mute`. `rule_action` is the stored rule. Set rules with `POST /api/notifications/rules` (below).
- `summary` points never contain a needs-you tag (see `docs/notifications.md`, AI summaries).
- `apps`: apps with something waiting, needs-you apps first, then by newest. `quiet_apps`: muted apps, including ones with nothing waiting (count 0), so the rule can be changed.
- `summary`: the cached per-app AI summary points (`summary_source: "ai"`, possibly stale; a background rewrite is started as `GET /api/notifications/summaries` does, never waited for); apps without one get the newest notification as one line (`summary_source: "latest"`).
- `rule_suggestions` (≤ 3): apps without a rule that were handled ≥ 10 times in 30 days, ≥ 90 % swiped away (the triage's low-engagement test). An app with a needs-you notification waiting right now is never offered.
- `conversation_suggestions` (≤ 3): conversations (a 1:1 sender, or a group by its name: `is_group`) in apps without a rule, ≥ 40 notifications in 30 days, opened from ≤ 2 % and needing the user in ≤ 5 %; never one ruled, declined in the last 60 days or waiting on the user now. Accept / decline with `POST /api/notifications/rule-suggestions {package, sender, accept}` (a separate key from `rule_suggestions`, so an app that only knows app offers never mutes a whole app by accepting a conversation's).
- `quiet_conversations`: muted conversations, so each can be let through again (`POST /api/notifications/rules {package, sender, action: "none"}`).
- `alert_choices`: kinds of alert (app + category) Dana stopped (`state: "stopped"`, after the user ignored the last `ignored`) or the user turned back on (`"alerting"`); change with `POST /api/notifications/alert-kinds {package, category, state}` (`undo_id`).

### `POST /api/notifications/rules {package, sender?, action: alert|important|mute|none, apply?: true}`

→ `{package, sender, action, reapplied?, moved, message, undo_id}`. `message` is the confirmation ("WhatsApp will stay quiet", "Slack will interrupt you", "Dana decides for GitHub"; "Dan on WhatsApp …" for a sender rule); `reapplied` = active notifications the rule covers, `moved` = how many changed bucket / priority. With `apply` (default) the covered active notifications are re-bucketed as the triage would now, under the rule that applies to each after the change: answered ones through `decide()` on the stored answers (no model call) — so removing or changing a rule puts an un-muted app's notifications back where the triage put them, and `important` → `none` drops them back out of needs-you; ones the model never answered (muted at ingest) go to `normal` and get their first triage. `undo_id` restores the previous rule and every bucket / priority it moved.

### `POST /api/notifications/rule-suggestions {package, accept}` → `{ok, message, undo_id, rule?}`

`accept: true` sets the `mute` rule and re-applies it to what's waiting (same path as the rules endpoint, undo restores the buckets too); `false` remembers the decline (`notification_rule_declines`) so it isn't offered again for 60 days. Both undoable.

### Clearing (existing `POST /api/notifications/status`)

`{ids}` | `{package}` (everything active from that app — "Clear") | `{bucket: "dismiss"}` (the noise, now including quiet apps — "Clear the noise"), plus `status` (default `dismissed`) → `{updated, device_keys, undo_id}`. The phone cancels `device_keys` in its shade; undo restores them in Dana only.

### Suggestion pop-up

The `suggestions` push (full-screen review on the phone) is sent for calls that just ended (`docs/calls.md`). A notification's suggestions wait in `quiet`.

## Self-check

`GET /api/checks` (every user; the caller's own checks: their connections to reconnect first, then those of the addons they have connected (see "applies to" below), the server's own `reminders` only with `see_everyone`; the first admin, with every addon, gets every key as before) → `{checks: [{key, label, ok, detail, since, ignored_until, title, why, blocks, fix, addon, server}]}`; `since` is the time of the last good signal the detail refers to (local ISO, or null; a reconnect: when it was first refused); `title`, `why` and `blocks` describe a failing one (null / [] otherwise), `fix` is its button (below) or null, `addon` the check's addon (null for core's), `server` a check of the server itself. `POST /api/checks/{key}/ignore {days?: 7}` (only for the caller; a key they don't see → 404) → `{ok, message, until, undo_id}` (`days: 0` stops ignoring). `POST /api/checks/{key}/fix {fix}` → `{ok, message}` runs the check's server fix for the caller (a key they don't see 404; a check that is fine, or offers another fix, 409 with `error`). A check that is not ok and not ignored is a `check:<key>` card in Now.

### Fixes

A check may carry a **fix**: the one button that fixes it (`core/addons/hooks.py` `Fix`, on `Check(fix=…)`), as `{kind, label, …}`:

| kind | carries | the web / the phone |
|---|---|---|
| `connect` | `addon` | opens that addon's connect flow (the Addons page on it: its sign-in, or its fields to enter again) |
| `screen` | `screen` | opens that screen or page (a core screen such as `devices`, or an addon page such as `money`) |
| `url` | `url` (https) | opens the link in a new tab |
| `server` | `action` | `POST /api/checks/{key}/fix {fix: action}`: the check's addon carries it out (`@addon.fix(key)`, `async def f(user, action) -> str`) for that user only, as them, and only while the check fails for them and offers that action; its words come back as `message`; refusing raises `ValueError` (409) |

On Now a fix is the card's primary (`connect` / `screen` / `url` as client actions with `args` `{addon}` / `{screen}` / `{url}`; `server` as `fix {fix: action}`, with "Details" moved to the secondary actions). The web app does the client ones itself; the phone app opens them in the browser on the web app (`connect` → `/#addons/<addon>`, the Addons page on that addon; `screen` → `/<screen>`; `url` → the https address), since it has no connect flows of its own. Phone's `push` check: "No phone registered" opens Devices, "Push to the phone is failing" offers "Send a test push" (`server`, action `test`: a test notification to the caller's phones, which fixes the check when it is accepted); money's `money` check opens Money.

### Reconnect

When an addon's credentials stop working (a call refused with 401 / 403, a revoked token, a signed-out session), the addon records it with `store.needs_reconnect(user, addon, reason, part="", label="")` (`core/addons/store.py`; table `connection_reconnects`, core migration `m0010_reconnects`, removed with its connection); a connection with several logins marks a **part** (money: one per source, `part` = the source's id, `label` = its name). Connecting again clears it: new credentials (`store.update`, the Addons page's Save or sign-in), a connection test that passes (`POST /api/addons/{addon}/test`), or the addon's own success (`store.reconnected(user, addon, part)`). Each one is a failing check of its own, `reconnect:<addon>[:<part>]`, listed first, title "Reconnect <addon>", whose fix is the addon's `reconnect_fix` (manifest; default `connect` to its own connect flow; money: the Money page; phone: Devices); while it is pending, the addon's other failing checks without a fix offer that one too, and Now shows its Reconnect card instead of their cards. The Reconnect card can be ignored for a day at most and comes back; it never goes for good: the check stays in Settings → Needs attention and the Addons page shows the addon as "Reconnect" (`reconnect` in its `GET /api/addons` entry: `[{part, label, reason, since, fix}]`, present only while one is pending) with the button.

Who records it: Google (`google_account`'s `oauth.failed`: a refused refresh token, 401, or 403 for missing access, from Calendar, Contacts and Gmail), Telegram account (the session signed out or revoked), Home Assistant (401 on a REST call, a refused WebSocket sign-in, 401 / 403 in the check; cleared by a WebSocket sign-in that works), WhatsApp (WAHA refusing the key, the session in `SCAN_QR_CODE` or `FAILED`, from the check or a `session.status` event; cleared when it is `WORKING`), money (a login error `INVALID_PASSWORD`, `CHANGE_PASSWORD` or `ACCOUNT_BLOCKED` for that source; cleared by a good sync, new login details or removing the source; its `money` check then leaves that source to the reconnect), phone (the push service dropped the user's last registration; cleared when the app registers again).

### Needs attention

Settings → Needs attention on the web (`static/attention.js`, `docs/web-design.md`) lists every failing check of the caller from `GET /api/checks`, reconnects first, as one section of joined rows (a warm icon tile, the title, its why, then what it concerns · since when · whether its card is hidden as the supporting line), its fix as the row's one pill and "Not today" / "Ignore for a week" / "Show on Now again" in its "⋯"; one sentence ("All clear: …") when nothing fails. A check's Now card opens it on that check; the navigation's Needs attention place shows the count of failing checks not ignored.

| key | ok when | source of the timestamp |
|---|---|---|
| `push` | FCM configured, a phone of the caller registered, the last ping attempt to it didn't fail (or the phone fetched since), it checked in within `CHECK_PUSH_FETCH_HOURS` (24) (ok "not connected" without the `phone` addon) | their `phone_push.last_fetch_at`, `system_marks['push:<user>']` (every `push.send` to them) |
| `notification_sync` | a batch from the caller's phone within `CHECK_NOTIFICATION_SYNC_HOURS` (12) (ok "not connected" without the addon) | `system_marks['notification_sync:<user>']` (every batch), else their newest notification |
| `signals` | the caller has a source of the wake, car and place signals that delivered recently or is set up (shown to a user with reminders or a phone channel; not ok: "no source for wake, car, location" and the title says plainly what Dana can't tell) | `core/signals.py` (`docs/signals.md`) |
| `wake` | a wake of the caller confirmed less than `CHECK_WAKE_DAYS` (3) days ago (shown with the wake flow) | their newest `wake_log` row; week view from their `wake_log` + wake briefings (a date moved from the old memory without a time shows ✓); their wake window and each wake source's last signal (`signal_sources`) |
| `reminders` | the tasks addon's time-trigger job ran in the last 5 min (a server check: only with `see_everyone`; declared by `@addon.selfcheck` in `addons/tasks/hooks.py`) | the job's heartbeat `system_marks['job:tasks.check_time_triggers']` (every pass, `scheduler.last_run`) |
| `triage` | fewer than 3, or under half, of the caller's last 24 h's triages failed (no answer after the last attempt, `docs/notifications.md` → Judges) (ok "not connected" without the addon) | their `notifications.triage_status` |
| `calls` | no recording failed to process in 3 days (silent ones excluded) and one was uploaded within `CHECK_CALLS_DAYS` (7) | `phone_calls` |
| `calendar` | the last read of the caller's calendar (Now's cache) worked (ok "not connected" without the addon) | `system_marks['calendar:<user>']` (written by `addons/calendar/today.py`) |
| `briefing` | the caller's briefing of today exists (checked from 11:00; shown to users who get one) | their `briefings` row |
| `budget` | the monthly budget is not spent (shown with `manage_server`; red "paused by the budget" while background work waits, docs/usage.md) | `core/budget.py` (the month's spend from `usage_events` / `usage_daily`) |
| `transcription` | a transcription model is set (docs/configuration.md → Transcription), or none was asked for since the server started (shown with `manage_server`; red "needs a transcription model" once a transcription was refused) | `llm.transcriber()`, `llm.transcription_refused()` (in memory) |

## Search

`GET /api/search?q=&limit=5` → `{results: [{kind, id, title, subtitle, …}]}`: the caller's own items and those shared with them (task lists, projects, the items of their active shopping list — their own or an edit-shared one); an addon they have not connected adds nothing. Routing extras: `notification` results add `package` (open that app's page), `note` results add `project_id` (the entry's project, `null` when it has none; a project result's own id). Notification `title` / `subtitle` follow the card rule above (what it says / "App · Sender · age"). `kind`: `reminder` (open tasks: title / description), `call` (FTS over caller, title, summary, transcript + LIKE), `person` (names, aliases, relation, phone digits), `note` (knowledge entries the caller can see — own and shared projects; none without the `knowledge` addon: FTS + LIKE; projects as `id: "project:<id>"`), `notification` (active, FTS), `shopping` (the caller's active shopping list; none without the `shopping` addon). At most `limit` (1–20) per kind; best matches first across kinds (exact title > prefix > a word starts with it > contains > body-only match). No model.

## Storage (baseline tables, keyed by user since `m0015_composers_per_user`)

- `now_hidden (user_id, item_id, until, reason, created_at, kind, title, source)` — a user's hidden / snoozed / ignored cards and the kinds they see fewer of (`fewer:<kind>`), with what the card was (core migration `m0014_reach`; `core/now_hidden.py`).
- `connection_reconnects (user_id, addon, part, label, reason, since)` — connections (or parts) whose credentials stopped working (core migration `m0010_reconnects`; `core/addons/store.py`).
- `system_marks (key, last_at, ok, last_ok_at, last_fail_at, detail)` — signals with no other timestamp (per-user marks have `:<user id>` in the key).
- `wake_log (user_id, date, at, why)` — one row per user and confirmed wake (the "once a day" record).
- `notification_rule_declines (package, declined_at)`.

## Configuration

Constants in `core/now.py`: `LEDE_BRIEFING_HOURS` (3), `DAY_FIRST_HOUR` (6), `DAY_LAST_HOUR` (23). Environment: `NOW_MAX_NOTIFICATIONS` (8), `NOW_MAX_SUGGESTIONS` (4), `NOW_MAX_REMINDERS` (8), `NOW_MAX_DONE_CARDS` (3), `NOW_QUIET_CONFIDENCE` (0.7), `NOW_REMINDER_MAX_HOURS` (48), `NOW_CALENDAR_WAIT_SECONDS` (1.5), `CHECK_PUSH_FETCH_HOURS` (24), `CHECK_NOTIFICATION_SYNC_HOURS` (12), `CHECK_WAKE_DAYS` (3), `CHECK_CALLS_DAYS` (7).
