# Watches

The `watches` addon (`addons/watches/`, on by default) turns anything a user asks — "make sure a transfer of about 22k from a person arrives by tomorrow", "remind me at 20:30 to pick up Noa, 30 minutes before too, or when I get in the car", "when the dishwasher finishes ask Gal on WhatsApp to empty it" — into a **watch**: triggers + a window + actions. A model compiles the words into a spec once; a cheap engine fires it: structured conditions in Python first (microseconds), then keywords, then a small-model yes/no check only on the events that are left.

Code: `spec.py` (shape, validation, time rules, matching, dry runs, `explain`, `pinned_values`; pure), `store.py` (tables), `trace.py`, `interest.py`, `identity.py`, `engine.py` (the events tap, the time pass), `pipeline.py` (what the engine did, in memory), `compiler.py`, `actions.py`, `service.py` (shared by tools and routes), `suggest.py` ("Watch this"), `offers.py` (repeated asks), `tools.py`, `api.py`, `hooks.py` (jobs, the Now cards, the briefing's section). Tests: `addons/watches/tests/test_watches.py`, `addons/watches/tests/test_watch_followups.py` (Watch this, repeated asks, the budget, the trace as history).

## The spec

Stored as JSON in `watches.spec`:

```json
{"title": "...", "kind": "watch|reminder", "task_title": "...", "task_id": null,
 "triggers": [
   {"id": "t1", "kind": "time", "at": "YYYY-MM-DD HH:MM", "every": "daily|weekdays|weekly|monthly|null"},
   {"id": "t2", "kind": "time", "relative_to": "t1", "offset_minutes": -30},
   {"id": "t3", "kind": "time", "at": "...", "skip_if_fired": ["home"]},
   {"id": "home", "kind": "event", "event_type": "core.signal.location",
    "where": [{"field": "zone", "op": "eq", "value": "home"}],
    "keywords": ["..."], "during": "HH:MM-HH:MM", "semantic": "yes/no question"}],
 "window_start": "...", "window_end": "...", "repeat": "once|each", "cooldown_minutes": 10,
 "on_match": [Action], "on_deadline": [Action],
 "unsupported": "honest note or empty"}
```

- **Ops**: `eq ne in contains contains_any not_contains gt gte lt lte between approx exists` (`in` / `contains_any` values joined by `|`, `between` uses `value2`, `approx` `tolerance_pct`, default 10). Text matching ignores case, spaces and punctuation (`spec.norm`: "K S P" = "ksp" = "k.s.p").
- **Times** are local (`core.clock`). `every: weekdays` means the five days from the day weeks start on (`clock.week_start_day`: Sunday–Thursday by default, Monday–Friday with `WEEK_START=mon`). A relative trigger follows each occurrence of the one it names. `skip_if_fired`: the trigger does not fire if any of those triggers already fired ("at 19:00 if I'm not home by then").
- **Validation** (`spec.validate`) fills defaults (`repeat` once for a watch, each for a reminder; cooldown 10; window: from now, a reminder until the end of its last time's day, a repeating one a year, a watch 7 days) and returns errors in words the compiler can fix: unknown event types and fields (naming the valid ones), numbers for numeric ops, a bare event trigger, unknown trigger ids, a tool the user does not have ("use an agent action"). Each error starts with the path of what is at fault (`triggers[0].where[1].value: …`), a plain message otherwise.
- **Event types** come from `registry.event_types(user)`: core's (`core.signal.car`, `core.signal.location`, `core.user.woke`) and those of the addons active for the user (`Addon(events=(EventType(name, about, fields, history, values, lookup), …))`). Only those can be watched. Message-like events say what kind of chat they came from in `chat_kind`: WhatsApp `person | group | channel | broadcast` (from the chat id: `@g.us`, `@newsletter`, `@broadcast`, else a person; its known values), a phone notification `person | group` (the app's group flag; empty when the app does not say). "A private message" compiles to `chat_kind eq person`, so channels and status updates are not private messages (`migrations/m0003_chat_kind_offers.py` moved stored `is_group` conditions over). Sources: the phone (notifications, emails, analysed calls), Gmail (`gmail.email.received`, from Gmail itself: the real sender and recipients; preferred over the phone's email notification), money (transactions), tasks (created / completed), Home Assistant (`homeassistant.state.changed`: any entity's state change, e.g. "phone battery under 50%" = `entity_id` eq the battery sensor, `old_state gte 50` and `new_state lt 50`, so it fires once per crossing; `server/docs/access.md`, "Home Assistant"); the list with each event's data: `../docs/addons.md`, "Events".
- **Known values** (`EventType.values`, `spec.known_values`): real values of closed fields (Home Assistant: the user's entity ids). An `eq` / `in` condition on such a field naming another value is an error with the close matches (`triggers[0].where[0].value: 'sensor.phone_battery' is not one of the user's real entity_id values; close: …`); nothing is checked while none are known.

## Engine

- **Events**: `engine.on_event` is a `core.events.tap`, called for every emit. A car / location signal that arrived late (`late: true`) is skipped, like the tasks addon does. For a user with the addon and an event in their catalog: `event` → the structured filter over their active watches in their window (`during`, `where`, keywords) → per candidate, drop when `skip_if_fired` names a trigger that fired, a reminder trigger already fired, the same amount (±1%) fired from a *different* event type within 72 h ("same as an earlier fire": the bank push and the later transaction), or — `repeat: each` — the watch already fired on **the same message** in the last 24 h (`spec.same_text`: the events' own words — `subject`, `text`, `snippet`, `summary` — equal once normalised with `spec.norm`, whatever app or sender they came from: a courier's SMS sent again; never for an event without words or with fewer than 16 characters of them; trace outcome `repeat`), or the same source (counterparty, sender, address, person, app or entity) fired within `cooldown_minutes` → one `watch_match` call (fast profile) for all semantic questions of that event, the event framed by `core.text.untrusted`, the JSON read from the reply's text → `fire` (one per watch per event) → actions. `repeat: once` closes the watch (`done`) at its first event fire. Decisions for one user run under a lock, actions after it.
- **Time**: a 30-second job (`hooks.tick`) fires due occurrences (one per trigger per pass; an occurrence missed by more than 2 h — the server was down — is skipped), runs `on_deadline` when the window ends with no event fire (`expired`), closes ended watches (`done` when anything fired, else `expired`), a time-only watch once nothing is left, and keeps `next_time` current. Paused watches do nothing.
- **Reminders** (`kind: reminder`): the task is made through the tasks addon when the watch is created (`task_id`); each trigger fires once; the watch closes when the task is completed (`tasks.task.completed`). Noticing that a task got done by itself is the tasks add-on's (`addons/tasks/evidence.py`: every open task is checked against incoming events; `docs/tasks-and-triggers.md`), not the watch's.
- **Budget**: a semantic trigger whose cheap filters passed more than 20 events a day over the user's last 14 days is refused: the compiler gets the push-back on every try and fails when it is still over budget, `PATCH {spec}` answers 400, and a "Watch this" proposal is dropped; only the dry run still answers for it (`over_budget`). `load` (`{matches_14d, per_day, semantic, over_budget}`) is shown per trigger. **History** (`engine.history`): each type's `EventType.history`; a type with none (WhatsApp: Dana keeps no messages) reads the events the trace kept of it (`store.seen_events`: each event once, any watch's, the user's own), so the check sees real traffic once anything listens to it.
- Fires older than 90 days are pruned daily (the trace: see "Trace").

## Actions

`{type, text, urgency, tool, args_json, instructions, autonomy}`; each fire stores `[{type, status: done|held|failed|skipped, detail, run_id, session_id, reply?}]` (`run_id` / `session_id`: the agent run an action started, set when it starts; `reply`: what that run told the user, at most 600 characters, set when it ends).

- `notify`: `core.notify.send`; a reminder as kind `reminder` (like the tasks addon's, full screen on the phone), anything else as kind `notify` (`urgency` now → the messages channel). `{field}` in the text is filled from the triggering event's data (`actions.fill`: "{text}" sends the event's own words, as the default money watches do); an unknown field stays as written.
- `create_task` / `complete_task`: `registry.execute(user, "add_task" / "update_task")`, so the tasks addon stays its own.
- `tool`: run directly only when the tool neither asks nor acts outside Dana and the action says `act_and_tell`; otherwise as an agent run, so the normal Approve card appears.
- `agent`: `core.session_runner.start_agent_task` for the user in the watch's own session `watch-<id>` (never the shared thread), created with the title `👀 <watch title>` so `GET /api/sessions` lists it; the live activity's `open` is `/chat/<session id>` (the web app opens that session). The message starts with the identity block (below) and says the reply is the user's notification (the activity's final: "notify me" is answered by writing the message, not by looking for a tool), with the triggering event framed as untrusted — so that turn asks before every tool that acts outside Dana, even with `act_and_tell` (the taint rule wins). `ask_first` without an event frames the saved request the same way. While it runs it is a **live activity** (`core/live.py`, key `run:<session id>:<run id>`: the phone's Live Update, the web Now strip, the Omarchy bar) showing its current step ("Using search_calendar"); it ends with "Done" and the reply, or "It did not work". When the run ends waiting for an approval, the fire's action is `held`, the activity turns into what Dana wants to do with **Approve / Deny** (`@addon.live_action` → `actions.answer` resumes that session's run, which gets its own activity) (on the phone: buttons on the Live Update, with its alert); the approval also stays in the chat and on Now as before.
- **One run at a time per watch** (`actions.start_agent`, an in-memory lock per user and watch): the fire is recorded at once with its action "Dana is on it"; its run starts when the watch's earlier runs have ended (and no other run is active in the session), so two copies of one event a minute apart never work side by side. A run that waited 10 minutes (`WAIT_SECONDS`) fails ("Dana was busy with this watch's earlier run"). While `watch-<id>` holds an approval the user has not answered, the next run uses `watch-<id>-2` (then `-3`; all three waiting: the action fails): a new message in that session would leave the Approve card with nothing to resume.
- **What the watch already did**: a run's message lists the watch's earlier fires of the last 24 hours (at most 8, oldest first): when, the event in a few words (`spec.summary`, framed as untrusted; for a run with no event of its own only the event's type) and what came of it (the `reply`, else the actions' details). With an event, the rule follows: when this event is another copy of something already handled (another app's message about it, a re-send, a reminder of it), update what was made if it adds something, never create it again, and reply `NOTHING_NEW` on the first line, then one line why. Such a reply (`actions.nothing_new`) ends the run **silently**: the live activity ends without a final (gone from every client at once, no alert, no "Done"), the action is `skipped` with the detail `nothing new: <why>` and no `reply`, the pipeline gets an `action` step with result `nothing_new`, the trace a `repeat` row with that reason.

## Compiler

`compiler.compile_request(user, text, old=None)`: one `watch_compile` call (balanced profile) with the moment, the user's zones, the event catalog (fields, each type's known values, at most 120 per field, most relevant first, and the spec's JSON schema), common real values and names from the last 14 days (framed as others' text) and the user's tools. Fields an event carries only in its history (a notification's `category` / `priority`: it is announced before its triage) are shown as unusable. The model answers with the spec as one JSON object (no forced tool use, no JSON mode); no JSON, validation errors and the budget push-back go back (up to 3 tries); a spec still over budget after them is refused (`CompileError`). `change` compiles again from the old spec plus the change (the task is kept). `create_watch` / `update_watch` are `acts_outside`: in a turn carrying others' text they ask first, since a watch acts later on its own.

The compiler prompt also says: a `semantic` question is judged from the event's fields only, so never ask about what the event does not carry (use `where` on a field that carries it, e.g. `from_email` against the user's own address, or `unsupported`); prefer the most specific event type, from the source itself (e.g. `gmail.email.received` over `phone.email.received`); never claim the user cannot be reached on a listed channel.

## Who the user is

`identity.py`, in the compiler prompt and every agent run's message: the user's name, other names and pronoun (`core.users.User`), and never another person's name for them; the user's own addresses, read from their connections as plain data (the Gmail connection's `account`, the WhatsApp account's chat id from `addons.whatsapp.client.own_chat_id`: the stored account, else asked from WAHA by `identity.learn` before a compile or an agent run, at most 2 s, kept in memory; the Telegram account's `account`), e.g. "The user's own addresses: email a@example.com, WhatsApp 15550100301@c.us, Telegram Dana (@dana)"; where a `notify` reaches them (Telegram when `telegram_chat_id` is set, plus each `@addon.channel` that `core.notify.send` delivers on, e.g. the phone); a weather tool (over web search) when the user has one. No special rules or recipients: "an email from me" is a `where` on `from_email` with the user's address, "WhatsApp me" a normal `send_whatsapp_message` to their own chat id, asking first like any send. Agent runs also get the user's places (Home first, rough coordinates).

## Interest

`interest.py`: after any change to the user's watches (`store.on_change`: create, change, pause, resume, delete, expire, undo) and at start-up (`hooks.hint_interest`), `core.events.set_interest(user.id, "homeassistant.state.changed", "entity_id", values)` with `spec.pinned_values` over the active watches: the union of `eq` / `in` values on that field; None when any trigger on the type pins none; `[]` when none listens. Skipped while `core.events` has no `set_interest`.

## Trace

`watch_trace` (`migrations/m0002_trace.py`, `trace.py`): per active watch, each event of a type it listens to with `{at, trigger_id, event_type, event_id, summary, data (JSON ≤ 4 KB), outcome, reason, near}`. Outcomes: `drop` (the first failing condition and the value seen: `from contains_any "x|y" ← "me"`), `during`, `outside_window`, `semantic_no` / `semantic_yes` / `semantic_failed` (the small model's reason: `watch_match` also answers `why` per question), `fired`, `cooldown`, `repeat` (the same message as an earlier fire, or an agent run that found the event nothing new), `skipped`, `unstored`, `narrowed` / `backoff` (a noisy watch's check set aside, below). `near`: at least one condition held, or it got past the filter. Past 200 rows an hour for one watch only near misses and fires are stored; the rest are counted (one `unstored` row when that watch's next hour starts). The daily prune keeps 30 days and the newest 2000 rows per watch. A deleted watch's rows stay (for undo) and age out.

## Noisy watches

`noise.py` (migration `m0004_noise`): every model check asked for a watch is counted on it (`checks`, and today's in `checks_today`; the migration backfills `checks` from the trace). A watch is **noisy** once it was checked at least 100 times with fewer than one fire per 50 checks (`noise.noisy`). The check that makes it noisy works out, once, what to narrow it to: its own words (its triggers' keywords, its semantic questions, its title and the request, generic words such as "message", "when", "tell me" left out; at most 12) and the sources (`spec.source_of`: sender, counterparty, …) of the events it fired on; kept in `watches.noise` (`narrowed`). Then, before the model is asked about an event and cheapest first: an event with none of those words and from none of those sources is set aside (trace `narrowed`), and past 10 checks a day the rest are too (trace `backoff`). Nothing is paused or deleted: the watch's payload says it (`noise`: "Checked 680 times, fired 3", the words, a suggestion to narrow it in words), and the user turns the narrowing off or on (`PATCH {auto_narrow}`, kept as `noise.auto`; on by default). Changing the watch (`PATCH {spec}` or `{change}`) starts the count again (the `auto` choice stays). The web and the phone show it in the watch's detail, with "Check everything" / "Let Dana narrow it".

## Watch this

`suggest.py`: the client names one of the user's events by type and id (`POST /api/watches/suggest {event_type, id}`: an Inbox notification or email, a call, …); the add-on that declares the type looks it up (`EventType.lookup(user, id)` → its data as emitted, for that user only; the phone's notifications, emails and calls, Gmail's emails, money's transactions). One `watch_suggest` call (balanced profile: the compiler's instructions and catalog, the event framed as untrusted) proposes 2–3 follow-ups from its real fields ("tell me when this order arrives", "remind me to call back tonight if they don't call again"). Each is validated and budget-checked (invalid or over budget: dropped), then stored **paused** with `spec.suggestion` (the batch) and `spec.from_event`; the answer carries each with its dry run. Paused proposals are hidden from `GET /api/watches` and `list_watches`; `PATCH {status: "active"}` turns one on (the mark goes, it is listed); the rest are deleted after 24 h (the daily prune). 404 for an id that is not the user's, 400 for a type with no lookup. The web: "Watch this" on an Inbox / Board notification's detail and a call's detail (when the user has the add-on) opens the Watches page with `{watch_this: {event_type, id, label}}`, which shows the proposals with their counts and a Turn on each. Payload: `tests/fixtures/watch_suggest_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_watch_followups`).

## Repeated asks

`offers.py`, a daily job (04:20, no model): the user's own messages to Dana of the last 14 days (the shared thread, and their sessions' user messages dated by the session) reduced to content words (case, numbers, common English and Hebrew words and Hebrew one-letter prefixes left out), grouped by word overlap (at least 2 shared words and half the shorter ask's). A group asked on at least 3 different days within 2 h of its usual time of day (the day starts at 04:00, so 23:50 and 00:20 are close) is a repeated ask; one asked at any hour is a command and is not offered. The user is offered it **once**, as a Now card (`watchoffer:<id>`, "Make it standing" / "No thanks"): a repeating watch at the median hour (weekly when every ask fell on one weekday, every work day when all on work days, else daily) whose request is their latest ask as written, so the format they dictated is kept ("Every day at 08:00: send me the news summary in three bullets"). One offer waits at a time; an intent already offered (whatever the answer) is not offered again. `watch_offers` keeps each with the answer: accepted makes the watch through the compiler (accepted again later turns the same watch back on), declined pauses it. Every answer stays listed ("Asked often" on the Watches page) and can be changed.

## The briefing

`@addon.briefing("watches")`: the watches that fired in the 24 h before it, the ones whose action waits for the user's OK (held), and the ones whose window ends today with a deadline action. Points lead with what waits ("Waiting for your OK: …"); nothing when none of that happened.

## Tools

`create_watch(request)`, `list_watches(include_closed)`, `update_watch(watch_id, change)`, `pause_watch`, `resume_watch`, `delete_watch` — every write with Undo; results say what was understood (each trigger in words) and what cannot be done (`unsupported`).

Another add-on makes a watch from a spec it built through the provider key `watch_create` (`hooks.provide_watch_create(user, spec, request, status="active" | "paused")` → the watch id, or None when the spec is refused): validated and saved like a compiled one, so the user sees, pauses, edits and deletes it on the Watches page. The money add-on's default watches are made this way (`docs/money.md`, "Money events").

**Connected apps** (`connector.md`): `list_watch_rules` (`list_watches`, a read), `pause_watch_rule` / `resume_watch_rule` (`pause_watch` / `resume_watch`, changes) and `add_watch_rule` (`create_watch`): it acts outside Dana, so it is held for the user's approval unless they let that app run it without asking. `update_watch` and `delete_watch` are not marked.

## API

All need the addon (403 `not_connected`); another user's watch id answers 404 like a missing one. Payloads: `tests/fixtures/watches_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_watches`).

- `GET /api/watches` → `{watches: [Watch]}` (proposals not turned on left out); Watch = `{id, title, kind, status, request, spec, created_at, window: {start, end}, fires_count, last_fired_at, next_time, task_id, load, checks, noise}`; `noise` = `{checks, fires, noisy, auto, narrowed: {words, sources, at} | null, backed_off, suggestion}` ("Noisy watches").
- `GET /api/watches/{id}` → `{watch, fires: [{id, at, trigger_id, event_type, event, actions}]}` (newest first, 50).
- `GET /api/watches/{id}/trace?limit=&outcome=all|near|<outcome>` → `{trace: [{id, at, trigger_id, event_type, event_id, summary, outcome, reason, near, data}], unstored}` (newest first, limit ≤ 500, default 100; `unstored`: this hour's checks over the cap). The Watching page shows it as "Recent checks", grouped by outcome (the event data expandable).
- `POST /api/watches {text, status?}` → 201 `{watch}`; 400 `{error: "invalid", errors}` (when the compiler gives up, `errors` is one plain sentence, `CompileError.MESSAGE`: "Dana couldn't turn that into a watch. Try saying what to watch for and when to tell you."; what the model got wrong is logged, never shown; the same for a change and an accepted offer, and on Now's offer card). `status: "paused"` stores it off (the phone tries a new watch on past days before turning it on).
- `PATCH /api/watches/{id}` `{spec}` | `{status: active|paused}` | `{change}` | `{auto_narrow: bool}` → `{watch}`; 400 as above (an over-budget spec included).
- `DELETE /api/watches/{id}` → `{ok, undo_id}` (`POST /api/undo/{id}` brings it back with its fires).
- `POST /api/watches/dry-run {spec, days}` → `{triggers: {id: {matches, per_day, over_budget, sample}}}` (sample: the last 20; answers for an over-budget spec too).
- `POST /api/watches/suggest {event_type, id}` → `{event: {event_type, id, summary}, suggestions: [{watch, dry_run: {trigger id: {matches, per_day}}}]}` ("Watch this"; 404 not the user's event, 400 a type with no lookup).
- `GET /api/watches/offers` → `{offers: [{id, title, request, hour, times, examples, status, watch_id, created_at, decided_at}]}` (newest first; status `offered | accepted | declined`); `PATCH /api/watches/offers/{id} {status}` → `{offer}`.
- `GET /api/watches/catalog` → `{event_types: [{name, about, fields}], ops, action_types, tools}`.
- `GET /api/watches/pipeline` → `{stats: {since, events_in, by_type, filter_pass, semantic_checks, semantic_yes, fires, actions, avg_filter_us, cost_usd, clock}, recent (last 100), watches_active, triggers_active}`; `GET /api/watches/pipeline/stream` → SSE, one `data: <PipelineEvent>` per step, a comment every 20 s.

## Pipeline

In memory per user since the server started (`pipeline.py`: the last 200 steps, counters, subscriber queues). PipelineEvent = `{seq, at, stage, event_type, event_id, summary, watch_id, watch_title, trigger_id, result, candidates, us, cost_usd, action_type}` (`action_type` on `action` steps; `clock` in the stats counts `time` and `deadline` steps). One event: `event` → `filter` (pass/drop, `candidates`, `us`; a drop of one candidate says why) → per semantic trigger `semantic` (yes/no/failed, its share of the estimated cost) → per fire `fire` → per action `action` (done/held/failed; later `nothing_new` for an agent run that found the event a copy, or `failed` for one that never got its turn). Time: `time` → `fire` → `action`; `deadline`.

## The web page

**Watching** (`web/watches.js`, `web/watches-core.js` — the pure part, `DanaWatchesCore`, tested by
`tests/test_web_watches.mjs` — and `web/watches.css`; built on the shell's components, `docs/web-design.md`). Two
views under the place header, a segmented control: **Watches** and **Live**.

- **New watch**: one input, "What should Dana watch for?". Its words go to `POST /api/watches {text, status:
  "paused"}`; the answer opens as a preview: what Dana understood as a step line, **On past days** (a dry run over
  the last two weeks, `POST dry-run`, with the latest matches), then **Turn on** (`PATCH {status: "active"}`, the
  region's one filled button) or **Discard** (`DELETE`, with Undo). The compiler's refusal shows in words under
  the input. Left as it is, the watch stays listed under Paused.
- **The list**: sections of joined rows — Reminders (next first), Watches, Paused, Done and expired, then Asked
  often (the offers, each answer changeable from its "⋯"). A row: the first trigger's source as the lead icon, the
  title (its own direction), one line of what it does in words (`rowLine`: "WhatsApp from Gal · AI check · Agent
  asks first"), the next or last time (`rowWhen`) and the **On / Paused switch** (`role="switch"`, `PATCH
  {status}`); the row opens the watch. Search appears from seven watches. Nothing watched: one sentence and three
  example asks as rows that fill the input.
- **A watch** opens beside the list from 901 px (with nothing open, the list takes the centre column) and as its
  own page with a page header and back below. It shows what the user said, the switch with "Watching since 3 Dec ·
  fired 4 times · last 2 h ago" (`detailLine`), **What it does** — the circuit as a labelled step line (`steps`:
  When → Rule → AI check → Then, and "If nothing happens by the end" when there are deadline actions; each step a
  small node with its words; the window and how often under it) — **Change it in words** (`PATCH {change}`),
  **What it did** (the fires, an action waiting for the user in warm, a failed one in the error colour, "Open
  chat" for an agent's run), **Recent checks** grouped by outcome (`checkGroups`: Fired, Couldn't check, Held back,
  Didn't match folded to the latest three), **Edit the details** (folded: the full editor of the spec with its
  live dry run and the save bar) and Delete (also in the header's "⋯", with Undo).
- **Live**: the pipeline drawn as it works (sources → Filter → AI check → Fire → the actions, a dot per step of
  the stream, counters on the nodes) and the feed of the latest steps in words; the feed moves under the diagram
  when the place is narrower than about 1040 px. Nothing moves while the view is hidden or motion is reduced.
- Hebrew titles and words keep their own direction (`dir="auto"`); names inside English sentences and quotes are
  isolated (`<bdi>`), so the chrome never mirrors. `opens: ["watch"]`: a Now card or link with a watch id opens it.
