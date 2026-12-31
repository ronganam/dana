# How you write

The `style` add-on learns how the user writes from the places they turn on, and writes messages that sound like
them. It is on by default and learns nothing by itself: every source is off until the user turns it on. Nothing
it writes is sent by it.

Code: `addons/style/`. Tests: `bin/test test_style` (rules, learning, writing, screens) and `bin/test
test_style_sources` (what WhatsApp, Telegram and Gmail give). How good the texts are with a real model:
`development.md`, "Evals of proactive Dana".

| File | What |
|---|---|
| `words.py` | the text rules, all in code: a message's language, which messages are the user's own words, hashes, masking |
| `measure.py` | what is counted about the messages of one kind and language |
| `sources.py` | the sources on offer, and the add-on's own two (typed to Dana, pasted samples) |
| `learner.py` | a learning: read, leave out, count, one model call a card, keep |
| `compose.py` | writing as the user: one model call, then checks |
| `prompt.py` | the line in Dana's own prompt |
| `store.py` | the tables |
| `tools.py`, `screens.py`, `hooks.py` | `draft_as_me`; the screens; the jobs and providers |

## Sources

An add-on gives sources with `@addon.provide("style_source")`: `def f(user) -> list[StyleSource]`
(`core/addons/hooks.py`). A source has `items(skip_chats, limit)` → `StyleItem`s newest first, and may have `chats()`
(for leaving some out) and `count()` (how many it would read, when that is cheap). It is listed only while its add-on
is connected; one that was on and is not connected keeps its switch and what it gave, and the page says "Not
connected".

| Source | What it gives |
|---|---|
| `whatsapp` | what the user typed in the 40 most recently active chats, at most 40 a chat (docs/whatsapp.md) |
| `whatsapp_voice` | voice notes the user recorded that Dana transcribed; kept in memory only, so since the server started, at most the last 256 of everyone's |
| `telegram` | the same as WhatsApp's from their own Telegram account: people and groups, no channels or bots |
| `gmail` | mail they sent in the last year, without the quoted chain, forwards, calendar answers and the signature |
| `typed` | what they typed to Dana (kind `dana`): for understanding them, not for messages to people |
| `samples` | messages or mail they pasted on the page (of chats: a message a line) |

Calls are not offered: a call's transcript does not say who is speaking. The page says so.

## Kinds and languages

Everything is learned per **kind** (`register`: `chat` one person, `group`, `mail`, `dana`) and **language**. The
language goes by the share of letters in each script: a message is in its non-Latin script from 35 %, so Hebrew with
English words in it is Hebrew. Two languages of one script cannot be told apart; the first of the user's own is taken.

## Learning

Nightly at 04:20 when a week passed since the last, and on "Learn now" (then the monthly budget does not hold it). It
runs in the background; the page shows what it does.

1. **Read** at most 400 messages from each source that is on, at most 150 s each. One that fails keeps what was learned
   from it before, and the page says so.
2. **Leave out** (`words.own_words`, `learner._sort_out`): older than 12 months, left-out chats, forwards, links alone,
   codes, long digits, program code, pasted text over 1,200 characters, long texts repeated word for word, and what
   Dana wrote: every draft (by its hash) and every message or mail the user approved for Dana to send (from the action
   log, as long as it is kept). Whether the user dictated an approved text is not recorded, so dictated ones are left
   out too. A mail Dana drafted into Gmail and the user sent from there is not recognised.
3. **Count** (`measure.py`), from 5 messages of a kind and language: usual length, messages in a row (not of pasted samples, which have no times), emoji, closing
   punctuation, greetings, sign-offs, laughter, usual short answers.
4. **Describe**, from 25: one call (`style_learn`, balanced) sees at most 120 masked messages taken in turns from every
   source and chat, the counts, and where the user changed Dana's drafts. It writes the **card** (at most 900
   characters, in English, quoting the user's words as they are; for Hebrew also the grammatical gender they use of
   themselves) and names up to 12 examples by id. Code keeps only ids it showed, and masks everything again. Below 25
   there is no card; pasted samples are still kept as examples.

**Masking** (`words.Masker`): names (from `known_names` providers: people, contacts; whom the messages went to; chat
names), numbers, addresses, links and mail addresses (in a card's own words a small count stays: "1-2 lines") become `[name]`, `[number]`, `[address]`, `[link]`, `[mail]` before
the model sees anything. An example that still holds a long number, a code or a link is dropped. A name nobody saved is
not known to code; the model is asked for examples that say nothing private, and the user can remove any.

**A card the user edited is theirs**: a newer one waits beside it (`next_text`) and the page offers both. Turning a
source off removes its examples and every count and card learned with it, and learns again without it; an edited card
stays. Leaving a chat out does the same for that chat.

## What is kept

Counts, cards, masked examples and the user's choices; never the messages. Tables (each per user): `style_sources`,
`style_skips`, `style_measures`, `style_cards`, `style_examples` (a removed one keeps only its hash, so it is not
picked again), `style_samples` (as pasted), `style_drafts` (the texts of drafts and what was sent for 60 days; their
hashes for 400, longer than a learning looks back, so Dana does not learn from itself). "Forget everything" empties
them all. **Turned off** in Add-ons, the texts of drafts and of what was sent go at once; what was learned stays for when it
is on again (nothing reads it meanwhile), and the page says so beside "Forget everything".

## Writing

`registry.provider("write_as_user", user)` → `async def f(user, DraftAsk) -> Draft | None`. `channel` is WhatsApp, Telegram or Gmail, or any other app's name with its `register` (`chat`, `group`, `mail`). One call without tools
(`style_draft`, balanced; the budget holds it unless the user started it) sees the card, the counts, the examples, the
thread, and `own`: the user's latest messages **in that same chat**, never another's (nor Dana's drafts they sent),
given by the caller and not kept. The thread, the names and the facts are framed as others' text. A chat with nothing learned uses what was learned
in groups, and the other way round. In a language with no card of its own the card of another one is used, for the manner
and not its words. With every source off it writes plainly and short.

It answers only from the thread, the facts and the request. What it does not know comes back in `missing`, never
invented. When the very thing they asked for is missing, the text is a holding line ("I'll check and let you know"), without
saying when. A yes or no question or a request ("can you send me…?") gets two options, "Yes" and "No" (the one the facts point to first: `likely`), the no without a
reason nobody gave; a choice between times or things does not. With `DraftAsk(choices=True)` (whoever offers buttons: prepared answers, suggested replies) any
other question gets two answers that differ in what they say, each with a short label of its own ("After 18:00", "Ask where"); when only one can honestly be said, or passes the checks, one. `Draft.about` says what their message is about (plan, favour, fact, opinion, talk), `Draft.by` the last day an answer is of use. Asked for a code, an account's password or a card number, it says no. It answers the moment first (sorrow, a complaint) and
fits the other side's grammatical gender, as far as it shows. A word of address (bro, dear) is used only with somebody the
user calls that in that very chat, never because the card has it. Code then checks each text: the language, at most 2.5
times the usual length (with a floor), no blank to fill in, no link and no number that was not given, and a mail longer
than 60 characters not all on one line. What fails is
asked for once more with the reasons; then the answer is None, as it is when the model fails or the budget is spent.

`draft_sent` (`def f(user, draft_id, text) -> bool`) tells the add-on what the user really sent. Where it differs, the
next learning sees both.

**In chat**: `draft_as_me(to, about, channel)` finds the chat through the channel's add-on (`chat_thread`), and returns
the text framed as made from others' words. The ordinary send tools send it, after the user's OK. Nothing here is offered
to connected apps.

`chat_thread` (`source=` the channel): `async def f(user, to, limit) -> {to_key, name, messages}`, `messages`:
`{id, at, from_me, sender, text}` oldest first (`at`: ISO), None when they could not be read; `ValueError` with a
sentence when no chat or several match. Mail also gives `address`, where an answer goes. `to` is a name or a `to_key`. For mail the `to_key` of a name is its address;
with a mail's id (a message's `id`) as `to`, it is that id, the conversation is the one it is in, and `name` is whom an
answer goes to, with its address.

`chat_of_message` (`source=`: `telegram`): `async def f(user, name, text, at, chat_id="") -> {chat_id, message_id} | {from_dana: True} | None`: where
a message that only a phone's notification showed was written. By those very words, written within 5 minutes of it by somebody of
that name; never by the name alone, and None when two chats fit. With the chat known already (`chat_id`): the last thing they wrote there then. `from_dana`: it is Dana's own bot.

**Sending.** `send_text` (`source=` the channel: `whatsapp`, `telegram`, `gmail`): `async def f(user, to_key, text, *,
reply_to="") -> str`, the sent message's id ("" when the app names none); `ValueError` in plain words when it was not
sent; `core.addons.MaybeSent` (a `ValueError` of its own) when nobody knows: no answer in time, a broken connection, an error of the
service's own, only a part of a long text sent. Whoever asked for the send keeps its mark after a `MaybeSent`, so the next tap
does not send twice, and shows its words; "What Dana did" and the day's line say "It may have been sent". `to_key` is an id, never a name: a chat's, or for mail the message that is answered (to the
one address `gmail.md` describes). It is called only from an action the user tapped, with the text and the recipient they
saw, and logs in "What Dana did" as what the user did ("You sent a WhatsApp message to Noa", `action_log.tapped`; on the
day's line it is theirs too). The send tools share its code. Prepared answers use it
(`docs/notifications.md`) and so does writing to a business (`docs/matters.md`).

`chat_contact` (`source=`: `whatsapp`, `telegram`): `def f(user, chat_id) -> {own, number}`, from what Dana already has (no network): the
name the user has for the other side of a chat, and its number's digits, "" when there is none. Anybody can call
themselves by the name of somebody the user knows, so a screen names them with `helpers.shown_as(own, called, number)`:
the user's own name; else the name they chose with the number beside it; else "someone who calls themselves Maya Levi".

## In Dana's prompt

One line of at most 400 characters (`prompt.py`), made by code: what was counted (length, laughter), and the user's own
words of at most three words each that code found in at least 3 different messages they wrote (`count`; pasted samples do
not count). **Nothing a model wrote is in it**, a word's meaning neither: the line stands in the system prompt, and a
model that read a pasted text could be made to write an order there. The card, the meanings and the examples go only to the
writer, which has no tools, and to the page. It is cached and rebuilt after each change.

## The screen

"How you write" (`core/screens.py`): what Dana learned comes first, the cards (editable) and the examples (each removable,
with Undo); "Try it" (paste a message, see the answer; nothing is sent or kept but the draft's hash and text as above);
the sources with their switches, a source's page with its left-out chats, or the samples; "Learn again"; "Forget
everything". Before anything was learned the sources come first, and "Learn now" is the page's one filled button while a
source that is on was not learned from yet. A card the user edited stays when its source is turned off.
