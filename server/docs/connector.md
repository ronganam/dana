# The connector: Dana for other assistants

Another assistant (Claude and its apps, Claude Code, any MCP client) calls Dana over MCP at `POST /mcp` as one of the user's **connected apps**, and uses the tools the add-ons marked for it, under Dana's approval rules. The design and what comes next: `../../docs/connector.md`. Code: `core/connector/` (`catalog.py` the marked tools, `apps.py` connected apps, `policy.py` what a call may do, `held.py` held calls, `record.py` the record, `tools.py` core's own tools and replies, `protocol.py` MCP, `api.py` the routes); the CLI in `cli/connector.py`. Tests: `bin/test test_connector`.

## Connected apps

A connected app is one other app's access for one user (never called a "connection": that is a user's connection to an add-on). Table `connected_apps` (core migration `m0018_connector`):

| Field | What |
|---|---|
| `name` | the user's words: "Claude", "Claude Code on the laptop" |
| token | its own, a `user_tokens` row labelled `mcp` (random, stored hashed, shown once). An `mcp` token opens only `/mcp` and `/mcp` takes no other credential (core/auth.py); deleting the token deletes the app |
| `addons` | which of the user's add-ons it may see (those with marked tools); nothing else exists for it |
| `level` | `read`: read tools only; `act`: changes too, under the policy below |
| `allowed` | `acts_outside` tools (connector names) the user lets this app run without asking |
| `state` | `on` or `paused` |
| `expires_at` | optional |
| `last_used_at`, `last_client` | when and from which address it last called (`ratelimit.client_key`) |

`/mcp` answers a token of no usable app (paused, expired, its user gone, or not an app's at all) with 401, the same as a wrong token. Turning an add-on off for a user takes it out of their apps (a trigger on `connections`), and the app's `allowed` loses that add-on's tools the next time it is changed. Deleting an app revokes its token at once and ends its open held calls as expired.

A token labelled `mcp` made before the connector is a connected app named "MCP token", level `act`, with `tasks` when its user has it. `bin/dana users tokens issue --label mcp` is refused: MCP access is a connected app.

Made and changed on the Connected apps page ("The page", below) or with `bin/dana connector list | add USER NAME --addons a,b [--level read] | pause ID | resume ID | remove ID`.

## The tools an app sees

An add-on marks a tool in its declaration (`server/docs/writing-an-addon.md`, "On the connector"):

```python
@addon.tool(is_write=True, describe=approvals.add_task, connector=Connector(
    "add_task", "Add a task", description="Add a task to the user's task list in Dana; …"))
async def add_task(conn, title: str, …) -> str: ...
```

`Connector(name, title, description=None, ask=None)` (`core/addons/hooks.py`): `name` is lower case letters, digits and `_`, at most 64 characters, unique across the marked tools and core's own (`core.addons.addon.CONNECTOR_CORE_TOOLS`), checked when the tool registers; `title` is required; `description` replaces the docstring's words (for a docstring that names Dana-only tools such as `get_current_time`); `ask` (True, or `ask(user, args) -> bool`) names calls that always wait for the user's OK. The input schema is the tool's own. A tool without `connector=` does not exist for any app.

`tools/list` for an app: core's own tools, then the marked tools of its add-ons that its user has (`registry.tools_for`), without any that may change something at level `read`. Each: `name`, `title`, `description` (the Connector's, else the docstring's), `inputSchema`, `annotations` by class:

| Class | From the flags | MCP annotations |
|---|---|---|
| `read` | no `is_write`, `confirm`, `acts_outside` | `readOnlyHint: true` |
| `change` | `is_write`, no `confirm` | `readOnlyHint: false, destructiveHint: false` |
| `outside` | `acts_outside` | `readOnlyHint: false, destructiveHint: true, openWorldHint: true` |
| `send_or_destroy` | a `confirm` rule (for these arguments; listed: when it can ask) | `readOnlyHint: false, destructiveHint: true`, and `openWorldHint: true` when the tool or its add-on (`Touches.acts_outside`) acts outside |

Core's own tools (`core/connector/tools.py`), in this order: `context`, `search` (Dana's search), `now` (the Now screen), `live_activities`, `action_status` (a held call's answer, or an `ask`'s, by its `action_id`), and `ask` (not offered at level `read`).

- **`context`** (a read, at both levels): who the user is (`user`: `name`, `other_names`, `pronoun`, `time_zone`, `own_accounts`: the addresses and numbers of their own connected accounts), their `places` (the names of their zones), the `household` (the other users' names, nothing else about them), the `app` itself (`name`, `level`, `addons`) and `approval`: which of the app's tools always wait for the user's OK, which wait for some arguments, which run without asking, and how waiting works.
- **`ask`**: a turn of Dana's agent, as if the user had typed the message, in the app's own session (`connector-<app id>`, titled with the app's name, listed with the user's chats with source `app`; never the shared thread). The message is prefaced with which connected app sent it ("[Sent by Claude, an app the user connected to Dana]"), and the turn runs with `session_runner.start_agent_task(untrusted=True)`: it counts as carrying others' text (docs/agent-actions.md, "Text written by others"), so every `acts_outside` call in it waits for the user's OK in Dana, on the same surfaces as any chat approval, and no learned phrase answers it. Device `mcp`. A second `ask` while the app's session is still working is an `isError` ("still working on the last one"). The call waits `CONNECTOR_HOLD_SECONDS` (25); the reply in that time is `{"status": "answered", "reply"}`; a turn that stopped for the user's OK or pick is `{"status": "waiting_for_user", "action_id"}` (the user is told through the follow-up push); otherwise `{"status": "working", "action_id"}`. `action_status(action_id)` for an `ask` answers `working`, `waiting_for_user` or `answered` (with the reply) from the session's state. Every `ask` is in the record.

Marked: the design's first set (money, phone, whatsapp, telegram_account, homeassistant, people, tasks, shopping, knowledge, watches, essentials), each add-on's tools and connector names in its own doc and in one table in `tests/test_connector_tools.py` (`bin/test test_connector_tools`). Names are `verb_object` from one vocabulary (`list_`, `search_`, `get_`, `read_`, `add_`, `update_`, `delete_`, `send_`, and a few actions: `dismiss_`, `snooze_`, `accept_`, `pause_`, `resume_`, `control_`, `open_`, `set_`); titles two to five words, verb first. Never marked (a test fails if one is): `run_python`, `run_kubectl`, `run_code`, the browser's tools, `control_android_tv`, `remember_info`, `forget_info`, `share_item`, `sync_money`, `set_dashboard`, `use_tools`, `request_user_selection`, `summarize_telegram_unread`.

## What a call may do

Every call of an add-on's tool goes through `policy.decide(app, user, tool, args)`: **run**, **hold** or **refuse**. The rule is `registry.needs_confirmation(name, args, untrusted=True)`, Dana's own rule for a turn that carries others' text (the other assistant may have read a web page a minute ago): reads and changes run (a change keeps its undo and goes to "What Dana did" with why `connector`, the app's id and name), `confirm` calls and `acts_outside` calls are held. The one exception is the app's `allowed` list: an `acts_outside` tool listed there runs, unless its `Connector(ask=)` rule matches these arguments. Only an `acts_outside` tool with no `confirm` rule and no `ask=True` can be put in `allowed`; anything else is refused there (400). A tool the app does not see answers like an unknown one (JSON-RPC -32602); an argument the tool does not take, or a missing one, is an `isError` sentence.

## Held calls

A call that must ask becomes a held call (`held_calls`): the app, the tool, its arguments, the approval card (`core/approval_text.describe`), a status and, once run, the result.

1. It is written to "What Dana did" as an approval (why `connector`, the app's name) and emits `core.held_call.asked` (core's event catalog) for the surfaces that show the card (below).
2. The MCP call waits up to `CONNECTOR_HOLD_SECONDS` (25) for the answer. Approved in that time, the tool runs and the call returns its result.
3. Otherwise it returns, not as an error, `structuredContent` `{"status": "waiting_for_approval", "action_id", "expires_at"}` and a sentence saying the user was asked in the Dana app and the call must not be repeated. `action_status(action_id)` answers `waiting`, `approved` (with the result), `denied`, `expired` or `failed`.
4. Unanswered, it expires after `CONNECTOR_HOLD_MINUTES` (10): the expiry loop runs every 15 s, and before every lookup.
5. The same call again from the same app (same tool and arguments) while it is open is the same held call; within 60 s of an approved, denied or failed one, its outcome (an approved one's result, never a second run). After an expiry a new held call is made.
6. At most 5 open per app; the next is refused (`isError`).

Approving (`POST /api/connector/held/{id}`) claims the call in the database first, so it runs once even when approve arrives twice or from two devices (the second gets 409); the app and the tool are checked again (the app still on and seeing the tool, the user still having it), else the call ends `failed`. The tool runs through `registry.execute` as the user, its undo ids kept on the approval row. Each end emits `core.held_call.decided` with `status` (`approved`, `denied`, `expired`, `failed`) and where it was answered. State lives in the database: a restart loses only the waiting MCP call itself.

Events (core/events.py `CORE_EVENTS`):

| Event | Data |
|---|---|
| `core.held_call.asked` | `held_id, app_id, app` (its name), `tool` (Dana's name), `name` (its connector name), `title` (the card's), `expires_at` |
| `core.held_call.decided` | `held_id, app_id, app, tool, name, title, status, surface` |

### Where the user answers

A held call reaches the user as every other approval in Dana does, with the same card (`core/approval_text.describe`), made to say which app asks by `approval_text.asked_by`: `title` "⁨Claude⁩ asks to delete the reminder ‘⁨…⁩’", `question` "Let ⁨Claude⁩ delete the reminder ‘⁨…⁩’?", plus `action` (the card's own title) and `asker` (the app's name). `approval_text.outcome(card, status)` is the one sentence for how it ended ("⁨Claude⁩ asked to …: done." / ", and it didn't work." / ": you said no, so I didn't." / ". Nobody answered in time, so I didn't."). The surfaces hang on the two events; none changes how a held call is decided.

- **Now**: under the payload's own key `held`, approval items answered with `POST /api/connector/held/{id}` (docs/now.md, "Held calls").
- **Follow-up push**: a `dana_reply` approval in the session `held-<id>`, its token answering it through `POST /api/followup/answer`; when the call ends anywhere (or expires), its outcome replaces it (docs/live.md, "Follow-up push").
- **Telegram**: the card with ✅ Approve / ❌ Deny (`held:approve:<id>`, `held:deny:<id>`) in the user's chat; only the user whose call it is can press them (anyone else: an alert, nothing changes); the message is edited to the outcome, wherever it was answered.

**Notices** (`core.notify`, once each): an app's first call ever ("Claude just used Dana for the first time…", kind `notify`; `apps.touch` says which call was the first) and a held call that expired unanswered (the outcome push carries it as its text, so Telegram and the phone say it too).

## Results

A result is text. An `untrusted_result` tool's result goes out inside `core.text.untrusted`'s frame (a result the tool framed itself is not framed again); every result is capped as Dana's agent caps a tool's (`MAX_TOOL_RESULT_CHARS`). A tool that failed (it raised, or its text starts with "Error") is `isError: true` with one sentence a person can read (`core/tool_failure.py`). The server's `instructions` say what Dana is, that some calls wait for approval (and `action_status`), and what the fences mean.

## The record

Every call of every app, reads included (`connector_calls`): when, the app, the tool, its class, the arguments (JSON, each text cut to 200 characters, the whole to 1,000; values of keys that look secret, such as `token`, `password`, `api_key`, shown as "…": `core.text.secret_key`, the same rule that hides them on the approval card, for both doors), the outcome (`ran`, `held`, `approved`, `denied`, `expired`, `refused`, `failed`; a held call's row is settled when it ends), the result's size and the client's address. Kept `CONNECTOR_LOG_DAYS` (90), pruned at most hourly as rows are written. Removing an app removes its record.

## The page

**Connected apps** (`static/connector.js`, `static/connector.css`; the core screen `connector`, `/#connector`), under Settings → This Dana beside Devices; the MCP servers page (the `mcp` add-on) links to it in one line. It reads only the routes below.

- **Waiting for you** (when `GET /api/connector/held` has any): each held call as the shared approval card (`DanaCards.approvalHtml`, `static/app-cards-core.js`), its why line naming the app ("Claude asked for this."), the card's own yes / no. An answer (`POST /api/connector/held/{id}`) replaces the card with what happened ("Approved. <the start of the result>", "Denied. Nothing was done."); a 409 `decided` closes it the same way with what had already happened ("Already approved elsewhere.", "It expired before an answer.").
- **The list**: one row per app: its name, the add-ons it sees by title · its level in words ("Reads only" / "Reads and acts"), last used and from where · calls today and in 7 days, its state at the end (On, Paused, Expired). Empty: one sentence on what a connected app is and Add.
- **Add** (a dialog): the name, the add-ons of `choices` (each with its tools in a line: "6 tools: 3 read, 2 change with Undo, 1 always asks you first"), the level (reads only by default). On 201 the dialog shows the token once with Copy, the address (`location.origin` + `path`, as Devices does for pairing) and the steps for Claude (Settings → Connectors → Add custom connector) and Claude Code (`claude mcp add --transport http dana <address> --header "Authorization: Bearer <token>"`); closing it drops the token from the page.
- **One app** (opened in place, as an add-on on the Add-ons page: the header names it, its back arrow returns to the list): Settings (name, add-ons, level, an optional end date; Save sends only what changed), **What it may do** by add-on (each tool's title and class in words: Reads; Changes, with Undo; Asks you first; Always asks you first; at level `read` only the reading tools), a "Without asking" switch on the tools whose `allowable` is true (it PATCHes the whole `allowed` list), core's own tools in one line, Pause / Resume, Remove (a confirm: the token stops at once). **Its record**: the calls newest first (when, the tool's title, the outcome in words), a row opening to the arguments as recorded, "Show older" with `next`.
- Errors: a 400 `invalid` shows the server's sentence at its field (the field's name put in words: "The end date is already past."), a 404 sends back to the list.

The pure part is `DanaConnectorCore` (`tests/test_web_connector.mjs`, on `tests/fixtures/connector_web.json`).

## Routes

`core/connector/api.py`; the payloads are captured in `tests/fixtures/connector_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_connector`).

| Route | What |
|---|---|
| `POST /mcp` | MCP's streamable HTTP transport answered with plain JSON (stateless: no session, no server stream; `GET` / `DELETE /mcp` are 405), versions 2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05; `initialize`, `ping`, `tools/list`, `tools/call`; notifications get 202; no batches |
| `GET /api/connector/apps` | `{apps, choices, levels, path}`: each app `{id, name, addons, level, allowed, state, expired, expires_at, created_at, last_used_at, last_client, calls_today, calls_7d}`; `choices`: the user's add-ons with marked tools, each `{addon, title, tools: [{name, tool, title, class, allowable}]}` |
| `POST /api/connector/apps` | `{name, addons, level?, allowed?, expires_at?}` → 201 `{app, token, path}` (the token shown once) |
| `PATCH /api/connector/apps/{id}` | `{name?, addons?, level?, allowed?, state?, expires_at?}` → `{app}` |
| `DELETE /api/connector/apps/{id}` | `{ok}`: the token stops working at once |
| `GET /api/connector/apps/{id}/calls?before=&limit=` | `{calls: [{id, at, tool, class, arguments, outcome, result_chars, client, held_id?}], next}`, newest first |
| `GET /api/connector/held` | `{held: [{id, app: {id, name}, tool, class, card, status, asked_at, expires_at}]}`: the caller's waiting ones |
| `POST /api/connector/held/{id}` | `{action: "approve" \| "deny"}` → `{held}` (with `decided_at`, `surface`, the start of `result`); 409 `{error: "decided", held}` when it was decided or expired already |

Everything is the caller's own: another user's app or held call answers 404 like an unknown one. A field that cannot be set: 400 `{"error": "invalid", "field", "detail"}`. Times are in the server's zone.

## Using it

```bash
bin/dana connector add <user> "Claude Code" --addons tasks
claude mcp add --transport http dana https://<your dana>/mcp --header "Authorization: Bearer <the token>"
```

Claude Desktop: Settings → Connectors → Add custom connector (`https://<your dana>/mcp`), or the `mcp-remote` bridge with the same header. Dana must be reachable from the app over HTTPS (`docs/access.md`).
