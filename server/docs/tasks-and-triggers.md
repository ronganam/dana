# Tasks and triggers

## Trigger system (tasks)

Tasks support triggers stored as JSON in `tasks.triggers`:
- `time`: ISO datetime — checked every 30s, per user (the `check_time_triggers` job in `addons/tasks/hooks.py`)
- `location`: `{"location": "zone_name", "event": "arrive|leave"}` — the name of one of the user's zones (Dana's own, `docs/zones.md`); fired by core's `core.signal.location` event (the `location` signal: the phone's geofences, `docs/signals.md`; handled in `addons/tasks/hooks.py`)
- `car`: `"enter"|"leave"` — fired by core's `core.signal.car` event (the phone's car detection)
- `wake`: `true` — fired once a day per user when they are up (`core.user.woke`: a phone unlock confirmed by screen time, a sleep session ending, or the fallback screen poll; `docs/people.md` → Wake detection); the same moment sends their morning briefing

Dana's phone app is the source of the location, car and wake signals. A `core.signal.*` event marked `late` (it happened more than `SIGNAL_LATE_MINUTES`, 30, before it arrived: the phone was offline) only records the transition for the refire logic; no reminder goes out.

**One reminder for what rings together.** The tasks one event rings (two tasks "when I get in the car", every time trigger due at a check) first pass the refire rules one by one, then go out as one `notify.send(user, Message(text, kind="reminder", data))` (`triggers.send_reminders`, `core/notify.py`): the text to the Telegram chat of the tasks' creator (one task: "Remember to: *title*"; several: a heading and one line per task), one `reminder` event to their phone through the phone addon's push channel (direct push, see below). The event's `data` is `notify.reminder_data(...)`: the first reminder's `task_id`, `task_title`, `priority`, `trigger_type` (what an app that shows one reminder reads) plus `reminders`, every one of them with those fields (a watch's reminder also `text`, `watch_id`), no task twice, high priority first, then by title. Fire marks and the removal of a fired time trigger stay per task; a task that cannot be checked is logged and left out, the others ring. The phone's channel also merges reminders that reach it within a few seconds from different places (a place trigger, a car trigger, a watch's reminder: `docs/notifications.md`, "Direct push").

**When a task rings again** (`triggers.should_skip_refire`, the ring floor in `triggers._rings`): a place / car trigger rings again only after the opposite transition (left and came back; a return within `TRIGGER_FLAP_MINUTES`, 3, is GPS jitter), and never within `TRIGGER_MIN_GAP_MINUTES` (15) of that task's last ring of any type, so an errands run with several car entries rings a task once; the skipped firing writes no mark. A time or wake trigger keeps only its cooldown (`TRIGGER_REFIRE_COOLDOWN_MINUTES`, 120, per task and trigger type): a snooze to a time is the user's own choice and is never held back by the floor.

Now's fired-reminder cards read the per-task marks, so they do not change with grouping. Completing a task from the reminder (app, Now) sends `reminder_clear` the same way. The `wake` trigger fires on core's `core.user.woke` event.

## Code

The `tasks` addon (`addons/tasks/`) owns lists, tasks, links and the trigger engine; the signals and their ranking are core's (`core/signals.py`), the phone's source is the `phone` addon's (`addons/phone/signals.py`, which does not import `tasks`), the wake flow in `core/wake.py`.

| Module | What |
|---|---|
| `groups.py` | task lists: default set, lookups, create / rename / delete, the `task_list` sharing item type |
| `service.py` | tasks: what a user sees (`visible_sql`), lookups, create / save / complete / snooze / delete, payloads (`public_task`), a location trigger's zone (`resolve_zone`) |
| `links.py` | task links (`task_links`: task → `call` / `session` / `whatsapp` / `memory` / `project` / `notification` / `person` ref) |
| `titles.py` | emoji and list picking for new tasks (model at `llm.complete`, purposes `task_emoji` / `task_group`) |
| `triggers.py` | the trigger engine: `fire(user, type, action=, target=)`, `send_reminders` (which of the matched tasks ring now, one reminder message for them), the time checker, refire / flap / cooldown marks and the ring floor |
| `moments.py` | `next_moment(user, now)`: the next natural moment for a reminder given no time (below) |
| `tools.py` | the agent tools (below) |
| `web/tasks.js`, `web/tasks-core.js`, `web/tasks.css` | the web page `tasks` (Reminders, below: the add field, the lists as filters, the moment sections, the editor pane / sheet, the lists dialog; above them the core Today strip through `api.piece("today", el)`); the pure part is tested by `tests/test_web_tasks.mjs` |

## The agent tools (`tools.py`)

`add_task`, `update_task`, `delete_task` (asks first), `list_tasks`, `get_zones`, `list_task_groups`, `add_task_group`, `remove_task_group` (asks first). Every write but the two that ask runs at once and registers an undo.

- A task is named by its id (anywhere in the text) or its title (`service.find_task`): among open tasks, the title with or without its leading emoji (the user's own task wins a tie), else the one title containing the words. Several titles containing them answer with the candidates and their ids; nothing matching points at `list_tasks`.
- `add_task` asks the model for the emoji and the list at the same time; a time trigger already past moves to the next day (also in `update_task`); a `call_id` that is not one of the user's calls is reported, not linked. With no trigger and no due date it gets the next natural moment (below) and its result names it ("No time was given, so the reminder is when you get home…") so the model tells the user in a few words and one word changes it; `remind=false` keeps a plain to-do. The routing text says not to ask for a time.
- `update_task` changes only the fields it is given (`''` removes one); triggers are merged, so removing the car trigger keeps the time. It writes only what differs, says which fields changed (or that nothing did), and completing a task emits `tasks.task.completed` like the app's Done.
- `list_tasks` shows open tasks (newest first) or completed ones (latest first), optionally one list, at most `limit` (default 50, a line says when there are more); a description is cut at 200 characters with a visible mark.
- Errors start with `Error:` and name the valid values (priorities, the user's lists, their zones).

## No time given (`moments.py`)

A reminder the user gave no time for gets the next natural moment from their own history, never a fixed default alone:

1. Their location reported (a Home zone and a usable `location` signal, `core.signals.usable`) and their latest transition recent (≤ 14 h, `task_trigger_marks` `last_event_v2_location_<arrive|leave>_<zone>`): at a place that is not Home → `location leave` of it ("when you leave Work"); just left a place → `location arrive` Home ("when you get home"). Location reported, where they are unknown, and place reminders their habit (more of their own reminders use `location` than `time` or `wake`) → when they get home.
2. Otherwise, at least 30 minutes before their evening → a time trigger today ("this evening at 18:20"): their last arrival home when it was between 16:00 and 21:30 (rounded down to 5 minutes), else 19:00.
3. Later → `wake` when their phone reports waking ("when you wake up"), else a time trigger tomorrow half an hour after their usual wake-up (the median of their last 14 confirmed wakes, `wake_log`; 09:00 without one).

The weekly review offers it too (and from 5 snoozes, or 60 days untouched, only drop it / someday / break it down: docs/people.md, "Weekly review"): a task snoozed ≥ `REVIEW_SNOOZE_MIN` (3) times is listed with the moment in its facts and three more actions besides the usual ones: `remind_at_moment` (its triggers become the moment computed when applied, `snooze_count` back to 0), `delete`, and `to_project` (it becomes a note in its own project, else in a new project named after it, through whichever addon provides `project_note`: the knowledge addon; then the task is deleted; without one the action fails and the task stays).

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

A time later today wins over the other moments; a passed time next to a wake or place trigger leaves the task in that group. A due date never overrides a moment. Now's `day.today` lists the `today` reminders that have no time (docs/now.md, "Day slots"). Test: `addons/tasks/tests/test_task_moment_groups.py`.

**Lists**: `GET /api/task-groups` marks the user's own General list with `is_default: true` (tasks without a list go there). Its id is `general` only for the first user who got the default lists and `<user id>-general` for everyone else, so a client must use the flag, never the id.

## Web (`web/tasks.js`, `web/tasks-core.js`)

The Reminders page behaves like the phone's (`../../docs/design.md`; `../../android/DESIGN.md`, "Reminders"):

- **Header**: "Reminders" and one line from the sections ("2 late · 3 today · 15 open", "Nothing open"). No header button and no FAB: the add field is the way to add.
- **Add**: one pill field at the top, "Add a reminder…"; Enter posts `{title}` (and the shown list's `group_id`), the snackbar says "Added ‘…’" with Undo (deletes it). The time is set afterwards in the editor.
- **Lists** are filter chips (All, then General, then the others, each with a dot in its colour and its open count), wrapping from 840 px and scrolling sideways below; "Edit lists" opens a dialog (rows, Delete with a second press, "New list"; a new list gets the next named hue's stored value).
- **Sections**: the open reminders in the server's `moment` groups (above; `DanaTasksCore.momentOf` computes the same when an older server sends none), in order Late · On waking · Today · Places & car · Later · No moment, empty ones left out, each sorted by when it reaches you, then title. The section's trailing meta says only what the data says ("2 late" in warm, "Next at 18:00", "From tomorrow", "Next time you wake up", "These won't reach you on their own"). Late rows sit on the warm surface.
- **A row**: the completion ring (22 px inside a 44 px target) in the list's colour as a named hue (`hueOf`: the stored "#rrggbb" by its angle; none → amber), warm when late; the title (`dir="auto"`); one line "when · list" in words, never ISO ("Today 18:00 · Home", "Was today 08:00", "Tomorrow 09:00 or leaving Office", "Due Sat 12 Dec", "snoozed 3×"; the moment its section already says is left out); a flag for high priority. Completing fills the ring and draws the check, strikes the title along its reading direction, folds the row away (`Dana.motion.complete`) and offers "Done: ‘…’ · Undo" (PUT `status` back). Finished ones are folded at the end under "Done".
- **Editor**: a tap opens it — a side pane (400 px) from 840 px, a bottom sheet over a scrim below. The ring and the title (editable, `dir="auto"`) with the row's line; **When**: No time / Tonight 20:00 (until 19:30) / Tomorrow 09:00 / Other date and time (a `datetime-local`), then "Add a due date" (a date only); **Moments**: On waking, Arriving home (the Home zone; disabled with a hint without one), a place the reminder already had (its own switch), In the car; **List**; **Priority** (a segmented control); **Notes**. Save is the one filled button (Enter in the title or Ctrl+Enter saves); Delete asks once in the footer ("Delete ‘…’?" · Keep it · Delete). Escape or ✕ closes. `opens: ["task"]`: a Now or day item opens the page on that reminder's editor.
- **Times are wall-clock**: stored times are read as written (the user's zone), never through the browser's `Date` parsing — a date-only due date ("2026-12-06") stays a date (it used to show as 02:00 east of Greenwich), an unset due date stays unset and is saved as `null`. The editor saves `triggers` with the keys it does not manage kept as they were.

## Per user

- **Lists** (`task_groups.user_id`): each user with `tasks` has their own lists; names are unique per user. The default lists (General, Home, Work, Shopping, Health, Personal) are created when `tasks` is connected for a user and again at every start (a deleted default list comes back on restart). The first admin's list ids are what they were (`general`, `home`, a new list `fitness`); other users' ids carry their user id (`<user id>-general`).
- **Tasks** belong to their list's owner (`tasks.user_id`) and record who created them (`tasks.created_by`). Moving a task to another list gives it to that list's owner. A user sees their own tasks and the tasks of lists shared with them (docs/access.md, "Sharing"); another user's task answers "not found" (404).
- **Triggers** fire for the task's creator, while they can still see the task (also on a list someone shared with them), and the reminder goes to them. `fire(user, "location" | "car" | "wake", …)` fires only that user's tasks; the time checker runs for every user with `tasks`, as that user, one user's failure not stopping the others. Refire / flap / cooldown marks are per user in `task_trigger_marks (user_id, key, at)` (same keys as the old `memories` rows: `last_trigger_v2_<type>_<task id>`, `last_event_v2_<type>_<zone or ->`).
- **Location triggers** name one of the user's own zones (`docs/zones.md`) (`service.resolve_zone`: any case; "home" is their Home zone). Another name is refused with the list of their zones, and with no zones at all with "Location reminders need one of your zones, and you have none yet: add your places in Settings → Zones. Use a time, car or wake-up reminder instead." (HTTP 400; the tool's error in chat). The tool `get_zones` lists them for the agent.
- HTTP endpoints (`/api/tasks*`, `/api/task-groups*`; `addons/tasks/api.py`) need `tasks` connected (403 `not_connected`); a write to a task or list shared read-only answers 403, renaming / deleting / sharing a list someone else owns 403, an unknown or invisible id 404.
