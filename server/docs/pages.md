# Web pages

"Tell me when tickets go on sale on hall.example/winter", "when this drops under 300", "when registration opens": the
`pages` add-on looks at the web pages the user's watches name and tells the watches what is new on them. The rest is an
ordinary watch (`watches.md`): its condition decides, its action tells. On by default; it does nothing until a watch
names a page.

Code: `addons/pages/`: `event_types.py` (the event, and how a watch on it is set up), `fetch.py` (going to look),
`robots.py`, `readable.py` (what a page says, and its price), `compare.py` (what is new), `work.py` (the rounds),
`store.py`, `hooks.py`. Shared: `core/outbound.py` (which addresses may be opened), `core/html_text.py` (HTML to text,
also Gmail's), `core/charset.py` (bytes to text), `core/web_address.py` (addresses in a text). Tests: `bin/test test_pages` (`test_pages_rules.py`: reading,
prices, comparing, robots.txt, addresses, as plain values; `test_pages.py`: from the words to the notification, on a
small site of its own).

## The event

`pages.page.changed`, once per piece of news:

```json
{"url": "https://hall.example/winter", "title": "Winter concert", "what": "Buy tickets now",
 "before": "Winter concert / Tickets: soon / Doors at 19:30", "after": "Winter concert / Buy tickets now / Doors at 19:30"}
{"url": "https://shop.example/lamp", "title": "Desk lamp", "what": "The price went from 319 ILS to 289 ILS",
 "before": "319 ILS", "after": "289 ILS", "price": 289.0}
```

`what` is at most 300 characters, `before` and `after` 600 (what the watch's check reads of a field). `price` is there
only in the news that the price changed, so "under 300" is `price lt 300`, decided in numbers. All of it is others'
words, framed wherever a model reads it.

## Making the watch

- **The address is the user's.** It must stand in what they asked; the watch keeps it as they wrote it, whatever the
  watch builder made of it. No address: Dana asks for one, or finds the page with a web search and shows it. An address
  that is in none of the user's own messages of the conversation (from a search, a message, the model) needs their yes
  before the watch is made (`watches.md`, "Whose address"); a job never follows one (`jobs.md`, "Waits").
- **It ends**: after 30 days unless the user said.
- **Dana looks at once**, and refuses in plain words what she can't follow: not on the public internet, robots.txt asks
  not to, no page there, behind a sign-in, a file, too big, drawn by scripts (nearly no text and scripts on the page).
  The same when a paused watch is turned on again.
- **A price limit**: when the page names one clear price the user hears what it is now. When it does not, the limit
  becomes the check's question ("Does the page now show a price that is less than 300 …?").
- At most 20 pages a user.

## Looking

For every user, the admin too:

- http and https on the public internet only. Every request, a redirect's (at most 5) and robots.txt's too, goes through
  its own `core.outbound.Gate`, which resolves the name, refuses it unless every address is public, and connects to the
  address it checked.
- No cookies, no sign-in, no scripts. The site is told `Dana/1.0 (personal assistant; looks at a page its user asked
  about)` and nothing about the user or the server.
- `robots.txt` is read (kept a day in memory) and followed: the group for `dana`, else the one for `*`. When the site
  has none, all is allowed; when it can't be read (a fault, no answer) Dana doesn't look.
- HTML, text, JSON and XML, at most 2 MB unpacked, 15 seconds in all. A page of more than 150,000 tags is "too big" too. One request at a time per host.
- A look is kept 29 minutes in memory, so two users who follow one page (and the watch just made) share it.
- The page's `ETag` and `Last-Modified` are sent back from the fourth look on; a 304 is a look at which nothing changed.

**How often** (job `look`, every minute, for the pages that are due): every 30 minutes at first and after a change; while
nothing changes each wait is a quarter longer, up to 6 hours. A failure waits 1, 2, 4, then 6 hours, or as long as the
site's `Retry-After` asks (at most a week).

## Reading a page

The words of the page, a block a line, without scripts, menus and footers (`nav`, `footer`, `menu`, their roles), hidden
parts, link addresses and invisible characters; cut at 200 kB. JSON is one value a line.

**A page can be made to take long**, and Python's patterns and codecs keep every other user waiting. So the encoding a page
names counts only when it is one pages are written in (`core/charset.py`: UTF-8, UTF-16, ISO-8859, Windows, the common
East Asian ones), else it is read as UTF-8; the patterns begin at one place of a run and are bounded; reading runs in a
thread. `tests/test_hostile_text.py` holds every new reader of others' words to a time limit; a new one is added there.

**The price**: the one the page states for programs (JSON-LD `offers`; with several products, of the one the page is
named after), else the only amount of money in the 30 lines from the main heading (`h1`; the first 300 characters of each), lines about delivery,
discounts and instalments left out. Two different amounts, or a range, are no clear price.

## The first three looks

What changes by itself must not be told, so the first looks, half an hour apart, only learn:

- never compared: today's date, times within an hour and a half of now, "5 minutes ago" (English and Hebrew);
- learned (`compare.learn`): what was different in all three looks. A line that differs only in its numbers or ids ("12
  people are looking at this") is left out by its shape; a place where another line stands every time (a tip, "people
  also viewed") is left out by the lines around it.

A change that happened between them and stayed is told at the third look. So nothing is told in the first hour.

After that every look is compared with the one before, line by line. Lines that only moved are no news; changes close to
each other are one piece, a long new part is several, at most four a look. A price that changed is told on its own.

## When a page can't be read

Three failures in a row, six hours or more after the first, or a page that is gone (404, 410) twice: the watches on it
are paused with the reason shown (`watch_stop`), the page is dropped, and the user is told once (`pages.broken`, at a good
moment: `speak.md`). Turning a watch on again looks at the page first. A page that suddenly has less than a quarter of
its text is a failure too, not news.

## What is kept

Table `pages` (`migrations/m0001_pages.py`), a row per user and page: the text of the last look (until the third, of the
first), the hashes of the second look's lines, what was learned, the price, the tags, when Dana looked and will look, the
failures. The pages to follow are those the active watches name (`core.events.interest`); a row no active watch names is
deleted within a minute, and all of them when the add-on is turned off.

## Limits

- A page that shows its news only through scripts, or only to who is signed in, is not followed.
- What a site shows by country or language is what Dana's server is shown.
- More than four long changes at once are told cut.
- News that comes and goes between two looks is not seen.
