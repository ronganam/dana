# What Dana says unasked

Every message nobody asked for (a refund is late, a page changed, a door was left open) goes through **one place that decides**: say it now, hold it for a good moment, only show it, or leave it out. The user sees each decision with its reason on **What Dana noticed**, and chooses per kind how it is told and how many messages a day they want. No model takes part: the rules are code.

| File | What |
|---|---|
| `core/speak.py` | `Say`, `Decision`, `say()`; the rules (`decide`, pure); the moments (`tick`, `woke`); the briefing's lines |
| `core/speak_choices.py` | Answers, lowering a kind, the offer to raise one, the user's choices (each with Undo) |
| `core/speak_store.py` | The rows (core migration `m0024_speak`) |
| `core/speak_api.py` | `POST /api/says/{id}` |
| `addons/essentials/noticed.py` | Everyone's hooks: the minute job, the wake, the end of a drive, the briefing section, the day's line, the offer card, the screen |

Tests: `tests/test_speak.py`; the phone's event of one with answers and a link: `tests/fixtures/say_push_web.json` (`WRITE_WEB_FIXTURE=1 bin/test test_speak`). What answers a question, a reminder the user set, and an approval are not said unasked and do not pass here ("What passes here, and what does not").

## From an add-on

```python
addon = Addon("money", …, says=(SayKind("late", "A refund or delivery is late", level="moment"),))

d = await speak.say(user, speak.Say(
    "money.late", key="refund:812", title="The refund from the shoe shop is late", text="Expected 3 December, 120 ₪",
    why="Their mail said 14 days", by=None, until=None, link="/money", data={"id": 812}))
d.state, d.reason                                       # "held", "Waits for a good moment"

@addon.still_true("late")
async def still_late(user, key: str, data: dict) -> bool:   # asked right before something that waited is said
    return not refunds.arrived(user, data["id"])
```

- **`SayKind(name, label, level="quiet")`**: the full kind is `<addon>.<name>`; `label` (40 characters) names it on the user's page. `level` is where it starts: `now`, `moment` or `quiet`; the user may also choose `never`. `own_entry=True`: the add-on's `@addon.day_past` already has an entry for the same thing on the day's line, with its own button, so Dana adds none there (it still waits, is said, is in the briefing and on the page as any other). `per_day=10, counted="Prepared answers"`: the kind is counted by itself, for what is acted on from its notification: up to 10 a day until the user chooses another number, none of them among the day's messages, each a message of its own with its buttons (never in "3 things", nor a line of the briefing), said as soon as the user is up or parked. A kind no add-on declares raises `ValueError`; one of an add-on that is off for the user is left out, with nothing kept; what waited is deleted when the user turns the add-on off.
- **`Say`**: `key` says what it is about: the same kind and key is said once (for the 60 days a row is kept), so put in it what makes it new (`f"{plant}:{last_watered}"`). `by`: the last moment it still helps. `until`: after it, it is worth nothing. Both aware. `link`: a path inside Dana; anything with a scheme or a host raises. `data`: plain JSON for `still_true` (at most 12 kB). `message`: a ready `notify.Message`, for a kind that has a push of its own.
- **Words** may be other people's (a shop's name). They are cleaned (one line, no control, invisible or bidi characters), cut (title 120, text 300, why 200) and shown as plain text everywhere. They are in no prompt Dana writes, tomorrow's briefing included; a chat that asks "what's going on?" reads the briefing as others' words (`whats_up` is `untrusted_result`).
- **`@addon.still_true(name)`** is needed for every kind (the add-on does not load without it: anything may have to wait for the morning). By name, so what waits survives a restart. `False`: never said. An error, no answer in 20 seconds, or `None`: no message, only shown.
- **`Decision(state, reason, moment, id)`**: `state` is `said`, `held`, `quiet` or `dropped`.

## The rules

The first that matches wins (`speak.decide`):

| | When | What |
|---|---|---|
| 1 | The user chose never for the kind | left out |
| 2 | The same kind and key was said, waits, was shown or answered | left out |
| 3 | `until` passed | left out |
| 4 | The kind is quiet, or the user wants no messages (0 a day) | shown quietly |
| 5 | `by` passed | shown quietly |
| 6 | Asleep | waits for the morning; shown quietly when `by` comes before it |
| 7 | Driving | waits until the drive ends, unless `by` is within 20 minutes |
| 8 | `by` comes before the next moment | said now: one of the day's number while there is room, then one of the extra ones; after those, shown quietly |
| 9 | The kind is `now`, and the day's number is not used up | said now |
| 10 | The kind is `moment` | waits for the next moment |
| 11 | The kind is `now`, the number is used up, and it has a `by` | waits for the next moment: a thing with a deadline is never lost to the number without its chance under rule 8 |
| 12 | Otherwise | shown quietly |

- **Asleep**: `wake.presence`; when nothing tells, 22:00 to 08:00 counts as asleep until a wake is confirmed.
- **Driving**: the last car signal is "enter", under 3 hours ago.
- **The day's numbers** are the user's to choose on **How Dana tells you**, each 0 to 50: the messages (3 until they do), the extra ones for what cannot wait (3), and one for each kind counted by itself (`phone.answer_ready`: 10), which has no extra ones. The day turns at 04:00. Things told together count once; what a briefing says does not count. What cannot wait uses the number first, then the extra ones, whether it is said at once or at a moment that comes after the number is used up; so a day has at most both together (and what the user asked to hear again).
- One transaction reads the day so far, decides and writes the row; the message goes out after it. So two events at once never say a thing twice or pass the number, and a crash in between loses a message rather than repeating it. A message no channel delivered is shown quietly instead ("Dana could not reach you, so it is only shown").

## Said aloud

What is heard is not what is written: a voice that reads "Team daily 11:00" beside a Hebrew line is hard to follow while driving. `core/aloud.py` turns facts into a few words to be heard: `aloud.say(user, facts, where)` has a model (`said_aloud`) tell them in the user's first language, two or three short sentences, names and titles as people say them in it, hours in words. The code checks what comes back (at most 45 words, no digits, marks or links, no Latin letters in a language with a script of its own), has it written again once, and otherwise gives "": silence rather than a mix.

**The start of a drive** (`addons/essentials/drive_brief.py`, `POST /api/car/start` → `{say, aloud}`, the wire form `tests/fixtures/car_start_web.json`) and "catch me up" in the car (`whats_up` there answers only `{say}`, said word for word) tell at most three things. An add-on gives what it knows with

```python
@addon.provide("drive_facts")
def for_the_drive(user, now) -> list[Fact]:      # core.aloud.Fact(key, text, rank); sync or async, 4 seconds
```

`key` is what it is about (two add-ons may add to one: the event and the way to it), a lower `rank` is told first. Today: the next event within three hours (10) and the way to it (11), the last two people who wait for an answer or called, within 12 hours (20), an idea out of a chat (25), reminders within two hours (30). Nothing about the home, work alerts or Dana herself. What was told at the start of a drive is not told at the next one for four hours; asked for, it always is. The user chooses on "How Dana tells you" ("A few words when you start driving"): said, only shown (`quiet`), or never.

## The moments

| Moment | When |
|---|---|
| The wake | What waited is said in that morning's briefing, word for word, and never pushed as well. Without a briefing for the user it is one message at the wake |
| Getting home | 5 minutes after arriving, while still there |
| The end of a drive | At once |
| 12:30 and 18:30 | For whoever had none of the above (each up to 2 hours late: asleep, driving, a restart) |

At a moment everything that waits is asked `still_true`, and what holds goes out as **one** message ("3 things"). When the day's number is used up it waits for one more moment, then is only shown; one whose `by` is still ahead goes on waiting, and is said as one that cannot wait (rule 8) when its last moment before `by` has come. While a briefing is being written or sent nothing is said at a moment, also when it began after `still_true` was asked: the briefing says it, or the next moment does. Each moment is used once, also across a restart (`system_marks`, `speak:<user id>:<moment>`; they go with the user). `speak.tick(user)` does this every minute.

A **briefing** that was never delivered told nothing: what waited is then said at the first moment. The briefing's section is `noticed`: up to 6 things that waited, each its own point before those the model writes, and one last point, "Also noticed: …", with the quiet ones of the last 2 days the user has not seen. *Seen* means told in a delivered briefing, answered or opened.

## Answers

`POST /api/says/{id}` `{"answer": "useful"}` → `{"ok": true, "message": "Good to know", "undo_id": "…"}`; `{"ok": false, "error": "…"}` with 400 (not an answer), 404 (not the caller's) or 409 (it cannot be taken). Signed in like every route.

| Answer | What it does |
|---|---|
| `useful` | Kept |
| `knew` | Two in a row (`knew` or `less`) since the kind's level last changed lower it one level: now → at a good moment → quietly |
| `less` | The kind is shown quietly from now on |
| `later` | Said again at the next moment, even when the number is used up; once per thing |
| `open` | They opened it: no opinion, no Undo |

The page says why a kind was lowered. Dana never raises one herself: a quiet kind with 5 `useful` of its last 7 answers gets a Now card that asks (`say_more:<kind>`, under "can wait"). Every answer and choice has an Undo.

**The push** is an ordinary `notify` event with two more keys; an app that does not know them shows the notification as it always did:

```json
{"title": "The refund from the shoe shop is late", "text": "Expected 3 December, 120 ₪", "tag": "say-5f0c…",
 "channel": "messages", "open": "/money",
 "say": {"id": "5f0c…", "answers": [{"answer": "useful", "label": "Useful"}, {"answer": "knew", "label": "I knew"},
                                    {"answer": "less", "label": "Less like this"}]}}
```

`open` only when there is a link. Several things in one message carry neither: it opens the day. A browser's notification has two buttons (`say:useful`, `say:less`) and `data.say.id`; room screens and Telegram get the words only.

## What passes here, and what does not

The kinds Dana's own add-ons declare, and where each starts:

| Kind | Starts | Why | Until when it helps (`by`), and what makes it no longer true |
|---|---|---|---|
| `phone.answer_ready` | now | Someone asked and still waits after a quarter of an hour, and the answer is there to send; counted by itself. Said again, in the same notification, at the question's deadline | The end of the last day they ask about; the question was answered, the answer changed, or they wrote after it |
| `phone.loop_due` | now | It is about someone waiting for the user, on the day or at the hour they were promised | The end of the day for a date, 2 hours after a time; the loop was answered, done or put off |
| `phone.loop_done` | now | A yes or no, answered with one press on the watch; counted by itself. Once for each thing that made it look done | Worth nothing after a day (`until`); it was answered, or no longer looks done |
| `tasks.done_question` | now | The same about a reminder; a newer sign asks no second time while one waits | Worth nothing after a day (`until`); it was answered, or the reminder is done |
| `phone.call_suggestions` | now | The call just ended and is still in mind; a card for each on the watch, or, with none in reach, the phone opens its review; counted by itself | Worth nothing 6 hours after the call (`until`); every suggestion was answered |
| `money.low_balance` | now | Money can still be moved, and a payment that bounces costs | The start of that day; the forecast no longer goes below the line |
| `money.unusual` | now | An unknown or a double charge is easiest to stop on the day | None; the user answered it, or something explains it |
| `homeassistant.left_on` | now | Everybody left and something is still on; counted by itself (`docs/left-on.md`) | 15 minutes; it was settled, went off, or somebody is home |
| `travel.leave` | now | Missed the same day: said about 15 minutes before leaving, and once more when it is time and they are still there; counted by itself | The leaving time (the start, when it is late already); the event moved or is gone, or they left (`docs/travel.md`) |
| `travel.early` | moment | Leaving before 08:00 is of no use at 05:25 to who sleeps: said the evening before, once | 21:45 that evening; the event moved or is gone (`docs/travel.md`) |
| `money.salary` | moment | Worth asking about, not worth stopping for | None; it arrived |
| `money.renewal` | moment | Two weeks ahead: there is time to compare prices | The start of that day; it moved |
| `money.card_bill` | moment | Days ahead, and nothing to do at once | The start of that day; it is no longer bigger than usual |
| `money.price` | quiet | Good to know, rarely to act on | None; the price changed back, or it is no longer new |
| `money.move` | quiet | An idea for the month; Now shows it too | None; the month ended, or the idea was answered |
| `pages.broken` | moment | A page the user waits on can't be read any more, so its watch is paused; nothing to do this minute | None; the watch is on again, or gone |
| `tasks.marked_done` | quiet | Dana did what the user would have done; the day's line has "Not done" (`own_entry`) | None; it was opened again |

The money kinds are told by the default money watches (`docs/money.md`): a watch an add-on made with a `say_kind` hands its words here instead of sending them, until the user changes what it does (`docs/watches.md`).

Where a message shows ("Needs you" or a quiet notification) is `docs/shade.md`: a kind that asks for the user is declared with `SayKind(needs=True)`.

Every other sender goes straight to `core.notify.send` (or the phone's `push`), because the user asked for it or it is not a message:

| Sender | What | Why not here |
|---|---|---|
| `addons/tasks/triggers.py`, `addons/phone/reminder_group.py` | Reminders | The user set the moment |
| `addons/watches/actions.py` | The user's own watches; that a watch was paused because its app is gone | They asked to be told each time; a watch that stopped would be missed |
| `core/followup.py` | Approvals and what became of them | Dana cannot go on without the answer |
| `addons/jobs/runner.py`, `addons/browser/agent.py` | A job or a browser task that needs the user or ended | The user started it |
| `core/briefing.py` | The briefing | They have times of their own, and the briefing says what waited here |
| `core/briefing.py` | Meeting cards | Tied to the minute the meeting starts, and shown, not told |
| `addons/phone/notifications/digest.py` | The digest of notifications, on Telegram | At the hours of its setting; the phone's app shows none (what needs the user is there by itself, `docs/shade.md`) |
| `addons/phone/notifications/escalation.py` | Urgent notifications, said again when not seen | Someone else said it, and it is urgent now |
| `addons/phone/notifications/actions.py`, `addons/phone/notifications/voice.py` | A button pressed on a notification; the words of a voice note | The answer to a press; the message itself, readable |
| `addons/money/otp.py` | A sign-in code is needed; signed in | The user is signing in, and the code runs out |
| `core/connector/notices.py` | A connected app's first call, a new address, a limit reached, wrong keys, an end date a week away | Security: never held or lowered |
| `core/live.py` | Live activities | A state that is shown while it lasts |
| `addons/shopping/lists.py`, `addons/shopping/events.py` | An invitation to a list; a shared list that changed | From another person; the second is silent (the screens reload) |
| `addons/tasks/hooks.py`, `addons/tasks/evidence.py` | `reminder_clear` | Silent: takes a reminder off the devices at once |
| `addons/phone/hooks.py`, `addons/phone/api.py`, `core/notify_api.py` | Zones changed; a test message | Silent; the user pressed the button |

A new message nobody asked for gets a kind, never a line in the second table.

## Where it shows

- **The day's line** (`docs/day.md`): an `earlier` entry of kind `noticed` for each thing said or shown, but those of a kind with `own_entry`.
- **What Dana noticed** (`/screens/essentials/noticed`, `docs/screens.md`): what waits, was told, shown quietly or left out in the last two weeks, each with why; then the kinds whose level changed, each with **Put back** (the level it started at). A thing opens with its text, how Dana knows, what became of it, **Open** (its `link`) and one button per answer. **How Dana tells you** (`noticed_how`, the last row, and an entry of its own in the Library) holds the day's numbers and how each kind is told.

## Tables

- `says (id, user_id, kind, key, title, text, why, link, data, state, reason, moment, by_at, until_at, created_at, said_at, seen_at, answer, answered_at)`: `moment` is what a waiting thing waits for (`morning`, `drive`, `next`, `last`: one moment passed it over, `later`: the user asked) or when it was said (`now`, `deadline`, `wake`, `briefing`, `home`, `drive`, `midday`, `evening`); `said_at` is also when a quiet one was shown. Rows are kept 60 days.
- `say_kinds (user_id, kind, level, why, updated_at)`: only kinds whose level was changed.
- `say_settings (user_id, per_day)` (the messages) and `say_numbers (user_id, name, per_day)` (core migration `m0026_say_numbers`; `name`: `urgent` or a kind counted by itself): only numbers the user chose.

Nothing here is offered to connected apps.
