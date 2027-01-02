# Cards for the watch

What can be answered with one press comes to the user's watch as a card: what happened, the one or two answers it takes as big buttons, and a microphone to say something else about it. `core/wrist.py` makes one; the message that tells the thing carries it in its `data` as `wrist`, beside what the phone shows.

```python
data={..., "wrist": wrist.card("left_on-12", "The bedroom AC is still on", kicker="Nobody is home",
                               options=[wrist.act("Turn off", "left_on:12", "off")],
                               no=wrist.act("Leave on", "left_on:12", "keep"), talk=("left_on", "12"))}
```

| Field | What |
|---|---|
| `id` | the card's own: the same id again takes its place. The same as the notification's `tag`, so `notify_clear` takes both away |
| `kicker`, `title`, `text` | one short line over it, what happened, one line under it |
| `options` | up to three buttons: `{label, text?, act: {id, action, args?}}` (a Now action, `POST /api/now/act`), `{label, navigate}` (the way to an address or a point, in the phone's map app) or `{label, open}` (a page of Dana on the phone). `text`: every word it sends or does, whole; one of more than 400 characters has no button (`wrist.fits`) |
| `no` | the quiet button, a Now action; without one the card only closes |
| `talk` | `{kind, id}`: the microphone starts a chat about it by voice (`@addon.context(kind)`, `POST /api/chat/context`) |
| `until` | when it goes by itself |
| `full` | it lights the watch's screen at once. For what cannot wait a minute; else the watch buzzes softly and the card is there when the wrist is raised |

The phone passes the card to a watch in reach whose app knows cards (`android/docs/wear.md`, "Cards"), does what its buttons say, and keeps its own notification to itself then, so one thing buzzes once; the phone's has the same one-press buttons. With no watch, or one that did not answer in two seconds, the phone tells it as before. When one is answered on the watch, the next that waits takes its place at once. The watch never talks to the server and knows nothing of what a card is about, so any add-on can send one.

A message that tells several such things has a list of cards as `wrist`, the one that matters most first: the watch buzzes once, for that one, and the others wait behind it. Each has an `id` of its own (`idea:<id>`, `sug:<id>`), so each goes as it is answered, wherever that was.

## Who sends one

| Card | When | Buttons | Full |
|---|---|---|---|
| Somebody waits for an answer (`addons/phone/drafts.py`) | with the notification `phone.answer_ready` | the two prepared answers, whole | no |
| What Dana suggests, out of a chat or a look: a card for each idea that is not quiet (`addons/looks/ideas.py`) | with the notification `looks.ideas` | its steps ("Add"), No | when both models say it can't wait (`looks.md`, "How loud") |
| What came up in a call that ended: a card for each suggestion (`addons/phone/now_cards.py`, `on_the_wrist`) | `phone.call_suggestions`; worth nothing 6 hours after the call | Add (or what it changes), No; the one "Got it" for a warning | no |
| A reminder looks done (`addons/tasks/evidence.py`) | `tasks.done_question`, as it is noticed | Done, Not yet | no |
| A promise from a call, or what somebody owes the user, looks done (`addons/phone/loops_hooks.py`, `ask_done`) | `phone.loop_done`, within a minute, once it shows | Done, Not yet | no |
| Something was left on at home (`addons/homeassistant/left_on.py`) | `homeassistant.left_on` | Turn off, Leave on | no |
| Time to leave (`addons/travel/plan.py`) | `travel.leave`, about 15 minutes before | Navigate | no |
| | the leaving time came and they are still there | Navigate | yes |

Each is a kind the user chooses about on "How Dana tells you" (`speak.md`): the card comes and goes with its message.
