# Writing an addon

An addon is a folder with an `addon.py`; everything it adds to Dana is declared on the `addon` object there, as a field or with `@addon.<hook>`. Official addons and yours are written the same way. The design: [`../../docs/addons.md`](../../docs/addons.md).

**With a coding agent**: paste `Read https://ronganam.github.io/dana/build-an-addon.md and help me build a Dana add-on.` into any coding agent. That guide ([`../../website/build-an-addon.md`](../../website/build-an-addon.md)) has it ask what the add-on should do, propose the design for your yes, then do the steps below with you.

## Make one in five steps

Run the commands from the folder you keep your addons in; `bin/dana` is a Dana checkout's `server/bin/dana`. An addon lives in its own folder (its own git repository) and is installed on your Dana like any other: there is no other way in (`../../docs/addons.md`, "Where addons come from").

**1. New.** `bin/dana addons new tides` writes `./tides/`:

```
tides/                its own git repository (one commit)
  addon.py            addon = Addon("tides", ...): needs, touches, a setting, a line of the agent's instructions
  tools.py            tides_hello, tides_fact (an HTTP call), tides_rhyme (a model call)
  hooks.py            a Now card and a day item
  tests/              test_tides.py, with dana_harness.py (finds Dana) and fakes.py (users, model, HTTP)
  AGENTS.md           the author's guide: the loop, the rules, where each capability is documented
  REFERENCE.md        the add-on reference (addon-reference.md), copied in
  README.md           what it does (the catalog shows it)
```

`--title "Tide times"` names it for people; `--dir DIR` writes somewhere else. `--web` and `--worker` add a page and a sidecar (step 5, "Workers").

**2. Tool.** Change the tool in `tools.py` into what your addon does:

```python
from core.addons import Connection
from addons.tides.addon import addon

@addon.tool()
def tides_next(conn: Connection, place: str) -> str:
    """The next high and low tide at a place.

    Args:
        place: A beach or harbour.
    """
    return f"High tide at {place}: 14:05"            # conn.user, conn.settings, conn.credentials
```

The model sees the name, the docstring and the typed parameters; `conn` (the user's connection) is left out. Say when to use it in the manifest's `prompt_parts` (`PromptPart("guides", "For tide times, use tides_next.")`).

**3. Test.** Change `tests/test_tides.py` to call your tool, then `bin/dana addons check ./tides` and `bin/dana addons test ./tides`; `bin/dana addons dev ./tides` runs it in the local test environment, reloaded on save. The scaffold's test already has the users every addon test needs: Robin and Gal have the addon (each with their own setting), Maya does not, and it checks that she is refused.

**4. Install it on your Dana.** `DANA_TOKEN=<an admin's token> bin/dana addons install ./tides --server https://your-dana --restart` packs the folder (leaving out `.git/`, caches and what `.gitignore` names), uploads it, shows what it may touch and asks, then restarts the server so it loads (addons load at start). Turn it on in Settings → Addons, or `bin/dana addons connect <user> tides`. Ask Dana about the tides. Installing it again replaces the earlier upload. Once it lives in a git repository you can install a commit of it instead (`bin/dana addons install <repo>@<commit> --server …`; a private repository needs credentials the server's git can use), and `bin/dana addons publish` puts it in the catalog for everyone.

**5. Page.** A page in the web app is a script in the addon's `web/` folder and a line in the manifest:

```python
web=(Page("tides", panel="tides.js", style="tides.css", nav=Nav("Tides", icon="waves", order=60)),),
```

```js
// web/tides.js
(() => {
  "use strict";
  Dana.panel({
    async mount(el, api) {
      if (!el.firstChild) el.innerHTML = `<header class="top-bar"><span class="top-bar-title">Tides</span></header><div data-next></div>`;
      el.querySelector("[data-next]").textContent = (await api.call("/api/tides")).next;
    },
  });
})();
```

and the route it reads in `api.py` ("Routes"). `bin/dana addons new tides --web` writes all three. Install it again (step 4), and the page has a button in the navigation of every user who has the addon: among the places by its `order`, in the main bar when the user pins it (`Nav(..., primary=True)` puts it there by default, for a page most users open daily; `text="…"` puts a few words under a name that does not explain itself, in the Library; `web-design.md`, "Navigation").

From here: [`examples/addons/hello/`](../../examples/addons/hello/) is the same shape grown by a table, a job, an event handler and a Now card; `addons/tasks/` uses most hooks. [`examples/addons/showcase/`](../../examples/addons/showcase/) uses every capability once; the [reference](addon-reference.md) quotes it. To share an addon, `bin/dana addons publish` ("The add-on kit").

## The add-on kit

Commands for building an addon outside Dana's tree (`server/cli/kit/`; each takes the addon's folder):

| Command | What it does |
|---|---|
| `bin/dana addons new NAME [--dir PATH]` | writes the addon from `server/cli/template/` into `./NAME` (or `PATH/NAME`), its own git repository |
| `bin/dana addons check PATH [--json]` | the manifest against its JSON schema, imports (loaded in a clean process), migration names and order, a documented `Args:` line for every tool parameter, and what the code does against what it declares: hosts it calls (static scan of string literals in calls) against `touches.hosts`, environment values it reads against `needs` (`Need("env", …)`, a worker's `url_env`), imports of other addons against `needs` (`Need("addon", …)`). Each problem names the file and line and says the fix; exit 1 on an error |
| `bin/dana addons test PATH [-v]` | runs the addon's `tests/test_*.py` and `test_*.mjs`, each in a clean process with `DANA_HOME` set to this checkout, Dana's `.env` values removed |
| `bin/dana addons dev PATH [--once]` | checks it, starts the local test environment on your working tree with the addon mounted (`DANA_LOCAL_ADDONS`, `local-testing.md`), connects it for the first user and prints its log lines, tools, Now cards and day items; then watches the folder and, on a save, restarts the app and prints them again |
| `bin/dana addons publish PATH [--catalog-repo OWNER/dana-catalog] [--dry-run]` | runs check and test, pushes the addon to `OWNER/dana-addon-NAME` with `gh` (created if missing), tags `v<version>` with a release, and opens a pull request to the catalog repository adding or replacing its entry pinned to that full commit; `--dry-run` prints every `git` / `gh` command and the entry instead |
| `bin/dana addons install PATH --server URL [--restart] [--yes]` | packs the folder and installs it on the Dana at URL (an admin's token in `DANA_TOKEN`, else asked); `../../docs/addons.md`, "Installing an addon" |
| `bin/dana addons reference [--check]` | writes [`addon-reference.md`](addon-reference.md) from the code (manifest fields, hooks with signatures and examples from the showcase, the manifest JSON schema); `test_addon_kit.py` fails when it is out of date |

The scaffold's tests run without Dana's tree inside the addon: `tests/dana_harness.py` finds a Dana checkout from `DANA_HOME`, an importable Dana (when run by `bin/dana addons test` or `bin/test`), or a `dana` folder next to the addon, and says how to set `DANA_HOME` when none is found. `tests/fakes.py` has `three_users` (Robin and Gal with the addon, Maya without), `FakeLLM` (answers model calls, records each call's `purpose`) and `FakeHTTP` (a local server for the hosts the addon calls; point the addon's env override at its `url`).

## Reference

### The folder

```
tides/
  addon.py          addon = Addon("tides", ...)          the manifest (required)
  tools.py          @addon.tool() functions              imported when present
  hooks.py          jobs, handlers, Now cards…           imported when present
  demo.py           @addon.demo: sample data for the demo household (docs/household.md)   imported when present
  api.py            setup(app): its HTTP routes          registered automatically
  web/              its pages: scripts, styles           served at /addons/<name>/web/<file>
  worker/           a sidecar's Dockerfile and code      built and published by the addon's repository
  migrations/       m0001_baseline.py, m0002_…           its own tables
  requirements.txt  extra Python packages                checked at load (an installed addon uses the image's)
  tests/            test_*.py, test_*.mjs                run by bin/dana addons test (an official addon's by bin/test)
  README.md         what it does, settings, events       shown in the catalog
```

The loader imports `addon.py`, then `tools.py`, `hooks.py`, `demo.py`, the modules named in `modules=(...)`, then `api.py`, as `addons.<name>.*`; another module of the addon imports the manifest as `from addons.tides.addon import addon`. Sources: `server/addons/` (official) and `<data dir>/addons/` (installed: from the catalog, git or a folder); `DANA_ADDON_DIRS` (folders joined by `:`), for tests and development, replaces the installed one. A non-official addon that fails to load is skipped with the reason (`loader.failed()`, the Addons page); the server runs without it.

### The manifest

```python
from core.addons import Addon, Field, Nav, Need, Page, PromptPart, Touches, Worker

addon = Addon("tides", title="Tides", description="Tide times for your beaches", version="1.0.0",
              settings=(Field("beach", "Your usual beach", default="Main beach"),),   # per user, plain JSON
              credentials=(Field("api_key", "Tide service key"),),                    # stored encrypted
              prompt_parts=(PromptPart("guides", "For tide times, use tides_next."),),
              llm_jobs={"tides_summary": "fast"},
              web=(Page("tides", panel="tides.js", style="tides.css", nav=Nav("Tides", icon="waves")),),
              worker=Worker(port=8091, url_env="TIDES_WORKER_URL"),
              needs=(Need("account", "a tide service account", "Its API key gives the tide tables"),
                     Need("addon", "homeassistant", "Your home's location, for the nearest beach", optional=True)),
              touches=Touches(hosts=("api.tides.example",), stores_credentials=True))
```

Every field and its meaning: the `Addon` docstring in `core/addons/addon.py`; the table in `../../docs/addons.md`, "The manifest".

- **Prompt slots**: `PromptPart(slot, text, rank)`; the slots are `SLOTS` in `core/agent.py`, each with its joiner (`tools` lists "a, b, and c", `guides` are paragraphs). `{user}` becomes the user's name, `{currency}` their currency. An unknown slot fails the load.
- **Needs and touches**: say what running it takes and what it may touch, so people see it before turning it on (the Addons page, `bin/dana addons table`, the README for official addons; `../../docs/addons.md`, "Needs and touches"). `Need(kind, what, why, optional=False)`: `env` (the variable's name), `account`, `hardware` (a device or a server you run), `app` (the Dana Android app), `region`, `addon` (another addon's name; required ones are loaded first and must be on). `Touches(hosts, acts_outside, stores_credentials, reads)`: the hosts it contacts, whether it sends or changes things for the user outside Dana, whether it keeps credentials (required when it declares `credentials`), other addons whose data it reads. Write them with plain values (strings, tuples, True / False): the server reads `touches=` from `addon.py` without running it before installing, and an update whose touches grew asks the admin again. They are a disclosure, not a sandbox.
- **LLM jobs**: each purpose passed to `core.llm.complete(purpose=...)` is declared in `llm_jobs` with its default profile (`fast` / `balanced` / `deep`, or `LlmJob("fast", "Label")`); `MODEL_<PURPOSE>` in env overrides it. Work the addon does on its own (a background job's summaries, sorting, learning) is `LlmJob("fast", "Label", background=True)`: the monthly budget pauses it (docs/usage.md, "Monthly budget"); before a pass, `budget.holds("<purpose>")` says whether to skip it. A background purpose thinks at `low` effort; `LlmJob("fast", "Label", background=True, effort="medium")` asks for more (`low` / `medium` / `high`; a user-started purpose without one gets the model's default).
- **Spending for a chat**: a model call made while a chat runs counts toward that conversation's cost by itself (tasks created inside copy the run's context). Work a tool starts that runs on its own outside the run (a fresh `contextvars.Context`, a queue another loop drains) captures `usage.conversation()` when it is started and runs inside `with usage.scope(session=that or None):`, so its calls still count for that chat (`from core import usage`; docs/usage.md, "Per conversation"; the browser add-on's tasks do this).

### Make it easy to set up

The Addons page is a step-by-step setup built only from your manifest; it knows no addon by name. Give it the words once, in plain language for someone who is not technical:

```python
addon = Addon(
    "weather", title="Weather", icon="cloud-sun",                     # a Lucide icon name
    description="The weather where you are, in chat and the briefing",  # one line in the list
    features=("Today's weather and the week ahead", "Rain alerts before you leave"),  # "What it adds"
    setup=("Make a free account at openweathermap.org.",),            # steps outside Dana, before connecting
    examples=("Will it rain tomorrow?",),                              # "Try asking Dana", once it's on
    disconnect_warning="",                                             # what turning it off deletes ("" = nothing)
    credentials=(Field("api_key", "OpenWeather API key", label="API key",
                       help="On openweathermap.org: your name → My API keys → copy the Default key.",
                       url="https://home.openweathermap.org/api_keys", placeholder="0123456789abcdef"),),
    test=check,                                                        # run by itself right after Connect
)
```

- `Field(label=, help=, url=, placeholder=)`: the field's short name, where to find the value (one sentence, at most 200 characters), an `https://` page where it is found or made (shown as "Where to find it"; anything else is refused when the addon loads), and an example inside the empty input. `description` stays what the value is for (shown when there is no `help`).
- `features`, `setup`, `examples`: tuples of short sentences (at most 8, 200 characters each). Without `features`, the page lists the first docstring line of your tools. Pages your `web=` adds are named under "What it adds" by themselves.
- A password you need only once: `sign_in=` (`async (user, given, stored) -> {credential: value or None}`) signs in at the service with what was typed and returns what to keep in its place (a token, an API key), so the password itself is never stored; raise `InvalidValue(field, words)` for what the service refused, and the page says it under that field (`addons/bitwarden/client.py`).
- The steps the page shows: your `setup` lines, then the sign-in button (`connect_url`, `connect_label`) or the fields (credentials, and settings that are addresses), then Connect. Connect runs your `test=` and shows its reason in plain words when it fails, so return a reason a person can act on ("The API key was refused") rather than an exception name. Other settings appear once the addon is on, with suggestions from `options=`.
- A new user with no optional addon on sees a welcome suggesting the addons they can turn on (not `default_on` / `everyone` ones, nor ones that need a capability); yours is among them automatically.
- `tests/test_addons.py` checks that every official addon has an icon and features and every field a label and help.

### Server settings

A value for the whole server (an OAuth client, a webhook's signing key, a service key) is a server setting, declared like a setting:

```python
addon = Addon("tides", server_settings=(
    Field("signing_key", "The key the tide service signs its webhooks with", required=False,
          env="TIDES_SIGNING_KEY", label="Signing key", help="On the tide service: Settings → Webhooks."),
))
key = addon.server_value("signing_key")      # env → the stored value → the field's default ("" when none)
```

Types `TEXT` (write-only: the page says only whether it is set) and `ADDRESS` (normalised, shown). An admin edits them on the Addons page ("Server settings", `PUT /api/addons/<name>/server-settings`); they are stored encrypted with the credentials key in `server_settings` (`addon.<name>.<field>`). The field's `env`, when set, wins over the stored value (the page says so), so a deployment can keep it in its secret store. Read it on every use (an admin may change it while Dana runs); never cache it in a module constant. `env=` is refused on credentials and per-user settings.

### Webhooks

A service that calls Dana posts to a webhook the addon declares, with how the sender proves itself:

```python
from core.addons import credential, hmac_signature, server_setting, url_token
from core.addons.webhooks import WebhookCall

@addon.webhook("events", verify=hmac_signature("X-Tides-Signature", server_setting("signing_key"), prefix="sha256="))
async def events(call: WebhookCall) -> dict | None:       # POST /webhook/tides/events
    data = call.json()                                     # the raw body is call.body; headers, query
    ...                                                    # no user: find it from the payload
    return {"status": "ok"}                                # a dict (200), an aiohttp response, or None

@addon.webhook("pot", verify=url_token())                  # POST /webhook/tides/pot/<token>: one per connection
async def pot(call: WebhookCall) -> None:                  # runs as call.user, whose token it was
    ...
```

- **Checks** (`verify=`, one or a list that must all pass; a webhook without one is refused when the addon loads): `hmac_signature(header, secret, algorithm="sha256", encoding="hex", prefix="")` (the HMAC of the raw body; `sha1`/`sha256`/`sha512`, `hex`/`base64`), `shared_secret(header, secret)` (the header carries the secret), `url_token()` (the URL ends in a random token Dana made for one user's connection). A secret is `server_setting(name)` (declared in `server_settings=`) or `credential(name)` (the connection's own, only with `url_token()`: the connection must be known first).
- **What Dana does**: the paths need no Dana token (the sender has none); the body is read up to 1 MB (else 413); every check runs before the handler, comparing in constant time (403 when one fails, the handler never runs); an unknown path, a disabled addon or a token that names no current connection is 404 alike. A per-connection token is stored only as a hash (with the user it names) plus the user's own copy encrypted; turning the addon off for a user drops their token, and `webhooks.connection_token(conn, rotate=True)` makes a new one.
- **Where senders post**: the Addons page shows each connected user the address (with their token for a `url_token()` webhook; `webhooks.url_for(conn, path)` gives it in code). A handler that takes long starts a task and returns at once (`whatsapp/webhook.py`): senders retry slow answers.

### Signing in with OAuth

A service that signs users in with OAuth 2.0 (authorization code + PKCE) uses `core/addons/oauth.py` instead of its own routes:

```python
from core.addons import oauth

oauth.register(oauth.Provider(
    "tides", authorize_url="https://tides.example/oauth/authorize", token_url="https://tides.example/oauth/token",
    client=lambda: (addon.server_value("client_id"), addon.server_value("client_secret")),  # server settings
    addon="tides", scopes=("tides.read",)))
addon = Addon("tides", connect_url=oauth.connect_path("tides"), connect_label="Sign in with Tides", ...)

token = await oauth.access_token(conn, "tides")   # refreshed when it expired; Reconnect when refused
```

When the service refuses the refresh, `access_token` raises `oauth.OAuthError` and the user gets a Reconnect card. When it only could not answer (a timeout, HTTP 429 or 5xx), it raises the subclass `oauth.OAuthUnavailable` and asks for nothing: try again later. Calls at the same time share one refresh.

The Addons page's button opens `/api/oauth/<provider>/connect` (signed in), which sends the browser to the service with a one-time `state` bound to the user and a PKCE challenge; the service returns to `/api/oauth/<provider>/callback` (register that address, from `PUBLIC_URL` or the request, with the service), the code is exchanged and the grant stored encrypted in the connection's credentials (`oauth_token`), then the browser lands back on the Addons page with `?oauth=connected|denied|expired|failed&provider=<name>`. `on_grant=` stores the grant another way (the Google sign-in connects every Google addon from one consent: `addons/google_account/oauth.py`); `scopes=` can be a function of the user.

### Telegram buttons

A message with buttons goes through core.notify, and the press comes back to the addon:

```python
sent = await notify.telegram_send(chat_id, "<b>Tide alert</b>", parse_mode="HTML",
                                  buttons=(notify.Button("Snooze", "tides", key),))

@addon.telegram_button
async def pressed(user: User, key: str, press: notify.ButtonPress) -> None:   # one per addon, as the user
    if key not in mine(user): return await press.answer("This button has expired.", alert=True)
    await press.answer(); await press.edit("<b>Snoozed</b>", parse_mode="HTML")
```

The button's data is `a:<addon>:<key>` (64 bytes at most, so `key` is short: an id into your own store). Only a user who has the addon active reaches the hook; check that `key` belongs to them.

### Tools

`@addon.tool(...)` on `def f(conn, ...)` or `async def`. A write runs at once and registers an undo (`is_write=True`, `core/undo.py`); `confirm=True` asks the user first, and `describe=` gives the Approve card's words:

```python
def describe_delete(user: User, a: dict) -> Approval:
    return Approval(title=f"Delete “{a['title']}”", heading="Delete", emoji="🗑", question="Delete it?")

@addon.tool(is_write=True, confirm=True, describe=describe_delete)
```

Other flags: `pin` (a target given by name made exact before the card), `acts_outside`, `untrusted_result` (`agent-actions.md`), `needs`, `available`, `shortcut` / `shortcut_prep` / `shortcut_describe` (learned phrases), `lookup`; each is described in `Addon.tool`'s docstring. An unknown flag is a `TypeError`.

**Dana looks things up with your tools on her own.** When somebody asks the user something, she looks for the answer with every tool that only reads, yours too (`find-out.md`). A tool with no flag of a change or an act counts as reading, so set those flags truthfully, and `lookup=False` on one that reads but starts work or costs money. Nothing else to do: a clear first line of the docstring is what makes her find it.

**How the model gets your tools.** A chat turn does not carry every tool (docs/usage.md, "Where the tokens go"): it carries everyone's add-ons' tools, the user's most-called tools and the meta-tool `use_tools`. Every other add-on the user has is one line of the system prompt: its name, `title`, `description` and the names of its tools. The model calls `use_tools(addons=["<name>"])` (the name or the title) and your tools are in its next calls for as long as a call of theirs is in the conversation; calling one of your tools by name loads them too. So the manifest's `description` says what the add-on is for in a few words, and the tool names say what each does. Nothing to declare: every tool of a connected add-on is loadable, and the ones the user calls most become always-on by themselves. Realtime voice and `AGENT_TOOLS=all` send every tool.

Tools known only at run time (an MCP server's: `addons/mcp/`) are added with `addon.add_tool(name, func, description=, parameters=<JSON schema>, confirm=, acts_outside=, untrusted_result=, available=, realtime=)` (`realtime=False`: never in realtime voice) and taken away with `addon.remove_tool(name)`; tool names are global, so namespace them (`mcp_<server>_<tool>`) and limit who sees them with `available=`.

What makes a tool work well for the model:

- **The docstring is a prompt paid every turn.** Its first line says what the tool does and when to use it rather than a sibling; each argument gets its format and an example. Keep it short and true (a "partial update" must really be partial).
- **Take what the model has.** A name or an id, resolved either way; a clear `Error: …` that names the valid values or the tool to call next.
- **Updates change only what they are given.** Lists merge by name or key instead of being replaced, and long text takes edits (old → new) rather than a full rewrite, so one change is one small call.
- **Results are bounded and actionable.** Limits with a ceiling, long text cut with a visible note (results over 12,000 characters are cut blindly), the ids the next call needs, and what changed.
- **Reliable and cheap.** A timeout on every request, independent requests run together (`asyncio.gather`), nothing fetched or computed again that a short cache can keep, errors caught and logged rather than raised.
- **Content, not handles.** If the answer is inside a file, return its text (`llm.read_file` reads PDFs, photos and audio); a path or a file name alone leaves the model guessing.

#### On the connector

Other assistants (Claude, Claude Code, any MCP client) can call a tool too, as one of the user's connected apps, when the add-on marks it (`docs/connector.md`):

```python
@addon.tool(is_write=True, connector=Connector("add_task", "Add a task", gives="adding tasks and reminders",
                                               description="Add a task to the user's task list in Dana; …"))
```

`Connector(name, title, description=None, ask=None, params=None, pin=None, others_text=False, model=False, gives=None, stores=None)` (from `core.addons`): `name` is what the other assistant calls it (lower case, digits, `_`, at most 64 characters, unique across marked tools; `get_user_context`, `search`, `get_today_overview`, `list_live_activities`, `get_action_status` and `ask_dana` are core's), `title` what a person reads in that assistant's prompts. That assistant has none of Dana's prompt. Another marked tool named in the docstring or a parameter's text is shown by its connector name (whole identifiers only), so "call `list_projects` first" needs nothing; give a `description` (the tool's words) or `params` (`{"parameter": "its words"}`) when the text names a tool that is not marked or leans on what only Dana's agent has (the prompt's lists, the chat context). Dana's own agent keeps reading the docstring as it is; the input schema stays the tool's own. What a call may do follows the flags, decided as in a turn that carries others' text: reads and undoable writes run, `confirm` and `acts_outside` calls wait for the user's approval in Dana. `ask=` (True, or `ask(user, args) -> bool`) names calls that always wait, even when the user let the app run the tool without asking (a lock, a garage door). `pin=` (`pin(user, args) -> args`, sync or async) makes loose targets exact before the call is decided, its card made and the call held: a send to "Maya" becomes a send to the one chat id that name means, and a name that means several chats or none raises `ValueError` with a sentence (the app gets it as the refusal; never guess). The held call keeps and later runs the pinned arguments. A pin may add what it worked out as a keyword-only parameter whose name starts with `_` (`create_watch`'s `_spec`, the compiled watch the card shows): such a parameter is never in the tool's schema, so neither Dana's agent nor an app can pass it. `others_text=True` frames the result as others' text over the connector, for a tool whose result can hold what someone else wrote (a shared list's items, device names) without changing its flags for Dana's own agent; a marked tool is framed (`untrusted_result` or `others_text`) unless it returns only what the user wrote or Dana computed. `model=True` says a call of the tool may call Dana's model (directly, in its pin, or in work it starts: a task's emoji, a chat name matched, a voice note transcribed): its calls count against the app's model-backed calls a day, and a model call inside an app's call of a tool not so marked is refused (`budget.NotDeclared`; docs/connector.md, "Limits"). `gives=` is what the tool hands an app, in a short phrase the person reads when giving the app your add-on ("your bank and card transactions: payees, amounts, dates and notes"; at most 160 characters): the Connected apps page builds the add-on's line from these phrases, never from the manifest's `description` (which says what Dana does with it), so say the sensitive things plainly; without it the line shows the title. Mark what another assistant cannot get elsewhere; never mark a tool that runs code, drives a browser or a device shell, writes what every later prompt carries, or summarises with Dana's own model.

A tool that can be held and takes a target by name (a chat, a person, a task) gives a `pin=`, or says in `tests/test_connector_tools.py`'s reviewed list why its target is already exact. A pin's refusal that lists what others named (chats, tasks, people) puts the list in `core.text.untrusted`'s frame and its own instruction outside it (`resolve.exact_chat`). A pin also refuses what an app may never ask for (`ValueError`): `control_home_device` refuses a service of another domain than its one entity's. A tool that can be held gives its own card (`describe=`) naming what it does with every argument that matters, whole (the generic card is "<tool name>" and a list of values): a value that does not fit in the title goes in the body or a fact (one cut by `quoted` / `isolate` is added whole as "In full"), and each fact is one line. Work done for a connected app (its call, its `ask_dana`, a watch it made) sees only that app's add-ons: a tool that shows or writes another add-on's data (the people add-on showing calls, a task count on a project) asks `may_see("<add-on>")` (from `core.addons`; always true for Dana's own work) and leaves that part out, or asks first, when it is false:

```python
from core.addons import may_see

counts = tasks_service.project_task_counts(user, ids) if may_see("tasks") else {}
```

A marked tool that writes free text Dana later reads (a title, a note) keeps who wrote it, per column: an `app_text` column (`{column: app id}`) and `written_by_app` (an app with words still in the row), set by `core.authorship.writes(before, changed_columns, TEXT_COLUMNS, values)` on every write and `authorship.restored(...)` on an undo; payloads show `added_by_app` (`authorship.app_name(authorship.any_app(row, TEXT_COLUMNS))`), and every prompt reads such a column through `authorship.for_prompt(row, "title", "a task's title")` (docs/connector.md, "Rows an app wrote").

#### Text a connected app writes

Every tool that changes something (`is_write`, `confirm` or `acts_outside`) says which of its arguments are free text and where that text is kept, on the tool or on its `Connector(...)`: `@addon.tool(is_write=True, stores={"name": "tides_places.name", "note": "tides_places.note"})` (several places separated by commas; `""` for free text kept nowhere, a message it sends or a name it looks up; `"untrusted"` for text kept outside Dana where every tool reading it back returns it as others' words, `untrusted_result`, an email draft; `stores={}` when it takes none). **Every argument that can hold free text is listed**: one `stores=` does not list counts as text kept where no mark follows it (so it asks in such a conversation, and goes into the net), unless its type makes it no free text: a `Literal` (an `enum`) the value is one of, `Emoji` or `Color` (from `core.addons`: one emoji; a hex color or a color's name; `core/addons/shapes.py`, which also checks `date` and `date-time` formats) when the value has that shape, a number or a flag, or a key naming an id, a kind or a time (`task_id`, `due_at`). Lists and objects follow the same rule, field by field. An argument kept only in a shape the tool checks (a time it parses, one of fixed choices it validates, something it looks up) is listed as `""`. A connected app's call whose `Emoji` / `Color` value has not its shape is refused; the tool still checks the value where it keeps it (`shapes.emoji(value, default)`, `shapes.color(value, default)`), since its web routes write there too. `bin/dana addons check` names any parameter that can hold free text and is not listed. Why it matters: in a conversation that read a connected app's or others' words, what Dana writes stays theirs only where a mark follows it, so a call that would keep text anywhere else (a column neither a `UserTable` nor your add-on marks, or a tool that does not say) **asks the user first**, its card showing the text, unless the text is the user's own typed words. A marked tool that does not say is also **not offered to connected apps**: it still loads and Dana's own agent uses it, and the server logs one line at load, the Addons page shows it, and `bin/dana addons check` warns (it warns for any write tool that does not say). Then the framework does the rest:

- A `UserTable` over a declared table (or one given `texts=("name", "note")`) records, per row and column, which connected app wrote the text (core table `addon_text_marks`): the app whose work the call is, or an app whose words Dana's agent read in that turn, or others' words when that turn read others' messages; the user's own words take the mark away. `update` compares each text column with the row before: a whole-row save (an edit form sending every field back) that leaves the app's text as it was keeps the mark. Its `get` / `list` rows come back with `app_text` / `written_by_app` when an app wrote any of their text.
- Put such a column into a prompt (a prompt section, a context, a tool's result) through `framed(row, "name", "a place's name")` (from `core.addons`): an app's words come back inside a frame naming the app, anything else as it is.
- What read an app's row is the app's: a tool, the prompt section, a context hook, a briefing section or a job that read a row an app wrote (through a `UserTable`) has its whole result framed as that app's words (a section: every text of it), what it then writes is marked as the app's, and a model it asks through `core.llm` (`complete`, `complete_json`, `complete_tools`) is told first that the prompt holds an app's words, its answer part of that same result. So a summary or a poem a model made from an app's text is never read as Dana's own.
- As a net, the add-on's prompt section, its context hooks, its briefing sections and its tools' results pass through the framework: text that holds a value an app wrote in the add-on's declared tables, outside any frame, is framed whole as that app's words (compared by its words: case, spacing, punctuation, markdown escapes and zero-width characters ignored, after NFKC), and the turn that reads it asks before anything that matters. A short value (a one-word name) matches more than it should, so some of the add-on's own text may come framed; that only makes Dana ask more. Text the add-on keeps outside a `UserTable` (a file, a raw `INSERT`) is not marked: use `UserTable`, or `core.authorship` as the official add-ons do.

The showcase's plants are the example (`examples/addons/showcase/`: `showcase_add_plant`, `plants_section`).

A tool that lists messages other people wrote passes each one through `shown_to_app(message, sender=None)` (from `core.addons`; `sender` an SMS's sender when known): for Dana's own work it returns the message as it is, for a connected app's it replaces a verification or login message by one line and cuts card numbers to their last four (docs/connector.md, "Codes and card numbers"). The whole result is guarded again where it runs, by line, so a message spread over lines is still caught; per message is finer and knows the sender.

### Datasets

A tool whose answer is a series, a list or one thing's details can also offer it as data, so the model may answer with UI under its reply (`show()`: a chart, a list, a table, facts; `docs/answer-ui.md`). Its text result stays as it was; Dana adds the dataset's note line after it for the model (after the frame of an `untrusted_result` tool), keeps the rows on the chat run and formats every value itself (the user's currency symbol, thousands, "Jul" for a month):

```python
from core import answer_ui

answer_ui.offer("Spent by month", [{"month": "2026-07", "spent": 2310.0}, ...],
                fields=[answer_ui.Field("month", "Month", "month"),
                        answer_ui.Field("spent", "Spent", "currency", currency="EUR")],
                values={"typical": answer_ui.Value("Typical month", 2480.0, "currency", currency="EUR")})
```

- Field kinds: `text`, `number`, `currency` (with its ISO 4217 code), `percent` (0–100), `date` (`YYYY-MM-DD` or a `date`), `month` (`YYYY-MM`), `time` (`HH:MM`); a row's other keys are dropped, a missing value is empty. Values (a line on a chart: a typical month, a goal) are numbers.
- At most 200 rows, 12 fields and 8 values; a value that does not fit its kind raises `ValueError` (your bug, seen in your tests). Rows keep your order: chronological for a series, largest first for a breakdown (a list or table shows the first 10).
- Outside a chat run (a job, a route, your tests calling the tool) `offer` keeps nothing; in a test, bind a run (`runs._current_run.set(runs.Run(user, "s", "message"))`) and read `answer_ui.datasets()`, or wrap the call in `with answer_ui.collect() as offered:`. The showcase's `showcase_plants` offers its plants (the reference's "Datasets for answers with UI").

### Background work

```python
@addon.job(every=minutes(5))            # or daily="07:30", or at_start=True; delay= seconds; timeout=600.0
async def refresh(user: User) -> int:   # once per user who has the addon active, as that user
    return store.refresh(user)

@addon.service
async def watch(app) -> None:           # once per server; started again with backoff when it ends
    await my_websocket_loop()
```

One user's failure or timeout is logged and the next user still runs. `every=` and `daily=` keep their last run across restarts. Tests run one pass with `await scheduler.run_once(registry.job("tides.refresh"))`.

### Events and notifications

```python
events.emit("tides.tide.turned", user, place=place)          # core.events; never raises

@addon.on("tasks.task.created")
async def on_task(user: User, data: dict) -> None: ...       # in the background, as that user

await notify.send(user, notify.Message(text="High tide soon", kind="tide", data={}))

@addon.channel("push")
async def push(user: User, message: notify.Message) -> bool: ...   # True when delivered
```

Event names are `<addon>.<thing>.<what happened>`; list the ones you emit in your README. Tests wait with `await events.drain()`.

To tell the user something they did not ask for, do not send it: declare the kind on the manifest (`says=(SayKind("late", "A refund or delivery is late", level="moment"),)`), say it with `await speak.say(user, speak.Say(…))` and answer `@addon.still_true("late")`. Dana picks the moment, says each thing once and lets the user choose how often (`docs/speak.md`; the example is in `docs/addon-reference.md`). `notify.send` is for what the user asked for or set.

### Composer hooks

The Now screen, the briefing, search, self-checks and context chats are built from hooks; each is in the table of `../../docs/addons.md`, "The manifest", with its signature, and `examples/addons/hello/hooks.py` has a Now card with its action:

```python
@addon.now_cards
def cards(user: User, ctx: NowContext) -> list[Card]:
    return [Card(id=f"tides:{t['id']}", kind="tides", source="Tides", title=t["title"],
                 primary=core_cards.action("done", "Seen")) for t in store.open(user)]

@addon.now_action("tides")                                      # cards whose id is "tides:<ref>"
async def act(user, ref: str, action: str, args: dict, now) -> dict:
    store.done(user, ref)
    return core_cards.result("Seen")                            # core_cards.ActError(msg, 409) refuses
```

A self-check says whether something the addon depends on still works, and can carry the button that fixes it (`Fix` from `core.addons`): Settings → Needs attention and the check's Now card show it (`docs/now.md`, "Fixes"):

```python
@addon.selfcheck("tides_feed", "Tide feed")
def feed(user: User, now) -> Check:
    if store.stale(user):
        return Check(False, "no tides for 2 days", store.last_ok(user), title="Tides stopped arriving",
                     fix=Fix.run("refetch", "Fetch again"))     # or Fix.screen("tides", "Open Tides"), Fix.link(url, label)
    return Check(True, "fresh", store.last_ok(user))

@addon.fix("tides_feed")                                         # the server fix: runs for the user who pressed it
async def refetch(user: User, action: str) -> str:
    await service.fetch(user)
    return "Fetched the tides again"                             # raise ValueError("…") to refuse
```

**Credentials that stopped working**: when the service refuses the stored credentials (HTTP 401 / 403, a revoked token, a signed-out session), say so instead of failing quietly: `store.needs_reconnect(conn.user, conn.addon, "The tide service refused the API key.")` (`from core.addons import store`; `part=` / `label=` for one of several logins, as money does per source). The user gets a Reconnect card on Now, a failing `reconnect:<addon>` check and "Reconnect" on the Addons page, all opening the addon's connect flow (or the manifest's `reconnect_fix=`). New credentials and a connection test that passes clear it; when your own code sees the service accept them again, `store.reconnected(user, name)`. Never call it for a timeout or a 5xx: only the user can fix a refusal, anything else is worth a retry.

**Sessions of your own**: an add-on that works in conversations of its own (the jobs add-on: one session `job-<id>` per job) owns the sessions whose id starts with a prefix, and core asks it about them:

```python
@addon.sessions("tide-")                                         # session ids "tide-<anything>"
class TideSessions(SessionOwner):                                # from core.addons import SessionOwner
    protected, tools, now = True, True, False                    # can't be deleted alone; our tools from turn one; not on core's approval card
    def why(self, user, session_id):                             # "What Dana did" names it
        return action_log.Why("background", session_id, "Tides")
    def push(self, user, run, data):                             # the follow-up push; None sends nothing
        return {**data, "open": "/tides"}
    async def finished(self, user, run): ...                     # after every run there
    def before_message(self, user, session_id, text): ...        # before the user's own message starts one
```

**What Dana goes over**: a few times a day Dana reads what every add-on has to say and suggests what is worth doing (`looks.md`). An add-on with things that can be new or left open says them, in a small `news.py` named in `modules=`:

```python
@addon.news(rank=50)                                             # lower is read first; async when it asks a service (25 s at most)
def news(user: User, ctx: NewsContext) -> News | None:           # from core.addons import News, NewsContext
    return News(new=[f"High tide moved to {t['at']} [tide_id {t['id']}]" for t in store.changed(user, ctx.since)],
                open=[f"“{t['title']}”: {on_day(t['day'], ctx.now.date())} [tide_id {t['id']}]" for t in store.open(user)])
```

One line for each thing: exact names, times and amounts, how near or late it is in words (`helpers.on_day`), and in brackets the name and value of the parameter your own reading tool takes, so that Dana can open it. The most pressing first: a look reads 60 lines of `new` and 40 of `open` (`helpers.at_most` says how many more there are). Work out in code what a model misses, such as two things at the same time. Leave out what the user need not hear of; `None` when there is nothing. Raise when the service cannot be read: the look goes on without you.

`core_cards` is `from core import cards as core_cards`. Composer hooks are plain functions (they run in a worker thread); jobs, services, handlers, channels and the action hooks are `async`. Keys (a card prefix, a section, a check) are unique across addons. `core.addons.helpers` has shared time and search helpers (`parse_time`, `ago`, `when_phrase`, `match_score`, `like_pattern`…).

### Live activities

Something ongoing (a tide coming in, a delivery, a timer) can be a live activity: Dana shows it on the user's phone as an ongoing notification with a status-bar chip and keeps it current. Say what it shows; Dana validates it, drops updates that change nothing, batches the pushes and ends it at `ends_at` (`docs/live.md`; the showcase's "water now" in the reference):

```python
from core import live

await live.start(user, addon, "tide-7", live.Activity(title="High tide 14:20", icon="ship",
                 countdown=live.Countdown(high, "High tide"), refresh_at=high, ends_at=high + timedelta(hours=1)))

@addon.live_refresh(every=300)                         # also at the activity's refresh_at
async def refresh(user, current: live.Current) -> live.HookResult:
    return live.END if clock.now() >= current.activity.countdown.to else None   # or a new live.Activity

@addon.live_action                                    # a "server" Action's id, "select" or "stop"
async def act(user, current: live.Current, action: str, choice: str) -> live.HookResult: ...
```

Tests end-to-end without the phone: `await live.tick()` runs the loop once (expiry, due refreshes, pushes) with `core.clock.now` patched; `live.to_json(live.get(user, addon, key))` is what clients get.

### Screens

An addon's own screen on the phone and the web, in each one's Library, with no client code: describe it as data, Dana validates it and each client draws it in its own look; forms take text, long text (`multiline`), numbers, choices, switches, dates and times; buttons call the addon's screen actions or its tools, or open a screen or another place in Dana (`docs/screens.md`; the showcase's Plants screen in the reference):

```python
from core import screens, undo
from core.screens import Action, Done, Open, Row, Screen, ScreenContext, Section

@addon.screen("tides", title="Tides", icon="ship")
def tides(user, ctx: ScreenContext) -> Screen:
    return Screen("Tides", sections=[Section("Today", rows=[
        Row("High tide 14:20", "1.2 m", icon="ship", action=Action("Remind me", action="remind", args={"at": "14:20"}))])])

@addon.screen_action("remind")
async def remind(user, args) -> Done:
    ...
    return Done("I'll remind you at 14:00", undo_id)
```

Write a web page ("Pages" below) only for what a screen cannot show; when it shows the same thing as the screen, give both the same name (or declare the screen with `web=False`), so the web's Library lists it once.

Tests without a client: `await screens.render(user, addon, "tides", {})` is what a client gets, `await screens.act(user, addon, action="remind", args={...})` an action's answer.

### Data

```python
# migrations/m0001_baseline.py
VERSION, NAME = 1, "baseline"
def up(conn): conn.execute("CREATE TABLE tides_places (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL)")
```

`UserTable("tides_places", texts=("name",))` (from `core.addons`) reads and writes a user's rows; `texts=` names the columns a connected app's words may land in (those a tool declares in `Connector(stores=)` count too: "Text a connected app writes").

Numbered 1, 2, 3… per addon, applied at start (after a snapshot) inside the runner's transaction (never commit); a change is the next file, never an edit. Every query filters by the user: `tests/test_sql_scoping.py` fails a query on a table with a `user_id` column that does not name `user_id`, unless it carries a `# scoped:` comment with the reason. Never `CREATE TABLE` outside a migration.

### Routes

```python
async def get_tides(request: web.Request) -> web.Response:
    conn = store.require(request_user(request), "tides")      # 403 not_connected for a user without it
    return web.json_response({"next": "High tide: 14:05"})

def setup(app: web.Application) -> None:                       # api.py; behind the same sign-in as every route
    app.router.add_get("/api/tides", get_tides)
```

While an admin has disabled the addon its routes answer 404 `addon_disabled` before your handler runs.

### Pages

`web=(Page(id, panel, style="", nav=None), …)`: any number of pages. The id names the screen (`#panel-<id>`; `/<id>` and `#<id>` open it), unique across addons and never a core screen's (`now`, `chat`, `settings`, `addons`, `usage`, `debug`, `screens`). A page without `nav` has no button and opens from a link or `api.open(id)`. The shell loads each page's script when the app starts, the style the first time it opens, and gives it its own `<section>`.

```js
Dana.panel({
  scripts: ["tides-core.js"],            // optional: files beside it, loaded first, in order
  start(api) {},                         // optional: once, at registration (a badge: api.badge(n))
  async mount(el, api, arg) {},          // each time it opens; el is empty the first time; arg from api.open(id, arg)
  unmount() {},                          // optional: when the user leaves it
  opens: ["tide"],                       // optional: the ref types it opens (a Now card's ref.type, a day item's <type>_id)
});
```

With `opens`, the Now screen opens this page for a card or a day item that refers to one of those types, with the thing's id as `arg` (the tasks page opens `task`, Calls `call`, Inbox `notification`, Calendar `event`).

`api` (one object per page):

| | |
|---|---|
| `api.addon`, `api.page`, `api.base` | the addon's name; this page's id; the URL of its `web/` folder |
| `api.me` | who is signed in (`GET /api/me`) |
| `api.json(method, path, body)` | a JSON request that never throws: `{status, body}` (status 0: no answer) |
| `api.call(path, {method, body})` | a JSON request that throws `Error` (`.status`, `.body`) unless 2xx |
| `api.fetch(path, init)` | `fetch`, signed in, never from a cache (uploads) |
| `api.stream(path, {event: fn(data, ev)})` | Server-Sent Events; returns `{close()}` |
| `api.open(id, arg)` | a core screen (`now`, `chat`, `settings`, `addons`, `usage`), any page by its id, or a described screen (`screens/<addon>/<id>?<params>`) |
| `api.openSession(sid)` | a chat session in Chat |
| `api.draft.html(block)` | a prepared answer to a message (`draft` block, `docs/now.md`) with its Send; the document's `dana:draft` event says when to read the page's data again |
| `api.piece(name, el)` | draws a core piece into an element of the page: `"today"` (the morning briefing in a few lines) |
| `api.badge(value, tone)` | this page's navigation badge: a count (0 / null hides it) or a short text; tone `"quiet"` |
| `api.toast(text)`, `api.visible()`, `api.icons()`, `api.esc(text)` | a short message; whether this page is on screen; draw `<i data-lucide>` icons; HTML-escape |
| `api.markdown(text)` | Markdown as safe HTML (an answer, a summary): pictures only from Dana's own address, no styles. Never `marked` and `DOMPurify` yourself: a picture from elsewhere tells its server what the text says |
| `api.store.get(key, fallback)` / `.set` / `.remove` | `localStorage` that never throws |

A page uses only its own elements and `api`. It builds on the shell's tokens and classes (`static/styles.css`, `docs/web-design.md`; the language is `../../docs/design.md`): the roles `--ink`, `--ink-soft`, `--surface`, `--accent`, `--warm`, the named hues `--sage` / `--sage-tint` / `--sage-text` … for categories; a place header `.top-bar` with `.top-bar-title` (a supporting line in `.ibx-titles` > `.ibx-kicker`; the shell adds Ask Dana), or a page header `.top-bar.page-header` with a `.dn-back`; sections `.dn-section` / `.dn-section-title` (sentence case: no uppercase, monospace or serif labels); joined rows `.dn-group` > `.dn-item` (`-lead`, `-text`, `-title`, `-sub`, `-trail`) with one visible action `.dn-pill` and the rest behind `.dn-overflow` (the "⋯" that opens `api.menu(button, items)`); buttons `.btn-primary` (one per region), `.btn-tonal`, `.btn-text`, `.icon-btn` (with a `title`); `.chip` for filters only, `.dn-seg` for a view switch; `.dn-input`; `.dn-empty` (one sentence); `static/kit.css`: `.ibx` list and detail panes, toolbars, dialogs, fields, snackbars). User text goes in with `api.text(el, s)` (sets `dir="auto"`) and names inside a sentence with `api.bdi(s)`. The shared motion is `api.motion` (rows marked `.dn-row` rise in on the page's first opening, `complete(row)`, `flash(el)`, `number(el, text)`, skeletons with `.dn-shimmer`). Put pure logic in a `web/<x>-core.js` that sets `globalThis.<Name>` and test it with `tests/test_web_<x>.mjs` (the official pages do: shopping, projects, money, tasks, calls).

### Dashboard widgets

A tablet's or TV's dashboard (`dashboard.md`) is built from widgets addons declare. The function gives the widget's data for a user as JSON; a script in `web/` draws it:

```python
@addon.widget("tides_next", title="Next tide", script="widget.js", icon="waves", refresh=300,
              sizes=("small", "medium"),                         # of small / medium / large; the first is the default
              settings=(Field("beach", "The beach", default="", required=False, label="Beach"),),
              description="The next high and low tide")
def next_tide(user: User, ctx: WidgetContext) -> dict:          # or async
    return {"beach": ctx.settings["beach"], "next": store.next_tide(user, ctx.settings["beach"], ctx.now)}
```

```js
// web/widget.js
Dana.widget("tides_next", {
  style: "widget.css",                   // optional: a stylesheet beside it, loaded once
  mount(el, w, api) {                    // w = {id, widget, size, settings, data}
    el.innerHTML = `<div class="dw-big">${api.esc(w.data.next)}</div>`;
  },
  update(el, w, api) {},                 // optional: new data (default: emptied and mounted again)
  unmount(el, api) {},                   // optional: stop timers, close streams
});
```

The key is unique across addons. Settings are text `Field`s (at most 8) a person sets per placed widget on the editor; `ctx.settings` has each, its default filled in. `refresh` is how often (seconds, 0 or ≥ 10) the dashboard reads the data again; the widget's `api` adds `size`, `settings`, `refresh()`, `night()`, `kiosk` and `setValue(el, text)` to a page's. A user without the addon gets `not_connected` where a preset placed it, and the editor does not offer it. Build on the dashboard's shared classes (`.dw-big`, `.dw-sub`, `.dw-list` / `.dw-item`, `.dw-empty`…; `docs/web-design.md`, "Dashboards"): the dashboard is a low-power WebView, so no entrance motion.

### Workers

`worker=Worker(port=8091, url_env="TIDES_WORKER_URL")` declares a sidecar built from the addon's `worker/` folder (its own `Dockerfile`, self-contained; the app image leaves it out); the addon reaches it at the URL in `url_env`. While you write it, `bin/dana addons dev` builds and runs it. To deploy it, the addon's repository publishes the image (a workflow pushing `ghcr.io/<owner>/<repo>-worker:<commit>`) and the manifest names it, `Worker(port, url_env, image="ghcr.io/<owner>/<repo>-worker")`: deployments run that image at the installed commit and build nothing (`bin/dana addons workers --json`, `bin/deploy`). An addon installed from a folder records no commit, so its manifest names a tag (`image="ghcr.io/<owner>/<repo>-worker:1.2"`). `bin/dana addons new tides --worker` writes a small standard-library server and a tool that calls it. Deploying and running workers: `operations.md`, "Workers".

### Testing

`bin/test` runs `tests/test_*.py` and `test_*.mjs` of every official addon; `bin/dana addons test PATH` runs an installed addon's. A script starts with `import testenv; testenv.isolate("<name>")` (a clean environment and a temporary database; `DANA_ADDON_DIRS=""`), and an addon outside `server/addons/` sets `DANA_ADDON_DIRS` to a folder holding it before importing the app, as the scaffold's `dana_harness.start()` does (`examples/addons/hello`'s test installs it into the test's data dir instead, the way a server gets it). Cover two users with the addon and one without.
