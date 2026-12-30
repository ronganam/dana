# Usage and cost

What every model and decision-model call costs, where it came from, and what it was for. Web screen **Usage** (Settings → Usage; deep link `/#usage`).

Code: `core/usage.py` (capture, storage, roll-up, reads), `core/budget.py` (the monthly budget), `core/usage_api.py` (routes), `static/usage.js` + `usage.css`. Tests: `bin/test test_usage`, `bin/test test_budget`, `bin/test test_multi_user_core` (scoping).

## What is tracked

| `kind` | Calls | How it is captured | Price |
|---|---|---|---|
| `llm` | agent chat (every ReAct step), `llm.complete` / `complete_json` jobs | LiteLLM callback | LiteLLM's price table, from the provider's token counts (cached and reasoning tokens included) |
| `transcribe` | `llm.transcribe` (voice notes, calls, voice chat, media) | LiteLLM callback (`kind` set in the call's metadata, since a chat model hears the audio) | same |
| `decision` | TypeSafe notification triage, when `TYPESAFE_API_KEY` is set (`addons/phone/notifications/judges.py`, as the notification's user; the default model triage is an ordinary LiteLLM call under `notification_triage`) | `usage.record` in `judges.ask` | Jev bills **input tokens only**, $0.042 per million, output free (docs.typesafe.ai/models). Its API reports no usage, so input tokens are estimated from the request (`usage.estimate_tokens`, ~4 chars/token, ~1.5 for Hebrew); `TYPESAFE_COST_PER_MTOK` overrides the price |
| `realtime` | OpenAI realtime voice (`core/realtime.py`) | `response.done` and input-transcription events → `usage.record_realtime` | LiteLLM's table for the realtime model: text / audio / image tokens, cached input at its own rate; `whisper-1` per second |

Failed calls are recorded too (`ok = 0`, error text, no cost). A call whose model has no price is **unpriced** (`cost` NULL), never counted as free: the screen shows how many there are and leaves them out of the total.

## What a call was for

Each record has `purpose` (what: a purpose declared by core, `core/purposes.py`, or by an addon's `llm_jobs=`, e.g. `chat`, `call_analysis`, `notification_triage`, `wake_briefing`; the Usage screen shows its label, `purposes.label`), `source` (what started it: `app`, a device name, `telegram`, `whatsapp`, `phone`, `background`) and `ref` (the item: `session:<id>`, `call:<id>`, `notification:<id>`, `person:<id>`, `app:<package>`).

- `llm.complete` / `complete_json` / `transcribe` take optional `purpose=`, `ref=`, `source=`; without a purpose the job name is used, so nothing is untagged. A purpose nobody declared raises `purposes.UnknownPurpose`.
- Agent runs: `purpose` chat (`chat_escalated` for the steps after an Auto turn handed over to the stronger model, next section), `ref` = the run's session, `source` = where the message came from: its `surface` (`app`, `overlay`, `call_card`, `widget`, `watch`, `tv`, `tablet`, `web`, `desktop`, `raycast`, `telegram`, `car`), else the sending device, else `app`, with `/spoken` added for voice (`overlay/spoken`, `watch/spoken`), so the source breakdown shows the voice share and the entry points (`core/session_runner.usage_source`, bound at the start of each run task; docs/agent-actions.md, "Input and surface"). The speech check before a spoken message (`speech_check`, docs/agent-actions.md, "Speech not meant for Dana") is filed the same way.
- `usage.scope(source=…, ref=…, purpose=…)` attributes everything inside a block (tasks created inside copy it).
- Context travels in LiteLLM's `litellm_metadata`, which is never sent to a provider.
- **Whose call**: every record has `user_id`, the current user when the call is made (`users.current_id()`, docs/access.md "The current user": the run's user, the request's, or the user a background loop runs as). Model calls carry it in `litellm_metadata` (`usage.meta`) so the callback sees it on LiteLLM's worker; `usage.record(user_id=…)` may name it (`''` = no user). Calls with no user context are stored with `user_id = ''`.
- **A new call site**: pass `purpose=` (and `ref=` when there is an item); a new purpose is declared in the addon's manifest (`llm_jobs={"<purpose>": "fast"}` or `LlmJob("fast", "Label")`), core's own in `purposes.CORE`. An untagged usage row shows as "Other (untagged)".

No prompts or replies are stored here, only metadata. Keeping those too is a setting, off by default: `history.md`.

## Per conversation

Every record also has `session`: the conversation it was spent for (a chat's session id, `main` for the shared thread; `''` for none). A chat's own steps get it from the run; so does anything the run's task starts the usual way (tasks copy the context). Work that leaves the run's context on purpose, such as a browsing task (`addons/browser/agent.py`: its own job in a fresh `contextvars.Context`, so its events never reach the chat's stream), captures `usage.conversation()` when it is started (or resumed from a chat) and runs inside `usage.scope(session=…)`: its calls keep `purpose='browser_agent'`, `ref='browser:<task id>'`, `source='background'`, and count for the chat that asked. Any add-on does the same for work it runs on a chat's behalf (docs/writing-an-addon.md, "Spending for a chat"). Resolution, in `usage.attribution`: an explicit `session=`, the surrounding scope's, the live run's, else a `session:<id>` ref's id. Existing rows got it from their `session:<id>` ref (core migration `m0017_usage_session`); calls made before it for work outside the run have none.

**What a conversation has cost** (`usage.conversation_cost(user_id, session_id, since=None)`): the user's raw rows with that `session`, plus what is still queued, as `{total, unpriced, since, parts: [{key, label, cost}]}` (USD; parts by what for, the costliest first, with the chat's own steps — `chat`, `chat_escalated`, `speech_check`, `voice_reply` — as one `chat` part labelled "Chat"; an add-on's purpose by its label, e.g. "Browsing for you"; `unpriced` counts calls without a known price, left out of the total). Wire example: `tests/fixtures/conversation_cost_web.json`. Only raw rows count (`USAGE_RAW_DAYS`): the daily roll-up keeps no session, so a chat older than that shows what is left of it.

- **Ordinary chats**: everything they cost.
- **The shared thread** (`main`) never ends, so a lifetime total says nothing: it shows **the current topic**, from `thread.topic_started` (the first message after the last "New topic" and the last quiet gap of `THREAD_GAP_MINUTES` before a user message — where Dana's memory of it starts before the history limits trim it; `since` in the payload). It stays on the last topic after the gap runs out, until the next message starts a new one; right after New topic it is zero. Spending after a topic ended (a browsing task still running) counts toward the topic that is current when it is spent.

**Where clients read it**: `cost` in every session state (`GET /api/sessions/{id}`, the closing `state` frame of every run, `POST /api/sessions/main/clear`), and `GET /api/sessions/{id}/cost` → the same object alone, so a client can refresh it cheaply while work the chat started keeps spending after the run ended. The web chat shows it after the line under the title and refreshes it when the window comes back, when it is tapped, and every 30 s for 10 minutes after it last changed (docs/web-design.md, "Chat"); the phone app in the chat's top bar (android/docs).

## Where the tokens go

A chat step sends the tool list, the system prompt, the conversation and the message; the background jobs send a prompt each. What makes the bill, and what keeps it down:

- **Tool schemas** are the biggest fixed part of a chat step: every tool of a household with most add-ons connected is ~34k tokens a call (the test household's 83 tools: ~67k characters, ~17k tokens). A turn does not get them all (`registry.turn_tools`, `core/tool_usage.py`): it gets the **always-on** tools (everyone's add-ons, `Addon(everyone=True)`: essentials, which holds `use_tools`) and the user's **favourites** (their at most `AGENT_FAVOURITE_TOOLS` (12) most-called tools of the last 30 days up to yesterday, each called at least twice; counted per user and day in `tool_calls_daily` from every call the model makes, `registry.count_call`), in the usual tool order. The system prompt lists every other connected add-on in one line (name, title, what it is for, its tools; `agent.tool_catalog_section`); the model calls `use_tools(addons=[…])` and the next steps carry those add-ons' tools, which stay for as long as a call of theirs (or the `use_tools` call) is in the conversation the model sees (`registry.loaded_by`). Calling a tool it was not given loads its add-on the same way. For the test household: ~20k characters (~5k tokens, 30 %) with twelve favourites, ~8k with none. Mode **all** sends every tool on every call (a small deployment, debugging): `AGENT_TOOLS=all`, or Settings → The model → "Every tool" (`server_settings['agent_tools']`, `PUT /api/llm/tools`). Realtime voice always gets every realtime tool (a call is set up once).
- **The prompt cache**: Claude caches the request up to an explicit breakpoint (reads cost a tenth of input or less, a write a quarter more, for 5 minutes); `llm.cacheable_tools` puts it after the always-on tools, so the tools an add-on load adds come after it and the prefix stays the same from call to call. The favourites are computed once a day (today's calls never count, so a restart computes the same set): a new prefix costs one cache write a day. The system prompt holds the time, so nothing after the tools is cached across turns. Inside a turn everything is: `llm.cacheable_messages` marks the newest message and the one before the last answer, so each step of a tool loop (the agent, watches, looks, kept answers; the browser marks its own) pays full price only for what is new. Loading an add-on's tools midway starts it over.
- **Auto** (`core/models.py`, the default profile): a turn starts on the fast model (Haiku) and hands over to Balanced (Sonnet) when the fast model calls `escalate`, a tool fails, the turn reaches `AUTO_FAST_STEPS` (4) steps, or the request is long (over 300 characters, or an image or a file). The stronger model gets the turn so far retold as text (`AgentOrchestrator.handover_messages`), never the fast model's thinking or tool blocks. Its steps are filed under `chat_escalated` ("Chat, handed to the stronger model"), and the session's debug info (`GET /api/debug/sessions/{id}`) has `route: {profile, model, escalated?: {to, model, reason, step}}`.
- **Thinking**: most output tokens are the model's thinking. Each call thinks at its purpose's effort (`llm.effort_for`): a background purpose at `low` unless it declares one (`LlmJob(effort=)`), the chat job's small helpers at `low`, web search at `medium`, chat at its profile's; `EFFORT_<PURPOSE>` in env overrides one. Claude takes it as `output_config.effort`, an OpenAI reasoning model as `reasoning_effort`; Gemini and Ollama get nothing (`llm.thinking_kwargs`).
- **Learned phrases** run a short command without the model at all (docs/agent-actions.md, "Learned phrases").

## Cost of tracking

- `usage.record()` appends to an in-memory buffer (~10 µs, never raises, never touches SQLite). `usage.run_loop()` (started in `core/server.py`) writes it every `USAGE_FLUSH_SECONDS` in one transaction on a worker thread, flushes again on shutdown, and keeps rows queued when a write fails (buffer capped at 20 000).
- `usage_events`: one row per call for `USAGE_RAW_DAYS` (60). Older days are folded into `usage_daily` (day × user × kind × purpose × source × model) and the raw rows deleted, every 6 h (`rollup_sync`; a late row for a folded day adds to it). History is kept for good at a few KB a day; 30 000 raw rows are about 2 MB.
- Every row has its local `day` (the `core.clock` zone), so a day means the same in both tables.
- Reads aggregate the two tables in one query; the whole screen reads in tens of ms.

## API

**Whose usage**: both endpoints answer for the caller's own calls by default. An admin (access level with `see_everyone`, docs/access.md) may add `user=<user id>` for one user's or `user=all` for everyone's (calls made for no user included); an unknown user is `404`. A member asking for anyone else's or `all` gets `403 {"ok": false, "error": …}`. Response shapes are unchanged (events have no user field).

`GET /api/usage?range=today|7d|30d|90d|1y|all&kind=&purpose=&source=&model=&user=` →
`{range, from, to, filters, totals, previous, by_day: [{day, cost, calls}], breakdown: {kind|purpose|source|model: [{key, label, calls, failures, cost, unpriced, input_tokens, output_tokens, cached_tokens, avg_ms}]}, raw_days}`.
`totals` has the same fields; `previous` is the same length of time before (null for `all`). Costs are USD.

`GET /api/usage/events?range=7d&sort=recent|cost&limit=50&before=<id>&kind=&purpose=&source=&model=&ref=&session=&ok=0|1&user=` →
`{events: [{id, ts, kind, purpose, purpose_label, source, ref, session, provider, model, input_tokens, output_tokens, cached_tokens, reasoning_tokens, units, cost, ms, ok, error}], next, raw_days}`. Only calls still held raw; `next` is the cursor for the next page (recent order).

Both flush the write buffer first. `GET /api/usage` also carries `budget` (next section).

## Monthly budget

A server-wide ceiling on what the models cost a month, in USD (`core/budget.py`). Whoever may manage the server (`manage_server`, docs/access.md) sets it on the Usage page; it is stored in `server_settings['budget']` (no env); none set means no budget.

- **The month's spend** is everyone's, system calls included, in the server's zone: `usage.spent_since(<first of the month>)` over both tables plus what is still queued, read at most once a minute (`budget.CACHE_SECONDS`; a limit change and `GET /api/usage` read it again). **Forecast**: the spend so far carried on at the same daily rate to the end of the month.
- **States**: `ok` below 80 %; `warn` from 80 %; `paused` from 100 %, until the month ends (`resets`, the first of the next month) or the limit is raised.
- **At 80 %** admins get a Now card (`kind` `budget`, id `budget:<YYYY-MM>`, the spend, the limit and the forecast in its blocks; `core/now.py`). `POST /api/now/act {id, action: "dismiss"}` hides it until the next month (with Undo); at 100 % the `budget` self-check takes over.
- **At 100 %** background work pauses: every LLM purpose is either background or user-started (`core/purposes.py`: core's `wake_briefing`; an addon's `LlmJob(..., background=True)`: `about_learner`, `money_classify`, `people_brief`, `call_transcript`, `call_speakers`, `call_analysis`, `notification_triage`, `notification_summary`, `suggestion_match`, `task_match`, `media_summary`). `core/llm.py` refuses a background purpose in `complete`, `complete_json`, `search` and `transcribe` with `budget.Paused` (so no caller can forget) — except inside an agent run or a `budget.user_started()` block (a person asked: Reanalyze a call, Refresh a person's brief). Chat, voice, transcription of what a person says and every other user-started purpose keep working. The background loops ask `budget.holds(purpose)` before their pass and skip it quietly: the briefing is written without the model (its plain version), notifications stay pending for triage, money rows keep their deterministic categories, a new call is failed with "Waiting: background work is paused…", and an `@addon.job` pass that hits `Paused` counts as done. The pause is logged once a month, and the `budget` self-check (admins) says "paused by the budget".

`GET /api/usage` → `budget`: `{limit, spent, forecast, state: "ok"|"warn"|"paused", month: "YYYY-MM", resets: "YYYY-MM-DD", can_edit: true}` for `manage_server`, `{state, can_edit: false}` for anyone else (no amounts: the spend is everyone's).

`PUT /api/usage/budget {limit: <USD> | null}` (`manage_server`; anyone else 403 `forbidden`) → the same object; `null` or `0` removes the budget, a negative or non-numeric limit is 400.

## Screen

A centred column (`static/usage.js`, `usage.css`; the design system of `docs/web-design.md`): one **headline sentence** ("$17.13 in the last 30 days", then "About $0.57 a day · 3,464 calls · 3 didn't work · 14% more than the 30 days before") with the range as one select (Today, Last 7 / 30 / 90 days, Last year, All time) and the active filters as chips with ×; then sections. **Cost per day** (per week past 100 days): a bar chart in one colour, the accent (the bar's height is the cost, a 2 px gap between bars, 4 px rounded tops on the baseline), three gridlines with 12 px labels, about seven dates, a tooltip per bar, the tallest bar in words as the section's meta, and a table for screen readers. **This month** (admins: spent of the budget, the forecast, a meter marked at 80 %, its state in words, Set a budget / Change as the row's pill and Remove in its "⋯"; members see it only when the budget is nearly used or paused, without amounts). **Where it goes**: a bar list by what for / source / model / type (a segmented control); each row the name, its cost and share, a bar whose length is the cost against the largest, and one line of calls and tokens; a row filters the whole screen by it. **Calls** (Recent | Most expensive): rows with the purpose, when · source · model · tokens · time, the cost or "Didn't work" in the error colour with the error, and a link to the chat, call or person that caused it. Prices that are unknown are called out, not hidden. The pure part (money, the headline, the bars, the chart's geometry, the bar list) is `DanaUsageCore`.

## Not covered

Anything that does not bill per call: Home Assistant, Google Calendar, WAHA, FCM, DuckDuckGo search (a model engine's web search is filed under `web_search`: docs/configuration.md, "Web search"). The Android app has no screen for this yet (it would use the two endpoints above).

## Prices checked

LiteLLM's table was compared with the providers' published prices: Gemini 3.1 Flash-Lite ($0.25 / $1.50 per million in / out), 2.5 Flash ($0.30 / $2.50), 3.1 Pro ($2 / $12), the `-latest` flash alias ($0.75 / $3.75, Flash 3.6 / 3.8) and flash-lite alias ($0.30 / $2.50) all match Google's list. Claude Haiku 5.5 ($0.10 / $0.50, cache reads $0.01), Sonnet 5.5 ($2 / $10, $0.10) and Opus 5.5 ($4 / $20, $0.20) match Anthropic's list; Claude's thinking tokens are billed as output. Jev: $0.042 per million input tokens. Things that will move the numbers: Google raises Gemini 3.6 / 3.8 Flash to $1.50 / $7.50 on 2027-01-01, and routes `gemini-2.5-flash` to 3.5 Flash-Lite on 2026-12-01; the `-latest` aliases follow LiteLLM's table, so keep `litellm` current.
