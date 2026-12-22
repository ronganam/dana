"""The rules of followed pages (docs/pages.md), with no network and no database rows: what a page says, its one clear
price, what is new apart from what changes by itself, robots.txt, and how a watch's trigger gets its address.

Run:  .venv/bin/python bin/test test_pages_rules
"""
import datetime
import os
import sys
from typing import Any, List

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("pages_rules_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"
sys.path.insert(0, str(testenv.SERVER))

from core import clock, db, web_address
db.migrate()
import addons  # noqa: F401 — registers every addon

from core.addons import NeedsUser
from addons.pages import compare, readable, robots
from addons.pages.event_types import EVENT, check as check_trigger

failures: List[str] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {str(detail)[:600]}" if not cond else ""))
    if not cond:
        failures.append(name)


HTML = "text/html"
T0 = datetime.datetime(2027, 1, 3, 12, 0, tzinfo=clock.get_timezone())
HALF = datetime.timedelta(minutes=30)
T1, T2, T3 = T0 + HALF, T0 + 2 * HALF, T0 + 3 * HALF

# --- Reading ---------------------------------------------------------------------------------------------

page = readable.read("""<!doctype html><html><head><title>Winter  concert | Hall</title><style>p{}</style>
<script>var a = "<p>not text</p>";</script></head><body><nav><a href="/">Home</a><a href="/x">All shows</a></nav>
<div role="navigation"><div>Menu <b>one</b></div></div>
<h1>Winter concert</h1><p>Tickets go on\u200b sale soon.</p><div style="display: none">cookie text</div>
<ul><li>Doors 19:00</li><li><a href="https://hall.example/map">Map</a></li></ul>
<p>A long evening of songs for the whole family, with a break in the middle and hot drinks at the door.</p>
<footer>All rights</footer></body></html>""", HTML)
check("reading: the page's own words, one block a line, without menus, footer, hidden parts, scripts or link addresses",
      page.text.split("\n") == ["Winter concert", "", "Tickets go on sale soon.", "", "- Doors 19:00", "- Map", "",
                                "A long evening of songs for the whole family, with a break in the middle and hot "
                                "drinks at the door."], page.text)
check("reading: the title; a page with words of its own is not one drawn by scripts",
      page.title == "Winter concert | Hall" and not page.scripted, page)
check("reading: a menu that is never closed does not hide the page",
      "Open now" in readable.read("<body><nav><a>Home</a><h1>Pool</h1><p>Open now</p></body>", HTML).text)
check("reading: scripts and almost no text is a page drawn by scripts; the same text without scripts is not",
      readable.read("<title>Shop</title><div id=root>Loading…</div><script src=a.js></script>", HTML).scripted
      and not readable.read("<title>Shop</title><p>Closed today</p>", HTML).scripted)
long = readable.read("<p>" + "</p><p>".join(f"line {i} שורה" for i in range(20000)) + "</p>", HTML)
check("reading: the text is cut at 200 kB, at the end of a line",
      long.cut and len(long.text.encode()) <= 200_000 and long.text.endswith("שורה"), long.text[-40:])
check("reading: JSON is read as text, a value a line",
      readable.read('{"open": false, "seats": 0}', "application/json").text.split("\n")[1] == '"open": false,')


# --- The price -------------------------------------------------------------------------------------------

def price(markup: str) -> Any:
    got = readable.read(markup, HTML)
    return (got.price, got.currency) if got.price is not None else None


def ld(data: str) -> str:
    return f'<script type="application/ld+json">{data}</script>'


check("price: the offer the page states for programs, whatever else is written",
      price(ld('{"@graph":[{"@type":"Product","name":"Lamp","offers":{"@type":"Offer","price":"289.00","priceCurrency":"ILS"}}]}')
            + "<h1>Lamp</h1><p>₪349</p><p>₪289</p>") == (289.0, "ILS"))
check("price: several products: the one the page is named after",
      price("<title>Desk lamp - Shop</title>" + ld('[{"@type":"Product","name":"Desk lamp","offers":{"price":120,"priceCurrency":"EUR"}},'
            '{"@type":"Product","name":"Chair","offers":{"price":80,"priceCurrency":"EUR"}}]')) == (120.0, "EUR"))
check("price: a range, or two offers of different prices, is not one clear price",
      price(ld('{"@type":"Product","offers":{"@type":"AggregateOffer","lowPrice":50,"highPrice":90,"priceCurrency":"USD"}}')) is None
      and price(ld('{"@type":"Event","offers":[{"price":50},{"price":90}]}')) is None)
check("price: the one amount near the heading, not the delivery's; Hebrew too",
      price("<h1>Lamp</h1><p>Price: 1,299.90 ₪</p><p>Free delivery over ₪99</p>") == (1299.9, "ILS")
      and price('<h1>מנורה</h1><p>מחיר 289 ש"ח</p><p>משלוח 29 ₪</p>') == (289.0, "ILS"))
check("price: two amounts to choose from, or no heading to be near to: none",
      price("<h1>Lamp</h1><p>Was ₪349</p><p>Now ₪289</p>") is None and price("<p>₪289</p>") is None)


# --- What is new ----------------------------------------------------------------------------------------------

def text(state: str = "Tickets: sold out", tip: str = "Tip A", viewers: int = 12, at: datetime.datetime = T0, more: str = "") -> str:
    return "\n".join(["Winter concert", f"Updated {at:%A}, {at.day} {at:%B %Y}, {at:%H:%M}", state, "Doors at 19:30",
                      f"{viewers} people are looking at this page", "Tip of the hour", tip, "Contact us", "By phone"]) + more


noise = compare.learn(text(), T0, compare.hashes(text(tip="Tip B", viewers=31, at=T1), T1),
                      text(tip="Tip C", viewers=7, at=T2), T2)


def news(old: str, new: str, **kw: Any) -> List[compare.Piece]:
    return compare.changes(old, T2, new, T3, noise, **kw)


base = text(tip="Tip C", viewers=7, at=T2)
check("noise: the time, a counter and a line that is another each time are learned, and are no news",
      news(base, text(tip="Tip D", viewers=88, at=T3)) == [], news(base, text(tip="Tip D", viewers=88, at=T3)))
got = news(base, text("Tickets: on sale now", "Tip D", 88, T3))
check("news: beside them a real change is told once, with the place before and after",
      [p.what for p in got] == ["Tickets: on sale now"] and "sold out" in got[0].before
      and "on sale now" in got[0].after and "Doors at 19:30" in got[0].after, got)
late = compare.learn(text(), T0, compare.hashes(text("Tickets: on sale now", at=T1), T1), text("Tickets: on sale now", at=T2), T2)
check("noise: what changed once while Dana was learning is news at the third look, not noise",
      [p.what for p in compare.changes(text(), T0, text("Tickets: on sale now", at=T2), T2, late)] == ["Tickets: on sale now"])
check("news: a date that is not today's, and an hour that is not now's, count",
      [p.what for p in compare.changes("Opens 4 February 2027\nat 18:00", T0, "Opens 1 February 2027\nat 20:00", T1, compare.Noise())]
      == ["Opens 1 February 2027 · at 20:00"])
check("news: the next day the page shows the new date: nothing",
      compare.changes(text(at=T0), T0, text(at=T0 + datetime.timedelta(days=1)), T0 + datetime.timedelta(days=1),
                      compare.Noise()) == [])
check("news: lines that changed places are not news; one more “In stock” is",
      compare.changes("Red\nSold out\nBlue\nIn stock", T0, "Blue\nIn stock\nRed\nSold out", T1, compare.Noise()) == []
      and [p.what for p in compare.changes("Red\nSold out\nBlue\nIn stock", T0, "Red\nIn stock\nBlue\nIn stock", T1,
                                           compare.Noise())] == ["In stock"])
check("news: what is gone is said so",
      compare.changes("Lamp\nSold out\nBuy", T0, "Lamp\nBuy", T1, compare.Noise())[0].what == "No longer there: Sold out")
many = "\n".join(f"New show number {w} is open for booking from today at the box office" for w in
                 "one two three four five six seven eight nine ten eleven twelve".split())
got = compare.changes("Shows\nEnd", T0, f"Shows\n{many}\nEnd", T1, compare.Noise())
check("news: a long new part is told in pieces that are read whole: none of it is lost, none too long for the check",
      1 < len(got) <= compare.MAX_PIECES and all(f"number {w} " in " ".join(p.after for p in got) for w in ("one", "six", "twelve"))
      and all(len(p.after) <= 600 and len(p.before) <= 600 and len(p.what) <= 300 for p in got), got)
check("news: a line that only names the new price is left to the price's own news",
      compare.changes("Lamp\nPrice: 349 ₪\nSold out", T0, "Lamp\nPrice: 289 ₪\nIn stock", T1, compare.Noise(),
                      prices=(349.0, 289.0))[0].what == "In stock")
check("news: nearly all the text gone at once is a fault, not news",
      compare.shrunk("word " * 1000, "Be right back") and not compare.shrunk("short page", ""))
whole = "\n".join(f"line {i} {'word ' * (i % 7)}x{i}" for i in range(9000))
other = "\n".join(f"other {i} {'thing ' * (i % 5)}y{i}" for i in range(9000))
started = datetime.datetime.now()
rewritten = compare.changes(whole, T0, other, T1, compare.Noise())
check("news: a page rewritten whole is compared in a moment", 0 < len(rewritten) <= 4
      and (datetime.datetime.now() - started).total_seconds() < 5)

# --- robots.txt ----------------------------------------------------------------------------------------------

ASKS = robots.rules_for("""User-agent: *
Disallow: /private
Allow: /private/open$
Disallow: /*.json
# a comment
User-agent: otherbot
Disallow: /
""")
check("robots: the longest rule decides; * and $ are kept; another program's rules are not Dana's",
      [robots.allowed(ASKS, f"https://a.example{p}") for p in
       ("/", "/private/x", "/private/open", "/private/open/2", "/data/a.json?x=1", "/%70rivate")]
      == [True, False, True, False, False, False])
check("robots: a group for Dana by name replaces the one for everyone; an empty Disallow allows all",
      robots.allowed(robots.rules_for("User-agent: *\nDisallow: /\n\nUser-agent: Dana\nDisallow:\n"), "https://a.example/x")
      and not robots.allowed(robots.rules_for("User-agent: a\nUser-agent: *\nDisallow: /"), "https://a.example/x"))


# --- The address of a watch -------------------------------------------------------------------------------------

def trigger(*where: Any, **kw: Any) -> Any:
    return {"id": "t", "kind": "event", "event_type": EVENT, "where": [dict(zip(("field", "op", "value"), w)) for w in where], **kw}


t = trigger(("url", "eq", "https://www.hall.example/winter/"), ("price", "lt", "300"))
check("address: kept as the user wrote it, whatever the watch builder made of it",
      check_trigger(t, "tell me when this is under 300: hall.example/winter") == ""
      and t["where"][0]["value"] == "https://hall.example/winter" and t["where"][1]["field"] == "price", t)
t = trigger(semantic="Are tickets on sale?")
check("address: the only one in the request is put in when the builder left it out",
      check_trigger(t, "when tickets go on sale on https://hall.example/w?id=5#top.") == ""
      and t["where"] == [{"field": "url", "op": "eq", "value": "https://hall.example/w?id=5"}], t)
check("address: with two in the request, one that is neither is refused",
      "not in the request" in check_trigger(trigger(("url", "eq", "https://c.example/")), "watch a.example and b.example"))
for asks, words in (("no address: Dana asks for it", "tell me when tickets for the winter concert go on sale"),
                    ("a mail address is not a page", "tell me when gal@hall.example writes")):
    try:
        check_trigger(trigger(("url", "eq", "https://made-up.example/")), words)
        check(f"address: {asks}", False)
    except NeedsUser as e:
        check(f"address: {asks}", "web address" in str(e))
check("address: with a password in it, or another scheme, it is refused",
      all(check_trigger(trigger(("url", "eq", bad)), None) for bad in ("https://robin:pw@hall.example/", "file:///etc/hosts", "")))
check("address: written in Hebrew text, and ending a sentence",
      web_address.find("תגידי לי כשהמחיר ב-https://shop.example/מנורה יורד. (ראו www.shop.example)") ==
      ["https://shop.example/מנורה", "https://www.shop.example/"],
      web_address.find("תגידי לי כשהמחיר ב-https://shop.example/מנורה יורד. (ראו www.shop.example)"))

print(f"\n{len(failures)} failed" if failures else "\nAll passed")
sys.exit(1 if failures else 0)
