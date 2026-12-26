# What reaches the user's notifications

Dana may tell a user a lot. What must stay clear is **what needs them**. So everything told goes to one of two places, and one list, with one number, says the same thing on the phone, the day, the home screen, the watch and the web: when it says nothing, nothing has to be looked at.

- **Needs you** (`need`): one notification per open thing, titled with what to do ("Answer Maya", "Call back Gal"), with the buttons that do it. The only place that makes a sound. It goes when the thing is handled, wherever that happened (in Dana, in the app it came from, by answering in WhatsApp oneself), or when its time passed.
- **Good to know** (`know`): one silent notification for all of it, redrawn in place. Opening or swiping it away empties it; everything told stays in the "Good to know" screen for 14 days.
- **Not at all** (`off`): the user's own choice for a kind; it is on no device.
- What is **running** (trains, timers, coding sessions) is a live activity (`docs/live.md`) while it lasts. One that asks something (`Activity.needs`) is among what needs the user; how it ended is good to know.

Code: `core/shade.py` (lanes, notes, the list, sending), `core/shade_api.py`, core migration `m0027_shade` (`shade_kinds`, `shade_notes`), the screens in `addons/essentials/shade_screens.py`. Tests: `tests/test_shade.py`; the Android app reads its fixture `tests/fixtures/shade_web.json`.

## Sending

```python
await notify.send(user, notify.Message(
    text="…", kind="notify", data={"title": "Your train changed platform", "text": "…", "open": "/rail", "tag": "watch-12"},
    about="watch.12", label="Train to work", lane=shade.NEED, hours=2))
```

| Field | What |
|---|---|
| `about` | The kind of thing told. The user moves kinds, so name it as finely as they would want to choose. Without one a message is in no lane: a silent event (`reminder_clear`), or a code to type in |
| `label` | The kind in the user's words, on the menu |
| `lane` | `need` only when the user has something to do. Something finished, arrived, signed in or changed is `know` |
| `card` | The need the message is about when the day already has it (`task:<id>`, `loop:<id>`, `approval:<session>`): then it gets no note of its own, and goes with the card |
| `hours` | How long it counts (default 24) |
| `ref` | What it is about, to take it back: `shade.settle(user, ref=…)` or `settle(user, tag=…)` when it is over |

`shade.route` applies the user's choice, writes the message down as a **note**, and puts `lane` and `need` (its key in the list) in the push. A need without a card gets one on the day (`note:<id>`, "Got it", and "Open" when it leads somewhere). The same `tag` again is the same note, told again (`rev`). What Dana says unasked passes `core/speak.py` first; its `SayKind(needs=True)` says which kinds ask.

## The list

`shade.needs(user, cards, first)`: the cards that ask on the day (`line.queue.first`, `docs/day.md`), one entry per thing, then the live activities that ask. A card about several things (Open loops) lists them itself in `asks`, each with its own `about`.

```json
{"at": "2026-12-15T10:00:00.120+00:00", "count": 2,
 "needs": [{"key": "loop:3", "card": "loops:open", "title": "Answer Maya", "text": "Are you coming on Friday?", "open": "/loops",
            "tag": "answer-3", "rev": 1, "answer": {"loop_id": "3", "options": []}, "phone": "", "elsewhere": true,
            "acts": [{"id": "loop:3", "action": "done", "label": "Done"}]}],
 "know": {"count": 1, "ids": ["9f…"], "open": "/screens/essentials/told", "lines": [{"title": "Arrived at Work", "text": ""}]}}
```

- `key` names the thing on every device; `rev` rises when it is told again. A note's act carries the telling it answers (`note:<id>@<rev>`, on the card `args.rev`): a late "Got it" to an older one is refused (409) and the newer still asks.
- `more`: the keys of what needs the user beyond the 24 sent (`NEEDS_MAX`); `count` has them all. A device keeps what it already shows of them.
- `partial: true`: something could not be read just now (an add-on's cards failed). A device takes nothing away for it.
- `elsewhere`: another app's own notification is there for it (the WhatsApp message itself). It counts, and the phone shows no second one.
- `acts`: what settles it, for `POST /api/now/act`. `answer`: a prepared answer (`docs/notifications.md`). `phone`: a number to call.

It is in `GET /api/now` as `line.needs` (`{count, items}`) and `line.know`, in `GET /api/shade`, and in the **`shade` event** the phone gets when it changed (`shade.touch`, once per 1.5 s; a tick each minute sends what changed by time alone; after every push that asks, `shade.told`, so the devices also learn when that is over). Always the whole state: a device takes away what is no longer listed and quietly draws what it misses. `at` tells it what it was told after the list was made.

`POST /api/shade/seen {ids}` → `{ok, count}`: these good-to-know things were seen.

## The user's choices

**Good to know → Where notifications show** (Good to know is in Library; "What Dana noticed" links there too): the three groups, each kind in its own; the ⋯ of a kind moves it, with Undo. A kind that never came is offered only when an add-on declares it; one that has not come for 60 days is no longer listed. Moving a kind out of "Needs you" takes it off the count everywhere, not off the day. Live activities that ask are the kind `<addon>.asks`.

## Full screen

Taking the whole screen is for a person who needs the user urgently and for what is missed within minutes (`addons/phone/notifications/escalation.py`, `takes_over`): the apps in `NOTIFICATION_URGENT_APPS`, the user's own `alert` rule, a person in a chat, or a kind the user asked to be alerted for again. An urgent message from a bot or a system is a notification like any other.
