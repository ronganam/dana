"""Followed pages from end to end (docs/pages.md): a watch made from words with an address, the looks at a small site
of the test's own, the event, the watch's answer, and what happens when a page can't be read.

The site runs on loopback, which is what Dana may never open: the test names 127.0.0.1 "the internet" and 127.0.0.2
"the home network" where the address is checked (``core.outbound``), and leaves the check itself as it is. The models,
the clock and the notifications are fakes. Robin and Gal have the add-on, Maya does not.

Run:  .venv/bin/python bin/test test_pages.py
"""
import asyncio
import contextlib
import datetime
import gzip
import json
import os
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("pages_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web

from core import authorship, clock, db, events, llm, notify, outbound, users
db.migrate()
users.bootstrap()
import addons  # noqa: F401 — registers every addon

from core.addons import registry, store as addon_store
from core.addons.addon import find_tool
from core.db import connection
from core.text import carries_untrusted, untrusted
from addons.jobs import store as job_store, waits
from addons.pages import fetch, hooks, store, work
from addons.pages.event_types import EVENT
from addons.watches import compiler, engine, interest, service, store as watch_store

ROBIN = users.first_admin()
GAL = users.create("Gal", telegram_ids=[222])
MAYA = users.create("Maya", telegram_ids=[333])
for who in (ROBIN, GAL, MAYA):
    for name in ("watches", "pages", "tasks", "jobs"):
        if not addon_store.is_connected(who, name):
            addon_store.connect(who, name)
addon_store.disconnect(MAYA, "pages")
failures: List[str] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {str(detail)[:700]}" if not cond else ""))
    if not cond:
        failures.append(name)


# --- Fakes ------------------------------------------------------------------------------------------------

_now = [datetime.datetime(2027, 1, 3, 12, 0, tzinfo=clock.get_timezone())]
clock.now = lambda: _now[0]
TOLD: List[Tuple[str, notify.Message]] = []
COMPILED: List[Dict[str, Any]] = []      # what the watch builder answers next
PROMPTS: List[str] = []
JUDGED: List[str] = []                   # what the check was asked
YES: List[Callable[[str], bool]] = [lambda prompt: False]


async def fake_send(user: Any, message: notify.Message) -> Dict[str, bool]:
    TOLD.append((user.id, message))
    return {"push": True}


async def fake_complete(messages: List[Dict[str, Any]], *, purpose: str = "", **kw: Any) -> str:
    text = str(messages[-1]["content"])
    if purpose == "watch_compile":
        PROMPTS.append("\n".join(str(m["content"]) for m in messages))
        return json.dumps(COMPILED.pop(0))
    if purpose == "watch_match":
        JUDGED.append(text)
        ids = [part.split('"')[0] for part in text.split('"id": "')[1:]]
        return json.dumps({"yes": [i for i in ids if i.startswith("t")] if YES[0](text) else []})
    raise RuntimeError(f"offline in this test ({purpose})")

notify.send = fake_send
llm.complete = fake_complete

PORT = [0]
SITE: Dict[str, Callable[[web.Request], web.Response]] = {}
ASKED: List[Tuple[str, Dict[str, str]]] = []   # (path, headers) of every request that reached the site
HOME: List[str] = []                           # ... that reached the home network
AT_ONCE = [0, 0]


async def serve(request: web.Request) -> web.StreamResponse:
    ASKED.append((request.path_qs, dict(request.headers)))
    AT_ONCE[0] += 1
    AT_ONCE[1] = max(AT_ONCE)
    await asyncio.sleep(0.005)
    AT_ONCE[0] -= 1
    answer = SITE.get(request.path)
    return answer(request) if answer else web.Response(status=404, text="nothing here")


async def home(request: web.Request) -> web.Response:
    HOME.append(request.path)
    return web.Response(text="the router's page")


async def resolve(host: str, port: int) -> List[str]:
    known = {"hall.example": ["127.0.0.1"], "shop.example": ["127.0.0.1"], "quiet.example": ["127.0.0.1"],
             "router.example": ["127.0.0.2"], "both.example": ["127.0.0.1", "127.0.0.2"]}
    if host not in known:
        raise OSError("no such name")
    return known[host]

real_public = outbound._public
outbound._resolve = resolve
outbound._public = lambda ip: str(ip) == "127.0.0.1"


def url(path: str, host: str = "hall.example") -> str:
    return f"http://{host}:{PORT[0]}{path}"


def html(body: str, title: str = "Winter concert", **headers: str) -> Callable[[web.Request], web.Response]:
    markup = (f"<title>{title}</title><nav>Home</nav><h1>{title}</h1>{body}<p>The hall is on the main street, with "
              "parking behind it. Doors open an hour before every show.</p>")
    return lambda request: web.Response(text=markup, content_type="text/html", headers=headers)


def asked(path: str) -> int:
    return sum(1 for p, _ in ASKED if p == path)


def spec(address: str, title: str = "Tickets", semantic: str = "Are tickets on sale?", where: Any = (), **kw: Any) -> Dict[str, Any]:
    return {"title": title, "kind": "watch", "understood": "u", "triggers": [
        {"id": "page", "kind": "event", "event_type": EVENT, "semantic": semantic,
         "where": [{"field": "url", "op": "eq", "value": address}, *where]}],
        "on_match": [{"type": "notify", "text": "{what} {url}"}], **kw}


async def make(user: Any, words: str, compiled: Dict[str, Any]) -> Dict[str, Any]:
    COMPILED[:] = [compiled]
    return (await service.create_from_text(user, words))[0]


async def refused(user: Any, address: str, **kw: Any) -> str:
    """Why no watch could be made on the page ("" when one was)."""
    before = len(watch_store.list_for(user))
    try:
        row = await make(user, f"tell me when {address} changes", spec(address, **kw))
    except (compiler.CompileError, service.Invalid) as e:
        return str(e) if len(watch_store.list_for(user)) == before else "a watch was left"
    watch_store.delete(user, row["id"])
    return ""


async def rounds(minutes: int = 0, step: int = 30, who: Any = (ROBIN, GAL)) -> None:
    """The minute's job for everyone, now and every ``step`` minutes for ``minutes``."""
    for i in range(minutes // step + 1):
        if i:
            _now[0] += datetime.timedelta(minutes=step)
        await asyncio.gather(*(hooks.look(u) for u in who))
        await events.drain()


def page(user: Any, address: str) -> Optional[store.Page]:
    return next((p for p in store.all_of(user) if p.url == address), None)


def said() -> List[Tuple[str, str]]:
    return [(user, m.text.split("\n")[1]) for user, m in TOLD]


def clear() -> None:
    """No watch, page or memory of an earlier part."""
    for u in (ROBIN, GAL):
        for w in watch_store.list_for(u):
            watch_store.delete(u, w["id"])
        store.drop(u, [p.url for p in store.all_of(u)])
    for kept in (TOLD, ASKED, HOME, JUDGED, PROMPTS):
        kept.clear()
    fetch.forget()
    SITE.clear()


# --- The parts ----------------------------------------------------------------------------------------------

async def test_address() -> None:
    """The check where the connection is made: what may never be opened, for the admin as for anyone."""
    clear()
    SITE["/to-home"] = lambda r: web.HTTPFound(url("/admin", "router.example"))
    SITE["/to-loopback"] = lambda r: web.HTTPFound("http://localhost/x")
    SITE["/round"] = lambda r: web.HTTPFound(url("/round"))
    SITE["/moved"] = lambda r: web.HTTPMovedPermanently(url("/new"))
    SITE["/new"] = html("<p>Sold out</p>")
    for what, address in (("the home network by name", url("/", "router.example")), ("loopback", "http://127.0.0.2:80/"),
                          ("a link-local address (cloud metadata)", "http://169.254.169.254/latest"),
                          ("a private address", "http://192.168.1.10/"), ("an IPv6 loopback", "http://[::1]/"),
                          ("a name with one private address", url("/", "both.example")),
                          ("a redirect to the home network", url("/to-home")), ("a redirect to localhost", url("/to-loopback"))):
        why = await refused(ROBIN, address)
        check(f"address: {what} is refused in plain words", fetch.WORDS[fetch.PRIVATE] in why, why)
    check("address: nothing reached the home network", HOME == [], HOME)
    check("address: a name that is no site, and a page that sends on and on, say so",
          fetch.WORDS[fetch.SILENT] in await refused(ROBIN, "http://nowhere.example/")
          and fetch.WORDS[fetch.LOOP] in await refused(ROBIN, url("/round")) and asked("/round") == 6, asked("/round"))
    check("address: a page that moved is followed where it went", await refused(ROBIN, url("/moved")) == "")
    outbound._public = real_public
    fetch.forget()
    try:
        check("address: with the real rule, loopback is not the internet either",
              fetch.WORDS[fetch.PRIVATE] in await refused(ROBIN, url("/new")))
    finally:
        outbound._public = lambda ip: str(ip) == "127.0.0.1"


async def test_unreadable() -> None:
    clear()
    SITE["/robots.txt"] = lambda r: web.Response(text="User-agent: *\nDisallow: /members")
    SITE["/members/1"] = html("<p>x</p>")
    SITE["/app"] = lambda r: web.Response(text="<title>Shop</title><div id=root></div><script src=a.js></script>",
                                          content_type="text/html")
    SITE["/in"] = lambda r: web.Response(status=403, text="sign in")
    SITE["/pdf"] = lambda r: web.Response(body=b"%PDF", content_type="application/pdf")
    SITE["/big"] = lambda r: web.Response(text="x" * (fetch.MAX_BYTES + 1))
    SITE["/bomb"] = lambda r: web.Response(body=gzip.compress(b"x" * (30 * fetch.MAX_BYTES)), content_type="text/plain",
                                           headers={"Content-Encoding": "gzip"})
    for path, kind in (("/members/1", fetch.ROBOTS), ("/app", fetch.SCRIPTS), ("/in", fetch.CLOSED), ("/pdf", fetch.KIND),
                       ("/big", fetch.BIG), ("/bomb", fetch.BIG), ("/none", fetch.GONE)):
        why = await refused(ROBIN, url(path))
        check(f"making it: {kind}: no watch, and the user is told why", fetch.WORDS[kind] in why, why)
    check("robots: the page it asks not to open was not opened; robots.txt was read once",
          asked("/members/1") == 0 and asked("/robots.txt") == 1, ASKED)
    asks = ASKED[-1][1]
    check("asking: Dana says that a program asks, with no name, cookie or address of the user",
          asks["User-Agent"].startswith("Dana/") and not {"Cookie", "Authorization", "Referer", "From"} & set(asks), asks)
    SITE["/robots.txt"] = lambda r: web.Response(status=500)
    SITE["/ok"] = html("<p>Sold out</p>")
    _now[0] += datetime.timedelta(days=1)
    check("robots: when the site can't say what it asks, Dana does not look",
          fetch.WORDS[fetch.FAULT] in await refused(ROBIN, url("/ok")) and asked("/ok") == 0)


async def test_watch() -> None:
    """From the words to the answer: the address, the end, the first three looks, news, the judge, once."""
    clear()
    address = url("/winter")
    SITE["/winter"] = html("<p>Tickets: soon</p><p>Seen by 10 people</p>", ETag='"one"')
    COMPILED[:] = [spec("https://made-up.example/", semantic="Are tickets on sale?")]
    row, _ = await service.create_from_text(ROBIN, f"tell me when tickets go on sale on {address}, thanks")
    check("making: the builder is offered the event with how long it lasts",
          EVENT in PROMPTS[0] and '"lasts_days": 30' in PROMPTS[0], PROMPTS[0][-1500:])
    trigger, end = row["spec"]["triggers"][0], row["spec"]["window_end"]
    check("making: the address is the one the user wrote; it ends in 30 days",
          trigger["where"] == [{"field": "url", "op": "eq", "value": address}]
          and end[:10] == f"{(_now[0] + datetime.timedelta(days=30)):%Y-%m-%d}", (trigger, end))
    try:
        await make(ROBIN, "tell me when tickets for the winter concert go on sale", spec("https://made-up.example/"))
        check("making: without an address Dana asks for it", False)
    except compiler.CompileError as e:
        check("making: without an address Dana asks for it, and opens nothing", "web address" in str(e), e)

    await rounds()
    check("looks: the page looked at when the watch was made is the first look (one request)", asked("/winter") == 1)
    SITE["/winter"] = html("<p>Tickets: soon</p><p>Seen by 25 people</p>", ETag='"two"')
    await rounds(30)
    SITE["/winter"] = html("<p>Tickets: soon</p><p>Seen by 31 people</p>", ETag='"three"')
    await rounds(30)
    SITE["/winter"] = html("<p>Tickets: soon</p><p>Seen by 47 people</p>", ETag='"four"')
    await rounds(30)
    check("looks: every half hour; a counter is learned and never told, the check never asked",
          asked("/winter") == 4 and page(ROBIN, address).looks == 4 and JUDGED == [], (asked("/winter"), JUDGED))
    now_json = service.watch_json(ROBIN, watch_store.get(ROBIN, row["id"]))
    check("the page of watches: when Dana last looked", now_json["looked_at"] == store.looked_at(ROBIN, address)
          and now_json["looked_at"] and now_json["paused_why"] == "", now_json["looked_at"])

    SITE["/winter"] = html("<p>Tickets: next week</p><p>Seen by 50 people</p>", ETag='"five"')
    await rounds(60)
    check("news: another change is put to the watch's own question, as others' words, and is not told when it is no",
          len(JUDGED) == 1 and "Tickets: next week" in JUDGED[0] and "Tickets: soon" in JUDGED[0]
          and "Are tickets on sale?" in JUDGED[0] and carries_untrusted(JUDGED[0]) and TOLD == [], (JUDGED, TOLD))
    YES[0] = lambda prompt: "Buy tickets now" in prompt
    SITE["/winter"] = html("<p>Buy tickets now</p><p>Seen by 90 people</p>", ETag='"six"')
    await rounds(60)
    await rounds(120)
    check("news: the change that answers it is told once, to the one who asked",
          said() == [(ROBIN.id, f"Buy tickets now {address}")], TOLD)
    check("once: the watch is done, the page is forgotten and no longer opened",
          watch_store.get(ROBIN, row["id"])["status"] == watch_store.DONE and store.all_of(ROBIN) == [])
    YES[0] = lambda prompt: False


async def test_price() -> None:
    clear()
    address = url("/lamp", "shop.example")

    def lamp(amount: str, state: str = "In stock") -> Callable[[web.Request], web.Response]:
        return html(f"<p>Price: ₪{amount}</p><p>{state}</p>", title="Desk lamp")
    under = ({"field": "price", "op": "lt", "value": "300"},)
    SITE["/lamp"] = lamp("349.90")
    row = await make(GAL, f"tell me when {address} drops under 300", spec(address, "Lamp", "", under))
    check("price: the user hears what it is now", row["note"] == "The price on the page now: 349.90 ILS.", row["note"])
    await rounds(60)
    SITE["/lamp"] = lamp("319")
    await rounds(30)
    check("price: it fell, not under 300: nothing", TOLD == [] and page(GAL, address).price == 319)
    SITE["/lamp"] = lamp("289")
    await rounds(60)
    check("price: under 300 is decided in numbers, with no model", JUDGED == []
          and said() == [(GAL.id, f"The price went from 319 ILS to 289 ILS {address}")], (JUDGED, TOLD))
    SITE["/two"] = html("<p>Was ₪349</p><p>Now ₪319</p>", title="Desk lamp")
    row = await make(GAL, f"tell me when {url('/two')} drops under 300", spec(url("/two"), "Lamp", "", under))
    trigger = row["spec"]["triggers"][0]
    check("price: a page with no one clear price: the limit becomes the check's question, and the user is told so",
          [c["field"] for c in trigger["where"]] == ["url"] and "less than 300" in trigger["semantic"]
          and "one clear price" in row["note"], (trigger, row["note"]))


async def test_two_users() -> None:
    """Two users on one page share a look; a site gets one request at a time; the pace; 304."""
    clear()
    address = url("/winter")

    def tagged(request: web.Request) -> web.Response:
        if request.headers.get("If-None-Match") == '"a"':
            return web.Response(status=304)
        return html("<p>Tickets: soon</p>", ETag='"a"')(request)
    SITE["/winter"] = tagged
    mine = await make(ROBIN, f"when tickets go on sale on {address}", spec(address))
    await make(GAL, f"when {address} changes", spec(address, "Any change", "", repeat="each"))
    for i in range(5):
        SITE[f"/show/{i}"] = html(f"<p>Show {i}</p>")
        await make(ROBIN, f"when {url(f'/show/{i}')} changes", spec(url(f"/show/{i}"), f"Show {i}", ""))
    AT_ONCE[1] = 0
    await rounds(60)
    check("two users: one request for both at each look", asked("/winter") == 3, asked("/winter"))
    check("one request at a time per site", AT_ONCE[1] == 1, AT_ONCE)
    await rounds(30)
    check("304: asked with the page's tag; “nothing changed” counts as a look",
          [h.get("If-None-Match") for p, h in ASKED if p == "/winter"] == [None, None, None, '"a"']
          and page(ROBIN, address).looks == 4 and page(ROBIN, address).fails == 0)
    await rounds(30 * 60)
    kept = page(ROBIN, address)
    check("pace: a page that stays the same is looked at less and less, to six hours",
          kept.every == store.EVERY_MAX and asked("/winter") < 17, (kept.every, asked("/winter")))
    service.set_status(ROBIN, mine, watch_store.PAUSED)
    SITE["/winter"] = html("<p>Tickets: on sale</p>", ETag='"b"')
    before = asked("/winter")
    await rounds(6 * 60)
    check("paused: its page is dropped for Robin; Gal's goes on, and only Gal is told",
          page(ROBIN, address) is None and page(GAL, address) is not None and asked("/winter") > before
          and [u for u, _ in said()] == [GAL.id], (TOLD, asked("/winter") - before))
    check("two users: each one's watches and pages are their own",
          {p.url for p in store.all_of(GAL)} <= {address} and store.looked_at(GAL, url("/show/1")) is None)
    check("without the add-on: the watch builder does not know the event, nothing is kept",
          EVENT not in {e.name for e in registry.event_types(MAYA)} and store.all_of(MAYA) == [])


async def test_failures() -> None:
    clear()
    address = url("/winter")
    SITE["/winter"] = html("<p>Tickets: soon</p>")
    row = await make(ROBIN, f"when tickets go on sale on {address}", spec(address))
    await rounds(60)
    SITE["/winter"] = lambda r: web.Response(status=503, headers={"Retry-After": str(4 * 3600)})
    before = asked("/winter")
    await rounds(30)
    await rounds(3 * 60 + 30)
    check("Retry-After: the site is left alone for as long as it asks", asked("/winter") == before + 1, asked("/winter") - before)
    SITE["/winter"] = html("<p>Tickets: soon</p>")
    await rounds(60)
    check("failing: one good look ends the count", page(ROBIN, address).fails == 0 and TOLD == [])

    SITE["/winter"] = lambda r: web.Response(status=500)
    await rounds(5 * 60 + 50)
    now_row = watch_store.get(ROBIN, row["id"])
    check("failing: within six hours of the first nothing is said, however often", page(ROBIN, address).fails >= 3
          and now_row["status"] == watch_store.ACTIVE and TOLD == [], (page(ROBIN, address), TOLD))
    await rounds(8 * 60)
    now_row = watch_store.get(ROBIN, row["id"])
    check("failing: then the watch is paused, with why; the page is dropped",
          now_row["status"] == watch_store.PAUSED and service.paused_why(now_row) == fetch.WORDS[fetch.FAULT]
          and service.watch_json(ROBIN, now_row)["paused_why"] == fetch.WORDS[fetch.FAULT] and store.all_of(ROBIN) == [])
    with connection() as conn:
        kept = conn.execute("SELECT kind, title, data, key, state FROM says WHERE user_id = ?", (ROBIN.id,)).fetchall()
    check("failing: the user is told once", [(r["kind"], r["title"]) for r in kept]
          == [(work.BROKEN, "Dana can't follow “Winter concert” any more")], [tuple(r) for r in kept])
    data = json.loads(kept[0]["data"])
    check("told later: it still holds while the watch is paused", await hooks.broken_still_true(ROBIN, kept[0]["key"], data))
    with contextlib.suppress(service.Invalid):
        await service.resume(ROBIN, now_row)
        check("on again: not while the page can't be read", False)
    check("on again: not while the page can't be read; the reason stays",
          watch_store.get(ROBIN, row["id"])["status"] == watch_store.PAUSED and service.paused_why(now_row))
    SITE["/winter"] = html("<p>Tickets: soon</p>")
    back = await service.resume(ROBIN, now_row)
    await rounds()
    check("on again: once it can, the watch is on, the reason gone, the page followed, and nothing to tell any more",
          back["status"] == watch_store.ACTIVE and service.watch_json(ROBIN, back)["paused_why"] == ""
          and page(ROBIN, address) is not None and not await hooks.broken_still_true(ROBIN, "k", data))
    await rounds(60)
    del SITE["/winter"]
    await rounds(2 * 60)
    check("gone: a page that is not there twice pauses the watch at once",
          service.paused_why(watch_store.get(ROBIN, row["id"])) == fetch.WORDS[fetch.GONE])


async def test_limits_and_end() -> None:
    clear()
    for i in range(store.MAX_PAGES + 1):
        SITE[f"/p/{i}"] = html(f"<p>Page {i}</p>")
    for i in range(store.MAX_PAGES):
        await make(ROBIN, f"when {url(f'/p/{i}')} changes", spec(url(f"/p/{i}"), f"Page {i}", ""))
    last = url(f"/p/{store.MAX_PAGES}")
    check("limit: a 21st page is refused in words; another watch on a followed page is not",
          "at most 20 pages" in await refused(ROBIN, last) and await refused(ROBIN, url("/p/3")) == ""
          and await refused(GAL, last) == "")
    clear()
    SITE["/winter"] = html("<p>Tickets: soon</p>")
    row = await make(ROBIN, f"when {url('/winter')} changes until tomorrow", spec(
        url("/winter"), semantic="", window_end=f"{_now[0] + datetime.timedelta(days=1):%Y-%m-%d %H:%M}"))
    await rounds()
    check("end: followed while the watch lasts", page(ROBIN, url("/winter")) is not None)
    _now[0] += datetime.timedelta(days=1, minutes=1)
    await engine.tick(ROBIN)
    await engine.drain()
    await rounds()
    check("end: when it is over the page is dropped", store.all_of(ROBIN) == []
          and watch_store.get(ROBIN, row["id"])["status"] == watch_store.EXPIRED)
    events.set_interest(ROBIN.id, EVENT, "url", None)
    store.add(ROBIN, url("/winter"))
    await hooks.look(ROBIN)
    check("start-up: before the watches said what they follow, nothing is dropped or opened", len(store.all_of(ROBIN)) == 1)
    interest.update(ROBIN)
    addon_store.disconnect(ROBIN, "pages")
    check("off: turning the add-on off deletes what was kept", store.all_of(ROBIN) == [])
    addon_store.connect(ROBIN, "pages")


async def test_whose_address() -> None:
    """An address the user did not type needs their yes; one a job met needs them to write it."""
    clear()
    SITE["/winter"] = html("<p>Tickets: soon</p>")
    address = url("/winter")
    asks = find_tool("create_watch").confirm
    request = {"request": f"tell me when tickets go on sale on {address}"}
    for what, messages, wants in (
            ("typed by the user: made at once", [{"role": "user", "content": f"tell me when tickets are on sale on {address}"}], False),
            ("found by a search: the user is asked", [{"role": "user", "content": "tell me when the concert's tickets are on sale"},
                                                      {"role": "tool", "content": f"1. {address}"}], True),
            ("in a message someone sent: the user is asked", [{"role": "user", "content": "the text says " + untrusted("message", address)}], True)):
        with authorship.turn(messages, False):
            check(f"address {what}", bool(asks(request)) is wants)
    check("no address in the request: nothing to ask about", not asks({"request": "when Gal writes"}))
    job = job_store.create(ROBIN, title="Concert", goal="Two tickets", due=None)
    COMPILED[:] = [spec(address)]
    with authorship.turn([{"role": "user", "content": untrusted("job", f"Goal: {address}")}], True):
        lines = await waits.add(ROBIN, job, [f"tickets are on sale on {address}"])
    check("a job: waits for no page the user didn't write, and asks them for it",
          "has not written" in lines[0] and watch_store.list_for(ROBIN) == [] and asked("/winter") == 0, lines)


async def main() -> None:
    runners = []
    for ip, handler in (("127.0.0.1", serve), ("127.0.0.2", home)):
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, ip, PORT[0])
        await site.start()
        PORT[0] = PORT[0] or site._server.sockets[0].getsockname()[1]
        runners.append(runner)
    try:
        for part in (test_address, test_unreadable, test_watch, test_price, test_two_users, test_failures,
                     test_limits_and_end, test_whose_address):
            print(f"--- {part.__name__}")
            await part()
    finally:
        for runner in runners:
            await runner.cleanup()

asyncio.run(main())
print(f"\n{len(failures)} failed" if failures else "\nAll passed")
sys.exit(1 if failures else 0)
