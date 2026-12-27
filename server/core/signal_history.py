"""Signal history: each user's place, car and sleep transitions (docs/signals.md, "History").

Every counted transition (``core.signals.deliver``) is kept in
``signal_history`` (core migration ``m0016_signal_history``) for
:data:`HISTORY_DAYS` (``SIGNAL_HISTORY_DAYS``, 90): the signal, the transition,
the zone's name and the time, never coordinates. It gives
``core.signal.location`` / ``core.signal.car`` their history (watch dry runs:
:func:`location_history`, :func:`car_history`), the facts an event carries
about its moment (:func:`place_facts`: how long the user stayed, was away or
drove, their usual time for it) and the stays the ``where_was_i`` tool reads
(:func:`visits`). Imports nothing that emits events (``core.events`` reads it).
"""

import datetime
import os
import statistics
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core import clock
from core.db import connection
from core.users import User

HISTORY_DAYS = float(os.getenv("SIGNAL_HISTORY_DAYS", "90"))
# The transitions kept per signal (what the history and the where_was_i tool read).
HISTORY_SIGNALS = ("location", "car", "sleep", "train")
# How far back the usual time of a transition is learned, and how many days it needs.
USUAL_DAYS = 28
USUAL_MIN_DAYS = 3
# A stay or a drive longer than this is not one (a missed transition in between).
MAX_STAY_HOURS = 72
MAX_DRIVE_HOURS = 12


def _utc_iso(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Transition:
    """One kept transition: ``at`` aware, in the server's zone."""
    signal: str
    action: str
    zone: str
    at: datetime.datetime
    source: str
    late: bool


def remember(user: User, signal: str, action: str, at: datetime.datetime, *, zone: str = "", source: str = "",
             late: bool = False) -> None:
    """Keep one transition of ``user`` (and forget theirs older than :data:`HISTORY_DAYS`)."""
    if signal not in HISTORY_SIGNALS:
        raise ValueError(f"{signal!r} keeps no history")
    now = datetime.datetime.now(datetime.timezone.utc)
    with connection() as conn:
        conn.execute("INSERT INTO signal_history (user_id, signal, action, zone, at, source, late) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (user.id, signal, action, zone or "", _utc_iso(at), source or "", 1 if late else 0))
        conn.execute("DELETE FROM signal_history WHERE user_id = ? AND at < ?",
                     (user.id, _utc_iso(now - datetime.timedelta(days=HISTORY_DAYS))))
        conn.commit()


def known(user: User) -> bool:
    """Whether any place transition of ``user``'s is kept (asked on every request: a tool's availability rule)."""
    with connection() as conn:
        return conn.execute("SELECT 1 FROM signal_history WHERE user_id = ? AND signal = 'location' LIMIT 1",
                            (user.id,)).fetchone() is not None


def transitions(user: User, signals: Iterable[str], since: datetime.datetime,
                until: Optional[datetime.datetime] = None) -> List[Transition]:
    """``user``'s kept transitions of ``signals`` from ``since`` (to ``until``), oldest first."""
    names = [s for s in signals if s in HISTORY_SIGNALS]
    if not names:
        return []
    sql = (f"SELECT signal, action, zone, at, source, late FROM signal_history WHERE user_id = ? "
           f"AND signal IN ({','.join('?' * len(names))}) AND at >= ?")
    args: List[Any] = [user.id, *names, _utc_iso(since)]
    if until is not None:
        sql += " AND at <= ?"
        args.append(_utc_iso(until))
    with connection() as conn:
        rows = conn.execute(sql + " ORDER BY at, id", args).fetchall()
    # Imported here: core.addons loads the registry, which loads core.events, which needs this module whole.
    from core.addons import helpers
    tz = clock.get_timezone()
    out = []
    for r in rows:
        when = helpers.parse_time(r["at"])
        if when is not None:
            out.append(Transition(r["signal"], r["action"], r["zone"], when.astimezone(tz), r["source"],
                                  bool(r["late"])))
    return out


def _minute(t: datetime.datetime) -> int:
    local = t.astimezone(clock.get_timezone())
    return local.hour * 60 + local.minute


def is_workday(day: datetime.date) -> bool:
    """Whether ``day`` is one of the work days of the user's week."""
    first = clock.week_start_day()
    return day.weekday() in {(first + i) % 7 for i in range(5)}


def usual_minute(past: List[Transition], action: str, zone: str, when: datetime.datetime) -> Optional[int]:
    """The usual minute of the day of ``action`` at ``zone``: the median of each earlier day's first one, on the
    same kind of day as ``when`` (work day or weekend), over :data:`USUAL_DAYS`; None with fewer than
    :data:`USUAL_MIN_DAYS` such days."""
    day = when.astimezone(clock.get_timezone()).date()
    firsts: Dict[datetime.date, int] = {}
    for t in past:
        d = t.at.date()
        if (t.action != action or t.zone != zone or d >= day or (day - d).days > USUAL_DAYS
                or is_workday(d) != is_workday(day)):
            continue
        firsts.setdefault(d, _minute(t.at))
    if len(firsts) < USUAL_MIN_DAYS:
        return None
    return int(statistics.median(firsts.values()))


def _hhmm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def facts_from(past: List[Transition], signal: str, action: str, zone: str, when: datetime.datetime) -> Dict[str, Any]:
    """What a ``core.signal.<signal>`` event carries about its moment, from the transitions before it (oldest
    first): a place's ``stayed_minutes`` (a leave: since arriving there) or ``away_minutes`` (an arrive: since
    leaving it), ``usual_time`` and ``vs_usual_minutes`` (later +, earlier −); a car's ``drive_minutes`` (a leave:
    since getting in)."""
    if signal == "car":
        drive = None
        if action == "leave":
            enter = next((t for t in reversed(past) if t.signal == "car"), None)
            if enter is not None and enter.action == "enter" \
                    and when - enter.at <= datetime.timedelta(hours=MAX_DRIVE_HOURS):
                drive = round((when - enter.at).total_seconds() / 60)
        return {"drive_minutes": drive}
    if signal != "location":
        return {}
    here = [t for t in past if t.signal == "location" and t.zone == zone]
    last = here[-1] if here else None
    stayed = away = None
    if last is not None and when - last.at <= datetime.timedelta(hours=MAX_STAY_HOURS):
        minutes = round((when - last.at).total_seconds() / 60)
        if action == "leave" and last.action == "arrive":
            stayed = minutes
        elif action == "arrive" and last.action == "leave":
            away = minutes
    usual = usual_minute(here, action, zone, when)
    first_today = not any(t.action == action and t.at.date() == when.astimezone(clock.get_timezone()).date()
                          for t in here)
    vs = (_minute(when) - usual) if usual is not None and first_today else None
    return {"stayed_minutes": stayed, "away_minutes": away, "usual_time": _hhmm(usual) if usual is not None else "",
            "vs_usual_minutes": vs}


def place_facts(user: User, signal: str, action: str, zone: str, when: datetime.datetime) -> Dict[str, Any]:
    """:func:`facts_from` for a transition of ``user`` happening now (``when``), from their history."""
    since = when - datetime.timedelta(days=USUAL_DAYS + 1)
    return facts_from(transitions(user, [signal], since, when), signal, action, zone, when)


def _history(user: User, signal: str, since: datetime.datetime) -> List[Tuple[datetime.datetime, Dict[str, Any]]]:
    rows = transitions(user, [signal], since - datetime.timedelta(days=USUAL_DAYS + 1))
    out = []
    for i, t in enumerate(rows):
        if t.at < since:
            continue
        data: Dict[str, Any] = {"action": t.action, "source": t.source, "late": t.late}
        if signal == "location":
            data.update({"zone": t.zone, "target": t.zone})
        data.update(facts_from(rows[:i], signal, t.action, t.zone, t.at))
        out.append((t.at, data))
    return out


def location_history(user: User, since: datetime.datetime) -> List[Tuple[datetime.datetime, Dict[str, Any]]]:
    """``core.signal.location``'s history: ``user``'s arrivals and departures since ``since``, oldest first, with
    the data they were emitted with."""
    return _history(user, "location", since)


def car_history(user: User, since: datetime.datetime) -> List[Tuple[datetime.datetime, Dict[str, Any]]]:
    """``core.signal.car``'s history: ``user``'s car enters and leaves since ``since``, oldest first."""
    return _history(user, "car", since)


def train_history(user: User, since: datetime.datetime) -> List[Tuple[datetime.datetime, Dict[str, Any]]]:
    """``core.signal.train``'s history: when ``user`` got on and off trains since ``since``, oldest first."""
    return _history(user, "train", since)


@dataclass(frozen=True)
class Visit:
    """A stay at a zone: ``arrived`` / ``left`` None when the history does not show it (it began before the
    history, or the departure was missed); ``ongoing``: the user is still there."""
    zone: str
    arrived: Optional[datetime.datetime]
    left: Optional[datetime.datetime]
    ongoing: bool = False

    def minutes(self, now: datetime.datetime) -> Optional[int]:
        """How long it lasted (to ``now`` while still there); None when its start or end is not known."""
        end = now if self.ongoing else self.left
        if self.arrived is None or end is None:
            return None
        return round((end - self.arrived).total_seconds() / 60)


def visits(user: User, since: datetime.datetime, until: Optional[datetime.datetime] = None,
           zone: str = "") -> List[Visit]:
    """``user``'s stays at their zones between ``since`` and ``until`` (now), oldest first, from the kept arrivals
    and departures (``zone``: only that zone, its name compared without case)."""
    rows = transitions(user, ["location"], since, until)
    if zone:
        rows = [t for t in rows if t.zone.casefold() == zone.strip().casefold()]
    out: List[Visit] = []
    open_at: Dict[str, datetime.datetime] = {}
    for t in rows:
        if t.action == "arrive":
            if t.zone in open_at:
                out.append(Visit(t.zone, open_at.pop(t.zone), None))
            open_at[t.zone] = t.at
        elif t.action == "leave":
            out.append(Visit(t.zone, open_at.pop(t.zone, None), t.at))
    out += [Visit(z, at, None, ongoing=until is None) for z, at in open_at.items()]
    out.sort(key=lambda v: v.arrived or v.left or since)
    return out
