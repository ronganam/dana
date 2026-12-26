"""The net under "Whose words" (docs/connector.md, "The net"; table ``connector_texts``, core m0022, m0023).

Marking an app's words (core/authorship.py) depends on every writer cooperating: an add-on that stores an
app's text and puts it into a prompt without its frame would let it be read as Dana's own. This net does not
depend on them. It keeps, per user, every :data:`PIECE_WORDS`-word window of the free text that was written
for someone other than the user:

- a connected app's calls that change something (core/connector/record.py: its own calls, and the calls
  Dana's agent makes in work done for it), :func:`remember`; a call that only reads keeps nothing, so an
  app that only reads cannot fill the net;
- what Dana's own agent writes in a turn that read an app's or others' words (``core.addons.registry.execute``,
  :func:`remember_turn`): as that app's, or as others' words (``core.authorship.OTHERS``).

Of a script (``run_code``) only its strings of more than one word are free text (:func:`code_texts`).

:func:`find` tells whether a text holds one; ``core/trust.py`` then reads the turn as one holding that app's
words (the strict tier; others' words: as others' words) and logs where it leaked.

Matching (:func:`words`): NFKC, case folded, format characters (zero-width spaces and joiners, soft hyphens)
dropped, letters and digits only (punctuation, markdown escapes, underscores and spacing ignored). Every
window of :data:`PIECE_WORDS` words of the whole text is kept as a hash (:func:`hashes`), so any verbatim copy
of :data:`PIECE_WORDS` words or more is found; a text of :data:`MIN_WORDS` words is one window of its own.
Short texts (fewer than :data:`MIN_WORDS` words or :data:`MIN_CHARS` characters) are never kept, so ordinary
words never match.

Kept :data:`WINDOW_DAYS` days and at most :data:`MAX_PIECES_PER_APP` windows per app (and per pseudo-app:
others' words, an app no longer known), the oldest dropped first; a window of a text that is still stored in
a marked row (``core.addons.marks.live_texts``) is never dropped, by age or by the cap, so no amount of other
writing pushes it out. Worst case: one write of ``n`` words costs ``n`` hashes and rows; :func:`find` costs one
hash per word of the text it reads (a history is read once, ``core/trust.py`` remembers each message); the
index holds at most :data:`MAX_PIECES_PER_APP` windows per app plus the windows of the app's text still stored.

It cannot catch what a model reworded, translated or summarised, nor a copy shorter than :data:`PIECE_WORDS`
words: it is a net under the marks, not the rule.
"""

from __future__ import annotations

import ast
import datetime
import hashlib
import logging
import re
import threading
import time
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from core.db import connection

logger = logging.getLogger(__name__)

WINDOW_DAYS = 30
MAX_PIECES_PER_APP = 20000
PIECE_WORDS = 6
MIN_WORDS = 5
MIN_CHARS = 24
PRUNE_EVERY_SECONDS = 3600
SHORT = "s"  # the prefix of a whole text of fewer than PIECE_WORDS words

_WORD = re.compile(r"[^\W_]+")
# Keys whose values are not free text (ids, kinds, times, numbers as text).
_NOT_TEXT = re.compile(r"(^|_)(id|ids|kind|type|status|at|time|date|when|level|domain|service|entity_id|"
                       r"action_id|project_id|group|lang|language)$", re.I)

# user id → (version, {hash: app id}, whether a short text is kept).
_index: Dict[str, Tuple[int, Dict[str, str], bool]] = {}
_versions: Dict[str, int] = {}
_pruned: Dict[str, float] = {}
_lock = threading.Lock()


def words(text: Any) -> List[str]:
    """``text``'s words as the net (and ``core.addons.marks.frame_unmarked``) compares them: NFKC, case folded,
    format characters dropped, letters and digits only."""
    raw = unicodedata.normalize("NFKC", str(text or ""))
    raw = "".join(ch for ch in raw if unicodedata.category(ch) != "Cf")
    return _WORD.findall(raw.casefold())


def _hash(found: Iterable[str]) -> str:
    return hashlib.blake2b(" ".join(found).encode("utf-8", "replace"), digest_size=8).hexdigest()


def _long_enough(found: List[str]) -> bool:
    return len(found) >= MIN_WORDS and len(" ".join(found)) >= MIN_CHARS


def hashes(text: Any) -> List[str]:
    """The windows kept of one free text: every :data:`PIECE_WORDS` words of it (one window of its own for a text
    of :data:`MIN_WORDS` to :data:`PIECE_WORDS` words), each long enough; none for a short text."""
    found = words(text)
    if not _long_enough(found):
        return []
    if len(found) < PIECE_WORDS:
        return [SHORT + _hash(found)]  # marked, so :func:`find` looks for short windows only when one is kept
    if len(found) == PIECE_WORDS:
        return [_hash(found)]
    out: List[str] = []
    seen: Set[str] = set()
    for start in range(len(found) - PIECE_WORDS + 1):
        window = found[start:start + PIECE_WORDS]
        if len(" ".join(window)) < MIN_CHARS:
            continue
        h = _hash(window)
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def code_texts(code: str) -> List[str]:
    """The free texts in a script (``run_code``): its strings of more than one word. Not the code around them, nor a
    name such as an entity id: Dana writes the same lines again for another request, and they are nobody else's words.
    A script that does not parse is one text."""
    try:
        found = [n.value for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Constant)]
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return [code]
    strings = [v.decode("utf-8", "replace") if isinstance(v, bytes) else v for v in found if isinstance(v, (str, bytes))]
    return [s for s in strings if len(s.split()) > 1]


def texts(value: Any, key: str = "") -> Iterable[str]:
    """The free texts in ``value`` (a call's arguments): every string, but those under keys that name ids, kinds,
    times and the like; of a script (``code``) its :func:`code_texts`."""
    if isinstance(value, str):
        if key == "code":
            yield from code_texts(value)
        elif not _NOT_TEXT.search(key):
            yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from texts(v, str(k))
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from texts(v, key)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def remember(user_id: str, app_id: str, args: Any) -> int:
    """Keep the windows of the free text in one call's arguments (``args``) written for ``user_id``'s app (or
    pseudo-app) ``app_id``; returns how many. Never raises: the net must not break a call."""
    return remember_texts(user_id, app_id, list(texts(args)))


def remember_turn(user_id: str, args: Any) -> int:
    """In a turn of Dana's own agent that read an app's or others' words (``core.authorship.taint``): keep the free
    text of a write's arguments as that app's (the first it read) or as others' words, leaving out the user's
    own typed words of the turn. Nothing outside such a turn."""
    try:
        from core import authorship
        taint = authorship.taint()
        if not taint:
            return 0
        who = authorship.OTHERS
        if taint == authorship.APP:
            current = authorship._turn.get()
            read = current.apps_read() if current is not None else []
            who = read[0] if read else authorship.UNKNOWN_APP
        return remember_texts(user_id, who, [t for t in texts(args) if not authorship.owners_words(t)])
    except Exception:
        logger.exception("The connector's net could not keep what a turn wrote")
        return 0


def remember_texts(user_id: str, app_id: str, found_texts: Iterable[str]) -> int:
    """Keep the windows of ``found_texts`` as ``app_id``'s for ``user_id``; returns how many. Never raises."""
    try:
        found: List[str] = []
        seen: Set[str] = set()
        for text in found_texts:
            for h in hashes(text):
                if h not in seen:
                    seen.add(h)
                    found.append(h)
        if not found:
            return 0
        now = _now()
        with connection() as conn:
            conn.executemany("INSERT INTO connector_texts (user_id, app_id, at, piece) VALUES (?, ?, ?, ?) "
                             "ON CONFLICT (user_id, piece) DO UPDATE SET at = excluded.at, app_id = excluded.app_id",
                             [(user_id, app_id, now, h) for h in found])
            _prune(conn, user_id, app_id)
        with _lock:
            _versions[user_id] = _versions.get(user_id, 0) + 1
        return len(found)
    except Exception:
        logger.exception("The connector's net could not keep an app's words")
        return 0


def _live(app_id: str) -> Set[str]:
    """The windows of ``app_id``'s text still stored in a marked row (never dropped)."""
    from core.addons import marks
    out: Set[str] = set()
    for text in marks.live_texts(app_id):
        out.update(hashes(text))
    return out


def _prune(conn: Any, user_id: str, app_id: str) -> None:
    """Drop ``app_id``'s windows past the cap (the oldest first) and, at most hourly per user, every app's windows
    older than the window; never a window of text still stored in a marked row."""
    over = conn.execute("SELECT COUNT(*) FROM connector_texts WHERE user_id = ? AND app_id = ?",
                        (user_id, app_id)).fetchone()[0] - MAX_PIECES_PER_APP
    if over > 0:
        live = _live(app_id)
        drop: List[str] = []
        for row in conn.execute("SELECT piece FROM connector_texts WHERE user_id = ? AND app_id = ? ORDER BY at, piece",
                                (user_id, app_id)):
            if len(drop) >= over:
                break
            if row[0] not in live:
                drop.append(row[0])
        conn.executemany("DELETE FROM connector_texts WHERE user_id = ? AND piece = ?", [(user_id, p) for p in drop])
    if time.monotonic() - _pruned.get(user_id, -PRUNE_EVERY_SECONDS) < PRUNE_EVERY_SECONDS:
        return
    _pruned[user_id] = time.monotonic()
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=WINDOW_DAYS)).isoformat(
        timespec="seconds")
    old: Dict[str, List[str]] = {}
    for row in conn.execute("SELECT app_id, piece FROM connector_texts WHERE user_id = ? AND at < ?", (user_id, cutoff)):
        old.setdefault(str(row[0]), []).append(str(row[1]))
    for app, pieces in old.items():
        live = _live(app)
        conn.executemany("DELETE FROM connector_texts WHERE user_id = ? AND piece = ?",
                         [(user_id, p) for p in pieces if p not in live])


def _load(user_id: str) -> Tuple[Dict[str, str], bool]:
    with _lock:
        version = _versions.setdefault(user_id, 0)
        cached = _index.get(user_id)
        if cached is not None and cached[0] == version:
            return cached[1], cached[2]
    try:
        with connection() as conn:
            rows = conn.execute("SELECT piece, app_id FROM connector_texts WHERE user_id = ?", (user_id,)).fetchall()
    except Exception:
        logger.exception("The connector's net could not read the apps' words")
        rows = []
    index = {str(r[0]): str(r[1]) for r in rows}
    short = any(k.startswith(SHORT) for k in index)
    with _lock:
        _index[user_id] = (version, index, short)
    return index, short


def forget_cache() -> None:
    """Drop the in-memory indexes (tests; another process's writes are read after the window's next write)."""
    with _lock:
        _index.clear()
        _versions.clear()
        _pruned.clear()


def find_who(user_id: Optional[str], text: str) -> Optional[Tuple[str, str]]:
    """``(the words, the app id)`` of the first kept window of an app's words ``text`` holds (compared as
    :func:`words`), else of the first kept as others' words, or None."""
    if not user_id or not text:
        return None
    index, short = _load(str(user_id))
    if not index:
        return None
    from core import authorship
    found = words(text)
    others: Optional[Tuple[str, str]] = None
    for size in (PIECE_WORDS, MIN_WORDS) if short else (PIECE_WORDS,):
        prefix = "" if size == PIECE_WORDS else SHORT
        for i in range(len(found) - size + 1):
            window = found[i:i + size]
            app = index.get(prefix + _hash(window))
            if app is None:
                continue
            if app != authorship.OTHERS:
                return " ".join(window), app
            others = others or (" ".join(window), app)
    return others


def find(user_id: Optional[str], text: str) -> Optional[str]:
    """The first window of a connected app's (or others') words that ``text`` holds verbatim, or None."""
    hit = find_who(user_id, text)
    return hit[0] if hit else None


def find_in_words(found: List[str], piece: str) -> bool:
    """``found`` (a text's :func:`words`) holds ``piece`` (as :func:`find` returns it)."""
    target = tuple(piece.split(" "))
    n = len(target)
    return any(tuple(found[i:i + n]) == target for i in range(len(found) - n + 1))
