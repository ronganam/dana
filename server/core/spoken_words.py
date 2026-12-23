"""The user's own words, for turning their speech into text (docs/configuration.md, "Transcription").

A speech-to-text model knows the language, not the people and rooms of one home: "Noa", a lamp's
name, a project's title. :func:`for_user` collects such words: core's own (the user's name, their
places, the add-ons they have) and what each add-on gives with ``@addon.provide("spoken_words")``:
``def f(user) -> list[str]`` (sync or async), the names the user is likely to say, the likeliest first.

The sources take turns, so a long address list never crowds out the rooms, and the list stops at
:data:`MAX_WORDS`: a longer one stops helping. The words go only to the model that transcribes
(``core/llm.py``, ``core/live_transcript.py``), never into a prompt or a log.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
from itertools import zip_longest
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core import zones
from core.addons import registry, store
from core.users import User

logger = logging.getLogger(__name__)

KEY = "spoken_words"
MAX_WORDS = 60
MAX_CHARS = 40
TTL_SECONDS = 600.0
# An add-on that takes longer than this is left out of this turn: the user is waiting for their words.
WAIT_SECONDS = 1.0

_NOT_SAID = re.compile(r"[^\w\s'’\"״׳&.+\-]|_")
_cache: Dict[Tuple[str, Tuple[str, ...]], Tuple[float, List[str]]] = {}


def clean(word: Any) -> str:
    """``word`` as it is said: no emoji or signs, one space between words; "" for one that is no help
    (no letters, a single letter, longer than :data:`MAX_CHARS`)."""
    text = " ".join(_NOT_SAID.sub(" ", str(word or "")).split()).strip(" .-+&'\"")
    return text if len(text) <= MAX_CHARS and sum(c.isalpha() for c in text) >= 2 else ""


def mix(sources: Iterable[Iterable[Any]], limit: int = MAX_WORDS) -> List[str]:
    """One list from several, each in turn giving its next word; cleaned, without repeats."""
    out: Dict[str, str] = {}
    for turn in zip_longest(*[[w for w in map(clean, s) if w] for s in sources]):
        for word in turn:
            if word and len(out) < limit:
                out.setdefault(word.casefold(), word)
    return list(out.values())


def _own(user: User) -> List[str]:
    names = [user.name, *re.split(r"[,;]", user.other_names or "")]
    return names + [z.name for z in zones.list_zones(user)]


def _addon_titles(user: User) -> List[str]:
    return [registry.get_addon(name).title for name in store.connected_addons(user)]


async def _ask(hook: Any, user: User) -> List[Any]:
    try:
        call = hook.func(user) if inspect.iscoroutinefunction(hook.func) else asyncio.to_thread(hook.func, user)
        return list(await asyncio.wait_for(call, WAIT_SECONDS) or [])
    except Exception as e:
        logger.warning(f"Spoken words: none from {hook.addon} for user {user.id}: {type(e).__name__}")
        return []


async def for_user(user: Optional[User]) -> List[str]:
    """At most :data:`MAX_WORDS` words ``user`` is likely to say (kept for :data:`TTL_SECONDS`);
    ``[]`` without a user. Never raises: without them the speech is still transcribed."""
    if user is None:
        return []
    try:
        hooks = registry.providers(KEY, user)
        key = (user.id, tuple(h.addon for h in hooks))
        kept = _cache.get(key)
        if kept and time.monotonic() - kept[0] < TTL_SECONDS:
            return kept[1]
        given = await asyncio.gather(*[_ask(h, user) for h in hooks])
        words = mix([await asyncio.to_thread(_own, user), *given])
        words = mix([[*words, *_addon_titles(user)]])  # most are ordinary words: only where there is room
        _cache[key] = (time.monotonic(), words)
        return words
    except Exception:
        logger.warning(f"Spoken words: none for user {user.id}", exc_info=True)
        return []


def forget(user: Optional[User] = None) -> None:
    """Collect again on next use: one user's words, or everybody's."""
    for key in [k for k in _cache if user is None or k[0] == user.id]:
        del _cache[key]
