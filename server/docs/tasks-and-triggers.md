# Tasks and triggers

## Trigger system (tasks)

Tasks support triggers stored as JSON in `tasks.triggers`:
- `time`: ISO datetime — checked every 30s, per user (the `check_time_triggers` job in `addons/tasks/hooks.py`)
- `location`: `{"location": "zone_name", "event": "arrive|leave"}` — the name of one of the user's zones (Dana's own, `docs/zones.md`); fired by core's `core.signal.location` event (the `location` signal: the phone's geofences, `docs/signals.md`; handled in `addons/tasks/hooks.py`)
- `car`: `"enter"|"leave"` — fired by core's `core.signal.car` event (the phone's car detection)
- `wake`: `true` — fired once a day per user when they are up (`core.user.woke`: a phone unlock confirmed by screen time, a sleep session ending, or the fallback screen poll; `docs/people.md` → Wake detection); the same moment sends their morning briefing

Dana's phone app is the source of the location, car and wake signals. A `core.signal.*` event marked `late` (it happened more than `SIGNAL_LATE_MINUTES`, 30, before it arrived: the phone was offline) only records the transition for the refire logic; no reminder goes out.

All triggers send one `notify.send(user, Message(text, kind="reminder", data))` (`core/notify.py`): the text to the Telegram chat of the task's creator, the `reminder` event to their phone through the phone addon's push channel (direct push, see below). Completing a task from the reminder (app, Now) sends `reminder_clear` the same way. The `wake` trigger fires on core's `core.user.woke` event.

## Code

The `tasks` addon (`addons/tasks/`) owns lists, tasks, links and the trigger engine; the signals and their ranking are core's (`core/signals.py`), the phone's source is the `phone` addon's (`addons/phone/signals.py`, which does not import `tasks`), the wake flow in `core/wake.py`.

| Module | What |
|---|---|
| `groups.py` | task lists: default set, lookups, create / rename / delete, the `task_list` sharing item type |
| `service.py` | tasks: what a user sees (`visible_sql`), lookups, create / save / complete / snooze / delete, payloads (`public_task`), a location trigger's zone (`resolve_zone`) |
| `links.py` | task links (`task_links`: task → `call` / `session` / `whatsapp` / `memory` / `project` / `notification` / `person` ref) |
| `titles.py` | emoji and list picking for new tasks (model at `llm.complete`, purposes `task_emoji` / `task_group`) |
| `triggers.py` | the trigger engine: `fire(user, type, action=, target=)`, the time checker, refire / flap / cooldown marks |
| `moments.py` | `next_moment(user, now)`: the next natural moment for a reminder given no time (below) |
| `tools.py` | the agent tools (below) |
| `web/tasks.js`, `web/tasks-core.js`, `web/tasks.css` | the web page `tasks` (Reminders: filters, the list by group / priority / due date, the detail pane, the new-reminder and group modals; above them the core Today strip through `api.piece("today", el)`); the pure part is tested by `tests/test_web_tasks.mjs` |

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

The weekly review offers it too: a task snoozed ≥ `REVIEW_SNOOZE_MIN` (3) times is listed with the moment in its facts and three more actions besides the usual ones: `remind_at_moment` (its triggers become the moment computed when applied, `snooze_count` back to 0), `delete`, and `to_project` (it becomes a note in its own project, else in a new project named after it, through whichever addon provides `project_note`: the knowledge addon; then the task is deleted; without one the action fails and the task stays).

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

## Per user

- **Lists** (`task_groups.user_id`): each user with `tasks` has their own lists; names are unique per user. The default lists (General, Home, Work, Shopping, Health, Personal) are created when `tasks` is connected for a user and again at every start (a deleted default list comes back on restart). The first admin's list ids are what they were (`general`, `home`, a new list `fitness`); other users' ids carry their user id (`<user id>-general`).
- **Tasks** belong to their list's owner (`tasks.user_id`) and record who created them (`tasks.created_by`). Moving a task to another list gives it to that list's owner. A user sees their own tasks and the tasks of lists shared with them (docs/access.md, "Sharing"); another user's task answers "not found" (404).
- **Triggers** fire for the task's creator, while they can still see the task (also on a list someone shared with them), and the reminder goes to them. `fire(user, "location" | "car" | "wake", …)` fires only that user's tasks; the time checker runs for every user with `tasks`, as that user, one user's failure not stopping the others. Refire / flap / cooldown marks are per user in `task_trigger_marks (user_id, key, at)` (same keys as the old `memories` rows: `last_trigger_v2_<type>_<task id>`, `last_event_v2_<type>_<zone or ->`).
- **Location triggers** name one of the user's own zones (`docs/zones.md`) (`service.resolve_zone`: any case; "home" is their Home zone). Another name is refused with the list of their zones, and with no zones at all with "Location reminders need one of your zones, and you have none yet: add your places in Settings → Zones. Use a time, car or wake-up reminder instead." (HTTP 400; the tool's error in chat). The tool `get_zones` lists them for the agent.
- HTTP endpoints (`/api/tasks*`, `/api/task-groups*`; `addons/tasks/api.py`) need `tasks` connected (403 `not_connected`); a write to a task or list shared read-only answers 403, renaming / deleting / sharing a list someone else owns 403, an unknown or invisible id 404.
