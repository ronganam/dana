# The history of model calls

What every model call was asked and what it answered, kept to look back at ("why did Dana say that on Tuesday?"), to compare models on real cases, and to train a smaller model on the answers of a bigger one. **Off by default**: it holds the full text of prompts, and so everything Dana read for them.

Code: `core/model_history.py`, `cli/history.py`. Tests: `bin/test test_model_history`. What a call cost is `usage.md`.

| Setting (env) | |
|---|---|
| `HISTORY_DAYS` | how long to keep it; whole months older than that are deleted. `0` (the default): off |
| `HISTORY_MAX_MB` | above this the oldest months are deleted, never the current one (5000; `0`: no limit) |

Turning it off keeps no new calls and deletes nothing: remove the `history/` folder for that.

## What is kept

- **Calls**: every LiteLLM call (chat steps, background jobs, transcriptions; from usage's callback, so a call site does nothing) and every TypeSafe request: messages, tools, settings, the answer (text, tool calls, thinking, why it ended), with usage's `purpose`, `ref`, `session`, `user_id`, `model`, tokens, cost, `ms`, `error`, and Dana's version (`dana`). Realtime voice is not.
- **Items**: a notification when `NOTIFICATION_RETENTION_DAYS` deletes it, as it last was: its triage and what the user did with it (`removed_reason`, `action_status`). Younger ones are in the database. Another kind: `model_history.add_items(user_id, kind, rows)` before the delete.
- **Not kept**: the bytes of images and audio (their size and hash are), API keys, the prompt cache's marks.

A decision Dana makes with a call's answer is the call (`ref` `notification:<id>`) beside the item with the same id: what was asked, what was answered, what the user did.

## Storage

Apart from the database, so neither slows nor bloats the other: one SQLite file a month, `history/YYYY-MM.sqlite3` in the data directory (mode 0600). `calls` holds the metadata and points to `parts`: each message and the tool list, compressed, stored once a month under its hash. A chat sends the same tools and earlier messages at every step, so a step adds only what is new.

- **The call never waits**: it appends references to a queue (at most 500 calls; more are dropped, with a line in the log). Usage's loop writes it every few seconds on a worker thread. A failed write is retried, and never reaches the call.
- **Past months do not change** (except to forget something), so one can be copied or moved to a NAS with `cp`. Don't put the live folder on a network share: SQLite's locks are not reliable there.
- **Backups**: Dana's own backups leave `history/` out. `python -m core.db_snapshot` (a volume backup's hook) also writes a consistent copy of the current month, `snapshots/history-current.sqlite3`.

## Reading it

```bash
bin/dana history stats
bin/dana history calls --purpose notification_triage --since 2026-12-01 > calls.jsonl
bin/dana history calls --ref notification:<id>      # everything asked about one item
bin/dana history calls --session <id>               # one conversation, step by step
bin/dana history items notification > notifications.jsonl
```

One JSON object per line; `model_history.calls()` and `.items()` in code. These files are private: keep them out of any repository.

## Forgetting

Deleted from every month, their text included (`model_history.forget_later`): a user with everything of theirs, a chat, a call recording, an app removed from the Inbox. By hand: `bin/dana history forget USER --session ID | --ref REF | --everything`.

Not found by an id, so they stay until their month goes: a message that was also part of another call's prompt (a summary of several notifications, a briefing), and messages deleted one by one from the shared thread. `HISTORY_DAYS` is the promise that holds for everything.
