# Answers with UI (`show`)

Dana can answer with native UI under the reply: a chart of the user's spending, a list of today's events, a
comparison table, a person's facts with buttons. The model asks for it with the `show` tool; the server checks
it, resolves every value and stores a **resolved surface** on the assistant message. The web and the Android
app draw it with their own components in Dana's look (`../../docs/design.md`); every other surface (Telegram,
the watch, the car, read aloud, push, MCP, Raycast, Omarchy, the archive and `recall`) uses the reply text,
which is always there and always says the answer on its own.

The idea is A2UI's (https://a2ui.org: the agent describes UI as data from a fixed catalog, the client draws it
natively, no code crosses), but the wire is Dana's own small block format, resolved on the server. A trial on
2026-12-14 drew A2UI v0.9 with the official renderers on both clients; it was dropped because Dana's catalog
is its own anyway (no interop), the AndroidX renderer is alpha and forces Compose alpha app-wide, the web one
is 143 KB gzipped, and free component trees with data bindings are where models made mistakes. Two reviews
(Gemini, Claude) recommended exactly this shape.

## Rules

1. **Text first.** Every UI answer has a reply text that stands alone (it is what is read aloud and what the
   watch shows). UI is for what text says badly: a series of numbers, a list to act on, a comparison.
   Plain text stays the default; the prompt says so.
2. **Numbers in charts come from tools, never from the model.** A chart can only draw a **dataset** a tool of
   this run offered (below). No dataset, no chart. Lists, tables and facts may take a dataset or literal text.
3. **A tap never says more than the user can see.** An `ask` button sends its visible label as the user's
   message, nothing else; the server looks the button up in the stored surface (the client sends ids, not
   text). A surface made in a turn that read text written by others is **tainted**: a tap from it starts a
   turn that counts as tainted too (`agent-actions.md`, "Text written by others"). Taps never match or teach
   learned phrases, and are refused while an approval, choice or step-limit prompt is open.
4. **Opening is local.** An `open` button names a Dana path (`/money`, `/chat/<id>`, `/screens/<addon>/<id>`:
   the live-activity convention, `live.md`), never a web address. The client navigates; nothing is sent.
5. **Small and checked.** At most 4 blocks; limits per block below; the whole surface at most 32 KB. Anything
   off is refused with words the model can act on, as the tool's result, and the turn goes on (the model
   fixes it or answers in text).

## Datasets (what tools offer)

A tool offers structured data next to its text with `core.answer_ui.offer(...)`:

```python
from core import answer_ui

rows = [{"month": "2026-07", "spent": 2310.0}, ...]
answer_ui.offer(
    "Groceries by month",
    rows,
    fields=[answer_ui.Field("month", "Month", "month"),
            answer_ui.Field("spent", "Spent", "currency", currency="ILS")],
    values={"typical": answer_ui.Value("Typical month", 2480.0, "currency", currency="ILS")},
)
return "...the tool's text as before..."
```

- `offer` keeps the dataset only inside a chat run (outside one it returns a dataset whose `id` and `note` are
  `""`, so a tool calls it unconditionally). Datasets live on the run (`runs.Run.datasets`), not in the prompt;
  the model sees only the `note` line, which the agent loop adds after the tool's result (`agent._execute_tool`:
  after the frame of an `untrusted_result` tool, so it is never inside text others wrote, and after the
  result's length cap, so it is never cut): `[Dataset d1 "Groceries by month": 6 rows; fields month (month),
  spent (₪); values typical (₪). To answer with these rows, call show() (chart it) instead of listing them.]` The client's `tool_end` shows the result as the tool
  gave it. A turn suspended for an approval, a choice or the step limit keeps its datasets in its pending
  state for the run that resumes it; an Auto hand-over keeps every note in the retold steps.
- `answer_ui.keep()` collects what one tool call offers outside a chat run (kept answers: `kept.md`).
- Field kinds: `text`, `number`, `currency` (with `currency`, ISO 4217), `percent` (0–100), `date`
  (`YYYY-MM-DD`), `month` (`YYYY-MM`), `time` (`HH:MM`). The server formats every value for the user
  (their currency and language) when it resolves a surface; clients never format.
- Limits: 200 rows, 12 fields, 8 values per dataset; 20 datasets per run.
- Offering tools: money `money_summary` (its breakdown: by month, category, group, merchant, account, week or
  day, so one category's months too) and `money_flow` (where the money went, with income / spent / set aside /
  left over as values), calendar `search_calendar` (the events found), essentials `whats_up` (the rest of today: title, time, part of the day), `get_weather` (today at
  Home), tasks `list_tasks`, people `get_person` (one person's facts), the showcase example's
  `showcase_plants`. Writing an addon: `writing-an-addon.md`, "Datasets".

## The tool

`show(text, blocks)` is an essentials tool (every user, always on; its JSON schema and description are
`answer_ui.PARAMETERS` / `DESCRIPTION`, registered with `addon.add_tool(..., realtime=False)`). The agent loop
answers it itself (`AgentOrchestrator._show`; it never reaches the tool's function, realtime voice and
`run_code` never get it). It ends the turn when it is valid: `text` becomes the reply, `blocks` the surface.
Words before it in the same message are dropped (the prompt asks for none). It must be the only tool call of
its message (beside others it is refused and they run). Every model profile gets it.

In the stream a `show()` call is never a step: no `tool_call`, `tool_start` or `tool_end` for it, valid or
refused. A valid one ends with `final {content, ui}`; text the model streamed in the same step is replaced by
`content` (clients replace the step's streamed bubble with `final.content`, as they already do).

Blocks the model writes (`dataset` is a dataset id from this run; `x`/`y`/`title_field`/… name its fields):

| `type` | Fields | Limits |
|---|---|---|
| `bar_chart` | `title?`, `dataset`, `x` (label field), `y` (number field), `highlight?` (`none` · `last` · `max`), `reference?` (a value name of the dataset) | 2–24 bars |
| `line_chart` | `title?`, `dataset`, `x`, `y`, `reference?` | 2–60 points |
| `list` | `title?`, either `dataset` + `item {title, supporting?, value?}` (field names) or `items [{title, supporting?, value?}]` (text); optional per item `open` (a Dana path, or `open_field` naming a field that holds one) | 1–10 items |
| `table` | `title?`, either `dataset` + `columns` (field names) or `columns [labels]` + `rows [[text]]` | 1–4 columns, 1–10 rows |
| `facts` | `title?`, either `dataset` + `fields` (one row's fields; `row?` index, default 0) or `facts [{label, value}]` | 1–8 facts |
| `actions` | `buttons [{label, ask: true}` or `{label, open: "/path"}`, `style?` `filled` · `tonal` (default) · `text`] | 1–3 buttons, at most one filled |

A list or table from a dataset shows its first 10 rows (tools order them: chronological for a series, largest
first for a breakdown). A chart refuses negative values, and its `reference` must be in the units of `y`.
Text the model writes is plain: Markdown or a web address in it is refused. Titles are at most 80 characters,
labels 40, list and fact text 200, table cells 80.

Errors come back as the tool result (`answer_ui.ShowRefused`), e.g. `show() wasn't shown: block 1
(bar_chart): dataset "d3" doesn't exist in this turn (offered: d1, d2). Fix it and call show() again, or
answer in text.` Arguments that are not JSON get the parser's words. After two refused calls in one turn
(counted from the turn's own tool results, so it holds across a suspension) the next is refused without
checking ("answer in text").

## The resolved surface (the wire)

On the assistant message (stored, in `GET /api/sessions/*` `messages`, and on the `final` run event) as `ui`:

```json
{"v": 1, "id": "ui_<12 hex>", "tainted": false, "blocks": [ ... ]}
```

Every block carries `type`, `id` (`b1`, `b2`, …), `title` (`""` when none) and only display values: numbers
for geometry and the server's words for them. The fixture `tests/fixtures/answer_ui_web.json` has one of
each (six blocks: `tests/test_answer_ui.py` lifts the four-block limit to resolve it), and the web and Android
tests read it:

- `bar_chart` / `line_chart`: `unit` (`number` · `currency` · `percent`), `points [{label, value, display,
  highlight}]` (`highlight` only on bars), `reference {value, display, label}` or `null`, `summary` (one
  sentence for screen readers: every label and value; the dataset's title when the block has none), `max` (the
  axis top: the smallest 1, 1.5, 2, 2.5, 3, 4, 5, 6 or 8 × a power of ten at or above the largest value and
  the reference) and `ticks [{value, display}]` (3 gridlines: 0, half, `max`).
- `list`: `items [{title, supporting, value, open}]` (`""` when none).
- `table`: `columns [{label, align}]` (`end` for number-like fields), `rows [[text]]`.
- `facts`: `facts [{label, value}]`.
- `actions`: `buttons [{id, label, kind: "ask" | "open", open, style}]`.

Text is plain (no Markdown, no links); clients draw each text in its own direction (`docs/design.md`, mixed
direction). The server's words: numbers with thousands separators and at most two decimals ("8,120",
"3.25"), percent "42%", money with the field's currency symbol ("₪2,310"; cents only when there are any,
"₪412.30"; a chart's amounts in whole units), a month "Jul" when the field's months are all in one year ("Jul
2025" otherwise), a date "3 Dec" ("3 Dec 2025" in another year), a time as given ("16:30"). English month
names, as everywhere on the server.

## Taps

- `open`: the client goes to the path (web: the shell's route (a page's id: `/tasks`, `/money`) or an
  add-on's screen, `/screens/<addon>/<id>` (`screens.md`); Android: `LiveActivities.openTarget`).
- `ask`: `POST /api/assistant/message {session_id, message: <the button's label>, tap: {ui, button}, device,
  surface}` → SSE as any message. The server finds the surface in the user's session (`session.find_ui`: the
  thread's stored messages or an ordinary session's history; 404 `ui_not_found` when it is gone to the archive,
  another user's or made up), checks the button is an `ask` button whose label equals `message` (400
  `tap_mismatch`; an `open` button never sends), refuses while a prompt is open (409 `prompt_open`), starts the
  turn without learned-phrase matching, tainted from its first step when the surface was (`"untrusted_context"`,
  the approval's `reason`). The user message stores `tap: {ui, button}` (a display key, on the state's user
  message too). A refusal's body is `{error: <words>, code: <reason>}`, as for a busy session (409
  `session_busy`); clients read `code`.

## History and the model

- The stored assistant message is `{role: "assistant", content: <text>, ui: {...}, tool_calls: [show call
  with the blocks as written]}` followed by the tool result `Shown.`, so the next turn's model knows what it
  showed (and can say "the chart above"). `ui` is a display key (`history.DISPLAY_KEYS`, stripped from the
  thread's model window and from an ordinary session's history alike); the prune budget counts what the model
  sees. A suspended turn's pending state never carries `ui` (only its datasets).
- `format_session_history` draws the `show` call as the reply's `ui`, never as a tool step.
- The thread archive keeps the text only (an archived conversation has no UI).
- Learned phrases never learn a turn that showed UI.

## Where it is drawn

- Web: `static/answer-ui-core.js` (pure: the block → view model, chart geometry, the HTML, a tap's body), drawn
  by `static/app-chat.js` under the reply in the Chat screen and the conversation pane (styles in `styles.css`
  §5, `.aui*`); `static/app-stream.js` puts the `final`'s `ui` on the reply's bubble and keeps a stored reply's;
  `tests/test_web_answer_ui.mjs`, `tests/test_web_stream.mjs`. Details: `web-design.md`, "Answers with UI".
- Android: `ui/components/answerui/` (models and chart geometry in `data/answerui/`), drawn under the reply in
  the thread pane, the assistant sheet (and the kiosk, without open buttons) and the TV overlay (ask buttons as
  its focusable chips, no open buttons); `ChatController.tapAnswer` sends the tap, a refusal is said in a line
  and leaves no bubble. `AnswerUiContractTest` reads the fixture; debug builds draw it in
  `AnswerUiPreviewActivity`. Details: `android/DESIGN.md`, "Answer UI".
- Text only: Telegram, the watch, the car, read aloud, push, MCP, Raycast, Omarchy.

## Settings

`answer_ui` (server setting, Settings → The model; env `ANSWER_UI` wins): `on` (default) or `off` (the tool is
not offered: its availability rule). `GET /api/llm/answer_ui` → `{mode, from_env}`, `PUT /api/llm/answer_ui
{mode}` (`manage_server`; 400 `invalid` for another mode), like `/api/llm/tools`.
