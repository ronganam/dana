# The web design system

The web UI (`static/`, the addons' `web/` pages and widgets, and the tablets' and TVs' dashboards) follows
**`../../docs/design.md`**, Dana's one design language for every surface: the colours of the moment (six tones, light by day and
dark at night), Figtree for everything, one accent and one filled action per region, a warm role for "needs you", joined rows in groups, no eyebrows. design.md wins when this page
and it disagree; this page says where the web keeps each piece and which class to use.

**Not this** (design.md §6, enforced by the sweep tests and review): no uppercase or letter-spaced labels
(eyebrows, "NEEDS YOU · 3"), no monospace outside code and logs, no serif, no outlined cards, no chips that are not
filters, no centred empty screens with big italic words.

## Tokens (`static/styles.css`, section 1)

Roles, defined for dark and light in `styles.css` (violet, what a page has without a tone) and again per tone in
`static/tones.css`. `static/tone.js`, the first script of every page, sets both on `<html>` before the first paint: `data-tone` (what the
server said last, `danaTone(line.moment.tone)`, for an hour and a half; then the clock's) and `data-theme` from
`localStorage.dana_theme` (`day`, the default: light, dark at night; `system`, `dark`, `light`; `danaTheme.set`, Settings → Theme
& display). Never write a tone's colour in a screen: use the roles. Colours with an alpha use `rgb(var(--x-rgb) / a)`.

| token | role |
|---|---|
| `--canvas` | the page (dark `#14101C`, light `#F7F4FC`); also `theme-color` |
| `--surface`, `--surface-high`, `--surface-highest` | a group's rows, a menu / dialog / input, a pressed or quiet badge |
| `--ink`, `--ink-soft`, `--mute` | text, supporting text, the faintest text (never for body) |
| `--hairline`, `--outline` | a divider inside a surface, an input's bottom line / a chip's outline |
| `--accent` (`--accent-rgb`), `--accent-tint`, `--accent-container` / `--on-accent-container` | violet: current place, selection, focus, links; tonal buttons and the nav pill |
| `--filled` (gradient `--filled-start` → `--filled-end`), `--on-filled` | the one filled button of a region |
| `--warm` (`--warm-rgb`), `--warm-surface`, `--warm-surface-high` | needs you, late, an approval card |
| `--error`, `--done` | failure / destructive, done |
| `--inverse-surface`, `--on-inverse`, `--inverse-accent` | snackbars (Undo in the inverse accent) |
| `--tone-sky`, `-sun`, `-back`, `-front`, `-on`, `-accent`, `-eye`; `--mark` / `--on-mark` | what the Day's scene is drawn with; a block of the track |
| `--scrim`, `--code-well`, `--focus-ring` | dialogs' scrim, code blocks, the keyboard focus ring |
| `--sage`, `--teal`, `--sky`, `--amber`, `--plum`, `--rose` (each `-rgb`, `-tint`, `-text`) | the named hues, for categories (a calendar, a group, a kind of card) only |

**Older names stay as aliases** so addon CSS written against them keeps working: `--ember*` is the warm role,
`--accent-gradient` the filled gradient, `--canvas-soft` / `--canvas-raised` the surfaces, `--body` / `--body-strong`
the soft inks, `--font-mono` / `--font-serif` / `--font-inter` all resolve to the sans stack. New code uses the role
names.

Radii `--r-8 / 12 / 16 / 24 / 28` (a group is 24 outside and 8 inside, `--radius-group` / `--radius-inner`; dialogs
and the chat pane 28); touch `--tap` 44 px; layout `--rail-width` 88, `--navbar-height` 72, `--dock-height`, `--bottomnav-height` (what a
screen keeps free at its foot: the bar and the dock), `--chat-pane-width` 400.

## Type

Figtree (variable, Latin and Latin-ext) and Noto Sans Hebrew, self-hosted in `static/vendor/fonts/`
(`@font-face` at the top of `styles.css`, precached by `sw.js`, licences in `THIRD_PARTY.md`): no font CDN.
`--font-sans` is the one face; `--font-code` (a system monospace stack) is for code, JSON and logs only. Numbers
that line up use `font-variant-numeric: tabular-nums` (`.tabular`).

| role | size / weight | token / class |
|---|---|---|
| place title | 32 px phone, 36 px wide, 600, −0.75 px | `--fs-place`; `.top-bar-title` in a place header |
| page title | 22 / 500 | `--fs-page`; `.top-bar.page-header .top-bar-title` |
| section title | 18 / 600, sentence case | `--fs-section`; `.dn-section-title` (and the old `.dn-eyebrow`, restyled) |
| row title | 16 / 500 | `--fs-row`; `.dn-item-title` |
| body | 15 / 400 | the default |
| supporting | 14 / 400, `--ink-soft` | `--fs-support`; `.dn-item-sub`, `.dn-support`, `.top-bar-subtitle`, `.ibx-kicker` |
| label | 12–13 / 500 | `--fs-label`; badges, a chip's text |

## Components (`static/styles.css` §3, `static/kit.css`)

- **Place header** (`header.top-bar`): the title (`.top-bar-title`) with an optional supporting line under it
  (`.top-bar-title-group` / `.ibx-titles` holding `.top-bar-subtitle` / `.ibx-kicker`), the trailing actions in
  `.top-bar-actions`. Asking Dana is the dock's ("Navigation"), never a header button.
- **Page header** (a screen under another: Settings' pages, an admin screen, a detail): `header.top-bar.page-header`
  with a 48 px back button first (`button.dn-back`, an `arrow-left` icon, `aria-label`, `data-back="<screen>"` opens
  that screen) and the title at 22 / 500. A header whose first button holds an `arrow-left` icon gets the same look.
- **Section**: `.dn-section` > `.dn-section-head` (`.dn-section-title`, optional `.dn-section-meta`, `.warm` for a
  count that needs you) then its content.
- **Group of joined rows**: `.dn-group` > `.dn-item` (2 px gaps, 24 px outer and 8 px inner corners on `--surface`).
  A row: `.dn-item-lead` (40 px icon / avatar tile), `.dn-item-text` (`.dn-item-title` 16 / 500, `.dn-item-sub` one
  supporting line), one trailing element `.dn-item-trail` (a pill, a switch, a chevron, a value). Selected
  (`.selected`, `aria-current`, `aria-selected="true"`): an accent tint and a 3 px bar on the start edge. Rows built
  on `.dn-row` (the older row pieces) get the same surface.
- **Buttons**: `.btn-primary` filled gradient, a pill, at most one per region; `.btn-tonal` / `.btn-secondary`
  accent container; `.btn-text`; destructive `.btn-ghost-danger` / `.btn-primary.danger`; icon buttons `.icon-btn`
  (40 px, 44 on touch, always a `title`, `refreshIcons` copies it to `aria-label`); `.fab-btn`; a row's one visible
  action `.dn-pill` (tonal; `.solid` filled) and its overflow `.dn-overflow` (the "⋯" that opens `Dana.menu`).
- **Chips** (`.chip`, `.active`): filters only, 36 px, 44 px touch. A two- or three-way switch is a segmented
  control (`.dn-seg` > `.dn-seg-btn`, `aria-pressed`), e.g. Messages' List | Board.
- **Inputs** (`.dn-input`, `.settings-input`, `.form-control`, selects): `--surface-high`, no outline border, an
  inset bottom line that turns accent on focus; labels `.form-label`. Every input and textarea gets `dir="auto"`
  (`dana.js` adds it to inputs it did not draw).
- **Menus** (`.dn-menu`, `Dana.menu`): `--surface-high`, 16 px corners, popping in from the button.
- **Dialogs** (`.modal-overlay` > `.modal-content`, `.ibx-modal` > `.ibx-modal-card`): `--surface-high`, 28 px
  corners over the scrim; below 600 px they are bottom sheets (`styles.css`; `.ibx-modal`'s in `kit.css`).
- **Snackbars** (`.ibx-toast`, `.app-toast`, `showAppToast`): the inverse surface, an action (Undo) in the inverse
  accent, above the bottom bar on a phone. `showAppToast(text, {label, run}, sticky)`; `sticky` stays until its
  action is pressed (what went wrong).
- **Empty state** (`.dn-empty`, `.ibx-empty`): one sentence in `--ink-soft`, optionally one action. No big words.
- **Approval card** (`.dn-approval`: `-icon`, `-body`, `-q`, `-why`, `-quote`, `-facts`, `-acts`; drawn by
  `DanaCards.approvalHtml` on Now and in Chat): `--warm-surface`, the question, why, the exact words, the facts, the
  yes filled and the no as text ("Shared cards" below).
- **Settings card** (`.settings-card`, `.settings-card-title`): a surface with 24 px corners, one per Settings page.
- **Touch**: on a coarse pointer or below 840 px every button, chip and row is at least 44 px.

## Mixed direction (design.md §4)

The interface is English and left-to-right; user content may be Hebrew. Content a renderer writes gets
`dir="auto"` on its element (`Dana.text(el, s)` sets the text and `dir="auto"`; `api.text` in a page), and a name
inside an English sentence is isolated with `<bdi>` (`Dana.bdi(s)` returns the escaped markup). A row's text column
keeps the interface's left edge whatever the language (design.md §4, rule 3): a Hebrew title reads right to left
inside its line, but every row of a list shares one text edge (styles.css §3d). Inputs use `unicode-bidi: plaintext`. Layout uses logical
properties (`margin-inline-start`, `inset-inline-end`), so the shell also works under `dir="rtl"`.

## Navigation (`static/app-places.js`, `static/app-nav.js`)

The shell draws the navigation from **places**: the lead place Day (id `now`), then every addon page with a `Nav` (the main
places, in `Nav` order), and the core group (Settings). The shell names no addon page: which pages appear and in
what order comes from `GET /api/addons`. A navigation label is the screen's title (Messages, Reminders, Watching,
Calls, Calendar…).

- **Three places** (`docs/day.md`, "The places"): **Day · Messages · Library**. Until the user chooses, the bar holds
  the Day and the pages whose `Nav(..., primary=True)` asks for it (Messages); up to four can be pinned. Saved per
  browser in `Dana.store` under `dana_nav_places_v3_<user id>` (a JSON list of ids; unknown ids skipped; the key's
  number goes up when the defaults change). The ids stay `now`, the page's key and `more`, so links keep working.
- **Phone** (below 840 px): the bottom bar holds the places and **Library**, a core screen (`more`): one list of every
  other page by name, the add-ons' described screens among them (`/api/screens`), Settings last, and Edit. A name that
  does not explain itself has a few words under it (`Nav(..., text=)`, a screen's `description=`): what you find there,
  not how it works. Order: what the user runs (Reminders, Shopping, Money), what Dana does for them (Jobs 22,
  Watching 25, Open matters 27, Leave on time 28, What Dana noticed 29), then what she knows (People … How you write 61).
- **Wide**: the rail (88 px) holds the brand (opens the Day), the places, Library (a flyout beside the rail with the
  same rows), and Settings at its foot. A rail item is an icon in a 56 × 32 pill (accent container when current)
  over its label.
- **The dock** (`#ask-dock`, `paintDock`): "Ask Dana" and a microphone, one field at the foot of every screen but the
  conversation and the moments: above the bottom bar on a phone, at the foot of the main pane when wide and the
  conversation pane is hidden. It is a button shaped like the field: a tap opens the conversation with its composer
  focused (so the on-screen keyboard meets the real field, never the dock), the microphone starts a voice message.
  `body.dock-on` adds `--dock-height` to `--bottomnav-height`, so a screen's own padding already clears it. No
  header has its own Ask Dana.
- **Current place and badges**: the current place has the pill and `aria-current="page"`. A screen that is no place
  shows its owner as current (`placeOf`): an admin screen → Settings, a page without a `Nav` → its addon's first
  page with one (the Board → Messages). Messages' badge is `notifications.people` of `/api/now`: people waiting for an
  answer. Library has no number: a quiet dot while Settings has something to fix, whose row says how many.
- **Settings is a hub** (`#panel-settings`, `static/app-settings.js`): grouped rows — You (Profile & zones,
  Notifications, Hidden cards, Theme & display, Model), This Dana (Add-ons, Devices, Connected apps, Household, Usage, Backups, Needs attention,
  What Dana did, Debug, each shown to those who may), Screens and setup (the dashboard, the TV calendar, the setup
  wizard). A row opens its own page (`#settings/profile`, `#settings/notifications`, …) or screen (`#addons`,
  `#devices`, …), each with a page header back to Settings. The admin screens are out of the rail and Library.
- **Chat**: at 1200 px and wider the conversation is a persistent pane on the end side (`body.chat-pane-on`,
  `#panel-chat` positioned beside the current place; its hide button hides it and the dock brings it back, kept in
  `localStorage.dana_chat_pane`). Narrower, the dock opens the Chat screen. `#chat`
  still routes there; `window.danaSwitchTab`, `danaBack`, `danaOpenSession` and the hash routes (`#tasks`, `#board`…)
  keep working.
- **Edit** (Library's Edit, or the flyout's): the primary places in order with up / down / remove (the last stays),
  the others with add (disabled at four), and "Default places". Buttons only; focus stays on the row; a status
  line announces the change.

The pure part (places, defaults, a saved choice, what is under Library, the current place, its dot,
pin / unpin / move) is `static/app-places.js`.

## Add-on screens (`static/addon-screen.js`, `static/addon-screen.css`)

What an add-on describes as data (`screens.md`) drawn from the kit: the page header with its one filled button, joined
rows (`.dn-group` / `.dn-item`), tonal pills for a row's button, `.dn-seg` for a filter of up to four options, `.chip`
for a filter's switch, `.ibx-modal` for a question and for choosing. Its own classes are `.ads-*`. An add-on never
styles one.

## Shared cards (`static/app-cards-core.js`: `DanaCards`, `tests/test_web_cards.mjs`)

What the Day and Chat draw the same way:

- **The approval card** (`approvalView` → `approvalHtml`): from the server's `card` (`core/approval_text.py`:
  `question`, `body_label`, `body`, `facts`, `yes`, `no`). The question names the target (`dir="auto"`), one line of
  why ("Nothing goes out until you say so."; "Asking because the screen was shared." for an approval asked only
  because of untrusted content), the exact words on the raised warm surface (`.dn-approval-quote`), the facts (each
  part isolated in a `<bdi>`, so a phone number keeps its order beside Hebrew), then a filled `yes` and a text `no`.
  The request it answers is one muted line ("You asked: …"). Nothing about it hides behind ⋯ or a Review button.
  A long card (`approvalLong`: words and facts over 700 characters or 12 lines) shows them collapsed
  (`.dn-approval-long[data-collapsed]`, faded at the bottom) with the text button "Read all before answering";
  the yes button stays disabled until it is pressed (one document click handler opens it and remembers the card's
  id, so a redraw keeps it open). Only the yes, so read, approves; its request says so (`read: true`: Now, the chat, the Connected
  apps page; server/docs/connector.md, "Approve only on the card"). A card that cannot be approved now (`noYes`: every
  connected app paused) draws no yes at all, never a dead one.
- **The step line** (`stepLine`, `stepPhrases`): a tool call in words: present tense while it runs ("Checking the
  calendar…"), past when done ("Checked the calendar"), and on `ok: false` "Couldn't <do it>" with the server's
  `error` sentence under it, in the error colour, never a success verb. Brand names keep their case (WhatsApp).
  `stepsSummary` folds a run of steps to one line.
- **Receipts** (`receiptLabel`): an undo entry's label, sentence-cased, with Undo.
- **Starters** (`suggestions`): three things to start an empty conversation with, from the add-ons the user has
  ("Turn off the lights" only with Home Assistant, "Remind me…" fills the composer instead of sending).

## Day (`static/app-now.js`, `static/app-day.js`, `static/app-now-core.js`)

The screen the app opens on (`/`, `/#now`), drawn only from `GET /api/now` (`docs/now.md`): its `line` says what and in which order
(`docs/day.md`, "On screen"), its cards render from their fields and blocks, so an addon's own cards (any `kind`) need
nothing here. `DanaNow.lineView` resolves the line to the cards; a server without a `line` gives the same screen from
`items`, `quiet` and `day` (`olderLine`).

- **Files**: `app-now-core.js` is pure (`trackLayout`, `perHour`, `momentOf`, `pageOf`, `placeAt`, …); `app-day.js` draws the scene, the
  needs row, the track, the quiet lines and the pages of what stands on the track; `app-now.js` keeps the state, the cards and the actions.
- **The hero** (`#day-hero`): the scene as one SVG for its width (`dayScene`: under 480, up to 700, wider), the date
  ("Updated 2 min ago" when a refresh failed), the sentence. A tap opens the sentence's card or block.
- **The track** (`#day-track`): positions from `DanaNow.trackLayout`, in px: an hour is 34 to 68 px, as tall as the room allows and the same all
  day; a line of words is 28 px, pushed down when the one above is in its way, its wire bent. Tested to scale in `tests/test_web_now.mjs`.
- **Panes**: from 720 px of room (`DAY_WIDE`, a `ResizeObserver` on the screen, so the conversation beside it counts) `data-wide` puts
  the page beside the day, each scrolling by itself; narrower, an open page takes the day's place with a back button (Escape too),
  and the focus returns to the row that opened it.
- **Pages**: one `[data-body]` per quiet line (`needs`, `wait`, `going`, `earlier`, `tomorrow`, `anytime`, `someday`, `home`) and `own` for a block or a
  free time (`trackPageHtml`); `dayOpen(page)`.
- **A prepared answer** (`static/app-draft.js`, a `draft` block: `docs/now.md`): `DanaDraft.html(block)` draws it on
  a card and on the Open loops page (`api.draft`), shows what the user has that day and what is missing, keeps what the user typed by question whatever is redrawn around
  it, sends, and tells the host with the document's `dana:draft` event. A card that has one comes with its details
  open. While the user types in it, a refresh that did not change it leaves the card alone.
- **Dana suggests** (`static/app-ideas.js`, `static/ideas.css`, `line.ideas`: `docs/looks.md`): one row after what needs the user (`#day-suggests`: the
  first idea, "+2", a dot while one is new), the strong one (`lead`) and the default second pane when nothing needs them. Its page (`ideas`) has an
  address, `/ideas` and `/ideas/<id>`, over the day's, so Back returns; `openScreen("ideas", id)` opens it, the Library lists it. One idea open: title 20,
  why, sources and time in one quiet line, `page` in Markdown (about 8 lines, then "Read all"), the step (the field of a message, or every call with
  its facts), one filled button, then Ask Dana, Later, No; without a step a tonal Done. What was typed, picked and answered is kept by idea while the day is
  read again; an answered one stays as one line with Undo (after a "no" the reasons) until a later reading, and the next opens. Under them, when the
  user opened the page: Put off, Before, when she looked, Look now. `DanaIdeas.briefing(el, ideas)` draws them in the briefing.
- **Needs you**: approvals first and whole: the shared approval
  card, answered in place (`approvalOf`, `jobApprovalOf`, the held calls). Then `first`: one card open
  (`DanaNow.autoOpen`: the first that is no approval, until it is gone), the others one line each that opens in place.
  **Can wait** has `rest` and `quiet` with "Dismiss all suggestions".
- **Going on**: the live activities (`static/app-live.js`, `docs/live.md`: tones are the `--tone-*` tokens) and the active jobs
  (`docs/jobs.md`; `DanaNow.jobsView`, at most 5, then "All jobs · N"; not one whose card asks).
- **Earlier**: the entries with their note and Undo ("Not done" on what the user finished), `POST /api/undo/{id}`.
- **A card** (`cardEl`): the 32 px lead (the kind's glyph on its hue's tint, or a notification's app icon), the title;
  open: one supporting line (`source` · `why`, each part isolated), the primary as the pill, two more as text buttons
  (`sideActs`), the rest in "⋯" (Reply on phone, Show details, Fewer like this). The details (every block type of
  `docs/now.md`) open in place.
- **Home** (`home` of the payload; `homeView`): the pinned controls as tiles on their own page:
  on = the accent container, a climate shows its temperature. A tap toggles optimistically
  (`POST /api/ha/pinned/toggle`) with a snackbar receipt (no Undo); a failure puts the tile back with "Couldn't
  switch". `reachable: false` fades every tile with one line why. "Edit": a checklist (`GET /api/ha/states`), Save
  (`PUT /api/ha/pinned`) or "Use the defaults" (`entity_ids: null`).
- **An item**: its supporting line starts with "Dana" when she does it by herself. A tap opens its `ref`
  (`DanaNow.refTarget`; an `event` opens the Calendar); one that nothing opens is plain text.
- **Not here**: Dana's own setup (Settings, with its count; a dot on Library) and the hidden cards (Settings → Hidden
  cards, `#settings/hidden`: Bring back / Show all, both with Undo).
- **Acting**: optimistic: the row completes and collapses (`Dana.motion.complete`), the answer's `message` shows in a
  snackbar with Undo when it has an `undo_id`; an error puts the card back with the message on it. Client actions
  (`reply`, `open`, a check's fix) as in `docs/now.md`. A page says what it opens with `Dana.panel({opens: [...]})`;
  the shell finds it with `panelOpening(type)`.
- **Demo banner** (`static/demo.js`): on the accent container, one sentence, "View it" tonal and "Remove" as text.
- **Freshness**: refreshed on open, focus, visibility and every 60 s while shown. A part is redrawn only when it
  changed; what the user opened stays open and the focus stays where it was (`nowFill`, `data-k`).
- **Keyboard**: j / k move between cards, Enter = the primary (opens a folded card), m = the menu, e = the details.

The pure part is `DanaNow` in `static/app-now-core.js` (`tests/test_web_now.mjs`, from the shared
`tests/fixtures/day_web.json`); the live rows' is `DanaLive` (`tests/test_web_live.mjs`).

## Moments (`static/moments.js`, `static/moments-core.js`, `static/moments.css`)

The morning briefing (`static/briefing.js`) and the weekly review (`static/review.js`) are **moments**, not
places: core screens (`briefing`, `review`) drawn full screen over everything, the rail, the bottom bar and the
conversation pane included (`.screen-panel.moment`, fixed, under menus, snackbars and dialogs). A quiet bar holds
the moment's name, a "⋯" and the ✕; ✕ or Esc goes back to the screen before (`danaBack`, never to another moment).
Each has its own hash while open — `#briefing`, `#briefing/evening`, `#review` — which is what the pushes open
(`core/webpush.py`; a click while Dana is open is routed by `notifications.js`) and what a link or a `hashchange`
opens. At most one filled action each.

- **Both**: a kicker line, Dana's headline in display type over the full width, then joined rows (`DanaMomentKit.row`
  / `fold` / `section`): a plain icon, the words, one action; the whole row opens what it is about. From 1000 px two
  columns, narrower one.
- **Morning briefing** (`GET /api/briefing/today`, both editions; opens on the evening's once it is made, the morning's
  rows read again with `&live=1`): the headline over the weather in one line (rain from 20%). **What matters today**:
  Dana's points, each with the icon of what it is about (`about`) and its action; a point about the day or the weather,
  which the page draws anyway, comes last, and one column shows four before "Show N more". **Today**: all-day titles,
  then a time line with the time now, the free stretches of an hour or more, the next event in the accent, and what is
  over folded into "N earlier". **Needs you**: jobs, watches waiting for an OK, reminders due, open loops, unusual
  charges (five before "Show N more"), the loops and notifications it doesn't list. **Can wait**: the rest, one row per
  kind that unfolds. Nothing is listed twice: an item a point is about isn't below. Done on a reminder or a loop
  finishes it and the row stays with Undo; what was finished elsewhere says "Dealt with". Wide: the day | the rest.
  Ask Dana in the bar; "⋯": the other edition, Make it again. None yet: "Make today's briefing" (`?generate=1`). The Day
  draws a row for it at the top of its Now block from the payload's `briefing` (`docs/now.md`).
- **Weekly review** (`docs/people.md`, "Weekly review"): **Needs your OK**, a question per proposal marked `ask` (a
  deletion, a saving, a target), off until its yes; **Dana will**, the rest by what happens to it, one row per verb
  ("Give 3 reminders new dates", or the thing itself when there is one) that unfolds into its items, each with its
  change as one control (a menu of its actions; dated ones open the date picker, a group move the groups); what stays
  as it is; **Your week** (finished, spending against a usual week) and **Next week** (a bar per day, its events under
  it). The one filled button sits under everything and says deletions apart ("Apply 11 changes and 1 deletion"). Wide:
  the questions and the week | what Dana will do. Then the finished page (each change in the past tense with its Undo,
  what was already dealt with or couldn't be made first) or "Make one now".

Rows in a moment keep the interface's left edge whatever their language (design.md §4). The pure part (routes, the
briefing's plan, the review's plan, labels, picks and receipts) is `DanaMoments`.

## Chat (`static/app-chat.js`, `static/app-stream.js`, `static/app-thread.js`, `static/app-voice.js`)

The shared conversation, as its own screen (`#chat`) and, from 1200 px, as the pane beside every place.

- **Header**: "Dana" on its screen, "Conversation" in the pane; under it which chat is open, in words ("Shared with
  your devices", a chat's title; never a session id), then what the conversation has cost so far as a quiet amount
  (`#chat-cost`, "· $0.84", tabular figures; the state's `cost`, the shared one's current topic; hidden until
  something was spent). Hover says it in a sentence ("This topic has cost $3.75: Browsing for you $2.75, Chat
  $1.00"); a tap opens the breakdown in a `Dana.menu` with See all usage. In the pane, where the line under the title
  is left out, the amount alone (docs/usage.md, "Per conversation"). One overflow (`#btn-chat-more`, `Dana.menu`): New topic (the
  shared conversation) and New chat, the model (a check on the one in use), the voice calls' model, start or end a
  voice call. No selects or labelled buttons in the header.
- **Chats** (the history button): New chat (tonal), the shared conversation as its own group (its line warm when it
  needs you), "Other chats" as one group of joined rows: every conversation from any device (`GET
  /api/conversations`: the phone's, Telegram's, Raycast's, a watch rule's runs, chats opened from an item), newest
  first, 30 at a time with Show more. A row: the source's icon in a tonal circle, the title, one line (what it waits
  for in warm: the approval in its card's words, the choice, the step limit; else "Working…" or its latest words)
  and "source · when" (`conversationRow`, static/app-thread.js); delete on hover, always on touch. Any of them
  opens and continues here. A drawer on a phone and in the pane.
- **Bubbles**: yours on the violet container, Dana's on a tonal surface (one step higher in the pane), `dir="auto"`
  on the bubble and every Markdown block. Copy / Read aloud as quiet text buttons under a reply.
- **Steps**: each tool call is a step line (shared cards, above) with a check, a spinner or the error icon; steps in
  a row form one quiet group. A failed step has Retry (sends "Try again."); the chevron shows what it was asked and
  answered. A waiting approval is the shared approval card, the same as Now's (from `approval_required`'s `card`
  and `reason`, or a loaded session's `pending_approval.card`).
- **Answers with UI** (`docs/answer-ui.md`): a reply's surface is drawn under its bubble, from the `final`
  event's `ui` and a loaded session's stored replies (below).
- **Receipts**: the run's live undo entries (the closing state frame's or the session's `undos`) as rows under the
  last reply: what changed and Undo (`POST /api/undo/{id}` → "Undone" or "Too late to undo that"; the row stays).
- **Empty**: one plain line, "What can I do for you?", and three starters as tonal buttons.
- **Composer**: a 56 px pill: the photo button, the field, and one filled circle: the mic while it is empty, Send
  once something is typed or attached, Stop while Dana answers. Listening (a voice message or a call) shows Stop
  with a ring that breathes only then.
- Selections and the step limit are tonal cards with one filled action ("Choose", "Give it more steps") and a text
  one.

## Answers with UI (`static/answer-ui-core.js`, `static/app-chat.js`, `styles.css` §5)

A reply's resolved surface (`docs/answer-ui.md`) under its bubble, up to 640 px wide, every block a short title
(16 / 600, `dir="auto"`) and one of Dana's components (`.aui`, `.aui-block`; one step higher in the side pane):

- **Charts** (`bar_chart`, `line_chart`): an inline SVG on a tonal surface, drawn at the plot's measured width (a
  `ResizeObserver` draws it again when that changes). Gridlines at the server's three ticks with their labels at
  the start; bars 2 px apart with rounded tops, the highlighted one in the accent and the rest muted (all in the
  accent when none is), its value written above it; a line with a faint area and a dot on the last point, its
  value written. The reference is a dashed line; its label sits on the line where it is clear of the value labels,
  the bars and the points, else in a legend under the chart. Hover, or focus and the arrow keys (Home / End),
  show one point's label and value in a tooltip on the inverse surface. The plot is `role="img"` named by the
  server's `summary` (every label and value) for screen readers. Labels in tabular figures; the chart's layout
  stays left to right.
- **Lists and facts**: a group of joined rows (`.dn-group` / `.dn-item`): title and one supporting line, a value
  at the end; an item with a path is a button with a chevron. Facts: the label in the soft ink at the start, the
  value at the end.
- **Tables**: the column labels in the soft ink, then joined rows, numbers aligned to the end; under 520 px (a
  container query) each row stacks: its first cell as the title, then one "column … value" line per cell.
- **Buttons**: the server's style as `.btn-primary` / `.btn-tonal` / `.btn-text`, at most one filled. `ask` sends
  its label the way typing does (`POST /api/assistant/message` with `tap`) and waits while a run goes or an
  approval, choice or step limit is open; a refusal takes the message back and says why in an error line
  ("Couldn't ask that yet: answer Dana's question above first."). `open` goes to the Dana path the way a live
  activity's does (`DanaLive.openTarget` → `openScreen`).

Content text takes its own direction (`dir="auto"`; a table cell's text in a `span`, so a stacked row's label stays
at the start). A tainted surface draws the same. The pure part (views, unknown blocks skipped, a newer `v` drawn
as nothing, chart geometry, the HTML, a tap's body and a refusal's words) is `DanaAnswerUi`
(`tests/test_web_answer_ui.mjs`, from `tests/fixtures/answer_ui_web.json`); the stream's part (the `final`'s
text and `ui` on one bubble, stored replies keeping `ui`) is in `tests/test_web_stream.mjs`.

## Jobs (`addons/jobs/web/`: `jobs.js`, `jobs-core.js`, `jobs.css`)

The jobs add-on's page (`docs/jobs.md`, "The Jobs page"), one centred column (720 px):

- **List**: the place header "Jobs" with "4 active · 2 need you"; the filled "New job" opens one box ("What should
  Dana take care of?", an optional "By when" date, Cancel and the filled "Start job" in place of the button) →
  `POST /api/jobs` → the job. "Active" (the Now rows: title, state line, the chip), then "Closed" (title, outcome,
  when it closed). Empty: the one sentence and the button. Loading: shimmer rows; a failed read: the sentence and
  "Try again".
- **A job** (`/jobs/<id>`; `routeOf` / `routeArgOf` in `app-panels.js` pass the id to the page): a page header
  back to the list with the job's title; the chip (and "By <due>", or when it closed), the state line large (the
  outcome when closed) and "Dana is working on it…" while a run goes. **Needs you**: the approval card
  (`.dn-approval`, the card's own yes / no words, Approve / Deny by default; `POST /api/jobs/{id}/answer`), a
  choice's options as radio rows with the filled "Choose", or Dana's question on the warm surface with the Tell box
  focused below. **Tell Dana about this job**: a pill box and a filled send circle (Enter sends, Shift+Enter a new
  line) → `POST /api/jobs/{id}/tell`; the run it starts is followed on `GET /api/sessions/job-<id>/stream?run_id=`
  until its `run_end` / closing `state` frame (the stream is closed then, never left to reconnect), then the job
  and the list are read again. **Next**: the next step with its time, "Dana looks again <at>: <why>", each open
  wait ("Waiting for <condition> · until <until>", its "⋯": Open the watch, Stop waiting for this); a step the
  server derived from the check or a wait is not said twice. **Done so far** / **What happened**: the timeline as
  joined rows (the kind's icon on its role's tint, the text, the detail, "time · outcome in words"), Dana's replies
  as her words (a paragraph on a raised surface, in their own direction), Undo while `undo_id` is set. **Footer**:
  "Open the conversation" (tonal, opens `job-<id>` in Chat), then text buttons "Check now", "Mark done", "Stop
  job", "Edit" (a dialog: title, goal, by when; `PATCH` sends only what changed); closed: "Reopen", "Edit",
  "Delete" (error colour, a confirm step with the filled destructive button). Done / Stop / Reopen show a snackbar
  with Undo.
- Chips are the server's words (`.dn-status`, `styles.css`: warm for `needs`, the accent for `working`, green for
  `ok` / `done`, neutral for `waiting` / `stopped`). Rows keep the left text edge for Hebrew titles too.

The pure part (the list and a job's view models, the approval card from the pending prompt, Next's lines, the
timeline's rows, the bodies sent, a stream frame's meaning, errors in words) is `DanaJobsCore`, tested with Now's
section, the job card and a push's path by `tests/test_web_jobs.mjs` against `tests/fixtures/jobs_web.json`. A push
whose `open` is a Dana path (`/jobs/12`) opens it (`notifications.js`, `DanaNotifyCore.pushPath`).

## Reminders, Messages

Their pages belong to their add-ons and are described there: Reminders in `docs/tasks-and-triggers.md` ("Web"),
Messages (the phone's notifications: Waiting for you, a person's message that needs an answer; Worth knowing, the other
asks and what Dana suggests; Everything else), its Board view and Open loops in `docs/notifications.md`. Both follow the same patterns: sections and
groups of joined rows, one visible action per row plus ⋯, chips that become a dropdown below 600 px, every change
a snackbar with Undo. The Board is a desktop view (from 840 px; narrower it opens the list).

## Needs attention (`static/attention.js`, `static/attention.css`)

A core screen (`attention`) under Settings (a page header back to it; also `/#attention`),
drawn from `GET /api/checks` (`docs/now.md`, "Self-check"): the failing checks in server order as rows with a
rose dot (grey when ignored), a supporting meta line, the title, `why`, the fix as the pill and "Not today" /
"Ignore for a week" / "Stop ignoring" as a text button. Nothing failing: one sentence. The badge (on Settings)
is the count of failing checks not ignored. The pure part is `DanaAttentionCore` (`tests/test_web_attention.mjs`).

## Connected apps (`static/connector.js`, `static/connector.css`)

A core screen (`connector`) under Settings, Devices' sibling: other assistants that use the user's Dana, drawn from
`/api/connector/*` (`docs/connector.md`, "The page"). The Devices page's column and dialogs, the Add-ons page's view
of one item; the held calls on top as the shared approval card, drawn as Now draws the same call. Every word about a
tool (core's own and the add-ons', their titles, what each add-on touches) comes from the payload. The pure part is `DanaConnectorCore`
(`tests/test_web_connector.mjs`).

## What Dana did (`static/actions.js`, `static/actions.css`)

A core screen (`actions`) under Settings or `/#actions`, drawn from `GET /api/actions/log`
(`docs/agent-actions.md`): the header's supporting line says how long the log is kept; views as filter chips and a
search; rows by day under a section title ("Today", "Yesterday", "Thu 3 Dec"), each with a dot in the outcome's hue,
the title and one supporting line. Undo is the one visible action while possible; "⋯" shows the details. "Show
older" pages back. A job's row says which job ("Job · Dishwasher repair", why kind `jobs`) and its "⋯" opens it.

## Motion (`static/styles.css`, section 14; `Dana.motion` in `static/dana.js`)

design.md §7: M3 Expressive springs, approximated in CSS with overshooting cubic-beziers — `--spring-fast` (a
press, a picked icon), `--spring-default` (a place, a row, a menu), `--spring-slow` (a sheet) — and
`--ease-decel` for fades. Durations `--dur-fast` 150 ms, `--dur-base` 280 ms, `--dur-slow` 420 ms. Only opacity and
transform animate (one exception: a completed row collapsing); no blur, no animated shadow, nothing infinite outside
an active state. `prefers-reduced-motion: reduce` sets every duration to 1 ms and `Dana.motion` skips its work.

| pattern | how |
|---|---|
| switching screen | `.screen-panel.active` fades and slides 12 px from its side (`--dn-dir`), on the default spring |
| rows arriving | `Dana.motion.arrive(el)`: rows (`.dn-row`, `.dn-group`, the shell's own) fade and rise 8 px, the first eight 30 ms apart, on a screen's first opening only |
| press | `:active` scales to 0.97 |
| completing | `Dana.motion.complete(row)`: `.dn-completing`, then the row fades and collapses (~400 ms) |
| menus and the Library flyout | `dn-pop`: scale from 0.92 and fade, on the default spring |
| sheets and dialogs | scrim `dn-fade`, card `dn-sheet`, reversed to leave; snackbars `dn-toast` |
| chat | a new message rises in (`.dn-new`); the mic orb breathes only while listening |
| numbers | `Dana.motion.number(el, text)` rolls a changed value in |
| skeletons | `.dn-shimmer` while loading |
| updated data | `Dana.motion.flash(el)`: an accent tint fading out in ~600 ms |

An addon page gets the same helpers as `api.motion` (`docs/writing-an-addon.md`).

## Standalone pages

`login.html`, `setup.html` and `telegram-connect.html` load `styles.css` and use its tokens and components (the Dana
mark, a place title, `.dn-input`, one `.btn-primary`), with `tone.js` and `tones.css`. `calendar-tv.html` and the
dashboard carry the dark tokens as plain values (older WebViews).

## Dashboards (`static/dashboard.css`, `static/dashboard.js`, the addons' widget scripts)

A low-power target: a wall tablet's or TV's WebView (`docs/dashboard.md`), readable from 2–3 m. The dark tokens
written as plain hex and rgba (no `rgb(var() / a)`), Roboto Flex, no glow. Each widget is a surface with 20 px
corners (`.dw`, a 17 px title line `.dw-head` unless the renderer is `bare`) on a four-column grid packed with no
holes (`pack()`) and 10 px apart, so a tablet's screen goes to the widgets; a TV (the Dana TV user agent, or `?tv=1`) gets wider margins inside the overscan area. Shared
pieces: `.dw-big` (a 44 px value, 600, tabular), `.dw-sub`, `.dw-list` / `.dw-item` (17 px rows), `.dw-dot`,
`.dw-end`, `.dw-pill` / `.active` (48 px, accent container when active), `.dw-bar`, `.dw-empty`, `.dw-note`,
`.dw-rtl`. Presses are at least 64 px where a person stands at the screen (the glance's OK, Ask Dana, the message
rows). Motion only for presses and values that change (`api.setValue`, `.dash-changed`). A glance is one card over
a dimmed grid with a filled OK; the screensaver (`?screensaver=1`) is the grid on black at low opacity.

The editor (Devices → a tablet's or TV's dashboard button, `static/dashboard-editor.js`) is a list in the shell's
dialog: one row per widget (icon, title, description, size, settings, up / down, remove), the preset select above
and Add below; a widget whose addon is gone is marked in rose until removed.
