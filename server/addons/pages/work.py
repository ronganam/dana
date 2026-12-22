"""The rounds: which pages to look at now, and what a look means (docs/pages.md, "The first three looks",
"When a page can't be read")."""

import asyncio
import datetime as dt
import logging
from typing import Any, Dict, List
from urllib.parse import urlsplit

from core import clock, events, speak
from core.addons import registry
from core.users import User
from addons.pages import compare, fetch, readable, store
from addons.pages.event_types import EVENT, money
from addons.pages.store import EVERY_MAX, EVERY_MIN, Page

logger = logging.getLogger(__name__)

BROKEN = "pages.broken"
# Looks before a change is told: the first two and the third show what changes by itself.
BASELINE = 3
SLOWER = 1.25
AT_ONCE = 4
# Told that a page can't be followed: after this many failures in a row, this long after the first; or gone twice.
MAX_FAILS, FAILING_FOR, MAX_GONE = 3, dt.timedelta(hours=6), 2


async def round_for(user: User) -> int:
    """Follow the pages ``user``'s active watches name, and no other; returns how many were looked at."""
    wanted = events.interest(user.id, EVENT, "url")
    if wanted is None:  # not known yet (the server is starting)
        return 0
    kept = {p.url: p for p in store.all_of(user)}
    if set(kept) - wanted:
        store.drop(user, set(kept) - wanted)
    room = store.MAX_PAGES - len(set(kept) & wanted)
    new = sorted(wanted - set(kept))
    for url in new[:room]:
        store.add(user, url)
    for url in new[room:]:
        await _stop_watches(user, url, f"Dana follows at most {store.MAX_PAGES} pages for you.")
    now = clock.now()
    due = [p for p in store.all_of(user) if p.next_at <= now]
    turns = asyncio.Semaphore(AT_ONCE)

    async def one(page: Page) -> None:
        async with turns:
            try:
                await look_at(user, page)
            except Exception:
                logger.exception(f"A look at a page failed for user {user.id}")
                page.next_at = clock.now() + dt.timedelta(minutes=EVERY_MAX)
                store.save(user, page)
    await asyncio.gather(*(one(p) for p in due))
    return len(due)


async def look_at(user: User, page: Page) -> None:
    """One look at ``page``: kept first, then told."""
    learning = page.looks < BASELINE
    try:
        seen = await fetch.look(page.url, etag="" if learning else page.etag, modified="" if learning else page.modified)
        if seen.reading is not None and compare.shrunk(page.text, seen.reading.text):
            raise fetch.Unreadable(fetch.EMPTY)
    except fetch.Unreadable as e:
        await _failed(user, page, e)
        return
    page.fails, page.failed_since, page.gone, page.looked_at = 0, None, 0, seen.at
    page.looks += 1
    news = await asyncio.to_thread(_news, page, seen) if seen.reading is not None else []
    if news:
        page.every = EVERY_MIN
    elif not learning:
        page.every = min(EVERY_MAX, int(page.every * SLOWER))
    page.next_at = seen.at + dt.timedelta(minutes=page.every)
    store.save(user, page)
    if news and page.url in (events.interest(user.id, EVENT, "url") or ()):  # not when it was paused meanwhile
        for data in news:
            events.emit(EVENT, user, **data)


def _news(page: Page, seen: fetch.Look) -> List[Dict[str, Any]]:
    """The events of a look, ``page`` brought up to date. The first look is what later ones are compared with, the
    second only helps to tell what changes by itself; from the third on every change is news."""
    reading = seen.reading
    assert reading is not None
    page.title = reading.title or page.title
    page.etag, page.modified = seen.etag, seen.modified
    out: List[Dict[str, Any]] = []
    if page.text_at is None:
        page.price, page.currency = reading.price, reading.currency
    elif page.looks < BASELINE:
        page.hashes = compare.hashes(reading.text, seen.at)
        return []
    else:
        if page.looks == BASELINE:
            page.noise = compare.learn(page.text, page.text_at, page.hashes, reading.text, seen.at)
            page.hashes = []
        common = {"url": page.url, "title": page.title or urlsplit(page.url).hostname or ""}
        prices = None
        if reading.price is not None:
            if page.price is not None and page.currency == reading.currency and page.price != reading.price:
                prices = (page.price, reading.price)
                was, now = money(page.price, page.currency), money(reading.price, reading.currency)
                out.append({**common, "what": f"The price went from {was} to {now}", "before": was, "after": now,
                            "price": reading.price})
            page.price, page.currency = reading.price, reading.currency
        pieces = compare.changes(page.text, page.text_at, reading.text, seen.at, page.noise, prices=prices,
                                 cut=reading.cut or len(page.text.encode()) >= readable.TEXT_MAX * 0.9)
        out += [{**common, "what": p.what, "before": p.before, "after": p.after} for p in pieces]
    page.text, page.text_at = reading.text, seen.at
    return out


async def _failed(user: User, page: Page, why: fetch.Unreadable) -> None:
    now = clock.now()
    page.fails += 1
    page.failed_since = page.failed_since or now
    page.gone = page.gone + 1 if why.kind == fetch.GONE else 0
    if page.gone >= MAX_GONE or page.fails >= MAX_FAILS and now - page.failed_since >= FAILING_FOR:
        await _give_up(user, page, why.words)
        return
    wait = dt.timedelta(minutes=min(EVERY_MAX, EVERY_MIN * 2 ** min(page.fails, 10)))
    page.next_at = now + max(wait, why.retry_after or wait)
    store.save(user, page)


async def _stop_watches(user: User, url: str, why: str) -> List[str]:
    _, stopped = await registry.answer("watch_stop", user, EVENT, "url", url, why)
    return [w["id"] for w in stopped or []]


async def _give_up(user: User, page: Page, why: str) -> None:
    """Pause the watches on ``page`` with the reason, and tell the user once."""
    ids = await _stop_watches(user, page.url, why)
    store.drop(user, [page.url])
    if not ids:
        return
    name = page.title or urlsplit(page.url).hostname or page.url
    await speak.say(user, speak.Say(
        BROKEN, key=f"{compare.digest(page.url)}:{page.failed_since:%Y%m%d%H%M}", title=f"Dana can't follow “{name}” any more",
        text=f"{why} The watch on it is paused; turn it on to try again.",
        why=f"Dana tried {page.fails} times since {page.failed_since:%d/%m %H:%M}",
        link="/watches", data={"watches": ids}))


async def still_broken(user: User, data: Dict[str, Any]) -> bool:
    """Whether a watch paused for the page is still paused by Dana."""
    for watch_id in data.get("watches") or []:
        _, why = await registry.answer("watch_paused_why", user, str(watch_id))
        if why:
            return True
    return False
