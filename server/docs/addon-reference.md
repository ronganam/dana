# Addon reference

Generated from Dana's code by `bin/dana addons reference` (`server/cli/kit/reference.py`): do not edit it by hand; Dana's tests fail when it differs from the code. Every example is code of the [showcase addon](https://github.com/ronganam/dana/blob/master/examples/addons/showcase), which uses each capability once and is tested with Dana. The guide to writing one: [`server/docs/writing-an-addon.md`](https://github.com/ronganam/dana/blob/master/server/docs/writing-an-addon.md); the design: [`docs/addons.md`](https://github.com/ronganam/dana/blob/master/docs/addons.md).

## Contents

- [The folder](#the-folder)
- [The manifest](#the-manifest)
- [Manifest values](#manifest-values)
- [Functions on the manifest](#functions-on-the-manifest)
- [Hooks](#hooks)
- [What hooks get and return](#what-hooks-get-and-return)
- [Live activities](#live-activities)
- [Screens](#screens)
- [More examples](#more-examples)
- [The manifest as JSON](#the-manifest-as-json)

## The folder

```
<name>/
  addon.py          addon = Addon("<name>", ...): the manifest (required)
  tools.py          @addon.tool() functions              imported when present
  hooks.py          jobs, handlers, Now cards…           imported when present
  <module>.py       more hooks: list it in modules=(...)
  api.py            setup(app): its HTTP routes          registered automatically
  migrations/       m0001_baseline.py, m0002_…           its own tables
  web/              its pages: scripts, styles           served at /addons/<name>/web/<file>
  worker/           a sidecar's Dockerfile and code
  requirements.txt  extra Python packages
  tests/            test_*.py, test_*.mjs                bin/dana addons test
  README.md         what it does, settings, events       shown in the catalog
```

Another module of the addon imports the manifest as `from addons.<name>.addon import addon`.

## The manifest

`addon = Addon("<name>", ...)` in `addon.py`. Every field but `name` is optional.

| Field | Type | Default | What |
|---|---|---|---|
| `name` | str | required | Unique id (`"homeassistant"`), the folder's name. |
| `title` | str | `''` | Its name for people ("Home Assistant"); default: the name, capitalised. |
| `description` | str | `''` | What it does, in a sentence (also the line the model reads to load its tools). |
| `version` | str | `''` | Its own version ("1.0.0"). |
| `needs` | list of Need | `()` | What running it takes, a `Need` each: env values, accounts, hardware, the phone app, a region, other addons (required or `optional`). The required addon needs are `depends`: loaded (and their migrations run) before it, on for a user before it is active for them; a site / installed addon whose required addons are missing is not loaded. |
| `touches` | Touches | `Touches()` | What it may touch beyond Dana's own data (`Touches`: hosts, acting for the user outside Dana, stored credentials, other addons' data). An addon with `credentials` must say it stores them. |
| `credentials` | list of Field | `()` | Fields needed to connect, stored encrypted. |
| `settings` | list of Field | `()` | Per-user choices, stored as plain JSON (defaults allowed). |
| `server_settings` | list of Field | `()` | Values for the whole server (an OAuth client, a webhook's signing secret, a service key), declared like `settings` (`Field`; type `TEXT` or `ADDRESS`). An admin sets them on the Addons page; they are stored encrypted (`core.server_settings`), a `TEXT` one is write-only, and a field's `env` variable, when set, overrides the stored value. Read with `server_value`. |
| `default_on` | bool | `False` | New users get it turned on (it must need no credentials): `connect_defaults`. |
| `everyone` | bool | `False` | Every user has it, with no row and no way to turn it off (the `essentials` addon). |
| `requires` | str or None | `None` | An `AccessLevel` capability the user's level must have to connect it (`"ops"`), or None. |
| `prompt_parts` | list of PromptPart | `()` | The addon's pieces of the agent's fixed instructions (`PromptPart`), included only for a user who has the addon (`prompt_parts`); the slot must be one of `core.agent.SLOTS` (checked when loading). |
| `llm_jobs` | dict of str → str or LlmJob or None | `None` | Its LLM purposes and their default model profile (`{"task_emoji": "fast"}`, or an `LlmJob` with a label): `core.llm` accepts them as `purpose=`. |
| `web` | list of Page | `()` | Its pages in the web app, any number: a tuple of `Page` (files served from its `web/`; page ids unique across addons). |
| `worker` | Worker or None | `None` | Its sidecar (`Worker`): a published image, or built from its `worker/`. |
| `events` | list of EventType | `()` | The events it emits (`EventType`), for the event catalog (`event_types`): each named `<this addon>.<thing>.<what happened>`, once. Emitting does not need a declaration; declaring makes the event watchable. |
| `says` | list of SayKind | `()` | The kinds of things it says to the user unasked (`SayKind`), through `core.speak.say` as `<this addon>.<name>` (an undeclared kind raises). Each needs its `@addon.still_true(name)` (checked when loading). |
| `modules` | list of str | `()` | More modules of its folder the loader imports after `addon.py` and `tools.py` (dotted, relative: `"calls.tools"`): where its other tools and hooks are declared. `hooks.py` is imported without being named. |
| `order` | int or None | `None` | Its place among the official addons (lower first; others follow by name). |
| `on_connect` | function | `None` | Called with the user right after the addon is connected for them (e.g. `tasks` gives them the default task lists); a failure is logged and does not undo the connection. |
| `on_credentials_change` | function | `None` | Called with the user right after `update` changed the stored credentials (another address or account: `whatsapp` learns its account again); a failure is logged and does not undo the change. |
| `on_change` | function | `None` | Called with the user right after any connect, update or disconnect of the addon for them (`money`: delete the user's money data once it is disconnected); a failure is logged. |
| `prompt_section` | function | `None` | The addon's section of the agent's system prompt for a user (`about`: their facts), asked on every turn through `prompt_sections` only while the user has the addon connected, and placed in the fixed addon order before the date/time line. It must be cheap (cached), never block and return "" for nothing. |
| `test` | function | `None` | An async function of a stored connection making one cheap request: None when the connection works, else a short reason (never a secret). `POST /api/addons/{name}/test`. |
| `options` | function | `None` | An async function of a stored connection returning values a client can offer for its settings, read from the user's own service. `GET /api/addons/{name}/options`. |
| `change_requires` | str or None | `None` | A capability the user who *makes* a change needs to connect, update or disconnect the addon, for themselves or anyone (`cameras`: `manage_users`, so an admin decides who sees which cameras). Existing connections keep working for their user. |
| `validate` | function | `None` | The addon's own rule over the values a change would store (`SettingsRule`; `shopping`: one list per Telegram group, the active list; `whatsapp`: one user per WAHA session). |
| `blocked` | function | `None` | A function of the user's connection returning why its tools cannot run for it right now, or None (`whatsapp`: the account its WAHA reports is held by another user's connection). Asked by `execute` before each of the addon's tools; the reason becomes the tool's result (`"Error: <reason>"`), the tool function is not called. |
| `connect_url` | str or None | `None` | A path of this server that connects the addon by a sign-in at the service instead of typed credentials (the Google addons: `/api/google/connect`); clients offer it as a button. |
| `connect_label` | str | `''` | That button's words ("Connect Telegram"); empty: the Google sign-in's. |
| `realtime` | bool | `True` | False keeps the addon's tools out of realtime voice calls (`gmail`: mail is read best on a screen): there they are neither offered nor run, but those marked `@addon.tool(realtime=True)` (its sends, which voice hands to the chat for approval). |
| `icon` | str | `''` | Its icon on the Addons page: a Lucide icon name (`"house"`). |
| `features` | list of str | `()` | What it adds for the user, a short line each in plain words ("Turn lights and devices on and off"); empty: the first line of each tool's docstring. |
| `setup` | list of str | `()` | Steps done outside Dana before connecting, in order, one sentence each ("Install the WAHA server", "Scan its QR code with WhatsApp"); the Addons page numbers them before its own steps. |
| `examples` | list of str | `()` | Things to say to Dana once it is on ("Turn off the living room lights"): shown after connecting. |
| `disconnect_warning` | str | `''` | What disconnecting deletes, in one sentence (`money`: the logins and transactions); empty: nothing is deleted. |
| `reconnect_fix` | Fix or None | `None` | Where its Reconnect button goes when `needs_reconnect` says a connection's credentials stopped working (a `Fix`); None: its own page on the Addons page (`Fix.connect`). `money` sends it to the Money page, where each bank login is fixed. |
| `sign_in` | function | `None` | `async (user, given, stored) -> {credential: value or None}`: signs in at the service with the credentials someone just typed (`given`; `stored`: the ones kept until now) and returns what to keep in their place, so a password is never stored (`bitwarden`: the master password becomes an API key and the vault's key). Runs before anything is stored, after the values' own rules; raises `InvalidValue` for what the service refused. The typed values are gone afterwards. |

From [`examples/addons/showcase/addon.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/addon.py):

```python
addon = Addon(
    "showcase",
    title="Plant care",
    description="Example addon: watering reminders for your house plants, using every capability once",
    version="1.0.0",
    icon="sprout",
    features=("Reminds you which plants need water", "Care tips for a plant"),
    setup=("Get a key at the plant service (any value works with the example's fake).",),
    examples=("Which plants need water today?", "Add a basil that needs water every 2 days"),
    disconnect_warning="Turning it off keeps your plants; turning it on again brings them back.",
    needs=(Need("env", "SHOWCASE_WORKER_URL", "Where Dana reaches the worker (default http://127.0.0.1:8092)",
                optional=True),
           Need("account", "a plant service account", "Its key unlocks the care tips", optional=True),
           Need("addon", "tasks", "Watering can also become a task", optional=True)),
    touches=Touches(hosts=("api.plants.example",), stores_credentials=True),
    credentials=(Field("api_key", "The plant service key", required=False, label="API key",
                       help="On the plant service: Account → API keys.", url="https://api.plants.example/keys",
                       placeholder="pk-123"),),
    settings=(Field("room", "Where most plants are", default="kitchen", label="Room",
                    help="Used in reminders.", placeholder="kitchen"),
              Field("remind_hour", "The hour reminders appear", default=9, label="Reminder hour",
                    help="Between 6 and 22."),
              Field("paused", "Pause plant care", default=False, label="Paused", help="True pauses its tools.")),
    # One value for the whole server, set by an admin on the Addons page (env SHOWCASE_API_URL overrides it).
    server_settings=(Field("service_url", "Another address for the plant service", type=ADDRESS, required=False,
                           env="SHOWCASE_API_URL", label="Plant service address",
                           help="Leave empty for the public service; the tests point it at a fake.",
                           placeholder="https://api.plants.example"),),
    prompt_parts=(PromptPart("tools", "your house plants"),
                  PromptPart("guides", "For house plants, use the showcase_ tools; add a plant before watering it.",
                             rank=90)),
    prompt_section=plants_section,
    llm_jobs={"showcase_poem": LlmJob("fast", "Plant poems")},
    web=(Page("plants", panel="plants.js", style="plants.css", nav=Nav("Plants", icon="sprout", order=85)),),
    worker=Worker(port=8092, url_env="SHOWCASE_WORKER_URL"),
    # What it may tell the user unasked; they choose when, or never, on "What Dana noticed" (docs/speak.md).
    says=(SayKind("wilting", "A plant has waited too long for water", level="moment"),),
    modules=("now", "watering", "screens"),         # more modules the loader imports (tools.py and hooks.py go without saying)
    on_connect=welcome,
    test=check_connection,
    options=setting_options,
    validate=check_values,
    blocked=paused,
)
```

## Manifest values

### Need

Something the addon needs from whoever runs it, shown before it is
turned on (the Addons page, `bin/dana addons table`, the README).

`kind` is one of `NEED_KINDS`: `env` (`what` is the env
variable, `GOOGLE_CLIENT_ID`), `account` (an account at a service),
`hardware` (a device, or a server you run: Home Assistant, WAHA),
`app` (the Dana Android app), `region` (where it works at all: a
country), `addon` (`what` is the other addon's name). Other kinds'
`what` is a phrase that reads inside a sentence ("a Google account").
`why` says in one line what it is for. `optional`: the addon works without it, with
less. A required `addon` need is loaded first and must be on for the
addon to work (`Addon.depends`).

| Field | Type | Default |
|---|---|---|
| `kind` | str | required |
| `what` | str | required |
| `why` | str | required |
| `optional` | bool | `False` |

### Touches

What the addon may touch beyond Dana's own data, shown before it is
turned on and before it is installed: the network `hosts` it contacts
(a domain, or words for an address the user gives: "your Home Assistant
server"), whether it `acts_outside` (sends messages or mail, changes
things at a service or on devices for the user), whether it
`stores_credentials` (passwords, tokens, sign-ins; encrypted), and the
other addons whose data it `reads`. A declaration, not a sandbox: every
addon runs with the server's full access (SECURITY.md). Installing or
updating an addon whose touches grew asks the admin again
(core/addons/install.py).

| Field | Type | Default |
|---|---|---|
| `hosts` | list of str | `()` |
| `acts_outside` | bool | `False` |
| `stores_credentials` | bool | `False` |
| `reads` | list of str | `()` |

### Field

One credential or setting of an addon.

`default` (settings only): the value a connection gets while the user has
not set one (True or False: the Addons page shows a switch). `required` (credentials only): connecting without it is
refused. `type`: one of `FIELD_TYPES` (what the value must look
like and who may set it).

What the Addons page shows beside the input, for someone setting it up:
`label` (its short name, "Access token"; default: the name in words),
`help` (where to find the value, one sentence of plain words: "In Home
Assistant: your profile → Security → Long-lived access tokens → Create
token"), `url` (an `https://` page where it is found or made, shown as
a link) and `placeholder` (an example value inside the empty input).
`description` stays what the value is for.

`env` (server settings only, `Addon(server_settings=)`): the
environment variable that overrides the value an admin stored.

| Field | Type | Default |
|---|---|---|
| `name` | str | required |
| `description` | str | `''` |
| `default` | any | `None` |
| `required` | bool | `True` |
| `type` | str | `'text'` |
| `label` | str | `''` |
| `help` | str | `''` |
| `url` | str | `''` |
| `placeholder` | str | `''` |
| `env` | str | `''` |

### PromptPart

A piece of the agent's instructions that applies only to a user who has
the addon (and every addon in `needs`) connected.

`slot` names the place in the instructions (core/agent.py lists the
slots and how each joins its parts: a phrase in a list, a sentence, a
paragraph); `rank` orders the parts of one slot (lower first; ties in
the fixed addon order).

| Field | Type | Default |
|---|---|---|
| `slot` | str | required |
| `text` | str | required |
| `rank` | int | `50` |
| `needs` | list of str | `()` |

### LlmJob

An LLM purpose of the addon: its default model profile (`fast` /
`balanced` / `deep`), how the Usage screen names it ("" = from the
purpose's name), and whether it is `background` work Dana does on its
own (the monthly budget pauses it; core/budget.py) rather than something a
person asked for, and how hard the model thinks (`effort`: `low` /
`medium` / `high`; "" = `low` for background work, else the
model's default; core/purposes.py).

| Field | Type | Default |
|---|---|---|
| `profile` | str | required |
| `label` | str | `''` |
| `background` | bool | `False` |
| `effort` | str | `''` |

### Page

A page of the addon in the web app: `id` names the screen (its
`#panel-<id>` element, `/<id>` and `#<id>` open it; unique across
addons, not a core screen's), `panel` (JavaScript) and `style` (CSS)
are paths inside the addon's `web/` folder, served at
`/addons/<name>/web/` and listed by `GET /api/addons`
(core/addons_api.py); `nav` puts a button in the navigation (None: the
page opens only from a link or another page). `watch`: tools of the
addon whose running steps this page shows live (the chat's step line
offers "Watch", opening this page with `{tool, args}`: the browser's
`browse`).

| Field | Type | Default |
|---|---|---|
| `id` | str | required |
| `panel` | str | required |
| `style` | str | `''` |
| `nav` | Nav or None | `None` |
| `watch` | list of str | `()` |

### Nav

The addon's entry in the web app's navigation: `order` places it
among the others, `primary` asks for a place in the default navigation
bar (Chat and up to three such pages; each user may choose their own:
docs/web-design.md, "Navigation"). `text`: a few words under it in the
Library, for a name that does not explain itself.

| Field | Type | Default |
|---|---|---|
| `label` | str | required |
| `icon` | str | `''` |
| `order` | int | `100` |
| `primary` | bool | `False` |
| `text` | str | `''` |

### Worker

A sidecar process next to Dana: the port it listens on and the env
variable that tells Dana its URL. `image`: the published image it runs
(`ghcr.io/<owner>/<name>`, the addon's repository building it from its
`worker/` folder; a tag of its own, else `bin/deploy` pins it to the
commit the addon was installed at, so an addon installed from a folder
names a tag); empty: nothing is published, the `worker/` folder (a
`Dockerfile`) is built where it runs (`bin/dana addons dev`, your own
compose file). `compose.yaml` runs it under a profile named after the
addon (docs/operations.md, "Workers").

| Field | Type | Default |
|---|---|---|
| `port` | int | required |
| `url_env` | str | required |
| `image` | str | `''` |

### EventType

An event an addon (`Addon(events=)`) or core (`core.events.CORE_EVENTS`)
emits, for the event catalog (`core.addons.registry.event_types`): its
`name`, what it means in one sentence (`about`), its data keys with a
description each (units, allowed values) in `fields`, and `history`:
`history(user, since)` gives this user's past events of this type since
`since` (aware), oldest first, with the same data as emitted (dry runs);
sync, one cheap query, scoped to the user. None: no history. `values`:
`values(user)` gives the known real values of some fields
(`{field: ["value", "value (what it is)", ...]}`, most relevant first; the
text before ` (` is the value), e.g. the user's entity ids: shown to the
model that writes watches, and a field listed there is a closed set (an
`eq` / `in` condition naming another value is refused); sync, cheap
(no network), scoped to the user. None: none known. `lookup`:
`lookup(user, id)` gives the data of this user's one event with that id
(the id field the event carries: a notification's, a call's, a
transaction's), as emitted, or None when it is not theirs or gone ("Watch
this" builds follow-up watches from it); sync, one query. None: events of
this type cannot be looked up. `measured`: every field is Dana's own
measurement (a time, a distance, in or out of the car) or the user's own
name for a place, so the user's own watch that fires on it is not a turn
that read others' words (docs/watches.md, "What Dana measured itself"). Core's and Dana's
own add-ons' only: an installed add-on that sets it is not loaded
(`core.addons.loader`). `follow`: for an event Dana goes to look
for herself, how a watch on it is set up (`Follow`).

| Field | Type | Default |
|---|---|---|
| `name` | str | required |
| `about` | str | required |
| `fields` | dict of str → str | required |
| `history` | function | `None` |
| `values` | function | `None` |
| `lookup` | function | `None` |
| `measured` | bool | `False` |
| `follow` | Follow or None | `None` |

### Follow

How a watch is set up on an event Dana finds out by going to look (a web page), not by being told:
every trigger on the event names what to look at.

`field`: the event's field that says what is looked at (the page's address). The add-on reads which values the
active watches name from `core.events.interest`. `days`: how long such a watch lasts unless the user said.
`check(trigger, words)`: puts the trigger right in place, or returns what is wrong with it, for the watch
builder; `words` is what the user asked (None for a spec edited by hand); raises `NeedsUser` when they
must say more. Pure. `start(user, trigger)`: async, asked when a watch on it starts (made, changed, turned on
again); may change the trigger; returns one plain sentence worth telling the user, or ""; raises `ValueError` in
plain words when it can not be followed. `looked(user, value)`: when Dana last looked at it (ISO 8601), or None;
sync, one query.

| Field | Type | Default |
|---|---|---|
| `field` | str | required |
| `days` | int | required |
| `check` | function | required |
| `start` | function | required |
| `looked` | function | required |

### SayKind

A kind of thing an addon says to the user unasked (`Addon(says=)`), through `core.speak.say` as
`<addon>.<name>` (docs/speak.md).

`label` names it on the page where the user chooses what Dana may say ("A refund or delivery is late").
`level` is where it starts: `now` (a message as it happens), `moment` (a message at the next good
moment: waking, getting home, the end of a drive, noon, evening) or `quiet` (no message: on the day's
line and in the next briefing). The user can change it, also to never. Every kind needs its
`@addon.still_true(name)`, asked right before something that waited is said.
`own_entry`: the addon's `@addon.day_past` already has an entry for the same thing on the day's line
(with its own button), so Dana adds none there.
`per_day`: the kind is counted by itself, not among the day's messages, up to this many a day until the user
chooses another number, and each is a message of its own (never "3 things", nor a line of the briefing): for what
is acted on from its notification. `counted` names that number for the user ("Prepared answers").
`needs`: it asks the user to do something, so its message comes under "Needs you", with a sound; else it is
good to know: shown without one, with the others (docs/shade.md; the user can change it).
`own_place`: the thing has a place of its own on the day (Dana's ideas), so its message is in neither of the two.

| Field | Type | Default |
|---|---|---|
| `name` | str | required |
| `label` | str | required |
| `level` | str | `'quiet'` |
| `own_entry` | bool | `False` |
| `per_day` | int | `0` |
| `counted` | str | `''` |
| `needs` | bool | `False` |
| `own_place` | bool | `False` |

## Functions on the manifest

Given as manifest fields (`test=check_connection`); the signature is the example's.

### `test=`

An async function of a stored connection making one cheap request: None when the connection works, else a short reason (never a secret). `POST /api/addons/{name}/test`.

From [`examples/addons/showcase/addon.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/addon.py):

```python
async def check_connection(conn: Connection) -> Optional[str]:
    """"Test connection": None when the plant service answers with the stored key, else a reason a person can act on."""
    from addons.showcase import service
    try:
        await service.tip(conn, "fern")
    except service.ServiceError as e:
        return str(e)
    return None
```

### `options=`

An async function of a stored connection returning values a client can offer for its settings, read from the user's own service. `GET /api/addons/{name}/options`.

From [`examples/addons/showcase/addon.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/addon.py):

```python
async def setting_options(conn: Connection) -> Dict[str, List[Dict[str, Any]]]:
    """Values the Addons page offers for the ``room`` setting."""
    return {"room": [{"value": r, "label": r.title()} for r in ("kitchen", "bedroom", "balcony")]}
```

### `validate=`

The addon's own rule over the values a change would store (`SettingsRule`; `shopping`: one list per Telegram group, the active list; `whatsapp`: one user per WAHA session).

From [`examples/addons/showcase/addon.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/addon.py):

```python
def check_values(user: User, given: Mapping[str, Any], credentials: Mapping[str, Any],
                 settings: Mapping[str, Any], by: Optional[User]) -> None:
    """Refuse a reminder hour outside the day."""
    hour = settings.get("remind_hour")
    if not isinstance(hour, int) or not 6 <= hour <= 22:
        raise InvalidValue("remind_hour", "Pick an hour between 6 and 22.")
```

### `on_connect=`

Called with the user right after the addon is connected for them (e.g. `tasks` gives them the default task lists); a failure is logged and does not undo the connection.

From [`examples/addons/showcase/addon.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/addon.py):

```python
def welcome(user: User) -> None:
    """Right after a user turns it on: their first plant, so the Now screen has something to show."""
    from addons.showcase import store
    if not store.plants(user):
        store.add_plant(user, "Basil", every_days=2)
```

### `prompt_section=`

The addon's section of the agent's system prompt for a user (`about`: their facts), asked on every turn through `prompt_sections` only while the user has the addon connected, and placed in the fixed addon order before the date/time line. It must be cheap (cached), never block and return "" for nothing.

From [`examples/addons/showcase/addon.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/addon.py):

```python
def plants_section(user: User) -> str:
    """The user's plants in the system prompt, every turn (cheap: one small query). A name a connected app wrote
    is framed as its words (``framed``): while one is here, every turn reads an app's words and asks before
    acting outside Dana, so a section like this one is better left to the user's own words where it can."""
    from core.addons import framed
    from addons.showcase import store
    names = [framed(p, "name", "a plant's name") for p in store.plants(user)]
    return f"The user's house plants: {', '.join(names)}." if names else ""
```

### `blocked=`

A function of the user's connection returning why its tools cannot run for it right now, or None (`whatsapp`: the account its WAHA reports is held by another user's connection). Asked by `execute` before each of the addon's tools; the reason becomes the tool's result (`"Error: <reason>"`), the tool function is not called.

From [`examples/addons/showcase/addon.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/addon.py):

```python
def paused(conn: Connection) -> Optional[str]:
    """Why its tools cannot run for this connection now: while the user paused it."""
    return "Plant care is paused in your settings." if conn.settings.get("paused") else None
```

### `on_change=`

Called with the user right after any connect, update or disconnect of the addon for them (`money`: delete the user's money data once it is disconnected); a failure is logged.

### `on_credentials_change=`

Called with the user right after `update` changed the stored credentials (another address or account: `whatsapp` learns its account again); a failure is logged and does not undo the change.

## Hooks

Declared with a decorator on the `addon` object, in any module the loader imports. Composer hooks (`now_cards`, `day_items`, `day_past`, `glance`, `review`, `search`, `selfcheck`, `context*`) are plain functions; jobs, services, handlers, channels, the action hooks and the live hooks are `async`; `briefing`, `news`, `provide`, `widget` and `screen` may be either. Keys (a card prefix, a section, a check, a widget) are unique across addons; a provider key may be declared by several, ranked.

### `@addon.tool(name=None, *, is_write=False, confirm=False, acts_outside=False, needs=(), available=None, untrusted_result=False, describe=None, shortcut=False, shortcut_prep=False, shortcut_describe=None, connector=None, wary=False, calm=False, realtime=None, stores=None, standing=False, lookup=None)`

Register a function as a tool of this addon. The function's first
parameter is `conn` (the user's connection), never in the schema.

Args:
    name: Tool name (defaults to the function name).
    is_write: The tool changes something (data, devices, other people's
        inboxes). Informational on its own: a write tool runs at once
        and registers an undo where it can (`core.undo`).
    confirm: The agent suspends and asks the user before running it
        (Approve / Deny). Only for tools that send something to another
        person or destroy something. Either a bool, or a callable that
        gets the call's arguments and returns whether this particular
        call needs asking (e.g. add_event only when it invites people).
        Implies `is_write`.
    acts_outside: The tool acts on the world outside Dana and cannot be
        undone (home devices, the TV, the cluster, running code), or it
        writes something that feeds every later prompt (what Dana
        remembers about the user). It runs at once normally, but asks
        first in a turn that carries text other people wrote (the
        phone screen the user shared, an `untrusted_result` tool's
        result, a context or message framed by
        `core.text.untrusted`): see
        `needs_confirmation`.
    needs: Other addons the tool also requires; it is offered and runs
        only for a user who has all of them connected.
    available: A function of the user, asked on top of the addons
        both when listing and when executing: the tool is offered and
        runs only while it returns True (`share_item`: more than one
        user on the server). It must be cheap (asked for every tool
        list) and never raise.
    untrusted_result: The tool's result carries text written by other
        people (an email, a chat message, a notification, a web page).
        The model reads the result framed by `core.text.untrusted`
        (unless the tool framed it itself), and once it ran the rest
        of that turn counts as carrying untrusted content: every
        `acts_outside` tool asks first (`core/agent.py`).
    describe: The Approve card's words for one call: ``f(user,
        args)`` returning a `Approval`
        (`core/approval_text.py` uses it before its own
        descriptions; when it raises, the default card is shown).
    shortcut: Calls of this tool may become learned phrases
        (core/shortcuts.py): a bool, or a function of the call's
        arguments saying whether this call may.
    shortcut_prep: A read-only lookup allowed before the shortcut's call
        in a turn that teaches a phrase.
    shortcut_describe: `f(user, args) -> str`: what a learned phrase
        for this call does, in words (default: the name and arguments).
    connector: Offer the tool to other assistants over Dana's connector
        (`Connector`: its name, title, words
        and the calls that always ask; server/docs/connector.md). What a
        call may do follows the flags above, decided as in a turn that
        carries others' text. Without it no connected app sees the tool.
    wary: The calls that matter enough to ask first in any turn that carries others' words, also when
        they were read in an earlier turn still in the conversation (core/trust.py): a bool, or a
        function of the call's arguments (`call_ha_service`: a lock, the alarm, a garage door, a
        script). Such a call also asks in a turn that reads others' words now, like `acts_outside`.

    calm: The calls of an `acts_outside` tool that still run at once in a turn that carries others' words
        (the shared screen, a web search's text): a bool, or a function of the call's arguments (a light,
        an ordinary service of the user's own devices, a show on their own TV). A `wary` call asks anyway.
    realtime: False keeps this tool out of realtime voice calls (chat only); True offers it there even
        when its add-on is chat only (`Addon(realtime=False)`); None (the default): as its add-on. A
        message's send is offered in voice in every add-on (Gmail's, Telegram's, WhatsApp's): the voice
        gate never runs it and hands the request to the chat, where the user approves it on the card
        (docs/agent-actions.md, "Realtime voice").
    stores: For a tool that changes something: which arguments are free text and where each is kept,
        `{"note": "plants.note"}` (`"table.column"`, several separated by commas; `""`: kept
        nowhere, a message sent or a name looked up; `"untrusted"`: kept outside Dana where every tool
        reading it back returns it as others' words), or `{}` when it keeps none. In a conversation that
        read others' or a connected app's words, a call that would keep text where no mark follows it
        (a column neither a `UserTable` nor the add-on marks) asks first, its card showing the text;
        a write tool that does not say asks then too (`bin/dana addons check` warns). Defaults to
        `Connector(stores=)`.
    standing: After the user approved the same call of their own watch three times in a row, Dana may
        offer to make it without asking from then on (core/standing.py, docs/watches.md "Without
        asking"). Only for a tool that asks (`acts_outside`) and is harmless: a bool, or a function of
        (user, the call's arguments) saying which calls. Never for what sends to people, pays, deletes,
        or unlocks, opens or disarms; a call that `confirm` asks about never can, whatever this says.
        The default (False), a rule that raises, and any tool made at run time (`add_tool`): never.
    lookup: Dana may call the tool on her own while she finds out what an answer needs (core/find_out.py).
        None (the default): when it only reads by its other flags. False: it reads, but starts work, costs a
        model call, or has nothing an answer could need. True is refused on a tool that changes or acts.

Re-registering a name in the same addon replaces that tool in place
(tests swap a tool for a fake this way); a name owned by another addon
is refused.

From [`examples/addons/showcase/tools.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/tools.py):

```python
# connector=: other assistants may call it too, over Dana's connector (a change: it runs and keeps its undo).
# stores=: the free text it keeps and where; the UserTable then marks which connected app wrote it.
@addon.tool(is_write=True, connector=Connector("showcase_add_plant", "Add a house plant", gives="adding house plants",
                                               stores={"name": "showcase_plants.name"}))
def showcase_add_plant(conn: Connection, name: str, every_days: int = 3) -> str:
    """Add a house plant to look after.

    Args:
        name: What the plant is called ("Basil", "the big fern").
        every_days: How many days it goes between waterings.
    """
    plant_id = store.add_plant(conn.user, name.strip(), every_days)
    undo.record(f"Add {name}", lambda: store.remove(conn.user, plant_id), source="showcase")
    return f"Added {name} (#{plant_id}), watered every {every_days} days."
```

From [`examples/addons/showcase/tools.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/tools.py):

```python
def describe_forget(user: User, args: Dict[str, Any]) -> Approval:
    """The Approve card's words for one showcase_forget call."""
    p = store.plant(user, int(args.get("plant_id") or 0))
    return Approval(title=f"Forget {quoted(p['name']) if p else 'a plant'}", heading="Forget a plant", emoji="🪴",
                    question="Forget it and its watering history?", yes="Forget", no="Keep it")


@addon.tool(confirm=True, describe=describe_forget, stores={})
def showcase_forget(conn: Connection, plant_id: int) -> str:
    """Forget a plant for good (asks the user first).

    Args:
        plant_id: The plant's id, from showcase_plants.
    """
    return "Forgotten." if store.remove(conn.user, plant_id) else "Error: no such plant."
```

From [`examples/addons/showcase/tools.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/tools.py):

```python
@addon.tool(lookup=False)  # it reads, but costs a model call: not one to look an answer up with
async def showcase_poem(conn: Connection, plant_id: int) -> str:
    """A two-line poem about one of the user's plants.

    Args:
        plant_id: The plant's id, from showcase_plants.
    """
    p = store.plant(conn.user, plant_id)
    if p is None:
        return "Error: no such plant."
    return await llm.complete([{"role": "user", "content": f"Two short lines about a house plant called {p['name']}."}],
                              purpose="showcase_poem")
```

### `@addon.job(*, every=None, daily=None, at_start=False, delay=0.0, timeout=600.0, name=None)`

`async def f(user)` run for every user who has this addon, each as
that user (`users.acting_as`), one failing user never stopping the
next (core/addons/scheduler.py). Exactly one of `every` (an interval:
`minutes(5)`; a restart waits out what is left of it), `daily`
("HH:MM", local time; once a day, also on the day the server starts after
that time, never twice on one day across restarts) or `at_start` (once,
when the server starts). `delay`: seconds after the start before its
first pass. `timeout`: seconds one user's run may take before it is
cancelled. Each pass writes a heartbeat (`last_run`).

From [`examples/addons/showcase/hooks.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/hooks.py):

```python
@addon.job(daily="09:00")
async def remind(user: User) -> int:
    """Each morning: tell the user which plants need water (an event other addons may react to)."""
    due = store.due(user, clock.now())
    if due:
        events.emit("showcase.plants.thirsty", user, names=[p["name"] for p in due])
        await notify.send(user, notify.Message(text=f"Water today: {', '.join(p['name'] for p in due)}",
                                               kind="showcase", data={"count": len(due)}))
    return len(due)
```

### `@addon.service`

`async def f(app)`: a long-running task started once with the
server (watchers, websockets), restarted with backoff when it ends or raises.

From [`examples/addons/showcase/hooks.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/hooks.py):

```python
TICKS = {"count": 0}


@addon.service
async def tick(app: Any) -> None:
    """Once per server, for as long as it runs (restarted with backoff if it ends): counts hours."""
    while True:
        TICKS["count"] += 1
        await asyncio.sleep(hours(1).total_seconds())
```

### `@addon.on(event)`

`async def f(user, data)` called in the background, as `user`,
whenever any addon or core emits `event` for a user who has this addon
(core/events.py). A failure is logged.

From [`examples/addons/showcase/hooks.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/hooks.py):

```python
@addon.on("tasks.task.created")
async def task_created(user: User, data: Dict[str, Any]) -> None:
    """A task titled "Water <name>" adds that plant, when the user does not have it yet."""
    title = str(data.get("title") or "")
    name = title[len("Water "):].strip() if title.startswith("Water ") else ""
    if name and all(p["name"].lower() != name.lower() for p in store.plants(user)):
        store.add_plant(user, name, every_days=3)
```

### `@addon.channel(name, *, reaches=None)`

`async def f(user, message) -> bool`: a delivery channel of
`send` for users who have this addon; True when it
delivered the message (core/notify.py). `reaches`: ``def r(user) ->
bool`` (plain, quick) saying whether it can reach the user right now
(a phone registered); without it, whenever the addon is theirs.
`notify.has_channel` and the web push routing read it.

From [`examples/addons/showcase/hooks.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/hooks.py):

```python
@addon.channel("showcase")
async def keep_message(user: User, message: notify.Message) -> bool:
    """A delivery channel of notify.send: keeps every message for the Plants page; True: delivered."""
    if not message.text:
        return False
    store.keep(user, message.text)
    return True
```

### `@addon.now_cards(*, order=50)`

`def f(user, ctx: NowContext) -> list[Card]`: cards on the Now screen.
Usable as `@addon.now_cards` or `@addon.now_cards(order=20)`.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.now_cards(order=60)
def thirsty_cards(user: User, ctx: NowContext) -> List[Card]:
    """A card for each plant that needs water now."""
    return [Card(id=f"plant:{p['id']}", kind="plant", source="Plants", title=f"Water {p['name']}",
                 why=f"Every {p['every_days']} days", primary=cards.action("water", "Watered"), schedulable=False)
            for p in store.due(user, ctx.now)]
```

### `@addon.now_action(prefix)`

`async def f(user, ref, action, args, now) -> dict`: acting on this
addon's Now cards whose id is `<prefix>:<ref>` (`POST /api/now/act`);
raise `core.cards.ActError` to refuse, return `core.cards.result(...)`.
The user must have this addon (403 `not_connected` otherwise).

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.now_action("plant")
async def act(user: User, ref: str, action: str, args: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    """``water`` on a card "plant:<id>": that plant is watered now."""
    if action != "water":
        raise cards.ActError(f"'{action}' isn't an action for a plant")
    if not ref.isdigit() or not store.water(user, int(ref), now):
        raise cards.ActError("No such plant.", 404)
    return cards.result("Watered")
```

### `@addon.day_items`

`def f(user, ctx: NowContext) -> list[DayItem]`: items in the Now day strip.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.day_items
def watering_time(user: User, ctx: NowContext) -> List[DayItem]:
    """Today's watering, at the user's reminder hour, when a plant needs it."""
    due = store.due(user, ctx.now)
    if not due:
        return []
    hour = int(store_settings(user).get("remind_hour") or 9)
    return [DayItem(title=f"Water {len(due)} plant{'s' if len(due) > 1 else ''}", kind="plant",
                    at=ctx.now.replace(hour=hour, minute=0, second=0, microsecond=0))]
```

### `@addon.day_past`

`def f(user, ctx: NowContext) -> list[DayItem]`: what happened since `ctx.since` (when the
user's day began), for the "Earlier" part of the day line (docs/day.md): each with its `at` and in
`fields` `by` (`dana` when Dana did it) and, when it can be taken back, `act`
(`{id, action, label}`, done by `@addon.now_action`); `answers`: several of those;
`open`: the path inside Dana it opens.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.day_past
def watered_today(user: User, ctx: NowContext) -> List[DayItem]:
    """The plants the user watered since their day began, for "Earlier" on the day line."""
    out = []
    for p in store.plants(user):
        at = datetime.datetime.fromisoformat(p["last_watered"]) if p["last_watered"] else None
        if at is not None and ctx.since is not None and at >= ctx.since:
            out.append(DayItem(title=f"Watered {p['name']}", kind="plant", at=at, fields={"by": "you"}))
    return out
```

### `@addon.glance`

`def f(user, ctx: NowContext) -> list[Glance]`: short lines to keep at hand on the watch face,
soonest first, the next train and the ones after it (docs/day.md, "Glances"). Only read what is already
known: a job fetches.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.glance
def next_watering(user: User, ctx: NowContext) -> List[Glance]:
    """The coming waterings, one line on the watch face."""
    hour = int(store_settings(user).get("remind_hour") or 9)
    first = ctx.now.replace(hour=hour, minute=0, second=0, microsecond=0)
    days = (first + datetime.timedelta(days=n) for n in range(3))
    return [Glance(title=f"{at:%H:%M}", text="water the plants", at=at, icon="sprout") for at in days
            if at > ctx.now and store.plants(user)]
```

### `@addon.news(*, rank=50)`

`def f(user, ctx: NewsContext) -> News | None` (or async): what is new in this addon and what is open in it,
read when Dana goes over everything a few times a day (docs/looks.md). `rank`: lower is read first.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.news
def plants_news(user: User, ctx: NewsContext) -> News:
    """The thirsty plants, for when Dana goes over everything: open until watered, new when it began since her last look."""
    lines = {p["id"]: f"{p['name']} needs water: every {p['every_days']} days, last {p['last_watered'] or 'never'} [plant_id {p['id']}]"
             for p in store.due(user, ctx.now)}
    before = {p["id"] for p in store.due(user, ctx.since)}
    return News(new=[line for id_, line in lines.items() if id_ not in before], open=list(lines.values()))
```

### `@addon.still_true(name)`

`async def f(user, key, data) -> bool`: whether the thing of its kind `name`
(`Addon(says=)`) said with `key` and `data` still holds, asked right before something that
waited is told to the user (docs/speak.md). False: never said. A failure, or no answer within
some seconds: no message, only shown quietly.

From [`examples/addons/showcase/hooks.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/hooks.py):

```python
@addon.job(daily="10:00")
async def wilting(user: User) -> None:
    """Tell the user about a plant that waited a day too long: Dana picks the moment, and says each one once."""
    now = clock.now()
    for p in store.due(user, now - datetime.timedelta(days=1)):
        if p["last_watered"]:
            await speak.say(user, speak.Say(
                "showcase.wilting", key=f"{p['id']}:{p['last_watered']}", title=f"{p['name']} is waiting for water",
                text=f"Every {p['every_days']} days, a day late", why="You have not marked it watered",
                link="/plants", data={"id": p["id"]}))


@addon.still_true("wilting")
async def still_wilting(user: User, key: str, data: Dict[str, Any]) -> bool:
    """Asked right before something that waited is said: not once it was watered."""
    return any(p["id"] == data["id"] for p in store.due(user, clock.now()))
```

### `@addon.briefing(key, *, counts=(), default=..., rank=50)`

`def f(user, ctx: BriefingContext) -> Section | None` (or async): this addon's
section of the morning briefing, stored under `key` in the briefing's
data (unique across addons). `counts`: the keys of `Section.counts`
it may give the briefing's push (unique across addons; others are dropped).
`default`: stored under `key` when the addon is not active for a user
or returns None. `rank`: orders plain-briefing points (lower first).

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.briefing("plants", counts=("thirsty_plants",), default=None)
def briefing_section(user: User, ctx: BriefingContext) -> Optional[Section]:
    """The morning briefing's plants: which need water (a count for the phone's push)."""
    due = [p["name"] for p in store.due(user, ctx.now)]
    if not due:
        return None
    return Section(data={"thirsty": due}, points=[f"Water {', '.join(due)}"], counts={"thirsty_plants": len(due)})
```

### `@addon.review(key, *, title='', max_items=8)`

`def f(user, ctx: BriefingContext) -> Section | None`: this addon's
section of the weekly review (`key` unique across addons): its
`items` are the decisions, acted on by its `@addon.review_action`
(every item can also be snoozed, which core keeps), its `data` joins
the review's facts. `title`: the section's heading (default: the key);
`max_items`: at most this many of its items in one review, in the
order given (the rest are counted as `more`).

Example: under `@addon.review_action`.

### `@addon.review_action(item_type, actions, *, primary=True, ask=())`

`async def f(user, item, action, decision, today) -> str`: applying
a weekly-review item of `item_type` (`actions`: what the model may
propose for it; `keep` is always allowed). `primary=False` marks a
type that enriches a review without making a user eligible on its own.
`ask`: the actions never ticked for the user, each listed for their
yes or no (`delete` always is).
Returns the result's words.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.review("plants")
def review_section(user: User, ctx: BriefingContext) -> Optional[Section]:
    """The weekly review: plants not watered for two weeks, to keep or forget."""
    cutoff = ctx.now - datetime.timedelta(days=14)
    stale = [p for p in store.plants(user)
             if p["last_watered"] and datetime.datetime.fromisoformat(p["last_watered"]) < cutoff]
    if not stale:
        return None
    return Section(data={"stale_plants": len(stale)},
                   items=[{"ref": str(p["id"]), "type": "plant", "title": p["name"],
                           "why": "Not watered for two weeks", "facts": {"every_days": p["every_days"]}}
                          for p in stale])


@addon.review_action("plant", ("forget",))
async def apply_review(user: User, item: Dict[str, Any], action: str, decision: Dict[str, Any],
                       today: datetime.date) -> str:
    """Apply the review's decision on a plant item: ``forget`` it (``keep`` changes nothing)."""
    if action == "forget" and str(item.get("ref", "")).isdigit() and store.remove(user, int(item["ref"])):
        return f"Forgot {item.get('title')}"
    return "Kept"
```

### `@addon.search`

`def f(user, query, limit) -> list[Hit]`: at most `limit` results in
the global search (`core.addons.helpers.match_score` / `like_pattern` help match).

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.search
def search_plants(user: User, query: str, limit: int) -> List[Hit]:
    """The user's plants whose name matches the global search."""
    hits = [Hit(kind="plant", id=str(p["id"]), title=p["name"], subtitle=f"Every {p['every_days']} days",
                score=match_score(p["name"], query)) for p in store.plants(user)]
    return sorted((h for h in hits if h.score > 1), key=lambda h: -h.score)[:limit]  # 0.5: no match at all
```

### `@addon.selfcheck(key, label, *, server=False, after='')`

`def f(user, now) -> Check`: a line of the self-checks
(`/api/checks`) for users who have this addon; `server=True`: a check
of the server itself, shown to users who may see everyone instead.
`after`: the check it is listed after (default: at the end).

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
def overdue(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    """The plants that waited twice their interval for water."""
    return [p for p in store.plants(user) if p["last_watered"]
            and now - datetime.datetime.fromisoformat(p["last_watered"]) > datetime.timedelta(days=2 * p["every_days"])]


@addon.selfcheck("showcase_overdue", "Plants watered")
def overdue_check(user: User, now: datetime.datetime) -> Check:
    """Fails when a plant has waited twice its interval for water (a Now card says which, with a fix)."""
    late = [p["name"] for p in overdue(user, now)]
    if late:
        return Check(ok=False, detail=f"{len(late)} overdue", title="Plants are overdue",
                     why=f"{', '.join(late)} waited twice their interval",
                     fix=Fix.run("water_all", "Mark all watered"))
    return Check(ok=True, detail="All watered in time")
```

### `@addon.fix(key)`

`async def f(user, action) -> str`: carries out the server action
a failing check `key` of this addon offers (its `Check.fix` is
`Fix.run(action, label)`) for `user`, who pressed its button;
returns the result's words. Raise `ValueError` to refuse (the client
shows the message). Only called while that check fails for that user
and offers `action`.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.fix("showcase_overdue")
async def water_overdue(user: User, action: str) -> str:
    """The check's "Mark all watered" button: runs on the server for the user who pressed it."""
    late = overdue(user, clock.now())
    for p in late:
        store.water(user, p["id"], clock.now())
    return f"{len(late)} plant{'s' if len(late) != 1 else ''} marked watered"
```

### `@addon.context(kind)`

`def f(user, ref_id, req: ContextRequest) -> str | None`: the agent's
context for a chat opened from this addon's item of `kind`.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.context("plant")
def plant_context(user: User, ref_id: str, req: ContextRequest) -> Optional[str]:
    """What the agent knows in a chat opened from a plant."""
    p = store.plant(user, int(ref_id)) if ref_id.isdigit() else None
    return f"This chat is about the plant {p['name']}, watered every {p['every_days']} days." if p else None


@addon.context_card("plant")
def plant_card(user: User, ref_id: str) -> Dict[str, Any]:
    """The card shown with that chat; LookupError when the plant is not the user's."""
    p = store.plant(user, int(ref_id)) if ref_id.isdigit() else None
    if p is None:
        raise LookupError(ref_id)
    return {"title": p["name"], "subtitle": f"Every {p['every_days']} days"}


@addon.context_block("plant")
def plant_block(user: User, ref_id: str) -> str:
    """A plant in a few words, for another addon's context."""
    p = store.plant(user, int(ref_id)) if ref_id.isdigit() else None
    return f"Plant: {p['name']}" if p else ""
```

### `@addon.context_card(kind)`

`def f(user, ref_id) -> dict`: the card attached to a chat opened
from this addon's item of `kind`; raise LookupError when it is not theirs.

Example: under `@addon.context`.

### `@addon.context_block(kind)`

`def f(user, ref_id) -> str`: a plain description of this addon's
item of `kind` for another addon's context prompt (e.g. a task's source call).

Example: under `@addon.context`.

### `@addon.sessions(prefix)`

Own every session whose id starts with `prefix` (`"job-"`: lower-case letters,
digits and `_`, ending with `-`; unique across addons), for users who have this addon
active. Decorates a `SessionOwner` subclass (instantiated once)
or instance (`from core.addons import SessionOwner`; docs/jobs.md, "Core pieces"):

- `why(user, session_id) -> action_log.Why | None`: what every run there is for in
  "What Dana did" (its writes, approvals and resumed calls);
- `push(user, run, data) -> dict | None`: the run's follow-up push (`dana_reply`; set
  `open` / `title`; None sends nothing). Runs there always follow up;
- `async finished(user, run)`: after every run there ends, whoever started it;
- `before_message(user, session_id, text)`: before a user's own message starts a run there;
- `protected` (`DELETE /api/sessions/<id>` refuses), `tools` (this addon's tools from
  the first turn), `now` (False: core's approval card leaves the sessions out).

### `@addon.provide(key, *, rank=50, source='', label='')`

Register a named capability `key` (sync or async) that core composers
look up through `providers` without importing the addon.

Several addons may provide the same key: they come ranked, lower
`rank` first (ties in the fixed addon order), and a caller takes the
first that answers (`answer`). `source` /
`label`: who answers, when the key is a signal's (core/signals.py:
`"phone"` / `"Dana's phone app"`); default the addon's name and title.

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.provide("showcase.thirsty_count")
def thirsty_count(user: User) -> int:
    """How many of the user's plants need water now; others call it through registry.provider."""
    return len(store.due(user, clock.now()))
```

### `@addon.widget(key, *, title, script, sizes=('small', 'medium', 'large'), settings=(), description='', icon='', refresh=60, choices=None, multiple=())`

`def f(user, ctx: WidgetContext) -> dict` (or async): the data of this
addon's dashboard widget `key` (unique across addons) for `user`, as
JSON. Offered on the dashboards of users who have the addon; on one of a
user who does not, it answers `not_connected`. `script`: the file of
the addon's `web/` folder that draws it, registering with
`Dana.widget(key, …)` (static/dana.js). `sizes`: the sizes it can be
drawn at, of `small` / `medium` / `large` / `wide` (the first is
its default). `settings`: what each placed widget lets the user choose
(`Field`; values are text, the default used while one is
empty). `refresh`: seconds between its data refreshes on a dashboard
(0: only when the page loads or its script asks). `choices`: for a
setting, `f(user)` (or async) listing the values to pick from,
`[{"value", "label"}]` (the user's cameras, their lights…): the editor
and Dana offer those instead of a text box. `multiple`: the settings
that take several of their choices (stored separated by commas).

From [`examples/addons/showcase/now.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/now.py):

```python
@addon.widget("plants_thirsty", title="Thirsty plants", script="widget.js", icon="sprout", refresh=300,
              sizes=("small", "medium"),
              settings=(Field("heading", "The words above the list", default="Needs water", required=False,
                              label="Heading", placeholder="Needs water"),),
              description="The plants that need water now")
def thirsty_widget(user: User, ctx: WidgetContext) -> Dict[str, Any]:
    """The widget's data for one dashboard: its heading (a setting) and the thirsty plants (fewer when small)."""
    names = [p["name"] for p in store.due(user, ctx.now)]
    return {"heading": ctx.settings["heading"], "plants": names[:3] if ctx.size == "small" else names}
```

From [`examples/addons/showcase/web/widget.js`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/web/widget.js):

```js
(() => {
  "use strict";
  Dana.widget("plants_thirsty", {
    mount(el, w, api) {
      const { heading, plants } = w.data;
      el.innerHTML = `<div class="dw-sub">${api.esc(heading)}</div>` + (plants.length
        ? `<ul class="dw-list">${plants.map((n) => `<li class="dw-item">${api.esc(n)}</li>`).join("")}</ul>`
        : `<div class="dw-empty">All watered</div>`);
    },
  });
})();
```

### `@addon.live_refresh(*, every=60)`

`async def f(user, current: live.Current) -> live.HookResult`: keeps
this addon's running live activities current (`from core import live`,
server/docs/live.md). Dana calls it for each of them, as their user and
only while the addon is active for them, when it is due: at the
activity's `refresh_at` when it set one later than the last call, else
`every` seconds (at least 5) after the last call or the start. An
`Activity` updates it (one that changes nothing on the wire is
dropped), `live.END` ends it, None leaves it as it is. A failure (or
a call over 30 s) is logged and never ends it; each call runs on its
own, never two at once for one activity, so a slow one holds up no
other. One per addon.

From [`examples/addons/showcase/watering.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/watering.py):

```python
@addon.tool(is_write=True, stores={})
async def showcase_water_now(conn: Connection, plant_id: int, minutes: int = 2) -> str:
    """Start watering a plant now: a timer on the user's phone until it is done.

    Args:
        plant_id: The plant's id, from showcase_plants.
        minutes: How long the watering takes.
    """
    p = store.plant(conn.user, plant_id)
    if p is None:
        return "Error: no such plant."
    done = clock.now() + datetime.timedelta(minutes=max(1, min(minutes, 30)))
    await live.start(conn.user, addon, f"water:{plant_id}", live.Activity(
        title=f"Watering {p['name']}", icon="droplets", tone="good", countdown=live.Countdown(done, "Done in"),
        actions=(live.Action("watered", "Watered"), live.Action("stop", "Stop", kind="stop")),
        open="/plants", refresh_at=done, ends_at=done + datetime.timedelta(minutes=10)))
    return f"Watering {p['name']} until {done:%H:%M}."


def _plant_id(current: live.Current) -> int:
    return int(current.key.split(":", 1)[1])


@addon.live_refresh(every=60)
async def watering_done(user: User, current: live.Current) -> live.HookResult:
    """Due at the activity's refresh_at (the end of the countdown): the plant counts as watered, it ends."""
    countdown = current.activity.countdown
    if countdown is not None and clock.now() >= countdown.to:
        store.water(user, _plant_id(current), clock.now())
        return live.END
    return None                                  # unchanged


@addon.live_action
async def watering_action(user: User, current: live.Current, action: str, choice: str) -> live.HookResult:
    """"Watered" ends it early (watered now); after "stop" (Dana already ended it) nothing is left to clean up."""
    if action == "watered":
        store.water(user, _plant_id(current), clock.now())
        return live.END
    return None
```

### `@addon.live_action`

`async def f(user, current: live.Current, action, choice) -> live.HookResult`:
a person acted on one of this addon's live activities (the
`/api/live/{id}` routes: act, select, stop). `live.HookResult` is a
`live.Activity` (update it), `live.END` (end it) or None (leave it).
`action` is a `server` `Action`'s id (`choice`:
the choice it was pressed on), `"select"` once Dana stored a new
selection (`choice`: its key), or `"stop"` once Dana ended the
activity (clean up your own rows; the return value is ignored). A
failure is logged. One per addon; only for users who have the addon active.

Example: under `@addon.live_refresh`.

### `@addon.screen(id, *, title, icon='', description='', order=100, nav=True, web=None, refresh=0)`

`def f(user, ctx: screens.ScreenContext) -> screens.Screen` (or async):
a screen of this addon that Dana's phone app and web app draw
(`from core import screens`; server/docs/screens.md): header, sections
of rows, a small form, buttons calling its `@addon.screen_action` or
its own tools. `id`: unique within the addon. `nav`: listed in the
Library of both (False: opened only from another of its screens,
`screens.Open`), with `title`, `icon` (one of `core.live.ICONS`),
`description` (one line) and `order`. `web=False`: the web's
Library leaves it out, because a page of the addon (`web=(Page(…),)`)
already shows the same thing there; its links still open it. Not said:
left out when a page of the addon has the same name in the navigation.
`refresh`: seconds between reloads while it is on screen (0: when
opened and after an action). Only for users who have the addon active.

From [`examples/addons/showcase/screens.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/screens.py):

```python
@addon.screen("plants", title="Plants", icon="sprout", description="What needs water, every plant, add one",
              order=85, web=False)
def plants_screen(user: User, ctx: ScreenContext) -> Screen:
    """The user's plants: those that need water (a tool button each), all of them, and a form to add one."""
    plants, due = store.plants(user), store.due(user, ctx.now)
    thirsty = [Row(p["name"], f"Every {p['every_days']} days · {_last(p, ctx.now)}", icon="droplets",
                   action=Action("Watered", tool="showcase_water", args={"plant_id": p["id"]}),
                   open=Open("plant", {"id": p["id"]}))
               for p in due]
    every = [Row(p["name"], _last(p, ctx.now).capitalize(), icon="sprout", value=f"Every {p['every_days']} d",
                 open=Open("plant", {"id": p["id"]}))
             for p in plants]
    return Screen(
        "Plants",
        f"{len(plants)} plant{'s' if len(plants) != 1 else ''} · {len(due)} need water",
        sections=[
            Section("Need water", rows=thirsty, empty="Every plant has water."),
            Section("All plants", rows=every, empty="No plants yet: add one below."),
            Section("Add a plant", inputs=[
                Input("name", "Name", placeholder="Basil", required=True),
                Input("every_days", "Water every (days)", type="number", value=3),
            ], submit=Action("Add", action="add")),
        ],
        primary=Action("Water all", action="water_all") if due else None,
    )


@addon.screen_action("add")
async def add(user: User, args: Dict[str, Any]) -> Done:
    """The form's values: a new plant (values come from the client: checked here)."""
    name = str(args.get("name") or "").strip()
    try:
        every = int(args.get("every_days") or 3)
    except (TypeError, ValueError):
        raise screens.Refused("Water every: give a number of days.")
    if not name or not 1 <= every <= 60:
        raise screens.Refused("Give the plant a name, watered every 1 to 60 days.")
    plant_id = store.add_plant(user, name[:60], every)
    return Done(f"Added {name}", undo.record(f"Add {name}", lambda: store.remove(user, plant_id), source="showcase"))
```

### `@addon.screen_action(name)`

`async def f(user, args) -> screens.Done | str | None`: a button of
this addon's screens (`screens.Action(label, action=name, args=...)`)
was pressed, as `user` (`args`: the action's, plus a form's values;
they come from the client, so check them). Return `screens.Done`
(message, `undo` id, a screen to `open`), a message or None; raise
`screens.Refused(message, status)` (or `ValueError`) to refuse. The
screen is drawn again after it. Only for users who have the addon active.

Example: under `@addon.screen`.

### `@addon.webhook(path, *, verify)`

`async def f(call: WebhookCall) -> dict | None`: an inbound
webhook at `/webhook/<addon>/<path>` (core/addons/webhooks.py),
reachable without a Dana token. `verify`: how the sender proves
itself, one check or several that must all pass (`hmac_signature`,
`shared_secret`, `url_token`); a per-connection `url_token`
webhook answers at `/webhook/<addon>/<path>/<token>` and runs as
that connection's user. `path`: lower-case words joined by `/`,
`-` or `_`. A secret comes from `server_setting(name)` (declared
in `server_settings=`) or `credential(name)` (the connection's,
with `url_token` only). It returns a JSON-able dict (200), an aiohttp
response, or None (`{"status": "accepted"}`); a failed check is 403.

From [`examples/addons/showcase/hooks.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/hooks.py):

```python
@addon.webhook("watered", verify=url_token())
async def pot_watered(call: WebhookCall) -> Dict[str, Any]:
    """A smart pot posts ``{"plant": "<name>"}`` to its user's own URL (``/webhook/showcase/watered/<token>``,
    on the Addons page) when it was watered: that plant of theirs counts as watered now."""
    try:
        name = str((call.json() or {}).get("plant") or "").strip().lower()
    except (ValueError, AttributeError):
        return {"status": "not JSON"}
    plant = next((p for p in store.plants(call.user) if p["name"].lower() == name), None)
    if plant is None:
        return {"status": "no such plant"}
    store.water(call.user, plant["id"], clock.now())
    return {"status": "watered", "plant": plant["name"]}
```

### `@addon.telegram_button`

`async def f(user, key, press: core.notify.ButtonPress)`: one of
this addon's Telegram buttons (`core.notify.Button(label, addon, key)`,
sent with `notify.telegram_send`) was pressed by `user`, who has the
addon active; it runs as them. Check that `key` is theirs before
acting, and answer the press (`press.answer`). One per addon.

## What hooks get and return

From `core.addons` (`core/addons/hooks.py`); `to_json()` gives the payload clients read.

### Card

A card in the Now queue (docs/now.md). `id` is `<kind prefix>:<id>`;
the prefix routes `POST /api/now/act` to the addon's `@addon.now_action`.
`primary` / `secondary` are actions (`core.cards.action`). Set `why=None`
to omit the key from the payload; `extra` adds top-level keys.

| Field | Type | Default |
|---|---|---|
| `id` | str | required |
| `kind` | str | required |
| `source` | str | required |
| `title` | str | required |
| `why` | str or None | `''` |
| `primary` | dict of str → any or None | `None` |
| `secondary` | list of dict of str → any | `[]` |
| `schedulable` | bool | `True` |
| `ref` | dict of str → any or None | `None` |
| `blocks` | list of dict of str → any | `[]` |
| `extra` | dict of str → any | `{}` |
| `can_wait` | bool | `False` |
| `asks_until` | datetime or None | `None` |
| `about` | str | `''` |
| `asks` | list of dict of str → any | `[]` |

### DayItem

An item of the user's day (docs/day.md): at a time (`at`), or at a moment (`slot`): `home` (getting
home), `wake`, `today` (no time), `place:<arrive|leave>:<zone>`, `car:<enter|leave>`,
`train:<enter|leave>`, or `way_home`
(leaving where they are for home; shown only while they are out). `fields` are extra keys of its payload:
`{"task_id": ...}` (what it opens), `note` (a short line under it), `until` (aware or ISO: when
it ends, so it is drawn as long as it takes, and still while it is under way), `open` (the Dana
path its page opens: `/israel_rail`), `about` (true: they may not be in it), and for what already happened
(`@addon.day_past`) `by` (`dana` or `you`) and `act` (one Now action that takes it back:
`{id, action, label}`).

| Field | Type | Default |
|---|---|---|
| `title` | str | required |
| `kind` | str | required |
| `at` | datetime or None | `None` |
| `slot` | str | `''` |
| `fields` | dict of str → any | `{}` |

### Glance

One short line kept at hand where there is room for a single one, like the watch face (docs/day.md,
"Glances"): `title` ("17:42") and `text` ("home"), with more in `note` ("platform 3 · 4 min late").
`at` (aware) is its moment: it is shown until then. Give the next several (trains), so a watch that cannot
ask goes on to the following one by itself.

| Field | Type | Default |
|---|---|---|
| `title` | str | required |
| `at` | datetime | required |
| `text` | str | `''` |
| `note` | str | `''` |
| `icon` | str | `''` |

### NowContext

What a Now hook gets besides the user: the moment, the cards the user
hid (`now_hidden`: item id → row) and today's calendar events (None:
not read).

| Field | Type | Default |
|---|---|---|
| `now` | datetime | required |
| `hidden` | dict of str → any | required |
| `events` | list of dict of str → any or None | `None` |
| `since` | datetime or None | `None` |

### BriefingContext

What `@addon.briefing` and `@addon.review` get besides the user: the moment the section speaks for
and the briefing's `edition`: `morning` (`now` is the moment it is made), or `evening` (made the
evening before: `now` is the next morning, so "today" is tomorrow).

| Field | Type | Default |
|---|---|---|
| `now` | datetime | required |
| `edition` | str | `'morning'` |

### News

An addon's part of what Dana reads when she goes over everything (docs/looks.md): `new`, what happened since
`ctx.since`, and `open`, what is there and still open whatever its age. One line each, newest or soonest first,
with the exact names, times and amounts and, in brackets, the id the addon's own tools take
(`[chat 97250…@c.us]`), so that it can be opened. With nothing `new` in any addon no model runs.

| Field | Type | Default |
|---|---|---|
| `new` | list of str | `[]` |
| `open` | list of str | `[]` |

### NewsContext

What `@addon.news` gets besides the user: `since`, when Dana last went over everything (aware), `now`, and
`week`: this is the weekly look, which reads further back and ahead.

| Field | Type | Default |
|---|---|---|
| `now` | datetime | required |
| `since` | datetime | required |
| `week` | bool | `False` |

### Section

An addon's part of a briefing (`@addon.briefing`) or weekly review
(`@addon.review`), stored under the key its decorator declares.

`data`: what goes in the stored briefing / review data (and the model's
prompt). Briefing: `points` are the plain lines used when the model is
not, `headline` is added to the plain headline, `counts` go to the
phone push (only the keys the decorator declares). Weekly review:
`items` are things to decide (each with `ref`, `type`, `title`,
`why`, `facts`), acted on by the addon's `@addon.review_action(type)`;
`points` are plain lines added after the model's summary, word for word.

`first` / `last`: briefing lines said word for word before / after the
points the model writes. A section with either is never shown to the model
(its words may be other people's); a line that is the `title` of one of
the items its `data` lists is about that item.

A briefing section whose source cannot be read raises `Unread`
(`Unread("Your calendar")`), so the briefing says so instead of nothing.

| Field | Type | Default |
|---|---|---|
| `data` | any | `None` |
| `points` | list of str | `[]` |
| `headline` | str | `''` |
| `counts` | dict of str → int | `{}` |
| `items` | list of dict of str → any | `[]` |
| `first` | list of str | `[]` |
| `last` | list of str | `[]` |

### Hit

A global-search result; `score` orders results (higher first),
`extra` are more keys of its payload (`{"project_id": ...}`).

| Field | Type | Default |
|---|---|---|
| `kind` | str | required |
| `id` | str | required |
| `title` | str | required |
| `subtitle` | str | `''` |
| `score` | float | `0.5` |
| `extra` | dict of str → any | `{}` |

### Check

A self-check line (`/api/checks`; a failing one is a Now card and a
line of Settings → Needs attention). `title` / `why` / `blocks`
describe the card when `ok` is False; `fix` is its button (none: the
card only explains).

| Field | Type | Default |
|---|---|---|
| `ok` | bool | required |
| `detail` | str | required |
| `since` | datetime or None | `None` |
| `title` | str | `''` |
| `why` | str | `''` |
| `blocks` | list of dict of str → any | `[]` |
| `fix` | Fix or None | `None` |

### Fix

The button that fixes a failing check (docs/now.md, "Fixes"): its
`label` and what it does. Build one with `connect` (the addon's
connect page on the Addons page: sign in again, type a new key),
`screen` (a screen of the app: `devices`, `money`),
`link` (an https address) or `run` (an action the check's
addon carries out on the server, its `@addon.fix(<check key>)`
receiving `target` as the action's name).

| Field | Type | Default |
|---|---|---|
| `kind` | str | required |
| `target` | str | required |
| `label` | str | required |

### ContextRequest

What `@addon.context` gets besides the user and item id: ``block(kind,
ref_id)`` gives another item's description for the prompt (a task's source
call), "" when there is none.

| Field | Type | Default |
|---|---|---|
| `block` | function | required |

### Approval

The words of an Approve card (Telegram, the app, the web): the action
as a sentence (`title`, naming what it acts on), the header (`heading` +
`emoji`), the content (`body` under `body_label`: the exact words a send
sends), other details (`facts`: label, value; empty values are left out),
the `question` (the title as a question) and the buttons' words: `yes`
(the outcome verb: "Send", "Delete") and `no` ("Don't send", "Keep it").
Names and titles inside the sentences go through `quoted` /
`isolate` (FSI…PDI) so Hebrew content does not scramble them.

| Field | Type | Default |
|---|---|---|
| `title` | str | required |
| `heading` | str | required |
| `emoji` | str | required |
| `question` | str | required |
| `body_label` | str | `''` |
| `body` | any | `''` |
| `facts` | list of list of str | `()` |
| `yes` | str | `''` |
| `no` | str | `''` |

### Connector

A tool's face on Dana's connector (`@addon.tool(connector=Connector(...))`;
server/docs/connector.md), for other assistants that call Dana over MCP. A tool
without one does not exist for any connected app.

`name` is what the other assistant calls it (lower case, digits, `_`; at most
64 characters; unique across every marked tool and core's own connector tools),
`title` the words a person reads in that assistant's own prompts ("Add a task"),
`description` replaces the docstring's first part when that speaks of things only
Dana's agent has (a tool that is not marked, Dana's prompt; a marked tool's name is
shown by its connector name without it), and `ask` names calls that
always wait for the user's OK, even when the user let the connected app run the tool
without asking: True for every call, or `ask(user, args) -> bool` (a lock, a garage
door). `params` maps a parameter's name to its words over the connector, for a
parameter whose docstring text speaks of what only Dana's agent has. `pin`
(`pin(user, args)`, plain or async) replaces loose targets in a call's arguments
with exact ids before its approval card is made and it is held, so what the user
approves is what runs (a chat's name → its chat id); it raises `ValueError` with a
sentence for arguments that name no one target. `others_text` frames the tool's
result over the connector as text other people wrote (a device's or a list's names)
when the tool is not `untrusted_result` for Dana's own agent. `model` says a call
may use Dana's model (a compile, a file read, a task's emoji, a voice note's transcript,
work it starts in the background): such calls count against the app's model-backed calls a
day and are refused once it is reached or the month's budget is spent; a model call in an
app's call of a tool not marked is refused. `gives` is what the tool hands a connected app, in a
short phrase the person choosing reads on the Connected apps page ("your bank transactions, with payees,
amounts and dates"): say the sensitive things plainly (whose messages, which numbers, where you were);
without it the page shows the title. `stores` is required of a tool that changes something (a change or
more): which of its arguments are free text and where that text is kept, ``{"name":
"showcase_plants.name"}` (several places separated by commas; `""`: free text kept nowhere), or `{}``
when it keeps no free text (a send, a device command). A `UserTable` over a declared table then marks
which connected app wrote each such column, and what the add-on puts into a prompt is framed where it holds
an app's words (core/addons/marks.py; docs/writing-an-addon.md, "Text a connected app writes"). A tool
that changes something and declares nothing is not offered to connected apps (it still loads, and Dana's own
agent uses it as before). The input schema is otherwise the tool's own; what a call may do follows its
flags.

| Field | Type | Default |
|---|---|---|
| `name` | str | required |
| `title` | str | required |
| `description` | str or None | `None` |
| `ask` | function | `None` |
| `params` | dict of str → str or None | `None` |
| `pin` | function | `None` |
| `others_text` | bool | `False` |
| `model` | bool | `False` |
| `gives` | str or None | `None` |
| `stores` | dict of str → str or None | `None` |

### WidgetContext

What a dashboard widget's function gets besides the user (`@addon.widget`):
this widget's `settings` on the dashboard (every setting it declares, the
default filled in where the dashboard has none), the `size` it is drawn at
and the moment `now` (aware, the user's zone).

| Field | Type | Default |
|---|---|---|
| `settings` | dict of str → any | required |
| `size` | str | required |
| `now` | datetime | required |

### HmacSignature

The header `header` carries the HMAC of the raw body with the secret
(`prefix` + hex or base64 digest, e.g. GitHub's `sha256=…`).

| Field | Type | Default |
|---|---|---|
| `header` | str | required |
| `secret` | SecretRef | required |
| `algorithm` | str | `'sha256'` |
| `encoding` | str | `'hex'` |
| `prefix` | str | `''` |

### SharedSecret

The header `header` carries the secret itself (compared in constant time).

| Field | Type | Default |
|---|---|---|
| `header` | str | required |
| `secret` | SecretRef | required |

### UrlToken

The URL ends in a random token Dana made for one user's connection (`url_for`).

| Field | Type | Default |
|---|---|---|

### SecretRef

Where a check's secret comes from: the addon's server setting or the connection's credential `name`.

| Field | Type | Default |
|---|---|---|
| `kind` | str | required |
| `name` | str | required |

## Live activities

From `core.live` (`from core import live`; server/docs/live.md): `await live.start(user, addon, key, Activity(...))`, `live.update(...)`, `live.end(user, addon, key, Final(...))`, `live.get`, `live.active`. Dana validates them (`live.LiveError`), drops updates that change nothing, batches the pushes and expires them. Tones: `neutral`, `good`, `warn`, `bad`, `muted`. Icons: `train-front`, `tram-front`, `bus`, `car`, `bike`, `footprints`, `plane`, `ship`, `timer`, `clock`, `bot`, `terminal`, `package`, `truck`, `chef-hat`, `utensils`, `shopping-cart`, `dumbbell`, `sprout`, `droplets`, `flame`, `bell`, `map-pin`, `house`, `sparkles`, `zap`, `globe`.

### live.Activity

What a live activity shows (server/docs/live.md, "The activity").

`countdown` and `since` (a timer counting up) exclude each other;
`chip` (up to 7 characters) replaces the default status-bar chip text;
`selected` is a choice key ("" = the first); `open` an https URL or a
Dana path ("/israel_rail"); `alert` a key: an update alerts only the
first time each non-empty value is seen; `ends_at`: it expires by
itself; `refresh_at`: when the addon's `live_refresh` should run next;
`needs`: it waits for the user now, so it is one of the things that need
them (docs/shade.md); `insist`: this `alert` must not be missed (get off
now): the phone buzzes until the user answers it or the countdown is over.

| Field | Type | Default |
|---|---|---|
| `title` | str | required |
| `text` | str | `''` |
| `context` | str | `''` |
| `icon` | str | `''` |
| `tone` | str | `'neutral'` |
| `countdown` | Countdown or None | `None` |
| `since` | datetime or None | `None` |
| `chip` | str | `''` |
| `progress` | Progress or None | `None` |
| `actions` | list of Action | `()` |
| `choices` | list of Choice | `()` |
| `selected` | str | `''` |
| `open` | str | `''` |
| `alert` | str | `''` |
| `ends_at` | datetime or None | `None` |
| `refresh_at` | datetime or None | `None` |
| `needs` | bool | `False` |
| `insist` | bool | `False` |

### live.Countdown

A timer counting down to `to` (aware), with an optional short `label` ("Departs").

| Field | Type | Default |
|---|---|---|
| `to` | datetime | required |
| `label` | str | `''` |

### live.Progress

A progress bar: its `segments` (the total is the sum of their lengths,
100 without any), `points` on it, the `value` reached, `tracker` (an
ICONS name riding the bar at `value`), `indeterminate` (no value
known), `styled_by_progress` (False: every segment drawn filled, the
colours carry the meaning).

| Field | Type | Default |
|---|---|---|
| `segments` | list of Seg | `()` |
| `points` | list of Point | `()` |
| `value` | int | `0` |
| `tracker` | str | `''` |
| `indeterminate` | bool | `False` |
| `styled_by_progress` | bool | `True` |

### live.Seg

A segment of a progress bar: `length` (at least 1) units drawn in `tone`.

| Field | Type | Default |
|---|---|---|
| `length` | int | required |
| `tone` | str | `'neutral'` |

### live.Point

A marker on a progress bar at unit `at` (0 to the bar's total).

| Field | Type | Default |
|---|---|---|
| `at` | int | required |
| `tone` | str | `'neutral'` |

### live.Action

A button: `kind` `server` (calls the addon's `live_action` with
`id`), `next` / `prev` (the next / previous choice, handled by the
client), `stop` (ends the activity).

| Field | Type | Default |
|---|---|---|
| `id` | str | required |
| `label` | str | required |
| `kind` | str | `'server'` |

### live.Choice

An alternative the user can switch to (a later train): its display
fields override the activity's while it is selected (its own choices and
actions are ignored).

| Field | Type | Default |
|---|---|---|
| `key` | str | required |
| `activity` | Activity | required |

### live.Final

What an ended activity leaves behind for a few minutes ("Arrived"). `told`: the add-on tells the user itself how
it ended, so it is no notification of its own.

| Field | Type | Default |
|---|---|---|
| `title` | str | required |
| `text` | str | `''` |
| `tone` | str | `'neutral'` |
| `open` | str | `''` |
| `told` | bool | `False` |

### live.Current

A stored live activity, as hooks get it: `id` is `<addon>:<key>`,
`selected` the choice the user is on, `rev` its change count;
`ended_at` / `final` only for an ended one kept for its final.

| Field | Type | Default |
|---|---|---|
| `id` | str | required |
| `addon` | str | required |
| `key` | str | required |
| `activity` | Activity | required |
| `selected` | str | required |
| `rev` | int | required |
| `started_at` | datetime | required |
| `updated_at` | datetime | required |
| `ended_at` | datetime or None | `None` |
| `final` | Final or None | `None` |

## Screens

From `core.screens` (`from core import screens`; server/docs/screens.md): what `@addon.screen` returns and `@addon.screen_action` answers. Dana's phone app and web app draw it (the Library lists it); no code of the addon runs on a client. Dana validates it (`screens.ScreenError`, logged; the client is told `screen_invalid`); the wire schema is version 4. Icons: Dana's (above); tones: `neutral`, `good`, `warn`, `bad`, `muted`; input types: `text`, `multiline`, `number`, `choice`, `toggle`, `date`, `time`.

### screens.Screen

What a screen shows now: its `title` and one supporting line
(`subtitle`), its `filters` (optional, drawn at the top), its
`sections` in order, `primary`: the one filled button of the screen
(optional), `refresh`: seconds between reloads while it is on screen
(None: the decorator's; 0: only when opened or after an action).

| Field | Type | Default |
|---|---|---|
| `title` | str | required |
| `subtitle` | str | `''` |
| `sections` | list of Section | `()` |
| `primary` | Action or None | `None` |
| `refresh` | int or None | `None` |
| `filters` | Filters or None | `None` |

### screens.Filters

What the screen shows, chosen at its top (version 2): `inputs` drawn
compactly under the header (a choice of many as a field, of up to four as a
segmented row, a date or a time as a button, a toggle as a switch chip);
changing one opens the same screen again at once, with every filter's
value merged over its current params (no submit button). `swap`: the
names of two inputs the client offers to exchange with one button
(from ⇄ to).

| Field | Type | Default |
|---|---|---|
| `inputs` | list of Input | `()` |
| `swap` | list of str | `()` |

### screens.Section

A named section: an optional paragraph (`text`), its `rows` (one
tonal group; `empty` is said when there are none), or a form: `inputs`
and the `submit` action that sends their values.

| Field | Type | Default |
|---|---|---|
| `title` | str | `''` |
| `rows` | list of Row | `()` |
| `text` | str | `''` |
| `empty` | str | `''` |
| `inputs` | list of Input | `()` |
| `submit` | Action or None | `None` |

### screens.Row

A row: a leading `icon` (one of `ICONS`) or `initials`
(an avatar in a hue of the name), the `title` (one line) and one supporting
line (`text`), and at most ONE trailing thing: a short `value` ("17:59"),
a `state` word coloured by `tone` ("On time", "Late"), or one button
(`action`). `open`: tapping the row opens another screen; `menu`: up
to four more actions behind ⋯.

| Field | Type | Default |
|---|---|---|
| `title` | str | required |
| `text` | str | `''` |
| `icon` | str | `''` |
| `initials` | str | `''` |
| `value` | str | `''` |
| `state` | str | `''` |
| `tone` | str | `'neutral'` |
| `action` | Action or None | `None` |
| `open` | Open or None | `None` |
| `menu` | list of Action | `()` |

### screens.Action

A button. Exactly one of: `action` (the addon's `@addon.screen_action`
of that name, called with `args`), `tool` (one of the addon's own tools,
run as the person with `args`; a tool that needs the person's OK asks with
its approval card's words), `open` (another of its screens) or `link`
(version 4: another place in Dana by its path, "/money"; never on a form). `confirm`:
a question asked before it runs ("Stop watching the 17:59?");
`destructive`: drawn as a warning. On a form, the inputs' values join
`args` (or `open`'s params).

| Field | Type | Default |
|---|---|---|
| `label` | str | required |
| `action` | str | `''` |
| `tool` | str | `''` |
| `open` | Open or None | `None` |
| `args` | dict of str → any | `{}` |
| `confirm` | str | `''` |
| `destructive` | bool | `False` |
| `link` | str | `''` |

### screens.Open

Opens another screen of the same addon (`screen`, one it declares) with
`params` (text values; its function reads them in `ctx.params`).

| Field | Type | Default |
|---|---|---|
| `screen` | str | required |
| `params` | dict of str → any | `{}` |

### screens.Input

A form field: `type` one of `INPUT_TYPES` (`text`: one line;
`multiline`: up to 4,000 characters, line breaks kept, only in a form
whose submit is an `action` or a `tool`; `number`, `choice` with
`options`, `toggle`, `date` YYYY-MM-DD, `time` HH:MM); `value` its
current value; `name` its key in the values sent.

| Field | Type | Default |
|---|---|---|
| `name` | str | required |
| `label` | str | required |
| `type` | str | `'text'` |
| `value` | any | `''` |
| `placeholder` | str | `''` |
| `options` | list of Option | `()` |
| `required` | bool | `False` |

### screens.Option

A choice of a `choice` input: the `value` sent, the `label` shown,
a `hint` under it in the picker (another name, a place; searched too).

| Field | Type | Default |
|---|---|---|
| `value` | str | required |
| `label` | str | `''` |
| `hint` | str | `''` |

### screens.Done

What a `screen_action` answers: the `message` shown, an `undo` id
(`core.undo.record`: the client offers Undo), `open`: a screen to show
next (else the current one is drawn again).

| Field | Type | Default |
|---|---|---|
| `message` | str | `''` |
| `undo` | str or None | `None` |
| `open` | Open or None | `None` |

### screens.ScreenContext

What a screen function gets besides the user: `params` (text values
from the `Open` or the form that opened it; never trust them) and `now`
(aware, the user's zone).

| Field | Type | Default |
|---|---|---|
| `params` | dict of str → str | required |
| `now` | datetime | required |

## Saying something unasked

From `core.speak` (`from core import speak`; server/docs/speak.md): `await speak.say(user, speak.Say(...))` for a kind of the manifest's `says=`. Dana decides whether it is said now, waits for a good moment, is only shown quietly or is left out, as the user chose; the example is under `@addon.still_true`.

### speak.Say

One thing to tell `user` unasked. `kind`: `<addon>.<name>` of a declared
`SayKind`. `key`: what it is about; the same kind and key is said once.
`title` and `text`: what they read (others' words in it are shown as plain text, cleaned and cut);
`why`: how Dana knows, for the page. `by`: the last moment it still helps; `until`: when it stops being
worth anything (both aware). `link`: a path inside Dana it opens. `data`: what the kind's
`@addon.still_true` needs. `message`: a ready message for a kind with a push of its own; without one it is
a plain notification. `card`: the id of the Now card that is about the same thing (docs/shade.md).

| Field | Type | Default |
|---|---|---|
| `kind` | str | required |
| `key` | str | required |
| `title` | str | required |
| `text` | str | `''` |
| `why` | str | `''` |
| `by` | datetime or None | `None` |
| `until` | datetime or None | `None` |
| `link` | str | `''` |
| `data` | dict of str → any | `{}` |
| `message` | Message or None | `None` |
| `card` | str | `''` |

### speak.Decision

What became of it: `state` (`said` | `held` | `quiet` | `dropped`) and `reason`, a sentence the
page shows. `moment`: what a held thing waits for, or when it was said. `id`: its row ("" when it was
left out as already told).

| Field | Type | Default |
|---|---|---|
| `state` | str | required |
| `reason` | str | required |
| `moment` | str | `''` |
| `id` | str | `''` |

## More examples

### Settings and credentials

Declared on the manifest (`settings=`, `credentials=`); a tool reads them from `conn.settings` / `conn.credentials` (decrypted only for the connection's own user). Secrets go in `credentials` only: never in code, settings, env or logs.

See the manifest's `credentials=` and `settings=` above, and `Field` under Manifest values.

### Calling a service over HTTP

Every host it calls is in `touches=Touches(hosts=...)`; an env value it reads is a `Need("env", ...)` (`bin/dana addons check` compares both with the code). When the service refuses the stored credentials, `store.needs_reconnect(user, addon, reason, part=, label=)` puts a Reconnect card on Now and the Addons page (its button: the manifest's `reconnect_fix`, else the addon's own page) until new credentials are saved, a "Test connection" passes or the addon calls `store.reconnected(user, addon, part)`.

From [`examples/addons/showcase/service.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/service.py):

```python
BASE_URL = "https://api.plants.example"


class ServiceError(RuntimeError):
    """The plant service refused or did not answer; the message says so in plain words."""


async def tip(conn: Connection, plant: str) -> str:
    """The service's care tip for ``plant``, asked with the user's key."""
    base = (addon.server_value("service_url") or BASE_URL).rstrip("/")
    headers = {"Authorization": f"Bearer {conn.credentials.get('api_key') or ''}"}
    try:
        async with ClientSession(timeout=ClientTimeout(total=10)) as session, \
                session.get(f"{base}/tips", params={"plant": plant}, headers=headers) as r:
            if r.status == 401:
                # The key stopped working: a Reconnect card until the user saves a new one (or a test passes).
                store.needs_reconnect(conn.user, conn.addon, "The plant service refused the API key.")
                raise ServiceError("The plant service refused the API key.")
            r.raise_for_status()
            return str((await r.json())["tip"])
    except ClientError as e:
        raise ServiceError(f"The plant service did not answer ({type(e).__name__}).") from e
```

### Datasets for answers with UI

A tool offers its data as a dataset next to its text (`answer_ui.offer(title, rows, fields, values=)`, `from core import answer_ui`): kept on the chat run, never in the prompt; the model reads one note line after the tool's result and may then answer with `show()`: a chart, list, table or facts drawn natively under the reply, every value formatted by Dana. Field kinds: text, number, currency (with `currency=`), percent, date, month, time; outside a chat it keeps nothing (server/docs/answer-ui.md).

From [`examples/addons/showcase/tools.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/tools.py):

```python
@addon.tool()
def showcase_plants(conn: Connection) -> List[Dict[str, Any]]:
    """List the user's house plants and when each was last watered."""
    found = store.plants(conn.user)
    # The same plants as data show() can draw (a chart, a list, a table); the model reads its note.
    answer_ui.offer("Watering", [{"name": p["name"], "every_days": p["every_days"],
                                  "last_watered": (p["last_watered"] or "")[:10]} for p in found],
                    fields=[answer_ui.Field("name", "Plant"), answer_ui.Field("every_days", "Every (days)", "number"),
                            answer_ui.Field("last_watered", "Last watered", "date")])
    # framed(): a name a connected app wrote reaches the model inside a frame naming the app.
    return [{"id": p["id"], "name": framed(p, "name", "a plant's name"), "every_days": p["every_days"],
             "last_watered": p["last_watered"]} for p in found]
```

### Its own tables

`migrations/m0001_<name>.py`, `m0002_…` (numbered per addon, never edited once shipped), and queries that always name the user (`UserTable` does).

From [`examples/addons/showcase/migrations/m0001_baseline.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/migrations/m0001_baseline.py):

```python
VERSION = 1
NAME = "baseline"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE showcase_plants (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        every_days INTEGER NOT NULL,
        last_watered TEXT,
        created_at TEXT NOT NULL
    )""")
    conn.execute("CREATE INDEX idx_showcase_plants_user ON showcase_plants(user_id)")
    conn.execute("""CREATE TABLE showcase_inbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        text TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")
```

From [`examples/addons/showcase/store.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/store.py):

```python
PLANTS = UserTable("showcase_plants", texts=("name",))  # a connected app may name a plant: its words are marked
INBOX = UserTable("showcase_inbox")


def add_plant(user: User, name: str, every_days: int) -> int:
    """Remember a plant of ``user``; returns its id."""
    return int(PLANTS.insert(user, {"name": name, "every_days": every_days,
                                    "created_at": clock.now().isoformat(timespec="seconds")}) or 0)


def plants(user: User) -> List[Dict[str, Any]]:
    """The user's plants, oldest first."""
    return PLANTS.list(user, order="id")
```

### A route

`api.py` with `setup(app)`, behind the same sign-in as every route.

From [`examples/addons/showcase/api.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/api.py):

```python
async def get_plants(request: web.Request) -> web.Response:
    user = request_user(request)
    conn = addon_store.require(user, "showcase")  # NotConnected → 403 not_connected in the middleware
    return web.json_response({"room": conn.settings.get("room"),
                              "plants": [{"id": p["id"], "name": p["name"]} for p in store.plants(user)],
                              "inbox": store.inbox(user)})


def setup(app: web.Application) -> None:
    app.router.add_get("/api/showcase/plants", get_plants)
```

### A web page

`web=(Page(id, panel, style, nav),)` on the manifest and a script in `web/` that registers with `Dana.panel` (the page API: server/docs/writing-an-addon.md, "Pages").

From [`examples/addons/showcase/web/plants.js`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/web/plants.js):

```js
(() => {
  "use strict";
  Dana.panel({
    async mount(el, api) {
      if (!el.firstChild) {
        el.innerHTML = `<header class="top-bar"><span class="top-bar-title">Plants</span></header>
          <div class="plants-body"><ul data-plants></ul><ul data-inbox></ul></div>`;
      }
      const { plants, inbox } = await api.call("/api/showcase/plants");
      el.querySelector("[data-plants]").innerHTML = plants.length
        ? plants.map((p) => `<li class="dn-row">${api.esc(p.name)}</li>`).join("")
        : "<li>No plants yet.</li>";
      el.querySelector("[data-inbox]").innerHTML = inbox.map((t) => `<li>${api.esc(t)}</li>`).join("");
    },
  });
})();
```

### A worker (sidecar)

`worker=Worker(port, url_env)` on the manifest and a `worker/` folder with its own `Dockerfile`; Dana reaches it at the URL in `url_env`.

From [`examples/addons/showcase/worker/server.py`](https://github.com/ronganam/dana/blob/master/examples/addons/showcase/worker/server.py):

```python
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 — the http.server name
        body = json.dumps({"message": "The showcase worker is up"}).encode()
        self.send_response(200 if self.path == "/ping" else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8092"))), Handler).serve_forever()
```

## The manifest as JSON

The manifest's plain values (functions left out) follow this JSON schema, generated from the dataclasses above; `bin/dana addons check` validates a loaded manifest against it.

```json
{
 "$schema": "https://json-schema.org/draft/2020-12/schema",
 "title": "Dana addon manifest",
 "description": "addon = Addon(name, ...) in an addon's addon.py, as JSON (functions left out).",
 "type": "object",
 "properties": {
  "name": {
   "type": "string",
   "pattern": "^[a-z][a-z0-9_]*$",
   "description": "Unique id (``\"homeassistant\"``), the folder's name."
  },
  "title": {
   "type": "string",
   "description": "Its name for people (\"Home Assistant\"); default: the name, capitalised."
  },
  "description": {
   "type": "string",
   "description": "What it does, in a sentence (also the line the model reads to load its tools)."
  },
  "version": {
   "type": "string",
   "description": "Its own version (\"1.0.0\")."
  },
  "needs": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/Need"
   },
   "description": "What running it takes, a :class:`~core.addons.hooks.Need` each: env values, accounts, hardware, the phone app, a region, other addons (required or ``optional``). The required addon needs are :attr:`depends`: loaded (and their migrations run) before it, on for a user before it is active for them; a site / installed addon whose required addons are missing is not loaded."
  },
  "touches": {
   "$ref": "#/$defs/Touches",
   "description": "What it may touch beyond Dana's own data (:class:`~core.addons.hooks.Touches`: hosts, acting for the user outside Dana, stored credentials, other addons' data). An addon with ``credentials`` must say it stores them."
  },
  "credentials": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/Field"
   },
   "description": "Fields needed to connect, stored encrypted."
  },
  "settings": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/Field"
   },
   "description": "Per-user choices, stored as plain JSON (defaults allowed)."
  },
  "server_settings": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/Field"
   },
   "description": "Values for the whole server (an OAuth client, a webhook's signing secret, a service key), declared like ``settings`` (:class:`Field`; type ``TEXT`` or ``ADDRESS``). An admin sets them on the Addons page; they are stored encrypted (``core.server_settings``), a ``TEXT`` one is write-only, and a field's ``env`` variable, when set, overrides the stored value. Read with :meth:`server_value`."
  },
  "default_on": {
   "type": "boolean",
   "description": "New users get it turned on (it must need no credentials): :func:`core.addons.store.connect_defaults`."
  },
  "everyone": {
   "type": "boolean",
   "description": "Every user has it, with no row and no way to turn it off (the ``essentials`` addon)."
  },
  "requires": {
   "anyOf": [
    {
     "type": "string"
    },
    {
     "type": "null"
    }
   ],
   "description": "An :class:`core.access.AccessLevel` capability the user's level must have to connect it (``\"ops\"``), or None."
  },
  "prompt_parts": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/PromptPart"
   },
   "description": "The addon's pieces of the agent's fixed instructions (:class:`PromptPart`), included only for a user who has the addon (:func:`core.addons.registry.prompt_parts`); the slot must be one of ``core.agent.SLOTS`` (checked when loading)."
  },
  "llm_jobs": {
   "anyOf": [
    {
     "type": "object",
     "additionalProperties": {
      "anyOf": [
       {
        "type": "string"
       },
       {
        "$ref": "#/$defs/LlmJob"
       }
      ]
     }
    },
    {
     "type": "null"
    }
   ],
   "description": "Its LLM purposes and their default model profile (``{\"task_emoji\": \"fast\"}``, or an :class:`~core.addons.hooks.LlmJob` with a label): ``core.llm`` accepts them as ``purpose=``."
  },
  "web": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/Page"
   },
   "description": "Its pages in the web app, any number: a tuple of :class:`~core.addons.hooks.Page` (files served from its ``web/``; page ids unique across addons)."
  },
  "worker": {
   "anyOf": [
    {
     "$ref": "#/$defs/Worker"
    },
    {
     "type": "null"
    }
   ],
   "description": "Its sidecar (:class:`~core.addons.hooks.Worker`): a published image, or built from its ``worker/``."
  },
  "events": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/EventType"
   },
   "description": "The events it emits (:class:`~core.addons.hooks.EventType`), for the event catalog (:func:`core.addons.registry.event_types`): each named ``<this addon>.<thing>.<what happened>``, once. Emitting does not need a declaration; declaring makes the event watchable."
  },
  "says": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/SayKind"
   },
   "description": "The kinds of things it says to the user unasked (:class:`~core.addons.hooks.SayKind`), through ``core.speak.say`` as ``<this addon>.<name>`` (an undeclared kind raises). Each needs its ``@addon.still_true(name)`` (checked when loading)."
  },
  "modules": {
   "type": "array",
   "items": {
    "type": "string"
   },
   "description": "More modules of its folder the loader imports after ``addon.py`` and ``tools.py`` (dotted, relative: ``\"calls.tools\"``): where its other tools and hooks are declared. ``hooks.py`` is imported without being named."
  },
  "order": {
   "anyOf": [
    {
     "type": "integer"
    },
    {
     "type": "null"
    }
   ],
   "description": "Its place among the official addons (lower first; others follow by name)."
  },
  "change_requires": {
   "anyOf": [
    {
     "type": "string"
    },
    {
     "type": "null"
    }
   ],
   "description": "A capability the user who *makes* a change needs to connect, update or disconnect the addon, for themselves or anyone (``cameras``: ``manage_users``, so an admin decides who sees which cameras). Existing connections keep working for their user."
  },
  "connect_url": {
   "anyOf": [
    {
     "type": "string"
    },
    {
     "type": "null"
    }
   ],
   "description": "A path of this server that connects the addon by a sign-in at the service instead of typed credentials (the Google addons: ``/api/google/connect``); clients offer it as a button."
  },
  "connect_label": {
   "type": "string",
   "description": "That button's words (\"Connect Telegram\"); empty: the Google sign-in's."
  },
  "realtime": {
   "type": "boolean",
   "description": "False keeps the addon's tools out of realtime voice calls (``gmail``: mail is read best on a screen): there they are neither offered nor run, but those marked ``@addon.tool(realtime=True)`` (its sends, which voice hands to the chat for approval)."
  },
  "icon": {
   "type": "string",
   "pattern": "^$|^[a-z0-9]+(-[a-z0-9]+)*$",
   "description": "Its icon on the Addons page: a Lucide icon name (``\"house\"``)."
  },
  "features": {
   "type": "array",
   "items": {
    "type": "string"
   },
   "description": "What it adds for the user, a short line each in plain words (\"Turn lights and devices on and off\"); empty: the first line of each tool's docstring."
  },
  "setup": {
   "type": "array",
   "items": {
    "type": "string"
   },
   "description": "Steps done outside Dana before connecting, in order, one sentence each (\"Install the WAHA server\", \"Scan its QR code with WhatsApp\"); the Addons page numbers them before its own steps."
  },
  "examples": {
   "type": "array",
   "items": {
    "type": "string"
   },
   "description": "Things to say to Dana once it is on (\"Turn off the living room lights\"): shown after connecting."
  },
  "disconnect_warning": {
   "type": "string",
   "description": "What disconnecting deletes, in one sentence (``money``: the logins and transactions); empty: nothing is deleted."
  },
  "reconnect_fix": {
   "anyOf": [
    {
     "$ref": "#/$defs/Fix"
    },
    {
     "type": "null"
    }
   ],
   "description": "Where its Reconnect button goes when :func:`core.addons.store.needs_reconnect` says a connection's credentials stopped working (a :class:`~core.addons.hooks.Fix`); None: its own page on the Addons page (``Fix.connect``). ``money`` sends it to the Money page, where each bank login is fixed."
  }
 },
 "required": [
  "name"
 ],
 "additionalProperties": false,
 "$defs": {
  "EventType": {
   "type": "object",
   "description": "An event an addon (``Addon(events=)``) or core (``core.events.CORE_EVENTS``) emits, for the event catalog (``core.addons.registry.event_types``): its ``name``, what it means in one sentence (``about``), its data keys with a description each (units, allowed values) in ``fields``, and ``history``: ``history(user, since)`` gives this user's past events of this type since ``since`` (aware), oldest first, with the same data as emitted (dry runs); sync, one cheap query, scoped to the user. None: no history. ``values``: ``values(user)`` gives the known real values of some fields (``{field: [\"value\", \"value (what it is)\", ...]}``, most relevant first; the text before `` (`` is the value), e.g. the user's entity ids: shown to the model that writes watches, and a field listed there is a closed set (an ``eq`` / ``in`` condition naming another value is refused); sync, cheap (no network), scoped to the user. None: none known. ``lookup``: ``lookup(user, id)`` gives the data of this user's one event with that id (the id field the event carries: a notification's, a call's, a transaction's), as emitted, or None when it is not theirs or gone (\"Watch this\" builds follow-up watches from it); sync, one query. None: events of this type cannot be looked up. ``measured``: every field is Dana's own measurement (a time, a distance, in or out of the car) or the user's own name for a place, so the user's own watch that fires on it is not a turn that read others' words (docs/watches.md, \"What Dana measured itself\"). Core's and Dana's own add-ons' only: an installed add-on that sets it is not loaded (``core.addons.loader``). ``follow``: for an event Dana goes to look for herself, how a watch on it is set up (:class:`Follow`).",
   "properties": {
    "name": {
     "type": "string"
    },
    "about": {
     "type": "string"
    },
    "fields": {
     "type": "object",
     "additionalProperties": {
      "type": "string"
     }
    },
    "measured": {
     "type": "boolean"
    },
    "follow": {
     "anyOf": [
      {
       "$ref": "#/$defs/Follow"
      },
      {
       "type": "null"
      }
     ]
    }
   },
   "required": [
    "name",
    "about",
    "fields"
   ],
   "additionalProperties": false
  },
  "Field": {
   "type": "object",
   "description": "One credential or setting of an addon.",
   "properties": {
    "name": {
     "type": "string"
    },
    "description": {
     "type": "string"
    },
    "default": {},
    "required": {
     "type": "boolean"
    },
    "type": {
     "type": "string",
     "enum": [
      "text",
      "address",
      "telegram_chat",
      "name"
     ]
    },
    "label": {
     "type": "string"
    },
    "help": {
     "type": "string"
    },
    "url": {
     "type": "string"
    },
    "placeholder": {
     "type": "string"
    },
    "env": {
     "type": "string"
    }
   },
   "required": [
    "name"
   ],
   "additionalProperties": false
  },
  "Fix": {
   "type": "object",
   "description": "The button that fixes a failing check (docs/now.md, \"Fixes\"): its ``label`` and what it does. Build one with :meth:`connect` (the addon's connect page on the Addons page: sign in again, type a new key), :meth:`screen` (a screen of the app: ``devices``, ``money``), :meth:`link` (an https address) or :meth:`run` (an action the check's addon carries out on the server, its ``@addon.fix(<check key>)`` receiving ``target`` as the action's name).",
   "properties": {
    "kind": {
     "type": "string"
    },
    "target": {
     "type": "string"
    },
    "label": {
     "type": "string"
    }
   },
   "required": [
    "kind",
    "target",
    "label"
   ],
   "additionalProperties": false
  },
  "Follow": {
   "type": "object",
   "description": "How a watch is set up on an event Dana finds out by going to look (a web page), not by being told: every trigger on the event names what to look at.",
   "properties": {
    "field": {
     "type": "string"
    },
    "days": {
     "type": "integer"
    }
   },
   "required": [
    "field",
    "days"
   ],
   "additionalProperties": false
  },
  "LlmJob": {
   "type": "object",
   "description": "An LLM purpose of the addon: its default model profile (``fast`` / ``balanced`` / ``deep``), how the Usage screen names it (\"\" = from the purpose's name), and whether it is ``background`` work Dana does on its own (the monthly budget pauses it; core/budget.py) rather than something a person asked for, and how hard the model thinks (``effort``: ``low`` / ``medium`` / ``high``; \"\" = ``low`` for background work, else the model's default; core/purposes.py).",
   "properties": {
    "profile": {
     "type": "string",
     "enum": [
      "fast",
      "balanced",
      "deep"
     ]
    },
    "label": {
     "type": "string"
    },
    "background": {
     "type": "boolean"
    },
    "effort": {
     "type": "string"
    }
   },
   "required": [
    "profile"
   ],
   "additionalProperties": false
  },
  "Nav": {
   "type": "object",
   "description": "The addon's entry in the web app's navigation: ``order`` places it among the others, ``primary`` asks for a place in the default navigation bar (Chat and up to three such pages; each user may choose their own: docs/web-design.md, \"Navigation\"). ``text``: a few words under it in the Library, for a name that does not explain itself.",
   "properties": {
    "label": {
     "type": "string"
    },
    "icon": {
     "type": "string"
    },
    "order": {
     "type": "integer"
    },
    "primary": {
     "type": "boolean"
    },
    "text": {
     "type": "string"
    }
   },
   "required": [
    "label"
   ],
   "additionalProperties": false
  },
  "Need": {
   "type": "object",
   "description": "Something the addon needs from whoever runs it, shown before it is turned on (the Addons page, ``bin/dana addons table``, the README).",
   "properties": {
    "kind": {
     "type": "string",
     "enum": [
      "env",
      "account",
      "hardware",
      "app",
      "region",
      "addon"
     ]
    },
    "what": {
     "type": "string"
    },
    "why": {
     "type": "string"
    },
    "optional": {
     "type": "boolean"
    }
   },
   "required": [
    "kind",
    "what",
    "why"
   ],
   "additionalProperties": false
  },
  "Page": {
   "type": "object",
   "description": "A page of the addon in the web app: ``id`` names the screen (its ``#panel-<id>`` element, ``/<id>`` and ``#<id>`` open it; unique across addons, not a core screen's), ``panel`` (JavaScript) and ``style`` (CSS) are paths inside the addon's ``web/`` folder, served at ``/addons/<name>/web/`` and listed by ``GET /api/addons`` (core/addons_api.py); ``nav`` puts a button in the navigation (None: the page opens only from a link or another page). ``watch``: tools of the addon whose running steps this page shows live (the chat's step line offers \"Watch\", opening this page with ``{tool, args}``: the browser's ``browse``).",
   "properties": {
    "id": {
     "type": "string",
     "pattern": "^[a-z][a-z0-9_-]*$"
    },
    "panel": {
     "type": "string"
    },
    "style": {
     "type": "string"
    },
    "nav": {
     "anyOf": [
      {
       "$ref": "#/$defs/Nav"
      },
      {
       "type": "null"
      }
     ]
    },
    "watch": {
     "type": "array",
     "items": {
      "type": "string"
     }
    }
   },
   "required": [
    "id",
    "panel"
   ],
   "additionalProperties": false
  },
  "PromptPart": {
   "type": "object",
   "description": "A piece of the agent's instructions that applies only to a user who has the addon (and every addon in ``needs``) connected.",
   "properties": {
    "slot": {
     "type": "string"
    },
    "text": {
     "type": "string"
    },
    "rank": {
     "type": "integer"
    },
    "needs": {
     "type": "array",
     "items": {
      "type": "string"
     }
    }
   },
   "required": [
    "slot",
    "text"
   ],
   "additionalProperties": false
  },
  "SayKind": {
   "type": "object",
   "description": "A kind of thing an addon says to the user unasked (``Addon(says=)``), through ``core.speak.say`` as ``<addon>.<name>`` (docs/speak.md).",
   "properties": {
    "name": {
     "type": "string",
     "pattern": "^[a-z][a-z0-9_]{0,39}$"
    },
    "label": {
     "type": "string"
    },
    "level": {
     "type": "string",
     "enum": [
      "now",
      "moment",
      "quiet"
     ]
    },
    "own_entry": {
     "type": "boolean"
    },
    "per_day": {
     "type": "integer"
    },
    "counted": {
     "type": "string"
    },
    "needs": {
     "type": "boolean"
    },
    "own_place": {
     "type": "boolean"
    }
   },
   "required": [
    "name",
    "label"
   ],
   "additionalProperties": false
  },
  "Touches": {
   "type": "object",
   "description": "What the addon may touch beyond Dana's own data, shown before it is turned on and before it is installed: the network ``hosts`` it contacts (a domain, or words for an address the user gives: \"your Home Assistant server\"), whether it ``acts_outside`` (sends messages or mail, changes things at a service or on devices for the user), whether it ``stores_credentials`` (passwords, tokens, sign-ins; encrypted), and the other addons whose data it ``reads``. A declaration, not a sandbox: every addon runs with the server's full access (SECURITY.md). Installing or updating an addon whose touches grew asks the admin again (core/addons/install.py).",
   "properties": {
    "hosts": {
     "type": "array",
     "items": {
      "type": "string"
     }
    },
    "acts_outside": {
     "type": "boolean"
    },
    "stores_credentials": {
     "type": "boolean"
    },
    "reads": {
     "type": "array",
     "items": {
      "type": "string"
     }
    }
   },
   "required": [],
   "additionalProperties": false
  },
  "Worker": {
   "type": "object",
   "description": "A sidecar process next to Dana: the port it listens on and the env variable that tells Dana its URL. ``image``: the published image it runs (``ghcr.io/<owner>/<name>``, the addon's repository building it from its ``worker/`` folder; a tag of its own, else ``bin/deploy`` pins it to the commit the addon was installed at, so an addon installed from a folder names a tag); empty: nothing is published, the ``worker/`` folder (a ``Dockerfile``) is built where it runs (``bin/dana addons dev``, your own compose file). ``compose.yaml`` runs it under a profile named after the addon (docs/operations.md, \"Workers\").",
   "properties": {
    "port": {
     "type": "integer"
    },
    "url_env": {
     "type": "string"
    },
    "image": {
     "type": "string"
    }
   },
   "required": [
    "port",
    "url_env"
   ],
   "additionalProperties": false
  }
 }
}
```
