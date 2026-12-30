"""What Looks keeps (docs/looks.md, "What is kept"): looks, ideas, the user's rules and settings, and conversations going on.

An idea is ``open`` (shown), ``later`` (put off until ``later_at``, then open again), ``running`` (a step is under way),
``done``, ``no`` (the user does not want it), ``over`` (Dana took it away: no longer so) or ``expired``."""
from __future__ import annotations

import datetime
import json
import uuid
from typing import Any, Dict, List, Mapping, Optional, Sequence

from core import cards, clock
from core.db import connection
from core.users import User

ADDON = "looks"
LOOK, CHECK, MOMENT = "look", "look_check", "look_moment"
MORNING, MIDDAY, AFTERNOON, EVENING, WEEK, ASKED, CHAT = "morning", "midday", "afternoon", "evening", "week", "asked", "chat"
TIMED = (MORNING, MIDDAY, AFTERNOON, EVENING)
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# How loud an idea comes, weakest first (docs/looks.md, "How loud").
QUIET, NORMAL, FULL = "quiet", "normal", "full"
SHOWS = (QUIET, NORMAL, FULL)
A_DAY_MAX = 50
# What a user starts with; each is a choice on the "What Dana looks at" screen. The numbers start high: they are there to be
# lowered by who finds it too much.
DEFAULTS: Dict[str, Any] = {MORNING: "06:30", MIDDAY: "13:00", AFTERNOON: "", EVENING: "20:30", WEEK: "19:00", "week_day": "sat",
                            "most": 5, "chats": True, "chats_most": A_DAY_MAX, "full_most": A_DAY_MAX, "on": True}
OPEN, LATER, RUNNING, DONE, NO, OVER, EXPIRED = "open", "later", "running", "done", "no", "over", "expired"
STATES = (OPEN, LATER, RUNNING, DONE, NO, OVER, EXPIRED)
KEPT = datetime.timedelta(days=90)
# How long an idea without an end of its own is shown.
SHOWN_FOR = datetime.timedelta(days=3)
STUCK = datetime.timedelta(minutes=15)
_JSON = ("sources", "steps", "reads", "held")


def iso(at: Optional[datetime.datetime]) -> Optional[str]:
    return at.astimezone(datetime.timezone.utc).isoformat(timespec="seconds") if at else None


def when(raw: Any) -> Optional[datetime.datetime]:
    """A stored time, in the server's zone."""
    try:
        return datetime.datetime.fromisoformat(str(raw)).astimezone(clock.get_timezone()) if raw else None
    except ValueError:
        return None


def _row(r: Any) -> Dict[str, Any]:
    return {k: cards.loads(r[k], []) if k in _JSON else r[k] for k in r.keys()}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


# --- Settings and rules ------------------------------------------------------------------

def settings(user: User) -> Dict[str, Any]:
    with connection() as conn:
        r = conn.execute("SELECT data FROM look_settings WHERE user_id = ?", (user.id,)).fetchone()
    return {**DEFAULTS, **{k: v for k, v in cards.loads(r["data"] if r else "", {}).items() if k in DEFAULTS}}


def set_settings(user: User, changed: Mapping[str, Any]) -> Dict[str, Any]:
    """Keep the user's choices (checked) and give all of them.

    Raises:
        ValueError: a time that is none, or a number out of range.
    """
    out = settings(user)
    for key, value in changed.items():
        if key in (*TIMED, WEEK):
            value = str(value or "").strip()
            if value:
                value = datetime.datetime.strptime(value, "%H:%M").strftime("%H:%M")
        elif key == "week_day":
            if value not in DAYS:
                raise ValueError("That is not a day")
        elif key == "most":
            value = int(value)
            if not 1 <= value <= 10:
                raise ValueError("Between 1 and 10")
        elif key in ("chats_most", "full_most"):
            value = int(value)
            if not 0 <= value <= A_DAY_MAX:
                raise ValueError(f"Between 0 and {A_DAY_MAX}")
        elif key in ("chats", "on"):
            value = bool(value)
        else:
            continue
        out[key] = value
    with connection() as conn:
        conn.execute("INSERT INTO look_settings (user_id, data) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET data = excluded.data",
                     (user.id, _json(out)))
        conn.commit()
    return out


def rules(user: User) -> List[Dict[str, Any]]:
    with connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM look_rules WHERE user_id = ? ORDER BY created_at", (user.id,))]


def add_rule(user: User, text: str, idea_id: str = "") -> str:
    rule_id = uuid.uuid4().hex[:12]
    with connection() as conn:
        conn.execute("INSERT INTO look_rules (id, user_id, text, idea_id, created_at) VALUES (?, ?, ?, ?, ?)",
                     (rule_id, user.id, cards.clip(" ".join(text.split()), 300), idea_id, iso(clock.now())))
        conn.commit()
    return rule_id


def set_rule(user: User, rule_id: str, text: str) -> bool:
    """Change a rule's words; "" removes it."""
    with connection() as conn:
        n = conn.execute("DELETE FROM look_rules WHERE id = ? AND user_id = ?", (rule_id, user.id)).rowcount if not text.strip() else \
            conn.execute("UPDATE look_rules SET text = ? WHERE id = ? AND user_id = ?", (cards.clip(" ".join(text.split()), 300), rule_id, user.id)).rowcount
        conn.commit()
    return bool(n)


# --- Looks -------------------------------------------------------------------------------

def start(user: User, kind: str, since: datetime.datetime, about: str = "") -> str:
    look_id = uuid.uuid4().hex[:12]
    with connection() as conn:
        conn.execute("INSERT INTO looks (id, user_id, kind, since, started_at, about) VALUES (?, ?, ?, ?, ?, ?)",
                     (look_id, user.id, kind, iso(since), iso(clock.now()), about))
        # a look with a refused idea stays, for the "no" to count
        conn.execute("DELETE FROM looks WHERE user_id = ? AND started_at < ? AND id NOT IN (SELECT look_id FROM ideas WHERE state = 'no')", (user.id, iso(clock.now() - KEPT)))
        conn.commit()
    return look_id


def end(user: User, look_id: str, state: str, *, reads: Sequence[Any] = (), held: Sequence[Any] = (), note: str = "") -> None:
    """``state``: ``done``, ``quiet`` (nothing new, so no model ran) or ``failed``."""
    with connection() as conn:
        conn.execute("UPDATE looks SET state = ?, ended_at = ?, reads = ?, held = ?, note = ? WHERE id = ? AND user_id = ?",
                     (state, iso(clock.now()), _json(list(reads)), _json(list(held)), cards.clip(note, 400), look_id, user.id))
        conn.commit()


def looks(user: User, limit: int = 30) -> List[Dict[str, Any]]:
    with connection() as conn:
        return [_row(r) for r in conn.execute("SELECT * FROM looks WHERE user_id = ? ORDER BY started_at DESC LIMIT ?", (user.id, limit))]


def look(user: User, look_id: str) -> Optional[Dict[str, Any]]:
    with connection() as conn:
        r = conn.execute("SELECT * FROM looks WHERE id = ? AND user_id = ?", (look_id, user.id)).fetchone()
    return _row(r) if r else None


def last_whole(user: User) -> Optional[datetime.datetime]:
    """When the last look over everything that came to an end began."""
    with connection() as conn:
        r = conn.execute("SELECT MAX(started_at) AS at FROM looks WHERE user_id = ? AND kind != ? AND state IN ('done', 'quiet')",
                         (user.id, CHAT)).fetchone()
    return when(r["at"])


def tries(user: User, kind: str, since: datetime.datetime) -> List[Dict[str, Any]]:
    """The looks of ``kind`` begun since then."""
    with connection() as conn:
        return [_row(r) for r in conn.execute("SELECT * FROM looks WHERE user_id = ? AND kind = ? AND started_at >= ?", (user.id, kind, iso(since)))]


def told_from_chats(user: User, since: datetime.datetime) -> int:
    """How many ideas came out of chats since then."""
    with connection() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM ideas i JOIN looks l ON l.id = i.look_id WHERE i.user_id = ? AND l.kind = ? AND i.created_at >= ?",
                                (user.id, CHAT, iso(since))).fetchone()[0])


def full_since(user: User, since: datetime.datetime) -> int:
    """How many ideas came full screen since then."""
    with connection() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM ideas WHERE user_id = ? AND show = ? AND created_at >= ?", (user.id, FULL, iso(since))).fetchone()[0])


# --- Ideas -------------------------------------------------------------------------------

def add_idea(user: User, look_id: str, idea: Mapping[str, Any]) -> str:
    idea_id, now = uuid.uuid4().hex[:12], iso(clock.now())
    with connection() as conn:
        conn.execute("INSERT INTO ideas (id, user_id, look_id, key, kind, title, why, sources, page, steps, by_at, until_at, state_at, created_at, show) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (idea_id, user.id, look_id, idea["key"], idea["kind"], idea["title"], idea["why"], _json(idea["sources"]), idea["page"],
                      _json(idea["steps"]), iso(idea["by"]), iso(idea["until"]), now, now, idea.get("show") or NORMAL))
        conn.commit()
    return idea_id


def idea(user: User, idea_id: str) -> Optional[Dict[str, Any]]:
    with connection() as conn:
        r = conn.execute("SELECT * FROM ideas WHERE id = ? AND user_id = ?", (idea_id, user.id)).fetchone()
    return _row(r) if r else None


def ideas(user: User, states: Sequence[str] = STATES, *, look_id: str = "", since: Optional[datetime.datetime] = None,
          limit: int = 60) -> List[Dict[str, Any]]:
    """The user's ideas in ``states``, newest first."""
    where, args = f"user_id = ? AND state IN ({','.join('?' * len(states))})", [user.id, *states]
    if look_id:
        where, args = f"{where} AND look_id = ?", [*args, look_id]
    if since:
        where, args = f"{where} AND state_at >= ?", [*args, iso(since)]
    with connection() as conn:
        # scoped: where begins with user_id = ?
        return [_row(r) for r in conn.execute(f"SELECT * FROM ideas WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ?", (*args, limit))]


def move(user: User, idea_id: str, state: str, *, only: Sequence[str] = (OPEN, LATER), reason: str = "", result: str = "",
         later: Optional[datetime.datetime] = None) -> bool:
    """Take an idea to ``state`` when it is in one of ``only``; False when it is not (any more)."""
    with connection() as conn:
        n = conn.execute(f"UPDATE ideas SET state = ?, state_at = ?, reason = ?, result = ?, later_at = ? WHERE id = ? AND user_id = ? "
                         f"AND state IN ({','.join('?' * len(only))})",
                         (state, iso(clock.now()), reason, cards.clip(result, 300), iso(later), idea_id, user.id, *only)).rowcount
        conn.commit()
    return bool(n)


def extend(user: User, idea_id: str, shown_from: datetime.datetime) -> None:
    """The user wants it from then on: an end that falls before the next day is a day later."""
    day = iso(shown_from + datetime.timedelta(days=1))
    with connection() as conn:
        conn.execute("UPDATE ideas SET until_at = ? WHERE id = ? AND user_id = ? AND until_at < ?", (day, idea_id, user.id, day))
        conn.commit()


def refused(user: User, key: str) -> List[Dict[str, Any]]:
    """Every idea about ``key`` the user did not want, newest first, however long ago."""
    with connection() as conn:
        return [_row(r) for r in conn.execute("SELECT * FROM ideas WHERE user_id = ? AND state = 'no' AND lower(key) = lower(?) ORDER BY state_at DESC",
                                              (user.id, key))]


def about(key: str) -> str:
    """The id of the thing an idea's ``key`` names ("task:<id>:<words>"), "" without one."""
    return next((p for p in key.split(":")[1:2] if len(p) > 5), "")


def names(key: str, ref: str) -> bool:
    """Whether ``key`` is about ``ref``, also where the model wrote only the start of a long id."""
    return ref in key.split(":") or (bool(about(key)) and ref.startswith(about(key)))


def seen(user: User, idea_ids: Sequence[str]) -> int:
    with connection() as conn:
        n = conn.execute(f"UPDATE ideas SET seen_at = ? WHERE user_id = ? AND seen_at IS NULL AND id IN ({','.join('?' * len(idea_ids))})",
                         (iso(clock.now()), user.id, *idea_ids)).rowcount
        conn.commit()
    return n


def tidy(user: User, now: datetime.datetime) -> List[str]:
    """What time does by itself: put-off ideas come back, old ones expire, a step cut off by a restart is open again.
    Gives the looks an idea of which expired."""
    at = iso(now)
    with connection() as conn:
        conn.execute("UPDATE ideas SET state = 'open', state_at = ?, later_at = NULL, seen_at = NULL WHERE user_id = ? AND state = 'later' "
                     "AND later_at <= ?", (at, user.id, at))
        conn.execute("UPDATE ideas SET state = 'open', state_at = ?, result = 'It was cut off, so look whether it happened first' "
                     "WHERE user_id = ? AND state = 'running' AND state_at < ?", (at, user.id, iso(now - STUCK)))
        gone = conn.execute("UPDATE ideas SET state = 'expired', state_at = ? WHERE user_id = ? AND state = 'open' AND "
                            "(until_at <= ? OR (until_at IS NULL AND state_at < ?)) RETURNING look_id", (at, user.id, at, iso(now - SHOWN_FOR))).fetchall()
        conn.execute("UPDATE looks SET state = 'failed', ended_at = ? WHERE user_id = ? AND state = 'running' AND started_at < ?",
                     (at, user.id, iso(now - STUCK)))
        conn.commit()
    return list({r["look_id"] for r in gone})


# --- Conversations going on ----------------------------------------------------------------

def chat_message(user: User, source: str, chat_id: str, name: str, mine: bool, now: datetime.datetime, gap: datetime.timedelta) -> None:
    """One more message in a conversation (``mine``: the user wrote it); one after a longer ``gap`` begins a new one."""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        r = conn.execute("SELECT * FROM look_chats WHERE user_id = ? AND source = ? AND chat_id = ?", (user.id, source, chat_id)).fetchone()
        on = r is not None and r["last_at"] >= (iso(now - gap) or "")
        conn.execute("INSERT OR REPLACE INTO look_chats (user_id, source, chat_id, name, count, mine, first_at, last_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (user.id, source, chat_id, name or (r["name"] if r else ""), (r["count"] if on else 0) + 1,
                      (r["mine"] if on else 0) + int(mine), r["first_at"] if on else iso(now), iso(now)))
        conn.commit()


def paused_chats(user: User, now: datetime.datetime, pause: datetime.timedelta, long: datetime.timedelta) -> List[Dict[str, Any]]:
    """The conversations nobody wrote in for ``pause``, and those going on for ``long``: each given once, the newest first.
    What is written after that is a conversation of its own."""
    which, args = "user_id = ? AND (last_at < ? OR first_at < ?)", (user.id, iso(now - pause), iso(now - long))
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        # scoped: which begins with user_id = ?
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM look_chats WHERE {which} ORDER BY last_at DESC", args)]
        # scoped: which begins with user_id = ?
        conn.execute(f"DELETE FROM look_chats WHERE {which}", args)
        conn.commit()
    return rows


def set_steps(user: User, idea_id: str, steps: Sequence[Mapping[str, Any]]) -> None:
    with connection() as conn:
        conn.execute("UPDATE ideas SET steps = ? WHERE id = ? AND user_id = ?", (_json(list(steps)), idea_id, user.id))
        conn.commit()
