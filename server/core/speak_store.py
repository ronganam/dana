"""The rows of what Dana says unasked (core/speak.py decides; docs/speak.md): ``says``, ``say_kinds`` and
``say_settings`` (core migration ``m0024_speak``) and ``say_numbers`` (``m0026_say_numbers``), every query scoped to its user.

Times are UTC with microseconds, so they compare as text and the messages of a day are counted by their
``said_at`` (everything told together shares one). Functions that take ``conn`` run inside the caller's
transaction (:func:`write`: what is read in it cannot change before it commits).
"""

import contextlib
import datetime
import json
import sqlite3
import uuid
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from core.db import connection
from core.users import User

SAID, HELD, QUIET, DROPPED = "said", "held", "quiet", "dropped"
STATES = (SAID, HELD, QUIET, DROPPED)
KEEP_DAYS = 60
# Where the day's numbers start, and the highest a user may choose for any of them. MESSAGES: how many a day; URGENT: how
# many more may go out because they cannot wait, once those are used up. A kind counted by itself has its own by its name.
PER_DAY, URGENT_PER_DAY, PER_DAY_MAX = 3, 3, 50
MESSAGES, URGENT = "messages", "urgent"
# Where the ready message of something that waits is kept, beside the kind's own data.
MESSAGE = "_message"
# The moments that are not a message of their own: told inside a briefing.
BRIEFING = "briefing"
DEADLINE = "deadline"

Row = Dict[str, Any]


def utc(at: Optional[datetime.datetime]) -> Optional[str]:
    return at.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds") if at is not None else None


def when(value: Any) -> Optional[datetime.datetime]:
    """A stored time → aware UTC (None when empty)."""
    return datetime.datetime.fromisoformat(value) if value else None


@contextlib.contextmanager
def write() -> Iterator[sqlite3.Connection]:
    """One write transaction taken at once: committed at the end, rolled back on any error."""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def _row(r: sqlite3.Row) -> Row:
    out = dict(r)
    data = json.loads(out["data"] or "{}")
    out["message"] = data.pop(MESSAGE, None)
    out["data"] = data
    return out


# --- The user's choices ------------------------------------------------------------------

def per_day(conn: sqlite3.Connection, user: User) -> int:
    r = conn.execute("SELECT per_day FROM say_settings WHERE user_id = ?", (user.id,)).fetchone()
    return int(r["per_day"]) if r else PER_DAY


def set_per_day(conn: sqlite3.Connection, user: User, n: Optional[int]) -> None:
    """How many messages a day ``user`` wants (None: Dana's default again)."""
    if n is None:
        conn.execute("DELETE FROM say_settings WHERE user_id = ?", (user.id,))
        return
    conn.execute("INSERT INTO say_settings (user_id, per_day) VALUES (?, ?) "
                 "ON CONFLICT(user_id) DO UPDATE SET per_day = excluded.per_day", (user.id, n))


def number(conn: sqlite3.Connection, user: User, name: str) -> Optional[int]:
    """The daily number ``user`` chose for ``name`` (:data:`URGENT` or a kind counted by itself), None when they chose none."""
    r = conn.execute("SELECT per_day FROM say_numbers WHERE user_id = ? AND name = ?", (user.id, name)).fetchone()
    return int(r["per_day"]) if r else None


def set_number(conn: sqlite3.Connection, user: User, name: str, n: int) -> None:
    conn.execute("INSERT INTO say_numbers (user_id, name, per_day) VALUES (?, ?, ?) "
                 "ON CONFLICT(user_id, name) DO UPDATE SET per_day = excluded.per_day", (user.id, name, n))


def chosen(conn: sqlite3.Connection, user: User) -> Dict[str, Row]:
    """The kinds whose level was changed for ``user``: kind → ``{level, why, updated_at}``."""
    return {r["kind"]: dict(r) for r in conn.execute(
        "SELECT kind, level, why, updated_at FROM say_kinds WHERE user_id = ?", (user.id,)).fetchall()}


def set_level(conn: sqlite3.Connection, user: User, kind: str, level: str, why: str, at: datetime.datetime) -> None:
    conn.execute("INSERT INTO say_kinds (user_id, kind, level, why, updated_at) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(user_id, kind) DO UPDATE SET level = excluded.level, why = excluded.why, "
                 "updated_at = excluded.updated_at", (user.id, kind, level, why, utc(at)))


def restore_level(conn: sqlite3.Connection, user: User, kind: str, before: Optional[Row], since: Optional[str]) -> None:
    """Put a kind's level back as it was ``before``, unless it changed again after ``since``."""
    now = chosen(conn, user).get(kind)
    if (now or {}).get("updated_at") != since:
        return
    conn.execute("DELETE FROM say_kinds WHERE user_id = ? AND kind = ?", (user.id, kind))
    if before:
        conn.execute("INSERT INTO say_kinds (user_id, kind, level, why, updated_at) VALUES (?, ?, ?, ?, ?)",
                     (user.id, kind, before["level"], before["why"], before["updated_at"]))


# --- What was said ------------------------------------------------------------------------

def get(conn: sqlite3.Connection, user: User, say_id: str) -> Optional[Row]:
    r = conn.execute("SELECT * FROM says WHERE user_id = ? AND id = ?", (user.id, say_id)).fetchone()
    return _row(r) if r else None


def known(conn: sqlite3.Connection, user: User, kind: str, key: str) -> Tuple[bool, Optional[str]]:
    """Whether this was already said, waits or was shown; and the id of its row when it was only dropped."""
    rows = conn.execute("SELECT id, state FROM says WHERE user_id = ? AND kind = ? AND key = ?",
                        (user.id, kind, key)).fetchall()
    told = any(r["state"] != DROPPED for r in rows)
    return told, None if told or not rows else rows[0]["id"]


def said_about(conn: sqlite3.Connection, user: User, kind: str, start: str) -> bool:
    """Whether a thing of ``kind`` whose key starts with ``start`` was said."""
    return conn.execute("SELECT 1 FROM says WHERE user_id = ? AND kind = ? AND substr(key, 1, ?) = ? AND state = ?",
                        (user.id, kind, len(start), start, SAID)).fetchone() is not None


def counts(conn: sqlite3.Connection, user: User, since: datetime.datetime, *, apart: Sequence[str] = (),
           kind: str = "") -> Tuple[int, int]:
    """How many messages ``user`` got since ``since`` (what was told together is one; the briefing's do not
    count), and how many of them could not wait. ``apart``: kinds left out, counted by themselves; ``kind``: only its."""
    of = " AND kind = ?" if kind else f" AND kind NOT IN ({','.join('?' * len(apart))})"
    r = conn.execute("SELECT COUNT(DISTINCT said_at) AS n, COUNT(DISTINCT CASE WHEN moment = ? THEN said_at END) AS hard "
                     "FROM says WHERE user_id = ? AND state = ? AND moment != ? AND said_at >= ?" + of,
                     (DEADLINE, user.id, SAID, BRIEFING, utc(since), *([kind] if kind else apart))).fetchone()
    return int(r["n"]), int(r["hard"])


def stamp(conn: sqlite3.Connection, user: User, now: datetime.datetime) -> datetime.datetime:
    """``now``, or the first microsecond after it that no other message of ``user`` has: messages are counted by it."""
    while conn.execute("SELECT 1 FROM says WHERE user_id = ? AND said_at = ? LIMIT 1", (user.id, utc(now))).fetchone():
        now += datetime.timedelta(microseconds=1)
    return now


def add(conn: sqlite3.Connection, user: User, *, kind: str, key: str, title: str, text: str, why: str, link: str,
        data: Dict[str, Any], message: Optional[Dict[str, Any]], state: str, reason: str, moment: str,
        by: Optional[datetime.datetime], until: Optional[datetime.datetime], now: datetime.datetime,
        replace: Optional[str] = None) -> str:
    """Store one thing (``replace``: over the row where it was dropped before) and forget those older than
    :data:`KEEP_DAYS`. Returns its id."""
    if replace:
        conn.execute("DELETE FROM says WHERE user_id = ? AND id = ?", (user.id, replace))
    conn.execute("DELETE FROM says WHERE user_id = ? AND created_at < ?",
                 (user.id, utc(now - datetime.timedelta(days=KEEP_DAYS))))
    say_id = uuid.uuid4().hex[:16]
    stored = {**data, MESSAGE: message} if message else data
    conn.execute("INSERT INTO says (id, user_id, kind, key, title, text, why, link, data, state, reason, moment, by_at, "
                 "until_at, created_at, said_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (say_id, user.id, kind, key, title, text, why, link, json.dumps(stored, ensure_ascii=False), state,
                  reason, moment, utc(by), utc(until), utc(now), utc(now) if state in (SAID, QUIET) else None))
    return say_id


def held(conn: sqlite3.Connection, user: User) -> List[Row]:
    """What waits for ``user``, oldest first."""
    return [_row(r) for r in conn.execute("SELECT * FROM says WHERE user_id = ? AND state = ? ORDER BY created_at, rowid",
                                          (user.id, HELD)).fetchall()]


def drop_waiting(user: User, kinds: Sequence[str]) -> int:
    """Delete what waits for ``user`` of these kinds: their add-on was turned off. How many went."""
    with write() as conn:
        return conn.execute(f"DELETE FROM says WHERE user_id = ? AND state = ? AND kind IN ({','.join('?' * len(kinds))})",
                            (user.id, HELD, *kinds)).rowcount


def move(conn: sqlite3.Connection, user: User, ids: Sequence[str], state: str, reason: str, moment: str,
         now: datetime.datetime, *, only: str = HELD) -> int:
    """Give rows still in state ``only`` a new one; said and quiet ones get ``said_at``. Returns how many changed."""
    n = 0
    for say_id in ids:
        n += conn.execute("UPDATE says SET state = ?, reason = ?, moment = ?, said_at = COALESCE(?, said_at) "
                          "WHERE user_id = ? AND id = ? AND state = ?",
                          (state, reason, moment, utc(now) if state in (SAID, QUIET) else None, user.id, say_id,
                           only)).rowcount
    return n


def seen(conn: sqlite3.Connection, user: User, ids: Sequence[str], now: datetime.datetime) -> None:
    conn.executemany("UPDATE says SET seen_at = COALESCE(seen_at, ?) WHERE user_id = ? AND id = ?",
                     [(utc(now), user.id, i) for i in ids])


def listed(user: User, *, states: Sequence[str] = STATES, since: Optional[datetime.datetime] = None,
           unseen: bool = False, limit: int = 200) -> List[Row]:
    """``user``'s things in ``states``, newest first (by when they were said, else made); ``since``: those said or
    made later; ``unseen``: those not seen yet."""
    marks = ",".join("?" * len(states))
    sql = (f"SELECT * FROM says WHERE user_id = ? AND state IN ({marks}) AND COALESCE(said_at, created_at) >= ?"
           + (" AND seen_at IS NULL" if unseen else "")
           + " ORDER BY COALESCE(said_at, created_at) DESC, created_at DESC, rowid DESC LIMIT ?")
    with connection() as conn:
        return [_row(r) for r in conn.execute(sql, (user.id, *states, utc(since) or "", limit)).fetchall()]


def answers(conn: sqlite3.Connection, user: User, kind: str, since: Optional[str], limit: int) -> List[str]:
    """The last ``limit`` opinions (useful, knew, less) on ``kind`` given after ``since``, newest first."""
    return [r["answer"] for r in conn.execute(
        "SELECT answer FROM says WHERE user_id = ? AND kind = ? AND answer IN ('useful', 'knew', 'less') "
        "AND answered_at > ? ORDER BY answered_at DESC, rowid DESC LIMIT ?", (user.id, kind, since or "", limit)).fetchall()]


def set_answer(conn: sqlite3.Connection, user: User, say_id: str, answer: Optional[str], at: Optional[str],
               seen_at: Optional[str]) -> None:
    conn.execute("UPDATE says SET answer = ?, answered_at = ?, seen_at = ? WHERE user_id = ? AND id = ?",
                 (answer, at, seen_at, user.id, say_id))


def asked_again(conn: sqlite3.Connection, user: User, kind: str, key: str) -> bool:
    """Whether the user already asked to hear this one later."""
    return conn.execute("SELECT 1 FROM says WHERE user_id = ? AND kind = ? AND key = ? AND answer = 'later'",
                        (user.id, kind, key)).fetchone() is not None


def restore(conn: sqlite3.Connection, user: User, before: Row) -> None:
    """Put a row's state and answer back as they were."""
    conn.execute("UPDATE says SET state = ?, reason = ?, moment = ?, said_at = ?, seen_at = ?, answer = ?, "
                 "answered_at = ? WHERE user_id = ? AND id = ?",
                 (*(before[k] for k in ("state", "reason", "moment", "said_at", "seen_at", "answer", "answered_at")),
                  user.id, before["id"]))


def forget(conn: sqlite3.Connection, user: User, say_id: str, state: str) -> None:
    """Delete one row while it is still in ``state``."""
    conn.execute("DELETE FROM says WHERE user_id = ? AND id = ? AND state = ?", (user.id, say_id, state))


# --- The day's moments --------------------------------------------------------------------

def claim(user: User, name: str, stamp: str) -> bool:
    """Take a moment (``name``: home, drive, midday, evening) once: False when ``stamp`` (when it happened, or its
    day) was taken before, also before a restart."""
    key = f"speak:{user.id}:{name}"
    with write() as conn:
        r = conn.execute("SELECT detail FROM system_marks WHERE key = ?", (key,)).fetchone()
        if r is not None and (r["detail"] or "") >= stamp:
            return False
        conn.execute("INSERT INTO system_marks (key, last_at, ok, detail) VALUES (?, ?, 1, ?) "
                     "ON CONFLICT(key) DO UPDATE SET last_at = excluded.last_at, detail = excluded.detail",
                     (key, utc(datetime.datetime.now(datetime.timezone.utc)), stamp))
        return True
