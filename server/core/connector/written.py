"""The net under "Whose words" (docs/connector.md, "The net"; table ``connector_texts``, core m0022).

Marking an app's words (core/authorship.py) depends on every writer cooperating: an add-on that stores an
app's text and puts it into a prompt without its frame would let it be read as Dana's own. This net does not
depend on them. Every call a connected app makes (and every call Dana's agent makes in work done for one) is
recorded (core/connector/record.py); :func:`remember` keeps, per user, pieces of the free text in its
arguments, and :func:`find` tells whether a prompt holds one. ``core/trust.py`` then reads the turn as one
holding a connected app's words (the strict tier) and logs where it leaked.

A piece is a run of words (letters and digits; case, punctuation and spacing ignored): :data:`PIECE_WORDS`
words starting every :data:`PIECE_STEP` words of a text, so any verbatim copy of :data:`PIECE_WORDS` +
:data:`PIECE_STEP` - 1 words or more holds a whole piece; a text of :data:`MIN_WORDS` to :data:`PIECE_WORDS`
words is one piece. Short texts (fewer than :data:`MIN_WORDS` words or :data:`MIN_CHARS` characters) are never
kept, so ordinary words never match. Kept :data:`WINDOW_DAYS` days, at most :data:`MAX_PIECES` per user (the
newest), at most :data:`PIECES_PER_CALL` per call, from the first :data:`VALUE_CHARS` characters of each text.

It cannot catch what a model reworded, translated or summarised, nor a copy shorter than a piece: it is a net
under the marks, not the rule.
"""

from __future__ import annotations

import datetime
import logging
import re
import threading
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core.db import connection

logger = logging.getLogger(__name__)

WINDOW_DAYS = 30
MAX_PIECES = 3000
PIECES_PER_CALL = 64
VALUE_CHARS = 4000
PIECE_WORDS = 6
PIECE_STEP = 3
MIN_WORDS = 5
MIN_CHARS = 24

_WORD = re.compile(r"\w+")
# Keys whose values are not free text (ids, kinds, times, numbers as text).
_NOT_TEXT = re.compile(r"(^|_)(id|ids|kind|type|status|at|time|date|when|level|domain|service|entity_id|"
                       r"action_id|project_id|group|lang|language)$", re.I)

# user id → (version, index): first two words → the pieces (tuples of words) that start with them.
_index: Dict[str, Tuple[int, Dict[Tuple[str, str], List[Tuple[str, ...]]]]] = {}
_versions: Dict[str, int] = {}
_lock = threading.Lock()


def words(text: str) -> List[str]:
    """``text``'s words as the net compares them (case folded, punctuation dropped)."""
    return _WORD.findall(str(text or "").casefold())


def pieces_of(text: str) -> List[Tuple[str, ...]]:
    """The pieces kept of one free text (:data:`PIECE_WORDS` words every :data:`PIECE_STEP`; none when short)."""
    found = words(str(text or "")[:VALUE_CHARS])
    if len(found) < MIN_WORDS or len(" ".join(found)) < MIN_CHARS:
        return []
    if len(found) <= PIECE_WORDS:
        return [tuple(found)]
    out = []
    for start in range(0, len(found) - PIECE_WORDS + 1, PIECE_STEP):
        piece = tuple(found[start:start + PIECE_WORDS])
        if len(" ".join(piece)) >= MIN_CHARS:
            out.append(piece)
    last = tuple(found[-PIECE_WORDS:])
    if last not in out and len(" ".join(last)) >= MIN_CHARS:
        out.append(last)
    return out


def _texts(value: Any, key: str = "") -> Iterable[str]:
    if isinstance(value, str):
        if not _NOT_TEXT.search(key):
            yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _texts(v, str(k))
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _texts(v, key)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def remember(user_id: str, app_id: str, args: Any) -> int:
    """Keep the pieces of the free text in one call's arguments (``args``) of ``user_id``'s app ``app_id``;
    returns how many. Never raises: the net must not break a call."""
    try:
        found: List[Tuple[str, ...]] = []
        for text in _texts(args):
            for piece in pieces_of(text):
                if piece not in found:
                    found.append(piece)
        found = found[:PIECES_PER_CALL]
        if not found:
            return 0
        now = _now()
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=WINDOW_DAYS)).isoformat(
            timespec="seconds")
        with connection() as conn:
            conn.executemany("INSERT INTO connector_texts (user_id, app_id, at, piece) VALUES (?, ?, ?, ?) "
                             "ON CONFLICT (user_id, piece) DO UPDATE SET at = excluded.at, app_id = excluded.app_id",
                             [(user_id, app_id, now, " ".join(p)) for p in found])
            conn.execute("DELETE FROM connector_texts WHERE user_id = ? AND at < ?", (user_id, cutoff))
            conn.execute("DELETE FROM connector_texts WHERE user_id = ? AND piece NOT IN (SELECT piece FROM "
                         "connector_texts WHERE user_id = ? ORDER BY at DESC LIMIT ?)",
                         (user_id, user_id, MAX_PIECES))
        with _lock:
            _versions[user_id] = _versions.get(user_id, 0) + 1
        return len(found)
    except Exception:
        logger.exception("The connector's net could not keep an app's words")
        return 0


def _load(user_id: str) -> Dict[Tuple[str, str], List[Tuple[str, ...]]]:
    with _lock:
        version = _versions.setdefault(user_id, 0)
        cached = _index.get(user_id)
        if cached is not None and cached[0] == version:
            return cached[1]
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=WINDOW_DAYS)).isoformat(
        timespec="seconds")
    index: Dict[Tuple[str, str], List[Tuple[str, ...]]] = {}
    try:
        with connection() as conn:
            rows = conn.execute("SELECT piece FROM connector_texts WHERE user_id = ? AND at >= ? ORDER BY at DESC "
                                "LIMIT ?", (user_id, cutoff, MAX_PIECES)).fetchall()
    except Exception:
        logger.exception("The connector's net could not read the apps' words")
        rows = []
    for row in rows:
        piece = tuple(str(row["piece"]).split(" "))
        if len(piece) >= 2:
            index.setdefault((piece[0], piece[1]), []).append(piece)
    with _lock:
        _index[user_id] = (version, index)
    return index


def forget_cache() -> None:
    """Drop the in-memory indexes (tests; another process's writes are read after the window's next write)."""
    with _lock:
        _index.clear()
        _versions.clear()


def find(user_id: Optional[str], text: str) -> Optional[str]:
    """The first piece of a connected app's words that ``text`` holds verbatim (words compared case-folded,
    punctuation and spacing ignored), or None."""
    if not user_id or not text:
        return None
    index = _load(str(user_id))
    if not index:
        return None
    found = words(text)
    for i in range(len(found) - 1):
        candidates = index.get((found[i], found[i + 1]))
        if not candidates:
            continue
        for piece in candidates:
            if tuple(found[i:i + len(piece)]) == piece:
                return " ".join(piece)
    return None


def find_in_words(found: List[str], piece: str) -> bool:
    """``found`` (a text's :func:`words`) holds ``piece`` (as :func:`find` returns it)."""
    target = tuple(piece.split(" "))
    n = len(target)
    return any(tuple(found[i:i + n]) == target for i in range(len(found) - n + 1))
