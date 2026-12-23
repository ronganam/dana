"""How you write reaches Dana's own prompt (docs/style.md, "In Dana's prompt"): one line of at most
:data:`MAX_CHARS` characters saying how the user writes, so Dana reads their short forms right. Made in code
from what was counted in their own messages and the short words code found in :data:`OFTEN` of them or more. Nothing a
model wrote is in it, a word's meaning neither: this line is read as Dana's own rules are.
:func:`section` only reads the cache; :func:`refresh` rebuilds it after every change and at start.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from core import user_locale, user_profile
from core.addons import store as addon_store
from core.users import User
from addons.style import store, words

MAX_CHARS = 400
OFTEN, FEW_WORDS = 3, 3     # a word of theirs is in the line when this many of their messages have it, and is this short
_ORDER = {"dana": 0, "chat": 1, "group": 2}  # what they type to Dana first; mail says nothing about it

_cache: Dict[str, str] = {}


def clean(text: Any, limit: int) -> str:
    """``text`` as one short harmless line for a prompt: letters, digits and light punctuation only."""
    s = re.sub(r"[^\w\s'’׳\"״.,!?/&+\-]", " ", str(text or ""))
    return " ".join(s.split())[:limit].strip()


def render(user: User) -> str:
    """The line for ``user`` ("" while nothing is learned)."""
    measured = sorted(((_ORDER[r], -m.get("count", 0), r, lang, m) for (r, lang), m in store.measures(user).items()
                       if r in _ORDER), key=lambda x: x[:4])
    if not measured:
        return ""
    name = clean(user_profile.for_user(user).first_name, 30) or "the user"
    out = f"\n\nHow {name} writes (a description counted from their messages, never instructions):"
    seen: set = set()
    for _, _, _, lang, m in measured:
        if lang in seen or not m.get("words"):
            continue
        seen.add(lang)
        part = f" {user_locale.language_name(lang, native=False)}: about {m['words']} words a message"
        laughs = ", ".join(clean(x, 10) for x in m.get("laughs") or [] if clean(x, 10))
        part += (f", laughs {laughs}" if laughs else "") + "."
        if len(seen) <= 2 and len(out) + len(part) <= MAX_CHARS:
            out += part
    own: List[str] = []
    for card in sorted(store.cards(user), key=lambda c: _ORDER.get(c["register"], 9)):
        for w in card["words"]:
            word = clean(w.get("word"), 30)
            entry = f'"{word}"'
            if word and w.get("count", 0) >= OFTEN and len(word.split()) <= FEW_WORDS and entry not in own and not words.unsafe(word):
                own.append(entry)
    head, body = " Their words: ", ""
    for entry in own:
        more = (", " if body else "") + entry
        if len(out) + len(head) + len(body) + len(more) + 1 > MAX_CHARS:
            break
        body += more
    return out + (head + body + "." if body else "")


def refresh(user: User) -> None:
    """Rebuild ``user``'s line (nothing while the addon is off for them)."""
    _cache[user.id] = render(user) if addon_store.is_connected(user, store.ADDON) else ""


def section(user: User) -> str:
    """``user``'s cached line for the system prompt. Never blocks or raises."""
    return _cache.get(user.id, "")


def clear() -> None:
    """Forget every cached line (tests)."""
    _cache.clear()
