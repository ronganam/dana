# The day

Dana's home on every surface is **one line through the user's day**: what happened, what is happening now, and what comes next. Reminders, the calendar, watches, calls, the briefing and Dana's own actions are points on it, each once, instead of a list per feature. The order never changes; only the contents do. Server: `core/day.py` (the line), `core/routine.py` (usual times), `addons/tasks/someday.py`; it rides on `GET /api/now` (`docs/now.md`) as **`line`**. Tests: `tests/test_day.py`, whose fixture `tests/fixtures/day_web.json` the web's and the Android app's tests read.

No model call: a line is plain reads (about 50 ms on a real year of data), built with Now and shared by its cache and polling.

## `line`

```json
{"day": "2026-12-15",
 "queue": {"first": ["notif:…", "task:…"], "rest": ["review:…"]},
 "needs": {"count": 2, "items": [{"key": "notif:…", "card": "notif:…", "title": "Reply to Gal", …}]}, "know": {"count": 1, "ids": ["…"], "open": "/screens/essentials/told", "lines": [{"title": "…"}]},
 "briefing": {"edition": "morning", "date": "2026-12-15", "headline": "…", "points": 4},
 "earlier": {"count": 5, "summary": "Dana did 2 things, 1 call", "entries": [Entry]},
 "happening": [LineItem],
 "ahead": [Point],
 "anytime": [LineItem],
 "tomorrow": {"date": "2026-12-16", "count": 3, "items": [LineItem], "first": "09:30 Stand-up", "open": false},
 "someday": {"count": 18, "late": 3, "suggestion": Card},
 "calendar": true,
 "track": {"date": "2026-12-15", "today": true, "from": "…T17:00+02:00", "to": "…T23:00+02:00", "blocks": [Block], "free": [Free]},
 "moment": {"tone": "event", "scene": "event", "title": "Dentist at 17:00", "text": "Room 4", "until": "…", "block": "…"}}
```

A client that does not know `line` keeps working: every older key of the payload is still there. A payload without `line` (an older server) is drawn from the older keys. `null`: `briefing` not made, `tomorrow` with nothing in it, `someday` with no such reminder or no tasks add-on, `suggestion` none today.

**The day turns at 04:00** (`routine.DAY_START`): at one in the morning it is still the evening before, "tomorrow" is the day after the user sleeps, and `day` says which day it is.

### The queue

`first` are the ids of the cards (in `held` and `items`) that ask **now**, in order; `rest` those that can wait. A card asks unless its add-on made it `can_wait` or its `asks_until` passed (`Card`, `docs/writing-an-addon.md`). Everything that asks is in `first`: the number is the same as in the notifications (`docs/shade.md`). How long things ask:

| | Asks for |
|---|---|
| Approvals (the chat's, a connected app's held call), a job's question | until answered |
| A reminder that fired; "Done? …" | 24 h |
| A person's message that can be answered | 24 h |
| A security notice · any other app's notice | 12 h · 3 h |
| A call's suggestion | 12 h |
| Open loops | only while one is due, looks done or has an answer ready to send; what others owe, on its day and the next |
| The weekly review, savings, the model budget, watch offers, people proposals | never: they wait |

Nothing expires for good: what stopped asking is in `rest`, under "can wait". A task Dana closed herself is not a question: it is an entry of `earlier` with "Not done".

### Earlier

What happened since the day began, oldest first: Dana's own actions, what the user sent with a tap (a prepared answer, a message to a business: `by` is `you`, "You sent a WhatsApp message to Noa") and what a connected app asked for (`core/action_log.py`; a coding agent's questions and unanswered ones are left out), what her watches did, finished reminders, calls, events that ended. `Entry`: `{at, time, title, kind, by: "dana"|"you", note?, ref?, undo?: {id, label}, act?: {id, action, label}, answers?: [{id, action, label}], open?}`. `undo` goes to `POST /api/undo/{undo.id}`, `act` to `POST /api/now/act` `{id, action}`. `kind`: `action`, `failed` (say so, in the error colour), `watch`, `done`, `call`, `event`, `noticed`, or an add-on's own. `noticed` is something Dana said unasked or only shows (`docs/speak.md`): `answers` are the buttons to draw for it (Useful, I knew, Less like this), each sent like an `act`; its `act` is the last of them, for a client that draws one button; `open` is the path inside Dana it opens. Answered, it has no buttons and its note starts with the answer. Never on it: raw places the phone reported (they are noisy), when the user slept.

### Ahead

`Point`: `{key, items, label?, time?, at?, about?}`. A timed point has a `time` and no `label`. A **moment** has a `label` ("When you leave Work", "When you get home", "In the car", "On the way home", "When you wake up") and holds everything that waits for it; its `time` is there only when Dana may say it, with `about: true` ("about 18:45"). `LineItem`: `{title, kind, ref?, note?, until?, by?, time?, when?}`; `by: "dana"` is something she will do by herself, or, when its `ref` is an event, worked out for the user ("Leave for Dentist": `travel.md`).

A reminder with two moments shows at the first. A moment is placed by the user's routine even when its time is not said; past its usual time it is next ("any time now" is not said); a moment that needs going out and coming back first is "Next time you …" and comes last; what Dana does by herself at a moment that is not coming today is left out. The shopping list is on the line while the user is out: at leaving where they are, else on the way home.

**Usual times** (`core/routine.py`). The raw place transitions cannot be averaged: a phone that lost its position "leaves" work at five in the morning. Each earlier day counts once, with the transition that ended its longest stay (or absence); the usual time is the median over the last 28 days of the same kind (work day or weekend), from three such days. It is *said* only when it was true within an hour on at least 60% of at least four days.

### Someday

Most reminders are made without a time. `someday.count` is how many have no moment (or a moment long passed); `suggestion` is one Now card a day, `someday:<task id>`, with the next natural moment for it (`addons/tasks/moments.py`): `accept` gives it that moment (with Undo, not counted as put off), `later` ("Not today") leaves it for a week, `drop` deletes it (Undo). Only while at most two cards ask, between 09:00 and 22:00; once one is answered, none until tomorrow. One that is months old or was put off five times asks "Still want it?". The user's own "Someday" list is never offered.

### Track

The day to scale (`core/day_track.py`), so that a client draws an hour always the same height and a gap is seen, not read. It is what is left of today until 23:00 (later when something is), or, once today is over (from 21:00 with nothing left, always from 23:00), tomorrow from 08:00 (earlier when something is) to 22:00 with `today: false`.

- `Block`: `{key, title, kind, start, end?, time, until?, lane, lanes, ref?, note?, on?, about?, label?}`. With an `end` it takes time and is drawn as tall as it lasts; without, it is a point (a reminder, a watch). `lane` of `lanes`: what overlaps stands side by side. `kind: "trip"`: the way to an event (from "Leave for …" until it starts), or the **usual way home**, there only when both its ends are what most days are like and nothing on the calendar says otherwise; `kind: "train"`: a train an add-on follows, from its departure to its arrival; one around the usual way home takes its place. `open`: where in Dana it opens (a path, from an add-on). `about` marks a time that is usual, not set, or a train the user may not be on. What Dana does by herself is not on it.
- `Free`: `{from, to, minutes, words, fits?}`: 45 minutes or more with nothing in them. `fits` are reminders without a time that could go there (late ones first; the longest free time of the waking day gets them first).
- All-day events, `anytime`, and moments without a time are not on it: a client says them in words by it.

### Moment

What matters now, in one sentence with the scene to draw behind it: `{tone, scene, title, text, until?, card?, block?}`. The first that holds: an urgent message that waits; what starts, or must be left for, within half an hour; what is on (on a train: when it arrives); the usual way home within half an hour (with the next train, from an add-on's glance); that today is over; a person who waits for an answer (a sticker does not); a packed stretch; an empty day (with the weather); how long it is free. `tone` (`morning`, `day`, `evening`, `weekend`, `event`, `night`) is the whole app's colour, `scene` (`night`, `park`, `home`, `office`, `event`, `train`, `road`) the drawing. `until`: when it stops being true, for a client that could not refresh; `card` / `block`: what it is about, opened by a tap. No model writes it.

## From an add-on

- `@addon.day_items`: what comes (a time, or a moment's slot); with `until` it is drawn as long as it takes and stays, under `happening`, while it is under way; `open` is the Dana path its page opens; `@addon.day_past`: what happened since `ctx.since`; `Card(can_wait=…, asks_until=…)`: how long a card asks. `docs/addon-reference.md`.

## Glances

`GET /api/now` also carries **`glances`**: short lines add-ons keep at hand for a place with room for one, today the bottom of the watch face (`../../android/docs/watch-face.md`). `[{source, title, text, note, icon, at}]`, soonest first, at most 12 of an add-on; each is shown until its `at`, so a watch out of reach goes on to the next one by itself. An add-on gives them with `@addon.glance` (`Glance`, `addon-reference.md`), from what it already knows: a job fetches, the hook only reads.

## On screen

The same parts, names and order on the phone and the web; the tokens and components are `docs/design.md`'s.

1. **The sentence** (`moment`) over its scene, with the date. A tap opens what it is about. When its card was answered or its `until` passed before a refresh, the client says what comes next from the track.
2. **What needs you**, only when something does: one row, "3 things need you", who or what, the first letters of the people. The number is the one in the phone's notifications and on the watch (`docs/shade.md`). It opens a page: approvals whole, the first other card open with its buttons, the rest one line each.
3. **Dana suggests** (`ideas`, absent when there is none), one row: the first idea, how many more, a dot while one is new. It opens the ideas (`docs/looks.md`), the first whole with its step and buttons, the others one line each. When nothing needs the user it is the row the eye starts at.
4. **The track** (`track`): the hours, a block for what takes time, a point for what does not, free time as an area with its length and what could go in it. "Tomorrow" is written over it when `today` is false.
5. **Quiet lines**, each only when it holds something, each opening its page: Going on (live activities and jobs that only run), Any time today (`anytime` and moments without a time), the briefing, N good to know (`know`; gone once opened), N can wait (`rest` and `quiet`), Tomorrow, Earlier (`earlier`, with Undo), Without a time (`someday`), and on the web Home (the pinned controls).

**The pages** open beside the day where two panes fit (the phone unfolded, the web from 720 px of room), over it where not. With nothing picked, the second pane shows what needs you, else what Dana suggests, or the next thing on the track, "Could go in your free time" and "Good to know". The page of a block says when and where, opens its `ref` and asks Dana about it; a free time's page lists reminders without a time, each with "At 14:30", which gives it that time (with Undo).

Not on it: Dana's own setup (Settings says it, with its count) and the hidden cards (Settings → Hidden cards; `GET /api/now/hidden`).

**Tapping** an item opens its `ref`: `task` its reminder, `event` the calendar day (or nothing), `call` the call, `watch` the watch, `shopping` the list, `transaction` its context chat, `action` the action log. Unfolded, the phone opens it in the second pane; Back returns to the Day.

**The places** are three, on the phone and the web: **Day · Messages · Library**. Messages is the notifications and chats, first "Waiting for you" (people's messages of the last 24 hours, as its badge counts), then "Worth knowing", then everything else; its badge is `notifications.people` (people waiting for an answer, not notifications). Library lists every other screen by name, nothing removed, with Settings last. A docked field, "Ask Dana" with a microphone, is above the navigation on every place: a tap types, the microphone talks.

| Surface | What it shows of the day |
|---|---|
| Phone, web | All of it. Wide: the day at the left, what was picked or the conversation at the right |
| Power-button sheet | What asks first and what is live, above the talk field, as one short block |
| Incoming call | Who, and what is open with them |
| Watch | The current point first, then what is ahead; approvals only with their "no", as before |
| Car | `queue.first` that can be answered, then ahead; no animation |
| TV, wall tablet | The day (now, ahead, tomorrow) at one side, the home controls at the other; nothing private read out |
| Desktop bar (Omarchy) | `queue.first` as its count, then ahead |
