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
- the service's domain is the entity's (anything else is refused before this: below);
- the entity's domain is in `connector_domains` (default `light, fan, climate, media_player, cover`; not `switch`, which may drive a gate, a boiler or a door strike: a user whose switches are safe adds it);
- the service is an ordinary state service of that domain (`APP_SERVICES`): on / off / toggle for every domain; a fan's speed, direction, oscillation and preset; a climate's temperature, mode, fan, humidity, preset and swing; a media player's volume, mute, source, play / pause / stop / next / previous, shuffle and repeat (not `play_media`); a cover's open / close / stop / position and their tilt forms;
- a cover's device class (as Dana has read it) is in `connector_cover_classes` (default `awning, blind, curtain, shade, shutter, window`); a cover with no class asks.

Everything else asks: scripts, scenes, automations, buttons, locks, alarms, any other domain, any other service, a service that takes no entity. Dana's own agent is not changed by it.

 Names are `verb_object` from one vocabulary (`list_`, `search_`, `get_`, `read_`, `add_`, `update_`, `delete_`, `send_`, and a few actions: `dismiss_`, `snooze_`, `accept_`, `pause_`, `resume_`, `control_`, `open_`, `set_`); titles two to five words, verb first. Never marked (a test fails if one is): `run_python`, `run_kubectl`, `run_code`, the browser's tools, `control_android_tv`, `remember_info`, `forget_info`, `share_item`, `sync_money`, `set_dashboard`, `use_tools`, `request_user_selection`, `summarize_telegram_unread`.

## What a call may do

Every call of an add-on's tool goes through `policy.decide(app, user, tool, args)`: **run**, **hold** or **refuse**. The rule is `registry.needs_confirmation(name, args, untrusted=True)`, Dana's own rule for a turn that carries others' text (the other assistant may have read a web page a minute ago): reads and changes run (a change keeps its undo and goes to "What Dana did" with why `connector`, the app's id and name), `confirm` calls and `acts_outside` calls are held. The one exception is the app's `allowed` list: an `acts_outside` tool listed there runs, unless its `Connector(ask=)` rule matches these arguments. Only an `acts_outside` tool with no `confirm` rule and no `ask=True` can be put in `allowed`; anything else is refused there (400). A tool the app does not see answers like an unknown one (JSON-RPC -32602); the arguments are checked against the tool's input schema before the policy decides (`core/connector/arguments.py`: unknown or missing arguments, types, `enum` / `const`, `anyOf`, array items; a whole number is never a boolean; a value nested deeper than 32 levels, or a `$ref` that comes back to itself without reading the value, is refused), and a bad call is refused with one sentence naming the argument ("attic_pick: shelf must be one of top, bottom."). Then the tool's `pin` (above) makes the arguments exact, and the policy decides on them; the held call stores, shows and later runs the pinned arguments, and "the same call" compares them.

Over the connector some calls always ask (`Connector(ask=)`): `update_person` when it sets `add_phone`, `add_alias` or `rename_to` (who a message reaches, or by what name); `accept_call_suggestion` unless the suggestion is a plain task and the app sees the tasks add-on (anything else writes outside the app's add-ons); `pause_watch_rule` unless the app made the watch (the user's own may make sure something happens); `open_on_tv` when `what` or `app` is a link, or the player is not one of the user's media players as Dana last read them; and every `add_watch_rule` and `resume_watch_rule` (a watch acts later, with nobody watching: neither can be put in `allowed`).

Targets are pinned before anything is decided (`Connector(pin=)`): a send's recipient becomes one chat id (Telegram: `id:<id>`, and a pinned id that is gone is an error, never a lookup by name), `delete_task`'s item one task id, `update_person`'s person one person id (nobody matching stays a name: the person is created), `accept_call_suggestion`'s suggestion its exact id (a prefix is matched literally: `%` and `_` are no wildcards), `control_home_device` refused unless it names exactly one entity and a service of that entity's own domain with no other target in `service_data` (`entity_id`, `area_id`, `device_id`, `floor_id`, `label_id`; `homeassistant.*`, `hassio.*` or `script.*` on a light cannot even be asked for), `open_on_tv` refused for any link but a web one (`http`, `https`, `www.`: no app deep link, `intent:` or `file:`), and `add_watch_rule`'s request the compiled watch (docs/watches.md, "Made by a connected app": the card shows it, approving stores exactly it, a request that does not compile within the app's add-ons is refused). `test_connector_tools` requires every marked tool that can be held to have a pin or to be on its short reviewed list saying why its target is already exact.

## One rule for every path

Whatever is done for a connected app, by any path, is decided by the same policy and sees the same add-ons. The app is carried with the work (`registry.for_app`, a context variable set by `core/connector/scope.py` `acting_for`, holding the user it is for; tasks started inside keep it), on every path:

- **A direct call** (`POST /mcp` `tools/call`, core's own tools, a held call once approved).
- **`ask_dana`, and any run in the app's session** (`session_runner`'s run context: `scope.app_of_run`, from the session id, from the work that starts the run when that work is the same user's, or from the open prompt's `for_app` when it resumes). A run for another user started inside an app's work is that user's own work (`scope.runs_in`: `registry.own_work`).
- **A watch the app made** (the watch records `app_id`; every fire runs inside `acting_for`, below).

Inside it, `registry` lists and runs only the app's tools, and every tool call Dana's agent makes goes through `policy.judge_in_run`: the same `policy.judge` a direct call goes through (the schema check, the pin, `decide`, the card-length check), one call at a time. A call `judge` refuses comes back to the agent as the tool's error (the reason, as the app would read it); a call it holds becomes the chat's approval, made from the pinned arguments; a card too long to read in full is declined, never asked. `core.addons.may_see(addon)` answers whether the work may see an add-on's data (always yes for Dana's own work): a tool that joins another add-on's data asks it (`people` leaves out calls, messages, suggestions, the brief and contact stats without `phone`, tasks without `tasks`; the people proposal card on Now; `get_call_transcript`'s linked tasks; `list_projects`' task counts; `get_user_context`'s `own_accounts`, only the app's add-ons; `accept_call_suggestion` asks for anything outside them), and `registry.providers` offers only the providers of add-ons it may see, and `registry.event_types` only the events it may see (`registry.may_see_event`: its add-ons' and, of core's, the car, the wake-up and, with tasks, the places). An event handler runs as Dana's own work (`registry.own_work`): it serves the user, whoever caused the event.

**A watch made by an app** (`add_watch_rule`) is compiled in the app's scope before it is held, and records the app. Each fire runs as that app's work: its runs untrusted under the app's policy with the app's tools, a `tool` action never `act_and_tell` (always through a run that asks), an `agent` action always `ask_first`, a task action skipped unless the app sees tasks. A fire on an event of an add-on the app may not see, or when the app is paused, expired or removed, pauses the watch instead, runs nothing and tells the user once; the Watches page shows "‹app› asked (a connected app)" where it shows what the user said, and the user resuming it once its app cannot act makes it theirs. An app lists its own watches and the user's whose every event it may see (docs/watches.md, "Made by a connected app"). `update_watch` is not marked.

### Whose words

Nothing a connected app says is ever learned from or read as the user's own words. A session holds an app's words when it is the app's own (`connector-<app id>`) or when work done for an app wrote into it (a watch the app made: `sessions.for_app`, core migration `m0020_session_app`, set by `core.session.append_history` inside the app's work and never cleared). Every reader that takes sessions' user messages as the user speaking reads them through `core.session.owner_histories`, which leaves those out: the About learner (`addons/about/learner.py`) and the watch offers (`addons/watches/offers.py`, "Repeated asks"); `test_connector` fails when another module selects `history` from `sessions` (only `core/session.py` and the chats list may). The rest, checked: learned phrases learn nothing from an app's run (every run done for an app is untrusted, and an untrusted turn is never learned from: `core/shortcuts.py`); the chats list shows an app's session with source `app` and its name; Now's and the follow-up push's prompts say which app asks (`approval_text.asked_by`); "What Dana did" names the app (why `connector`); the briefing, the weekly review, people's timelines, jobs and the knowledge add-on read no session; rows an app wrote (tasks, shopping items) are marked as the app's ("Text an app wrote"). An app's run never writes the shared thread.

**Rows an app wrote.** The text an app's "changes" tools write stays marked as the app's (`core/authorship.py`): each add-on whose marked tool writes free text Dana later reads keeps a `written_by_app` column (the app's id; `''` the user's) on that row, set when an app's work writes the text (a direct call, an approved held call, an `ask_dana` run, a watch the app made) and cleared when the user changes it (an undo gives the text back to whoever wrote it). Today: tasks (title, note: `add_task`, `update_task`, and a task `accept_call_suggestion` makes with the app's own title), shopping items (name, note: `add_shopping_items`; `update_shopping_items` writes no text), knowledge entries (title, body, fields: `add_knowledge_item`, `update_knowledge_item`) and people (name, relation, notes: `update_person`). Dana's own agent reads that text framed as others' words, naming the app (`list_tasks`, `get_shopping_list`, `get_knowledge_item`, `get_person`, the person a chat was opened from, a person's brief); payloads carry `added_by_app` (the app's name, `null` for the user's; "a connected app" once it is removed): tasks, shopping items, knowledge entries, people and a reminder's `data.reminders[]`; the web's reminders and shopping list say "added by ‹app›" quietly, and a reminder's text ends "(added by ‹app›)". A watch an app made already runs as the app's (`watches.app_id`).

## Held calls

A call that must ask becomes a held call (`held_calls`): the app, the tool, its (pinned) arguments, the approval card (`core/approval_text.describe`), a status and, once run, the result. The card carries the whole title, text and facts, each at most 8,000 characters (`core.addons.hooks.CARD_MAX`); a call whose card would be longer is refused with a sentence and never held, so nobody approves what they could not read. A title is never cut silently: a value its sentence cuts (`isolate` / `quoted` past their limit) is added whole as the fact "In full" (`hooks.collect_cuts`). Each fact is one line (`hooks.one_line`: a value cannot draw what looks like more of the card); the body keeps its lines. Every marked tool that can be held has a card of its own (`describe=`) naming what it does with every argument that matters (`test_connector_tools`): `accept_call_suggestion` says what accepting makes (a task, a calendar event or another add-on's change, with its title, time, place, reminders and the whole text, and where it was suggested from), `pause_watch_rule` / `resume_watch_rule` which watch and what it does, `control_home_device` the exact service (`Service: light.turn_on`), `open_on_tv` the whole link, `set_tv_volume` every change. A send's card says exactly where it goes, at both doors: a person's name with their number or chat id, a group as "the group ‘name’ (id)", and what a message replies to; at Dana's own door a name not yet matched to a chat is shown as given, with the fact "Chat: picked by this name when it is sent".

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

What can still approve, and what it takes: `POST /api/connector/held/{id}` (a held call: Now, the Connected apps page, the phone's and the TV's card), `POST /api/now/act` with any other `device` and `POST /api/assistant/approve` (a prompt: Now's card, the chat's card), each only with the user's own credentials (Bearer token or session cookie; an action token is accepted only on the two `/api/followup/` routes); and Telegram's ✅ on a held call's message, which shows the whole card, from the user's own chat. The server cannot tell the card from another screen of the same signed-in app: the phone's car and watch bridge never send an approve of a held call (the car offers only the no; the bridge refuses one from the watch), but a phone build from before this rule can still approve a short held call from the car or the watch through the card's route.

**Notices** (`core.notify`, kind `notify`, each opening `/#connector`; once each, marked in `connector_notices`; `core/connector/notices.py`): an app's first call ever ("Claude just used Dana for the first time…"; `apps.touch` says which call was the first); a cloud app's call from a range it never called from (its /24, /48 for IPv6; the first call's range is known without a notice); a limit reached (once per limit per day); a cloud app's end date a week away (once per end date, checked hourly); a held call that expired unanswered (the outcome push carries it as its text, so Telegram and the phone say it too); and, to the admins (`manage_server`), a burst of wrong keys on the connector listener (at most hourly).

**While every app is paused** (the switch, "The public door"), a held call cannot be approved (`POST /api/connector/held/{id}` approve → 409 `{"error": "paused", "detail", "held"}`, the call left waiting; Telegram's Approve answers the same sentence); deny works, and unanswered calls expire as usual.

## Results

A result is text. The result of an `untrusted_result` tool, of a tool marked `Connector(others_text=True)` (`list_tasks`, `get_shopping_list`, `list_home_devices`, `list_media_players`, the sends, …) and of core's `search`, `get_today_overview`, `list_live_activities` and `ask_dana` goes out inside `core.text.untrusted`'s frame (a result the tool framed itself is not framed again); `test_connector_tools` requires every marked tool to be framed or on its short reviewed list of tools that return only what the user wrote or Dana computed. Every result is capped as Dana's agent caps a tool's (`MAX_TOOL_RESULT_CHARS`). A tool that failed (it raised, or its text starts with "Error") is `isError: true` with one sentence a person can read (`core/tool_failure.py`); an exception's own text never reaches the app, and each failure is logged in one line. Text Dana did not write never leaves outside a frame, errors included: a failure given in the tool's own first sentence (which can quote a chat's name or a task's title) goes out framed (`tools.failed_sentence`; Dana's plain sentences, "WhatsApp didn't answer.", are not); a pin's refusal that lists candidates (`send_whatsapp_message`, `send_telegram_message`, `delete_task`) frames the list and keeps its own instruction outside; an `ask_dana` waiting for the user frames the approval's title or the pick's prompt. The server's `instructions` say what Dana is, that `get_user_context` says who the user is, that some calls wait for approval (and `get_action_status`), and what the fences mean.

### Codes and card numbers

A connected app never reads a verification or login message, nor a whole card number (`core/text_guard.py`). A message that reads like one is replaced whole by one line, "[A verification or login message was hidden from this app.]": a word such as code, OTP, passcode, password, PIN, verify, confirm, sign in, log in, security, 2FA, one-time, קוד, אימות, סיסמה, כניסה, התחברות, חד פעמי, אישור (with Hebrew's prefixes) with a code-like group within 60 characters (4 to 8 digits, a space or dash between groups at most; letters and digits mixed, `G-482913`, `X7K9P2`; capitals right after "code"); a sign-in, reset or verify link that carries a long token; every message of Telegram's own service account (777000); a code-like group in an SMS from a short code or an alphanumeric sender (a phone notification of an SMS app). A code-like group is never a price or an amount (a currency or `%` beside it, a decimal or thousands separator), a date, a time, a year (1900–2099), a phone number (9 digits or more, or after `+`), a reference (`#48291`) or part of a word. A card number (13 to 19 digits, spaces or dashes between groups, passing the Luhn check) is cut to its last four (`•••• 1111`) in every result.

It is applied where "One rule for every path" is: `registry.execute` guards a tool's result inside any of an app's work (a direct call, a held call once approved, an `ask_dana` run, a watch the app made), so Dana's agent working for an app never reads the code either; the add-ons that list messages guard each message where they know where it ends and who sent it (`core.addons.shown_to_app`: WhatsApp's `format_message`, Telegram's `read_telegram_chat`, the phone's notification lines); and `protocol.call` guards every reply on its way out (inside each frame of others' text; card numbers everywhere), which covers core's `search`, `get_today_overview`, `list_live_activities`, `ask_dana`'s reply and `get_action_status`. Guarding twice changes nothing more. Dana's own agent reads every message as it is. It is a net, not a guarantee: a code worded in a way it does not know, split across messages, in an image or a voice note's words it was not given, reaches the app.

## The record

Every call of every app, reads included (`connector_calls`): when, the app, the tool, its class, the arguments (JSON, each text cut to 200 characters, the whole to 1,000; values of keys that look secret, such as `token`, `password`, `api_key`, shown as "…": `core.text.secret_key`, the same rule that hides them on the approval card, for both doors), the outcome (`ran`, `held`, `approved`, `denied`, `expired`, `refused`, `failed`; a held call's row is settled when it ends), the result's size and the client's address. Kept `CONNECTOR_LOG_DAYS` (90), pruned at most hourly as rows are written. Removing an app removes its record.

## The page

**Connected apps** (`static/connector.js`, `static/connector.css`; the core screen `connector`, `/#connector`), under Settings → This Dana beside Devices; the MCP servers page (the `mcp` add-on) links to it in one line. It reads only the routes below.

- **Waiting for you** (when `GET /api/connector/held` has any): each held call as the shared approval card, drawn exactly as Now draws the same call (`DanaCards.approvalView` of the card and `DanaCards.approvalHtml`, `static/app-cards-core.js`): its title and question already name the app that asks (`card.asker`), the card's own yes / no. An answer (`POST /api/connector/held/{id}`) replaces the card with what happened ("Approved. <the start of the result>", "Denied. Nothing was done."); a 409 `decided` closes it the same way with what had already happened ("Already approved elsewhere.", "It expired before an answer.").
- **The list**: one row per app: its name, its level in words ("Reads only" / "Reads and acts") · the add-ons it sees by title, when it was last used · its calls today (where from and the week's count are on the app's own view), its state at the end (On, Paused, Expired). Empty: one sentence (add Claude or Claude Code to let it use your Dana) and Add.
- **Add** (a dialog): the name, the add-ons of `choices` (core's own group left out), each with the server's line on what the app would get of it (`about`: "Task lists, reminders and their triggers. Reads; add a task and update a task run at once, with Undo; delete a task always asks you first."), the level (reads only by default). On 201 the dialog shows the token once with Copy, the address (`location.origin` + `path`, as Devices does for pairing) and the steps for Claude (Settings → Connectors → Add custom connector, sign-in "API key"; with the note that Claude calls from Anthropic's servers and so needs a public HTTPS address) and Claude Code (`claude mcp add --transport http dana <address> --header "Authorization: Bearer <token>"`); closing it drops the token from the page.
- **One app** (opened in place, as an add-on on the Add-ons page: the header names it, its back arrow returns to the list), in this order: its level, add-ons, state and last use; Pause / Resume (none when expired: its note says to set a later date) and Remove (a confirm: the token stops at once); **Its record**: the calls newest first, ten at a time ("Show older" with `next`): when, then what the call was about on its own line (the first line of its message, title, item or request, never an id: `argHint`), the tool's title as the server gives it, the outcome in words; a row opens to the arguments as recorded, label and value; **What it may do**: core's own tools first (the payload's core group, titled "Dana"), then by add-on, each group with its `about` line and each tool's title and class in words (Reads; Changes, with Undo; Asks you first; Always asks you first; core's `ask_dana`: anything outside Dana asks you first; at level `read` only the reading tools), a "Without asking" switch on the tools whose `allowable` is true (it PATCHes the whole `allowed` list); **Settings** last (name, add-ons, level, an optional end date; Save sends only what changed).
- Errors: a 400 `invalid` shows the server's sentence at its field (the field's name put in words: "The end date is already past."), a 404 sends back to the list.

The pure part is `DanaConnectorCore` (`tests/test_web_connector.mjs`, on `tests/fixtures/connector_web.json`).

## The public door

Claude (claude.ai and its apps) calls a connector from Anthropic's servers, so a **cloud** connected app is reached on a listener of its own that can face the internet: `core/connector/door.py`, started by `main.py` when `CONNECTOR_PORT` is set and its settings hold (otherwise it starts nothing and says why in the log, and a cloud app cannot be made). It is its own aiohttp application, not the main one with routes taken out: it has no static files, no `/api`, no `/login`, no webhooks, no health page; it reads no cookie, sends no CORS header and no `Server` header. How to put it on the internet: `operations.md`, "Putting the connector on the internet". The reasons: `../../docs/connector.md`, "The network".

### The checks, in order

Every path but `/mcp`, every method: **404, empty body** (the same bytes whatever the path). On `/mcp`:

| # | Check | Refused with |
|---|---|---|
| 1 | **The switch**: every connected app paused | 404, empty |
| 2 | **The source address** in `CONNECTOR_ALLOWED_CIDRS`: the socket's peer, or, when the peer is in `CONNECTOR_TRUSTED_PROXIES`, the one address in `CONNECTOR_CLIENT_IP_HEADER` (a trusted peer without the header, with it twice, or with anything but one address is refused; an IPv4-mapped IPv6 address counts as its IPv4) | 404, empty, before the body or a key is read |
| 3 | **Method**: POST only | 405, empty, `Allow: POST` (the MCP transport's answer for a server with no server stream and no session: `GET` and `DELETE` included) |
| 4 | **No browser**: any `Origin` header | 403, empty, logged |
| 5 | **Shape**: `Content-Type: application/json`; a declared `Content-Length` of at most 256 KB | 415 / 413, empty |
| 6 | **The key**: `Authorization: Bearer <key>`, the key alone in `Authorization`, `X-Api-Key` or `X-Auth-Token` (two different keys are none), of a cloud app that is on, not expired, its user still there | 401 `{"error": "Unauthorized"}`, without `WWW-Authenticate`: exactly the main listener's answer to a wrong key, whatever was wrong (unknown, a local app's, a session's, paused, expired) |
| 7 | **The body**: read within 10 s, at most 256 KB whatever was declared, one JSON-RPC message | 408 empty; 413 / 400 with a JSON-RPC error (as the main `/mcp`) |
| 8 | **The same protocol** as the main `/mcp` (`api.serve`: `protocol.py`, the policy, held calls, the record, the limits), answered within `CONNECTOR_DEADLINE_SECONDS` | |

A failure inside the listener is an empty 500 and one line in the log, never a page or a trace. A cloud app's key is refused everywhere on the main listener (401, `core/auth.py`), and a local app's key on the connector listener (step 6), so each key works at one door.

**Wrong keys** count against `door.TOKEN_FAILURES` (`ratelimit.FailureLimit`: 20 per address, 200 overall, in 10 minutes). Crossing it changes nothing a caller can see: the answer stays the same 401, and a right key is still served. Every Anthropic customer's connectors call from the same ranges, so refusing an address (or everyone) after failures would let any of them lock the owner out, while a 256-bit key is not guessed at any rate. What crossing it does: the log goes quiet for that address, and the admins get one notice (at most hourly). Every key, right or wrong, costs one database lookup, so the time of a refusal says nothing about why.

**Refusals are counted, not stored**: each one before an app (reasons `paused`, `address`, `path`, `shape`, `token`; and `limit` for a limit reached) adds to a count per hour and reason (`connector_refusals`, written every minute, kept `CONNECTOR_LOG_DAYS`), shown by `GET /api/connector/state`. A call that reached an app is in the record, with the real client address (the proxy's header when the proxy is trusted).

### Settings

All read from the environment on each use (`core/connector/network.py`); one that does not hold stops the listener at start and makes cloud apps unavailable, with one sentence saying which and why (in the log, in `cloud.why`, from `bin/dana connector add --cloud`).

| Setting | Default | What |
|---|---|---|
| `CONNECTOR_PORT` | unset: no listener | the connector listener's port (not `PORT`) |
| `CONNECTOR_HOST` | `0.0.0.0` | the address it binds |
| `CONNECTOR_PUBLIC_URL` | required | the address Claude is given: `https://`, path `/mcp`, no query, no user (`https://connect.example.com/mcp`) |
| `CONNECTOR_ALLOWED_CIDRS` | `160.79.104.0/21,153.61.216.0/21` | the source ranges admitted (Anthropic's published ranges for connectors, IPv4 only; the setting takes IPv6 too); `/0` is refused |
| `CONNECTOR_CLIENT_IP_HEADER` | unset: the socket's peer | the header a trusted proxy puts the client's one address in (`CF-Connecting-IP`); `X-Forwarded-For`, `Forwarded` and `Via` are refused (lists anyone can start) |
| `CONNECTOR_TRUSTED_PROXIES` | unset | the CIDRs whose header is believed; required with the header, refused without it |
| `CONNECTOR_TLS_CERT`, `CONNECTOR_TLS_KEY` | unset: plain HTTP | the listener's own certificate and key (PEM; both or neither; TLS 1.2 or later), for a port forwarded straight to it; read again within an hour when the files change |
| `CONNECTOR_DEADLINE_SECONDS` | 30 | every call on the listener answers within this (at most 90, under a tunnel's 100-second cap) |
| `CONNECTOR_CALLS_PER_MINUTE` | 60 | per app ("Limits") |
| `CONNECTOR_RESULT_CHARS_PER_DAY` | 2,000,000 | per app |
| `CONNECTOR_HELD_PER_DAY` | 40 | per local app |
| `CONNECTOR_CLOUD_HELD_PER_DAY` | 15 | per cloud app (reachable from the internet) |
| `CONNECTOR_SENDS_PER_DAY` | 20 | per app |
| `CONNECTOR_ASKS_PER_DAY` | 50 | per app: `ask_dana` calls |
| `CONNECTOR_MODEL_CALLS_PER_DAY` | 100 | per app: calls of tools marked `Connector(model=True)` |

`DANA_INSECURE_DEV` refuses the listener: a development server never faces the internet.

### Cloud apps

Made like a local one, with `kind: "cloud"` (the page, `POST /api/connector/apps`, `bin/dana connector add … --cloud`), and only while the settings hold. A cloud app's token is labelled `mcp-cloud`; its level is `read` unless `act` is asked for; its `allowed` list stays empty (a call that would leave Dana always asks); it always has an end date: 90 days on by default, at most 180, never cleared, and the user is told a week before ("Notices"). Its kind never changes. Its record shows the address each call came from, and a call from a /24 the app never used before tells the user.

### Limits

Per app, both kinds, at both doors (`core/connector/limits.py`): **60 calls a minute** (counted in memory, a sliding minute), **2,000,000 result characters a day** (the record's `result_chars`), **40 held calls a day** (15 for a cloud app; a call the same as one already open is not counted again), **20 sends a day** (a `send_or_destroy` call run once approved, checked again at approval, by the time the call was made), **50 `ask_dana` calls a day** (refused ones not counted, running ones counted) and **100 model-backed calls a day** (calls of the tools marked `Connector(model=True)`, refused ones too, running ones counted). A day starts at midnight in the server's zone. Past one, the call does nothing and returns an error result that names the limit and when it resets ("This app reached its limit of 20 sends a day in Dana, so nothing was done. It resets at 00:00; do not retry before then.", with `structuredContent` `{"status": "limit_reached", "limit", "most", "resets_at"}`); the user is told once per limit per day. The app's payload carries `limits` and today's `used` (`calls_per_minute`, `result_chars_per_day`, `held_per_day`, `sends_per_day`, `asks_per_day`, `model_calls_per_day`).

**Model spend.** Every limit is checked before anything that may call Dana's model (`protocol.call`): the arguments against the schema (and an `ask_dana` message of at most 8,000 characters), then the limits (calls a minute, result characters, model-backed calls, held calls a day and the open ones), then the pin (which compiles a watch) and the policy. A tool that calls the model for an app must say so with `Connector(model=True)`; its calls count against the model-backed limit. The rule is held at the model call itself (`core/budget.py` `for_app_check`, which `core.llm` and the agent's own completion ask first): inside an app's call of a tool not so marked, a model call is refused (`budget.NotDeclared`, logged; the app gets the plain failure sentence), so a new tool cannot spend for an app uncounted. A tool whose pin calls the model (`add_watch_rule`'s compile) counts its refused calls as held calls too, so requests that never compile are held to the same day's limit. Work for an app counts against the month's model budget (docs/usage.md, "Monthly budget") like any of Dana's, and once it is spent every model call made for an app is refused whatever its purpose (an app's work never counts as started by the user): `ask_dana` and model-backed tools answer "This month's model budget in Dana is spent, so nothing was done…" before anything runs. Dana's own agent is not affected.

### Time

On the connector listener every call answers within `CONNECTOR_DEADLINE_SECONDS` (`core/connector/slow.py`): Cloudflare ends a proxied request at 100 seconds. Held calls already answer within `CONNECTOR_HOLD_SECONDS`. Anything slower is never cancelled (a change is never left half made): it runs on, and the call answers `{"status": "working", "action_id": "call-…"}` with a sentence not to repeat it; `get_action_status` with that id answers `working` or, once done, the call's own result (kept 10 minutes, the last 20 per app). A method other than `tools/call` that runs over answers a JSON-RPC error. The main listener has no deadline.

### The switch

One server-wide switch pauses every connected app (`core/connector/state.py`, stored in `server_settings` as `connector_paused`, read on every request): `bin/dana connector pause --all` / `resume --all`, or `PUT /api/connector/state {"paused": true}` (admins). While it is on: the connector listener answers 404 to everything, the main `/mcp` answers apps 401, held calls cannot be approved (409 `paused`; they can be denied, and expire as usual), and a watch an app made pauses when it fires, as for a paused app. Each app keeps its own state: resuming all brings back the ones that were on.

## Routes

`core/connector/api.py`; the payloads are captured in `tests/fixtures/connector_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_connector`) and, for cloud apps, limits, the switch and the state, `tests/fixtures/connector_cloud_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_connector_door`).

| Route | What |
|---|---|
| `POST /mcp` | (the main listener; the connector listener's is "The public door") MCP's streamable HTTP transport answered with plain JSON (stateless: no session, no server stream; `GET`, `DELETE` or any other method is 405 for a usable app's token and, for anything else, the same 401 as `POST`, never a redirect to `/login`), versions 2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05; `initialize`, `ping`, `tools/list`, `tools/call`; notifications get 202; no batches. A body over 256 KB is 413; a body that is not JSON, or nests deeper than 64, is a 400 parse error; the app's last use and the first-use notice count only a request that parsed as a call |
| `GET /api/connector/apps` | `{apps, choices, levels, path, kinds, cloud, paused}`: each app `{id, name, addons, level, allowed, state, expired, expires_at, created_at, last_used_at, last_client, calls_today, calls_7d, kind, ends_soon, limits, used}` (`kind` `local` or `cloud`; `ends_soon`: on and ending within a week; `limits` and `used`: `{calls_per_minute, result_chars_per_day, held_per_day, sends_per_day}`, the most and today's use, the minute's for calls); `kinds` `["local", "cloud"]`; `cloud` `{available, why, url, default_days, max_days, default_expires_at}` (`why`: the sentence when cloud apps cannot be made; `url`: `CONNECTOR_PUBLIC_URL`); `paused`: the switch; `choices`: first core's own tools (`{addon: "", core: true, title: "Dana", about, tools}`: every app has them), then the user's add-ons with marked tools, each `{addon, title, about, tools: [{name, tool, title, class, allowable}]}`; `about` is one line on what an app would get of the add-on, in words (`catalog.about`: its manifest's description, then `catalog.how` from its marked tools' classes and titles: "Read only.", else "Reads", the changes that run at once with Undo ("some calls ask you first" when a `Connector(ask=)` rule may hold one), the tools that ask you first, those that always do; never host names) |
| `POST /api/connector/apps` | `{name, addons, kind?, level?, allowed?, expires_at?}` → 201 `{app, token, path, url}` (the token shown once; `url` the address to give the app: `CONNECTOR_PUBLIC_URL` for a cloud app, null for a local one). `kind` defaults to `local`; `cloud` while cloud apps cannot be made is 400 `invalid` on `kind` with `cloud.why` |
| `PATCH /api/connector/apps/{id}` | `{name?, addons?, level?, allowed?, state?, expires_at?}` → `{app}`; `kind` cannot be changed (400); a cloud app's `allowed` stays empty and its `expires_at` cannot be cleared or set past 180 days (400) |
| `DELETE /api/connector/apps/{id}` | `{ok}`: the token stops working at once |
| `GET /api/connector/apps/{id}/calls?before=&limit=` | `{calls: [{id, at, tool, title, class, arguments, outcome, result_chars, client, held_id?}], next}`, newest first; `title` is the tool's (core's or its add-on's), "" for a name no longer offered |
| `GET /api/connector/held` | `{held: [{id, app: {id, name}, tool, class, card, status, asked_at, expires_at}], paused}`: the caller's waiting ones, and whether they can be approved now |
| `POST /api/connector/held/{id}` | `{action: "approve" \| "deny"}` → `{held}` (with `decided_at`, `surface`, the start of `result`); 409 `{error: "decided", held}` when it was decided or expired already; 409 `{error: "paused", detail, held}` for an approval while every app is paused |
| `GET /api/connector/state` | admins (`manage_server`): `{paused, changed_at, changed_by, cloud, refused: {week, today, by_reason: {paused, address, path, shape, token, limit}}}` |
| `PUT /api/connector/state` | admins: `{paused: bool}` → the same as GET |

Everything is the caller's own: another user's app or held call answers 404 like an unknown one. A field that cannot be set: 400 `{"error": "invalid", "field", "detail"}`. Times are in the server's zone.

## What this does not protect against

- **What a device is wired to.** The Home Assistant allow list judges the entity's domain and class, not what it drives. `switch` is not in the default, but a light, a fan or a smart plug can still be wired to anything, and an app allowed to control the home turns it on without asking. Leave a domain out of `connector_domains` when that matters, or do not allow `control_home_device`.
- **What the app's own add-ons hold.** `may_see` keeps another add-on's data out where a tool joins it; text inside the app's own add-ons is still shown (a task's note can quote a call, a knowledge entry a message).
- **What Dana does on its own afterwards.** An event an app's change emits (a task added, a shopping item) is handled as Dana's own work, as the user set it up: a watch the user made on that event acts as theirs.
- **Watches made before this.** A watch made over the connector before watches recorded their app is that app's only when the record shows its making (migration `m0007_app_watches_before`); one made through `ask_dana`, older than the record (90 days) or of an app since removed has no `app_id` and runs as the user's own.
- **A watch the user took over.** Resuming a watch whose app can no longer act makes it the user's: it then acts with all their tools, as any watch of theirs (the page says so first).
- **Reversible changes run at once.** Adding, changing and completing tasks, shopping items, knowledge entries, people's notes and the like run without asking (with Undo and a row in What Dana did): an app that was talked into it can make a mess you undo, not one you approve.
- **What the user approves.** A held call is shown exactly, but the user decides; a convincing card for a bad send is still a send once approved. Approve is offered only on the card (the web, phone and TV card opens a long text first; a notification, a browser push, a live activity, the watch and the car offer Deny and Open: "Approve only on the card"), but Telegram and the web card show up to the whole 8,000 characters, and a long card read in a hurry is still read in a hurry. A signed-in client is trusted to be the card: an older phone build's car or watch can still approve a short held call through `POST /api/connector/held/{id}`.
- **Reading.** An app reads everything its add-ons' read tools return, framed as others' text; the frame tells the other assistant not to obey it, it does not make that assistant careful.
- **A loose name at Dana's own door.** Dana's own agent still sends to a name as WhatsApp or Telegram matches it when sending; the card says so ("picked by this name when it is sent"). Only the connector pins names first.
- **Model work before the OK.** `add_watch_rule` is compiled by Dana's watch model before it is held, so every call costs a model call, a refused one too (each counts as a held call and a model-backed call, so at most the held calls a day are compiled); and the same request asked twice is compiled twice, so it may make two held calls rather than one.
- **What an event sets off.** A model call made by Dana's own handling of an event an app's change emitted (a watch matching a new task) is Dana's own work: not counted against the app's limits, still against the month's budget.
- **A stolen key within the limits.** A leaked cloud key works from Anthropic's ranges, which every Anthropic customer shares, until the app is paused, removed or ends; it reads what the app may read, up to its limits. Hence read by default, the end date, the notice for a new range and the record. OAuth (step 3) replaces the key.
- **The proxy in front.** A tunnel or CDN that ends TLS (Cloudflare) reads every result in the clear, and its header is what names the client: a wrong `CONNECTOR_TRUSTED_PROXIES` believes anyone's header (`operations.md`).
- **Before the checks.** aiohttp parses the request line and headers before any of Dana's code runs: a malformed request gets aiohttp's own 400, and `Expect: 100-continue` is answered before the checks. A request counted as refused still cost a connection.
- **Codes the net misses.** The verification net ("Codes and card numbers") knows common wordings in English and Hebrew; a code in other words, another language, split over two messages or inside a file still reaches an app that reads that chat. Give an app the messaging add-ons only when it needs them.
- **Inside `ask_dana`.** The limits count the app's own calls: an `ask_dana` call counts once (a call, an ask, its result's size), not the tool calls or model steps its run makes (bounded by the agent's own step limit); what that run would send still asks the user first, in the chat's approval.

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
