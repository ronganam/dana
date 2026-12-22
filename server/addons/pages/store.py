"""The pages Dana follows for each user (table ``pages``; docs/pages.md, "What is kept"). Every query is one user's;
times are stored in UTC."""

import datetime as dt
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from core import clock
from core.db import get_db_connection
from core.users import User
from addons.pages.compare import Noise

ADDON = "pages"
# Pages Dana follows for one user at most.
MAX_PAGES = 20
# Minutes between two looks: at first and after a change, and the most it grows to while nothing changes.
EVERY_MIN, EVERY_MAX = 30, 360


@dataclass
class Page:
    """``text`` (read at ``text_at``): the last look's, or the first's until the third. ``hashes``: the second
    look's lines. ``price`` stays when the page stops naming one."""
    url: str
    next_at: dt.datetime
    title: str = ""
    text: str = ""
    text_at: Optional[dt.datetime] = None
    hashes: List[str] = field(default_factory=list)
    noise: Noise = field(default_factory=Noise)
    price: Optional[float] = None
    currency: str = ""
    looks: int = 0
    etag: str = ""
    modified: str = ""
    looked_at: Optional[dt.datetime] = None
    every: int = EVERY_MIN
    fails: int = 0
    failed_since: Optional[dt.datetime] = None
    gone: int = 0


_TIMES = ("next_at", "text_at", "looked_at", "failed_since")


def _utc(at: Optional[dt.datetime]) -> Optional[str]:
    return at.astimezone(dt.timezone.utc).isoformat(timespec="seconds") if at is not None else None


def _page(row: Any) -> Page:
    given: Dict[str, Any] = {k: row[k] for k in row.keys() if k not in ("user_id", "created_at")}
    for name in _TIMES:
        given[name] = dt.datetime.fromisoformat(given[name]).astimezone(clock.get_timezone()) if given[name] else None
    given["hashes"] = json.loads(given["hashes"])
    given["noise"] = Noise.of(json.loads(given["noise"]))
    return Page(**given)


def all_of(user: User) -> List[Page]:
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM pages WHERE user_id = ? ORDER BY created_at, url", (user.id,)).fetchall()
    return [_page(r) for r in rows]


def looked_at(user: User, url: str) -> Optional[str]:
    """When Dana last saw the page for ``user`` (ISO 8601), or None."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT looked_at FROM pages WHERE user_id = ? AND url = ?", (user.id, url)).fetchone()
    return row["looked_at"] if row else None


def add(user: User, url: str) -> None:
    now = _utc(clock.now())
    with get_db_connection() as conn:
        conn.execute("INSERT OR IGNORE INTO pages (user_id, url, next_at, every, created_at) VALUES (?, ?, ?, ?, ?)",
                     (user.id, url, now, EVERY_MIN, now))
        conn.commit()


def save(user: User, page: Page) -> None:
    """Keep what a look changed; nothing when the page was dropped meanwhile."""
    values = {"title": page.title, "text": page.text, "hashes": json.dumps(page.hashes),
              "noise": json.dumps(page.noise.to_json()), "price": page.price, "currency": page.currency,
              "looks": page.looks, "etag": page.etag, "modified": page.modified, "every": page.every,
              "fails": page.fails, "gone": page.gone, **{name: _utc(getattr(page, name)) for name in _TIMES}}
    with get_db_connection() as conn:
        conn.execute(f"UPDATE pages SET {', '.join(f'{k} = ?' for k in values)} WHERE user_id = ? AND url = ?",
                     (*values.values(), user.id, page.url))
        conn.commit()


def drop(user: User, urls: Iterable[str]) -> None:
    with get_db_connection() as conn:
        conn.executemany("DELETE FROM pages WHERE user_id = ? AND url = ?", [(user.id, u) for u in urls])
        conn.commit()
