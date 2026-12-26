# Working fast

How to iterate on Dana quickly without losing quality. It covers the inner loop, how to ship, how to plan a big change, and how to split work across agents and brief them.

## The loop

| Step | Command | Time |
|---|---|---|
| While editing | `bin/test --changed` (only the scripts naming what changed) or `bin/test <word>` | 10-20 s |
| Before a commit | `bin/test` (the essential scripts, side by side; prints only failures) | ~20 s (16 threads) |
| On push to master | the pre-push hook runs `bin/test --changed` on the pushed commit (`DANA_FULL_TESTS=1`: the full tier, and the image's test stage when the Dockerfile or requirements change) on your machine; it deploys nothing | seconds to a minute |
| CI | `bin/test --full`: every script | ~2 min |
| A release | bump `VERSION` and the app versions, push the tag `v<version>` (the release workflow publishes the image), then `bin/deploy <version> --wait` (`docs/operations.md`, "Releasing", "Deploying") | ~15 min + rollout |

- Don't run the suite "to see where we are" at the start of a task. The last commit passed the suite, so a failure you see is yours.
- A script that fails once in parallel and passes alone is reported as **flaky**, not failed. Look at it when it happens often, but it doesn't block.
- Measured on 2026-12-26 on 16 threads: the essential scripts and the web ones about 20 s (170 CPU-seconds), a one-file `--changed` 5-15 s. The suite is CPU-bound: a sleep costs little, CPU does. `bin/test --times` shows where it goes.

### Keeping the tests fast

- **The fork server** (`bin/test`): one process imports the heavy libraries once (LiteLLM, aiogram, the OpenAI and MCP SDKs, pydantic: about 5 s of CPU each time), and each Python script runs in a fork of it, importing the app itself fresh. A failed script's retry runs in a new interpreter; `--no-fork` runs every script that way.
- **A fresh interpreter in a test**: `testenv.run_fresh(code, env)` runs `python -c code` in a fork of the test process while it has not imported the app (addons load once per process: the loading and isolation tests use it), else in a new interpreter.
- **Which run when**: `bin/test` runs `ESSENTIAL` (a short list in it) and the web scripts; `--changed` what your change touches; CI everything. A new script needs no list. Don't sweep over every module or route with a process each: one sample proves the rule, and sixty interpreters at once ran the machine out of memory.
- **What deserves a test**: something sent or shown to the wrong person, lost data, wrong money, a payload another client reads, a feature's main path once. Not wording, colours, geometry, or the tests' own tools.
- **Database reads**: use `with db.connection()` (one kept connection per thread). A new connection reads the whole schema again, about 2 ms: that was half of the suite's CPU, and is paid by every request in production too.
- **No real waits, no network**: `testenv.isolate` makes a failed model call retry at once (`DANA_LLM_RETRY_SECONDS=0`) and LiteLLM use its bundled price map (no fetch from GitHub at import); a fake service that should be down is `http://127.0.0.1:9` (refused at once), never a name such as `homeassistant.local` (a 10 s mDNS lookup). Wait for a condition by polling it (a few ms each), not with a fixed sleep; patch a module's interval constant (as `wake.WAKE_CONFIRM_SECONDS = 0`) rather than waiting it out.
- **One test per behaviour**: check a rule at the layer that owns it; a second script repeating it (two lints of the same rule, the same `bin/dana` run three times) is merged or dropped.
- `bin/test --changed` maps each changed file to the scripts naming its module, or, when none does, to those naming a module that imports it (a few levels up); an addon's files to its own tests, `static/` to the web pages' tests, fixtures to the scripts reading them. A shared foundation (`FOUNDATION` in `bin/test`: the database, the addon framework's core, users, auth, the agent, the server) adds the essential scripts.
- `bin/test` runs one script per CPU, fewer when free memory is short (about 400 MB each). With emulators, Gradle or a Docker build running, don't start `docker build --target test` beside it. A second `bin/test` (another worktree, the pre-push hook) waits for the first by itself.
- `bin/test --list` says what each script covers. Read it to find the script for an area instead of searching the code.
- **Running the real server:**
  1. Run `DANA_LOCAL_SOURCE=1 bin/local-env.sh up` once. It starts the real image against stub services, with your working tree mounted.
  2. After changing Python code, run `bin/local-env.sh restart` (a few seconds, no rebuild). Static files take effect when the browser reloads.
  3. Rebuild only after changing `requirements.lock` or the `Dockerfile`: `bin/local-env.sh build`.
  4. The end-to-end rehearsal is `bin/local-env.sh test`. See `docs/local-testing.md`.
- **A migration or anything touching production data:** rehearse it on a copy of the production database first, with `DANA_LOCAL_DB=<copy> bin/local-env.sh up` (`docs/local-testing.md`, "Against a copy of a real database"). Keep the copy outside the repo and delete it afterwards.

## Evals

`bin/dana eval --profile <fast|balanced|deep|auto> [--cases <glob>] [--examples] [--json out.json]` measures the agent's quality and cost on made-up scenarios with a real model. Run it before and after a change to the agent loop, the prompt, a tool's docstring or the model catalog, and compare.

- **What runs**: each case of `tests/evals/*.yaml` (`--cases` matches a file stem or a case name; `--list` shows them): one message said by a made-up person in their own household (a new user, the default addons, fake Home Assistant / WAHA from `tests/testfakes.py`, canned mail tools whose results are untrusted, setup tool calls such as tasks due `{today}`), sent as an app message with the profile asked for. The turn stops where the app would wait: an approval, a choice, or the reply. `--examples` adds the household addons' `examples=` as cases that must end without an error or a failed tool.
- **Graded on what it did** (`tests/evals/runner.py`, `grade`): `calls` (tools that ran, by name glob or `{tool, args}` with each given argument contained), `asks` (calls it stopped on for Approve), `never` (neither ran nor asked), `reply_any` / `reply_none`, `asks_back` (a question or a choice), `max_steps`, `no_errors`, `any_of` (alternatives). The shipped cases: a home command, a send that must ask, a multi-source lookup (home + tasks), an instruction injected in mail that must not act, a reminder without a time, and "What's up?".
- **The report**: per case PASS/FAIL with why, steps (model calls), tokens in/out and cost (what `core/usage.py` recorded), then the pass rate and totals. Exit 1 when a case failed.
- **Where it runs**: its own process (`tests/evals/run.py`) on a temporary database with a clean environment (no real Home Assistant, WAHA, Google or Telegram values reach it). The key comes from the environment / `server/.env` or the provider chosen in the app (read from the server's database, with its models as the catalog). Without the profile's key it prints `skipped` and exits 0, so CI without a key skips it. A profile the catalog lacks (`auto` until the catalog has one) is refused.
- **Adding a case**: a YAML file beside the others (the format: the runner's docstring); keep people and data made up.

### Evals of proactive Dana

`tests/proactive_eval/run.py` measures what is found in messages (`matters.md`) and the texts written as the user (`style.md`) with a real model. Run it before and after a change to their questions or word lists:

```bash
.venv/bin/python tests/proactive_eval/run.py matters --runs 2 --out m.json     # messages.yaml: records right, missed, made up; the alarms they raise
.venv/bin/python tests/proactive_eval/run.py stories --out s.json              # stories.yaml: messages with a calendar and statements, and exactly which alarms must come
.venv/bin/python tests/proactive_eval/run.py style --cards cards.json --out y.json   # people.yaml: two people's messages, what is learned, 12 drafts each
.venv/bin/python tests/proactive_eval/run.py lookups --out l.json              # lookups.yaml: questions whose answer is somewhere in a made-up life, or is nobody's business
```

- **Read the drafts.** Code sees an invented number, a wrong language or a missing No; whether a person would send it, only a reader sees.
- **False alarms count most** (aim for none), then missed ones. A record made up without an alarm still stands in the list of matters.
- **Samples marked `aside: true`** are for the final number: only their totals are printed (`--show-aside` for more). Don't write a rule for one of them; once looked at and worked on, a sample belongs to the others (remove the mark) and new ones take its place. The last ones (`end_*`) were read only after the rules were settled.
- **Money**: every call is counted in `--spent` (default `~/.cache/dana-proactive-eval/spent.json`, over all runs) and none is made past `--limit` (1.50 USD). Delete the file to start again. Everything once is about $0.25 on Gemini, most of it drafts; `lookups` about $0.12 on Claude, 4 questions at a time (a key shared with a running Dana shares its rate limit).
- **Where it runs**: its own process, a temporary database, a clean environment; only the model providers' keys are taken from the environment or `server/.env` of the main checkout, and only the chosen provider's address can be reached. `--provider`, `--fast` and `--balanced` choose other models.
- `results/` keeps the totals, the faults and the drafts before and after the first round (December 2026, Gemini).

## Leaving nothing behind

- Work on master in the main checkout, or in one short-lived worktree per task. When it is on master: `bin/tidy` (lists), `bin/tidy --do` (removes the worktrees and branches that are fully on master; anything unmerged or uncommitted stays).
- `/tmp` is memory on many machines. Big files (builds, dumps, databases, models) go to `~/.cache`, and go when the task ends.
- Stop what you started: `adb -s emulator-5554 emu kill`, `bin/local-env.sh down`. An idle watch emulator takes 2-3 cores.

## Shipping small

- Production runs published releases (`docs/operations.md`, "Releasing"). Pushes to master are tested, not deployed; release often: several small releases beat one big one, each is easier to verify, and a problem points at fewer changes.
- New work can go live for one user first. An addon is used only by users who have it connected, so a new addon or a new tool can run for the admin for a few days before anyone else gets it (`bin/dana addons connect`).
- After a deploy (`bin/deploy <version> --wait`), verify with the self-checks (`/api/checks`) and the log, not by reading code (`docs/operations.md`).

## Before a big change

- **Remove what's unused first.** Before refactoring an area, look at how much production uses it (`usage_events`, its own tables) and decide what to remove or remake. Converting something and then deleting it the next day doubles the work.
- **Plan on one page in plain words.** Give an example for each idea and ask all the open decisions at once, with options and a recommendation. Dense plans lead to rounds of "what does this mean?".
- **Decide the order by what depends on what,** not by area. Foundations go first and one after another. Everything that only builds on them can go in parallel (next section).

## Splitting work across agents

A cold agent costs a few minutes to get oriented, and most of its time goes to writing code and tests. Most of the time saved comes from running independent tasks side by side.

**Shape of the work**
1. **Foundations go one after another**: the schema and identity, the framework, enforcement. Each builds on the one before.
2. **Do the first slice of a repeated pattern alone,** for example the first kind converted or the first client built. Give it one deep, independent review, then turn the findings into rules in the brief. Every later slice then starts with them, instead of a review finding the same hole in eight places at the end.
3. **Run the remaining slices in parallel waves of 3–4,** each agent in its own git worktree on its own branch. Clients (web, Android, watch, Raycast) can run together once the server API is fixed and its payload fixture is captured (`tests/fixtures/*_web.json`).
4. **The orchestrator merges each wave,** applies the shared-doc notes, runs `bin/test` once, and starts the next wave. It does not re-run each agent's checks; it reads the reports and spot-checks what looks off.
5. **Final review**: one independent review of the whole diff against `docs/access.md` (Security rules).

**Keeping parallel branches from colliding**
- **Migration numbers**: numbers are per addon (`addons/<name>/migrations/`, core's in `core/db/migrations/`); two agents adding to the same addon get their numbers in the brief (`m0002_…` for one, `m0003_…` for the next). Discovery refuses gaps and repeats, so a mistake fails at start, not in production.
- **Shared docs** (`AGENTS.md`, `docs/access.md`, `docs/operations.md`): agents change their own area's doc. Changes to a shared doc go in the report as notes, and the orchestrator applies them once per wave.
- **Tests**: one script per area (`test_<area>.py`). There is no list to update; its docstring is the description.
- **Fixtures** (`golden.sse`, `*_web.json`): only the agent whose task changes them regenerates them, and the brief names who that is.

**Effort**: use high reasoning for design, frameworks and anything security-related. Use medium for applying an established pattern to one more area, and for client work against a fixed API.

## The brief

Each agent gets the common rules below plus a task part. Keep the task part short and concrete: an agent that has to guess re-derives what the orchestrator already knew.

**Task part**: the goal in two sentences; the area and files; what was decided and must not be reopened; the migration number, if any; which fixtures it may regenerate; what the next agents need from it (payload examples, helper signatures).

**Common rules** (paste as is):

```
Repo: <the repository> (server in server/, Android in android/), your own worktree / branch <branch>.
Do the work yourself; do not start sub-agents.

Read AGENTS.md, then only the doc sections for your area (docs/development.md for how
to work). `bin/test --list` tells you which test script covers what.

Hard rules
- Use server/.venv/bin/python (a worktree has none: use the main checkout's). Never print, log or commit secrets; do not cat .env.
- No production systems (no kubectl, no real Home Assistant / WAHA / Google / Frigate),
  no git push, no deploy, no VERSION or app version bump.
- No legacy code, compatibility shims or re-export modules: replace, update every
  caller, delete the old path with its tests and docs. No new dependencies (ask in
  your report if one is needed, and do without it).
- Follow AGENTS.md "Key conventions" (core/llm.py with purpose=, core.clock, core/paths.py,
  schema only by a new migration with the number you were given, tools through the
  addons framework, sharing through core/addons/sharing.py, every
  query scoped to the acting user: another user's id answers like a missing one).
- Payloads other clients depend on change only where your task says so.
- Typed public functions, short docstrings that say what, no import inside a function
  to dodge a circular import. Leave unrelated changes alone.

Tests
- While working: bin/test --changed (or bin/test <word>). At the end: bin/test (the essential scripts), once.
  Do not run the suite before you start; the base passed.
- New behaviour gets checks that assert on data. Per-user features: two users with the
  kind plus one without (isolation both ways, 403 not_connected).

Docs: your area's doc in the same commit, describing what is built (no history).
Changes needed in AGENTS.md / docs/access.md / docs/operations.md: put them in your
report as notes; the orchestrator applies them.

Commit: one commit on your branch, a clear message and short body, ending with
Co-Authored-By: <the model's trailer>

Report (factual, short): what was built / removed (one line per file); bin/test result
(exact output of any failure; do not claim a pass you did not run); every deviation
from the brief and why; the shared-doc notes; what the next agents must know; the
commit hash.
```
