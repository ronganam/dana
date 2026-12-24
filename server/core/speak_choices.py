"""What the user makes of what Dana says unasked (core/speak.py, docs/speak.md): their answers, the level of each
kind and how many messages a day.

An answer to a message says whether it helped: ``useful``, ``knew``, ``later`` (say it again at the next moment,
once), ``less`` (this kind quietly from now on), ``open`` (they opened it: no opinion). Two in a row that did not
help lower the kind one level (:func:`_lower`), and the page says why; Dana never raises one herself: a kind that
is quiet and found useful again and again gets a card that asks (:func:`offers`). Every change has an Undo.
"""

import datetime
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core import clock, speak, speak_store, undo
from core.addons.hooks import MOMENT, NEVER, NOW, QUIET, SayKind
from core.db import connection
from core.speak_store import DROPPED, HELD, MESSAGES, PER_DAY_MAX, SAID, URGENT
from core.users import User

USEFUL, KNEW, LATER, LESS, OPEN = "useful", "knew", "later", "less", "open"
LABELS = {USEFUL: "Useful", KNEW: "I knew", LATER: "Tell me later", LESS: "Less like this"}
ANSWERED = {USEFUL: "Useful", KNEW: "You knew", LATER: "Later", LESS: "Less like this", OPEN: "Opened"}
LEVELS = {NOW: "When it happens", MOMENT: "At a good moment", QUIET: "Quietly", NEVER: "Never"}
LOWER = {NOW: MOMENT, MOMENT: QUIET}
# Two of these in a row lower a kind.
NOT_HELPED = (KNEW, LESS)
# A quiet kind with this many useful ones of the last so many asks to be said.
OFFER_USEFUL, OFFER_OF = 5, 7
CHOSE = "You chose this"


class Refused(Exception):
    """An answer or a choice that cannot be taken: ``status`` is the HTTP answer."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _lower(conn: Any, user: User, kind: str, answer: str, at: datetime.datetime) -> str:
    """Lower ``kind`` after ``answer`` when it should be. Returns what the user is told, "" when nothing changed."""
    own = speak_store.chosen(conn, user).get(kind)
    level = speak.levels(conn, user).get(kind)
    if level not in LOWER:
        return ""
    if answer == LESS:
        speak_store.set_level(conn, user, kind, QUIET, "You asked for less like this", at)
        return "These are shown quietly from now on"
    last = speak_store.answers(conn, user, kind, (own or {}).get("updated_at"), 2)
    if len(last) == 2 and all(a in NOT_HELPED for a in last):
        speak_store.set_level(conn, user, kind, LOWER[level], "The last two told you nothing new", at)
        return ("You knew the last two, so these wait for a good moment from now on" if LOWER[level] == MOMENT
                else "You knew the last two, so these are shown quietly from now on")
    return ""


def answer(user: User, say_id: str, given: str) -> Dict[str, Any]:
    """Take ``user``'s answer to one thing: ``{ok, message, undo_id}`` (no ``undo_id`` when nothing changed).

    Raises:
        Refused: not theirs (404), not an answer (400), or one it cannot take (409).
    """
    if given not in ANSWERED:
        raise Refused("That is not an answer")
    now = clock.now()
    message = {USEFUL: "Good to know", KNEW: "Got it", LATER: "Dana says it again at a good moment",
               LESS: "Got it", OPEN: ""}[given]
    again: Optional[str] = None
    with speak_store.write() as conn:
        row = speak_store.get(conn, user, say_id)
        if row is None:
            raise Refused("This is no longer here", 404)
        if row["state"] == DROPPED:
            raise Refused("Dana left this out, there is nothing to answer", 409)
        if row["answer"] == given or (given == OPEN and row["answer"]):
            return {"ok": True, "message": message}
        if given == LATER:
            if row["state"] == HELD:
                raise Refused("It already waits for a good moment", 409)
            if speak_store.asked_again(conn, user, row["kind"], row["key"]):
                raise Refused("Dana says a thing again only once", 409)
        at = speak_store.utc(now)
        before = speak_store.chosen(conn, user).get(row["kind"])
        speak_store.set_answer(conn, user, say_id, given, at, row["seen_at"] or at)
        if row["state"] == HELD and given != OPEN:
            speak_store.move(conn, user, [say_id], speak_store.QUIET, "You answered it before Dana said it", "", now)
        if given in NOT_HELPED:
            message = _lower(conn, user, row["kind"], given, now) or message
        elif given == LATER:
            again = speak_store.add(
                conn, user, **{k: row[k] for k in ("kind", "key", "title", "text", "why", "link", "data", "message")},
                state=HELD, reason="You asked to hear it later", moment=speak.LATER, by=None,
                until=speak_store.when(row["until_at"]), now=now)
        after = speak_store.chosen(conn, user).get(row["kind"])

    def back() -> None:
        with speak_store.write() as conn:
            speak_store.restore(conn, user, row)
            if after != before:
                speak_store.restore_level(conn, user, row["kind"], before, (after or {}).get("updated_at"))
            if again:
                speak_store.forget(conn, user, again, HELD)

    if given == OPEN:
        return {"ok": True, "message": message}
    return {"ok": True, "message": message, "undo_id": undo.record(f"“{row['title']}”: {ANSWERED[given].lower()}", back,
                                                                   source="says")}


def answers_of(row: Mapping[str, Any]) -> List[Tuple[str, str]]:
    """The answers one thing still takes, with their words: none once it was answered or left out."""
    if row["state"] == DROPPED or (row["answer"] and row["answer"] != OPEN):
        return []
    return [(a, label) for a, label in LABELS.items() if not (a == LATER and row["state"] == HELD)]


# --- Choosing ---------------------------------------------------------------------------

def numbers(user: User) -> List[Dict[str, Any]]:
    """The daily numbers ``user`` can choose, 0 to 50 each: ``{name, label, value}``, those of kinds counted by themselves first."""
    own = [(name, k.counted) for name, k in speak.kinds(user).items() if k.per_day]
    with connection() as conn:
        return [{"name": name, "label": label, "value": speak.number(conn, user, name)}
                for name, label in (*own, (MESSAGES, "Other messages" if own else "Messages"), (URGENT, "Extra for what can't wait"))]


def choices(user: User) -> Tuple[int, List[Dict[str, Any]]]:
    """How many messages a day ``user`` wants, and every kind they have: ``{kind, label, level, why}`` (``why``: when
    the level is not the one it starts at)."""
    with connection() as conn:
        own, levels = speak_store.chosen(conn, user), speak.levels(conn, user)
        per_day = speak_store.per_day(conn, user)
    return per_day, [{"kind": name, "label": k.label, "level": levels[name],
                      "why": own.get(name, {}).get("why") or "" if levels[name] != k.level else ""}
                     for name, k in speak.kinds(user).items()]


def choose(user: User, levels: Mapping[str, str], daily: Optional[Mapping[str, int]] = None, why: str = CHOSE) -> Optional[str]:
    """Set the levels of some kinds and some of the daily numbers (by the name :func:`numbers` gives). Returns the undo
    id, None when nothing changed.

    Raises:
        Refused: a kind the user does not have, no such level, a number outside 0 to 50.
    """
    known = speak.kinds(user)
    for kind, level in levels.items():
        if kind not in known or level not in LEVELS:
            raise Refused("That choice is not here any more")
    before = {n["name"]: n["value"] for n in numbers(user)}
    daily = dict(daily or {})
    if set(daily) - set(before):
        raise Refused("That choice is not here any more")
    if any(not 0 <= n <= PER_DAY_MAX for n in daily.values()):
        raise Refused(f"Choose 0 to {PER_DAY_MAX} a day")
    new = {name: n for name, n in daily.items() if n != before[name]}
    now = clock.now()
    with speak_store.write() as conn:
        had, own = speak.levels(conn, user), speak_store.chosen(conn, user)
        changed = {k: v for k, v in levels.items() if had[k] != v}
        for kind, level in changed.items():
            speak_store.set_level(conn, user, kind, level, why, now)
        _set_numbers(conn, user, new)
    if not changed and not new:
        return None

    def back() -> None:
        with speak_store.write() as conn:
            for kind in changed:
                speak_store.restore_level(conn, user, kind, own.get(kind), speak_store.utc(now))
            _set_numbers(conn, user, {name: before[name] for name in new})

    return undo.record("What Dana may say", back, source="says.choose")


def _set_numbers(conn: Any, user: User, daily: Mapping[str, int]) -> None:
    for name, n in daily.items():
        if name == MESSAGES:
            speak_store.set_per_day(conn, user, n)
        else:
            speak_store.set_number(conn, user, name, n)


def offers(user: User) -> List[Tuple[str, SayKind, int, int]]:
    """The quiet kinds ``user`` keeps finding useful: ``(kind, its declaration, useful, of the last)``."""
    out = []
    with connection() as conn:
        own, levels = speak_store.chosen(conn, user), speak.levels(conn, user)
        for name, k in speak.kinds(user).items():
            if levels[name] == QUIET:
                last = speak_store.answers(conn, user, name, own.get(name, {}).get("updated_at"), OFFER_OF)
                if last.count(USEFUL) >= OFFER_USEFUL:
                    out.append((name, k, last.count(USEFUL), len(last)))
    return out


def week_line(user: User, now: datetime.datetime) -> str:
    """The weekly review's line on what Dana told ``user`` by herself: "" when it was nothing."""
    rows = speak_store.listed(user, states=(SAID,), since=now - datetime.timedelta(days=7))
    if not rows:
        return ""
    useful, knew = (sum(1 for r in rows if r["answer"] == a) for a in (USEFUL, KNEW))
    said = [w for n, w in ((useful, f"{useful} useful"), (knew, f"{knew} you knew")) if n]
    return f"Dana told you {len(rows)} thing{'s' if len(rows) != 1 else ''}" + (f": {', '.join(said)}" if said else "")
