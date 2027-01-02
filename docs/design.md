# Dana's design language (every surface)

One look and one set of rules for the phone, the assistant sheet and the caller card, the web UI and the add-on pages,
the wall tablet, the TV, the watch and the car. Each surface's own guide (`android/DESIGN.md`,
`server/docs/web-design.md`) says how it builds these; this page says what they are and why. When a surface's guide
and this page disagree, this page wins and the surface's guide is fixed.

It rests on the platform guidelines, not on taste alone: Material 3 and M3 Expressive (Google's 46 studies: clear
containment and one emphasised action made key elements up to 4x faster to find; breaking familiar patterns or
removing labels hurt), the Android large-screen, Wear OS, TV and car quality guidelines, NN/g's heuristics, the
Microsoft HAX guidelines for human-AI interaction, Google's conversation design (confirmations, errors), Google PAIR,
WCAG 2.2 AA and the W3C's bidi guidance. The rest is a choice: one clear starting point per screen, few text sizes, colour
and a small character to make it Dana's, **time drawn to scale**, and nothing of the generic "AI UI" look.

## 1. Principles

1. **Structure by containment and alignment.** A place is a short stack of named sections. A section is a heading
   and one tonal container of rows; the rows inside are joined, never each a card. Every row uses the same columns:
   leading (icon, node, avatar) · content · trailing (one action, a time or a state).
2. **One emphasised action per region.** At most one filled button where the eye lands (Approve, Send, Add). The
   rest are tonal or text buttons, or in the row's ⋯ menu.
3. **Platform patterns, expressive inside them.** Standard navigation bar / rail, lists, sheets, search, snackbars.
   Expressiveness lives in shape, colour roles and spring motion, never in novel navigation or unlabelled icons.
4. **Say what Dana is doing, in proportion to the stakes.** Every item Dana surfaces carries a one-line *why*
   ("From Gal's WhatsApp · 14:02", "Because you watch for bills"). Reads need none; sends and changes leave a receipt.
5. **Ask first only when it costs.** Messages sent in the user's name, money, deleting, acting on someone else: an
   approval that names the target and shows the exact words. Everything else happens at once with **Undo**.
6. **Failures say so.** A failed step reads as failed ("Couldn't send: WhatsApp isn't connected"), in the error
   colour, with a retry or a manual path. Never a past-tense success verb on a failure; never only a fading toast.
7. **Two levels.** Place → item. Details of an item (steps, transcript, its settings) open inside it or in a sheet,
   not a third page.
8. **Same thing, same name, same look, everywhere.** Day, Messages, Library; Earlier, Tomorrow, Can wait, Waiting;
   Reminders, Watching, Settings. An approval is one object on the phone, the sheet, the web, the watch and the car. A navigation
   label is the screen's title.
9. **Choices stay visible.** Anything the user dismissed, muted, targeted or told Dana not to flag stays listed
   somewhere with a way to change it.
10. **Accessibility numbers are floors.** Touch targets 48dp (Android) / 44px for primary web controls, 24px minimum;
    text contrast 4.5:1 (3:1 large text and controls) in both themes; layouts survive 200% text.

11. **One starting point.** A screen says its most important thing first, once, in the largest text on it. Everything that
    is not needed now is one quiet line that opens (progressive disclosure), never a second thing of the same weight.
12. **Time is drawn, not listed.** Where the day is shown, an hour has one height, so a gap, free time and a packed
    stretch are seen without reading a clock.
13. **Beside, not over.** Where two panes fit, what is opened stands beside the place it was opened from, and the place
    stays. Never a trip to another screen and back.

## 2. Tokens

The same roles and values on every surface (Android `ui/theme/`, web `static/styles.css` section 1, watch
`WearTheme.kt`, dashboard `dashboard.css`).

| Role | Dark | Light |
|---|---|---|
| Canvas | `#14101C` | `#F7F4FC` |
| Surface (groups, nav) | `#1C1726` | `#EFEAF8` |
| Surface high (inputs, inner rooms) | `#241E30` | `#E6DFF3` |
| Surface highest | `#2E2740` | `#DCD3EE` |
| Ink (text) | `#F2EEF8` | `#1C1726` |
| Ink soft (supporting text) | `#B9B0C9` | `#4B4360` |
| Mute (meta, placeholders) | `#8C849C` | `#6B6382` |
| Hairline / outline variant | `#3A3249` | `#D6CDE6` |
| Outline (controls' borders, 3:1) | `#6E6684` | `#857D9A` |
| Accent (Dana, actions, selection, focus) | `#B9A5FF` | `#5F45C2` |
| Accent container (tonal buttons, nav pill, your bubbles) | `#3A2F55` | `#E6DDFF` |
| Filled button | `#C9B8FF` → `#DDB6F4`, dark text `#1C1726` | `#5F45C2` → `#7A3DB4`, white text |
| Warm (needs you, late, approvals) | `#FFB27A` on `#2A1F27` (raised `#3A2A31`) | `#AD4F12` on `#FBEDE3` (raised `#F4DDCD`) |
| Error (failed, destructive) | `#F58EB0` | `#B0365F` |
| Done | `#7FD3A2` | `#2B7A50` |

### Tones: the phone and the web follow the day

The phone's and the web's colours follow what the moment is (`line.moment.tone`, `server/docs/day.md`): six tones, each
one drawing palette and the roles above computed from it. The table's violet is what the wall tablet, the TV, the watch and
dashboards keep, and what the web has without a tone.

| Tone | When | Sky | Accent | Second (blocks) | Tint |
|---|---|---|---|---|---|
| `morning` | to 10:00 | `#FFCBA8` | `#A82C4E` | `#FF7F57` | `#FFE1D2` |
| `day` | to 17:00 | `#A5DBFF` | `#1557B0` | `#FFD643` | `#D6EAFF` |
| `evening` | to 21:00 | `#7B50E3` | `#5429D6` | `#FF9C6E` | `#E6DEFC` |
| `weekend` | the week's free days | `#BFECCF` | `#1A7048` | `#FFD643` | `#D7F2E1` |
| `event` | something starts or is on | `#FFDF80` | `#B13B0B` | `#FF9436` | `#FFE8C2` |
| `night` | from 21:00 | `#1B1848` | `#6A61E0` | | |

- The same tone colours every screen, so the app is one thing at any moment. The values: Android `ui/theme/Tone.kt`, web
  `static/tones.css`; both change together.
- **Like the day** (the default): light by day, dark at night. A user can keep it dark, light or the system's; the tone's
  accent stays.
- Text contrast is 4.5:1 or more in every tone, in both themes. Warm, error, done and the named hues are the same in all.

- **One accent.** The tone's accent is Dana: live things, actions, selection, focus. **Warm only for "needs you" and late**,
  never decoration. Error only for failures and destructive actions. Green only where something must read as done.
- **Named hues** (amber, sage, teal, sky, plum, rose) only for *kinds the user can learn*: a reminder list's colour,
  calendar events (sky), people's initials (hashed). Never to decorate rows or menus. Values (dark / light):
  amber `#E8C66A` / `#7F6200`, sage `#7FD3A2` / `#2B7A50`, teal `#6CCFC6` / `#1C7770`, sky `#8DB6FF` /
  `#2F64B8`, plum `#E09CEB` / `#8E3B9E`, rose `#F58EB0` / `#B0365F`; a tint is the hue at 14% (dark) / 12% (light)
  over the surface. The values a user stored (a list's colour) stay the older ones (`Hue.storedHex`) and map here.
- **Shape**: 8 / 12 / 16 / 24 / 28 (dp or px). Groups 24 outer, 8 inner, 2 between joined rows. Buttons fully
  rounded. Sheets 28 on top.
- **Spacing**: 16 margins on phones (24 on wide web), an 8 rhythm, 12–16 vertical padding in rows.
- **Type**: Figtree on the phone (downloadable) and the web (self-hosted, with Noto Sans Hebrew for Hebrew); Roboto Flex on
  the wall tablet, the TV and the dashboards; the watch, the system font. **The Day has three sizes only**: 36 / 700 the
  sentence, 20 what is on the day, 15 everything else. Elsewhere:

  | Style | Size / weight | Where |
  |---|---|---|
  | Place title | 34 / 600, −0.75 tracking (web 32 phone, 36 wide) | a place's header |
  | Page title | 22 / 500 | a drill-down page under its back button, a sheet's title |
  | Section title | 18 / 600 | "Needs you", "Today", a settings group |
  | Row title | 16 / 500 | |
  | Body | 16 / 400 | messages, paragraphs |
  | Supporting | 14 / 400, ink soft | a row's one line, help text |
  | Label | 12–13 / 500 | axis and time labels, badges' numbers only |

  Times and amounts use tabular figures. **No serif, no monospace** (code and raw logs only), **no uppercase
  labels**, no letter-spaced eyebrows. Sentence case everywhere.
- **Motion** (M3 Expressive springs; damping / stiffness): spatial default 0.8 / 380 (fast 0.6 / 800 for small
  things like a picked icon, slow 0.8 / 200 for a sheet), effects (colour, fade) 1.0 / 1600. Only opacity,
  transform and drawing animate. Motion only where something is live (a run's step, listening, a waiting approval).
  Nothing loops when idle. Reduced motion (or the TV / tablet) turns movement off; state changes stay.

## 3. Components (the vocabulary)

Each surface has these, with these names, and screens use them instead of their own:

- **Place header** — place title, one supporting line (the date, a count in words), trailing header actions (on the
  phone: the conversation button and Ask Dana). Scrolls with the content.
- **Page header** — a 48dp back button (an arrow, never a text link) and the page title on one row; trailing at most
  two actions. Every drill-down page and every settings page uses it. One back affordance per page.
- **Dana** — the letter d with two eyes (`DanaFigure.kt`, `static/app-day.js`, the app icon: white on `#1557B0`). She is in
  the Day's scene, on the icon and nowhere else: never beside text, never talking, never in the way. She blinks; asleep at night.
- **The scene** — the picture behind the Day's sentence, chosen by the server (`home`, `office`, `road`, `train`, `event`, `park`,
  `night`), flat shapes in the tone's colours, about a fifth of the screen. A tap opens what the sentence is about.
- **The track** — the day to scale: hours at the left, a rail, a solid block for what takes time (beside each other when
  they overlap), a dot for a point in time, a wire to one line of words each (time · title · until when). Free time of 45 minutes or
  more is a tinted area that says how long it is and what could go in it.
- **Docked field** — "Ask Dana" and a microphone, above the navigation; the only way in to the conversation from a
  place, always at the same spot.
- **Section** — a section title with an optional trailing meta in words ("3", "Next at 16:30", "Late" in warm),
  then one **group**.
- **Group and rows** — the tonal container with joined rows. A row: leading 40dp slot · title (+ one supporting
  line) · trailing one thing. Selected = accent tint with a 3dp accent bar at the start.
- **Buttons** — Filled (one per region), Tonal (accent container), Text, Icon (48dp target, always with a label for
  screen readers and a tooltip on the web). Destructive actions are text in the error colour, filled only in a
  confirm step.
- **Approval card** — warm surface; an icon square; the question naming the target ("Send a WhatsApp to Gal?",
  "Delete the reminder ‘Pay arnona’?"); one line why it asks; the exact words it would send on a raised warm
  surface; label · value facts; then the filled outcome verb ("Send", "Delete") and the text no ("Don't send",
  "Keep it"). Identical on every surface. When the card does not show all of its text, the filled button says
  "Read it all" and opens it, and only then is the yes (never a yes that does nothing; the phone and the web; the TV
  has its own row, "Read all before answering"; the watch and the car, which cannot open it, offer only
  the no); the no always works. A connected app's request (the card says "Claude asks to …") is approved only on
  the card: a notification, a live activity, a browser push, the watch and the car say who asks and what, and
  offer only the no and Open, however short it is.
- **Step line** — a turn's tool steps in present tense while running ("Checking the calendar…"), past tense when done
  ("Checked the calendar"), and "Couldn't …" in the error colour when failed, with Retry.
- **Receipt** — after anything done without asking: a snackbar "Added ‘Buy flowers’ · Undo" (6–10 s) and the same
  line under the reply in the thread.
- **Empty state** — one plain sentence of what will appear here and one action if there is one. No icon in a circle,
  no cute copy.
- **Home controls** — the user's pinned Home Assistant entities as tiles (name, state, a tap toggles, long press
  opens), optimistic, with a receipt; on Now when Home Assistant is connected, and as a full page.

## 4. Mixed direction (Hebrew in an English interface)

Most content is Hebrew; the interface is English. The rules (W3C i18n, Compose `TextDirection.Content`):

1. **Chrome keeps the interface's direction.** Navigation, headers, buttons, meta words, a row's geometry (leading
   slot at the start, trailing at the end) never mirror because of content.
2. **Each content text block takes its own direction** from its first strong character: web `dir="auto"` on the
   element; Compose `textDirection = TextDirection.Content`; inputs too (`dir="auto"` on every text field).
3. **Rows keep the interface's edge.** A row's title and supporting line start at the left edge of the text column,
   next to the leading slot, whatever their language: a Hebrew title reads right to left inside its line but every
   row of a list shares one text edge, so a mixed list reads as one column. Page titles too. Only **paragraphs** (a
   message's body, a chat bubble, notes) align to their own side.
4. **Inline content inside chrome is isolated**: web `<bdi>`; Android/Kotlin FSI…PDI (`⁨…⁩`) around names
   and titles inside sentences ("Delete the reminder ‘⁨לשלם ארנונה⁩’?"), so quotes and dots land correctly.
5. **Never translate or mirror the chrome because a title is Hebrew** (a Hebrew project name does not make the
   project page Hebrew).

## 5. Per surface

- **Home is the day** (`server/docs/day.md`): the sentence and its scene, what needs the user, the track, then the quiet lines.
- **Phone** (Compose, M3): the bottom bar (Day · Messages · Library) and the docked "Ask Dana" field, folded and
  unfolded (unfolded the places stand at the left and the field beside them at the right, one bar, always there).
  **Unfolded is two equal panes.** Left: where you are, which stays. Right: what you picked there, or the conversation. The Day with
  nothing picked shows at the right what needs you, or what is next with what could go in the free time. Details: `android/DESIGN.md`.
- **Assistant sheet and caller card**: the phone's components, thumb-zone, one primary voice control, one way to
  close (the scrim or ✕), the same cards as the thread.
- **Web**: the phone's places and names. Rail ≥ 840px (with the conversation as a pane from 1200px), bottom bar
  below. Settings holds the admin pages (Add-ons, Devices, Household, Usage, Backups, Needs attention, Debug).
  Details: `server/docs/web-design.md`.
- **Wall tablet / dashboard**: the web tokens at a larger scale (tiles ≥ 64dp), readable from 2–3 m, no hover.
- **TV**: 10-foot UI, 58×28dp safe margins, focus is the motion (scale 1.05 + 2dp accent outline), no alpha layers
  on large surfaces.
- **Watch**: true black canvas, the accent and warm from the tokens, Roboto (system), 5.2% side and 10% top/bottom
  insets, one primary action per screen at the bottom edge.
- **Car**: the templates; tasks of five steps or fewer, no animation, approvals in the same words.

## 6. Not this

Tiny uppercase or letter-spaced labels · monospace numbers · a chip or badge on every row · a card around every
section or every row · glow, pulse dots, gradients as decoration · stat walls and KPI tiles · cute copy and serif
display lines · icons without labels as the only way to an action · emoji as icons · confirmation for routine,
undoable actions · errors that only flash as a toast · two back buttons · navigation labels that differ from the
screen's title · a third navigation level.
