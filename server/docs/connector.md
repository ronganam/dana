# The connector: Dana for other assistants

Another assistant (Claude and its apps, Claude Code, any MCP client) calls Dana over MCP at `POST /mcp` as one of the user's **connected apps**, and uses the tools the add-ons marked for it, under Dana's approval rules. The design and what comes next: `../../docs/connector.md`. Code: `core/connector/` (`catalog.py` the marked tools, `apps.py` connected apps, `policy.py` what a call may do, `held.py` held calls, `record.py` the record, `tools.py` core's own tools and replies, `asks.py` what each `ask_dana` came to, `scope.py` an app session's tools, `arguments.py` the argument check, `protocol.py` MCP, `api.py` the routes; the public door: `door.py` the connector listener, `network.py` its settings and source addresses, `limits.py` the limits, `slow.py` the deadline, `state.py` the switch and the refusal counts, `notices.py` the notices); the CLI in `cli/connector.py`. Tests: `bin/test test_connector test_connector_door`.

## Connected apps

A connected app is one other app's access for one user (never called a "connection": that is a user's connection to an add-on). Table `connected_apps` (core migration `m0018_connector`):

| Field | What |
|---|---|
| `kind` | `local` (the main listener's `/mcp` only) or `cloud` (the connector listener only: "The public door"); set when made, never changed (migration `m0019_connector_cloud`; every app made before it is `local`) |
| `name` | the user's words: "Claude", "Claude Code on the laptop"; one plain line (control and format characters and newlines dropped, when made and when renamed: `apps.clean_name`), since it is put into approval cards' titles |
| token | its own, a `user_tokens` row labelled `mcp` (a cloud app's: `mcp-cloud`; random, stored hashed, shown once). An `mcp` token opens only the main `/mcp` and `/mcp` takes no other credential; an `mcp-cloud` token opens nothing on the main listener (401 everywhere, cookies made from it too) and only `/mcp` on the connector listener (core/auth.py); neither signs in on the login page; deleting the token deletes the app |
| `addons` | which of the user's add-ons it may see (those with marked tools); nothing else exists for it |
| `level` | `read`: read tools only; `act`: changes too, under the policy below (a cloud app is `read` unless `act` is asked for) |
| `allowed` | `acts_outside` tools (connector names) the user lets this app run without asking; always empty for a cloud app (setting it is refused with a sentence) |
| `state` | `on` or `paused` |
| `expires_at` | optional for a local app; a cloud app always has one: the end of the day 90 days on by default, at most 180 days on (clearing it is refused), and the user is told a week before |
| `last_used_at`, `last_client` | when and from which address it last called (`ratelimit.client_key`) |

`/mcp` answers a token of no usable app (paused, expired, its user gone, every app paused by the switch, a cloud app's token at the main listener or a local one at the connector listener, or a valid token of another kind) with 401 and the same body as a wrong token (`{"error": "Unauthorized"}`): a refusal says nothing about why. Turning an add-on off for a user takes it out of their apps (a trigger on `connections`), and the app's `allowed` loses that add-on's tools the next time it is changed. Deleting an app revokes its token at once and ends its open held calls as expired.

A token labelled `mcp` made before the connector is a connected app named "MCP token", level `act`, with `tasks` when its user has it. `bin/dana users tokens issue --label mcp` is refused: MCP access is a connected app.

Made and changed on the Connected apps page ("The page", below) or with `bin/dana connector list | add USER NAME --addons a,b [--level read|act] [--cloud] [--expires DATE] | pause ID|--all | resume ID|--all | remove ID` (`list` shows each app's kind and end date, and says when every app is paused; `add --cloud` prints the public address). A cloud app cannot be made while the connector listener's settings are missing or do not hold: the sentence says which ("The public door").

## The tools an app sees

An add-on marks a tool in its declaration (`server/docs/writing-an-addon.md`, "On the connector"):

```python
@addon.tool(is_write=True, describe=approvals.add_task, connector=Connector(
    "add_task", "Add a task", description="Add a task to the user's task list in Dana; …"))
async def add_task(conn, title: str, …) -> str: ...
```

`Connector(name, title, description=None, ask=None, params=None, pin=None, others_text=False)` (`core/addons/hooks.py`): `name` is lower case letters, digits and `_`, at most 64 characters, unique across the marked tools and core's own (`core.addons.addon.CONNECTOR_CORE_TOOLS`), checked when the tool registers; `title` is required; `description` replaces the docstring's words, `params` (`{parameter: words}`, each a parameter the tool takes, checked when it registers) a parameter's, for text that speaks of what only Dana's agent has (a tool that is not marked, the prompt's lists, the chat context); `ask` (True, or `ask(user, args) -> bool`) names calls that always wait for the user's OK; `pin` (`pin(user, args) -> args`, sync or async) replaces loose targets with exact ones before anything is decided (a send's recipient name becomes the one chat id it names; a name matching several chats or none raises `ValueError`, whose sentence is the refusal: never a guess); `others_text=True` frames the tool's result as others' text over the connector, leaving Dana's own agent and the tool's flags as they are. The input schema is the tool's own. A tool without `connector=` does not exist for any app.

**Two readers, one text.** Dana's own agent reads every docstring and `Args` text as it is, pointers to its other tools included ("call get_zones first", "the Home Devices list or get_ha_exposed_entities"). Over the connector, `catalog.describe` gives the `Connector`'s words where it has them, and in every description and parameter text replaces each marked tool's own name (a whole identifier) with its connector name (`catalog.renames`, `catalog.translate`): "call get_zones first" reads "call list_places first". `test_connector_tools` checks that no text over the connector names a tool the connector does not offer or a Dana-only thing (the prompt's player list, the chat context, `use_tools`), and that Dana's agent still reads its own words.

`tools/list` for an app: core's own tools, then the marked tools of its add-ons that its user has (`registry.tools_for`), without any that may change something at level `read`. Each: `name`, `title`, `description` (as above), `inputSchema`, `annotations` by class:

| Class | From the flags | MCP annotations |
|---|---|---|
| `read` | no `is_write`, `confirm`, `acts_outside` | `readOnlyHint: true` |
| `change` | `is_write`, no `confirm` | `readOnlyHint: false, destructiveHint: false` |
| `outside` | `acts_outside` | `readOnlyHint: false, destructiveHint: true, openWorldHint: true` |
| `send_or_destroy` | a `confirm` rule (for these arguments; listed: when it can ask) | `readOnlyHint: false, destructiveHint: true`, and `openWorldHint: true` when the tool or its add-on (`Touches.acts_outside`) acts outside |

Core's own tools (`core/connector/tools.py`), every app has them, in this order: `get_user_context`, `search` (Dana's search), `get_today_overview`, `list_live_activities`, `get_action_status` (a held call's answer, or an `ask_dana`'s, by its `action_id`), and `ask_dana` (not offered at level `read`). Their names follow the add-ons' vocabulary (`search` the one bare verb) and are checked with theirs.

- **`get_user_context`** (a read, at both levels): who the user is (`user`: `name`, `other_names`, `pronoun`, `time_zone`, `own_accounts`: the addresses and numbers of their own connected accounts), their `places` (the names of their zones, which are the tasks add-on's: only for an app that sees tasks, else empty), the `household` (the other users' names, nothing else about them), the `app` itself (`name`, `level`, `addons`) and `approval`: which of the app's tools always wait for the user's OK, which wait for some arguments, which run without asking, and how waiting works.
- **`search`**: Dana's search (`core.search.search`) over the search hooks of the app's add-ons only. Framed as others' text.
- **`get_today_overview`**: what is going on for the user now from the app's add-ons only (`core.now.overview_for`, shaped as the essentials tool `whats_up`'s `core.now.overview`): the date and time, the Now cards those add-ons made, the rest of today from their day items by part of the day, their running live activities and, when the add-on that provides the weather (essentials) is one of them, the weather. Anything that cannot be told to be one of the app's add-ons is left out: the chat's approvals, the briefing and the lede (written from every add-on), the calendar, the setup and budget cards, the weekly review, the jobs, the notification counts. Core's own part is only the date and time. Framed as others' text.
- **`list_live_activities`**: the running live activities whose add-on is one of the app's. Framed as others' text.
- **`ask_dana`**: a turn of Dana's agent, as if the user had typed the message, in the app's own session (`connector-<app id>`, titled with the app's name, listed with the user's chats with source `app`; never the shared thread). The message is prefaced with which connected app sent it ("[Sent by Claude, an app the user connected to Dana]"), and the turn runs with `session_runner.start_agent_task(untrusted=True)`: it counts as carrying others' text (docs/agent-actions.md, "Text written by others"), so every `acts_outside` call in it waits for the user's OK in Dana, on the same surfaces as any chat approval, and no learned phrase answers it. The run is work done for the app ("One rule for every path", below): it is offered exactly the tools the app sees, and each call it makes is judged as the app's own call would be, so Dana there can do nothing the app could not do by calling the tools itself. Its reply goes back framed as others' text (Dana's reply can quote what others wrote). Device `mcp`. A second `ask_dana` while the app's session is still working is an `isError` ("still working on the last one"); one that comes while the last ask still waits for the user declines that prompt (as a new message does in the shared thread) and the last ask becomes `superseded`. The call waits `CONNECTOR_HOLD_SECONDS` (25); the reply in that time is `{"status": "answered", "action_id"}` with the reply as its text; a turn that stopped for the user's OK or pick is `{"status": "waiting_for_user", "action_id"}` (the user is told through the follow-up push); otherwise `{"status": "working", "action_id"}`. Each ask is a row of `connector_asks` (`core/connector/asks.py`): a finish listener of `core.runs` settles the app's open ask when a run in its session ends (the turn's own run, or the run that resumes it once the user answered), so `get_action_status(action_id)` answers for that call, also after later asks: `working` (while a run of the session goes), `waiting_for_user` (with what it waits for), `answered` (with its reply), `failed`, `superseded` or `expired`. Rows go with the record's retention. Every `ask_dana` is in the record.

**The app's session** (`connector-<app id>`) stays the app's whoever writes in it: every run there is untrusted and work done for the app, a message the user types in it too (`start_agent_task` makes it so); its follow-up push offers no typed reply (`core/followup.py`: the actions lose `reply`, and `followup.reply` refuses); realtime voice is refused on it (409: voice calls tools on its own); and an approval or pick Dana's agent asks there expires after `CONNECTOR_HOLD_MINUTES` like a held call (the pending payload carries `asked_at`; answering it later is refused with "Nobody answered in time…", the prompt is declined and the ask becomes `expired`; Now stops showing it). So does every prompt asked in work done for an app anywhere else (its payload carries `for_app`: a watch the app made), on every surface (`asks.prompt_expired`). Such a prompt's card says which app asks wherever it is shown (Now, the follow-up push, a watch run's live activity: `scope.pending_card`, `approval_text.asked_by`).

Marked: the design's first set (money, phone, whatsapp, telegram_account, homeassistant, people, tasks, shopping, knowledge, watches, essentials), each add-on's tools and connector names in its own doc and in one table in `tests/test_connector_tools.py` (`bin/test test_connector_tools`); the example add-on `showcase` marks `showcase_add_plant`. Every connector tool:

| Add-on | Connector name | Title | Class | Dana's tool |
|---|---|---|---|---|
| core | `get_user_context` | Get context about you | `read` | |
| core | `search` | Search Dana | `read` | |
| core | `get_today_overview` | Get today's overview | `read` | |
| core | `list_live_activities` | List live activities | `read` | |
| core | `get_action_status` | Get an action's status | `read` | |
| core | `ask_dana` | Ask Dana | `outside` | |
| essentials | `get_current_time` | Get the current time | `read` |  |
| essentials | `get_weather` | Get the weather | `read` |  |
| essentials | `list_place_visits` | List visits to places | `read` | `where_was_i` |
| tasks | `add_task` | Add a task | `change` |  |
| tasks | `update_task` | Update a task | `change` |  |
| tasks | `delete_task` | Delete a task | `send_or_destroy` |  |
| tasks | `list_places` | List saved places | `read` | `get_zones` |
| tasks | `list_tasks` | List tasks | `read` |  |
| tasks | `list_task_groups` | List task groups | `read` |  |
| shopping | `get_shopping_list` | Get the shopping list | `read` |  |
| shopping | `add_shopping_items` | Add to the shopping list | `change` |  |
| shopping | `update_shopping_items` | Update shopping list items | `change` |  |
| knowledge | `list_knowledge_projects` | List knowledge projects | `read` | `list_projects` |
| knowledge | `list_knowledge_entries` | List a project's entries | `read` | `list_project_entries` |
| knowledge | `get_knowledge_item` | Get a saved entry | `read` |  |
| knowledge | `add_knowledge_item` | Add a knowledge entry | `change` | `save_knowledge_item` |
| knowledge | `search_knowledge` | Search saved knowledge | `read` |  |
| knowledge | `update_knowledge_item` | Update a knowledge entry | `change` |  |
| people | `list_people` | List people | `read` |  |
| people | `get_person` | Get a person's details | `read` |  |
| people | `update_person` | Update a person | `change` |  |
| phone | `list_recent_calls` | List recent calls | `read` |  |
| phone | `search_calls` | Search call recordings | `read` |  |
| phone | `get_call_transcript` | Get a call transcript | `read` |  |
| phone | `list_call_suggestions` | List call suggestions | `read` |  |
| phone | `accept_call_suggestion` | Accept a suggestion | `change` |  |
| phone | `dismiss_call_suggestion` | Dismiss a suggestion | `change` |  |
| phone | `search_phone_notifications` | Search phone notifications | `read` | `search_notifications` |
| phone | `list_phone_notifications` | List phone notifications | `read` | `list_notifications` |
| phone | `dismiss_phone_notifications` | Dismiss phone notifications | `change` | `dismiss_notifications` |
| phone | `snooze_phone_notifications` | Snooze phone notifications | `change` | `snooze_notifications` |
| homeassistant | `list_home_devices` | List home devices | `read` | `get_ha_exposed_entities` |
| homeassistant | `control_home_device` | Control a home device | `outside` | `call_ha_service` |
| homeassistant | `list_media_players` | List TVs and media players | `read` | `get_media_players` |
| homeassistant | `open_on_tv` | Open something on the TV | `outside` | `tv_open` |
| homeassistant | `set_tv_volume` | Set the TV volume | `outside` | `tv_volume` |
| whatsapp | `list_whatsapp_chats` | List recent WhatsApp chats | `read` | `find_last_chats` |
| whatsapp | `search_whatsapp_chats` | Search WhatsApp chats | `read` | `search_whatsapp_contact_or_chat` |
| whatsapp | `read_whatsapp_chat` | Read a WhatsApp chat | `read` | `read_chat_messages` |
| whatsapp | `send_whatsapp_message` | Send a WhatsApp message | `send_or_destroy` |  |
| whatsapp | `read_whatsapp_file` | Read a WhatsApp file | `read` |  |
| whatsapp | `read_latest_whatsapp_messages` | Read latest WhatsApp messages | `read` | `get_latest_messages` |
| telegram_account | `list_unread_telegram_chats` | List unread Telegram chats | `read` | `list_telegram_unread` |
| telegram_account | `read_telegram_chat` | Read a Telegram chat | `read` |  |
| telegram_account | `send_telegram_message` | Send a Telegram message | `send_or_destroy` |  |
| money | `get_spending_summary` | Summarize spending or income | `read` | `money_summary` |
| money | `search_transactions` | Search bank transactions | `read` |  |
| money | `get_money_overview` | Get a money overview | `read` | `money_overview` |
| money | `list_recurring_charges` | List recurring charges | `read` | `recurring_charges` |
| money | `get_money_flow` | See where money went | `read` | `money_flow` |
| money | `get_balance_forecast` | Forecast the bank balance | `read` | `money_forecast` |
| money | `get_money_over_time` | Track money over time | `read` | `money_over_time` |
| money | `get_meal_card` | Check the meal card | `read` | `meal_card` |
| money | `get_investment_portfolio` | Get the investment portfolio | `read` | `investment_portfolio` |
| money | `list_saving_opportunities` | List ways to save | `read` | `saving_opportunities` |
| watches | `add_watch_rule` | Add a watch rule | `outside` | `create_watch` |
| watches | `list_watch_rules` | List watch rules | `read` | `list_watches` |
| watches | `pause_watch_rule` | Pause a watch rule | `change` | `pause_watch` |
| watches | `resume_watch_rule` | Resume a watch rule | `change` | `resume_watch` |

The Home Assistant rule is an allow list (`addons/homeassistant/tools.py` `runs_without_asking`; settings `connector_domains`, `connector_cover_classes`; `access.md`, "Home Assistant"). With `control_home_device` in the app's `allowed`, a call runs without asking only when all of these hold:

- it names one entity Dana knows the form of (`domain.object_id`), and `service_data` names no other target (`entity_id`, `area_id`, `device_id`, `floor_id`, `label_id`);
- the service's domain is the entity's, or the service is `homeassistant.turn_on` / `turn_off` / `toggle` (then judged by the entity's domain);
- the entity's domain is in `connector_domains` (default `light, fan, climate, media_player, cover`; not `switch`, which may drive a gate, a boiler or a door strike: a user whose switches are safe adds it);
- the service is an ordinary state service of that domain (`APP_SERVICES`): on / off / toggle for every domain; a fan's speed, direction, oscillation and preset; a climate's temperature, mode, fan, humidity, preset and swing; a media player's volume, mute, source, play / pause / stop / next / previous, shuffle and repeat (not `play_media`); a cover's open / close / stop / position and their tilt forms;
- a cover's device class (as Dana has read it) is in `connector_cover_classes` (default `awning, blind, curtain, shade, shutter, window`); a cover with no class asks.

Everything else asks: scripts, scenes, automations, buttons, locks, alarms, any other domain, any other service, a service that takes no entity. Dana's own agent is not changed by it.

 Names are `verb_object` from one vocabulary (`list_`, `search_`, `get_`, `read_`, `add_`, `update_`, `delete_`, `send_`, and a few actions: `dismiss_`, `snooze_`, `accept_`, `pause_`, `resume_`, `control_`, `open_`, `set_`); titles two to five words, verb first. Never marked (a test fails if one is): `run_python`, `run_kubectl`, `run_code`, the browser's tools, `control_android_tv`, `remember_info`, `forget_info`, `share_item`, `sync_money`, `set_dashboard`, `use_tools`, `request_user_selection`, `summarize_telegram_unread`.

## What a call may do

Every call of an add-on's tool goes through `policy.decide(app, user, tool, args)`: **run**, **hold** or **refuse**. The rule is `registry.needs_confirmation(name, args, untrusted=True)`, Dana's own rule for a turn that carries others' text (the other assistant may have read a web page a minute ago): reads and changes run (a change keeps its undo and goes to "What Dana did" with why `connector`, the app's id and name), `confirm` calls and `acts_outside` calls are held. The one exception is the app's `allowed` list: an `acts_outside` tool listed there runs, unless its `Connector(ask=)` rule matches these arguments. Only an `acts_outside` tool with no `confirm` rule and no `ask=True` can be put in `allowed`; anything else is refused there (400). A tool the app does not see answers like an unknown one (JSON-RPC -32602); the arguments are checked against the tool's input schema before the policy decides (`core/connector/arguments.py`: unknown or missing arguments, types, `enum` / `const`, `anyOf`, array items; a whole number is never a boolean; a value nested deeper than 32 levels, or a `$ref` that comes back to itself without reading the value, is refused), and a bad call is refused with one sentence naming the argument ("attic_pick: shelf must be one of top, bottom."). Then the tool's `pin` (above) makes the arguments exact, and the policy decides on them; the held call stores, shows and later runs the pinned arguments, and "the same call" compares them.

Over the connector some calls always ask (`Connector(ask=)`): `update_person` when it sets `add_phone`, `add_alias` or `rename_to` (who a message reaches, or by what name); `accept_call_suggestion` unless the suggestion is a plain task and the app sees the tasks add-on (anything else writes outside the app's add-ons); `pause_watch_rule` unless the app made the watch (the user's own may make sure something happens); `open_on_tv` when `what` or `app` is a link or an app's deep link, or the player is not one of the user's media players as Dana last read them; and every `add_watch_rule` and `resume_watch_rule` (a watch acts later, with nobody watching: neither can be put in `allowed`).

Targets are pinned before anything is decided (`Connector(pin=)`): a send's recipient becomes one chat id (Telegram: `id:<id>`, and a pinned id that is gone is an error, never a lookup by name), `delete_task`'s item one task id, `update_person`'s person one person id (nobody matching stays a name: the person is created), `accept_call_suggestion`'s suggestion its exact id (a prefix is matched literally: `%` and `_` are no wildcards), and `add_watch_rule`'s request the compiled watch (docs/watches.md, "Made by a connected app": the card shows it, approving stores exactly it, a request that does not compile within the app's add-ons is refused). `test_connector_tools` requires every marked tool that can be held to have a pin or to be on its short reviewed list saying why its target is already exact.

## One rule for every path

Whatever is done for a connected app, by any path, is decided by the same policy and sees the same add-ons. The app is carried with the work (`registry.for_app`, a context variable set by `core/connector/scope.py` `acting_for`, holding the user it is for; tasks started inside keep it), on every path:

- **A direct call** (`POST /mcp` `tools/call`, core's own tools, a held call once approved).
- **`ask_dana`, and any run in the app's session** (`session_runner`'s run context: `scope.app_of_run`, from the session id, from the work that starts the run when that work is the same user's, or from the open prompt's `for_app` when it resumes). A run for another user started inside an app's work is that user's own work (`scope.runs_in`: `registry.own_work`).
- **A watch the app made** (the watch records `app_id`; every fire runs inside `acting_for`, below).

Inside it, `registry` lists and runs only the app's tools, and every tool call Dana's agent makes goes through `policy.judge_in_run`: the same `policy.judge` a direct call goes through (the schema check, the pin, `decide`, the card-length check), one call at a time. A call `judge` refuses comes back to the agent as the tool's error (the reason, as the app would read it); a call it holds becomes the chat's approval, made from the pinned arguments; a card too long to read in full is declined, never asked. `core.addons.may_see(addon)` answers whether the work may see an add-on's data (always yes for Dana's own work): a tool that joins another add-on's data asks it (`people` leaves out calls, messages, suggestions, the brief and contact stats without `phone`, tasks without `tasks`; the people proposal card on Now; `get_call_transcript`'s linked tasks; `list_projects`' task counts; `get_user_context`'s `own_accounts`, only the app's add-ons; `accept_call_suggestion` asks for anything outside them), and `registry.providers` offers only the providers of add-ons it may see, and `registry.event_types` only the events it may see (`registry.may_see_event`: its add-ons' and, of core's, the car, the wake-up and, with tasks, the places). An event handler runs as Dana's own work (`registry.own_work`): it serves the user, whoever caused the event.

**A watch made by an app** (`add_watch_rule`) is compiled in the app's scope before it is held, and records the app. Each fire runs as that app's work: its runs untrusted under the app's policy with the app's tools, a `tool` action never `act_and_tell` (always through a run that asks), an `agent` action always `ask_first`, a task action skipped unless the app sees tasks. A fire on an event of an add-on the app may not see, or when the app is paused, expired or removed, pauses the watch instead, runs nothing and tells the user once; the Watches page shows "‹app› asked (a connected app)" where it shows what the user said, and the user resuming it once its app cannot act makes it theirs. An app lists its own watches and the user's whose every event it may see (docs/watches.md, "Made by a connected app"). `update_watch` is not marked.

## Held calls

A call that must ask becomes a held call (`held_calls`): the app, the tool, its (pinned) arguments, the approval card (`core/approval_text.describe`), a status and, once run, the result. The card carries the whole text and facts, each at most 8,000 characters (`core.addons.hooks.CARD_MAX`); a call whose card would be longer is refused with a sentence and never held, so nobody approves what they could not read. A send's card says exactly where it goes, at both doors: a person's name with their number or chat id, a group as "the group ‘name’ (id)", and what a message replies to; at Dana's own door a name not yet matched to a chat is shown as given, with the fact "Chat: picked by this name when it is sent".

1. It is written to "What Dana did" as an approval (why `connector`, the app's name) and emits `core.held_call.asked` (core's event catalog) for the surfaces that show the card (below).
2. The MCP call waits up to `CONNECTOR_HOLD_SECONDS` (25) for the answer. Approved in that time, the tool runs and the call returns its result.
3. Otherwise it returns, not as an error, `structuredContent` `{"status": "waiting_for_approval", "action_id", "expires_at"}` and a sentence saying the user was asked in the Dana app and the call must not be repeated. `get_action_status(action_id)` answers `waiting`, `approved` (with the result), `denied`, `expired` or `failed`.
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
- **Follow-up push**: a `dana_reply` approval in the session `held-<id>` with `actions` `["deny"]`, its token denying it through `POST /api/followup/answer` (never approving: below); when the call ends anywhere (or expires), its outcome replaces it (docs/live.md, "Follow-up push").
- **Telegram**: a card that does not fit in one message (4,096 characters) is not cut: the message says it is too long to show and to open Dana, with no buttons. Otherwise the card with ✅ Approve / ❌ Deny (`held:approve:<id>`, `held:deny:<id>`) in the user's chat; only the user whose call it is can press them (anyone else: an alert, nothing changes); the message is edited to the outcome, wherever it was answered.

The web card (`DanaCards.approvalHtml`, the same on Now, in the chat and on the Connected apps page) shows a long text (over 700 characters or 12 lines with its facts) collapsed, with "Read all before answering"; its yes button stays disabled until the text is open (the card's id is remembered, so a redraw keeps it open).

### Approve only on the card

A connected app's request is approved only on its card, read whole: a held call, and a prompt Dana's agent asks in work done for an app (a run of a watch the app made, a run in the app's session: `scope.asking_app`, the session or the prompt's `for_app`, whether or not the app is still there). Its words come from arguments another model chose, perhaps steered by text someone planted, and a notification or its heads-up form shows only the start of a card (a cut title, one line), so "it fits" is not enough there. Dana's own approvals keep their rule (Approve outside the card when the whole card fits: `approval_text.fits`); `approval_text.approve_outside(card, by_app)` is the one test (no app, no `asker` on the card, and it fits).

| Surface | Shows | Answers a connected app's request with |
|---|---|---|
| Phone: Now, the chat, the assistant overlay, the incoming-call card; the TV's card; the web: Now, the chat, the Connected apps page | the card, "Read all before answering" while long | Approve (once read), Deny |
| Telegram (held calls) | the whole card in one message, or "too long to show here" with no buttons | Approve, Deny (whole card only) |
| Phone notification and its heads-up form (`dana_reply`, `actions` `["deny"]`) | who asks and what (the question and the start of the words) | Deny, Open (Now for a held call, the chat for a prompt) |
| Live activity of an app-made watch's run (phone, watch, web strip, Omarchy) | "‹title› · open it to read all and answer" | Deny; a tap opens the run's chat |
| Web push | the question and text | Deny, Open |
| The watch (Waiting on you, a conversation's card) | the card's words, "‹app› asks — read it all and approve it on your phone." | its no, Open on phone |
| The car | the question and words, "Approve it in Dana on your phone, where you can read it all." | its no |

**The server enforces it**, whatever a client shows or sends (an old app's button, a forged action):

- `POST /api/followup/answer` (notifications, web push, the car's conversation; with the push's action token or the device's credentials alike) never approves one: 403 `card_only` ("A connected app asks for this: open it in Dana and read it all to approve it."), nothing runs, the token stays unused so its Deny still works (`core/followup_api.py`, `followup.app_asks`). A held call's push token is only ever minted with `actions` `["deny"]`.
- A live activity (`POST /api/live/{id}/act`): an app-made watch run's activity has no `approve` action (`live.act` refuses an unknown one, 400), and `addons/watches/actions.answer` refuses an approve of an app's prompt even from an older activity that still shows it (`card_only`; the activity is drawn again without it).
- `POST /api/now/act` (an approval of a prompt) and `POST /api/assistant/approve` refuse an approve of an app's prompt when `device` is `watch` or `car` (`followup.NOT_THE_CARD`; 403 `card_only`); the phone's watch bridge and the car send it.
- **`read`**: the server cannot tell the card from another screen of the same signed-in app (a phone build from before this rule approves a short held call from its car or watch screen through the card's own route). So every approve of a connected app's request on the routes that may approve one says it comes from a card that showed the whole text (opened, when long), `read: true`, which only the cards send, from their yes: `POST /api/connector/held/{id}` (else 409 `{"error": "read_first", "detail", "held"}`), `POST /api/now/act` of an app's prompt (`args.read`, or `read` beside `args`; else 409 `{"ok": false, "error": <the sentence>, "code": "read_first"}`, the route's own shape, so an old app shows the sentence), `POST /api/assistant/approve` of an app's prompt (else 409 `{"error": "read_first", "message", "detail"}`). Nothing runs and it still waits; the sentence (`followup.READ_FIRST`): "Open this request in Dana and read all of it before you approve it. If your Dana app has no way to, update the app." Deny needs nothing; Dana's own approvals keep their rule; Telegram's ✅ (whose message shows the whole card) stays as it is.

What can still approve, and what it takes: `POST /api/connector/held/{id}` (a held call: Now, the Connected apps page, the phone's and the TV's card), `POST /api/now/act` with any other `device` and `POST /api/assistant/approve` (a prompt: Now's card, the chat's card), each only with the user's own credentials (Bearer token or session cookie; an action token is accepted only on the two `/api/followup/` routes); and Telegram's ✅ on a held call's message, which shows the whole card, from the user's own chat. The server cannot tell the card from another screen of the same signed-in app: the phone's car and watch bridge never send an approve of a held call (the car offers only the no; the bridge refuses one from the watch), and an approve without `read` (an app built before it) is refused, so an older build's car or watch screen cannot approve one.

**Notices** (`core.notify`, kind `notify`, each opening `/#connector`; once each, marked in `connector_notices`; `core/connector/notices.py`): an app's first call ever ("Claude just used Dana for the first time…"; `apps.touch` says which call was the first); a cloud app's call from a range it never called from (its /24, /48 for IPv6; the first call's range is known without a notice); a limit reached (once per limit per day); a cloud app's end date a week away (once per end date, checked hourly); a held call that expired unanswered (the outcome push carries it as its text, so Telegram and the phone say it too); and, to the admins (`manage_server`), a burst of wrong keys on the connector listener: when it starts ("Dana is refusing a burst of requests with a wrong key … since 14:02 … You'll get the number refused in that hour at 15:02", no count, which would be stale when read), and an hour later the number refused in that hour ("From 14:02 to 15:02 Dana refused 1,240 requests with a wrong key…"); a burst that goes on starts again. A key of the user's own paused or expired app is never counted as a wrong key.

**While every app is paused** (the switch, "The public door"), a held call cannot be approved (`POST /api/connector/held/{id}` approve → 409 `{"error": "paused", "detail", "held"}`, the call left waiting; Telegram's Approve answers the same sentence); deny works, and unanswered calls expire as usual.

## Results

A result is text. The result of an `untrusted_result` tool, of a tool marked `Connector(others_text=True)` (`list_tasks`, `get_shopping_list`, `list_home_devices`, `list_media_players`, the sends, …) and of core's `search`, `get_today_overview`, `list_live_activities` and `ask_dana` goes out inside `core.text.untrusted`'s frame (a result the tool framed itself is not framed again); `test_connector_tools` requires every marked tool to be framed or on its short reviewed list of tools that return only what the user wrote or Dana computed. Every result is capped as Dana's agent caps a tool's (`MAX_TOOL_RESULT_CHARS`). A tool that failed (it raised, or its text starts with "Error") is `isError: true` with one sentence a person can read (`core/tool_failure.py`); an exception's own text never reaches the app, and each failure is logged in one line. The server's `instructions` say what Dana is, that `get_user_context` says who the user is, that some calls wait for approval (and `get_action_status`), and what the fences mean.

## The record

Every call of every app, reads included (`connector_calls`): when, the app, the tool, its class, the arguments (JSON, each text cut to 200 characters, the whole to 1,000; values of keys that look secret, such as `token`, `password`, `api_key`, shown as "…": `core.text.secret_key`, the same rule that hides them on the approval card, for both doors), the outcome (`ran`, `held`, `approved`, `denied`, `expired`, `refused`, `failed`; a held call's row is settled when it ends), the result's size and the client's address. Kept `CONNECTOR_LOG_DAYS` (90), pruned at most hourly as rows are written. Removing an app removes its record.

## The page

**Connected apps** (`static/connector.js`, `static/connector.css`; the core screen `connector`, `/#connector`), under Settings → This Dana beside Devices; the MCP servers page (the `mcp` add-on) links to it in one line. It reads only the routes below. A person knows where the other assistant runs, not how it reaches Dana, so the two kinds are named by that: **On your network** (`local`: Claude Code, a script; a laptop icon) and **Over the internet** (`cloud`: Claude's own apps, claude.ai and the Claude app, which call from Anthropic's servers; a globe). The page never says "MCP", "cloud", "local", "CIDR" or "token" (`test_web_connector` checks): the secret is the app's **key**, as Claude calls it ("API key").

- **The switch** (admins: shown when `GET /api/connector/state` answers 200): one row, "Pause every connected app", its sentence ("No connected app can use Dana until you turn this back on. Nothing is removed.") and a switch (`PUT /api/connector/state`). While it is on: a warm banner with who paused it and when (`changed_by_name`, `changed_at`) on the list and on an app's view, each app's state reads Paused, and the waiting cards have no yes (never a dead button) under one line saying why; deny still works. Under the row, quietly, "412 requests refused this week" (`refused.week`), opening to the reasons in words, the most first ("came from an address that isn't Claude's", "had a wrong or old key", …) and what many wrong keys mean. Everyone else sees only the banner (from `paused`).
- **Waiting for you** (when `GET /api/connector/held` has any): each held call as the shared approval card, drawn exactly as Now draws the same call (`DanaCards.approvalView` of the card and `DanaCards.approvalHtml`, `static/app-cards-core.js`): its title and question already name the app that asks (`card.asker`), the card's own yes / no. Its yes sends `read: true` ("Approve only on the card"). An answer (`POST /api/connector/held/{id}`) replaces the card with what happened ("Approved. <the start of the result>", "Denied. Nothing was done."); a 409 `decided` closes it the same way with what had already happened ("Already approved elsewhere.", "It expired before an answer."); a 409 `paused` or `read_first` keeps it with the server's sentence.
- **The list**: one row per app: where it runs (its icon), its name, where it runs · its level ("Reads only" / "Reads and acts") · the add-ons it sees by title, when it was last used · its calls today · when it ends ("Ends in 83 days"), a warm line when it needs the person ("Ends in 5 days: renew it to keep it" when `ends_soon`; "Reached its limit of sends today" when a limit is reached), its state at the end (On, Paused, Ended). Empty: one sentence (add Claude or Claude Code to let it use your Dana) and Add.
- **Add** (a dialog): first "Where does it run?", the two kinds as the Devices page's kind tiles, each with its examples; that choice decides the rest. Over the internet is offered off, with one sentence, while `cloud.available` is false: not set up (`cloud.set_up` false: "this Dana has no address on the internet for them", and what the admin would do) or a setting that does not hold ("Dana's log says which"; `cloud.why` names settings, so it stays in the log). Then the name, the add-ons of `choices` (core's own group left out), each with the server's line on what the app would get of it (`about`), the level (reads only by default); for one used over the internet, said once, what it means (Claude's servers read the add-ons picked, what they read travels through Anthropic, anything that sends, deletes or acts outside Dana asks first every time) and its end date (the server's default shown, between tomorrow and `max_days`, required). On 201 the dialog shows the key once with Copy and, by kind: over the internet, the address (`url`) and Claude's steps (Settings → Connectors → Add custom connector, the address, sign-in "API key", paste the key); on your network, the Claude Code command first (`claude mcp add --transport http dana <address> --header "Authorization: Bearer <key>"`, the address being `location.origin` + `path`), the address for another assistant, and that Claude's own apps need one used over the internet. Closing it drops the key from the page.
- **One app** (opened in place, as an add-on on the Add-ons page: the header names it, its back arrow returns to the list), in this order: where it runs, its level, add-ons, state, last use and end; Pause / Resume (none when ended) and Remove (a confirm: the key stops at once); its notes: ended or ending within a week, with **Renew** (a new end date, `PATCH expires_at` to the server's `default_expires_at`, the same key: "nothing changes in Claude"), paused, and its limits only where they tell something (a limit reached, or a day's limit at 80%; the minute's only when reached), else the plain totals; **Its record**: the calls newest first, ten at a time ("Show older" with `next`): when (and, for one used over the internet, the address it came from), then what the call was about on its own line (`argHint`), the tool's title as the server gives it, the outcome in words; a row opens to the arguments as recorded; **What it may do**: core's own tools first (titled "Dana"), then by add-on, each group with its `about` line and each tool's title and class in words (Reads; Changes, with Undo; Asks you first; Always asks you first; core's `ask_dana`), at level `read` only the reading tools; a "Without asking" switch on the tools whose `allowable` is true (it PATCHes the whole `allowed` list), never for one used over the internet, whose such tools read "Asks you first, every time" under one line at the top saying why; **Settings** last (where it runs, which never changes; name, add-ons, level, the end date: optional on your network, required and at most `max_days` away over the internet; Save sends only what changed).
- Errors: a 400 `invalid` shows the server's sentence at its field (the field's name put in words: "The end date is already past."; a refused `kind` in a person's words), a 404 sends back to the list.

The pure part is `DanaConnectorCore` (`tests/test_web_connector.mjs`, on `tests/fixtures/connector_web.json` and `connector_cloud_web.json`).

## The public door

Claude (claude.ai and its apps) calls a connector from Anthropic's servers, so a **cloud** connected app is reached on a listener of its own that can face the internet: `core/connector/door.py`, started by `main.py` when `CONNECTOR_PORT` is set and its settings hold (otherwise it starts nothing and says why in the log, and a cloud app cannot be made). It is a low-level aiohttp server of its own (one handler for every request, `CONNECT` and `OPTIONS *` included), not an application with routes, and not the main one with routes taken out: it has no static files, no `/api`, no `/login`, no webhooks, no health page; it reads no cookie and sends no CORS header. How to put it on the internet: `operations.md`, "Putting the connector on the internet". The reasons: `../../docs/connector.md`, "The network".

### Before Dana's checks

aiohttp reads the request line and headers before any of Dana's code runs; the listener's own protocol (`door._Protocol`) decides what that part does:

- **A request aiohttp cannot parse** (a folded header, a bad request line or version, two lengths, a NUL, a line over 8 KB, more than 128 headers): an empty 400 (`Content-Length: 0`, no `Server`, no echo of the request), the connection closed, counted as `shape`, and one line in the log naming only the kind of error, never the request's bytes. The status line is `HTTP/1.0 400 Bad Request` (aiohttp answers a message it could not read as 1.0); every other answer is `HTTP/1.1`.
- **No answer has a `Server` header** (`door._Request`), malformed or not. **No access log**: a refused request writes no line; one line per call that reached an app.
- **Time**: a request's line and headers must arrive within 10 seconds of their first byte (or of the connection's start: `door.HEAD_SECONDS`), else the connection is closed without an answer; an idle connection is closed after 75 seconds; a TLS handshake (with `CONNECTOR_TLS_CERT`) within 60.
- **`Expect: 100-continue`** is answered only after every check below has passed.

### The checks, in order

| # | Check | Refused with |
|---|---|---|
| 1 | **The source address** in `CONNECTOR_ALLOWED_CIDRS`: the socket's peer, or, when the peer is in `CONNECTOR_TRUSTED_PROXIES`, the one address in `CONNECTOR_CLIENT_IP_HEADER` (a trusted peer without the header, with it twice, or with anything but one address is refused; an IPv4-mapped IPv6 address counts as its IPv4). Arithmetic only: no database, no file | 404, empty (`address`) |
| 2 | **The switch**: every connected app paused (read from memory: "The switch") | 404, empty (`paused`) |
| 3 | **The ceiling**: at most `CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS` (20) requests a second from this address and `CONNECTOR_REQUESTS_PER_SECOND` (50) in all, counted in memory (`ratelimit.Ceiling`) | 429, empty, `Retry-After: 1` (`busy`) |
| 4 | **The path**: `/mcp` exactly (as sent and decoded) | 404, empty (`path`) |
| 5 | **Method**: POST only | 405, empty, `Allow: POST` (the MCP transport's answer for a server with no server stream and no session: `GET` and `DELETE` included) (`shape`) |
| 6 | **No browser**: any `Origin` header | 403, empty (`shape`) |
| 7 | **Shape**: `Content-Type: application/json`; a declared `Content-Length` of at most 256 KB | 415 / 413, empty (`shape`) |
| 8 | **The key**: `Authorization: Bearer <key>`, the key alone in `Authorization`, `X-Api-Key` or `X-Auth-Token` (two different keys are none). No key: refused with no lookup. A key: the in-memory token table; only a stored token's connected app is then looked up (one indexed query), and it must be a cloud app (its `connected_apps` row says so, never the token's label), on, not expired, its user still there | 401 `{"error": "Unauthorized"}`, without `WWW-Authenticate`: exactly the main listener's answer to a wrong key, whatever was wrong. Counted as `token` (unknown, another kind's), or `inactive` (a cloud app of the user's that is paused or expired) |
| 9 | **The body**: read within 10 s, at most 256 KB whatever was declared, one JSON-RPC message (`NaN`, `Infinity` and numbers too large for JSON are a parse error; no answer ever carries them) | 408 empty; 413 / 400 with a JSON-RPC error (as the main `/mcp`) |
| 10 | **The same protocol** as the main `/mcp` (`api.serve`: `protocol.py`, the policy, held calls, the record, the limits), answered within `CONNECTOR_DEADLINE_SECONDS`. If the switch was turned on while it ran, its answer is not given | the paused door's 404 |

Each status has one answer, the same bytes whatever caused it (apart from the `Date` header): every 404 is the same, every 401 is the same, every 429 is the same. Outside the ranges every request is the same 404, whatever its path, method or key. A failure inside the listener is an empty 500 and one line in the log (the exception's type and where), never a page or a trace. A cloud app's key is refused everywhere on the main listener (401, `core/auth.py`), and a local app's key on the connector listener (step 8), so each key works at one door.

**What a refusal costs.** Outside the ranges: arithmetic and a count in memory. The switch is read from the database at most once a second. No key, or one that is no stored token: a dictionary lookup (and the token table's change check, a `stat` and a 28-byte read). A stored token: one indexed lookup of its app. The reviewer's flood (20 connections of wrong keys from inside the ranges) went from about 290 refusals a second, which slowed the main listener's `/api/whoami` from 0.7 ms to a 68 ms median, to about 9,000 a second with the ceiling lifted (2.3 ms) and, with the ceiling's defaults, about 10,000 a second, nearly all 429 (2.1 ms). A flood still costs a connection and a parse each; shedding it before Dana is the edge's job (`operations.md`).

**Unknown keys** count against `door.TOKEN_FAILURES` (`ratelimit.FailureLimit`: 20 per address, 200 overall, in 10 minutes; at most 10,000 addresses remembered, each forgotten once its failures leave the window). Crossing it changes nothing a caller can see: the answer stays the same 401, and a right key is still served. Every Anthropic customer's connectors call from the same ranges, so refusing an address (or everyone) after failures would let any of them lock the owner out, while a 256-bit key is not guessed at any rate. What crossing it does: the log goes quiet for that address, and the admins are told a burst started, then, an hour later, how many wrong keys were refused in that hour ("Notices"). A key of the user's own app that is paused or expired is not a wrong key: it is counted as `inactive` and never feeds the limit or the notices.

**Refusals are counted, not stored**: each one before an app (reasons `paused`, `address`, `path`, `shape`, `token`, `inactive`, `busy`; and `limit` for a limit reached) adds to a count per hour and reason in memory (`connector_refusals`, written every minute, kept `CONNECTOR_LOG_DAYS`), shown by `GET /api/connector/state`. A call that reached an app is in the record, with the real client address (the proxy's header when the proxy is trusted).

### Settings

All read from the environment when the listener starts and when a cloud app is made (`core/connector/network.py`); one that does not hold stops the listener at start and makes cloud apps unavailable, with one sentence saying which and why (in the log, in `cloud.why`, from `bin/dana connector add --cloud`). No setting lets a production listener admit a loopback or private source; the tests pass the listener a config of their own (`dataclasses.replace`).

| Setting | Default | What |
|---|---|---|
| `CONNECTOR_PORT` | unset: no listener | the connector listener's port (not `PORT`) |
| `CONNECTOR_HOST` | `0.0.0.0` | the address it binds (`127.0.0.1` with the tunnel client beside Dana) |
| `CONNECTOR_PUBLIC_URL` | required | the address Claude is given: `https://`, path `/mcp`, no query, no user (`https://connect.example.com/mcp`) |
| `CONNECTOR_ALLOWED_CIDRS` | `160.79.104.0/21,153.61.216.0/21` | the source ranges admitted (Anthropic's published ranges for connectors, IPv4 only; the setting takes IPv6 too). Refused: a range reaching a private, loopback, link-local, CGNAT, unique-local, multicast, reserved or IPv4-mapped address, and ranges holding more than a /16's worth of IPv4 addresses (16 times Anthropic's two /21s) or a /40's worth of IPv6 ones in all |
| `CONNECTOR_CLIENT_IP_HEADER` | unset: the socket's peer | the header a trusted proxy puts the client's one address in. Only `CF-Connecting-IP` (any case): Cloudflare sets it on every request through its edge and overwrites one the client sent. Every other name is refused: a standard header (`Host`, `Authorization`, `X-Forwarded-For`, `Forwarded`), and ones only some proxies set and others pass through (`X-Real-IP`, `True-Client-IP`) |
| `CONNECTOR_TRUSTED_PROXIES` | unset | the CIDRs whose header is believed; required with the header, refused without it. Each inside a loopback, RFC 1918, CGNAT (`100.64.0.0/10`), link-local, IPv6 loopback, unique-local or link-local range, at most a /16 (IPv6: a /48), none overlapping the allowed ranges |
| `CONNECTOR_TLS_CERT`, `CONNECTOR_TLS_KEY` | unset: plain HTTP | the listener's own certificate and key (PEM; both or neither; TLS 1.2 or later), for a port forwarded straight to it; read again within an hour when the files change |
| `CONNECTOR_DEADLINE_SECONDS` | 30 | every call on the listener answers within this: at least 5, at most 90 (under a tunnel's 100-second cap), more than `CONNECTOR_HOLD_SECONDS`; not a number (`nan`, `inf`) is refused |
| `CONNECTOR_REQUESTS_PER_SECOND` | 50 | the ceiling in all (1 to 1000) |
| `CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS` | 20 | the ceiling per source address (1 to the overall one) |
| `CONNECTOR_CALLS_PER_MINUTE` | 60 | per app ("Limits") |
| `CONNECTOR_RESULT_CHARS_PER_DAY` | 2,000,000 | per app |
| `CONNECTOR_HELD_PER_DAY` | 40 | per app |
| `CONNECTOR_SENDS_PER_DAY` | 20 | per app |

`DANA_INSECURE_DEV` refuses the listener: a development server never faces the internet.

### Cloud apps

Made like a local one, with `kind: "cloud"` (the page, `POST /api/connector/apps`, `bin/dana connector add … --cloud`), and only while the settings hold. A cloud app's token is labelled `mcp-cloud`, but what makes it a cloud app's is its `connected_apps` row, at both doors (`users.Identity.app_kind`); no device or script token may take `mcp` or `mcp-cloud` as its label (`users.reserved_label`: a device's name, a pairing's, `bin/dana users tokens issue`), and a token with such a label but no app opens nothing. Its level is `read` unless `act` is asked for; its `allowed` list stays empty (a call that would leave Dana always asks); it always has an end date: 90 days on by default, at most 180, never cleared, and the user is told a week before ("Notices"). Its kind never changes. Its record shows the address each call came from, and a call from a /24 the app never used before tells the user (at most 256 such ranges per app, since the allowed ranges hold at most a /16).

### Limits

Per app, both kinds, at both doors (`core/connector/limits.py`): **60 calls a minute** (counted in memory, a sliding minute), **2,000,000 result characters a day** (the record's `result_chars`), **40 held calls a day** (a call the same as one already open is not counted again), **20 sends a day** (a `send_or_destroy` call run once approved, checked again at approval, by the time the call was made). A day starts at midnight in the server's zone. Past one, the call does nothing and returns an error result that names the limit and when it resets ("This app reached its limit of 20 sends a day in Dana, so nothing was done. It resets at 00:00; do not retry before then.", with `structuredContent` `{"status": "limit_reached", "limit", "most", "resets_at"}`); the user is told once per limit per day. The app's payload carries `limits` and today's `used`.

### Time

On the connector listener every call answers within `CONNECTOR_DEADLINE_SECONDS` (`core/connector/slow.py`): Cloudflare ends a proxied request at 100 seconds. Held calls already answer within `CONNECTOR_HOLD_SECONDS`. Anything slower is never cancelled (a change is never left half made): it runs on, and the call answers `{"status": "working", "action_id": "call-…"}` with a sentence not to repeat it; `get_action_status` with that id answers `working` or, once done, the call's own result (kept 10 minutes, the last 20 per app). A method other than `tools/call` that runs over answers a JSON-RPC error. The main listener has no deadline. Every hop in front must wait longer than the deadline (`operations.md`, "Timeouts on every hop").

### The switch

One server-wide switch pauses every connected app (`core/connector/state.py`, stored in `server_settings` as `connector_paused` and kept in memory): `bin/dana connector pause --all` / `resume --all`, or `PUT /api/connector/state {"paused": true}` (admins). A change made through the server (the page, the phone app, the API) holds at once; one made by another process (the CLI) within a second, the longest the copy in memory is believed (`state.SWITCH_SECONDS`). While it is on: the connector listener answers 404 to everything, the main `/mcp` answers apps 401, held calls cannot be approved (409 `paused`; they can be denied, and expire as usual), and a watch an app made pauses when it fires, as for a paused app. Each app keeps its own state: resuming all brings back the ones that were on.

**What a pause guarantees, and what it cannot recall.** A call already running when the switch goes on finishes the tool it is in (a change is never left half made), but its answer is not given: the app gets the paused door's 404 (the main `/mcp`: 401), and a slow call that ends during the pause keeps no answer for `get_action_status`. Nothing further of that call runs: an `ask_dana` run's next tool is refused as for a paused app (`scope.usable_app`), and a held call cannot be approved. What the tool already did stays done: a message already sent, a device already switched. The record lists it.

## Routes

`core/connector/api.py`; the payloads are captured in `tests/fixtures/connector_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_connector`) and, for cloud apps, limits, the switch and the state, `tests/fixtures/connector_cloud_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_connector_door`).

| Route | What |
|---|---|
| `POST /mcp` | (the main listener; the connector listener's is "The public door") MCP's streamable HTTP transport answered with plain JSON (stateless: no session, no server stream; `GET`, `DELETE` or any other method is 405 for a usable app's token and, for anything else, the same 401 as `POST`, never a redirect to `/login`), versions 2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05; `initialize`, `ping`, `tools/list`, `tools/call`; notifications get 202; no batches. A body over 256 KB is 413; a body that is not JSON, or nests deeper than 64, is a 400 parse error; the app's last use and the first-use notice count only a request that parsed as a call |
| `GET /api/connector/apps` | `{apps, choices, levels, path, kinds, cloud, paused}`: each app `{id, name, addons, level, allowed, state, expired, expires_at, created_at, last_used_at, last_client, calls_today, calls_7d, kind, ends_soon, limits, used}` (`kind` `local` or `cloud`; `ends_soon`: on and ending within a week; `limits` and `used`: `{calls_per_minute, result_chars_per_day, held_per_day, sends_per_day}`, the most and today's use, the minute's for calls); `kinds` `["local", "cloud"]`; `cloud` `{available, why, set_up, url, default_days, max_days, default_expires_at}` (`why`: the sentence when cloud apps cannot be made; `set_up`: `CONNECTOR_PORT` is set, so unavailable means a setting does not hold; `url`: `CONNECTOR_PUBLIC_URL`); `paused`: the switch; `choices`: first core's own tools (`{addon: "", core: true, title: "Dana", about, tools}`: every app has them), then the user's add-ons with marked tools, each `{addon, title, about, tools: [{name, tool, title, class, allowable}]}`; `about` is one line on what an app would get of the add-on, in words (`catalog.about`: its manifest's description, then `catalog.how` from its marked tools' classes and titles: "Read only.", else "Reads", the changes that run at once with Undo ("some calls ask you first" when a `Connector(ask=)` rule may hold one), the tools that ask you first, those that always do; never host names) |
| `POST /api/connector/apps` | `{name, addons, kind?, level?, allowed?, expires_at?}` → 201 `{app, token, path, url}` (the token shown once; `url` the address to give the app: `CONNECTOR_PUBLIC_URL` for a cloud app, null for a local one). `kind` defaults to `local`; `cloud` while cloud apps cannot be made is 400 `invalid` on `kind` with `cloud.why` |
| `PATCH /api/connector/apps/{id}` | `{name?, addons?, level?, allowed?, state?, expires_at?}` → `{app}`; `kind` cannot be changed (400); a cloud app's `allowed` stays empty and its `expires_at` cannot be cleared or set past 180 days (400) |
| `DELETE /api/connector/apps/{id}` | `{ok}`: the token stops working at once |
| `GET /api/connector/apps/{id}/calls?before=&limit=` | `{calls: [{id, at, tool, title, class, arguments, outcome, result_chars, client, held_id?}], next}`, newest first; `title` is the tool's (core's or its add-on's), "" for a name no longer offered |
| `GET /api/connector/held` | `{held: [{id, app: {id, name}, tool, class, card, status, asked_at, expires_at}], paused}`: the caller's waiting ones, and whether they can be approved now |
| `POST /api/connector/held/{id}` | `{action: "approve" \| "deny", read?}` → `{held}` (with `decided_at`, `surface`, the start of `result`); 409 `{error: "read_first", detail, held}` for an approve without `read: true` (only a card that showed the whole text sends it; it still waits: "Approve only on the card"); 409 `{error: "decided", held}` when it was decided or expired already; 409 `{error: "paused", detail, held}` for an approval while every app is paused |
| `GET /api/connector/state` | admins (`manage_server`): `{paused, changed_at, changed_by, changed_by_name, cloud, refused: {week, today, by_reason: {paused, address, path, shape, token, limit, inactive, busy}}}` (`changed_by_name`: who turned the switch on or off, "" when unknown; `inactive`: a key of the user's own cloud app that is paused or expired; `busy`: past the door's ceiling) |
| `PUT /api/connector/state` | admins: `{paused: bool}` → the same as GET |

Everything is the caller's own: another user's app or held call answers 404 like an unknown one. A field that cannot be set: 400 `{"error": "invalid", "field", "detail"}`. Times are in the server's zone.

## What this does not protect against

- **What a device is wired to.** The Home Assistant allow list judges the entity's domain and class, not what it drives. `switch` is not in the default, but a light, a fan or a smart plug can still be wired to anything, and an app allowed to control the home turns it on without asking. Leave a domain out of `connector_domains` when that matters, or do not allow `control_home_device`.
- **What the app's own add-ons hold.** `may_see` keeps another add-on's data out where a tool joins it; text inside the app's own add-ons is still shown (a task's note can quote a call, a knowledge entry a message).
- **What Dana does on its own afterwards.** An event an app's change emits (a task added, a shopping item) is handled as Dana's own work, as the user set it up: a watch the user made on that event acts as theirs.
- **Watches made before this.** A watch made over the connector before watches recorded their app is that app's only when the record shows its making (migration `m0007_app_watches_before`); one made through `ask_dana`, older than the record (90 days) or of an app since removed has no `app_id` and runs as the user's own.
- **A watch the user took over.** Resuming a watch whose app can no longer act makes it the user's: it then acts with all their tools, as any watch of theirs (the page says so first).
- **Reversible changes run at once.** Adding, changing and completing tasks, shopping items, knowledge entries, people's notes and the like run without asking (with Undo and a row in What Dana did): an app that was talked into it can make a mess you undo, not one you approve.
- **What the user approves.** A held call is shown exactly, but the user decides; a convincing card for a bad send is still a send once approved. Approve is offered only on the card (the web, phone and TV card opens a long text first; a notification, a browser push, a live activity, the watch and the car offer Deny and Open: "Approve only on the card"), but Telegram and the web card show up to the whole 8,000 characters, and a long card read in a hurry is still read in a hurry. A signed-in client is trusted to be the card when it says `read`: a client that lies about it (one written to, not Dana's) can still approve.
- **Reading.** An app reads everything its add-ons' read tools return, framed as others' text; the frame tells the other assistant not to obey it, it does not make that assistant careful.
- **A loose name at Dana's own door.** Dana's own agent still sends to a name as WhatsApp or Telegram matches it when sending; the card says so ("picked by this name when it is sent"). Only the connector pins names first.
- **Model work before the OK.** `add_watch_rule` is compiled by Dana's watch model before it is held, so every call costs a model call, a refused one too; and the same request asked twice is compiled twice, so it may make two held calls rather than one.
- **A stolen key within the limits.** A leaked cloud key works from Anthropic's ranges, which every Anthropic customer shares, until the app is paused, removed or ends; it reads what the app may read, up to its limits. Hence read by default, the end date, the notice for a new range and the record. OAuth (step 3) replaces the key.
- **The proxy in front.** A tunnel or CDN that ends TLS (Cloudflare) reads every result in the clear, and its header is what names the client: a wrong `CONNECTOR_TRUSTED_PROXIES` believes anyone's header (`operations.md`).
- **Before the checks.** aiohttp parses the request line and headers before any of Dana's code runs: a malformed request is answered (an empty 400) before the source address is known, so its status line (`HTTP/1.0 400`) is the one answer that differs from a refusal of the same address; and every request, refused or not, costs a connection and a parse. A flood is the edge's to stop.
- **A shared proxy.** The source check believes `CF-Connecting-IP` from `CONNECTOR_TRUSTED_PROXIES`: a gateway there that does not strip the header from everyone else's requests lets anyone name any client (`operations.md`, "A shared gateway").
- **Inside `ask_dana`.** The limits count the app's own calls: an `ask_dana` call counts once (a call, its result's size), not the tool calls its run makes; what that run would send still asks the user first, in the chat's approval.

## Using it

```bash
bin/dana connector add <user> "Claude Code" --addons tasks
claude mcp add --transport http dana https://<your dana>/mcp --header "Authorization: Bearer <the token>"
```

Claude (claude.ai and its apps) calls from Anthropic's servers, not from your device, so it needs the public door ("The public door"; `operations.md`, "Putting the connector on the internet"):

```bash
bin/dana connector add <user> Claude --addons money,phone --cloud   # prints the key once and CONNECTOR_PUBLIC_URL
```

Then in Claude: Settings → Connectors → Add custom connector, the address `CONNECTOR_PUBLIC_URL`, sign-in "API key", the key. On a private network only clients that run on it, such as Claude Code, can connect to the main listener.
