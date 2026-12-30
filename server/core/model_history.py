"""The history: what every model call was asked and what it answered, kept to look back at, learn from and
measure against. **Off by default** (``HISTORY_DAYS`` = 0): it holds the full text of prompts and answers.

``core/usage.py`` says that a call happened and what it cost; this says what was in it. It is what an
investigation ("why did Dana say that on Tuesday?"), a comparison of models or a smaller model trained on the
answers of a bigger one needs. Two things are kept:

* **calls** (:func:`add_call`): every LiteLLM call (from the usage callback, so no call site does anything) and
  every TypeSafe request: messages, tools, settings, the answer, and usage's purpose / ref / session / model /
  tokens / cost / time, with Dana's version;
* **items** (:func:`add_items`): the last state of something that is about to be deleted for its age (a
  notification with its triage and what the user did with it).

Storage, apart from the database so neither slows or bloats the other:

* one SQLite file a month, ``history/YYYY-MM.sqlite3`` in the data directory. A past month never changes (except
  to forget something), so it can be copied or moved to a NAS with a plain ``cp``; dropping an old one frees its space.
* a prompt is stored in parts (each message, the tools), each part once a month under its hash and compressed: a
  chat sends the same tools and the same earlier messages at every step.
* images and audio are not kept, only their size and hash.
* limits: ``HISTORY_DAYS`` (whole months older than that are deleted) and ``HISTORY_MAX_MB`` (the oldest months go first).

The hot path only appends references to a buffer; :func:`flush_sync`, on usage's worker thread, does the rest. A
failure here is logged and never reaches the call. Command line: ``bin/dana history``. Docs: ``docs/history.md``.
"""
from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import zlib
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple

from core import clock, paths

logger = logging.getLogger(__name__)

DAYS = int(os.getenv("HISTORY_DAYS", "0") or 0)          # 0: off
MAX_MB = int(os.getenv("HISTORY_MAX_MB", "5000") or 0)   # 0: no limit
BUFFER_MAX = 500  # (a queued call holds its images until it is written, every few seconds)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS parts (hash BLOB PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, user_id TEXT NOT NULL, kind TEXT NOT NULL, purpose TEXT NOT NULL,
    source TEXT NOT NULL, ref TEXT NOT NULL, session TEXT NOT NULL, model TEXT NOT NULL, dana TEXT NOT NULL,
    ok INTEGER NOT NULL, error TEXT NOT NULL, ms INTEGER NOT NULL, input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL, cost REAL, request BLOB NOT NULL, answer BLOB);
CREATE INDEX IF NOT EXISTS calls_purpose ON calls (purpose, ts);
CREATE INDEX IF NOT EXISTS calls_ref ON calls (ref);
CREATE TABLE IF NOT EXISTS items (
    user_id TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL, ts REAL NOT NULL, data BLOB NOT NULL,
    PRIMARY KEY (user_id, kind, id));
"""
_META = ("ts", "user_id", "kind", "purpose", "source", "ref", "session", "model", "ok", "error", "ms",
         "input_tokens", "output_tokens", "cost")
_MONTH = re.compile(r"\d{4}-\d{2}\.sqlite3")
_BASE64 = re.compile(r"(data:[\w/+.;=-]*;base64,)?[A-Za-z0-9+/=_-]+")

_buffer: Deque[Dict[str, Any]] = deque()
_write_lock = threading.Lock()
_dropped = 0


def enabled() -> bool:
    return DAYS > 0


def folder() -> Path:
    return paths.DATA_DIR / "history"


def files() -> List[Path]:
    """The months kept, oldest first."""
    return sorted(p for p in folder().glob("*.sqlite3") if _MONTH.fullmatch(p.name))


def _version() -> str:
    try:
        return (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
    except OSError:
        return ""


_DANA = _version()


# --- Capture (the hot path) -------------------------------------------------------

def add_call(record: Mapping[str, Any], request: Mapping[str, Any], answer: Any) -> None:
    """Queue one call: usage's ``record`` of it, the ``request`` by part (a list is stored item by item) and the
    ``answer``. Never raises, never blocks; does nothing while the history is off."""
    global _dropped
    if not enabled():
        return
    try:
        if len(_buffer) >= BUFFER_MAX:
            _dropped += 1
            return
        # The lists are copied: the caller goes on to append to its own.
        _buffer.append({**{k: record.get(k) for k in _META},
                        "request": {k: list(v) if isinstance(v, (list, tuple)) else v
                                    for k, v in request.items() if v is not None}, "answer": answer})
    except Exception:
        logger.warning("Could not queue a call for the history", exc_info=True)


# --- Writing ------------------------------------------------------------------------

def _light(value: Any) -> Any:
    """``value`` as plain JSON, without the bytes of images and audio (their size and hash instead) and without
    the prompt cache's marks (they move from message to message and would make each a new part)."""
    if hasattr(value, "model_dump"):
        value = value.model_dump(exclude_none=True)
    if isinstance(value, Mapping):
        return {str(k): _light(v) for k, v in value.items() if k != "cache_control"}
    if isinstance(value, (list, tuple)):
        return [_light(v) for v in value]
    if isinstance(value, (bytes, bytearray)):
        return {"left_out_bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
    if isinstance(value, str) and len(value) > 2000 and _BASE64.fullmatch(value):
        return {"left_out_bytes": len(value), "sha256": hashlib.sha256(value.encode()).hexdigest()}
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


def _dumps(value: Any) -> bytes:
    # surrogatepass: a lone surrogate in somebody's text must not lose the call
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass")


def _loads(data: bytes) -> Any:
    return json.loads(zlib.decompress(data).decode("utf-8", "surrogatepass"))


def _part(conn: sqlite3.Connection, value: Any) -> str:
    raw = _dumps(_light(value))
    digest = hashlib.sha256(raw).digest()[:16]
    if conn.execute("SELECT 1 FROM parts WHERE hash = ?", (digest,)).fetchone() is None:
        conn.execute("INSERT INTO parts (hash, data) VALUES (?, ?)", (digest, zlib.compress(raw, 6)))
    return digest.hex()


@contextlib.contextmanager
def _open(path: Path, write: bool = False) -> Iterator[sqlite3.Connection]:
    if write:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not path.exists():
            path.touch(mode=0o600)
    conn = sqlite3.connect(path if write else f"file:{path}?mode=ro", uri=not write, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        if write:
            conn.executescript(_SCHEMA)
        with conn:
            yield conn
    finally:
        conn.close()


def _month(ts: float) -> Path:
    return folder() / f"{clock.from_timestamp(ts):%Y-%m}.sqlite3"


def flush_sync() -> int:
    """Write what is queued. Returns how many calls. When a write fails they stay queued, and it raises."""
    global _dropped
    if _dropped:
        logger.warning(f"History: {_dropped} calls were not kept (the write queue was full)")
        _dropped = 0
    done = 0
    with _write_lock:
        while _buffer:
            batch = [_buffer[i] for i in range(min(len(_buffer), 200))]
            month = _month(batch[0]["ts"])
            batch = [c for c in batch if _month(c["ts"]) == month]
            with _open(month, write=True) as conn:
                for call in batch:
                    _insert_call(conn, call)
            for call in batch:
                _buffer.remove(call)
            done += len(batch)
    return done


def _insert_call(conn: sqlite3.Connection, call: Mapping[str, Any]) -> None:
    conn.execute("SAVEPOINT one")
    try:
        request = {k: [_part(conn, x) for x in v] if isinstance(v, list) and k == "messages" else _part(conn, v)
                   for k, v in call["request"].items()}
        answer = None if call["answer"] is None else zlib.compress(_dumps(_light(call["answer"])), 6)
        values = [call[k] if k == "cost" else (call[k] or (0 if k in ("ts", "ok", "ms", "input_tokens", "output_tokens")
                                                          else "")) for k in _META]
        conn.execute(f"INSERT INTO calls ({', '.join(_META)}, dana, request, answer) "
                     f"VALUES ({', '.join('?' * len(_META))}, ?, ?, ?)",
                     (*values, _DANA, zlib.compress(_dumps(request), 6), answer))
    except sqlite3.Error:
        raise
    except Exception:  # one odd call never holds up the others
        conn.execute("ROLLBACK TO one")
        logger.warning(f"A {call.get('purpose')} call could not be written to the history", exc_info=True)
    conn.execute("RELEASE one")


def add_items(user_id: str, kind: str, rows: Iterable[Mapping[str, Any]]) -> int:
    """Keep the last state of ``rows`` (each with an ``id``) before they are deleted for their age. Returns how
    many (0 while the history is off). Raises when they could not be written, so the caller can keep them."""
    rows = list(rows)
    if not enabled() or not rows:
        return 0
    now = time.time()
    with _write_lock, _open(_month(now), write=True) as conn:
        conn.executemany("INSERT OR REPLACE INTO items (user_id, kind, id, ts, data) VALUES (?, ?, ?, ?, ?)",
                         [(user_id, kind, str(r["id"]), now, zlib.compress(_dumps(_light(dict(r))), 6)) for r in rows])
    return len(rows)


# --- Limits and forgetting -------------------------------------------------------------

def tidy_sync() -> List[str]:
    """Delete the months older than ``HISTORY_DAYS`` and, over ``HISTORY_MAX_MB``, the oldest ones (never the
    current month). Returns their names. Nothing is deleted while the history is off."""
    if not enabled():
        return []
    current = _month(time.time())
    oldest = f"{clock.now().date() - datetime.timedelta(days=DAYS):%Y-%m}.sqlite3"
    gone = []
    with _write_lock:
        kept = [f for f in files() if f != current]
        size = sum(f.stat().st_size for f in files())
        for f in kept:
            if f.name < oldest or (MAX_MB and size > MAX_MB * 1_000_000):
                size -= f.stat().st_size
                f.unlink()
                gone.append(f.name)
    if gone:
        logger.info(f"History: deleted {', '.join(gone)} (HISTORY_DAYS={DAYS}, HISTORY_MAX_MB={MAX_MB})")
    return gone


def forget(user_id: str, *, refs: Optional[Iterable[str]] = None, session: Optional[str] = None,
           items: Optional[Tuple[str, Iterable[str]]] = None) -> int:
    """Delete from every month what is kept of ``user_id``: everything, or only the calls with one of ``refs``,
    of one ``session``, and the ``items`` ``(kind, ids)``. Works while the history is off too. Returns how many rows."""
    everything = refs is None and session is None and items is None
    where: List[Tuple[str, str, Tuple[Any, ...]]] = []
    if everything:
        where = [("calls", "", ()), ("items", "", ())]
    where += [("calls", " AND ref = ?", (r,)) for r in refs or ()]
    if session is not None:
        where.append(("calls", " AND session = ?", (session,)))
    if items is not None:
        where += [("items", " AND kind = ? AND id = ?", (items[0], str(i))) for i in items[1]]
    if not where:
        return 0
    with contextlib.suppress(Exception):
        flush_sync()  # what is queued is forgotten too
    n = 0
    with _write_lock:
        for path in files():
            with _open(path, write=True) as conn:
                here = sum(conn.execute(f"DELETE FROM {table} WHERE user_id = ?{more}", (user_id, *args)).rowcount
                           for table, more, args in where)
                if here:
                    _drop_unused_parts(conn)
            if here:
                with contextlib.closing(sqlite3.connect(path, timeout=30)) as conn:
                    conn.execute("VACUUM")  # deleted text stays in the file's free pages otherwise
            n += here
    return n


def forget_later(user_id: str, **what: Any) -> Optional[threading.Thread]:
    """:func:`forget` on a thread of its own (rewriting a big month takes seconds): for something the user deleted
    just now. The process waits for it before it exits. Nothing kept: no thread (None)."""
    if not _buffer and not files():
        return None

    def run() -> None:
        try:
            forget(user_id, **what)
        except Exception:
            logger.error(f"History: could not forget what user {user_id} deleted", exc_info=True)

    thread = threading.Thread(target=run, name="history-forget", daemon=False)
    thread.start()
    return thread


def _drop_unused_parts(conn: sqlite3.Connection) -> None:
    used = set()
    for (request,) in conn.execute("SELECT request FROM calls"):
        for value in _loads(request).values():
            used.update(value if isinstance(value, list) else [value])
    conn.executemany("DELETE FROM parts WHERE hash = ?",
                     [(h,) for (h,) in conn.execute("SELECT hash FROM parts").fetchall() if h.hex() not in used])


# --- Reading ------------------------------------------------------------------------------

def calls(*, user_id: Optional[str] = None, purpose: Optional[str] = None, ref: Optional[str] = None,
          session: Optional[str] = None, since: Optional[float] = None,
          until: Optional[float] = None) -> Iterator[Dict[str, Any]]:
    """The calls kept, oldest first, each whole again: usage's fields, ``request`` and ``answer``."""
    tests = [("user_id = ?", user_id), ("purpose = ?", purpose), ("ref = ?", ref), ("session = ?", session),
             ("ts >= ?", since), ("ts < ?", until)]
    used = [(t, v) for t, v in tests if v is not None]
    where = " WHERE " + " AND ".join(t for t, _ in used) if used else ""
    for path in files():
        with _open(path) as conn:
            for row in conn.execute(f"SELECT * FROM calls{where} ORDER BY ts, id", [v for _, v in used]):
                call = {k: row[k] for k in row.keys() if k not in ("id", "request", "answer")}
                call["request"] = {k: [_read_part(conn, h) for h in v] if isinstance(v, list) else _read_part(conn, v)
                                   for k, v in _loads(row["request"]).items()}
                call["answer"] = None if row["answer"] is None else _loads(row["answer"])
                yield call


def _read_part(conn: sqlite3.Connection, digest: str) -> Any:
    row = conn.execute("SELECT data FROM parts WHERE hash = ?", (bytes.fromhex(digest),)).fetchone()
    return None if row is None else _loads(row["data"])


def items(kind: str, *, user_id: Optional[str] = None) -> Iterator[Dict[str, Any]]:
    """The deleted items of ``kind`` as they last were."""
    for path in files():
        with _open(path) as conn:
            for row in conn.execute("SELECT data FROM items WHERE kind = ? AND (? IS NULL OR user_id = ?) ORDER BY ts, id",
                                    (kind, user_id, user_id)):
                yield _loads(row["data"])


def stats() -> List[Dict[str, Any]]:
    """Per month: the file's size, calls by purpose and items by kind."""
    out = []
    for path in files():
        with _open(path) as conn:
            out.append({"month": path.stem, "bytes": path.stat().st_size,
                        "calls": dict(conn.execute("SELECT purpose, COUNT(*) FROM calls GROUP BY 1 ORDER BY 2 DESC").fetchall()),
                        "items": dict(conn.execute("SELECT kind, COUNT(*) FROM items GROUP BY 1").fetchall())})
    return out
