# Jobs

A **job** is something Dana takes care of for the user over days, until it is done: "get the dishwasher
fixed", "get the ₪89 back from the internet company", "find Maya a birthday gift and have it here by
Thursday", "renew the car insurance". It is not a reminder (the user does it), not a watch (one rule: when X,
do Y) and not a project (a topic the user keeps notes in). A job has a goal and Dana drives it: it does what it
can with its tools, asks the user for decisions, waits for other people and for things to happen, looks again
when it said it would, and closes the job with what came of it.

The user sees every job in one place ("Dana is on it" on Now, the Jobs page), always knows in one line where
it stands, what happens next and what Dana needs from them, can tell Dana something about it, and can stop it.
A job is one person's (shared jobs are later work, through `core/addons/sharing.py`).

Code: `addons/jobs/` (on by default; needs `watches`), plus the small core pieces named below. Tests: `bin/test
test_jobs`, `bin/test test_web_jobs`, Android `JobsContractTest`. Shared payloads: `tests/fixtures/jobs_web.json`.

## The design in six rules

1. **A job is a conversation with a card on top.** Each job has its own session `job-<id>`, made when the job
   is (title `💼 <title>`, context `{"kind": "job", "ref_id": "<id>"}`), where Dana works on it. Its prompt is
   rebuilt on every turn (`@addon.context("job")`) from the job's row. The card (title, state line, chip, next
   step, Dana's question) is what the user reads; the conversation is there for the detail.
2. **Dana only works when something wakes the job.** It never runs in a loop. It wakes when it starts, when
   the time Dana set comes (`check_at`), when something it waits for happens or its deadline passes (a watch
   bound to the job), the day before the job is due, and when the user tells it something. Each wake is one
   agent run in the job's session.
3. **Every run ends with the card updated.** The run calls `update_job` with the state line, the next step and
   when Dana will look again (a time, or something it waits for), or closes the job. The jobs tick (30 s)
   keeps the invariant even across restarts and crashes: an active job with nothing that will wake it gets a
   check tomorrow at 09:00.
4. **The user hears only news.** A run's reply is the job's news. When nothing changed that the user should
   know, the reply is `NOTHING_NEW` and the run is silent. News and decisions reach the user as Dana's usual
   follow-up push (`dana_reply`), which opens the job; decisions are also cards in Now's "Needs you".
5. **A job never acts unasked.** Every job turn counts as one that read others' text (its goal and notes may
   have come from a message), so every tool that reaches other people or the world (`acts_outside`: a send, a
   payment, an invitation) asks first, whatever started the turn. Changes that stay in the user's own accounts
   (an event without guests in their calendar, a task) are made without asking and show in the timeline and in
   "What Dana did", like in a chat. (Earned autonomy is later work.)
6. **Every run in a job's session is the job's.** Whatever starts it (a wake, the user answering an approval
   from a push, the phone or Now, a reply to a push, a message typed in the job's chat), the run is attributed
   to the job in "What Dana did", its push opens the job, and the jobs add-on handles its end.

## What a job holds

Table `jobs` (`addons/jobs/migrations/m0001_jobs.py`; rows are the user's own):

| Column | What |
|---|---|
| `id` | integer |
| `title` | short, sentence case, the thing not the activity: "Dishwasher repair", "Internet bill refund" (≤ 60) |
| `goal` | what done means and what Dana was told (people, numbers, constraints), plain text, ≤ 4000; Dana adds new constraints to it |
| `state` | one line, where it stands: "Noam comes Thursday 10:00–12:00, about ₪350." (≤ 200) |
| `status` | `active` · `done` · `stopped` |
| `waiting_on` | `""` · `you` (Dana needs the user) · `them` (someone else must act) |
| `ask` | with `waiting_on: you`: what Dana needs, as a question (≤ 200): "Which day suits you, Thursday or Friday?" |
| `next_text`, `next_when` | the next step in words and when (local ISO, optional): "Check with Noam if he hasn't confirmed" |
| `check_at`, `check_why` | when Dana looks again on its own, and why |
| `due` | optional local date or date-time the job must be done by ("by Thursday") |
| `outcome` | when closed: what came of it, one or two sentences |
| `session_id` | `job-<id>` |
| `wakes_json` | wakes waiting for the job to be free: `[{kind, why, at}]`, deduplicated by kind + why, at most 10 |
| `runs_day`, `runs_count` | today's background run count |
| `needs_since`, `nudged_at` | when the job started needing the user (for the one nudge) |
| `created_at`, `updated_at`, `closed_at` | UTC ISO |

`job_steps`: the job's own log `{id, job_id, user_id, at, kind, text, run_id}`; `kind`:

- `note`: what Dana learned or decided (`update_job(done=[…])`): "Found the model number in a receipt from
  March 2023". Tool actions are never written here; they come from "What Dana did".
- `reply`: what Dana told the user (a run's reply that was not `NOTHING_NEW`).
- `you`: what the user told the job (the job page's box, `tell_job`, a message typed in the job's chat).
- `event`: what woke it ("Noam replied on WhatsApp", "No payment by Thursday 20:00").
- `start`, `done`, `stopped`, `reopened`, `stuck`: the job's own changes.

`job_waits`: what the job waits for, each a watch the job owns: `{id, job_id, user_id, watch_id, condition,
until, status: waiting · happened · missed · cancelled · paused, created_at, closed_at}`.

**The timeline** clients show is `job_steps` merged with the user's "What Dana did" rows whose why is this job
(`why.kind` `jobs`, `why.ref` the job id: every write a job run made and every approval it asked, with its
outcome and its undo id while valid), newest first.

## Core pieces (small, generic)

1. **Session owners** (`core/addons`: `@addon.sessions(prefix)` → `SessionOwner`): an add-on owns the
   sessions whose id starts with `prefix` (`job-`). Core asks it:
   - `why(user, session_id) -> Why`: the action log's why for every run in the session (`action_log.chat_why`
     and resumes use it), so approvals, resumed calls and typed messages are attributed to the job.
   - `push(user, run, data) -> data | None`: the follow-up push's payload for a run in the session (`open`,
     `title`; `None`: send nothing). Core's `followup` calls it before sending; runs in owned sessions always
     start with `follow_up=True`, so core's rules (a run a client followed to its end is not pushed; the 3 s
     grace) hold. A newer run hides the push only when the user started it (`Run.user_started`: a typed
     message, an answer, a tell or "Check now" started at once); a run started from the job's queue never
     does, so news is never lost to the next wake.
   - `finished(user, run)` (async): after every run in the session ends, whoever started it
     (`runs.add_finish_listener`).
   - `before_message(user, session_id, text)`: before a user's own message starts a run in the session (core's
     `start_agent_task` for a typed message; once, after the speech check let it through: a spoken message
     dropped as not meant for Dana changes nothing, "Run it anyway" records it once), so a job can record a
     `you` line and decline a prompt left open (answered `no_answer`, as the shared thread does).
   - `gone(user, session_id)`: words when the session's item no longer exists ("This job was deleted."), else
     None. Nothing starts in such a session (`start_agent_task`, the resumes, `followup.reply`: a stale push's
     reply token, a chat left open on `job-<id>`) — `session_runner.SessionGone`, answered 409 `session_gone`
     with the words — so a deleted job's session never comes back as a chat.
   - `protected`: `DELETE /api/sessions/<id>` answers 400 while the item exists (deleting the job deletes its
     session).
   - `tools`: the add-on's tools are loaded from the first turn in its sessions (no `use_tools` step).
   - `trusts_own_tools`: in its sessions the add-on's own `acts_outside` tools don't ask just because the turn
     read others' text (`update_job` in the job's own chat changes only that job); elsewhere they ask as usual.
   - `now`: false → `now._approval_items` leaves those sessions out (the add-on shows their decisions itself).
2. **A purpose for agent runs**: `start_agent_task(…, purpose="chat")` / `start_resume_task(…, purpose=…)`
   reach `agent.run` and its model calls (usage per purpose), and a background purpose's run checks
   `budget.holds(purpose)` before it starts (`budget.Paused`: the caller keeps the wake). Jobs use
   `LlmJob("balanced", "Jobs", background=True)` key `job_work` for wakes; watches' declared `watch_agent`
   is wired the same way. A run the user started (a typed message, an approval) keeps `chat`.
3. **Action log why kind `jobs`** (`WHY_KINDS`; the web "What Dana did" and Android's list show
   `"Job · <title>"`), and `entries(…, why_ref=)` to read one job's rows.
4. **`open` in pushes**: `dana_reply`'s `open` (a Dana path) is what clients open: the web push (`webpush.py`
   url, `notifications.js`) and the phone (`DanaConversation.kt` → `openPath`) open the job for `/jobs/<id>`,
   the chat for `/chat/<id>` as now.

## Waking

`addons/jobs/runner.py`. A wake is `{kind, why, event?}`: `start`, `check` (its `check_at` came), `wait` (a
bound watch fired; `event` its data), `deadline` (a wait's `until` passed), `due` (the job is due tomorrow),
`user` (the user told it something), `reopen`.

`runner.wake(user, job_id, kind, why, event=None, by_user=False)` (sync: no `await` anywhere between the
check and the start; returns the run started or None; the only way a job runs on its own):

- **Free**: no run active in `job-<id>` and no prompt open there → start one run now (no `await` between the
  check and `start_agent_task`; `SessionBusyError` → queue). Not free → queue in `wakes_json`, except:
  - `wait`, `deadline` and `user` wakes **decline an open prompt** (the approval or choice was asked before
    this news: the pending call is answered "denied" with the result "Not done: <why> came in first", a
    `note` says so) and then run. `check` and `due` wakes wait.
- **The message** (one run, every queued wake in it):

  ```
  [Job wake] <why, one line per wake>        ← "It is Wednesday 19:00: see if Noam confirmed"
  <each wait's event, framed with core.text.untrusted>
  Work on the job now. Call update_job before you finish. Reply NOTHING_NEW when there is no news for the user.
  ```

  started with `start_agent_task(user, "job-<id>", text, device="jobs", purpose="job_work")`, the model
  `balanced` (sessions keep no model pick of their own, so a job's chat has none to honour).
- **Caps and the budget** (background wakes only; `user` wakes and the ones the user asked for, `start` and
  "Check now", are never capped and run inside `budget.user_started()`): `JOBS_RUNS_PER_DAY` (12) per job and
  `JOBS_USER_RUNS_PER_DAY` (40) per user per local day, and `budget.holds("job_work")` (the month's budget
  spent). Checked before anything else: past a cap or while the budget holds, the wake is queued as it is (an
  open prompt stays open) and the job's background runs wait until 08:00 the next day (`held_until`), with
  one `note` per day ("Paused until tomorrow: Dana looked at this 12 times today" / "…: this month's model
  budget is spent"); the tick does not retry before then. Reopening a job keeps the day's counts.
- **A `check` wake clears `check_at`** when it is taken (so it can't fire twice); `check_at` must be at least
  60 minutes ahead when set by a run.

`SessionOwner.finished(user, run)` (every run in `job-<id>`):

- Reads the final reply with watches' `actions.nothing_new` parser: `NOTHING_NEW` → nothing is pushed (the
  owner's `push` returns `None`), the reason is kept as a `note` step ("Looked again, nothing new: <why>"); otherwise the reply is a `reply`
  step and the push goes out with `open: "/jobs/<id>"`, `title`: the job's title.
- A run that ended waiting on an approval or a choice: the job needs the user (`needs_since`); the push is
  core's approval / selection push, opening the job.
- A failed run: a `stuck` step ("Dana got stuck: <short error>"), `waiting_on: you`, `ask`: "Tell Dana how
  to go on". No retries.
- A run that ends normally clears a "stuck" need an earlier failed run left (`ask` "Tell Dana how to go on").
- A prompt the run left on a job closed meanwhile is declined.
- Then the queued wakes run (`drain`): when the job is free, or when a prompt is open and the queue holds news
  (`wait`, `deadline`, `user`): the prompt is declined as `wake` does, then the run goes (caps and budget
  checked first for background wakes).
- Its push (core's): news, the approval or choice, or "<title> got stuck: <why>" (`kind` `error`: the run
  failed or reported an error without answering; `steps`: it ran out of steps, even though the job already
  closed that prompt), always opening the job.

**The tick** (`@addon.job(every=30 s)`, per user; each job read again before it is handled, since an earlier
job's nudge awaited): runs due `check_at`s and `due` wakes (due − 1 day, once),
drains queues of free jobs, and enforces the invariant: an active job with no `check_at`, no open wait, no
open prompt, no active run and nothing queued gets `check_at` tomorrow 09:00 and a `note` "Dana didn't say
when to look again". It also reconciles waits (a wait whose watch was deleted, paused in Watching, or closed
without waking the job becomes `cancelled`, with a note, and the invariant takes over) and sends the **one nudge**: a job that has
needed the user for 48 hours gets one push "<title> is waiting for you: <ask or the approval's question>"
(`nudged_at`; a new need resets it).

## Waits (watches bound to a job)

`update_job(wait_for=[{condition, until?}])` adds waits (at most 8 open per job; `addons/jobs/waits.py`):

1. `addons.watches.compiler.compile_request(user, condition)` compiles the words as any watch request ("Noam
   replies on WhatsApp", "a payment of about ₪350 shows up", "an email from the provider's billing team"). A
   `CompileError` is the tool's result in words (the run can rephrase, or use `check_at`).
   A wait on a web page (`pages.md`) is added only when the user wrote its address in the job's chat: an address the
   job met in a message or found is answered with a sentence that tells the run to ask the user for it. A page that
   can't be read is answered in words too.
2. The spec's actions are replaced: `on_match` and `on_deadline` = `[{"type": "job", "job_id": <id>}]`,
   `repeat: once`, `window_end` = `until`, else 14 days; title `"<job title>: <condition>"`. Saved with
   `watches.service.save_new`. It shows in Watching with "Part of the job <title>" (`watch.job: {id, title}`)
   that opens the job.
3. **Watches' action type `job`** (`spec.py`, `actions.py`): never offered to the compiler or the spec editor
   (not in `compiler.schema()` nor the catalog); `service` refuses it unless the jobs add-on is on and the job is
   the user's. When it fires, watches calls `await registry.answer("job_wake", user, job_id, watch_id, kind,
   event)` (`kind` `wait` / `deadline`); no answer (the add-on off, the job closed) → the action is `skipped`.
4. The wait becomes `happened` / `missed`, an `event` step says what happened, and the job wakes: the wake's
   why is the condition only ("Happened: Noam replies on WhatsApp"); what the watch saw (others' words) goes
   in the wake's `event`, framed with `core.text.untrusted`.
5. Closing a job **pauses** its open waits whose watch is active (watches `paused`, waits `paused`); reopening
   resumes only those (still in their window; a watch the user resumed meanwhile goes on). Deleting the job
   deletes them. `update_job(cancel_waits=[ids])` and `DELETE
   /api/jobs/{id}/waits/{wait_id}` cancel one (its watch deleted).

## Tools

`addons/jobs/tools.py`. In a job's own session the job is implied and only that job can be changed; elsewhere
`job` names it (id or title).

| Tool | Flags | What |
|---|---|---|
| `start_job(title, goal, due?)` | `is_write` (not `acts_outside`: starting a job reaches no one, and asking first made the user say yes twice; every act of the job asks by itself), `wary=True`: asks first in a turn that reads others' words, earlier turns included (server/docs/agent-actions.md). A job whose goal is a connected app's words (the turn read them and the user did not type the goal: `core.authorship.writer`) is that app's work on every run, whoever wakes it (its session's `for_app`: the app's tools only, untrusted, approvals on the card only, its model steps counted against the app) | Makes the job and its session, logs `start`, wakes it; answers "Started the job "<title>". I'll work on it in the background and tell you when I need you." Refused inside a job's session. At most 30 active jobs. |
| `list_jobs(include_closed?)` | read, `untrusted_result` | Active jobs (and the last 10 closed): id, title, chip, state, ask, next, due; framed with `core.text.untrusted` (a job may hold others' words). |
| `get_job(job)` | read, `untrusted_result` | One job in full, with the timeline's last 20 lines; framed the same way. |
| `update_job(job?, title?, goal?, state?, done?, next?, check_at?, check_why?, waiting_on?, ask?, wait_for?, cancel_waits?, due?, close?)` | `is_write`, `acts_outside`, `wary` (asks in an ordinary chat that read others' text, earlier turns included; never in the job's own chat) | Changes only what it is given; the arguments' types are checked first (`next` and `close` objects, `close.status` done or stopped; nothing changes when they are wrong); a closed job is never changed nor reopened (refused in words; reopening is the user's: `tell_job`, the page, Undo); `done` lines become `note`s; `next` `{text, when?}`; `check_at` local `YYYY-MM-DDTHH:MM`, ≥ 60 min ahead, ≤ 60 days, `""` clears (a `null` is "not given"); `waiting_on: you` needs `ask`; `close {status: done · stopped, outcome}`. Its result lists what changed and warns when the job is left with nothing to wake it. |
| `tell_job(job, text)` | `is_write`, `acts_outside`, `wary` (in a chat that read others' text, earlier turns included, it asks first: "the user said" must be the user's) | From any chat: what the user said goes to the job (a `you` line) and wakes it (`user`); a closed job reopens. |

**Prompt parts**: a `routing_heading` + `routing` part: use `start_job` when the user asks Dana to take care of
something that needs several steps or waiting for others over days ("get X fixed", "get my money back", "find
and book…", "handle…", "sort out…"); not for a reminder (`add_task`), a rule (`create_watch`), something done
in this turn, or a topic to keep notes on (projects). When a request is a job the user did not hand over,
offer: "Want me to take this on as a job?". Put everything the conversation knows (names, numbers, phone
numbers, constraints, the deadline) in `goal` / `due`. A `guides` part: when the user says something about an
active job in another chat ("Noam said Thursday is fine"), pass it with `tell_job`.

**The job's own prompt** (`@addon.context("job")` + `@addon.context_card("job")`, `addons/jobs/context.py`):
the date and time; the job's title, status, due; and, framed with `core.text.untrusted("job", …)` because it
may hold others' words, its goal, state, ask, next, check, open waits and the timeline's last 30 lines. Then:

The rules are `RULES` in `addons/jobs/context.py`, word for word; in short: move the job forward with your
tools; anything that sends, pays or books asks, written in full; read the whole conversation (the user's own
messages too) before writing to someone; call `update_job` in its own step before a tool that asks (a tool
that asks ends the turn) and again before finishing (`state`, `next`, `check_at` / `wait_for`, `waiting_on`,
`ask`, `done`); look for visits, payments, refunds and deliveries yourself (money's `search_transactions`, mail) before asking
the user, and `wait_for` a payment as soon as one is expected; close with an `outcome`, or `stopped` with why, never because the user hasn't answered (no `check_at` just to ask again: the 48 h nudge is Dana's); never
`wait_for` the user's own answer; reply in the user's language, news first; asking again or "still waiting" is
`NOTHING_NEW`; never make up facts; in the job's chat never start another job. `update_job` also takes `next`
as plain words (its text) and reads a quoted or "none" `waiting_on` as nobody, since models write both.

## Routes

All need the API token and the add-on (403 `not_connected`); another user's job is 404.

- `GET /api/jobs` → `{jobs: [JobCard], closed: [JobCard], counts: {active, needs_you}, offers}`: active jobs
  (needing the user first, then the nearest due, then the most recently updated); `closed`: the last 20;
  `offers` = `{on, paused_until, declined: [{id, title}]}` ("I can take this one").
- `POST /api/jobs/offers {resume: true}` | `{again: <offer id>}` → `{offers}`: ends the pause, or lets Dana offer
  a task the user said no to (404: not a no of theirs).
- `GET /api/jobs/{id}` → `{job: Job}`.
- `POST /api/jobs {request, due?}` → 201 `{job: Job}`: a job from the user's own words ("New job"); title =
  the request's first line cut to 60 until the first run renames it; `goal` = the request; 409 `too_many`.
- `PATCH /api/jobs/{id} {title?, goal?, due?}` → `{job}`.
- `POST /api/jobs/{id}/tell {text}` → `{job, run_id, session_id}`: a `you` line and a `user` wake (`run_id`
  null when queued). The client follows the run with `GET /api/sessions/job-<id>/stream` (the web and the
  phone both), so a reply it showed is not pushed.
- `POST /api/jobs/{id}/answer {action: "approve" | "deny" | "select", call_id, selected?}` → `{job, run_id}`:
  answers the job's open prompt (`followup.answer` / the selection resume; 409 `gone` when it was answered
  elsewhere).
- `POST /api/jobs/{id}/act {action}` → `{job, undo_id?}`: `done` (outcome "Closed by you"), `stop`, `reopen`,
  `check_now` (a `check` wake now; 409 `busy` while a run is active, 409 `prompt_open` "Answer Dana's question
  first." while Dana waits for an answer). `done` / `stop` cancel a run going in the job's session (it must not
  undo the close) and return an undo that reopens it.
- `DELETE /api/jobs/{id}`: a closed job, its session, steps and waits' watches (active: 409 `active`).
- `DELETE /api/jobs/{id}/waits/{wait_id}`: cancels one wait.

### JobCard

```json
{"id": 12, "title": "Dishwasher repair", "state": "Noam comes Thursday 10:00–12:00, about ₪350.",
 "status": "active", "chip": {"label": "Needs you", "tone": "needs"}, "waiting_on": "you",
 "ask": "", "running": false,
 "next": {"text": "Check with Noam if he hasn't confirmed", "when": "2026-12-16T19:00:00+02:00", "when_label": "Wed 19:00"},
 "due": null, "due_label": "", "outcome": "", "closed_at": null, "closed_label": "",
 "updated_at": "2026-12-14T12:10:00Z", "open": "/jobs/12"}
```

- `chip` (clients show it as is), tones `needs` · `working` · `waiting` · `ok` · `done` · `stopped`:
  "Needs you" (a prompt is open in its session, or `waiting_on` is `you`), "Working" (a run is active),
  "Waiting" (`waiting_on` `them`), "On track" (else), "Done", "Stopped".
- `next`: the job's next step; without one, the earliest of its check (text = `check_why`) and its open
  waits' deadlines (text "Waiting: <condition>", the condition bidi-isolated); null when nothing.
- `*_label`: the time in the user's words ("Today 16:00", "Tomorrow 09:00", "Wed 19:00", "17 Mar").

### Job

A JobCard plus `goal`, `session_id`, `created_at`, and:

```json
{"check": {"at": "…", "at_label": "Wed 19:00", "why": "See if Noam confirmed"} | null,
 "waits": [{"id": 3, "condition": "Noam replies on WhatsApp", "until": "…", "until_label": "Wed 19:00",
            "status": "waiting", "open": "/watching/41"}],
 "pending": {"kind": "approval" | "selection", "call_id": "…", "question": "…", "card": {…approval_text…} | null,
             "options": ["…"], "multiple": false} | null,
 "timeline": [Step]}
```

`Step`: `{"id": "s:41" | "a:<action log id>", "at": "…", "at_label": "Mon 14:02", "kind": "note" | "reply" |
"you" | "event" | "start" | "done" | "stopped" | "reopened" | "stuck" | "action" | "approval", "text": "…",
"detail": "…", "outcome": "" | "done" | "failed" | "asked" | "approved" | "denied" | "no_answer",
"undo_id": "…" | null}`, newest first, at most 100.

## Now

- **Needs you**: the jobs add-on's `@addon.now_cards`: one card per job that needs the user (`kind` `job`, id
  `job:<id>`, `source` "Job · <title>", ref `{type: "job", id}`): an open approval as the approval card it is
  (`title` the question, the message as a `text` block, primary "Send"/the card's verb → approve, secondary
  "Don't send" → deny, "Open job"); an open choice → "Open job"; `waiting_on: you` → `title` the ask, primary
  "Answer" (opens the job with the box focused). Answered with `@addon.now_action("job")`. Job sessions are left
  out of core's approval card (`SessionOwner.now = False`), so nothing shows twice.
- **Dana is on it**: a section drawn by the clients from `GET /api/jobs` (fetched and refreshed with Now) when
  there is an active job: "Dana is on it" with the count, one row per active job (at most 5, then "All jobs ·
  N"): title, the state line (1 line, supporting), the chip at the end; a tap opens the job. Placed after Needs
  you (the web: before Home; Android: after Needs in one column, in the left column after Needs in two).

## I can take this one

`offers.py`: once a day at most (10:30), Dana may offer to take one of the user's open tasks. The offer is a card on
Now that waits (`joboffer:<id>`, `can_wait`), never a push: "I can take this one: <task>", what she would do first,
what she needs, **Yes** / **Not this one**. The add-on's setting "Offer to take tasks" (on) turns it off.

- **Code decides whether to ask at all**: the setting, no pause, no offer still open, a free job slot, fewer than
  three cards asking on Now, the budget. Any of these: no call that day.
- **One fast call** (`job_offer`) reads at most 30 of the user's own open tasks (the tasks add-on's `open_tasks`
  provider, most recently touched first), framed as others' text: a task may come from a message. Next to them a
  list made in code of what Dana can do for this user: each add-on that gives her a tool, in its own words. Left
  out: tasks offered before, and tasks whose text a connected app or a conversation about others' messages wrote
  (a job in those words could use none of the user's tools).
- **Code checks the answer** (`_checked`): a task from the list it was shown, confidence 0.8 or more, a first step
  of one line without a link, address or long number, and a plain "no" to each of: only physical, theirs alone to
  decide, costs money. Anything else, or a call that failed: no offer. It is not tried again that day.
- **A yes counts for the task that was offered.** When its title or notes say something else since (`task_text`, a hash
  taken with the offer), or a connected app or a conversation about others' messages wrote in it, the card goes, and a yes
  that comes anyway makes no job: it says why and the offer is taken back. A job's goal is the user's own words; an app must
  not write them between the offer and the yes.
- **Yes** makes the job from the task (its text is the goal, so it is framed in every run and rule 5 holds) and
  starts it. When that job is closed **done**, the tasks add-on asks "Done? <task>" (`task_looks_done`; its own card,
  nothing is completed by itself); reopened, the question goes (`task_not_done`). A stopped job asks nothing.
- **No** is for good for that task. Three in a row pause the offers for a month. An offer nobody answers goes away
  after three days and its task may come back after 30.
- The Jobs page lists the noes and the pause; each can be taken back.

Tables (`m0002_offers`, `m0003_offer_text`): `job_offers` (one row per task: `open | accepted | declined | lapsed`, and its `job_id`),
`job_offer_pause`. Turning the add-on off deletes the offer that waits; the noes stay. Tests: `bin/test test_job_offers`.

## The Jobs page

Web: the add-on's page `jobs` (`Page("jobs", nav=Nav("Jobs", icon="briefcase", order=22, text=…))`, `addons/jobs/web/`;
`/jobs/<id>` opens the page with the id: `app-panels.js` `routeOf` takes a path's second part as the page's
argument). Android: a native screen (route `jobs`, `jobs/<id>`), reached from Now, More and pushes.

- **List**: active jobs (the Now rows), then "Closed" (title, outcome, `closed_label`). A filled "New job"
  opens one box "What should Dana take care of?" (placeholder "Get the dishwasher fixed. Noam the technician
  needs the model number.") and an optional "By when" date → `POST /api/jobs` → the job. Empty: "Ask Dana to
  take care of something that takes a few days, like getting a repair done or a refund back." and the button.
  Last on the web, when there is anything to change: "Tasks Dana offered to take" ("I can take this one").
- **A job**:
  1. Title, chip, due; the state line under it, large: the answer to "where is this?".
  2. **Needs you** (when `pending` or `waiting_on: you`): the approval as its card (question, the message in
     full, to whom) with Approve (filled) / Deny; a choice's options; or the `ask` with the box below focused.
  3. **Next**: the next step with its time, "Dana looks again <at_label>: <why>", each open wait ("Waiting for
     <condition> · until <until_label>", removable).
  4. **Tell Dana about this job**: a box + send (`tell`); while a run is active the card says "Dana is working
     on it…" and the page follows the run's stream and refreshes when it ends.
  5. **Done so far** (active) / **What happened** (closed): the timeline: time, text, detail, Undo while
     `undo_id` is set; replies read as Dana's words.
  6. Footer: "Open the conversation", "Check now", "Mark done", "Stop job" (closed: "Reopen", "Delete"),
     "Edit" (title, goal, due). Done / Stop show the usual Undo toast / snackbar.
- **Paths**: `/jobs` and `/jobs/<id>` are Dana paths (pushes, live activities, answers with UI).
- Design: `docs/design.md` and the platform guides (sentence case, one filled button per region, rows keep the
  interface's left edge in any script, chips only as the server sends them).

## Elsewhere

`whats_up` lists active jobs (title, chip, state, ask) through the provider `jobs_summary`; the morning
briefing gets one line per job that needs the user; Watching shows "Part of the job <title>" on a job's waits.

## Limits

30 active jobs per user; 12 background runs per job and 40 per user per day; 10 queued wakes; 8 open waits;
`check_at` 60 minutes to 60 days ahead; one nudge per need. A user's jobs go with the user (cascade).

## Implementation notes

Where the code settles what the rules above leave open:

- The chip's order when several hold: Done / Stopped, then Working (a run is active), Needs you, Waiting,
  On track.
- Closing a job (`update_job(close=…)`, "Mark done", "Stop job") cancels a run going in its session (not the
  run closing it), declines a prompt left open, clears its check and queue, and pauses its waits; its undo
  puts the card back and resumes them. `tell` (route or `tell_job`) on a closed job reopens it first;
  `update_job` never reopens one.
- A wait's `until` may be a date (its 20:00); the watch's window starts now. A wait closed without waking
  the job is given up by the tick after 2 minutes (its last fire may still be running).
- A job's session stores the job's whole context card (`@addon.context_card("job")`: kind, ref_id, emoji,
  title, subtitle, quick prompts), like other context chats.
- `POST /api/jobs/{id}/answer` takes `selected` as option indices or labels.
- Now: an open choice is a card whose primary is "Open job" (its options as facts); at most 5 job cards.
- The nudge is a `notify` message (`data.open` `/jobs/<id>`, tag `job-<id>`); the web push opens a `notify`'s
  `data.open` when it is a safe Dana path (`webpush.dana_path`: `same_origin.local_path`, no `:` before its query).
- The web page: opening a job anew (a link, Now's "Answer", a push) starts it over even when it is on screen
  (the question's box focused); a dropped stream of a running job is followed again after 1, 2, 4 s, then the
  job is read every 15 s (`DanaJobsCore.followDelay`); a deleted job opened from "What Dana did" goes back to
  the list with "That job was deleted.".
