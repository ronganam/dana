# Tasks and triggers

## Trigger system (tasks)

Tasks support triggers stored as JSON in `tasks.triggers`:
- `time`: ISO datetime — checked every 30s, per user (the `check_time_triggers` job in `addons/tasks/hooks.py`)
- `location`: `{"location": "zone_name", "event": "arrive|leave"}` — the name of one of the user's zones (Dana's own, `docs/zones.md`); fired by core's `core.signal.location` event (the `location` signal: the phone's geofences, `docs/signals.md`; handled in `addons/tasks/hooks.py`)
- `car`: `"enter"|"leave"` — fired by core's `core.signal.car` event (the phone's car detection)
- `train`: `"enter"|"leave"` — on the train, off the train; fired by `core.signal.train`, which an add-on that follows the user's trains delivers (offered only to a user with one: `moments` of `GET /api/me`). It comes a few minutes after boarding or getting off, clear of that add-on's own "board now" / "get off next". On the day it stands at the followed train's departure or arrival
- `wake`: `true` — fired once a day per user when they are up (`core.user.woke`: a phone unlock confirmed by screen time, a sleep session ending, or the fallback screen poll; `docs/people.md` → Wake detection); the same moment sends their morning briefing

Dana's phone app is the source of the location, car and wake signals. A `core.signal.*` event marked `late` (it happened more than `SIGNAL_LATE_MINUTES`, 30, before it arrived: the phone was offline) only records the transition for the refire logic; no reminder goes out.

**One reminder for what rings together.** The tasks one event rings (two tasks "when I get in the car", every time trigger due at a check) first pass the refire rules one by one, then go out as one `notify.send(user, Message(text, kind="reminder", data))` (`triggers.send_reminders`, `core/notify.py`): the text to the Telegram chat of the tasks' creator (one task: "Remember to: *title*"; several: a heading and one line per task), one `reminder` event to their phone through the phone addon's push channel (direct push, see below). The event's `data` is `notify.reminder_data(...)`: the first reminder's `task_id`, `task_title`, `priority`, `trigger_type` (what an app that shows one reminder reads) plus `reminders`, every one of them with those fields (a watch's reminder also `text`, `watch_id`), no task twice, high priority first, then by title. Fire marks and the removal of a fired time trigger stay per task; a task that cannot be checked is logged and left out, the others ring. The phone's channel also merges reminders that reach it within a few seconds from different places (a place trigger, a car trigger, a watch's reminder: `docs/notifications.md`, "Direct push").

**When a task rings again** (`triggers.should_skip_refire`, the ring floor in `triggers._rings`): a place / car trigger rings again only after the opposite transition (left and came back; a return within `TRIGGER_FLAP_MINUTES`, 3, is GPS jitter), and never within `TRIGGER_MIN_GAP_MINUTES` (15) of that task's last ring of any type, so an errands run with several car entries rings a task once; the skipped firing writes no mark. A wake trigger keeps only its cooldown (`TRIGGER_REFIRE_COOLDOWN_MINUTES`, 120, per task). A time rings when it is later than the task's last ring by time, however soon after it: a snooze to a time is the user's own choice and is never held back. A time that already rang (an old copy of the task, sent back by a client) is taken off without ringing, and taking off a fired time leaves one set while the reminder was being sent.

Now's fired-reminder cards read the per-task marks, so they do not change with grouping. Completing a task from the reminder (app, Now) sends `reminder_clear` the same way. The `wake` trigger fires on core's `core.user.woke` event.

## Code

The `tasks` addon (`addons/tasks/`) owns lists, tasks, links and the trigger engine; the signals and their ranking are core's (`core/signals.py`), the phone's source is the `phone` addon's (`addons/phone/signals.py`, which does not import `tasks`), the wake flow in `core/wake.py`.

| Module | What |
|---|---|
| `groups.py` | task lists: default set, lookups, create / rename / delete, the `task_list` sharing item type |
| `service.py` | tasks: what a user sees (`visible_sql`), lookups, create / save / complete / snooze / delete, payloads (`public_task`), a location trigger's zone (`resolve_zone`); `save_task` emits `tasks.task.completed` whenever a task becomes completed, whoever wrote it (a tool, the app's `PUT /api/tasks/{id}`, a card, Dana) |
| `links.py` | task links (`task_links`: task → `call` / `session` / `whatsapp` / `memory` / `project` / `notification` / `person` ref) |
| `titles.py` | emoji and list picking for new tasks (model at `llm.complete`, purposes `task_emoji` / `task_group`) |
| `matching.py` | `match(user, items, only_task=)`: new things (a to-do about to be added, something that happened) against the user's open tasks, one background model call (purpose `task_match`; "Already on the list" and "Noticing it is done", below) |
| `evidence.py` | `check(user, items, only_task=)`: what happened, decided in code against the open tasks (complete / propose / link), the `task_evidence` rows, the provider key `task_evidence`, the batch of the add-on's own sources ("Noticing it is done", below) |
| `triggers.py` | the trigger engine: `fire(user, type, action=, target=)`, `send_reminders` (which of the matched tasks ring now, one reminder message for them), the time checker, refire / flap / cooldown marks and the ring floor |
| `moments.py` | `next_moment(user, now)`: the next natural moment for a reminder given no time (below) |
| `tools.py` | the agent tools (below) |
| `web/tasks.js`, `web/tasks-core.js`, `web/tasks.css` | the web page `tasks` (Reminders, below: the add field, the lists as filters, the moment sections, the editor pane / sheet, the lists dialog; above them the core Today strip through `api.piece("today", el)`); the pure part is tested by `tests/test_web_tasks.mjs` |

## The agent tools (`tools.py`)

`add_task`, `update_task`, `delete_task` (asks first), `list_tasks`, `get_zones`, `list_task_groups`, `add_task_group`, `remove_task_group` (asks first). Every write but the two that ask runs at once and registers an undo.

- A task is named by its id (anywhere in the text) or its title (`service.find_task`): among open tasks, the title with or without its leading emoji (the user's own task wins a tie), else the one title containing the words. Several titles containing them answer with the candidates and their ids; nothing matching points at `list_tasks`.
- `add_task` first checks that the errand is not on the list already ("Already on the list", below), and asks the model for the emoji and the list at the same time; a time trigger already past moves to the next day (also in `update_task`); a `call_id` that is not one of the user's calls is reported, not linked. With no trigger and no due date it gets the next natural moment (below) and its result names it ("No time was given, so the reminder is when you get home…") so the model tells the user in a few words and one word changes it; `remind=false` keeps a plain to-do. The routing text says not to ask for a time.
- `update_task` changes only the fields it is given (`''` removes one); triggers are merged, so removing the car trigger keeps the time. It writes only what differs, says which fields changed (or that nothing did), and completing a task emits `tasks.task.completed` like the app's Done.
- `list_tasks` shows open tasks (newest first) or completed ones (latest first), optionally one list, at most `limit` (default 50); its first line says how many there are in all ("You have 21 open tasks:"), and a cut list says so with the count it left out, so no reader has to count lines. A description is cut at 200 characters with a visible mark.
- `list_task_groups` gives each list's open tasks ("Work (3 open)") and the open tasks in all, counted as `list_tasks` counts them (completed tasks are in neither).
- Errors start with `Error:` and name the valid values (priorities, the user's lists, their zones).

**Connected apps** (`connector.md`): reads `list_tasks` (its result framed as others' text: shared lists), `list_task_groups`, `list_places` (`get_zones`); changes `add_task`, `update_task` (framed as others' text: shared lists); `delete_task` (`confirm`) is always held for the user's approval in Dana, its item pinned to one task id first (a title matching several tasks or none is refused, never guessed).

## Already on the list (`matching.py`, `tools.add_task`)

A task is the one record of an errand, so `add_task` never adds a second one for it. When the user has open tasks, the new title and description go to `matching.match` as a `todo`, with the whole open list: the tasks the user can see and created, at most 60, the most recently changed first, each with its title (no emoji), its note (200 characters), due date and creation time. No keyword filter comes first: a task in English and a message in Hebrew are the normal case, so the model reads the list. The prompt is written for the user (`user_profile.for_user`), the tasks and the new things are framed as others' text (`core.text.untrusted`), and the answer is JSON: per item the best task or none, with `same`, `about`, `done` (0-1) and a short `why`. The purpose is `task_match` (background model, low effort; a paused budget, no open tasks, a failed call or an answer that cannot be read all mean "no match").

- `same` ≥ 0.85 (`tools.ALREADY_LISTED`): no task is added. What is new goes on the existing one through the normal save (with Undo): a description it does not contain already becomes a short dated note ("02/03: Locker 12 at the Corner Shop"), a due date or triggers only when the task has none. The result says "Already on the list: '<title>' (ID: …). Added the new details to it (…)." or "… There was nothing new to add.", and always "To add a separate reminder anyway, call add_task again with separate=true."
- `separate=true` skips the check. `POST /api/tasks` (a person typing in the app) is never checked. Watches' `create_task` goes through the `add_task` tool, so it is.

## Noticing it is done (`evidence.py`)

`evidence.check(user, items, only_task=None)` takes things that happened (`{key, text, source, at, ref_type, ref_id, by}`; `by` says who wrote it: `you`, `app` — an app, a service, a payment — or `person`), asks `matching.match` about them as `event`s (one call for the batch; `only_task` compares them with that task alone) and decides in code (`evidence.decide`, constants at the top of the module):

| The model says | Then |
|---|---|
| `done` ≥ 0.9 and `about` ≥ 0.8 | **Dana completes the task** through `service.complete_task` (so `tasks.task.completed` is emitted), with `done_by = 'dana'` and `done_why`; the reminder leaves the phone (`reminder_clear`), an Undo is registered, Dana says "Done: <title>" as the user chose for `tasks.marked_done` (`docs/speak.md`; it starts quiet: the day's line, where the entry has "Not done", and the next briefing), and Now shows "Done: <title>" for 24 h (docs/now.md) |
| `done` ≥ 0.6 and `about` ≥ 0.6 | **proposed**: Now asks "Done? <title>" (Done / Not yet), and so does the watch at once (`tasks.done_question`, `wrist.md`). One open proposal per task: a newer one replaces it |
| `about` ≥ 0.75 | **linked**: the thing is about the task (a `task_links` row with role `about` when it has a ref) |
| anything else | nothing |

Only the user's own words, an app's or a service's message and a payment complete a task. What another person wrote (a chat message, a call) at most asks "Done?", from `done` ≥ 0.8 with `about` ≥ 0.8: a short "done" or "I took it" in a chat may be about anything. The phone add-on sets `by` from the triage (`tracked.writer`).

Never: the task's own origin (its `task_links` row with role `origin`); a thing the user already answered "Not yet" or "Not done" about for that task; a task that is not open any more; and something that happened before the task was added is linked at most (it cannot prove the task done). Every decision is a row in `task_evidence` (`task_id`, `at`, `source`, `ref_type`, `ref_id`, `summary`, `about`, `done`, `why`, `state`: `linked` | `proposed` | `completed` | `not_yet` | `undone`; for a task Dana completed also what it was before, so "Not done" reopens it exactly: status, triggers, snooze count, last change). `tasks.done_by` / `tasks.done_why` are cleared whenever the task is open again.

**Sources.** Another add-on offers what it sees through the provider key `task_evidence`: `hook = registry.provider("task_evidence", user)` (None without `tasks`), then `await hook.func(user, items, only_task=None)` → `{key: {task_id, title, state, about, done, why}}` for the items that got a row. The phone add-on offers triaged notifications this way (docs/notifications.md, "Tracked on a reminder"). The tasks add-on listens itself, only for a user with open tasks, to three events, and holds them a few seconds (`evidence.BATCH_SECONDS`) so a burst is one model call: the user's own WhatsApp message in a chat with one person (`whatsapp.message.received` with `from_me`: "You wrote to <chat>: <text>"), a new money transaction (`money.transaction.added`: "Paid ₪120 at <merchant>") and an analysed call with a summary (`phone.call.ended`). Events without text are skipped. The user's own message is given with what it answers ("they had written: …", provider key `last_said`): a short answer to an unknown number says little alone.

**Promises made on calls** (the phone add-on's open loops, provider keys `open_promises` and `promise_kept`) are compared together with the tasks, in the same call and by the same table; there is no "linked" for them. A call is understood minutes after it ended, so then what the user wrote since it began (kept in memory, the last 30) is compared with the promises alone (`recheck_promises`).

Test: `addons/tasks/tests/test_task_evidence.py`.

## No time given (`moments.py`)

A reminder the user gave no time for gets the next natural moment from their own history, never a fixed default alone:

1. Their location reported (a Home zone and a usable `location` signal, `core.signals.usable`) and their latest transition recent (≤ 14 h, `task_trigger_marks` `last_event_v2_location_<arrive|leave>_<zone>`): at a place that is not Home → `location leave` of it ("when you leave Work"); just left a place → `location arrive` Home ("when you get home"). Location reported, where they are unknown, and place reminders their habit (more of their own reminders use `location` than `time` or `wake`) → when they get home.
2. Otherwise, at least 30 minutes before their evening → a time trigger today ("this evening at 18:20"): their last arrival home when it was between 16:00 and 21:30 (rounded down to 5 minutes), else 19:00.
3. Later → `wake` when their phone reports waking ("when you wake up"), else a time trigger tomorrow half an hour after their usual wake-up (the median of their last 14 confirmed wakes, `wake_log`; 09:00 without one).

## Moment groups (`service.moment_of`)

Every client lists open reminders in the same groups, in this order, and the server says which: each open task on `GET /api/tasks` carries `moment` (a finished one `null`), computed in the user's time:

| `moment` | When |
|---|---|
| `late` | its only moment is a time that has passed; or no moment and its due date is before today |
| `on_waking` | a wake trigger (and no time later today) |
| `today` | a time later today; or **no moment and due today** (all day: shown as "Today" without a time) |
| `places` | a place or car trigger (and no time later today or wake) |
| `later` | a time after today; or no moment and a due date after today |
| `none` | no moment and no due date |

A time later today wins over the other moments; a passed time next to a wake or place trigger leaves the task in that group. A due date never overrides a moment. Now's `day.today` lists the `today` reminders that have no time (docs/now.md, "Day slots").

**Lists**: `GET /api/task-groups` marks the user's own General list with `is_default: true` (tasks without a list go there). Its id is `general` only for the first user who got the default lists and `<user id>-general` for everyone else, so a client must use the flag, never the id.

## Web (`web/tasks.js`, `web/tasks-core.js`)

The Reminders page behaves like the phone's (`../../docs/design.md`; `../../android/DESIGN.md`, "Reminders"):

- **Header**: "Reminders" and one line from the sections ("2 late · 3 today · 15 open", "Nothing open"). No header button and no FAB: the add field is the way to add.
- **Add**: one pill field at the top, "Add a reminder…"; Enter posts `{title}` (and the shown list's `group_id`), the snackbar says "Added ‘…’" with Undo (deletes it). The time is set afterwards in the editor.
- **Lists** are filter chips (All, then General, then the others, each with a dot in its colour and its open count), wrapping from 840 px and scrolling sideways below; "Edit lists" opens a dialog (rows, Delete with a second press, "New list"; a new list gets the next named hue's stored value).
- **Sections**: the open reminders in the server's `moment` groups (above; `DanaTasksCore.momentOf` computes the same when an older server sends none), in order Late · On waking · Today · Places & car · Later · No moment, empty ones left out, each sorted by when it reaches you, then title. The section's trailing meta says only what the data says ("2 late" in warm, "Next at 18:00", "From tomorrow", "Next time you wake up", "These won't reach you on their own"). Late rows sit on the warm surface.
- **A row**: the completion ring (22 px inside a 44 px target) in the list's colour as a named hue (`hueOf`: the stored "#rrggbb" by its angle; none → amber), warm when late; the title (`dir="auto"`); one line "when · list" in words, never ISO ("Today 18:00 · Home", "Was today 08:00", "Tomorrow 09:00 or leaving Office", "Due Sat 12 Dec", "snoozed 3×"; the moment its section already says is left out); a flag for high priority. Completing fills the ring and draws the check, strikes the title along its reading direction, folds the row away (`Dana.motion.complete`) and offers "Done: ‘…’ · Undo" (PUT `status` back). Finished ones are folded at the end under "Done"; one Dana completed says "Dana marked it done · <why>" under its title (`done_by` / `done_why` in the payload, only when set; `DanaTasksCore.doneLine`), until it is reopened.
- **Editor**: a tap opens it — a side pane (400 px) from 840 px, a bottom sheet over a scrim below. The ring and the title (editable, `dir="auto"`) with the row's line; **When**: No time / Tonight 20:00 (until 19:30) / Tomorrow 09:00 / Other date and time (a `datetime-local`), then "Add a due date" (a date only); **Moments**: On waking, Arriving home (the Home zone; disabled with a hint without one), a place the reminder already had (its own switch), In the car; **List**; **Priority** (a segmented control); **Notes**. Save is the one filled button (Enter in the title or Ctrl+Enter saves); Delete asks once in the footer ("Delete ‘…’?" · Keep it · Delete). Escape or ✕ closes. `opens: ["task"]`: a Now or day item opens the page on that reminder's editor.
- **Times are wall-clock**: stored times are read as written (the user's zone), never through the browser's `Date` parsing — a date-only due date ("2026-12-06") stays a date (it used to show as 02:00 east of Greenwich), an unset due date stays unset and is saved as `null`. The editor saves `triggers` with the keys it does not manage kept as they were.

## Per user

- **Lists** (`task_groups.user_id`): each user with `tasks` has their own lists; names are unique per user. The default lists (General, Home, Work, Shopping, Health, Personal) are created when `tasks` is connected for a user and again at every start (a deleted default list comes back on restart). The first admin's list ids are what they were (`general`, `home`, a new list `fitness`); other users' ids carry their user id (`<user id>-general`).
- **Tasks** belong to their list's owner (`tasks.user_id`) and record who created them (`tasks.created_by`). Moving a task to another list gives it to that list's owner. A user sees their own tasks and the tasks of lists shared with them (docs/access.md, "Sharing"); another user's task answers "not found" (404).
- **Triggers** fire for the task's creator, while they can still see the task (also on a list someone shared with them), and the reminder goes to them. `fire(user, "location" | "car" | "wake", …)` fires only that user's tasks; the time checker runs for every user with `tasks`, as that user, one user's failure not stopping the others. Refire / flap / cooldown marks are per user in `task_trigger_marks (user_id, key, at)` (same keys as the old `memories` rows: `last_trigger_v2_<type>_<task id>`, `last_event_v2_<type>_<zone or ->`).
- **Location triggers** name one of the user's own zones (`docs/zones.md`) (`service.resolve_zone`: any case; "home" is their Home zone). Another name is refused with the list of their zones, and with no zones at all with "Location reminders need one of your zones, and you have none yet: add your places in Settings → Zones. Use a time, car or wake-up reminder instead." (HTTP 400; the tool's error in chat). `PUT /api/tasks/{id}` writes only the fields it was sent and checks a place only when it is another than the task had, so someone the list is shared with can tick off or edit a task at a place of its creator's. A zone renamed is renamed in the reminders of the tasks its user created (`triggers.zone_renamed`). The tool `get_zones` lists them for the agent.
- HTTP endpoints (`/api/tasks*`, `/api/task-groups*`; `addons/tasks/api.py`) need `tasks` connected (403 `not_connected`); a write to a task or list shared read-only answers 403, renaming / deleting / sharing a list someone else owns 403, an unknown or invisible id 404.

**Written by a connected app** (`tasks.app_text` and `written_by_app`, tasks m0004 and m0005; `core/authorship.py`; docs/connector.md, "Rows an app wrote"): which app wrote the title and the description, per column; a column is the user's once the user writes it in their own trusted turn, an undo gives each back, and a task split from an app's task (`break_down`) or made a project's note keeps its mark; `list_tasks`, the task's context, the briefing and the call prompts show each app column to Dana's agent framed, naming the app; payloads carry `added_by_app` (the app's name or `null`), the Reminders page's row line ends "added by ‹app›", and its reminder's text ends "(added by ‹app›)" with `added_by_app` in `data.reminders[]`.
