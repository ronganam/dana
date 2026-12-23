# Matters

The `matters` add-on finds bookings, orders, deliveries, refunds, visits, appointments, invoices, quotes, renewals,
documents and warranties in the messages businesses send, follows each until there is proof it is finished, and says
when something does not add up. It is on by default. A wrong alarm costs more than a missed one: whatever is not
certain is silent.

Code: `addons/matters/`. Tests: `bin/test test_matters` (`test_matters_rules.py`: every rule as a table on plain values;
`test_matters.py`: from a message to what is said, with fakes for the model, the calendar, the statements and the
channels). How much is found with a real model: `development.md`, "Evals of proactive Dana"; run it before and after a
change to the question in `extract.py` or the words in `prefilter.py`.

| File | What |
|---|---|
| `prefilter.py` | which messages are read at all: code only |
| `extract.py` | the two questions to a model |
| `moments.py` | days and hours as messages write them, and whether one is really written |
| `records.py` | checking an answer against its message, joining, the words people read |
| `checks.py` | what does not add up: pure functions |
| `closing.py` | what proves a matter finished: pure |
| `store.py` | the tables |
| `work.py` | from a message to a matter, the looking over, the fixes |
| `write.py` | writing to the business |
| `hooks.py`, `screens.py` | events, jobs, `still_true`, the cards in Now; the screens |

## How it works

1. **A message comes** (an event of another add-on). `hooks.py` makes an `Incoming` of it and `work.offer` keeps it in
   `matter_queue` when the prefilter lets it through. No model is asked here.
2. **It is read** (job `read`, each minute, oldest first): mail is fetched whole and judged again, a copy of a message
   already read is attached to its matter with no question, else the model is asked for the records in it.
3. **Each record is checked** against the message (`records.validate`) and joined to a matter or made one.
4. **The matters it touched are looked over** (`work.review`): closed on proof, checked, and what is new goes to
   `core.speak.say` (`speak.md`). The job `look_over` does the same for all of them every half hour (the calendar at most
   once an hour, for what is within 14 days), `whole` daily at 05:10 for everything.

The queue is a table, so a restart loses nothing: a message leaves it only when it is done with.

## What is read

| From | Which | An answer goes to |
|---|---|---|
| Mail (`gmail.email.received`, then the provider `mail_text`) | not sent by the user, not what Gmail sorts under promotions, social or forums (unless it has an order's or a booking's number) | the mail, at the one address `answer_address` gives (`gmail.md`); nowhere when there is none |
| WhatsApp (`whatsapp.message.received`) | one-to-one chats, not the user's own messages | the chat |
| SMS and app notifications (`phone.notification.sorted`) | not groups, not what the phone's sorting calls a promotion, social media, news, smart home, the device or security; not mail apps while Gmail is connected, not WhatsApp while WAHA brings its chats (the event leaves those out) | nowhere: the text to copy |
| Calls (`phone.call.ended`): title, summary and what was agreed | only with someone who is not among the user's people or contacts | nowhere |

**Personal chats are not matters.** `prefilter.left_out` decides in code, and says why:

- The sender is a **business for certain** when WhatsApp names it a verified business, an SMS has a name or a short code
  instead of a number, a mail came from a machine (no-reply, or Gmail's "updates") or an office (`orders@`, `info@`) at a
  domain of its own, its name says a place of business ("Oak Garage", "מרפאת …", also when saved as a contact), or it is an
  app's own notification. Everybody else may be a person.
- Someone in the user's people or contacts (`known_names`) is a person.
- Another sender who may be a person must **write as a business does**: "your booking", "dear customer", "הזמנתך", "נקבע לך
  תור", or an order's number.
- Every message must use the words of a booking, an order, a refund and so on, and have a number or a day. From a
  business, a day with an hour is enough without such words; not from an app's own notification (a match, a show).
- Left out: sign-in codes; a text that gives orders to an assistant; and, unless it has an order's number, advertising
  ("20% off", "מבצע"), notices of banks and cards, and what is said to everybody ("dear residents", an app's notification
  that speaks of nothing of the user's).

Only the first 6,000 characters of a message are looked at, and its patterns are linear, so no text can hold the server.

Nothing older than 3 days is read, so an account just connected does not bring its past.

**Limits**: at most 40 questions to a model a day per user (`matter_calls`; the rest waits for the next day), one second
try after 10 minutes, and while the month's budget is spent (`usage.md`) messages wait. Both are looked at before a mail
is fetched, so one that waits is not fetched every minute. What waited a week is let go.

## What counts as written

The model (`matter_read`, the fast model) gets the message between the untrusted-text fences, today's date and the day
the message was sent, no tools, and a schema: up to two records of `{type, party, title, starts_at, ends_at, due_at,
cancel_by, amount, currency, reference, status, evidence}`, only of what is booked, bought, promised or done: no offer,
waiting list, unpaid basket, notice to everybody or news about others. Then code decides (`records.validate`). The record is
**dropped** when

- the type is unknown, or what the type needs is missing (a start for a booking, an appointment or a visit, an amount
  for an invoice or a quote, a day for what runs out);
- `evidence` is not in the message word for word (spaces, quotes and case aside);
- a date is no date, is more than two years away, or its start is not named in the message: in figures, with the month's name, as
  a weekday of the next two weeks, or as today or tomorrow (`moments.day_written`; `03/04` is read as the country writes it);
- the amount is not in the message;
- the status is cancelled or delivered and the message does not say it in such words (a refund only promised is kept as
  confirmed);
- it is a parcel held for a payment by a link, as tricks are written;
- it is an appointment, a visit or a booking that was over before the day the message was sent.

A parcel that waits to be collected is **ready** ("Ready to collect"): the day to fetch it by is no promised day, and it is
never late.

Only **left out** of the record: an hour that is not written or is on another zone's clock, a deadline, an end or a
reference that is not in the message. A party that is not in the message becomes the sender.

An hour is a local one, in Dana's zone (`core.clock`). A date without an hour stays a day: it is never compared by the hour.

People read names made by code from the type and the party ("Appointment at Noga Clinic"), never a sentence of the
model. The record's `title` (what it is, "table for 2") is shown only when these words are in the message.

## One matter from many messages

`records.same_as`, among the open matters and those finished in the last 30 days, of one family (booking, appointment
and visit; order and delivery; renewal, document and warranty; the others alone):

- the same reference (from the same business, or at least 6 characters long); of several under one number (a flight there
  and back) the one nearest in date;
- else the same business (or a clinic and its doctor at one hour), no other reference (a shop's order number and the
  courier's number do not contradict), and dates within two days (for something with an hour: the same day and
  hour);
- else a message that says it was moved, when only one open matter could be meant;
- else, when exactly one could be it (the same place that day at another hour, or no dates to compare), one yes/no
  question (`matter_same`), joined at 0.8 or more;
- else it is a new one. Two records of one message are never joined to each other.

**Who may change a matter.** Joining says what a message is about; it does not make its sender the business. A matter is
its first message's: only a message of the **same business** (`prefilter.one_sender`) changes its dates, amount
or status, closes it, or opens it again. That is the same chat, number or app; for mail, the same address or one at the
same domain or under it, unless many share that domain (`core/mail_address.py` `shared`: public mail providers with their
domains in other countries, services that send for many shops). For mail from such a domain or from a no-reply address the names must be alike too, of the
senders and of the businesses the messages speak of: a booking service writes for all its places from one address. Among several
that fit, one of the sender's own comes first. A message of anybody else is listed with the matter and changes nothing,
so a stranger who knows an order's number can neither move an appointment, nor cancel it, nor become who an answer goes to.
Money needs no sender: a transaction closes a matter ("Closing").

**What a message only says.** Two kinds of messages are no proof of who wrote them: one of another sender, and any that comes
through the phone (an SMS and an app's notification can carry any name, also the business's own). When such a message says
that the matter was cancelled, or gives it another time, that is kept as a claim (`records.claim_of`, `matters.claims`, at
most 5) and the matter stays as it is, open. The user is told ("A message says it was cancelled: …", "A message says it moved to Tue
5 Jan, 12:00: …") with who wrote it, when and in which words, and one button takes it: "It's cancelled", "Use the new time" (with
Undo). Only then does the calendar's button come. "Leave it as it is" answers it for good, also when the same is said
again. When the business itself writes about the time after that, the claims before it are gone. Of another sender, a time counts
only with the matter's own number or in a message that says it was moved, and nothing else of the message is taken: no
amount, no party. A matter whose only message is a cancelling one on the phone is listed as cancelled, and says that it is
what a message says.

One exception, for **carriers** (`records.carrier_news`): a delivery's record in another sender's message may set when an
order or a delivery comes and that it is on its way, ready or delivered, and nothing else (no amount, no party, no
cancelling: that is a claim), when both name the same reference of at least 6 characters. A shop's parcel is brought by somebody else, its
number is long, and the worst a false one does is a wrong day for a parcel. A delivery under a number the matter does not
have is a matter of its own.

A copy of a message (the same words again, or through another app the same start: WhatsApp by WAHA and by the phone's
notification) is known by hashes and adds only its source. A later message changes the matter; an older one fills only
what was not known; a reminder never brings back a cancelled one.

## The checks

Each compares only what both sides really have. Its key holds the matter, the check and the values that made it, so the
same finding is said once and a changed date is a new one.

| Check | Said as | When |
|---|---|---|
| `missing` | `mismatch` | a booking, an appointment or a visit is in no calendar, no event starts within half an hour of it or fills its day, the place has no event within two days, and Dana did not offer it nor is it on the list already. Offers "Add to calendar" |
| `differs` | `mismatch` | the event that names it is at another hour that day, or still where a message moved it from. Offers "Move it to 10:00" |
| `cancelled` | `mismatch` | it was cancelled and its event is still there. Offers "Remove from calendar" |
| `told_cancelled`, `told_moved` | `mismatch` | a message that proves nothing says it was cancelled, or gives another time ahead ("What a message only says"). Offers "It's cancelled", "Use the new time". While one waits, the calendar is not compared |
| `clash` | `mismatch` | one other event with an hour, in a calendar the user sees, that is not free or declined, shares no word with it and starts more than half an hour apart, takes the same time |
| `twice` | `mismatch` | two bookings at one place for one time with two references |
| `over_quote` | `mismatch` | an invoice above the only quote of that business in 120 days, in the same currency. Not when it is 15 to 28 % above (the tax), nor over three times |
| `charged_twice` | `mismatch` | two settled charges of the amount by that business within 3 days, for one thing with one reference, none given back |
| `cancel_by` | `cancel_by` | free cancellation ends within 24 hours |
| `late` | `late` | a refund (promised day, else 14 days, and 2 more) that no money of that sum came for, on statements read past that day; a delivery (promised day, else 10 days when it has a number, and 1 more) with no word from them since the day before it was due, and none that it came under another matter |
| `expires` | `expires` | a document or a warranty within 30 days, a subscription within 7 |

An event names the matter when it has at least half of the telling words of the party ("clinic", "ltd" and the like do
not count) in its title, place or notes, or what the matter is (its title, or the message's own quote) in its title. The calendar is every calendar of the
account, read whole or not at all (provider `calendar_range`): when it cannot be read, nothing is said and nothing
changes. A finding about something ahead helps until two hours before it starts (`by`) and is worth nothing after.

| Kind | Starts as | `by` |
|---|---|---|
| `matters.mismatch` | at a good moment | 2 hours before it starts |
| `matters.cancel_by` | when it happens | when it ends |
| `matters.late` | at a good moment, opens a drafted message | |
| `matters.expires` | quietly | |

`still_true` runs the checks of that matter again on fresh data: once the user fixed the calendar, what waited is never
said. There is no section in the briefing: quiet things reach it through `speak.md`.

## Fixing the calendar

A finding with one obvious fix has it as a button on the screens and on a card in Now (`matter:<flag>`; it can wait
unless it matters within a day; none when the user asked never to hear of these). The tap reads everything again first:
when it is not so any more, nothing is changed and the user is told. It goes through the calendar add-on's
`calendar_add`, `calendar_move` and `calendar_remove`, each with Undo (which brings the fix's button back) and in "What Dana did". An event with other
people in it, or of someone else, has no button. Nothing is ever changed without the tap. The buttons of `told_cancelled` and
`told_moved` change the matter alone, and their Undo gives it back unless something newer came since.

## Closing

Only on proof (`closing.proof`), silently, listed under "Closed" with it: a transaction of the amount with that business
(a refund that came back, an invoice paid), a message that it was delivered, refunded, paid or cancelled, or its time
having passed (its end, else 3 hours after its start; the day for a day). "Open again" also refuses that proof, so the
same one does not close it twice; what the user closed stays closed. News that a finished one was moved to a day ahead
opens it again. A matter with no news for 30 days and nothing ahead is listed under "No news for a while", not closed.

## The screens

- **Open matters** (in the Library): what to look at, late, waiting, no news, closed.
- One matter: what does not add up with its fix first, what Dana knows, the quote, the messages it came from; Done or Open again; Not a matter; Write to them.
- **Not a matter**: that sender's records of that type are not followed; listed under "Not followed", with "Follow again".
- **Write to them**: a draft in the user's words (`write_as_user`, `style.md`; a plain one in Hebrew or English when none
  can be written), in a field to edit, and Send. It goes through `@addon.provide("send_text", source="whatsapp" | "gmail")`
  (`async f(user, to_key, text, *, reply_to="")`) to the chat or mail of the latest message **of the sender the matter
  began with**, never of anybody who joined later. The page shows where: the name with the number or the mail address.
  What is shown is what is sent to: Send carries a mark of it (`write.Target.pin`, a hash the server made), which can only
  match. When it does not (they wrote again, the mail would go to another address), nothing is sent, the page is drawn
  again with where it goes now, and the text the user wrote is still in the field. A chat that shows no number says that the
  name is what they call themselves (`style.md`, "Sending"). Every text that went out in the last half hour is remembered
  (`matters.wrote`), so none of them goes twice, whatever was sent between. When nobody knows whether it left (`MaybeSent`),
  the page says "It may have been sent. Look in the chat first." and the same text waits out that half hour; one that surely did
  not leave can be sent at once. With no way to send, or when the mail can't be read, the text to copy.

## What is kept

Every table has `user_id` and goes with the user. `matters` (the fields above and one quote of at most 200
characters, what others only said of it, and hashes of what was sent in the last half hour), `matter_sources` (which messages, who, whether of the matter's own sender (`own`), where an answer goes), `matter_queue` (a message waiting to be read;
once read, its words are deleted and only hashes stay, for 30 days), `matter_calls`, `matter_flags` (what did not add up:
`current`, `gone`, or `fine` when the user left it), `matter_ignored`. Whole messages are not kept. Closed matters are
deleted after a year.

Turned off, the messages that waited to be read are deleted at once, and what waited to be said; the matters stay for when
it is on again.

## Not here

What people promise each other are open loops (`notifications.md`). Bills, forecasts and unusual charges are the money
add-on's (`money.md`).
