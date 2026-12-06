# The web design system

The web UI (`static/`, the addons' `web/` pages and widgets, and the tablets' and TVs' dashboards) follows
**`../../docs/design.md`**, Dana's one design language for every surface: a night-violet canvas (a soft
lavender-white one in light), Roboto Flex for everything, a violet accent with a gradient for the one filled
action of a region, a warm role for "needs you", joined rows in groups, no eyebrows. design.md wins when this page
and it disagree; this page says where the web keeps each piece and which class to use.

**Not this** (design.md §6, enforced by the sweep tests and review): no uppercase or letter-spaced labels
(eyebrows, "NEEDS YOU · 3"), no monospace outside code and logs, no serif, no outlined cards, no chips that are not
filters, no centred empty screens with big italic words.

## Tokens (`static/styles.css`, section 1)

Roles, defined once for dark (the default) and again for light (`prefers-color-scheme: light`, and the user's
choice in `html[data-theme]`, set before paint by a one-line script in every page's head from
`localStorage.dana_theme`; Settings → Theme & display changes it). Colours with an alpha use `rgb(var(--x-rgb) / a)`.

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
| `--scrim`, `--code-well`, `--focus-ring` | dialogs' scrim, code blocks, the keyboard focus ring |
| `--sage`, `--teal`, `--sky`, `--amber`, `--plum`, `--rose` (each `-rgb`, `-tint`, `-text`) | the named hues, for categories (a calendar, a group, a kind of card) only |

**Older names stay as aliases** so addon CSS written against them keeps working: `--ember*` is the warm role,
`--accent-gradient` the filled gradient, `--canvas-soft` / `--canvas-raised` the surfaces, `--body` / `--body-strong`
the soft inks, `--font-mono` / `--font-serif` / `--font-inter` all resolve to the sans stack. New code uses the role
names.

Radii `--r-8 / 12 / 16 / 24 / 28` (a group is 24 outside and 8 inside, `--radius-group` / `--radius-inner`; dialogs
and the chat pane 28); touch `--tap` 44 px; layout `--rail-width` 88, `--bottomnav-height` 72, `--chat-pane-width` 400.

## Type

Roboto Flex (variable, Latin and Latin-ext) and Noto Sans Hebrew, self-hosted in `static/vendor/fonts/`
(`@font-face` at the top of `styles.css`, precached by `sw.js`, licences in `THIRD_PARTY.md`): no font CDN.
`--font-sans` is the one face; `--font-code` (a system monospace stack) is for code, JSON and logs only. Numbers
that line up use `font-variant-numeric: tabular-nums` (`.tabular`).

| role | size / weight | token / class |
|---|---|---|
| place title | 32 px phone, 36 px wide, 600, −0.75 px | `--fs-place`; `.top-bar-title` in a place header, Now's lede |
| page title | 22 / 500 | `--fs-page`; `.top-bar.page-header .top-bar-title` |
| section title | 18 / 600, sentence case | `--fs-section`; `.dn-section-title` (and the old `.dn-eyebrow`, restyled) |
| row title | 16 / 500 | `--fs-row`; `.dn-item-title` |
| body | 15 / 400 | the default |
| supporting | 14 / 400, `--ink-soft` | `--fs-support`; `.dn-item-sub`, `.dn-support`, `.top-bar-subtitle`, `.ibx-kicker` |
| label | 12–13 / 500 | `--fs-label`; badges, a chip's text |

## Components (`static/styles.css` §3, `static/kit.css`)

- **Place header** (`header.top-bar`): the title (`.top-bar-title`) with an optional supporting line under it
  (`.top-bar-title-group` / `.ibx-titles` holding `.top-bar-subtitle` / `.ibx-kicker`), the trailing actions in
  `.top-bar-actions`. The shell adds the **Ask Dana** tonal button (`.dn-convo-btn`) to every place header below
  1200 px (`app-nav.js`, `ensureConvoButton`); a page draws nothing for it.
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
  control (`.dn-seg` > `.dn-seg-btn`, `aria-pressed`), e.g. Inbox's List | Board.
- **Inputs** (`.dn-input`, `.settings-input`, `.form-control`, selects): `--surface-high`, no outline border, an
  inset bottom line that turns accent on focus; labels `.form-label`. Every input and textarea gets `dir="auto"`
  (`dana.js` adds it to inputs it did not draw).
- **Menus** (`.dn-menu`, `Dana.menu`): `--surface-high`, 16 px corners, popping in from the button.
- **Dialogs** (`.modal-overlay` > `.modal-content`, `.ibx-modal` > `.ibx-modal-card`): `--surface-high`, 28 px
  corners over the scrim; below 600 px they are bottom sheets.
- **Snackbars** (`.ibx-toast`, `.app-toast`, `showAppToast`): the inverse surface, an action (Undo) in the inverse
  accent, above the bottom bar on a phone.
- **Empty state** (`.dn-empty`, `.ibx-empty`): one sentence in `--ink-soft`, optionally one action. No big words.
- **Approval card** (`.dn-approval`: `-icon`, `-body`, `-q`, `-why`, `-quote`, `-facts`, `-acts`; on Now a card
  with `data-kind="approval"`): `--warm-surface`, the question, why, the facts, Approve filled and Deny text.
- **Settings card** (`.settings-card`, `.settings-card-title`): a surface with 24 px corners, one per Settings page.
- **Touch**: on a coarse pointer or below 840 px every button, chip and row is at least 44 px.

## Mixed direction (design.md §4)

The interface is English and left-to-right; user content may be Hebrew. Content a renderer writes gets
`dir="auto"` on its element (`Dana.text(el, s)` sets the text and `dir="auto"`; `api.text` in a page), and a name
inside an English sentence is isolated with `<bdi>` (`Dana.bdi(s)` returns the escaped markup). A row's text column
follows its title: when the title is right-to-left the supporting line aligns to the same edge
(`:has(> :first-child:dir(rtl))`, styles.css §3d). Inputs use `unicode-bidi: plaintext`. Layout uses logical
properties (`margin-inline-start`, `inset-inline-end`), so the shell also works under `dir="rtl"`.

## Navigation (`static/app-places.js`, `static/app-nav.js`)

The shell draws the navigation from **places**: the lead place Now, then every addon page with a `Nav` (the main
places, in `Nav` order), and the core group (Settings). The shell names no addon page: which pages appear and in
what order comes from `GET /api/addons`. A navigation label is the screen's title (Reminders, Watching, Inbox,
Calls, Calendar…).

- **Primary places**: up to four the user pins. Until they choose: Now, then the pages whose
  `Nav(..., primary=True)` asks for it (Reminders, Watching, Inbox), filled by `Nav` order. Saved per browser in
  `Dana.store` under `dana_nav_places_v2_<user id>` (a JSON list of ids; unknown ids skipped, new pages join the
  rest by `Nav` order).
- **Phone** (below 840 px): the bottom bar holds the primary places and **More**. More is a screen (`more`, a core
  screen): the rest of the pages as a group of rows, then Settings, and Edit.
- **Wide**: the rail (88 px) holds the brand (opens Now), **Ask Dana** (opens or shows the conversation), the
  primary places, More when there is a rest (a flyout beside the rail with the same rows), and Settings at its foot.
  A rail item is an icon in a 56 × 32 pill (accent container when current) over its label.
- **Current place and badges**: the current place has the pill and `aria-current="page"`. A screen that is no place
  shows its owner as current (`placeOf`): an admin screen → Settings, a page without a `Nav` → its addon's first
  page with one (the Board → Inbox). More's badge adds up the badges under it; Settings shows Needs attention's.
- **Settings is a hub** (`#panel-settings`, `static/app-settings.js`): grouped rows — You (Profile & zones,
  Notifications, Theme & display, Model), This Dana (Add-ons, Devices, Household, Usage, Backups, Needs attention,
  What Dana did, Debug, each shown to those who may), Screens and setup (the dashboard, the TV calendar, the setup
  wizard). A row opens its own page (`#settings/profile`, `#settings/notifications`, …) or screen (`#addons`,
  `#devices`, …), each with a page header back to Settings. The admin screens are out of the rail and More.
- **Chat**: at 1200 px and wider the conversation is a persistent pane on the end side (`body.chat-pane-on`,
  `#panel-chat` positioned beside the current place; its hide button and the rail's Ask Dana toggle it, kept in
  `localStorage.dana_chat_pane`). Narrower, every place header has Ask Dana, which opens the Chat screen. `#chat`
  still routes there; `window.danaSwitchTab`, `danaBack`, `danaOpenSession` and the hash routes (`#tasks`, `#board`…)
  keep working.
- **Edit** (More's Edit, or the flyout's): the primary places in order with up / down / remove (the last stays),
  the others with add (disabled at four), and "Default places". Buttons only; focus stays on the row; a status
  line announces the change.

The pure part (places, defaults, a saved choice, what is under More, the current place, More's badge,
pin / unpin / move) is `static/app-places.js`, tested by `tests/test_web_places.mjs`.

## Now (`static/app-now.js`, `static/app-now-core.js`)

The screen the app opens on (`/`, `/#now`), drawn only from `GET /api/now` (`docs/now.md`); every card renders from
its fields and blocks, so an addon's own cards (any `kind`) need nothing here.

- **Header**: the `lede` as the place title (its fallback: "Nothing needs you right now." or a line from the time
  of day), the date under it as supporting text ("Sunday, 22 November", from the payload's clock, plus "Updated
  2 min ago" when a refresh failed), refresh and Ask Dana at the end, then the **day track**: a 4 px segment per
  waking hour (06–23, `DanaNow.dayTrack`), past hours faint, later ones sky when their slot holds something, a
  2 px warm now-mark. Nothing waiting: the title "Nothing needs you".
- **Live** (`static/app-live.js`, `static/app-live-core.js`; `docs/live.md`): above the header, one card per live
  activity in a group: an icon tile on the tone's tint, title, text, the timer in tabular digits, the bar, the
  actions. Tones are the `--tone-*` tokens. Only new cards rise in; a timer changes its text and nothing else moves.
- **Today**: the section "Today", then one row per item in a joined group: the time (tabular; "At home", "On
  waking"), a dot in its hue, the title; past ones faint, the next one's time in the accent. An item with a
  `<type>_id` opens the page that opens that type.
- **Needs you**: the section with its count in warm, then one row per card in server order: the dot in the kind's
  hue (or a notification's app icon: `DanaNow.appIcon`), the title, one supporting line (`source` · `why`, each part
  isolated), the primary as the pill (`choices` change its label) and the "⋯" menu (secondary actions, "Reply on
  phone" disabled, "Show details", "Fewer like this"). An approval is a warm card with the filled pill. The details
  (every block type of `docs/now.md`) open in place.
- **Acting**: optimistic: the row completes and collapses (`Dana.motion.complete`), the answer's `message` shows in a
  snackbar with Undo when it has an `undo_id`; an error puts the card back with the message on it. Client actions
  (`reply`, `open`, a check's fix) as in `docs/now.md`. A page says what it opens with `Dana.panel({opens: [...]})`;
  the shell finds it with `panelOpening(type)`.
- **Can wait**, **Notifications** (one quiet line that opens the page for `notification`), **Hidden** (folded; Bring
  back / Show all, both with Undo) follow as quieter groups.
- **Freshness**: refreshed on open, focus, visibility and every 60 s while shown; a refresh keeps rows as they are,
  flashes a changed card, only new cards rise in, counts roll.
- **Keyboard**: j / k move between cards, Enter = the primary, m = the menu, e = the details.

The pure part is `DanaNow` in `static/app-now-core.js` (`tests/test_web_now.mjs`); the Live strip's is `DanaLive`
(`tests/test_web_live.mjs`).

## Needs attention (`static/attention.js`, `static/attention.css`)

A core screen (`attention`) under Settings (a page header back to it; also a check's Now card or `/#attention`),
drawn from `GET /api/checks` (`docs/now.md`, "Self-check"): the failing checks in server order as rows with a
rose dot (grey when ignored), a supporting meta line, the title, `why`, the fix as the pill and "Not today" /
"Ignore for a week" / "Show on Now again" as a text button. Nothing failing: one sentence. The badge (on Settings)
is the count of failing checks not ignored. The pure part is `DanaAttentionCore` (`tests/test_web_attention.mjs`).

## What Dana did (`static/actions.js`, `static/actions.css`)

A core screen (`actions`) under Settings or `/#actions`, drawn from `GET /api/actions/log`
(`docs/agent-actions.md`): the header's supporting line says how long the log is kept; views as filter chips and a
search; rows by day under a section title ("Today", "Yesterday", "Thu 3 Dec"), each with a dot in the outcome's hue,
the title and one supporting line. Undo is the one visible action while possible; "⋯" shows the details. "Show
older" pages back.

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
| menus and the More flyout | `dn-pop`: scale from 0.92 and fade, on the default spring |
| sheets and dialogs | scrim `dn-fade`, card `dn-sheet`, reversed to leave; snackbars `dn-toast` |
| chat | a new message rises in (`.dn-new`); the mic orb breathes only while listening |
| numbers | `Dana.motion.number(el, text)` rolls a changed value in |
| skeletons | `.dn-shimmer` while loading |
| updated data | `Dana.motion.flash(el)`: an accent tint fading out in ~600 ms |

An addon page gets the same helpers as `api.motion` (`docs/writing-an-addon.md`).

## Standalone pages

`login.html`, `setup.html` and `telegram-connect.html` load `styles.css` and use its tokens and components (the Dana
mark, a place title, `.dn-input`, one `.btn-primary`), with the same theme script. `calendar-tv.html` and the
dashboard carry the dark tokens as plain values (older WebViews).

## Dashboards (`static/dashboard.css`, `static/dashboard.js`, the addons' widget scripts)

A low-power target: a wall tablet's or TV's WebView (`docs/dashboard.md`), readable from 2–3 m. The dark tokens
written as plain hex and rgba (no `rgb(var() / a)`), Roboto Flex, no glow. Each widget is a surface with 24 px
corners (`.dw`, a 16 px title line `.dw-head` unless the renderer is `bare`) on a four-column grid packed with no
holes (`pack()`); a TV (the Dana TV user agent, or `?tv=1`) gets wider margins inside the overscan area. Shared
pieces: `.dw-big` (a 44 px value, 600, tabular), `.dw-sub`, `.dw-list` / `.dw-item` (17 px rows), `.dw-dot`,
`.dw-end`, `.dw-pill` / `.active` (48 px, accent container when active), `.dw-bar`, `.dw-empty`, `.dw-note`,
`.dw-rtl`. Presses are at least 64 px where a person stands at the screen (the glance's OK, Ask Dana, the message
rows). Motion only for presses and values that change (`api.setValue`, `.dash-changed`). A glance is one card over
a dimmed grid with a filled OK; the screensaver (`?screensaver=1`) is the grid on black at low opacity.

The editor (Devices → a tablet's or TV's dashboard button, `static/dashboard-editor.js`) is a list in the shell's
dialog: one row per widget (icon, title, description, size, settings, up / down, remove), the preset select above
and Add below; a widget whose addon is gone is marked in rose until removed.
