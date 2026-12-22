"""Going to look at a web page (docs/pages.md, "Looking"): :func:`look`.

Only http and https, only addresses on the public internet: every request, a redirect's and robots.txt's too, goes
through its own ``core.outbound.Gate``, which checks the address it connects to. This holds for every user, whatever
they may do elsewhere. No cookies, no sign-in, no scripts; the site is told that a program asks (:data:`AGENT`), and
what it asks of programs in robots.txt is kept. One request at a time per host; at most 2 MB and 15 seconds; two
users who follow one page share a look."""

import asyncio
import datetime as dt
import email.utils
import re
import time
import weakref
import zlib
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urljoin, urlsplit

import aiohttp

from core import clock, outbound, web_address
from addons.pages import readable, robots

AGENT = "Dana/1.0 (personal assistant; looks at a page its user asked about)"
MAX_BYTES = 2 * 1024 * 1024
SECONDS = 15.0
MAX_REDIRECTS = 5
# A look is good for another user of the page for this long: shorter than the shortest time between two looks.
SHARED_FOR = dt.timedelta(minutes=29)
ROBOTS_FOR = dt.timedelta(days=1)
RETRY_AFTER_MAX = dt.timedelta(days=7)
REDIRECTS = (301, 302, 303, 307, 308)

# Why a page could not be read.
PRIVATE, ROBOTS, GONE, CLOSED, KIND, BIG, SCRIPTS, SILENT, FAULT, LOOP, EMPTY = (
    "private", "robots", "gone", "closed", "kind", "big", "scripts", "silent", "fault", "loop", "empty")
WORDS = {
    PRIVATE: "Dana looks only at pages on the public internet, and this address is not one.",
    ROBOTS: "The site asks programs not to look at this page, and Dana keeps to that.",
    GONE: "There is no page at this address.",
    CLOSED: "The site doesn't let Dana see this page: it opens only after signing in, or turns programs away.",
    KIND: "There is no page of text at this address, only a file.",
    BIG: "The page is too big for Dana to follow.",
    SCRIPTS: "The page is drawn by scripts in the browser, so Dana finds nothing on it to follow.",
    SILENT: "The site didn't answer.",
    FAULT: "The site has a fault right now.",
    LOOP: "The address keeps sending Dana on to other addresses.",
    EMPTY: "Almost nothing of the page is shown any more.",
}


class Unreadable(Exception):
    """The page could not be read: ``kind``, in words, and how long the site asked to be left alone."""

    def __init__(self, kind: str, retry_after: Optional[dt.timedelta] = None) -> None:
        super().__init__(WORDS[kind])
        self.kind = kind
        self.words = WORDS[kind]
        self.retry_after = retry_after


@dataclass(frozen=True)
class Look:
    """One look at a page. ``reading`` is None when the site said that nothing changed since ``etag`` / ``modified``."""
    at: dt.datetime
    reading: Optional[readable.Reading]
    etag: str = ""
    modified: str = ""


@dataclass(frozen=True)
class _Reply:
    status: int
    headers: Mapping[str, str]
    body: bytes


_hosts: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()
_pages: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()
_recent: Dict[str, Look] = {}
_robots: Dict[str, Tuple[dt.datetime, List[robots.Rule]]] = {}


def _lock(locks: "weakref.WeakValueDictionary[str, asyncio.Lock]", key: str) -> asyncio.Lock:
    lock = locks.get(key)
    if lock is None:
        lock = locks[key] = asyncio.Lock()
    return lock


def forget() -> None:
    """Drop what is kept in memory (tests)."""
    _recent.clear()
    _robots.clear()


class _Time:
    """The seconds left for one look; waiting for a turn at a host does not count."""

    def __init__(self) -> None:
        self.left = SECONDS


async def look(url: str, *, etag: str = "", modified: str = "") -> Look:
    """Look at ``url`` (as ``core.web_address.clean`` writes it), or take a look just made for another user.
    ``etag``, ``modified``: of the look the caller has; the site may then answer that nothing changed.

    Raises:
        Unreadable: no text could be read there.
    """
    async with _lock(_pages, url):
        now = clock.now()
        for key in [k for k, kept in _recent.items() if not dt.timedelta(0) <= now - kept.at < SHARED_FOR]:
            del _recent[key]
        kept = _recent.get(url)
        if kept is not None and (kept.reading is not None or (etag or modified)
                                 and (kept.etag, kept.modified) == (etag, modified)):
            return kept
        since = {"If-None-Match": etag} if etag else {}
        if modified:
            since["If-Modified-Since"] = modified
        got = await _open(url, since)
        if got.reading is None:
            got = Look(got.at, None, etag, modified)
        _recent[url] = got
        return got


async def _open(url: str, since: Mapping[str, str]) -> Look:
    budget = _Time()
    at = url
    for _ in range(MAX_REDIRECTS + 1):
        if not robots.allowed(await _rules(at), at):
            raise Unreadable(ROBOTS)
        reply = await _request(at, since, MAX_BYTES, budget)
        if reply.status not in REDIRECTS:
            return _taken(reply, bool(since))
        at = _next(at, reply)
    raise Unreadable(LOOP)


def _next(url: str, reply: _Reply) -> str:
    try:
        return web_address.clean(urljoin(url, reply.headers.get("Location", "")))
    except ValueError:
        raise Unreadable(FAULT) from None


def _taken(reply: _Reply, asked_since: bool) -> Look:
    now = clock.now()
    etag, modified = (reply.headers.get(name, "")[:500] for name in ("ETag", "Last-Modified"))
    if reply.status == 304 and asked_since:
        return Look(now, None, etag, modified)
    if reply.status in (404, 410):
        raise Unreadable(GONE)
    if reply.status == 429 or reply.status >= 500:
        raise Unreadable(FAULT, _retry_after(reply.headers.get("Retry-After", ""), now))
    if reply.status in (401, 402, 403, 407, 451):
        raise Unreadable(CLOSED)
    if reply.status != 200:
        raise Unreadable(FAULT)
    given = reply.headers.get("Content-Type", "")
    kind = given.split(";")[0].strip().lower() or _sniffed(reply.body)
    if not _is_text(kind):
        raise Unreadable(KIND)
    reading = readable.read(_decoded(reply.body, given), kind)
    if reading.scripted:
        raise Unreadable(SCRIPTS)
    if not reading.text:
        raise Unreadable(EMPTY)
    return Look(now, reading, etag, modified)


def _is_text(kind: str) -> bool:
    return kind.startswith("text/") or kind in ("application/xhtml+xml", "application/json", "application/xml") \
        or kind.endswith(("+json", "+xml")) and not kind.startswith("image/")


def _sniffed(body: bytes) -> str:
    start = body[:1000].lstrip().lower()
    return "text/html" if start.startswith((b"<!doctype html", b"<html")) else "text/plain" if b"\0" not in start else ""


def _decoded(body: bytes, content_type: str) -> str:
    named = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type, re.I)
    if body.startswith(b"\xef\xbb\xbf"):
        charset = "utf-8-sig"
    elif body.startswith((b"\xff\xfe", b"\xfe\xff")):
        charset = "utf-16"
    elif named:
        charset = named.group(1)
    else:
        meta = re.search(rb"<meta[^>]{0,200}charset\s*=\s*[\"']?([\w.:-]+)", body[:4096], re.I)
        charset = meta.group(1).decode("ascii") if meta else "utf-8"
    try:
        return body.decode(charset, "replace")
    except (LookupError, ValueError):
        return body.decode("utf-8", "replace")


def _retry_after(value: str, now: dt.datetime) -> Optional[dt.timedelta]:
    value = value.strip()
    if value.isdigit():
        wait = dt.timedelta(seconds=min(int(value), int(RETRY_AFTER_MAX.total_seconds())))
    else:
        try:
            until = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        wait = (until if until.tzinfo else until.replace(tzinfo=dt.timezone.utc)) - now
    return min(max(wait, dt.timedelta(0)), RETRY_AFTER_MAX)


async def _rules(url: str) -> List[robots.Rule]:
    """What the site of ``url`` asks of programs, kept a day."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    now = clock.now()
    for key in [k for k, (at, _) in _robots.items() if now - at >= ROBOTS_FOR]:
        del _robots[key]
    if origin in _robots:
        return _robots[origin][1]
    budget, at = _Time(), f"{origin}/robots.txt"
    rules: List[robots.Rule] = []
    for _ in range(MAX_REDIRECTS + 1):
        reply = await _request(at, {}, robots.MAX_BYTES, budget, cut=True)
        if reply.status not in REDIRECTS:
            break
        at = _next(at, reply)
    if reply.status == 429 or reply.status >= 500:  # it may ask not to: no look until it can be read
        raise Unreadable(FAULT, _retry_after(reply.headers.get("Retry-After", ""), now))
    if reply.status == 200:
        rules = robots.rules_for(reply.body.decode("utf-8", "replace"))
    _robots[origin] = (now, rules)
    return rules


async def _request(url: str, headers: Mapping[str, str], limit: int, budget: _Time, cut: bool = False) -> _Reply:
    """One request, no redirect followed. ``cut``: a longer body is cut instead of refused."""
    async with _lock(_hosts, (urlsplit(url).hostname or "").lower()):
        started = time.monotonic()
        try:
            async with asyncio.timeout(max(budget.left, 0.01)):
                await outbound.check_public_url(url)
                async with outbound.Gate() as gate:
                    try:
                        return await _send(gate.url, url, headers, limit, cut)
                    finally:
                        if gate.refused:
                            raise Unreadable(PRIVATE)
        except outbound.NoSuchHost:
            raise Unreadable(SILENT) from None
        except outbound.Refused:
            raise Unreadable(PRIVATE) from None
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError, zlib.error):
            raise Unreadable(SILENT) from None
        finally:
            budget.left -= time.monotonic() - started


async def _send(proxy: str, url: str, headers: Mapping[str, str], limit: int, cut: bool) -> _Reply:
    asked = {"User-Agent": AGENT, "Accept": "text/html, application/xhtml+xml, text/plain;q=0.9, application/json;q=0.8, "
             "*/*;q=0.1", "Accept-Encoding": "gzip, deflate", "Accept-Language": "*", **headers}
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar(), auto_decompress=False, trust_env=False) as http:
        async with http.get(url, headers=asked, proxy=proxy, allow_redirects=False) as r:
            body = b"" if r.status != 200 else await _body(r, limit, cut)
            return _Reply(r.status, r.headers.copy(), body)


async def _body(r: Any, limit: int, cut: bool) -> bytes:
    """The body unpacked, never more than ``limit`` bytes of it (what is packed may be far smaller than it is)."""
    coding = r.headers.get("Content-Encoding", "").strip().lower()
    if coding not in ("", "identity", "gzip", "x-gzip", "deflate"):
        raise ValueError("an encoding that was not asked for")
    packed = zlib.decompressobj(47) if coding not in ("", "identity") else None
    out = bytearray()
    async for chunk in r.content.iter_chunked(65536):
        out += packed.decompress(chunk, limit + 1 - len(out)) if packed is not None else chunk
        if len(out) > limit:
            if cut:
                return bytes(out[:limit])
            raise Unreadable(BIG)
    return bytes(out)
