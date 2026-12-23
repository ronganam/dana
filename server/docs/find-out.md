# Finding out what an answer needs

`core/find_out.py`. Somebody asks the user something, and the answer depends on what the user has somewhere: when they are free, what they bought, what was said last month, when they land, whose book it is. Before an answer is written in their name (prepared answers: `notifications.md`), a small agent looks for it. Tests: `bin/test test_find_out`; quality with a real model: `tests/proactive_eval/run.py lookups` (`development.md`).

**It knows no kind of question.** Nothing in the code or in the caller names a calendar, a mail or a purchase. Don't add a rule for one: a question it gets wrong is fixed by a tool that reads better, a clearer tool description, or the general instructions, and gets a line in `tests/proactive_eval/lookups.yaml`.

`find_out(user, asked, seconds=, ref=) -> [Finding] | None`. `asked`: the conversation, framed as others' words. `[]`: nothing had to be looked up, or nothing was there. `None`: it did not come to an end (time, steps, model, budget), so nothing is known; the caller decides whether to try again.

`Finding(say, see, source)`:

- `say`: a fact the answer may use, only what was asked ("busy 19:00 to 21:30"). "" when the user would not simply tell this person: somebody's secret, money they have or earn, health, passwords.
- `see`: for the user alone, next to the answer: where it is from, and what is not told. The writer never gets it.
- `source`: the title of the add-on it was read in, found by the code from what was read, never the model's word.

## What it may use

Every tool the user has that **only reads** (`Tool.looks_up`), in one list, so an add-on installed tomorrow is searched too. A tool reads when none of its flags tells of a change, an act or a card (`is_write`, `confirm`, `acts_outside`, `wary`, `describe`, `shortcut`, `standing`, `stores`). `@addon.tool(lookup=False)` keeps out one that reads but starts work, costs a model call or has nothing an answer needs (`sync_money`, `draft_as_me`, `whats_up`); `lookup=True` on a tool that writes or acts is refused. MCP servers' tools are `acts_outside`, so they are never called. `test_find_out` lists the official ones: a new reading tool fails it until somebody decided.

## What the code holds, whatever a message says

The question and most of what is read are other people's words, so nothing here rests on the prompt alone:

- Any other tool's name is refused, also one the user has.
- Sign-in codes, secret keys and card numbers are hidden from it, in the user's own notes and memories too (`core/text_guard.py`). So is a Wi-Fi password in a note: the user adds it themselves.
- A finding must name a result it was read in, and a number of three digits or more has to be in what was read; it is asked to correct that once, then the finding is dropped.
- At most 8 steps, 5 calls each, and the caller's time. A result is as long as in a chat, so a tool that shows the newest of what fits still does. A search that ends with nothing is sent back once, with what it tried, to try other words and the user's other language.
- What it finds goes to the user's own phone, browser and Telegram, never to a room screen (`notify._glance`); sending is the user's tap (`style.md`, "Sending"). A web search takes public words only; that one rests on the instructions.

## Cost

Purpose `find_out` (the fast model, background work, so a spent budget stops it). The tool list is the cached prefix. About 0.2 cent a question on Haiku, less than writing the answer costs. Some reading tools use a model or a paid service themselves (a web search; a voice message, photo or document nobody read yet): kept, because the answer may be there, and each is read once. A tool that does so for many things at once is `lookup=False` (`get_latest_messages`), and a person's brief is not rewritten for a lookup.
