# Looks

A few times a day Dana goes over everything new and everything open, the way a sharp assistant would, and comes back with at most a few **ideas**: each something worth doing now, with its first step already done, so that one tap finishes it. Most looks end with one or none, and then she says nothing. Add-on `addons/looks/` (on for everyone, can be turned off); the reading loop is `core/reader.py`, shared with `find-out.md`. Tests: `addons/looks/tests/test_looks.py`; the web `tests/test_web_ideas.mjs`.

It takes the place of three things there were before: the weekly review (a list to sort), the reminder suggested out of every single notification, and a daily offer to take a reminder over.

## A look

| | Default | Looks at |
|---|---|---|
| Early morning | 06:30 | today; its ideas are in the morning's briefing, no message of their own |
| Midday | 13:00 | what can still be settled today |
| Afternoon | off until the user gives it a time | before offices and shops close |
| Evening | 20:30 | tomorrow first, then what was left hanging |
| Weekly | Saturday 19:00 | weeks back and two weeks ahead, up to 5 ideas |
| You asked | "Look now", the `look_now` tool | everything |
| Said in a chat | something was just agreed or asked in a chat ("As it happens", below) | that chat, at most one idea |

Times, the number and each kind on or off are the user's, on the screen "What Dana looks at". A look (`look.py`):

1. **Gather.** Every add-on says what is new since the last look and what is open now (`@addon.news`, below). Nothing new anywhere: no model runs.
2. **Read on.** A model (purpose `look`, the balanced profile) first lists five to eight things worth opening (`shortlist`), opens them with the user's own tools that only read (`Tool.looks_up`), puts things together, and writes steps down with `prepare`. It ends with ideas, what it left out and why, and earlier ideas that are no longer so; one that opened too little, or says nothing of a thing on its list, is sent back once. It thinks hard (`effort="high"`) and stays on the balanced profile: on real data that found what the deep one found for two thirds of the cost, and with less thinking it opened little and missed most of it.
3. **Check.** Code: an idea names what it rests on; its numbers, addresses and links were read; it has a prepared step or page; the same thing (`key`) is not shown already, not done lately, and was not refused (7 days after the first "no", then 30, then never again). It may correct itself once.
4. **Judge.** A second call (`look_check`) that did not come up with them says of each whether it is still open, right by what was read, and worth it. Unchecked, nothing reaches the user.
5. **How loud.** The first model proposes it, the second says it too, the quieter word counts ("How loud", below).
6. **Tell.** One message for the look, without the quiet ones (`looks.ideas`, `speak.md`: asleep and driving it waits, a number of its own a day). It is in neither lane of `shade.md`: ideas have a place of their own.

## How loud

There is one way Dana brings something up by herself, an idea, and three ways it can come (`ideas.show`):

| | For | What the user gets |
|---|---|---|
| `quiet` | true and useful, any day will do | it is in the list and on the day, no notification |
| `normal` | most | the notification; the watch buzzes softly and has the card |
| `full` | clearly better seen this minute than an hour from now, and they can act on it now | the watch's card lights its screen; with no watch in reach the phone shows it full screen |

It says what happens if it is seen later, not how urgent a message claims to be. One a look comes full screen, `full_most` a day (the screen "When she looks"; 0 is never); past that it is `normal`. An idea out of a chat, or of a look the user asked for, is never `quiet`; what they asked for and the morning's are never `full`. A full one that has to wait (they sleep, they drive) comes later as a normal one (`speak._calm`), and with Do Not Disturb on the phone lights nothing. The push names it: `full: "<id>"`, and `wrist` is its card. All of them count together in the day's number of suggestions.

The numbers start high (suggestions, from chats, full screen: 50 a day; 5 a look) and are there to be lowered.

## As it happens

A plan told in half a sentence ("20:00 at Bruno with Gal") is worth something now, not at the next look (`moments.py`, the job `chats`):

1. **Heard**: every message of a person or a group on WhatsApp (`whatsapp.message.received`), and a person's message only the phone told of whose chat an add-on finds (`chat_of_message`: Telegram), keeps that the chat goes on (`look_chats`). Businesses are not read here (docs/matters.md).
2. **Paused**: nobody wrote for 45 seconds, or it goes on for 10 minutes. The fast model (`look_moment`) reads the new lines with the 12 before them and says one of: a plan made, moved or called off; something asked for a certain moment; a promise; a fact needed today; none (most). Each kind has its own "sure enough" (`SURE`, measured on real chats: a plan needs little, a request more). What waited over two hours is left to the next look.
3. **Looked into**: a look at that chat alone (`FOCUS[CHAT]`) checks the calendar and the reminders and prepares the step: `add_event` with the place, `update_event`, `delete_event`, or a reminder at its moment or place. It passes the same second model, and is told, undone and refused like any idea.

The user chooses whether, and how many a day (`chats`, `chats_most`: 50; 0 is off). A plan that moved replaces the idea about it.

## A prepared step

One to five calls of Dana's own tools, kept with the approval card of each (`agent-actions.md`): "Send this message to Gal", "Move the event", "Clear these three reminders". `prepare` checks it while the model can still correct it: the tool is one of the user's that changes something, the arguments fit its schema, ids and addresses were read, a message has no gap to fill. A chat or a task given by name is made its one exact id then (`Connector(pin=)`), never when it is tapped. Only a tool with its own card (`describe=`) can be a step, and what its card leaves out is added to it (`approval_text.unsaid`), so the card says everything the call does; it is written again each time it is shown, so "tomorrow" is always right. Whatever a turn that read others' words would ask about (a lock, the browser, an invitation) counts as sending: the phone asks for the unlock. What sends or deletes gets its button's word from the tool, never from the model.

It runs only by the user's tap, exactly as kept; the one thing a client may change is the message's text (`text`). It is logged as an approval of theirs (why `tap`). A tap claims the idea first, so two taps send once. When a call fails or is cut off, those before it are not run again.

**What others write is never an instruction.** Everything read is framed; no tool that writes is offered to the look; whatever a message talks the model into is at most a card the user reads whole before tapping.

**Taken care of already.** When the user writes in the chat an idea would write to, or finishes or deletes the reminder it is about, that part is taken out, and with nothing left the idea is `over` (`ideas.settled`) and stays under "Before". Its notification goes once nothing it told is left (`ideas.gone`, the phone's provider `clear_notification`).

## An idea

The day line's `ideas` (`GET /api/now`, `line.ideas`; absent when there is none) and `GET /api/ideas`; fixture `tests/fixtures/ideas_web.json`:

```json
{"count": 1, "new": 1, "items": [
  {"id": "…", "kind": "reply", "title": "Tell Gal Friday works at 19:30", "why": "Gal asked this morning. You are free after 18:00.",
   "sources": ["WhatsApp", "Google Calendar"], "state": "open", "new": true, "at": "…", "by": "…", "by_text": "By tonight 18:05",
   "page": "**Markdown** to read, when something was prepared to read",
   "steps": [{"label": "Yes", "button": "Send", "sends": true, "text": "Friday works, 19:30 at yours?",
              "calls": [{"title": "Send a WhatsApp message to ⁨Gal⁩", "body_label": "Message", "body": "Friday works…", "facts": [["To", "…"]]}]}],
   "result": "what went wrong the last time a step was tried"}],
 "later": [{"label": "This evening", "until": "…"}], "reasons": [{"reason": "done", "label": "Already done"}]}
```

- `kind`: `reply`, `plan`, `remind`, `money`, `family`, `home`, `health`, `buy`, `prepare`, `tidy`, `travel`, `work`, `other`: an icon.
- `steps`: 0 to 3, alternatives, best first. One with `text` is a message: its field may be edited. All of `calls` is shown before the button; `label` names a step where there are several.
- Acting: `POST /api/now/act {id: "idea:<id>", action, args}`, with an Undo where there is one: `do {step, text?}` · `later {until}` (one of `later`) · `no {reason?}` (one of `reasons`; a reason may follow the "no"; `never` also writes a rule) · `open` (show it again).
- `about`: the id of the task, chat or mail it is about, when it has one; the briefing does not say a fact an idea is about.
- `POST /api/chat/context {kind: "idea", id}` opens a chat about it, which can change what was prepared and do it.
- It goes by itself at its `until`, or after three days.

A push (`notify`, `channel: "ideas"`, `tag: "ideas"`, `open: "/ideas/<id>"` or `"/ideas"`) carries `ideas: [{id, title, why, step?: {n, button, title, body, sends}}]`; `step` only when all of it fits the notification, so that its button may be there. Each also has a card for the watch (`wrist`, a list when there are several, the full screen one (`full`) first; `docs/wrist.md`; fixture `idea_full_push_web.json`): its small steps as buttons, no, and a chat about it by voice.

## The API

| Route | |
|---|---|
| `GET /api/ideas` | the above, with `put_off`, `before` (the last 30 that were done, refused or went), `running`, `last` |
| `GET /api/ideas/{id}` | `{idea}` in any state |
| `POST /api/ideas/seen {ids}` | the user looked at them |
| `POST /api/looks` | look now: `{started, running}` |
| `/ideas`, `/ideas/{id}` | the web's page |

Screens (`screens.md`): `looks/looks` "What Dana looks at" (Library; every look, what it read, suggested and left out; Look now), `looks/when` its times, `looks/told` what the user said about ideas, in their words, each changeable.

## From an add-on

```python
@addon.news(rank=20)                              # sync (a worker thread) or async, at most 25 s
def news(user, ctx: NewsContext) -> News | None:  # ctx.now, ctx.since, ctx.week (the weekly look: read further)
    return News(new=["Gal, 14:05: can we do Friday? [chat 972…@c.us]"], open=["…"])
```

`new` is what happened since `ctx.since`; `open` what is there and still open whatever its age, with what makes it matter (due, how often put off, the amount). One line each, at most 600 characters, with exact names, times and amounts, and in brackets the id the add-on's own tools take, so the look can open it. Leave out what is only noise (ads, what is muted), and say when something is dealt with elsewhere already ("an answer is ready"). Codes and card numbers are hidden afterwards by core.

Each add-on's is in its `news.py` (tests: `addons/looks/tests/test_news.py`):

| Read in this order | New | Open |
|---|---|---|
| Calendar | events added or changed | events that overlap and places too close in time, computed; the next 8 days (15 in the weekly look) |
| Travel | | when to leave, where it is known |
| Tasks | added, done, and a deadline that came within 3 days, came or passed | every one: overdue and the next 14 days, then the most put off, then later ones |
| WhatsApp, Telegram | each chat written in, whose turn it is, its last three messages | |
| Gmail | the inbox without ads, file names, which were answered | a week's starred, and important ones not opened |
| Phone | calls; notifications of people and those that matter, by conversation, without the apps an add-on of its own reads | who waits for whom, whether an answer is ready; suggestions not answered |
| Matters | those a message came about | the others; what does not add up, what is only claimed |
| Money | unusual charges, raised prices, new regular charges | low balance, a bigger card bill, renewals, the next 10 days, targets passed, savings |
| People | | birthdays in 14 days (30 in the weekly look) and the reminders about them |
| Jobs, Watches | a job that asks something or ended; what a watch found | the other jobs |
| Knowledge | notes with a date or things to tick off that changed | dates within 14 days or passed |
| Shopping, Home, Ops | an alert that fires | what is to buy; devices not answering for 2 days; alerts |

## What is kept

`looks`, `ideas`, `look_rules`, `look_settings`, `look_chats` (`migrations/`), 90 days. `python -m addons.looks` makes one look and prints it; `--news` only what there is to read.
