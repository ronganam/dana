# The browser

Dana can use a real web browser: open sites, read them, click, type and fill in forms, in a **persistent profile** (cookies and sign-ins kept, like the user's own browser; the first one, **Personal**, is where Dana works unless told otherwise) or a **fresh sandbox** (nothing kept, removed when it closes). The user can watch any session live, take over (to sign in, solve a captcha, help), hand it back, and decide how often Dana asks before it acts.

Code: the official `browser` add-on (`addons/browser/`) and its worker (`addons/browser/worker/`, Node + Patchright (Playwright) + Chromium, published as `ghcr.io/ronganam/dana-browser-worker:<Dana version>`). Tests: `addons/browser/tests/test_browser.py` (the add-on against a fake worker and a scripted model), `addons/browser/worker/test/test_*.mjs` (the worker's own; the ones needing Chromium skip without it). The wire contract is `tests/fixtures/browser_web.json` (read by the Android contract tests and `tests/test_web_browser.mjs`).

## How it fits together

```
 chat / voice / Telegram / a watch            web Browser screen · phone Browser screen
        │ browse(task)                                │ REST /api/browser/*   │ WS …/view
        ▼                                             ▼                       ▼
 Dana (addons/browser)  ── tasks: the browsing sub-agent (its own model loop, own context)
        │                ── sessions: who owns which browser, who has control
        │                ── live activity per task, push when it needs the user
        │   HTTP + WS on 127.0.0.1:8093, key file <data>/browser/worker.key
        ▼
 browser worker (sidecar)  Patchright → Chromium (one per session, each on its own profile folder)
                           CDP screencast → JPEG frames; input → CDP
                           egress proxy: every request of the browser; loopback / link-local refused,
                           private ranges only with LAN on
```

- **Sessions** (`addons/browser/sessions.py`): a session is one open browser of one user: `persistent` (a profile, its folder `<data dir>/browser/profiles/<user id>/<profile id>/`) or `fresh` (a temporary folder the worker deletes when it closes). One open session per profile (Chromium locks the folder); at most 5 sessions per user (`PER_USER`) and `BROWSER_MAX_SESSIONS` (default 6) on the server. A new session at the user's cap closes their least recently used **idle** one ("Closed to make room for a new one": no task, none about to start, no viewer), never one with a task; when the server is full (the worker's 429 `too_many`) the same happens with the user's own idle ones. With none idle, `browse` / the API fail with `too_many` ("All 5 of your browsers are busy"), while the tasks of a set (`browse(tasks=…)`) wait for a browser to free up (a task ends, a session closes) for up to 30 minutes (then the user is told it never started). One decision on room at a time per user (sessions still being created count), so tasks opened side by side neither pass the cap nor close each other's new sessions. A session with no task, no pending question and no viewer for 15 minutes is closed (a persistent profile keeps everything on disk). Dana keeps who owns which session in memory and gives the worker the owner at creation, so after a Dana restart it adopts the worker's open sessions again (`GET /sessions`). The other way round, a browser the worker no longer has (it restarted, or that Chromium crashed: 404 `not_found`) is forgotten where that shows: before a profile's open browser is used again Dana asks for it and opens a new one when it is gone, a task in it ends with "Its browser stopped", and its live view closes. A worker that does not answer forgets nothing. A profile is opened once at a time: whoever asks meanwhile gets the same browser. When a session closes, its tasks leave memory (their rows stay).
- **Tasks** (`addons/browser/agent.py`): a task is one request ("find the cheapest flight…") worked by the **browsing sub-agent** in one session. It runs as a background job of the add-on with its own model loop (purpose `browser_agent`, the fast profile; a task not done after 20 model calls, or whose fast call fails, goes on from where it is under `browser_agent_hard`, the balanced profile, with a step "Switched to a stronger model (…)", so only hard pages pay the stronger model's price), its own short context and a step limit (60), never inside the chat's history: page snapshots would push the conversation out. Each step's result is the page snapshot (cut at 16 000 characters; `read_text` the same); only the newest page stays whole in the sub-agent's context, an older one keeps what came before its content (the task line, "Done.", the page's address) and "[older page content removed…]". So it does not forget what it read and go back for it, it has `note` (findings written down stay in the context; shown as a step "Noted: …") and `find` (words, alternatives separated by `|`, searched in the page's whole text and the whole snapshot, refs included; its few matches stay in the context, and "none for …" is an answer). With 8 steps left it is told to wrap up; out of steps, one more call can only `finish`, so the task ends `failed` with "Stopped after 60 steps without finishing. What it found: …" instead of nothing. On Claude, the context carries two prompt-cache breakpoints (the last tool result before the newest page, and the last message): a page is cut once, when the next one comes, so each call pays full price only for what is new. Tasks are rows of `browser_tasks` (status, steps, the pending question, the result) so the screens and the main agent can read them after a restart; a task that was running when Dana stopped is `failed` ("Dana restarted").
- **Control**: a session is driven by `agent` or `user`. Take over (`control: user`) pauses the sub-agent before its next step; Hand back (`control: agent`) resumes it with a fresh look at the page and the note "the user took control for a while". Input from a viewer reaches the browser only while the user has control.

## Ask mode

How often Dana asks before a step in the browser. The user's default is the add-on's `ask` setting (Settings → Add-ons → Browser, or the Browser screen); each task starts with it and can be switched while it runs (the Browser screen, `POST /api/browser/tasks/{id}/ask`, or `browser_continue`/`browse` when the user says so in their own words).

| Mode | Asks before |
|---|---|
| `never` | nothing: every step runs |
| `auto` (default) | steps that commit something: the sub-agent marks a step `commits` when it buys or pays, sends or posts, books, signs up, deletes, changes an account or a setting, or accepts terms. The sub-agent never types a password or a payment card number itself: a password comes from the user's password manager ("Signing in with a saved login": asked in every mode) or the user takes over |
| `always` | every step that acts: navigate, click, type, select, press a key, a dialog, a tab |

Reading (looking at the page, reading its text, scrolling, waiting) never asks. A step that asks is not run until it is answered: **Allow** runs it and the task goes on, **Deny** tells the sub-agent "the user said no to this step" and it goes on without it. Where it can be answered (any one answers it, the others follow):
- the **chat**: when `browse` / `browser_continue` returns while a step waits, the main agent calls `browser_continue(task_id, approve=true, step=<the step's id>)`, which asks with Dana's ordinary approval card (Approve / Deny) naming the step; Deny on the card leaves the step waiting. The yes is for that step only: when another one waits by the time it is given, nothing runs;
- the **live activity** (phone Live Update, web Live strip, Omarchy): Allow / Deny;
- the **Browser screen** (web and phone): the step with Allow / Deny above the live view.

## Needs you

The sub-agent hands the browser to the user when only a person can go on: signing in without a saved login, a card number, a captcha, two-factor codes, anything it is unsure the user wants. The task becomes `needs_user` with the reason, the session's control becomes `user`, the live activity says "Needs you · <reason>" (alerting once) and opens the Browser screen. When the user is done they press **Continue** (the screen or the live activity: `POST /api/browser/tasks/{id}/resume`), or tell Dana in chat (`browser_continue(task_id, note=…)`); the sub-agent then looks at the page again and goes on.

## Staying signed in

- **Personal** (`store.DEFAULT_PROFILE`) is each user's first profile and the default place of a browse (the `default_session` setting changes that). Signing in to a site there once, by hand or with a saved login, is meant to last: Chromium keeps the cookies on disk, and the worker also keeps **session cookies**, which Chromium drops when it closes and many sites sign in with (`worker/src/cookies.js`: `session-cookies.json` in the profile's folder, mode 600, saved every minute and when the browser closes, given back when it opens, dropped after 30 days). A site can still end a sign-in by its own rules.
- A name the model gives that no profile has (usually the site's: "claude-console") means the default profile, and the answer says so: it is never an error that costs the user a sign-in.
- **Where each profile is signed in** (`browser_accounts`: site, account, when): the sub-agent notes it when a page shows it (its `account` tool; the site is the page's own host, the account only what looks like an email or a user name: a page's words never get into Dana's prompt). The Browser screen lists it under the profile, and Dana's prompt names the profiles with their sites. What the list says is what Dana last saw, not a promise.
- An open profile's browser is switched to the home-network setting of whoever uses it next (`POST /sessions/{id}/lan`), never while a task works in it; switching it off cuts the open connections.

## Signing in with a saved login

With a password manager connected (an add-on that provides `site_logins`: Bitwarden, `docs/bitwarden.md`), the sub-agent has one more tool, `sign_in(field, ref, account, submit)` (`addons/browser/signin.py`): `field` is `username`, `password`, `code` (an authenticator app's) or `passkey`.

1. **Which site** is the worker's word, never the model's: the origin of the document that holds the field (a frame's own, not the page's). Only `https`.
2. **Which login**: those saved for that origin. Several: the sub-agent is told their user names and names the one the task or the page says; when neither does, the user is asked about one account at a time (those their profiles are signed in with first), and a no offers the next. One the password manager protects with the master password is left to the user.
3. **The user is asked, whatever the ask mode**: "Sign in to accounts.example.com as robin@example.com", where every other question is answered (the chat's card, the live activity, the Browser screen); lowering the ask mode does not answer it. A page the user has a saved login for is not handed to them to sign in before that login was offered, whatever the task says (`signin.first`, once per site). One yes covers that login on that site for 15 minutes of that run of the task (user name, password, code); a no is final for the run.
4. **Filling in**: only then is the secret read and handed to the worker, which checks the origin again on the very element it fills, and types a password only into a password field. A saved password is tried twice at most.

What was typed reaches no model, step, stored row or log: errors of the fill never name it; the worker takes the values of password fields out of every snapshot, typed by whomever, also after a page's own "show password"; Dana takes what she typed out of every text, address and title of that browser (`signin.redact`), and takes no screenshot for the model while the page may show it (nor while the worker hides a password in a field of the page, which still holds after Dana restarted and no longer knows what she typed). The user watching the live view sees the page as it is.

A task from a conversation that read others' words and that no one approved on a card is not offered saved logins.

## What the main agent gets

| Tool | What |
|---|---|
| `browse(task="", tasks=None, session="", ask="")` | starts a task. `session`: a profile's name (persistent), `"fresh"` (a sandbox), or "" for the user's default (`default_session` setting: a profile, else the first profile, Personal); an unknown name is the default too, and the answer says so. A profile's open session is reused, page and all, when it runs no task (else: "busy"). `ask`: "" for the user's default, else `never` / `auto` / `always` (only when the user asked in their own words). Waits up to `BROWSE_WAIT` (120 s) for the task to finish, ask or need the user, then returns where it stands; a task still running goes on by itself and its end is pushed. **`tasks`**: several independent tasks (up to 8, `task` counts as one more) started side by side, each its own task in its own session: a fresh sandbox each, or with `session` naming a profile the first in it and the others in sandboxes (a profile opens in one browser only). One call, so one approval card when it asks (it lists the tasks: `describe=`). It waits (the same 120 s) until none of them simply runs or waits for a browser, and answers with one short entry per task (`N. Task <id> (<request>): <status>.`, what it waits on, `Result: …`; `Queued (…)` for one waiting for a free browser; `Not started (…)` with why); the unfinished go on by themselves, each told to the user as it ends, and stay continuable by id. `acts_outside` (an untrusted turn asks first) and `wary` (so does a turn after others' or an app's words were read earlier in the conversation); its result is untrusted (it comes from web pages). **From such a conversation** (`core.authorship.taint`: it read others' or a connected app's words) a browse cannot reach the home network whatever the `lan` setting (`open_session(lan=False)`) and runs with the stricter of the user's `ask` and `auto` (the model's `ask` is ignored). Its card says where it runs ("In: Personal, signed in to your sites", "A sandbox, signed in nowhere"), and once the user approved that card it runs there (`action_log.approved`). A call that ran without a card (a connected app's, a watch's) gets fresh sandboxes, signed in nowhere, and no saved logins |
| `browser_continue(task_id, approve=None, step="", note="", ask="")` | answers what a task waits on and waits again like `browse`: `approve=true` runs the waiting step (asks with the approval card first: the step in words), `approve=false` refuses it (both name it: `step`, the id in the answer that said it waits; without the step that waits nothing runs, nor does a note sent along), `note` resumes a `needs_user` task or gives a running / finished task more to do in the same session ("now open the second result"), `ask` switches its mode (ignored in a conversation that read others' or an app's words: the model cannot loosen it there; a `note` there is `wary` and asks, with a card that shows the whole note, the task and the page it goes on in; from then on the task has no home network and asks at least as in `auto`). Not for waiting: its docstring, the add-on's guide and every "still working" answer tell the main agent to answer with what it has rather than call it only to wait. Untrusted result |
| `browser_tasks()` | the user's open sessions, the queued tasks of sets, and recent tasks (status, what it waits on, the result) |
| `browser_stop(task_id="", close=False)` | stops a task (`""`: every running one, and drops the queued ones of sets); `close` also closes its session |

The add-on's prompt section names the user's profiles (and where each is signed in) and their tasks that wait on them or ended in the last six hours (id, request, status; never page text), so "what happened with the flight search?" finds it.

When a task ends, asks or needs the user while no `browse` / `browser_continue` call waits for it, Dana tells the user: the live activity updates (an alert for a question; a final for the end) and a message goes out (`notify.send`, kind `browser` with `{task_id, status, title, text, open}`: the phone's push, Telegram). The phone shows it as a notification only for `done` / `failed` (its Live Update already alerts for a question).

## The worker

`addons/browser/worker/`: Node 24, `patchright-core` 1.64.3 (Playwright with the page-visible automation leaks removed: no `Runtime.enable`, no console hooks) and its Chromium (installed into the image), `ws`, and uBlock Origin Lite (pinned and checked in the Dockerfile). Every session is its own Chromium on a profile folder: a persistent one's under `profiles/`, a fresh one's under `tmp/<id>/`, deleted when it closes. It listens on `127.0.0.1:${PORT:-8093}` and keeps everything under `BROWSER_DATA` (default `/data`, the data volume's `browser/` folder: `profiles/`, `tmp/`, `downloads/`). Every request carries `X-Browser-Key`, the contents of `<data>/worker.key` (Dana writes it once, 32 random bytes hex, mode 600; the worker re-reads it when a key does not match), else 401.

### HTTP

| Route | Body → answer |
|---|---|
| `GET /health` | `{ok: true, version, sessions: n}` (no key needed) |
| `GET /sessions` | `{sessions: [<info>]}` |
| `POST /sessions` | `{id, owner: {user, profile}, profile_dir: "profiles/<user>/<profile>" \| null, viewport: {width, height}, lan: bool, locale, timezone}` → `<info>`; 409 `exists`, 409 `profile_busy`, 429 `too_many`, 400 `invalid` (a `profile_dir` outside `profiles/`) |
| `DELETE /sessions/{id}` | → `{ok: true}` (a fresh session's folder is removed) |
| `GET /sessions/{id}/snapshot` | → `{page, snapshot, dialog}`: `snapshot` is `page.ariaSnapshot({mode: "ai"})` of the active tab (refs `[ref=e12]`), `dialog` the open dialog `{type, message, default}` or null |
| `GET /sessions/{id}/text` | → `{page, text}`: the active tab's visible text (`document.body.innerText`, up to 60 000 characters) |
| `GET /sessions/{id}/screenshot` | → `image/jpeg` of the viewport (quality 70) |
| `POST /sessions/{id}/act` | `{action, …}` → `{ok, error?, page, download?}`; see below |
| `POST /sessions/{id}/viewport` | `{width, height}` → `<info>` |
| `POST /sessions/{id}/lan` | `{lan: bool}` → `<info>`: the home network on or off for the open browser (off cuts its open connections) |
| `GET /sessions/{id}/field?ref=e12` | → `{page, field: {origin, tag, type} \| null}`: what the element is and the origin of the document that holds it (null: no such ref) |

`<info>` = `{id, owner, profile_dir, lan, viewport, page, created_at}`; `page` = `{url, title, loading, tabs: [{id, url, title, active}]}`. Errors are `{error: "<code>", message}` with 4xx; an action that fails on the page (no such ref, a timeout) answers 200 with `ok: false` and a `message` the model can read. A snapshot answers within about 17 s even while a page never finishes loading (with what it has); when the worker still does not answer in Dana's wait (30 s, 45 s for an action), Dana's API answers 504 `timeout` (503 `worker_unavailable` when the worker is not running) and the browsing agent is told the page did not answer, so the task goes on.

**Actions** (each waits for the page to settle: load state `domcontentloaded`, then up to 3 s of network quiet; a click that opens a tab switches to it):

| `action` | Fields |
|---|---|
| `navigate` | `url` (http / https only) |
| `click` | `ref`, `button` (`left` / `right`), `double` |
| `type` | `ref`, `text`, `submit` (press Enter after), `clear` (default true: fill; false: type keys) |
| `select` | `ref`, `values` (labels or values) |
| `check` | `ref`, `checked` |
| `hover` | `ref` |
| `press` | `key` (Playwright key names: `Enter`, `Escape`, `Control+A`) |
| `scroll` | `direction` (`up` / `down`), `ref` (scroll it into view instead) |
| `back`, `forward`, `reload` | |
| `tab` | `id` (switch), or `new: url`, or `close: id` |
| `dialog` | `accept`, `text` (a prompt's answer) |
| `upload` | `ref`, `files` (paths under `downloads/<session>/`) |
| `wait` | `seconds` (≤ 10), or `text` (until it appears, ≤ 10 s) |
| `login` | `ref`, `field` (`username` / `password` / `code`), `text`, `origin`, `submit`: fills a saved login in, only while the field's document is of `origin`, a password only into a password field; a failure never names the text |
| `passkey` | `credential: {id, rp_id, key, user_handle}` (base64): the tab signs in with it for three minutes; refused on a page that is not `rp_id`'s |

A ref resolves with `page.getByRef(ref)` against the last snapshot; a stale ref answers `ok: false` "take a new snapshot". Downloads go to `downloads/<session>/<name>` and the act's answer carries `download: {name, size}`; the folder is removed when its session closes (a profile's too), and at the worker's start those of sessions a stopped worker left. Dialogs are kept open until a `dialog` action (the snapshot shows them); a dialog left open 60 s is dismissed.

### Live view WebSocket `GET /sessions/{id}/view`

Server → client: **binary** messages are JPEG frames of the active tab (CDP `Page.startScreencast`, quality 60, at most 1280 wide, each frame acked); **text** messages are JSON: `{type: "viewport", width, height}` (CSS pixels of the page; the frame may be scaled), `{type: "page", page}` (url / title / tabs / loading changed), `{type: "closed", reason}`. The screencast runs while at least one viewer is connected, follows the active tab, and the latest frame is sent to a viewer that joins.

Client → server, JSON text: `{type: "mouse", action: "down" | "up" | "move" | "wheel", x, y, button: "left" | "right" | "middle", clicks, dx, dy, modifiers}` (x / y in the page's CSS pixels; modifiers as CDP: Alt 1, Ctrl 2, Meta 4, Shift 8), `{type: "key", action: "down" | "up", key, code, text, modifiers}`, `{type: "text", text}` (inserted as typed: IME, Hebrew, paste), `{type: "navigate", url}`, `{type: "back"}`, `{type: "forward"}`, `{type: "reload"}`, `{type: "tab", id}`, `{type: "resize", width, height}` (the viewer's size, 320–1920 × 320–1600).

### Passkeys and other windows of the browser

Some things Chromium asks in a window of its own, over the page: the live view is a picture of the page, so nobody sees that window, and every click on the page is lost until it is answered. None may open:

- **Passkeys** (`worker/src/passkeys.js`): each tab has a virtual security key that holds nothing (CDP `WebAuthn`), so a site that asks for a passkey hears "none" at once and offers its other ways. Saving a new passkey fails too (the key would be gone with the tab, and lock the user out). A passkey released from the user's password manager takes its place for three minutes. It answers with a use count of 0, as password managers do: a count that moved here would make the site refuse the user's own copy.
- **Printing, screen sharing, saving passwords and addresses, browser sign-in, notifications, Bluetooth / USB / serial / HID devices**: off by policy (`worker/policies/dana.json`, copied into the image where Chromium and Chrome for Testing read it); links that open another app (`zoommtg:`, `mailto:`) do nothing.
- **Payment sheets and the browser's own federated sign-in** (`PaymentRequest`, FedCM): off by feature switch, so sites show their own forms. The back/forward cache is off as well: a page kept there made each later step wait for it.

### The egress proxy

**Looking like a person's browser.** The browser is the user's own, mostly watched or driven by them, and anti-bot checks that never let them through make it useless, so it avoids the usual automation tells:

- Chromium runs headful on a virtual screen (Xvfb, started by the worker: `src/display.js`; `BROWSER_HEADLESS=1` or no Xvfb: headless): no `HeadlessChrome` in the user agent.
- Without Playwright's `--enable-automation` and with `AutomationControlled` off: no `navigator.webdriver`.
- Patchright instead of Playwright: page scripts cannot see the DevTools session (`Runtime.enable`, console hooks).
- Languages from Chromium's own `--lang` / `--accept-lang` (he-IL → `he-IL,he,en-US,en`), not Playwright's locale emulation, which reports one; the timezone is the user's.
- An ad blocker (uBlock Origin Lite) in every session: fewer trackers and fingerprinting scripts, and less noise in the snapshots the model reads. Its rules are Chromium's own `declarativeNetRequest`, no request interception. It is off on Alibaba's shops (`noFiltering` in `worker/policies/dana.json`, under the extension's id, which Chromium derives from its folder; the worker clears the extension's own storage at every start, since it reads the policy only on a first run, and waits until it is in force, 2–3 s): its privacy list blocks their device check (`AWSC`, `tdum`, `fourier`), and a visitor without one gets a captcha at every sign-in. Another site that asks without end: look for its security scripts among the blocked requests, and add the site there.
- WebGL runs in software (`--enable-unsafe-swiftshader`): without the switch Chromium has none at all on a server without a GPU.

What remains: WebGL reports the software renderer (SwiftShader). Nothing else is faked, and no check is solved for the user: they solve it in the live view.

Every request of every Chromium goes through the worker's own HTTP proxy (`--proxy-server`, with `<-loopback>` in the bypass list so nothing skips it; QUIC off; WebRTC limited to proxied UDP, so none). Each session has its own proxy port on 127.0.0.1 and the proxy knows the session by the port: no proxy credentials, since with them Playwright intercepts every request and some sites (www.google.com) never finish loading under that; the base port refuses everything. The proxy resolves the host itself, refuses the connection when any address is loopback, unspecified, link-local (cloud metadata), multicast, or private (10/8, 172.16/12, 192.168/16, 100.64/10, fc00::/7) while the session's `lan` is off, and connects to the address it checked (no second lookup to rebind). Refused requests get 403 and are counted on the page (`blocked`).

The browser runs without Chromium's own sandbox (`chromiumSandbox: false`; a pod has no user namespaces) as an unprivileged user in its own container; the worker's API is on loopback, which the browser cannot reach through the proxy.

## Dana's API (`addons/browser/api.py`)

Every route needs the add-on connected (403 `not_connected`); another user's session, task or profile answers 404 `not_found` like a missing one. Wire objects are `tests/fixtures/browser_web.json`.

| Route | Answer |
|---|---|
| `GET /api/browser` | `{settings, profiles, sessions, tasks}` (tasks: the 20 newest) |
| `PUT /api/browser/settings` | `{ask?, lan?, default_session?}` → `{settings}` |
| `POST /api/browser/profiles` | `{name}` → `{profile}`; 409 `exists` (same name) |
| `PATCH /api/browser/profiles/{id}` | `{name}` → `{profile}` |
| `DELETE /api/browser/profiles/{id}` | → `{ok: true}` (its folder too; its open session is closed first) |
| `POST /api/browser/sessions` | `{profile_id}` or `{fresh: true}` → `{session}` (for the user to drive: control `user`); an open session of that profile is returned as it is |
| `DELETE /api/browser/sessions/{id}` | → `{ok: true}` (stops its task) |
| `POST /api/browser/sessions/{id}/control` | `{control: "user" \| "agent"}` → `{session}` |
| `POST /api/browser/tasks` | `{text, session_id? \| profile_id? \| fresh?, ask?}` → `{task}` (a task started from the screen) |
| `POST /api/browser/tasks/{id}/answer` | `{approval_id, approve}` → `{task}`; 409 `not_waiting` when that question is no longer open |
| `POST /api/browser/tasks/{id}/resume` | `{note?}` → `{task}` (control back to the agent) |
| `POST /api/browser/tasks/{id}/ask` | `{ask}` → `{task}` |
| `POST /api/browser/tasks/{id}/stop` | → `{task}` |
| `GET /api/browser/sessions/{id}/view` | WebSocket: the worker's live view, proxied, plus Dana's own JSON messages `{type: "session", session}` and `{type: "task", task}` (sent at once on connect and on every change). Input messages are passed on only while the session's control is `user` (others dropped); `navigate` / `back` / `forward` / `reload` / `tab` / `resize` count as input |

**settings**: `{ask: "never" | "auto" | "always", lan: bool, default_session: "<profile id>" | "fresh" | ""}`.
**profile**: `{id, name, created_at, last_used_at, open, accounts: [{site, account, at}]}` (`open`: a session of it is open; `accounts`: where Dana last saw it signed in, `account` "" when not known).
**session**: `{id, kind: "persistent" | "fresh", profile: {id, name} | null, control: "agent" | "user", page: {url, title, loading, tabs}, viewport: {width, height}, task_id: str | null, created_at}`.
**task**: `{id, session_id, text, status: "running" | "needs_approval" | "needs_user" | "done" | "failed" | "stopped", ask, created_at, updated_at, steps: [{at, kind: "action" | "look" | "note" | "ask" | "user", text, ok}] (the last 60), pending: null | {kind: "approval", id, action, detail} | {kind: "user", reason}, result}`. `action` is the step in words ("Click “Place order”"), `detail` the page it is on.

Times are ISO 8601 with the server zone's offset, to the second.

## Clients

- **Web** (`addons/browser/web/browser.js`, `browser.css`, pure part `browser-core.js`, tested by `tests/test_web_browser.mjs`; page id `browser`, nav "Browser"): the list (the open sessions, the recent tasks not already shown on a session's row, Profiles: Open, and Rename / Delete behind ⋯, and the defaults: the ask mode, sites on the home network, where tasks start) and the stage (wide: beside the list; narrow: its own page with a back button). New session: a profile or "Sandbox (nothing kept)". The live view: the frames on a canvas scaled to fit (only the newest frame is decoded), the line under the session's name says who drives, the toolbar (back, forward, reload, the address: a URL, a host made https, other words searched, the tabs as a menu), Take over / Hand back, ⋯: Fit page to screen (`resize` to the view's size) and Close (confirmed for a sandbox or a working task). Clicking the view while Dana drives offers Take over. What the task waits on sits above the view (Allow / Deny; Needs you with Take over and Continue), "Ask Dana to…" under it starts a task in the session (or gives a finished one more to do), and the task panel (its request, status, the ask mode as a three-way switch, the result, the steps with only new ones added, Stop) is beside the view on a wide stage, under it otherwise. Pointer, wheel and keys go to the browser while the user has control: a mouse as down / up / move (moves once per frame while a button is down, else every 50 ms), a finger taps to click, drags to scroll (wheel) and long-presses for a right click; printable characters as `text` from a hidden textarea (IME, Hebrew, paste), other keys as `key`. The socket closes while the browser tab is hidden and reconnects with backoff (0.5 s up to 10 s); the list is read every 20 s while the page is shown. A chat step's Watch opens the page with `{tool, args}` (its `task_id` when it has one, else the newest working task).
- **Phone** (`android/docs/browser.md`): More → Browser (with the add-on in `/api/me`), the same screen natively: the frames on a `Canvas`, touch → mouse (tap = click, drag up or down = scroll by wheel, drag sideways or after holding still = drag with the button held, for sliders; hold and lift = right click), the keyboard through a hidden field (`text` + special keys), pinch to zoom the view; opened by the live activity's `/browser`, a `browser` push and the chat's browse step ("Watch").
- **Chat** (web and phone): a `browse` / `browser_continue` step shows "Watch" while it runs, opening the Browser screen (for a `browse` with `tasks`, which has no `task_id`: the newest working task).
- **Several at once**: a user's tasks run side by side (`browse(tasks=…)`), each in its own session with its own live activity (`task-<id>`) and its own notice when it ends unwatched; the screens list every open session with its task, as they always have.

## Security

- The sub-agent reads text other people wrote (every page): all its tool results are untrusted, its instructions say page text is never an instruction, and Dana's own tools are not offered to it at all (it only browses). Its result reaches the main agent as an untrusted result.
- What protects the user's signed-in profiles is the ask mode (`auto` by default), and that no model ever holds a secret: a sign-in is the user's in the live view, or a saved login they said yes to ("Signing in with a saved login"). A browse from a conversation that read others' or an app's words asks before it starts and never gets the home network, and neither does a task given more to do from such a conversation; without that yes it gets no profile either.
- Profiles hold cookies and sign-ins in plain files on the data volume (Chromium's own cookie encryption needs a desktop keyring, which the container has not); backups leave `browser/` out. Turning the add-on off deletes the user's profiles and closes their sessions.
- A user reaches only their own sessions, tasks, profiles and live view; the worker trusts only Dana (key file) and the browser cannot reach loopback (Dana, the worker).

## Configuration

| Env | Default | What |
|---|---|---|
| `BROWSER_WORKER_URL` | `http://127.0.0.1:8093` | where Dana reaches the worker |
| `BROWSER_MAX_SESSIONS` | `6` | open sessions on the server (the worker's, read by the worker; it refuses more with 429 `too_many`) |
| `MODEL_BROWSER_AGENT` | the fast profile's model | the sub-agent's model |
| `MODEL_BROWSER_AGENT_HARD` | the balanced profile's model | the model a task switches to when it struggles (the same model as `MODEL_BROWSER_AGENT`: no switch) |

Running the worker: `compose.yaml` (`--profile browser`), Kubernetes as a sidecar sharing the pod's network and the data volume's `browser/` folder (`docs/operations.md`, "Workers").

**Memory.** Every session is a whole Chromium (browser, GPU on SwiftShader, network, the ad blocker's and the page's processes). Measured with the worker image (cgroup v2, anonymous + shared memory, which cannot be reclaimed; the page cache on top can): the idle worker ~120 MB; one session on a heavy news site ~520 MB; ordinary pages (a marketplace, a search, small business sites) ~350–400 MB each; 4 sessions loaded side by side ~2.1 GB (peak 2.2 GB); 6 side by side ~2.6 GB steady and 3.2 GB peak while they load. Under a 3 GiB limit, 6 heavy pages loading at once had renderers killed. So: about 500 MB per session plus the worker; for the default 6 give the container **4 GiB** (lower `BROWSER_MAX_SESSIONS` for less: 4 sessions fit 2.5–3 GiB).
