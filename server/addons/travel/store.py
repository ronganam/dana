"""The tables of Leave on time (docs/travel.md, "What is kept"), always for one user, and the user's settings."""
from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any, Dict, Optional

from core import clock
from core.addons import store as connections
from core.db import connection
from core.users import User

ADDON = "travel"
CAR, TRANSIT, WALKING = "car", "transit", "walking"
MODES = (CAR, TRANSIT, WALKING)
BUFFER, BUFFER_MAX = 5, 30
# Questions to Google for one user in a day, and how long what an address is stays known.
CALLS_A_DAY = 30
PLACES_KEPT = datetime.timedelta(days=90)
KEEP = datetime.timedelta(days=2)

Moment = datetime.datetime


def utc(at: Moment) -> str:
    return at.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def when(value: Optional[str]) -> Optional[Moment]:
    return datetime.datetime.fromisoformat(value) if value else None


# --- Settings ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Choices:
    """How ``mode`` the user travels and how many minutes they want to spare (``buffer``)."""
    mode: str = CAR
    buffer: int = BUFFER


def minutes_of(value: Any) -> Optional[int]:
    """``value`` as minutes to spare (None when it is not a whole number, 0 to :data:`BUFFER_MAX`)."""
    try:
        n = float(str(value).strip())
    except ValueError:
        return None
    return int(n) if n.is_integer() and 0 <= n <= BUFFER_MAX else None


def choices(user: User) -> Choices:
    settings = connections.require(user, ADDON).settings
    buffer = minutes_of(settings.get("buffer"))
    mode = settings.get("mode")
    return Choices(mode if mode in MODES else CAR, BUFFER if buffer is None else buffer)


# --- What is known of an event ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Known:
    """One event's row. ``place``: where it is, as the calendar has it; ``trip``: what ``minutes`` was asked for (from,
    to, how); ``source``: ``drives`` or ``google``; ``why``: what stopped the last look; ``next_at``: when Dana looks
    again (None: no more); ``said``: how many times it was told; ``said_leave_at``: the leaving time last told."""
    event: str
    start_at: Moment
    place: str
    trip: str = ""
    minutes: Optional[int] = None
    source: str = ""
    why: str = ""
    looked_at: Optional[Moment] = None
    next_at: Optional[Moment] = None
    said: int = 0
    said_leave_at: Optional[Moment] = None


def known(user: User) -> Dict[str, Known]:
    """Every event's row, by its key."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM travel_events WHERE user_id = ?", (user.id,)).fetchall()
    return {r["event"]: Known(
        r["event"], datetime.datetime.fromisoformat(r["start_at"]), r["place"], r["trip"], r["minutes"], r["source"], r["why"],
        when(r["looked_at"]), when(r["next_at"]), r["said"], when(r["said_leave_at"])) for r in rows}


def save(user: User, k: Known) -> None:
    with connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO travel_events (user_id, event, start_at, place, trip, minutes, source, why, looked_at, "
            "next_at, said, said_leave_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user.id, k.event, utc(k.start_at), k.place, k.trip, k.minutes, k.source, k.why,
             utc(k.looked_at) if k.looked_at else None, utc(k.next_at) if k.next_at else None, k.said,
             utc(k.said_leave_at) if k.said_leave_at else None))
        conn.commit()


# --- What an address is ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Found:
    """What Google knows an address as: ``place_id`` ("" when it is not sure which place is meant) and the user's own
    place it lies in (``zone_id``, "" for none)."""
    place_id: str = ""
    zone_id: str = ""


def places(user: User, now: Moment) -> Dict[str, Found]:
    """The addresses looked up in the last :data:`PLACES_KEPT`, by hash."""
    with connection() as conn:
        rows = conn.execute("SELECT address, place_id, zone_id FROM travel_places WHERE user_id = ? AND looked_at > ?",
                            (user.id, utc(now - PLACES_KEPT))).fetchall()
    return {r["address"]: Found(r["place_id"], r["zone_id"]) for r in rows}


def remember_place(user: User, address: str, found: Found, now: Moment) -> None:
    with connection() as conn:
        conn.execute("INSERT OR REPLACE INTO travel_places (user_id, address, place_id, zone_id, looked_at) "
                     "VALUES (?, ?, ?, ?, ?)", (user.id, address, found.place_id, found.zone_id, utc(now)))
        conn.commit()


def forget_places(user: User, *addresses: str) -> None:
    """Forget these addresses (none named: all), so they are looked up again."""
    with connection() as conn:
        if addresses:
            conn.execute(f"DELETE FROM travel_places WHERE user_id = ? AND address IN ({','.join('?' * len(addresses))})",
                         (user.id, *addresses))
        else:
            conn.execute("DELETE FROM travel_places WHERE user_id = ?", (user.id,))
        conn.commit()


# --- Counting, and what Google last answered -----------------------------------------------------------------

def take_call(user: User, now: Moment) -> bool:
    """Count one question to Google; False when the day's :data:`CALLS_A_DAY` are used up."""
    day = now.astimezone(clock.get_timezone()).date().isoformat()
    with connection() as conn:
        cur = conn.execute("INSERT INTO travel_calls (user_id, day, count) VALUES (?, ?, 1) ON CONFLICT(user_id, day) "
                           "DO UPDATE SET count = count + 1 WHERE count < ?", (user.id, day, CALLS_A_DAY))
        conn.commit()
    return cur.rowcount == 1


def mark_key(user_id: str) -> str:
    return f"travel:{user_id}"


def mark(user: User, detail: str, now: Moment) -> None:
    """Keep that Google answered (``detail`` ""), or why it did not, for the self-check."""
    at, ok = utc(now), not detail
    with connection() as conn:
        conn.execute(
            "INSERT INTO system_marks (key, last_at, ok, last_ok_at, last_fail_at, detail) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET last_at = excluded.last_at, ok = excluded.ok, detail = excluded.detail, "
            "last_ok_at = COALESCE(excluded.last_ok_at, system_marks.last_ok_at), "
            "last_fail_at = COALESCE(excluded.last_fail_at, system_marks.last_fail_at)",
            (mark_key(user.id), at, int(ok), at if ok else None, None if ok else at, detail))
        conn.commit()


def last_mark(user: User) -> Dict[str, Any]:
    with connection() as conn:
        return dict(conn.execute("SELECT * FROM system_marks WHERE key = ?", (mark_key(user.id),)).fetchone() or {})


def turned_off(user: User) -> None:
    """The add-on is off: what was looked up of the user's events and addresses goes."""
    if not connections.is_connected(user, ADDON):
        with connection() as conn:
            conn.execute("DELETE FROM travel_events WHERE user_id = ?", (user.id,))
            conn.execute("DELETE FROM travel_places WHERE user_id = ?", (user.id,))
            conn.commit()


def prune(user: User, now: Moment) -> None:
    """Forget events long past, addresses looked up too long ago and old counts."""
    with connection() as conn:
        conn.execute("DELETE FROM travel_events WHERE user_id = ? AND start_at < ?", (user.id, utc(now - KEEP)))
        conn.execute("DELETE FROM travel_places WHERE user_id = ? AND looked_at <= ?", (user.id, utc(now - PLACES_KEPT)))
        conn.execute("DELETE FROM travel_calls WHERE user_id = ? AND day < ?",
                     (user.id, (now - KEEP).astimezone(clock.get_timezone()).date().isoformat()))
        conn.commit()
