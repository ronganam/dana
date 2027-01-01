# Live activities

A **live activity** is something ongoing that an add-on describes in plain terms (a watched train, a coding-agent session, a watering timer) and Dana keeps current on the user's clients: the phone shows it as an Android 16 Live Update (a promoted ongoing notification with a status-bar chip, Samsung's Now Bar), the web shows it in the Live strip on top of Now, and the Omarchy bar shows the soonest one with its countdown. Add-ons never touch Android fields: they say what to show, Dana validates, stores, batches and delivers it.

Code: `core/live.py` (the API, validation, storage, pushes, the loop), `core/live_api.py` (the routes), core migration `m0011_live` (`live_activities`). Tests: `tests/test_live.py`; the wire contract is `tests/fixtures/live_web.json` (generated from `to_json`, read by the Android contract tests, `tests/test_web_live.mjs` and the Omarchy plugin's tests).

## For add-on authors

```python
from core import live

await live.start(user, addon, "watch-12", live.Activity(
    title="Departs 17:46", text="Platform 3", icon="train-front", tone="warn",
    countdown=live.Countdown(departs, "Departs"),
    actions=(live.Action("next", "Next train", kind="next"), live.Action("stop", "Stop", kind="stop")),
    choices=(live.Choice("404", live.Activity(title="Departs 17:46")), live.Choice("406", live.Activity(title="Departs 17:52"))),
    open="/israel_rail", alert="delay:4", ends_at=arrives, refresh_at=departs))
await live.update(user, addon, "watch-12", activity)            # None when it is not running
await live.end(user, addon, "watch-12", live.Final("Arrived", tone="good"))
live.get(user, addon, "watch-12")                                # the running one (a live.Current), or None
live.active(user)                                                # every running one, newest-updated first
```

`addon` is the add-on's `Addon` object; `key` is the add-on's own name for it (1–100 letters, digits, `_ . : @ -`). `start` replaces a running activity with the same key. The two hooks (`server/docs/addon-reference.md` has their full words and the showcase's example):

```python
@addon.live_refresh(every=60)          # seconds, at least 5
async def refresh(user, current: live.Current) -> live.HookResult: ...

@addon.live_action
async def act(user, current: live.Current, action: str, choice: str) -> live.HookResult: ...
```

A hook returns an `Activity` (update it), `live.END` (end it) or None (leave it). `live_refresh` is called per running activity of the add-on when it is due: at the activity's `refresh_at` when it set one later than the last call, else `every` seconds after the last call (or the start). `live_action` gets a `server` action's id (with the choice it was pressed on), `"select"` after Dana stored a new selection (with its key), or `"stop"` after Dana ended the activity (clean your own rows; the answer is ignored). Both run as the activity's user, only while the add-on is active for them; a failing or slow (30 s) one is logged and never ends the activity. Each due `live_refresh` runs as a background task of its own, never two at once for one activity, so a slow one holds up nothing else (other add-ons' refreshes, expiry, pushes).

### The activity

| Field | What |
|---|---|
| `title` | required, up to 120 characters |
| `text`, `context` | up to 240 / 120; `context` is the line under (the route, the source) |
| `icon` | one of `live.ICONS` (Lucide names the phone ships as drawables) or "" |
| `tone` | `neutral`, `good`, `warn`, `bad`, `muted` (the colour) |
| `countdown` / `since` | a timer counting down to `to` (with a `label` up to 24), or counting up; not both |
| `chip` | up to 7 characters replacing the status-bar chip's text ("3/7") |
| `progress` | `Progress(segments=(Seg(length, tone), …), points=(Point(at, tone), …), value, tracker, indeterminate, styled_by_progress)`; the total is the sum of the segment lengths (100 without segments); `value` and each point lie within it; `tracker` is an icon riding the bar |
| `actions` | up to 3 `Action(id, label, kind)`: `server` (goes to `live_action`; not called `select` or `stop`), `next` / `prev` (the next / previous choice, handled by the client), `stop` (at most one) |
| `choices` | up to 8 `Choice(key, Activity)`: alternatives (a later train); a choice's display fields override the activity's while it is selected |
| `selected` | the choice to start on ("" = the first) |
| `open` | where a tap goes: an `https://` address, or a Dana path starting with `/` naming a screen (`/<page id>` of an add-on, or a core screen such as `/now`) |
| `alert` | a key; an update alerts (sound, heads-up) only the first time each non-empty value is seen |
| `insist` | this `alert` must not be missed ("Get off next"): the phone shows it over the lock screen and buzzes until **Got it**, or until the countdown is over (at most 3 minutes); a connected watch does the same, and Got it on either stops both |
| `needs` | it asks the user something (a permission prompt): it counts among what needs them (`docs/shade.md`), as the kind `<addon>.asks` |
| `ends_at` | it expires by itself then (Dana ends it; the phone times it out) |
| `refresh_at` | when `live_refresh` should run next (not sent to clients) |

Times are aware datetimes (`core.clock.now()` based). Anything else, or more than 16 KB as JSON, raises `live.LiveError` with what is wrong.

### What Dana does for you

- **No-op updates are dropped**: an update whose wire form is unchanged bumps nothing and pushes nothing (fields clients never see, such as `refresh_at`, are still stored).
- **Batched pushes**: at most one push per user every 10 s (`LIVE_PUSH_INTERVAL`). A start, an end, a new non-empty `alert` and a selection change go at once; other changes wait and a trailing push carries the latest.
- **Expiry**: an activity whose `ends_at` passed is ended (quietly: no `live_action`).
- **Selection**: the user's choice is stored on the activity and survives updates whose choices still have that key; otherwise it falls back to the activity's `selected`, else the first choice.
- **Stop**: the user's Stop (or a `stop` action, or dismissing the notification) ends it, then `live_action` gets `"stop"`.
- **Finals**: an activity ended with a `Final` stays listed (ended) for 10 minutes so every client can show it; the phone notifies only of what it brought (`Final(news=…)`, a quiet notification: `docs/shade.md`), not that it ended, and of nothing with `Final(told=True)` (the add-on tells the user itself), and a client that lists live activities shows the final; one ended without is gone from the list at once. Dismissing a final is pushed at once so the other clients drop it too.
- **`rev` always rises**: an ended activity's row stays, hidden, for a day (`GONE_KEEP`), so a `start` under the same key carries on its `rev` rather than starting at 1 again.

## Answering a coding agent

The phone add-on's activities are the user's Claude Code and Codex sessions (`docs/notifications.md`, "Coding-agent sessions"). A session waiting on a permission prompt can be answered from any client of live activities (the phone's Live Update, the web's Live strip, the Omarchy panel): the agent goes on without anyone at the terminal.

- **The hook** (`bin/dana-agent-hook`, the agent's `PermissionRequest` hook): instead of reporting and exiting, it posts the event with the whole `tool_input` to `POST /api/agent-sessions/permission?…&wait=<s>&remember=0|1` (→ `{id, wait}`), then polls `GET /api/agent-sessions/permission/{id}?wait=25` (each call waits up to 30 s for the answer: `{decision: "allow" | "always" | "deny" | null, open}`) until it has a decision, the request closed, or `DANA_PERMISSION_WAIT` seconds passed (default 120, at most 600; 0 keeps the old report-only hook). Then it prints the agent's decision: Claude Code `{"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}` (Allow for session adds `updatedPermissions`: the event's own `permission_suggestions` with `destination: "session"`), `{"behavior": "deny", "message": …}`; Codex the same `allow` / `deny` (its hooks refuse `updatedPermissions`, so Codex never gets Allow for session). No answer in time, Dana unreachable, any error: it sends `DELETE /api/agent-sessions/permission/{id}` (best effort), prints nothing and exits 0, so the agent shows its own prompt as it would without the hook. The agent's hook entry needs a timeout above the wait (`"timeout": 180`). While the hook waits, the terminal's own prompt is not shown yet (the agents run hooks first); a shorter `DANA_PERMISSION_WAIT` brings it sooner.
- **The requests** (`addons/phone/agent_permissions.py`): in memory, per user, each with a random 96-bit id, the session it belongs to, exactly what is asked (`asked`: the tool, then its command, the file path relative to the project, the address, and every other argument as JSON after it; else its whole input as JSON; an edit's or a file's text is not shown, so such a request is answered only with Deny or at the computer), the cwd and a deadline; at most 20 open per user. Closed by the first answer (`decide`), by the hook giving up (`cancel`), by any later hook event of the same session (the agent moved on: `clear_session`), by Hide, or at the deadline (`expire`; a sync runs then). A restart drops them; the hook's next poll gets 404 and the terminal asks.
- **The activity** (`agent_sessions.permission_activity`): title "Needs you · <title>", text = what is asked in full, context "<Agent> · <host> · <cwd>", chip "Allow?", a countdown "Time to answer" to the deadline, `alert` `permission:<id>` (each request alerts once), and the answers as server actions bound to the request: `allow.<id>`, `always.<id>` (Claude Code with permission suggestions only), `deny.<id>`. What is asked longer than the activity's text (240) shows its start with "(cut: allow it at the computer)" and only Deny. Pressing one reaches the phone add-on's `live_action` → `agent_sessions.answer`: the request closes with that decision (the waiting poll returns at once), the session shows as running ("Allowed: Bash: bin/test", "Denied: …") and the activities follow. Dismissing it (live's stop) forgets the session and closes its request without an answer (the terminal asks).
- **Many sessions**: with two or more live sessions, the running ones roll up into one activity of the phone add-on, key `agents` ("6 running · 1 needs you", each one's title and what it does now, Hide forgets the sessions in it), while each waiting one keeps its own answerable activity. One finishing inside the summary still leaves its final on its own.
- **Record**: each request is an approval in "What Dana did" (`docs/agent-actions.md`): why `agent` (the session, "Claude Code · <project>"), then `approved` (result "for this session" for Allow for session), `denied` or `no_answer`, with `surface` `live`.

**Threat model.** What the phone allows runs on the computer, so: (1) only the user whose token the hook uses can answer: requests are looked up under the asking user's id (another user's id answers 404 / does nothing), and answering goes through that user's own live activity (`POST /api/live/{id}/act` checks the activity is theirs); any device or token of that same user can answer, as it can read their sessions. (2) An answer is bound to one request: the button carries the request id, `decide` accepts only an open request of that user, only once, only an answer that request takes (no `always` for Codex or without suggestions, no allow for what was not shown in full), and only before its deadline; a replayed or late press does nothing (the button is gone from the activity, and the closed request refuses it). The hook applies the decision to the request it posted itself (it holds the event and its `permission_suggestions`; the server never sends rules back), so a server answer cannot widen what is allowed beyond Allow / the agent's own session suggestions / Deny. (3) Nothing allows by itself: timeouts, restarts, unreachable servers, malformed answers and Hide all end in "no decision", which is the terminal's prompt. (4) What is shown is what is asked: the activity's text is built from the exact `tool_input` the agent will run, never from the model's description of it. (5) Whoever controls the Dana server or that user's token can answer permission prompts while the hook waits; keep `DANA_PERMISSION_WAIT=0` on a computer where that is too much. The token lives in `~/.config/dana/agent-hook.env` (chmod 600); the hook hands it to its Python part in the environment and to curl as a config on a file descriptor, never on a command line.

## For client authors

### API (every signed-in user, their own activities only)

| Route | Answer |
|---|---|
| `GET /api/live` | `{"activities": [<wire>, …]}`, newest-updated first |
| `POST /api/live/{id}/act {"action": "<id>", "choice": "<key>"?}` | `{"activity": <wire> \| null}` (null: it ended); 400 `unknown_action`, 400 `unknown_choice` |
| `POST /api/live/{id}/select {"choice": "<key>"}` | `{"activity": <wire> \| null}`; 400 `unknown_choice` |
| `DELETE /api/live/{id}` | `{"ok": true}`: stops it (an ended one kept for its final is dismissed, pushed at once) |

`{id}` is `<addon>:<key>`. Another user's id answers 404 `not_found` like a missing one; a body that is not a JSON object answers 400 `invalid`. Redraw from the reply at once; the push follows for the user's other devices.

### The push

The same object as `GET /api/live` arrives as the phone event `live` (`addons/phone/push.py`, TTL 6 h, each one replacing the earlier ones). Core sends it with `core.notify.send(user, Message(kind="live", data=…, replace=True))`, so only the phone add-on's `push` channel delivers it, and only to users who have the phone add-on.

### Wire JSON

Each activity: `id`, `addon`, `source` (the add-on's title), `rev` (one more for every change a client sees), `updated_at`, `started_at`, then the activity's fields (`title`, `text`, `context`, `icon`, `tone`, `countdown {to, label}`, `since`, `chip`, `progress {segments [{length, tone}], points [{at, tone}], value, tracker, indeterminate, styled_by_progress}`, `actions [{id, label, kind}]`, `choices [{key, title, tone, …}]`, `selected`, `open`, `alert`, `ends_at`), and for an ended one kept for its final `ended: true` and `final {title, text, tone, open}`. Rules:

- empty or unset fields are left out, never null (`tone` is always there, in choices too; a progress always has `value`, `indeterminate`, `styled_by_progress`);
- times are ISO 8601 with the offset of the server's zone, to the second;
- `selected` is always a key of `choices` when there are any (the first when the add-on gave none);
- a choice carries only display fields (`title`, `text`, `context`, `icon`, `tone`, `countdown`, `since`, `chip`, `progress`, `open`); show the top-level fields overridden by the selected choice's (a field the choice leaves out keeps the top-level one);
- `alert`: alert only when it is non-empty and differs from the last alert shown for that id;
- `rev` only rises for an id, across a stop and a new start under the same key too (within a day); `started_at` changes with each start.

`tests/fixtures/live_web.json` is a train-like activity with every field and an ended one with a final.

### Clients

- **Phone** (`android/docs/notifications.md`): an Android 16 Live Update per activity, from the `live` push.
- **Web** (`static/app-live.js`, its pure part `static/app-live-core.js`, `tests/test_web_live.mjs`; `docs/web-design.md`, "Now"): the **Live** strip on top of Now, one compact card per activity: the Lucide icon on its tone's tint, the title, text and context, the chip, the timer ticking every second in the browser ("Departs in 7:42", "1 h 05", "Elapsed 28:14"; `aria-live="off"` with the absolute time for screen readers), the bar (segments in their tones, faint until reached when styled by progress, the points, the tracker icon at the value) and the actions (Earlier / Next switch the shown choice at once, then `select`; a server action is the pill, `act`; Stop, `DELETE`). A tap on the card follows `open` (a `/path` is that screen in the shell, https a new tab). An ended one with a final shows muted with "Done" and a × until it leaves the list. A card is redrawn when its `rev`, `started_at`, the shown choice or a pending action changes (`signature`). `GET /api/live` when Now opens, every 20 s while Now is on screen and the tab visible, and when the window comes back (the push is for the phone only); hidden when there is none.
- **Room screens** (docs/dashboard.md): the essentials add-on's **Live** widget shows the same list with its actions and Stop; a live change tells the owner's open dashboards to read it again (`GET /api/dashboard/events`, `live`).
- **Omarchy** (`extensions/omarchy/README.md`): the bar's glyph becomes the soonest running activity's icon with its countdown (else its count-up, else its chip); the Now panel lists them with Earlier / Next / the server actions / Stop. It polls `GET /api/live` with Now, and every 20 s while one is running.

## Follow-up push

Dana's answer reaches the user when nobody was looking: when a run ends and no client stream got its end, the server pushes one `dana_reply` message (`core/followup.py`), a conversation-style notification on the phone and in the browser (web push, docs/access.md, "Delivery channels").

**When.** A run counts as delivered when a client follows it to its end: the SSE relay (`GET /api/sessions/{id}/stream`, the chat) and the voice WebSocket hold it (`Run.attach`, `core/runs.py`); a run that ended while one was attached is `delivered`. Otherwise, `GRACE` (3 s) after the end (a client that reconnects at once still gets it), the push goes out, unless the user already sent something new in that session (a run a person started, `Run.user_started`: a message, an answer; the new run reports instead). A run Dana started on its own in the meantime (a job's queued wake, `purpose` `job_work`) never hides it. It covers an answer, an approval or a pick Dana waits for (`pending_approval` / `awaiting_selection`), the step limit (the run's `iterations_exceeded` event, even when its owner already closed the prompt), and an error (the run failed, or it reported an `error` and never answered); a cancelled run, an empty answer and runs started with `follow_up=False` send nothing: Telegram (it answers in its own chat) and a watch's run (its live activity shows it, so it never alerts twice).

**The message** (`tests/fixtures/reply_push_web.json`):

```
{"kind": "answer" | "approval" | "selection" | "steps" | "error",
 "run_id", "session_id", "session_title", "message_id" (the thread message it is: "msg_assistant_<seq>", an approval's "msg_tool_<seq>_<call id>"),
 "title" ("Dana", or the approval's question), "text" (≤ 400 characters, Markdown marks dropped), "asked" (the user's message it answers),
 "call_id" + "card" (approval: core/approval_text.describe), "options" + "multiple" (selection),
 "actions": ["reply", "approve", "deny", "select"], "action_token", "token_expires_at", "open": "/chat/<session id>", "created_at"}
```

**Sessions an add-on owns** (`@addon.sessions(prefix)`, `core.addons.SessionOwner`; docs/jobs.md, "Core pieces"): a run in such a session always follows up (whoever started it), and before the push goes out the owner's `push(user, run, data)` may change it (its `title`, its `open`: a job's run opens `/jobs/<id>`) or return None to send nothing (a job's `NOTHING_NEW`). Clients open `open` when it is a Dana path: the web push (`core/webpush.py`: `/jobs/<id>`, else `/#chat`) and the phone. Once the owner says the session's item is gone (`gone(user, session_id)`: a deleted job), nothing starts there any more (a stale push's reply: 409 `session_gone`, "This job was deleted.") and the session can be deleted like any other.

**A connected app's session** (`connector-<app id>`, docs/connector.md): its push has no `reply` in `actions` and `POST /api/followup/reply` refuses it (400: its words are the app's, so the user answers in Dana); an approval or pick asked there, or anywhere in work done for an app (a watch it made: the prompt carries `for_app`), and answered after `CONNECTOR_HOLD_MINUTES` is refused as `session_gone` ("Nobody answered in time…"). The card of such an approval says which app asks (`card.asker`).

**Approve only what was shown whole.** A notification or a live activity offers Approve for an approval only when it is Dana's own and it shows the whole card: `core.approval_text.approve_outside(card)`, which is `fits(card)` for a card no connected app asked for (a connected app's request is approved only on its card, never from a notification, a live activity, the watch or the car, and the server refuses one from there: docs/connector.md, "Approve only on the card"); `fits(card)` is the one rule on the server (the question when an app asks, else the title, then the body and each fact, as `approval_text.shown_text` joins them: at most 160 characters in at most 4 lines of about 40, at most 2 facts). It is the phone's own rule for its approval notification (`android/app/src/phone/java/io/github/ronganam/dana/push/ConversationModel.kt`, `NOTIFY_MAX_CHARS` / `NOTIFY_MAX_LINES` / `NOTIFY_LINE_CHARS` / `NOTIFY_MAX_FACTS` and `fitsNotification`): change both together. Otherwise Deny and Open, which lands on the card shown whole (the chat's or Now's card, which opens a long text before its yes). The server uses it for the web push (`core/webpush.py`) and a watch run's live activity (docs/watches.md, "Actions"); the phone decides its own notification by the same bounds.

On the phone it is the event `dana_reply` (`addons/phone/push.py`, TTL 12 h); in a browser, a notification with Approve / Deny buttons for an approval whose whole card it shows, else Deny and Open, which opens the card whole (`core/webpush.py`, `static/sw.js`); on the owner's room screens a glance when they chose answers there (docs/dashboard.md).

**Answering from the notification.** Both routes accept the device's credentials or, for 12 h (`TOKEN_HOURS`), the push's `action_token` alone (only its SHA-256 is stored, table `push_actions`; core/auth.py `ACTION_TOKEN_PATHS`):

| Route | Answer |
|---|---|
| `POST /api/followup/reply {token? \| session_id?, text, device?, input?, surface?}` | `{ok, session_id, run_id}`: `text` continues the session as the user's message (`input`: `spoken` \| `typed`; `surface`: `car`, `app`, `watch`, `web`… — stored on the message, and `car` adds the driving context; skips the speech check since a reply is meant for Dana) |
| `POST /api/followup/answer {token? \| session_id + call_id?, action: approve \| deny \| select, selection?}` | `{ok, session_id, run_id}`: resumes the waiting call; an approve / deny uses the token up |

Errors: 400 `invalid` (no text, an unknown action, one that doesn't fit what waits), 401 (no credentials and no valid token), 404 `not_found` (no session), 409 `gone` (that call was answered elsewhere, or a used token), `session_busy` or `session_gone` (a connected app's request that expired, or an add-on's session whose item was deleted: a job's; `SessionOwner.gone`, the chat routes answer it too). The Now approval card's Approve / Deny run the same answer (docs/now.md). Tests: `test_followup.py`.

**A connected app's held call** (docs/connector.md, "Held calls"; `core/followup.py` taps `core.held_call.asked` / `decided`). Asked: one `dana_reply` approval in its own session `held-<id>` (`session_title` the app's name), with no run and no message:

```
{"kind": "approval", "run_id": "", "session_id": "held-<id>", "session_title": "Claude", "message_id": null,
 "title": "Let ⁨Claude⁩ send a note to Maya?", "text", "asked": "", "call_id": "<id>", "held_id": "<id>",
 "app": {"id", "name"}, "card" (asked_by: says which app asks), "actions": ["deny"], "expires_at",
 "open": "/", "created_at", "action_token", "token_expires_at"}
```

It is denied like a chat approval: `POST /api/followup/answer` with its token, or with credentials and `session_id` `held-<id>` + `call_id`; that denies the held call itself (`{ok, session_id, run_id: "", held}`), uses the token up, and answers 409 `gone` once the call was decided anywhere or expired, 404 for another user's. It takes no reply (400). When the call ends (answered anywhere, expired), the outcome replaces it in the same session: `{"kind": "answer", "run_id": "", "session_id": "held-<id>", "title": "Dana", "text": "⁨Claude⁩ asked to …: done.", "held_id", "status", "actions": [], "open": "/"}`; an expired one's push carries the text as the message's own (a notice: Telegram says it too). The web push opens Now (`/`). An approve there is refused (403 `card_only`, the token left unused): a held call is approved only on its card (Now, the Connected apps page). The same holds for the approval push of a prompt asked for a connected app (a run in its session, or of a watch it made): its `actions` carry no `approve`. An app that does not know `held_id` shows and answers it as any approval (its Deny posts the session and call id it was given; a build that offers Approve only with `approve` in `actions` shows no button) and treats the outcome as an answer; opening it opens the session, which has no messages.
