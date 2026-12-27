# Kept answers

`core/kept.py`, `core/kept_api.py`, table `kept_answers` (core migration `m0028_kept`). Tests: `tests/test_kept.py`; the Android app reads `tests/fixtures/kept_web.json`.

The user asks once ("What did I spend on food this month?") and a home-screen widget keeps the answer on show, always current. The model runs once, to make a **plan**: which reading tool calls answer it, and which blocks (`answer-ui.md`) draw the datasets those calls offer. A refresh makes the same calls and draws the same blocks again, with no model call: `budget.no_model()` refuses one, also a tool's own.

## The plan

- Only tools that only read (`Tool.looks_up`, as in `find-out.md`) are offered, and each is checked again at every refresh. They run as the user, outside a chat run (`answer_ui.keep()` collects their datasets).
- One or two blocks: `bar_chart`, `line_chart`, `list`, `table`, `facts`. Every block draws a dataset. Words and numbers of the model's own are refused, and so is a number in a title that is not in the question: they would go out of date.
- A block remembers which call its dataset came from, and which of that call's datasets with the same fields it is.
- `when: {field, is}` on a block keeps the rows whose date is `past`, `today`, `tomorrow`, `this_week`, `next_7_days` or `this_month`, counted on the day of the refresh. So "what's on tomorrow" and "what is late" need no date in a call. It is part of the plan, not of the wire.
- A date or month (`2030-01-07`, `2030-01`) in a call's arguments is only right on the day of the plan. The first refresh of another day has the model make the plan again, at most once a day, and only when something asks for the answer.

## A refresh

Reading one answer that is older than 5 minutes refreshes it first. The reader waits up to 10 s; the work goes on after that, and the next read has it.

- It worked: new `blocks`, new `at`, no `error`.
- A call failed, its add-on is gone, or the new plan did not come: the old `blocks` with their old `at`, and `error` says why. The state stays `ready`.
- The calls worked but there is nothing now (no late tasks): the block is left out, so `blocks` can be `[]` with a new `at`. Facts are the exception: no row (no weather came) counts as a failure.
- Too few rows for a chart (the first day of a month), or too many: that chart is drawn as a list until it fits again.

## API

| | |
|---|---|
| `POST /api/kept {ask}` | 201 and the answer, `working`. `ask` is 1-300 characters (400 `invalid`); 12 a user (409 `limit`, with a `message`) |
| `GET /api/kept` | `{items: [...]}`, as they are, oldest first |
| `GET /api/kept/{id}` | one, refreshed when it is due; `?fresh=1` whatever its age |
| `DELETE /api/kept/{id}` | `{ok: true}` |

An answer: `{id, ask, title, state: working | ready | failed, error, blocks, at, live: true}`. `at` is the time of the data, `null` before there is any. Another user's is 404. One still `working` after a restart is begun again when it is read.

## Cost

Purpose `kept_answer`: the fast model, background work, so a spent budget stops it: a new question fails and says so, and an old plan waits until there is budget again.
