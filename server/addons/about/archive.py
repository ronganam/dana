"""About you: the user's past conversations (docs/about.md, "Conversations").

The shared thread's old messages are archived by core (core/thread_archive.py:
conversations, words, search). This module adds what the user chooses and
what costs a model call:

- **summaries**: each closed conversation gets one or two plain sentences from
  the background model (purpose ``thread_summary``, low effort), a few
  conversations per pass, oldest first; a conversation that fails three times
  is left without one;
- **retention**: the ``keep_conversations`` setting of the user's ``about``
  connection (days; empty or ``forever``: kept forever); older conversations
  are deleted by the daily job.
"""
from __future__ import annotations

import asyncio
import datetime
import logging
from typing import Any, Dict, List, Optional

from core import budget, llm, thread_archive, user_profile
from core.addons import store
from core.users import User
from addons.about.facts import ADDON

logger = logging.getLogger(__name__)

KEEP_SETTING = "keep_conversations"
KEEP_CHOICES = ("forever", "365", "90", "30")   # what the page offers (any whole number of days is accepted)
PURPOSE = "thread_summary"
SUMMARY_PER_PASS = 3
SUMMARY_INPUT_CHARS = 8_000
SUMMARY_MAX_CHARS = 400
SUMMARY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {"summary": {"type": "string"}},
    "required": ["summary"],
}


def keep_days(user: User) -> Optional[int]:
    """How many days ``user`` keeps past conversations (None: forever)."""
    conn = store.get(user, ADDON)
    raw = str((conn.settings.get(KEEP_SETTING) if conn else "") or "").strip().lower()
    try:
        days = int(raw)
    except ValueError:
        return None
    return days if days > 0 else None


def set_keep(user: User, value: str) -> Optional[int]:
    """Store ``user``'s retention (``forever`` or a whole number of days ≥ 1)
    and apply it at once. Returns the days kept (None: forever).

    Raises:
        ValueError: anything else.
    """
    v = str(value or "").strip().lower()
    if v not in ("", "forever"):
        if not v.isdigit() or int(v) < 1:
            raise ValueError("keep must be 'forever' or a number of days")
        v = str(int(v))
    store.update(user, ADDON, settings={KEEP_SETTING: "" if v in ("", "forever") else v}, by=user)
    expire(user)
    return keep_days(user)


def expire(user: User, now: Optional[datetime.datetime] = None) -> int:
    """Delete ``user``'s conversations older than their retention. Returns how many."""
    days = keep_days(user)
    if not days:
        return 0
    moment = (now or datetime.datetime.now(datetime.timezone.utc)).timestamp()
    n = thread_archive.expire(user.id, moment - days * 86400.0)
    if n:
        logger.info(f"About: user {user.id} keeps conversations {days} days, deleted {n}")
    return n


def summary_prompt(user: User, lines: List[Dict[str, Any]]) -> str:
    """The summary prompt for one conversation of ``user``."""
    owner = user_profile.for_user(user).name
    text = "\n".join(f"{owner if m['role'] == 'user' else 'Dana'}: {m['text'][:600]}" for m in lines)
    if len(text) > SUMMARY_INPUT_CHARS:
        half = SUMMARY_INPUT_CHARS // 2
        text = text[:half] + "\n…\n" + text[-half:]
    return (
        f"Summarise this past conversation between {owner} and their assistant Dana in one or two short plain "
        f"sentences (under 300 characters) that say what it was about and what was decided or done, naming the "
        f"people, places and things involved so it can be found by searching later. Write in the language "
        f"{owner} mostly used. No preamble.\n\n{text}"
    )


async def summarize_pending(user: User) -> int:
    """Write the summaries ``user``'s closed conversations still lack (a few
    per pass). Skipped without a model key or while the budget holds
    background work. Returns how many were written."""
    if not llm.configured("briefs") or budget.holds(PURPOSE):
        return 0
    written = 0
    for conv in await asyncio.to_thread(thread_archive.pending_summaries, user.id, SUMMARY_PER_PASS):
        lines = await asyncio.to_thread(thread_archive.transcript, user.id, conv["id"])
        if not lines:
            thread_archive.set_summary(user.id, conv["id"], "", conv["last_seq"])
            continue
        try:
            out = await llm.complete_json(summary_prompt(user, lines), SUMMARY_SCHEMA, purpose=PURPOSE,
                                          effort="low", temperature=0.2, timeout=60.0, ref=str(conv["id"]))
        except asyncio.CancelledError:
            raise
        except budget.Paused:
            break
        except Exception as e:
            logger.warning(f"About: summary of conversation {conv['id']} (user {user.id}) failed: {e}")
            thread_archive.summary_failed(user.id, conv["id"])
            continue
        summary = " ".join(str(out.get("summary") or "").split())[:SUMMARY_MAX_CHARS]
        thread_archive.set_summary(user.id, conv["id"], summary, conv["last_seq"])
        written += 1
    return written
