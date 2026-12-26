"""Text somebody made to take long, in every new part that reads others' words with patterns: web pages, matters, the way
the user writes, prepared answers, mail. Python's ``re`` keeps the whole server waiting, in a thread too, so each reader
gets the longest text it can meet, one short piece repeated, and has LIMIT seconds for it.

Run: bin/test test_hostile_text
"""
import base64
import datetime as dt
import os
import signal
import sys
import time
from typing import Any, Callable, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("hostile_text_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"
sys.path.insert(0, str(testenv.SERVER))

from core import charset, find_out, text_guard
from addons.gmail import content
from addons.matters import moments, prefilter, records
from addons.pages import compare, fetch, readable, robots
from addons.style import words
from addons.travel import places

# A reader takes well under half a second on a workstation; the limit leaves room for a busy, slower machine. What these
# texts are for took minutes, or never ended. A quarter of the longest text is read: what goes wrong with the whole of
# it is far past the limit with that too.
LIMIT = 4
SHARE = 4
failures: List[str] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {str(detail)[:400]}" if not cond else ""))
    if not cond:
        failures.append(name)


class TooLong(BaseException):
    pass


def _stop(*_: Any) -> None:
    raise TooLong()

signal.signal(signal.SIGALRM, _stop)


def ends(name: str, read: Callable[[str], Any], size: int, pieces: List[str]) -> None:
    """``read`` answers in time for each of ``pieces`` repeated to ``size`` characters, alone and with an end that makes
    a pattern look back."""
    late, worst = [], (0.0)
    size = max(1, size // SHARE)
    for piece in pieces:
        for end in ("", "\u2026!"):
            text = (piece * (size // len(piece) + 1))[:size] + end
            began = time.monotonic()
            signal.alarm(LIMIT)
            try:
                read(text)
            except TooLong:
                late.append(piece)
                break
            finally:
                signal.alarm(0)
            worst = max(worst, time.monotonic() - began)
    check(f"in time: {name} (the longest {worst:.2f} s)", not late, late)


# Runs that a pattern can begin at every place of, and go through again from each.
RUNS = ["1", "123 ", "123,", "1.1.", "10:10-", "\u20aa1", "a", "a.", "a-", "a@a-", "a.a", "1a2b3c ", "-----", "--- ", " ", "\n", "[ ",
        "hi, ", "Aa ", "רחוב א ", "היי ", "12/12 ", "from 1 to 2 ", "1 am ", "of the ", "> a\n", "order #", "x" * 50 + " "]
TAGS = ["<", "<a>", "</a>", "<a href=http://x.example>x", "<a href=http://x.example>x</a>", "<b a='", "<!--", "<title>x</title>", "<h1>x</h1>",
        "<td>x", "<blockquote>", '<script type="application/ld+json">{', "&lt;", "&#1;", "<nav>", "1<b>2</b>"]


def _page(text: str) -> None:
    try:
        readable.read(text, "text/html")
    except readable.TooMuch:
        pass


def test_pages() -> None:
    ends("a page", _page, fetch.MAX_BYTES, TAGS + ["123 ", "\u20aa1"])
    ends("a page with a main heading", lambda t: _page("<h1>Lamp</h1><p>" + t), 300_000, RUNS)
    ends("a page's own data about a product", lambda t: _page(f'<script type="application/ld+json">{t}</script>'), fetch.MAX_BYTES,
         ["[", '{"@graph":[', '{"a":', "1"])
    ends("text", lambda t: readable.read(t, "text/plain"), 300_000, RUNS)
    ends("JSON", lambda t: readable.read(t, "application/json"), fetch.MAX_BYTES, ["[", '{"a":', "[1,"])
    at = dt.datetime(2027, 1, 3, 12, 0)
    ends("what is new on a page", lambda t: compare.changes("Lamp\n" + t, at, "Desk\n" + t[::-1], at + dt.timedelta(hours=1), compare.Noise()),
         60_000, RUNS)
    ends("what a site asks of programs", lambda t: robots.allowed(robots.rules_for(t), "https://site.example/" + "a" * 2000), robots.MAX_BYTES,
         ["user-agent: *\n", "user-agent: *\ndisallow: /*a*a*a*b\n", "user-agent: *\ndisallow: " + "*a" * 1000 + "b\n", "allow:/\n"])
    many = "user-agent: *\n" * 2000 + "disallow: /a\n" * 2000
    check("a group named again has its rules once", len(robots.rules_for(many)) == 2000, len(robots.rules_for(many)))


def test_charsets() -> None:
    body = b"-" * 300_000 + b"abc"
    for named in ("punycode", "idna", "unicode_escape", "zlib", "rot13", "utf-7", "nonsense"):
        ends(f"a page in {named}", lambda _: fetch._decoded(body, f"text/html; charset={named}"), 1, ["x"])
        check(f"{named} is read as UTF-8", fetch._decoded("שלום".encode(), f"text/html; charset={named}") == "שלום")
    for named, codec in (("windows-1255", "cp1255"), ("ISO-8859-8-I", "iso8859-8"), ("utf-16le", "utf-16-le"), ("utf8", "utf-8")):
        check(f"{named} is known", charset.decode("שלום".encode(codec), named) == "שלום")
    check("Shift_JIS and GB2312 are known", charset.decode("東京".encode("cp932"), "Shift_JIS") == "東京"
          and charset.decode("北京".encode("gb2312"), "gb2312") == "北京")
    check("what does not fit becomes a mark, not an error", charset.decode(b"a\xffb", "utf-8") == "a\ufffdb")


def _mail(text: str, kind: str = "text/plain", named: str = "utf-8") -> Dict[str, Any]:
    return {"mimeType": kind, "headers": [{"name": "Content-Type", "value": f"{kind}; charset={named}"}],
            "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()}}


def test_mail() -> None:
    ends("a mail in HTML", lambda t: content.body_text(_mail(t, "text/html")), 300_000, TAGS)
    ends("a mail in punycode", lambda t: content.body_text(_mail(t, named="punycode")), 300_000, ["-", "abc"])
    ends("a mail's header", content.decoded, 20_000, ["=?utf-8?q?a?= ", "=?punycode?q?abc", "=?", "?="])


def test_messages() -> None:
    def came(text: str, service: bool) -> None:
        prefilter.left_out(prefilter.Incoming("whatsapp", "r", text, "Noga", "k", service=service), set())

    ends("whether a message can begin a matter", lambda t: came("Your order 5512 " + t, False), 30_000, RUNS)
    ends("the same, from a business", lambda t: came(t, True), 30_000, RUNS)
    today = dt.date(2027, 1, 3)
    ends("the day and hour in a quote", lambda t: (moments.day_written(dt.date(2027, 1, 9), records.normal(t), today),
                                                  moments.time_written(dt.time(10, 0), records.normal(t))), 20_000, RUNS)
    ends("the numbers of what was found, in what was read", lambda t: find_out._unread_numbers(t[:600], t), 20_000, [*RUNS, "1 ", "1,", "1-. "])
    ends("codes and card numbers to hide", lambda t: text_guard.value_for_app(t, True), 30_000, [*RUNS, "1 ", "1-", "12 ", "4580 ", "4580-", "code 1 ", "code 123456 ", "tap 73 ", "https://x.example/abcdefghijklmnop1 "])
    ends("an event's place", lambda t: places.place_of(_event(t), []), 20_000, RUNS)


def _event(where: str) -> places.Event:
    start = dt.datetime(2027, 1, 4, 9, 0, tzinfo=dt.timezone.utc)
    e = {"id": "e", "title": where, "start": start.isoformat(), "end": (start + dt.timedelta(hours=1)).isoformat(), "all_day": False,
         "location": where, "free": False, "online": False}
    return places.upcoming([e])[0]


def test_style() -> None:
    masker = words.Masker(["Noa Levi", "Gal"], ["Family trip"], ["Robin"])
    ends("a message without its names and numbers", lambda t: (masker.mask(t), masker.mask(t, strict=True), masker.example(t)), 4000, RUNS)
    ends("the user's own words of a mail", lambda t: words.own_words(t, 4000), 60_000, RUNS)
    ends("what is left in a text", lambda t: (words.unsafe(t), words.links(t), words.numbers(t), words.mixes(t)), 60_000, RUNS)
    check("what must not be kept is still found", all(words.unsafe(t) for t in (
        "see site.example/page", "robin@mail.example", "www.site.example", "call 054123", "ftp://x"))
        and not any(words.unsafe(t) for t in ("and/or", "ok. thanks", "1/2")))


if __name__ == "__main__":
    for test in (test_pages, test_charsets, test_mail, test_messages, test_style):
        test()
    print(f"\n{len(failures)} failed" if failures else "\nAll passed")
    sys.exit(1 if failures else 0)
