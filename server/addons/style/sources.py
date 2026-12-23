"""Where How you write learns from (docs/style.md, "Sources"): the ``style_source`` providers of the user's
connected add-ons, and the two this addon gives itself, what they typed to Dana and the samples they pasted.
"""
from __future__ import annotations

import asyncio
import datetime
import inspect
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from core import session, thread, trust
from core.addons import StyleItem, StyleSource, registry
from core.db import connection
from core.users import User
from addons.style import measure, store

logger = logging.getLogger(__name__)

PROVIDER = "style_source"
NAMES = "known_names"       # ``def f(user) -> list[str]``: names of people an add-on knows, for masking
KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
TYPED, SAMPLES = "typed", "samples"
LOOK_BACK_DAYS = 365
MIN_WORDS = 3               # shorter messages to Dana are commands, not prose
COUNT_SECONDS = 4.0
COUNT_TTL = 600.0
MACHINE_SESSIONS = ("watch-", "job-")  # their "user" messages are Dana's own

_counts: Dict[Tuple[str, str], Tuple[float, Optional[int]]] = {}


async def offered(user: User) -> List[StyleSource]:
    """The sources ``user`` can turn on now: their connected add-ons', then the addon's own."""
    out: List[StyleSource] = []
    for hook in registry.providers(PROVIDER, user):
        try:
            got = await hook.func(user) if inspect.iscoroutinefunction(hook.func) else \
                await asyncio.to_thread(hook.func, user)
        except Exception as e:
            logger.warning(f"How you write: the sources of {hook.addon} failed for user {user.id}: {e}")
            continue
        for s in got or []:
            if isinstance(s, StyleSource) and KEY.match(s.key) and s.key not in {o.key for o in out}:
                out.append(s)
    return sorted(out, key=lambda s: s.key in (TYPED, SAMPLES))


async def find(user: User, key: str) -> Optional[StyleSource]:
    return next((s for s in await offered(user) if s.key == key), None)


async def count(user: User, source: StyleSource) -> Optional[int]:
    """How many messages the source would read, when it can tell cheaply (kept ten minutes)."""
    if source.count is None:
        return None
    hit = _counts.get((user.id, source.key))
    if hit and time.monotonic() - hit[0] < COUNT_TTL and source.key not in (TYPED, SAMPLES):
        return hit[1]
    try:
        n: Optional[int] = int(await asyncio.wait_for(source.count(), COUNT_SECONDS))
    except Exception as e:
        logger.info(f"How you write: {source.key} could not be counted for user {user.id}: {type(e).__name__}")
        n = None
    _counts[(user.id, source.key)] = (time.monotonic(), n)
    return n


async def known_names(user: User) -> List[str]:
    """The names of the people the user's add-ons know (people, contacts)."""
    out: List[str] = []
    for hook in registry.providers(NAMES, user):
        try:
            got = await hook.func(user) if inspect.iscoroutinefunction(hook.func) else \
                await asyncio.to_thread(hook.func, user)
        except Exception as e:
            # Without them names would be kept as they are: better not to learn now.
            raise RuntimeError(f"the names {hook.addon} knows could not be read ({type(e).__name__})") from e
        out += [str(n) for n in got or [] if n]
    return out


# --- What the user typed to Dana ----------------------------------------------------------------

def _text(message: Dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, list):
        content = " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return content.strip() if isinstance(content, str) else ""


def _typed_by_user(message: Any) -> str:
    """The words of a stored message the user typed ("": Dana's, a tool's, spoken, a tapped button, a short command)."""
    if not isinstance(message, dict) or message.get("role") != "user" or message.get("ignored") or message.get("tap"):
        return ""
    if message.get("input") == "spoken":
        return ""
    text = _text(message)
    return text if len(text.split()) >= MIN_WORDS and not trust.app_words(text) else ""


def typed(user: User, limit: int) -> List[StyleItem]:
    """What ``user`` typed to Dana in the last year, newest first: the shared thread and its archive (typed
    messages only) and their other chats."""
    since = time.time() - LOOK_BACK_DAYS * 86400
    out: List[StyleItem] = []

    def add(item_id: str, at: datetime.datetime, message: Any) -> None:
        text = _typed_by_user(message)
        if text:
            out.append(StyleItem(item_id, store.utc(at), text, "Dana", "dana", "dana"))

    with connection() as conn:
        rows = conn.execute("SELECT seq, ts, device, message FROM thread_messages WHERE user_id = ? AND thread_id = ? "
                            "AND ts > ? ORDER BY seq DESC", (user.id, thread.THREAD_ID, since)).fetchall()
        rows += conn.execute("SELECT seq, ts, device, message FROM thread_archive WHERE user_id = ? AND thread_id = ? "
                             "AND ts > ? ORDER BY seq DESC LIMIT ?",
                             (user.id, thread.THREAD_ID, since, limit * 6)).fetchall()
    for r in rows:
        try:
            message = json.loads(r["message"])
        except ValueError:
            continue
        # Only what a client said was typed; device "other" is Dana's own work (a job, a watch).
        if isinstance(message, dict) and message.get("input") == "typed" and r["device"] != "other":
            add(f"thread-{r['seq']}", datetime.datetime.fromtimestamp(r["ts"], datetime.timezone.utc), message)
    floor = datetime.datetime.fromtimestamp(since, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    for s in session.owner_histories(user.id, "session_id != ? AND updated_at > ?", (thread.THREAD_ID, floor),
                                     order="updated_at DESC LIMIT 200"):
        sid = s["session_id"]
        if sid.startswith(MACHINE_SESSIONS) or registry.session_owner(user, sid) is not None \
                or trust.read(s["history"], user.id).app:
            continue
        at = datetime.datetime.fromisoformat(str(s["updated_at"])).replace(tzinfo=datetime.timezone.utc)
        for i, message in enumerate(s["history"]):
            add(f"{sid}-{i}", at, message)
    return sorted(out, key=lambda i: i.at, reverse=True)[:limit]


# --- Pasted samples -------------------------------------------------------------------------------

def sample_items(user: User, limit: int) -> List[StyleItem]:
    """The pasted samples: of chats, each line is a message; a mail is one text."""
    out: List[StyleItem] = []
    for s in store.samples(user):
        parts = [s["text"]] if s["register"] == "mail" else [x for x in s["text"].splitlines() if x.strip()]
        out += [StyleItem(f"sample-{s['id']}-{i}", s["created_at"], p, "a sample", f"{measure.PASTED}{s['id']}", s["register"])
                for i, p in enumerate(parts)]
    return out[:limit]


def own(user: User) -> List[StyleSource]:
    """The addon's own two sources."""
    async def typed_items(skip: Set[str], limit: int) -> List[StyleItem]:
        return await asyncio.to_thread(typed, user, limit)

    async def typed_count() -> int:
        return len(await typed_items(set(), 400))

    async def pasted(skip: Set[str], limit: int) -> List[StyleItem]:
        return await asyncio.to_thread(sample_items, user, limit)

    async def pasted_count() -> int:
        return len(await pasted(set(), 400))

    return [StyleSource(TYPED, "What you type to Dana", "Helps Dana understand you. Not used for messages to people.",
                        typed_items, count=typed_count),
            StyleSource(SAMPLES, "Samples you paste", "Messages or mail you wrote, pasted here.", pasted,
                        count=pasted_count)]
