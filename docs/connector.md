# Dana as a connector: two front doors

**Status (2026-12-18): steps 1 and 2 are built; step 3 (OAuth) is design.** What is built is described in `server/docs/connector.md`; where the two differ, that doc is right. This one keeps the reasons and the steps still ahead.

Dana gets a second front door. The first stays as it is: Dana's own agent, reached from the apps, the web, voice, Telegram, watches, jobs and the briefing. The second is the **connector**: another assistant (Claude and its apps, Claude Code, any MCP client) is the agent, and Dana gives it what it lacks: the bank, call transcripts, phone notifications, WhatsApp, the home.

Nothing is retired. Both doors run on one Dana, over the same data and the same rules, and either can be turned off without touching the other.

Code: `server/core/connector/` (`apps.py` the connected apps, `policy.py` what a call may do, `held.py` held calls, `record.py` the record, `protocol.py` MCP itself, `tools.py` core's own tools, `api.py` the routes; step 2: `door.py` the connector listener, `network.py` its settings and source addresses, `limits.py`, `slow.py` the deadline, `state.py` the switch and the refusal counts, `notices.py`).

## Principles

1. **One set of tools, two callers.** The connector calls the add-ons' tools through `registry.execute`, as Dana's agent does. There is no second implementation of anything, so the doors cannot drift apart.
2. **The connector is never trusted more than Dana's agent in a turn that carries others' text.** Dana cannot see the conversation the other assistant is in. That assistant may have read a web page or a mail a minute ago. So every connector call is decided with `registry.needs_confirmation(name, args, untrusted=True)`: the rule Dana already has for such turns (`server/docs/agent-actions.md`). And whatever is done for a connected app, by any path (a direct call, an `ask_dana` run, a held call approved later, a watch it made firing next week), carries that app, is decided by the same policy and sees only that app's add-ons.
3. **Off by default, narrow when on.** No connected app exists until a user makes one. A connected app sees only the add-ons its user picked for it.
4. **The user's approval happens in Dana**, on their own devices, for anything that sends, destroys or acts outside. The other assistant's own "allow this tool?" prompt is a second layer, never the only one.
5. **Every call is recorded**, reads included: with a read connector, what leaves is the risk.
6. **Dana's proactive side stays Dana's.** MCP is pull only for Claude (no resource subscriptions, no documented way to wake it), so watches, the wake flow and triage keep running in Dana whatever the other assistant does.

## What changes, what does not

| | Door 1: Dana's agent | Door 2: the connector |
|---|---|---|
| Who reasons | Dana's model (LiteLLM) | the other assistant |
| Tools | all of the user's add-ons | the tools marked for the connector, of the add-ons the connected app may see |
| Approval | the turn's own rule | always the rule of a turn that carries others' text |
| Where the user approves | the chat's card, Now, push, Telegram, the watch | the same card, same places |
| Proactive | watches, wake, briefing, jobs | none (the other assistant pulls on its own schedule) |
| Cost in Dana's model budget | every turn | none, except `ask_dana` |
| Changes in this design | none | everything below |

The one behaviour change to something that exists: `ask` (now `ask_dana`) over `/mcp` stops being "as if typed in the app" (see "`ask_dana`").

## Connected apps

A **connected app** replaces the bare `mcp` token. It is one other app's access for one user (never called a "connection": in Dana that word is a user's connection to an add-on):

| Field | What |
|---|---|
| `name` | the user's words: "Claude", "Claude Code on the laptop" |
| token | random, 256 bits, stored hashed, shown once (as `mcp` tokens today) |
| `addons` | which of the user's add-ons it may see; nothing else exists for it |
| `level` | `read`: read tools only. `act`: also changes, under the rules below |
| `allowed` | `acts_outside` tools the user let this connected app run without asking (see "Acting without asking") |
| `kind` | step 2: `local` (the main listener only) or `cloud` (the connector listener, from the allowed ranges only); set when made, never changed. Built as the column `kind` (migration `m0019_connector_cloud`), a `cloud` app's token labelled `mcp-cloud` |
| `expires_at` | optional for `local`; a `cloud` app always has one (90 days by default, at most 180) |
| state | `on`, `paused`; `last_used_at`, last client address, calls today |

Table `connected_apps`; managed on a **Connected apps** page (the "Use Dana from other apps" section of the MCP servers page moves there) and with `bin/dana connector …`. A token made before this is a connected app named "MCP token" with today's seven tools, level `act`, kind `local`.

Turning an add-on off for a user removes it from their connected apps. Deleting a connected app revokes its token at once.

## The tools a connected app sees

An add-on marks a tool for the connector in its declaration:

```python
@whatsapp.tool(untrusted_result=True, connector=Connector("whatsapp_read_chat", title="Read a WhatsApp chat"))
def read_chat_messages(conn, chat: str, limit: int = 30) -> str: ...
```

`Connector` (`core/addons`) is the tool's face over MCP: its `name` (64 characters at most), the `title` a person reads in the other assistant's own prompts, an optional `description` and `params` (a parameter's words) for when the docstring speaks of things only Dana's agent has (other marked tools it names are shown by their connector names), and an optional `ask` rule (below). The input schema comes from the docstring as it does for Dana's agent; an installed add-on gets its tools on the connector the same way, with no change in core. A tool without `connector=` does not exist for any connected app.

`tools/list` for a connected app: the marked tools of its add-ons that the user has (`registry.tools_for`), minus write tools at level `read`, plus core's own (`get_user_context`, `search`, `get_today_overview`, `list_live_activities`, `get_action_status`, `ask_dana`; built: `server/docs/connector.md`).

### Classes, from the flags the tools already have

| Class | Flags | Over the connector | MCP annotations |
|---|---|---|---|
| read | no `is_write`, `confirm`, `acts_outside` | runs | `readOnlyHint: true` |
| change | `is_write`, no `confirm` for these arguments | runs; undo kept; in "What Dana did" | `readOnlyHint: false`, `destructiveHint: false` |
| outside | `acts_outside` | held for the user's approval, unless allowed for this connected app | `destructiveHint: true`, `openWorldHint: true` |
| send or destroy | `confirm` (for these arguments) | always held for the user's approval | `destructiveHint: true`; `openWorldHint: true` when it sends |

A result of an `untrusted_result` tool is returned inside Dana's frame (`core.text.untrusted`), and the server's `instructions` say what the frame means.

### First set

Chosen for what no other connector gives. Names are the tools' own; their connector names are set when built.

| Add-on | Read | Change | Outside / send |
|---|---|---|---|
| money | `money_overview`, `money_summary`, `search_transactions`, `recurring_charges`, `money_flow`, `money_forecast`, `money_over_time`, `investment_portfolio`, `saving_opportunities`, `meal_card` | | |
| phone | `list_recent_calls`, `search_calls`, `get_call_transcript`, `list_notifications`, `search_notifications`, `list_call_suggestions` | `dismiss_notifications`, `snooze_notifications`, `accept_call_suggestion`, `dismiss_call_suggestion` | |
| whatsapp | `find_last_chats`, `get_latest_messages`, `read_chat_messages`, `search_whatsapp_contact_or_chat`, `read_whatsapp_file` | | `send_whatsapp_message` |
| telegram_account | `list_telegram_unread`, `read_telegram_chat` | | `send_telegram_message` |
| homeassistant | `get_ha_exposed_entities`, `get_media_players` | | `call_ha_service`, `tv_open`, `tv_volume` |
| people | `list_people`, `get_person` | `update_person` | |
| tasks | `list_tasks`, `list_task_groups`, `get_zones` | `add_task`, `update_task` | `delete_task` |
| shopping | `get_shopping_list` | `add_shopping_items`, `update_shopping_items` | |
| knowledge | `list_projects`, `list_project_entries`, `search_knowledge`, `get_knowledge_item` | `save_knowledge_item`, `update_knowledge_item` | |
| watches | `list_watches` | `pause_watch`, `resume_watch` | `create_watch` |
| essentials | `where_was_i`, `get_weather` (what `whats_up` gives is core's `get_today_overview`) | | |

**Never marked**, whatever the connected app: `run_python`, `run_kubectl`, `run_code`, `browse` and its tools (a browser with the user's sign-ins), `control_android_tv` (ADB shell), `remember_info` and `forget_info` (a fact every later prompt of Dana carries), `share_item`, `sync_money` (starts bank sign-ins), `set_dashboard`, `use_tools`, `request_user_selection`, and the tools that call Dana's own model to summarise (the other assistant reads and summarises itself).

**Not marked at first**: gmail, calendar and contacts (the other assistant has its own connectors for them; a user who wants Dana's can mark them later), jobs, ops.

### `get_user_context`

A read tool the other assistant calls once: who the user is (name, other names, their own addresses and numbers, time zone, the names of their places and household members), which add-ons this connected app has, and which kinds of calls wait for approval. It is the generic identity Dana's own prompt carries; nothing here is special-cased per recipient.

## Held calls: approval without a chat

A call that must ask becomes a **held call** (`core/connector/held.py`, table `held_calls`): the connected app, the tool, its arguments, the approval card (`core/approval_text.describe`, unchanged), a status and, once run, the result.

1. The call is stored and shown wherever an approval card shows today: the phone's push with its action token, Now, Telegram, the watch. The card says which connected app asks ("Claude asks to send").
2. The MCP call waits up to `CONNECTOR_HOLD_SECONDS` (25) for the answer. Approved in that time: the tool runs and the call returns its result, so an attended chat feels direct.
3. Otherwise it returns at once, not as an error: `{"status": "waiting_for_approval", "action_id", "expires_at"}` and a sentence saying the user was asked in the Dana app and that the call must not be repeated. `get_action_status(action_id)` answers `waiting`, `approved` with the result, `denied`, `expired` or `failed`.
4. An unanswered held call expires after `CONNECTOR_HOLD_MINUTES` (10): an approval given hours later would act in a conversation that moved on.
5. The same call again from the same connected app (same tool and arguments) within the hold returns the same held call; within 60 seconds of a finished one, its result. A retry after a timeout never sends twice.
6. At most 5 open held calls per connected app; the next is refused.

A held call is written to "What Dana did" as an approval (`action_log.approval_asked` / `approval_answered`), with why `connector` and the app's name. In an unattended run of the other assistant (a scheduled task) nobody may be at the phone: the call expires and nothing happens, which is the safe outcome.

### Acting without asking

For an `acts_outside` tool only, the user may let one connected app run it without asking (the app's `allowed` list, set on its page, never by a call). This is how "turn on the living-room light" works from Claude without a card each time.

- `confirm` tools can never be allowed: sending to another person and deleting always ask, as in Dana's own chat.
- A tool may name calls that can never be allowed (`Connector(ask=)`, a rule on the arguments). Home Assistant's is an allow list, not a deny list: only the ordinary state services of the domains in the add-on's setting (lights, fans, climate, media players, window coverings by default; a `switch` only when the user adds it, since a switch can be a gate) run without asking; everything else is held whatever the app's list says: locks, alarms, scripts, scenes, buttons, covers of a door or with no class. Dana's own agent is not changed by it.
- What the user approved is what runs: a tool that takes a loose target (a chat by name, a task by title, a watch in words) resolves it before the card is made (`Connector(pin=)`), the card shows the exact target, and the held call runs those arguments.
- Approve is offered only where the whole card was shown: the web, the phone and the TV wait behind "Read all before answering"; notifications, live activities, the watch and the car offer only the no (and Open) for a card that does not fit.

## `ask_dana`

Kept: it is where the doors meet (the other assistant hands Dana's agent a whole request). Its run is offered exactly the tools the app itself sees, each call decided by the same policy, so it can do nothing the app could not do by calling directly. Three changes:

- **The run carries the untrusted flag** (`UNTRUSTED_CONTEXT`, as a forwarded message does), and its message is prefaced with which connected app sent it. Today the message counts as typed by the user, so text a web page planted in the other assistant's conversation could reach `call_ha_service` with no approval. The message is not fenced: Dana should still do what it asks, with every outside action asking first.
- **Its own session per connected app** ("Claude", listed with the chats), not the shared thread: it no longer collides with a message the user is typing, and the thread is not written by another model.
- **It returns early**: it waits `CONNECTOR_HOLD_SECONDS`, then answers `{"status": "working", "action_id"}`; `get_action_status` gives the reply, or the approval Dana waits for.

## The network

Claude calls a connector from Anthropic's cloud, not from the user's device, so a `cloud` connected app needs Dana's MCP endpoint on public HTTPS, port 443. Everything else of Dana stays where it is (LAN or VPN). Built as below; `server/docs/connector.md` ("The public door") is the exact order of the checks and what each refusal looks like. The layers, outermost first:

1. **Its own listener.** `CONNECTOR_PORT` starts a second listener that has one route, `POST /mcp` (later the OAuth routes); every other path is 404 with an empty body, and `GET` or `DELETE` on `/mcp` is 405 (`Allow: POST`), as the MCP transport asks of a server that keeps no stream and no session. No page, no `/api`, no `/login`, no webhook exists on it. The public proxy points only at this port, so no proxy mistake can expose the rest of Dana. Unset: no public surface at all; `/mcp` on the main listener serves `local` connected apps as today.
2. **Its own hostname** (`connect.example.com`), separate from the one the apps use, with only `/mcp` routed. The app hostname stays private.
3. **Source ranges at the edge and again in Dana.** The proxy or firewall admits only Anthropic's connector ranges; Dana checks the same list itself (`CONNECTOR_ALLOWED_CIDRS`, default `160.79.104.0/21,153.61.216.0/21` from <https://platform.claude.com/docs/en/api/ip-addresses>; Anthropic publishes IPv4 ranges only, the setting takes IPv6 too) against the socket's peer, or the address a trusted proxy reports (`CONNECTOR_CLIENT_IP_HEADER`, believed only from `CONNECTOR_TRUSTED_PROXIES`). A request from elsewhere gets 404 before any token is read. These ranges are shared by every Anthropic customer: they cut the internet's noise, they authenticate nobody.
4. **The token.** Only a `cloud` app's token is accepted on the connector listener, and a `cloud` token nowhere else. Claude's docs name the header a static key may go in (`Authorization`, `X-Api-Key`, `X-Auth-Token`) but not whether `Bearer` comes first, so the listener takes `Authorization: Bearer <key>`, the key alone in `Authorization`, or either of the other two. Wrong tokens count against `ratelimit.FailureLimit` (per address and overall), and every refusal is the same 401 without detail and without `WWW-Authenticate` (which would start Claude's OAuth). Past the limit a right key is still served: every Anthropic customer shares those addresses, so a lockout would let any of them lock the owner out, and a 256-bit key is not guessed at any rate.
5. **Request shape.** POST only, JSON only, a body of at most 256 KB, no batches, no CORS headers, no cookies. A request with a browser's `Origin` is refused (403) and logged: Claude's docs do not mention one, and the MCP transport asks servers to refuse an Origin they do not expect.
6. **Limits per connected app**, both kinds, at both doors: calls per minute (60), result characters per day (2,000,000), held calls per day (40), sends per day (20). Past one: an error result that names the limit and when it resets, and one notification per limit per day.
7. **Time.** Every call on the connector listener ends within 30 seconds (holds and `ask_dana` return early; anything slower answers `working` with an action id and finishes on its own, never cut halfway), under any proxy's cap (Cloudflare ends a proxied request at 100 seconds; Claude at 240).
8. **A switch.** "Pause all connected apps": `bin/dana connector pause --all`, `PUT /api/connector/state` (the page and the phone app use it); stored in the database (`server_settings` `connector_paused`). Paused: the connector listener answers 404 to everything, the main `/mcp` 401, and held calls cannot be approved (they expire as usual).

**TLS and who sees the data.** A CDN or tunnel that terminates TLS (Cloudflare, proxied) reads every tool result in the clear: bank transactions, messages. It hides the home address and absorbs floods in exchange. The alternative is the server's own TLS on a forwarded port 443 with the source ranges enforced at the firewall: no third party in the path, the home address in DNS. Both are supported; `server/docs/operations.md` ("Putting the connector on the internet") describes each. A deployment's own choice and addresses live in its site.

### Sign-in: a key first, OAuth after

**Phase 1: a static key** (built). Claude's custom connector form sends the key in a header. Its weaknesses: the key sits in Claude's settings for as long as the connector exists, and Claude cannot change it in place (remove the connector, add it again). So: one key per connected app, an expiry the user is reminded of, and the page shows where it was last used from.

**Phase 3: OAuth 2.1**, with Dana as its own authorization server:

- `/.well-known/oauth-protected-resource` (`resource` = the connector's address exactly) and `/.well-known/oauth-authorization-server` on the connector listener; a 401 carries `WWW-Authenticate: Bearer resource_metadata=…`.
- PKCE S256 required; the `resource` parameter (RFC 8707) required and checked, so a token for this Dana works nowhere else.
- Clients by client ID metadata document (Dana fetches it; nothing to register publicly), with redirects limited to an allowlist: `https://claude.ai/api/mcp/auth_callback` and loopback. Dynamic registration only if a client needs it.
- **The consent page is on the private hostname.** `authorization_endpoint` points at the address the user's own browser reaches Dana at; only the token endpoint and the metadata are public. On it the user, signed in to Dana, picks the add-ons and the level: it creates the connected app.
- Access tokens of one hour, refresh tokens that rotate and die on reuse (`invalid_grant`).

## What goes to the other assistant, and back

- **Leaves Dana**: the results of the tools the connected app has, under the other assistant's terms (for Claude's apps these are not the API's terms Dana's own model runs under; check them before giving a connected app money or messages). Credentials never leave, as today.
- **Others' text going out** is framed. The frame is Dana's convention; the other assistant is asked to respect it and has its own defences, but Dana cannot enforce what it does next.
- **Coming in**, arguments are data from a model that others may have steered: hence principle 2.

### What this does not protect against

- A message Dana returned (a WhatsApp text, a notification) can carry instructions that make the other assistant use **its other connectors**: mail the transactions it just read, for one. Dana never sees that. The defence is on that side: keep its sending tools on "ask", and give a connected app only the add-ons it needs.
- Reversible changes (tasks, shopping, notes) run at once, as in Dana's own untrusted turns. A planted instruction can add a task; the user undoes it.
- A leaked key inside the allowed ranges (any Anthropic customer's connector comes from them) reads what the connected app may read, until its limits or the user stop it. Hence each app's own list of add-ons, the record of every call and, later, OAuth.
- An approval card shows what a call will do, not what text suggested it.

## Records

- `connector_calls`: every call of every connected app: when, connected app, tool, class, the arguments (clipped), outcome, result size, client address. Kept `CONNECTOR_LOG_DAYS` (90). The app's page shows them with its calls today and this week, so "which door do I use" is answered from data.
- Writes and approvals also go to "What Dana did", why `connector`.
- A notification to the user on an app's first use, a new client range (/24) for a `cloud` app, a limit reached, a held call that expired unseen, an end date a week away; and to admins on a burst of wrong keys (at most hourly). Each opens the Connected apps page.
- Requests refused before they reach an app are counted per hour and reason (`connector_refusals`), never stored one by one; `GET /api/connector/state` shows the counts.

## Clients

- **Web**: the Connected apps page (make, pick add-ons and level, allow tools, pause, the record); a held call's card on Now.
- **Android** (phone, watch, the assistant overlay): a held call is a second source of the approval card that Now and the follow-up push already show, answered with `POST /api/held/{id}` or the push's action token. Shared fixture `connector_web.json`, with the web and Android contract tests, in the same commit.
- Old apps ignore held calls; until the phone is updated they are answered on the web or Telegram.

## Tests

- **Parity**: for every marked tool and a table of arguments, the connector's decision equals `needs_confirmation(untrusted=True)`, minus the app's `allowed`.
- A `read` connected app lists and runs no write tool. A connected app never sees a tool of an add-on outside its list, or of another user.
- `confirm` tools are refused in `allowed`. The never-marked tools fail a test if someone marks them.
- Held calls: approve, deny, expire, the same call twice, the restart of the server in between.
- The connector listener answers nothing but `POST /mcp`; a `local` token is refused on it and a `cloud` token on the main listener; a source outside the ranges gets 404; the failure limit. (`server/tests/test_connector_door.py`)
- `ask_dana`: an outside tool in its run asks; the shared thread is untouched.

## Order of work

| Step | What | Reaches the internet |
|---|---|---|
| 1 (built) | Connected apps, `Connector(...)` on the first set, classes and annotations, held calls with their card on every surface, `get_user_context`, the new `ask_dana`, the record, the Connected apps page. Used from Claude Code on the LAN | no |
| 2 (built, server) | The connector listener, source ranges, limits, the switch; operations doc for both TLS paths. Next: the page and the phone app show `kind`, limits and the switch; one `cloud` connected app at level `read` (money, phone) for a week, then `act` | yes |
| 3 | OAuth; key connected apps stay for local clients | yes |
| Later | A `notify` tool (the other assistant reaches the user's Dana devices, marked as from it), a queue of things for its next check-in, results with UI (MCP Apps) for the money Flow and cameras, a skill served with the connector | |

Step 1 changes nothing for anyone who makes no connected app. Each later step is a setting that is off until set.
