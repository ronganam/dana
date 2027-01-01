# About you (what Dana knows about each user)

Short plain-text facts Dana keeps about a user — who people are, what "the gate" means, standing preferences — always in that user's system prompt, each one editable and removable on the app's **About you** page; facts learned from other people's words wait there as **proposals** until the user accepts them. The page also holds the user's **past conversations** with Dana (the shared thread's older messages, summarised and searchable), and the `recall` tool searches all of it, plus what the user's add-ons find, in one call. Everything here is **per user** (the `about` addon, built in, no sharing): facts, proposals, "do not re-add", the size cap, the prompt block, the learner's bookmarks and back-off, past conversations and their retention. Another user's fact or conversation id is "not found" (404 / no match) exactly like an id that does not exist; a user without `about` connected gets no About section, no memory tools and 403 `{"error": "not_connected", "addon": "about"}` on every endpoint below.

Code: the package `addons/about/` — `values.py` (sections, limits, statuses, the text rules: clean, duplicate, "do not re-add", secrets, section guess), `facts.py` (each user's facts and proposals: store, cap, lookups; rebuilds their prompt block), `prompt.py` (the block and its per-user cache; the addon's prompt section), `legacy.py` (the old `memories` table, the old `/api/memories` shape), `learner.py` (the per-user learner and its sources), `archive.py` (past conversations: summaries, retention), `recall.py` (the one search behind `recall`), `api.py` (routes), `tools.py` (the memory tools), `hooks.py` (the jobs), `addon.py`, `web/about.js` + `about.css` (the web About you page). The archive itself is core's: `core/thread_archive.py` (docs/agent-actions.md, "The shared thread"). Tests: `bin/test test_about` (one user), `bin/test test_about_users` (several users, the migration), `bin/test test_about_memory` (proposals, the thread learner, summaries, recall, the Conversations API), `bin/test test_thread_archive` (core's archive).

## Facts

Table `about_facts` (the addon's `migrations/m0001_baseline.py`):

| column | |
|---|---|
| `id` | 10 hex chars |
| `user_id` | whose fact it is (every row, active or not); existing rows went to the first admin |
| `section` | `people` · `home` · `habits` · `other` (shown as People / Home / Habits / Other) |
| `text` | one line, ≤ 280 chars |
| `status` | `active` · `proposed` (learned from other people's words or a guess; waits for the owner's OK, not in the prompt) · `dismissed` (a proposal the owner turned down) · `forgotten` (the owner removed it, or pressed Undo on a save) · `dropped` (pushed out by the size cap) |
| `source_kind` | learned: `chat`, or the `kind` of an add-on's learn source (`call`, …) · `told` (Dana saved it with `remember_info`) · `told_others` (Dana saved it with `remember_info` in a conversation that read others' or a connected app's words, in words the user did not type: the user approved its card; framed as others' words in the prompt until the user edits it) · `owner` (added on the page / old Memory screen) · `edited` (owner edited it, or accepted a proposal with changes) · `imported` (copied from the old `memories` table) |
| `source_ref` | session id / `main#<seq>` (the shared thread up to that message) / the add-on item's id (a call id) / old memory key |
| `source_label` | display text, e.g. "a call with אמא"; else derived from the kind ("a chat", "you told Dana", "you added this", "you edited this", "your old Memory list") |
| `created_at`, `updated_at`, `confirmed_at`, `inactive_at` | UTC ISO 8601 |

- **Duplicates**: a new fact that says the same as one of the user's active facts (same normalised text, or ≥ 75 % of the content words and ≥ 0.8 character similarity) is not added again. Names count: "Dan is Maya's brother" and "Eli is Maya's brother" are two facts. The user's own name is not a content word. Two users may each have the same fact.
- **Forgotten** facts and **dismissed** proposals are kept (newest 300 inactive rows per user) so neither the learner nor the tools add or propose them again for that user in any wording (≥ 70 % of content words shared). Both stay listed on the page ("Dismissed and removed") and can be restored: a dismissed proposal goes back to Proposed, a removed fact back to the facts. The user can still add the same text; other users are not affected.
- **Proposals**: at most 30 wait per user (the learner proposes nothing more until some are accepted or dismissed); a proposal that says the same as an active fact, a waiting proposal or a removed fact is not stored. Accepting one makes it active (with the text or section the user changed: kind `edited`); accepting what an active fact already says dismisses the proposal and keeps the one fact. Proposals never count toward the cap.
- **Secrets**: the tools and the learner refuse passwords, PINs, one-time / verification codes, card / account-length numbers (13+ digits), API keys and tokens (`values.looks_sensitive`). The user can type anything on the page.
- **Size cap** (per user): a user's active facts are kept under `ABOUT_MAX_CHARS` (4000) and `ABOUT_MAX_FACTS` (80). Over it, facts are marked `dropped` in this order: learned from chats/calls (least recently confirmed first), then imported, then the owner's own (oldest first). The fact just added or edited is never the one dropped. Dropped facts are not "do not re-add": the learner may learn them again if they come up.

## Prompt section

The `about` addon declares `Addon(prompt_section=prompt.section)`; the agent's system prompt (`core/agent.py::system_prompt`) takes every active addon's section on every turn through `core.addons.registry.prompt_sections(user)` (none without `about` connected, or when the section fails), in the fixed addon order, before the date/time line:

```
--- ABOUT ROBIN (what you know) ---
Things you know about Robin. Use them directly: resolve people, nicknames, places and devices from here instead of asking or looking them up, and follow the preferences. Never mention or recite this list unless asked what you know.
People:
- אמא calls most evenings
Home:
- 'The gate' means the front gate
-----------------------------------
```

The name is the user's `name` (`core/users.py`; the first admin's comes from `OWNER_NAME` when it is created, default `Owner`; change it with `bin/dana users update`). The cache holds one block per user: built at startup for every user with `about` (the `load_prompt` job, `hooks.py`), when the addon is connected (`on_connect`) and after every change to that user's facts; `prompt.section(user)` never touches the DB, never blocks and never raises. No facts → `""`. Hard cap `ABOUT_MAX_CHARS + 800` characters (whole lines only).

## Migration from `memories`

`memories` is not per user, and other code still keeps its own rows there (below). Its real memories belong to one user: the one marked by the `about_state` row `legacy_memories`, which Dana 9.0 gave to the first admin of a database that existed before users (a database created later has no such user; it never had real memories). Only that user gets the copy, the "older notes" in `recall`, old keys in the Telegram `/memory` pickers and the deletion of an old key (`forget_info`, `DELETE /api/memories/{key}`); everyone else gets nothing from `memories` (`addons/about/legacy.py`).

On every start (`legacy.migrate_legacy()`, the `load_prompt` job in `hooks.py`), `memories` rows that are real memories become that user's `imported` facts, once per key (`legacy_key` is unique, so a fact the owner removed is not re-imported). The `memories` rows themselves are left untouched. Not copied:

- `category = 'system'` rows: wake state that `core/wake.py` and `core/checks.py` read and write (the notification digest's old `notif_digest_*` rows were moved to `notification_digest_state` by Dana 9.0);
- `selected_calendars` (the calendar picker's old state; Dana 9.0 moved it into the first admin's `calendar` addon and removed the row);
- credential-looking rows (key or category mentions password / token / secret / api key / credential / pin / otp, or the value looks sensitive). These stay answerable by `recall` as "older notes".

Text: `Key words: value` (e.g. `wife_phone` → "Wife phone: 0501234567"), or just the value when it already contains the key words. Section from the old category (contact(s)/family → people, preference(s) → habits, otherwise guessed from the text).

## The model's tools (`addons/about/tools.py`)

They work on the connection's user's own facts and memory. `remember_info` / `forget_info` run at once (registered without `is_write`, so no approval under any registry version; `remember_info` is `acts_outside`, so it asks in a turn carrying a shared phone screen or text others wrote, and `wary` for a fact not made of the user's own typed words, so it asks too when others' or an app's words were read earlier in the conversation: a fact feeds every later prompt) and record an undo (`core/undo.py`, the user's own), so the agent attaches the Undo button to the tool call.

| tool | |
|---|---|
| `remember_info(fact, section?, replaces?)` | Stores a fact (`told`; `told_others` when the conversation read others' or an app's words and the fact is not the user's own typed words: the prompt block lists those last, inside one frame of others' words, "facts Dana noted in conversations that read others' messages", so a turn holding them is wary): the explicit write. The docstring tells the model to save durable facts on its own, one short sentence each, and never secrets / one-time details. `replaces` (id or text) rewrites an existing fact instead. Refuses duplicates ("Already known"), forgotten / dismissed facts and secrets. Undo → the fact becomes `forgotten`. |
| `forget_info(fact)` | By id or text (ambiguous → the candidates with ids). Marks it `forgotten`; undo restores. An old `memories` key (the Telegram `/memory` picker still lists them to their owner) deletes that row, with undo — only for the owner of the old memories. |
| `recall(query?, section?)` | One search over everything remembered for the user (below, "Recall"). An empty query lists every About fact by section, with ids (optionally one section). |

The old `key` / `value` / `category` arguments are still accepted (Telegram `/memory`, old history) without being shown to the model. Telegram `/memory` (commands, buttons, typed input) runs these tools as the sender's user: `list` and the category buttons run `recall` with an empty query, `recall <words>` and the search button run `recall`.

The addon's prompt parts tell the model to call `recall` once, with a few words, whenever the user refers to something from before or a question needs what was said, decided or seen earlier, before saying it does not know and instead of several separate lookups.

## Recall (`addons/about/recall.py`)

`recall(query)` and `GET /api/about/recall?q=` give the same findings, for the user only:

1. **Facts**: their active About facts matching any word (with ids), and for the owner of the old memories the old notes not turned into facts.
2. **Past conversations**: archived conversations whose summary matches (FTS, every word first, then any word), up to 5.
3. **Messages**: messages still in the shared thread holding the words (up to 6, newest first among equals), then archived messages (up to 8, those of conversations not already listed first), each dated with who said it.
4. **Add-on results**: what each add-on the user has finds through the global search (`core/search.py`, up to 5 per add-on: calls, notifications, people, notes, tasks…).

Every snippet is dated and names its source. In the tool's text the add-on results are framed with `core.text.untrusted` (they may hold other people's words), so after a `recall` that found any, `acts_outside` tools ask first for the rest of the turn (docs/agent-actions.md, "Text written by others"); facts are the user's own and are not framed; a past conversation's summary or message is framed when that conversation read others' words (a tool's result or a context holding a frame: Dana's words there may repeat them), as a connected app's when it read an app's (so the turn is then untrusted in full: docs/connector.md, "Trust follows the history"); the JSON says which with `read` (`app`, `others`, `""`) on each conversation and message. The text is Telegram-safe Markdown.

`GET /api/about/recall?q=<words>&section=<people|home|habits|other>` →
```json
{
  "query": "dentist",
  "facts": [{"id": "3f9c0a1b2c", "text": "…", "section": "people", "source": "a chat", "learned_at": "2026-11-14T09:12:00+00:00"}],
  "older_notes": [{"key": "wifi_password", "value": "…"}],
  "conversations": [{"id": 12, "started_at": "2026-11-25T11:01+02:00", "ended_at": "2026-11-25T11:40+02:00", "ts": 1795604469.9, "summary": "…"}],
  "messages": [{"where": "thread", "seq": 981, "at": "2026-12-04T10:02+02:00", "ts": 1796371320.0, "role": "user", "device": "phone", "snippet": "…"},
               {"where": "archive", "seq": 411, "at": "…", "ts": 1795604469.9, "role": "assistant", "device": "web", "snippet": "…", "conversation_id": 12}],
  "items": [{"kind": "call", "id": "…", "title": "…", "subtitle": "…"}]
}
```
`at` / `started_at` / `ended_at` are local ISO times, `ts` epoch seconds; `role` is `user` or `assistant`; `items` hold other people's words (show them as such). An empty `q` returns only `facts` (all of them, or one `section`).

## Learner

The `learn` job (`addons/about/hooks.py`, an `@addon.job`) runs **per user**: every user with `about` connected gets a pass 2 min after start, then one every `ABOUT_LEARN_INTERVAL_MINUTES` (the job looks every minute whether the user's pass is due, `learner.run_if_due(user)`); each pass runs as its user (`users.acting_as`: the model call's usage row is theirs), one user after another, and one user's failure never stops the others. Each pass:

1. **Collects** what finished since that user's bookmark (`about_state` row `(user, 'learner')`: `thread`, `sessions`, `sources`):
   - **the shared thread** (`thread_messages`, the conversation every device shares): the messages after the last `seq` read, in exchanges split where `ABOUT_LEARN_QUIET_MINUTES` passed between two messages. The last exchange counts only once it has been quiet that long and Dana is not answering in the thread (status not running / waiting for approval). The bookmark is the `seq` of the last exchange read; an exchange keeps its last 4 000 characters;
   - **the user's other chats** (`sessions`, `main` excluded, and never a connected app's words: its own session or one its work wrote into, `core.session.owner_histories`; docs/connector.md, "Whose words") quiet for `ABOUT_LEARN_QUIET_MINUTES` and not running / waiting for approval: only the messages after the last one it read (stored as a hash per session, so the 40-message Telegram window works);
   - **add-on sources**: every `@addon.provide("learn_source")` of the add-ons the user has: `def f(user, after) -> list[LearnItem]` (`core.addons.LearnItem`: `id`, `at`, `text`, `label`, `kind`, `by_others`, `ready`), the user's items whose `at` (a UTC time that sorts as text) is later than `after`, oldest first. Each source has its own bookmark (`sources[<add-on>]`: `after`, plus the ids handled beyond it); an item still processing (`ready=False`) holds it back, an item with no `text` is handled without being sent, and a source that fails offers nothing that pass. The phone add-on's source gives the user's calls: a ready call's title and summary (no transcript; low-importance, failed or summary-less calls have no text), `by_others`, kind `call`, label "a call with <caller>". Any installed add-on can feed the learner the same way.
   - Chats and items carry user and assistant text only (tool results left out). First run looks back `ABOUT_LEARN_LOOKBACK_DAYS` (14).
2. **Skips** trivial chats without a model call: no user text, under 12 characters, or a single short message whose only tools were home control / time / shopping (`TRIVIAL_TOOLS`).
3. **Asks once**: up to `ABOUT_LEARN_MAX_ITEMS` (8) items and 14 000 characters (each chat ≤ 2 500, each thread exchange ≤ 4 000) in **one** `complete_json` call (purpose `about_learner`; job `briefs` → `BRIEFING_MODEL` → `BACKGROUND_MODEL`). Items with other people's words (`by_others`, or a chat any of whose messages, tool results and earlier parts included, holds a `core.text.untrusted` frame: Dana's own reply there may restate them) reach the model framed. A chat whose conversation holds a connected app's words anywhere (a frame naming the app, or the connector's net: docs/connector.md, "The net") is not read at all: nothing a connected app says is ever learned from. The prompt holds the user's name, their current facts (with ids and kinds), the proposals waiting, their "do not re-add" list (removed and dismissed), the space used and strict rules: most conversations teach nothing; keep only what will still be true in a month; no one-time events, plans, credentials, health or financial details, nothing about third parties beyond recognising them; what others claim is not a fact until the owner confirms it; one short line in the owner's language. Each fact comes back with a `confidence` (`high` / `medium` / `low`) and whom it is `about` (`owner` / `other`).
4. **Applies** at most 5 adds / proposals / updates, re-checking length, secrets, duplicates and "do not re-add". A fact **waits as a proposal** when it is a guess (`low`), or when it comes from other people's words unless it is `high` and about the owner (a source the model names that is not one of the pass's items counts as others' words when any item of the pass is); otherwise it is added at once. Updates are allowed only on learned facts (never the owner's own) and not from others' words unless `high`. New facts carry their source (`a chat`, `a call with <caller>`).
5. Saves the bookmarks only after a successful pass. Items over the batch cap wait for the next pass (nothing after them is skipped).

**Cost bounds**: one model call per pass at most, none when nothing non-trivial is new; ≤ 8 items / 14k characters of input per call; ≤ 5 changes per pass. **Failure**: that user's bookmark stays, and their next pass waits interval × 2^failures (max 6 h, counted per user); a success resets it. **No API key** for the model: passes are skipped with one warning. `ABOUT_LEARN=0` turns the loop off.

## Conversations (`addons/about/archive.py`, core's `core/thread_archive.py`)

The shared thread keeps its newest `THREAD_KEEP_MESSAGES`; older messages move to the user's archive instead of being deleted, grouped into conversations (a gap of `THREAD_ARCHIVE_GAP_HOURS`, default 3, starts a new one; docs/agent-actions.md, "The shared thread"). The about addon adds:

- **Summaries**: every 10 minutes (`summarize_conversations` job), up to 3 closed conversations per user get one or two plain sentences from the background model (purpose `thread_summary`, profile `fast`, effort low), oldest first. Closed: a newer conversation exists, or the thread's oldest kept message is a gap later. A conversation whose summary failed 3 times stays without one; no model key or a paused budget skips the pass.
- **Retention**: the `keep_conversations` setting of the user's `about` connection (days; empty: forever, the default). The daily job (04:30) and every change of the setting delete conversations that ended earlier.
- **Deleting**: one conversation (with its messages), or the whole history: every message of the shared thread and every past conversation (`core/thread.py::delete_history`, no undo; About facts stay). The page asks for a clear confirmation first.

## The About you page (`web/about.js`)

The addon's page (id `memory`, nav "About you"; `web/about.js`, pure part `web/about-core.js` = `DanaAboutCore`): one centred column (at most 720 px) of sections and groups, "Add a fact" (tonal) in the place header. Every change shows a snackbar with Undo.

- **To check** (when any): each proposal as a row with its source, **Accept** as the pill and "Edit and accept" / "Dismiss" in its "⋯".
- **The facts by section** (People, Home, Habits, Other): each fact is an editable row — its text is the editor, saved when it loses focus (Enter saves, Escape puts it back) — with "Move to another section" and **Forget** in its "⋯". The supporting line shows only for what Dana learned ("Learned from a chat · 3 Dec", "Saved when you asked · 3 Dec"); what the user added or edited has none. Then the space used (a thin meter and "Using 1,240 of 4,000 characters"), and a folded "Dismissed and removed" whose rows have **Restore**.
- **Learned phrases** (`GET /api/shortcuts`, `core/shortcuts.py`): each phrase with what it does and how often it ran (or "learning: seen 2 of 3"), **Forget this phrase** in its "⋯"; when there are none, one sentence saying what will be listed.
- **Past conversations**: a search (summaries, then messages: the matching words as the line), the conversations newest first ("Thu 3 Dec, 09:10–09:42", the summary as the line), "Show older conversations". A conversation opens in the same column under a page header (back to About you, "⋯" Delete this conversation): its Summary and Messages.
- **Conversation history**: "Keep past conversations" (Forever / 1 year / 90 days / 30 days) as a row with a select, and "Delete all conversation history…" in the error colour, which opens a confirmation that says what goes (every message on every device and every past conversation; facts stay) and that it cannot be undone.

## HTTP API (`addons/about/api.py`)

Bearer auth as everywhere; every route answers for the request's user, who needs `about` connected (else 403 `not_connected`). Another user's fact id answers 404, their undo id 404. Undo ids go to `POST /api/undo/{id}` (→ `{ok, label}`, 404 when expired after 15 min or used).

`GET /api/about`
```json
{
  "sections": [
    {"key": "people", "label": "People", "facts": [
      {"id": "3f9c0a1b2c", "text": "אמא calls most evenings", "source": "a call with אמא",
       "source_kind": "call", "source_ref": "<call id>", "status": "active",
       "learned_at": "2026-11-14T09:12:00+00:00", "updated_at": "2026-11-14T09:12:00+00:00"}
    ]},
    {"key": "home", "label": "Home", "facts": []},
    {"key": "habits", "label": "Habits", "facts": []},
    {"key": "other", "label": "Other", "facts": []}
  ],
  "used_chars": 23,
  "max_chars": 4000,
  "proposed": [{"id": "9a1b…", "text": "Noa is the piano teacher", "section": "people", "source": "a call with Noa",
                "source_kind": "call", "source_ref": "<call id>", "status": "proposed", "learned_at": "…", "updated_at": "…"}],
  "removed": [{"id": "…", "text": "…", "status": "dismissed", "…": "…"}]
}
```
All four sections are always present, in this order; hide empty ones. Facts are oldest first. Show `source` as "learned from …" for learned kinds. `proposed`: facts waiting for the user's OK, newest first. `removed`: dismissed proposals (`status: "dismissed"`) and removed facts (`"forgotten"`), newest first, at most 50; each can be restored.

`POST /api/about/facts` `{"text": "...", "section": "people"}` (`section` optional, guessed when omitted) → **201** `{"ok": true, "fact": {...}, "created": true, "undo_id": "..."}`; **200** with `created: false`, `undo_id: null` and the existing fact when it is already known; **400** `{"ok": false, "error"}` for empty / too long text or an unknown section.

`PUT /api/about/facts/{id}` `{"text"?, "section"?}` → `{"ok": true, "fact": {...}, "undo_id"}` (source becomes "you edited this" / `edited`); 400 bad input or nothing to change; 404 unknown or not active.

`DELETE /api/about/facts/{id}` → `{"ok": true, "undo_id": "..."}` (the fact becomes `forgotten`); 404 unknown or already removed.

`POST /api/about/facts/{id}/accept` `{"text"?, "section"?}` → `{"ok": true, "fact": {...}, "accepted": true, "undo_id"}`: the proposal becomes active (with the text / section given: kind `edited`); `accepted: false` with the existing fact when an active fact already says it (the proposal is dismissed). Undo puts the proposal back. 404 when it is not one of the user's proposals; 400 bad text or section.

`POST /api/about/facts/{id}/dismiss` → `{"ok": true, "undo_id"}`: the proposal becomes `dismissed` (listed under `removed`, never proposed again). 404 when it is not one of the user's proposals.

`POST /api/about/facts/{id}/restore` → `{"ok": true, "fact": {...}, "undo_id"}`: a dismissed proposal becomes proposed again, a removed (or dropped) fact active again. 404 for an active fact, a proposal or another user's id.

`fact` objects in replies: `{id, text, section, source, source_kind, source_ref, learned_at, updated_at, status}`.

`GET /api/about/recall?q=&section=` → the `recall` tool's findings (above, "Recall").

`GET /api/about/conversations?q=&before=&limit=` → `{"conversations": [{"id", "started_at", "ended_at", "messages", "devices": ["phone", "web"], "summary"}], "before": <cursor or null>, "keep_days": <int or null>, "keep_choices": ["forever", "365", "90", "30"]}`: newest first, 30 a page (`limit` ≤ 100), `before` the cursor of the next older page. With `q`: the conversations matching it (summaries first, then messages), each with `match` (`summary` / `message`) and `snippet`, no paging. Times are epoch seconds (as in the thread); `summary` is "" until written. `keep_days` null: kept forever.

`GET /api/about/conversations/{id}` → `{"conversation": {…the list fields…, "entries": [{"seq", "ts", "device", "role": "user"|"assistant", "text"}]}}` (words only, no tool calls); 404 unknown or another user's.

`DELETE /api/about/conversations/{id}` → `{"ok": true}` (no undo); 404 unknown or another user's.

`PUT /api/about/conversations/keep` `{"keep": "forever" | "<days>"}` → `{"ok": true, "keep_days": <int or null>}`; applied at once (older conversations deleted); 400 for anything else.

`DELETE /api/about/conversations` `{"confirm": true}` → `{"ok": true, "deleted_messages": <n>}`: deletes every message of the user's shared thread and every past conversation (no undo; About facts stay). 400 without `confirm: true`; 409 `{code: "session_busy", active_run}` while Dana is answering in the thread.

### Old `/api/memories` (the current Android Memory screen)

Served from the caller's facts, in the old shape (handlers in `addons/about/api.py`, calling `legacy.py`; 403 `not_connected` without `about`):

- `GET /api/memories` → `[{"key": "fact_<id>", "value": <text>, "category": <section>, "updated_at", "source"}]`, sorted by section. System rows and other old `memories` rows are no longer listed.
- `POST /api/memories {key, value, category}` → key `fact_<id>` edits that fact of the caller (category = a section moves it); any other key (also another user's `fact_<id>`) adds a fact for the caller (`"Key words: value"`, section from category, source `owner`). Reply `{"status": "created", "key": "fact_<id>"}`.
- `DELETE /api/memories/{key}` → `fact_<id>` forgets that fact of the caller (`{"status": "deleted", "key", "undo_id"}`); any other key deletes that old `memories` row as before, only for the owner of the old memories; 404 otherwise.

## Configuration

| Variable | Default | |
|---|---|---|
| `ABOUT_LEARN` | `1` | learner on/off |
| `ABOUT_LEARN_INTERVAL_MINUTES` | `30` | minutes between a user's passes (doubled per failure of that user, max 6 h) |
| `ABOUT_LEARN_QUIET_MINUTES` | `20` | a conversation counts as finished after this long without changes |
| `ABOUT_LEARN_MAX_ITEMS` | `8` | chats, thread exchanges and add-on items per model call |
| `ABOUT_LEARN_LOOKBACK_DAYS` | `14` | how far back the first pass looks |
| `ABOUT_MAX_CHARS` | `4000` | size cap of a user's active facts (prompt block ≤ this + 800) |
| `ABOUT_MAX_FACTS` | `80` | count cap of a user's active facts |
| `THREAD_ARCHIVE_GAP_HOURS` | `3` | (core) a gap this long between two archived messages starts a new past conversation |

The name in the prompt block and the learner prompt is the user's `name`, the learner's pronoun theirs (`core/user_profile.py`; `OWNER_NAME` only names the first admin when it is created).

Models: the learner `BRIEFING_MODEL` → `BACKGROUND_MODEL`; summaries `MODEL_THREAD_SUMMARY` → `BACKGROUND_MODEL` (profile `fast`; see `docs/configuration.md`). Per user, on the `about` connection: `keep_conversations` (days past conversations are kept; empty: forever).
