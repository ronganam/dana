"""The tables of Matters (docs/matters.md, "What is kept"), always for one user."""
from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass, fields, replace
from typing import Any, Collection, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from core import clock
from core.addons import store as connections
from core.db import connection
from core.users import User
from addons.matters import moments
from addons.matters.checks import Found
from addons.matters.closing import Proof
from addons.matters.prefilter import Incoming
from addons.matters.records import Claim, Matter, Record

ADDON = "matters"
OPEN, CLOSED, IGNORED = "open", "closed", "ignored"
# A flag: it holds now, it no longer does, or the user said it is fine.
CURRENT, GONE, FINE = "current", "gone", "fine"
WAITING, READ, LEFT, FAILED = "waiting", "read", "left", "failed"
YOU = "you"                 # the proof of what the user closed
CALLS_A_DAY = 40
COPIES = datetime.timedelta(days=3)     # how long a copy of a message is known
JOINS = datetime.timedelta(days=30)     # how long a finished matter still takes news
KEEP_READ = datetime.timedelta(days=30)
KEEP_CLOSED = datetime.timedelta(days=365)

Row = Dict[str, Any]


def utc(at: Optional[datetime.datetime] = None) -> str:
    return (at or clock.now()).astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def when(value: Optional[str]) -> Optional[datetime.datetime]:
    return datetime.datetime.fromisoformat(value) if value else None


def loads(raw: Any, default: Any) -> Any:
    try:
        return json.loads(raw or "")
    except ValueError:
        return default


# --- Matters ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Entry:
    """A matter with what the page shows beside its fields."""
    matter: Matter
    proof: str = ""
    proof_key: str = ""
    closed_at: Optional[datetime.datetime] = None
    wrote_at: Optional[datetime.datetime] = None


def _entry(r: sqlite3.Row) -> Entry:
    m = Matter(type=r["type"], party=r["party"], evidence=r["evidence"], status=r["status"], what=r["what"],
               starts_at=moments.stored(r["starts_at"]), ends_at=moments.stored(r["ends_at"]),
               due_at=moments.stored(r["due_at"]), cancel_by=moments.stored(r["cancel_by"]), amount=r["amount"],
               currency=r["currency"], reference=r["reference"], id=r["id"], state=r["state"],
               was=moments.stored(r["was_at"]), first=when(r["first_at"]), told=when(r["told_at"]),
               refused=frozenset(loads(r["refused"], [])), claims=tuple(_claim(c) for c in loads(r["claims"], [])))
    return Entry(m, r["proof"], r["proof_key"], when(r["closed_at"]), when(r["wrote_at"]))


_TIMES = ("starts_at", "ends_at", "due_at", "cancel_by")


def _claim(c: Mapping[str, Any]) -> Claim:
    said = {k: moments.stored(v) if k in _TIMES else v for k, v in c["record"].items()}
    return Claim(Record(**said), c["source"], c["sender"], when(c["at"]) or clock.now(), c["own"], c["left"])


def _claims(m: Matter) -> str:
    def said(r: Record) -> Dict[str, Any]:
        got = {f.name: getattr(r, f.name) for f in fields(Record)}
        return {**got, **{k: str(got[k]) for k in _TIMES if got[k]}}
    return json.dumps([{"record": said(c.record), "source": c.source, "sender": c.sender, "at": utc(c.at), "own": c.own, "left": c.left}
                       for c in m.claims], ensure_ascii=False)


def _fields(m: Matter) -> Dict[str, Any]:
    def text(at: Optional[moments.Moment]) -> Optional[str]:
        return str(at) if at else None
    return {"type": m.type, "party": m.party, "what": m.what, "status": m.status, "starts_at": text(m.starts_at),
            "ends_at": text(m.ends_at), "due_at": text(m.due_at), "cancel_by": text(m.cancel_by), "was_at": text(m.was),
            "amount": m.amount, "currency": m.currency, "reference": m.reference, "evidence": m.evidence,
            "first_at": utc(m.first), "told_at": utc(m.told), "claims": _claims(m)}


def same(a: Matter, b: Matter) -> bool:
    """Whether two are the same as they are kept (their state aside)."""
    return _fields(a) == _fields(b)


def entries(user: User, states: Sequence[str] = (OPEN,), *, closed_since: Optional[datetime.datetime] = None) -> List[Entry]:
    """The user's matters in ``states``, the latest told first; closed ones since ``closed_since``."""
    with connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM matters WHERE user_id = ? AND state IN ({','.join('?' * len(states))}) "
            "AND (closed_at IS NULL OR closed_at >= ?) ORDER BY told_at DESC, id",
            (user.id, *states, utc(closed_since) if closed_since else "")).fetchall()
    return [_entry(r) for r in rows]


def entry(user: User, matter_id: Any) -> Optional[Entry]:
    with connection() as conn:
        r = conn.execute("SELECT * FROM matters WHERE user_id = ? AND id = ?", (user.id, str(matter_id or ""))).fetchone()
    return _entry(r) if r else None


def joinable(user: User) -> List[Matter]:
    """The matters a new message may be about: the open ones and those finished lately, open first."""
    found = [e.matter for e in entries(user, (OPEN, CLOSED), closed_since=clock.now() - JOINS)]
    return sorted(found, key=lambda m: m.state != OPEN)


def create(user: User, m: Matter) -> str:
    matter_id = uuid.uuid4().hex[:12]
    values = {**_fields(m), "id": matter_id, "user_id": user.id, "created_at": utc(), "updated_at": utc()}
    with connection() as conn:
        conn.execute(f"INSERT INTO matters ({', '.join(values)}) "      # scoped: the values hold user_id
                     f"VALUES ({', '.join('?' * len(values))})", tuple(values.values()))
        conn.commit()
    return matter_id


def update(user: User, m: Matter) -> None:
    """Keep what a later message changed (its state is :func:`close`'s and :func:`reopen`'s)."""
    values = {**_fields(m), "updated_at": utc()}
    with connection() as conn:
        conn.execute(f"UPDATE matters SET {', '.join(f'{k} = ?' for k in values)} WHERE user_id = ? AND id = ?",
                     (*values.values(), user.id, m.id))
        conn.commit()


def close(user: User, matter_id: str, proof: Proof) -> bool:
    with connection() as conn:
        n = conn.execute("UPDATE matters SET state = 'closed', closed_at = ?, proof_key = ?, proof = ?, updated_at = ? "
                         "WHERE user_id = ? AND id = ? AND state = 'open'",
                         (utc(), proof.key, proof.text, utc(), user.id, matter_id)).rowcount
        conn.commit()
    return n > 0


def restore(user: User, e: Entry) -> None:
    """A matter as it was: its fields and its state."""
    m = e.matter
    values = {**_fields(m), "state": m.state, "closed_at": utc(e.closed_at) if e.closed_at else None, "proof_key": e.proof_key,
              "proof": e.proof, "updated_at": utc()}
    with connection() as conn:
        conn.execute(f"UPDATE matters SET {', '.join(f'{k} = ?' for k in values)} WHERE user_id = ? AND id = ?",
                     (*values.values(), user.id, m.id))
        conn.commit()


def reopen(user: User, matter_id: str, *, refuse: bool = True) -> bool:
    """Open it again. ``refuse``: the proof that closed it was wrong and does not close it a second time."""
    with connection() as conn:
        r = conn.execute("SELECT proof_key, refused FROM matters WHERE user_id = ? AND id = ? AND state != 'open'",
                         (user.id, matter_id)).fetchone()
        if r is None:
            return False
        refused = set(loads(r["refused"], []))
        if refuse and r["proof_key"] not in ("", YOU):
            refused.add(r["proof_key"])
        conn.execute("UPDATE matters SET state = 'open', closed_at = NULL, proof_key = '', proof = '', refused = ?, "
                     "updated_at = ? WHERE user_id = ? AND id = ?", (json.dumps(sorted(refused)), utc(), user.id, matter_id))
        conn.commit()
    return True


# --- Where it came from ------------------------------------------------------------------------------

def add_source(user: User, matter_id: str, m: Incoming, at: datetime.datetime, *, own: bool) -> None:
    """List a message with the matter. ``own``: it is of the sender the matter began with."""
    with connection() as conn:
        conn.execute("INSERT INTO matter_sources (user_id, matter_id, source, ref, sender, sender_key, to_key, reply_to, at, own) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(matter_id, source, ref) DO NOTHING",
                     (user.id, matter_id, m.source, m.ref, m.sender[:80], m.sender_key, m.to_key, m.reply_to, utc(at), int(own)))
        conn.commit()


def sources(user: User, matter_id: str) -> List[Row]:
    """The messages a matter came from, the latest first."""
    with connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM matter_sources WHERE user_id = ? AND matter_id = ? "
                                              "ORDER BY at DESC, id DESC", (user.id, matter_id))]


def latest_sources(user: User) -> Dict[str, Row]:
    """matter id → its latest message."""
    with connection() as conn:
        return {r["matter_id"]: dict(r) for r in conn.execute(
            "SELECT * FROM matter_sources WHERE user_id = ? ORDER BY at, id", (user.id,))}


def beginnings(user: User) -> Dict[str, Row]:
    """matter id → the message it began with: whose matter it is."""
    with connection() as conn:
        return {r["matter_id"]: dict(r) for r in conn.execute(
            "SELECT * FROM matter_sources WHERE user_id = ? ORDER BY id DESC", (user.id,))}


def from_message(user: User, source: str, ref: str) -> List[str]:
    """The matters a message made or told about."""
    with connection() as conn:
        return [r[0] for r in conn.execute("SELECT matter_id FROM matter_sources WHERE user_id = ? AND source = ? AND ref = ?",
                                           (user.id, source, ref))]


# --- The queue ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Waiting:
    id: int
    message: Incoming
    tries: int
    created: datetime.datetime


def enqueue(user: User, m: Incoming, print_: str = "") -> bool:
    """Keep a message to be read; False when it is known already."""
    with connection() as conn:
        n = conn.execute("INSERT INTO matter_queue (user_id, source, ref, data, print, next_at, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id, source, ref) DO NOTHING",
                         (user.id, m.source, m.ref, json.dumps(asdict(m), ensure_ascii=False), print_, utc(), utc())).rowcount
        conn.commit()
    return n > 0


def next_waiting(user: User) -> Optional[Waiting]:
    with connection() as conn:
        r = conn.execute("SELECT * FROM matter_queue WHERE user_id = ? AND state = 'waiting' AND next_at <= ? "
                         "ORDER BY id LIMIT 1", (user.id, utc())).fetchone()
    return Waiting(r["id"], Incoming(**loads(r["data"], {})), r["tries"], when(r["created_at"]) or clock.now()) if r else None


def put_off(user: User, queue_id: int, until: datetime.datetime, *, tried: bool = False) -> None:
    with connection() as conn:
        conn.execute("UPDATE matter_queue SET next_at = ?, tries = tries + ? WHERE user_id = ? AND id = ?",
                     (utc(until), int(tried), user.id, queue_id))
        conn.commit()


def settle(user: User, queue_id: int, state: str, reason: str = "", print_: str = "") -> None:
    """The message is done with: its words go, only what tells a copy of it stays."""
    with connection() as conn:
        conn.execute("UPDATE matter_queue SET state = ?, reason = ?, data = '{}', print = CASE WHEN ? = '' THEN print ELSE ? END, "
                     "read_at = ? WHERE user_id = ? AND id = ?", (state, reason[:120], print_, print_, utc(), user.id, queue_id))
        conn.commit()


def turned_off(user: User) -> None:
    """The add-on is off: the messages that waited to be read go, words and all. The matters stay for when it is on again."""
    if not connections.is_connected(user, ADDON):
        with connection() as conn:
            conn.execute("DELETE FROM matter_queue WHERE user_id = ? AND state = 'waiting'", (user.id,))
            conn.commit()


def copy_of(user: User, source: str, print_: str) -> Optional[Tuple[str, str]]:
    """``(source, ref)`` of a message already read that this one is a copy of: the same words, or, through another
    app, the same start."""
    if not print_:
        return None
    start = print_.partition(":")[0]
    with connection() as conn:
        r = conn.execute("SELECT source, ref FROM matter_queue WHERE user_id = ? AND state = 'read' AND read_at >= ? "
                         "AND (print = ? OR (source != ? AND print LIKE ?)) ORDER BY id DESC LIMIT 1",
                         (user.id, utc(clock.now() - COPIES), print_, source, start + ":%")).fetchone()
    return (r["source"], r["ref"]) if r else None


def take_call(user: User) -> bool:
    """Count one question to a model, unless today had all of them."""
    with connection() as conn:
        n = conn.execute("INSERT INTO matter_calls (user_id, day, count) VALUES (?, ?, 1) ON CONFLICT(user_id, day) "
                         "DO UPDATE SET count = count + 1 WHERE count < ?",
                         (user.id, clock.now().date().isoformat(), CALLS_A_DAY)).rowcount
        conn.commit()
    return n > 0


def calls_left(user: User) -> bool:
    """Whether a model may still be asked today."""
    with connection() as conn:
        r = conn.execute("SELECT count FROM matter_calls WHERE user_id = ? AND day = ?",
                         (user.id, clock.now().date().isoformat())).fetchone()
    return r is None or r["count"] < CALLS_A_DAY


def give_call_back(user: User) -> None:
    with connection() as conn:
        conn.execute("UPDATE matter_calls SET count = MAX(0, count - 1) WHERE user_id = ? AND day = ?",
                     (user.id, clock.now().date().isoformat()))
        conn.commit()


# --- What does not add up ----------------------------------------------------------------------------

def _flag(r: sqlite3.Row) -> Row:
    return {**dict(r), "fix": loads(r["fix"], None), "write": bool(r["write"])}


def flags(user: User, *, matter_id: str = "", states: Sequence[str] = (CURRENT,)) -> List[Row]:
    with connection() as conn:
        return [_flag(r) for r in conn.execute(
            f"SELECT * FROM matter_flags WHERE user_id = ? AND (? = '' OR matter_id = ?) "
            f"AND state IN ({','.join('?' * len(states))}) ORDER BY found_at DESC, id", (user.id, matter_id, matter_id, *states))]


def flag(user: User, flag_id: Any) -> Optional[Row]:
    with connection() as conn:
        r = conn.execute("SELECT * FROM matter_flags WHERE user_id = ? AND id = ?", (user.id, str(flag_id or ""))).fetchone()
    return _flag(r) if r else None


def keep_flags(user: User, matter_id: str, found: Sequence[Found], unread: Collection[str] = ()) -> List[Found]:
    """What the checks of a matter found now, and which of it is new. What they no longer find is gone, except of the
    checks in ``unread``, which had nothing to go by. One the user called fine stays so."""
    keys = {f.key for f in found}
    new: List[Found] = []
    with connection() as conn:
        had = {r["key"]: r for r in conn.execute("SELECT key, name, state FROM matter_flags WHERE user_id = ? AND matter_id = ?",
                                                 (user.id, matter_id))}
        for f in found:
            values = (f.title, f.text, utc(f.by) if f.by else None, utc(f.until) if f.until else None,
                      json.dumps(f.fix, ensure_ascii=False) if f.fix else "", int(f.write))
            if f.key in had:
                conn.execute("UPDATE matter_flags SET title = ?, text = ?, by_at = ?, until_at = ?, fix = ?, write = ?, "
                             "state = CASE state WHEN 'fine' THEN 'fine' ELSE 'current' END WHERE user_id = ? AND key = ?",
                             (*values, user.id, f.key))
                continue
            conn.execute("INSERT INTO matter_flags (title, text, by_at, until_at, fix, write, id, user_id, matter_id, key, "
                         "name, kind, found_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (*values, uuid.uuid4().hex[:12], user.id, matter_id, f.key, f.name, f.kind, utc()))
            new.append(f)
        for key, r in had.items():
            if key not in keys and r["state"] == CURRENT and r["name"] not in unread:
                conn.execute("UPDATE matter_flags SET state = 'gone' WHERE user_id = ? AND key = ?", (user.id, key))
        conn.commit()
    return new


def claim_flag(user: User, flag_id: str) -> bool:
    """Take a flag that holds now, so two taps mend it once."""
    with connection() as conn:
        n = conn.execute("UPDATE matter_flags SET state = 'gone' WHERE user_id = ? AND id = ? AND state = 'current'",
                         (user.id, flag_id)).rowcount
        conn.commit()
    return n > 0


def leave_claim(user: User, matter_id: str, key: str, left: bool) -> None:
    """The user leaves the matter as it is although a message says otherwise (or takes that back)."""
    e = entry(user, matter_id)
    if e is not None:
        update(user, replace(e.matter, claims=tuple(replace(c, left=left) if c.key == key else c for c in e.matter.claims)))


def set_flag(user: User, flag_id: str, state: str) -> None:
    with connection() as conn:
        conn.execute("UPDATE matter_flags SET state = ? WHERE user_id = ? AND id = ?", (state, user.id, flag_id))
        conn.commit()


# --- Not a matter ------------------------------------------------------------------------------------

def ignored(user: User) -> List[Row]:
    with connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM matter_ignored WHERE user_id = ? ORDER BY created_at DESC, sender_key",
                                              (user.id,))]


def ignored_types(user: User, sender_key: str) -> Set[str]:
    with connection() as conn:
        return {r[0] for r in conn.execute("SELECT type FROM matter_ignored WHERE user_id = ? AND sender_key = ?",
                                           (user.id, sender_key))}


def ignore(user: User, m: Matter, came_from: Iterable[Mapping[str, Any]]) -> None:
    """The matter was none: it goes from the lists, and its senders' records of its type are not followed."""
    with connection() as conn:
        for s in came_from:
            if s["sender_key"]:
                conn.execute("INSERT INTO matter_ignored (user_id, sender_key, type, sender, created_at) VALUES (?, ?, ?, ?, ?) "
                             "ON CONFLICT(user_id, sender_key, type) DO NOTHING",
                             (user.id, s["sender_key"], m.type, s["sender"] or m.party, utc()))
        conn.execute("UPDATE matters SET state = 'ignored', closed_at = ?, updated_at = ? WHERE user_id = ? AND id = ?",
                     (utc(), utc(), user.id, m.id))
        conn.execute("UPDATE matter_flags SET state = 'gone' WHERE user_id = ? AND matter_id = ? AND state = 'current'",
                     (user.id, m.id))
        conn.commit()


def follow_again(user: User, sender_key: str, type_: str) -> bool:
    with connection() as conn:
        n = conn.execute("DELETE FROM matter_ignored WHERE user_id = ? AND sender_key = ? AND type = ?",
                         (user.id, sender_key, type_)).rowcount
        conn.commit()
    return n > 0


def unignore(user: User, before: Entry, came_from: Iterable[Mapping[str, Any]]) -> None:
    """Take :func:`ignore` back: the matter as it was, its senders followed again."""
    for s in came_from:
        follow_again(user, s["sender_key"], before.matter.type)
    with connection() as conn:
        conn.execute("UPDATE matters SET state = ?, closed_at = ?, updated_at = ? WHERE user_id = ? AND id = ?",
                     (before.matter.state, utc(before.closed_at) if before.closed_at else None, utc(), user.id, before.matter.id))
        conn.commit()


# --- Writing to them ---------------------------------------------------------------------------------

def _wrote(conn: sqlite3.Connection, user: User, matter_id: str) -> Optional[List[List[str]]]:
    r = conn.execute("SELECT wrote FROM matters WHERE user_id = ? AND id = ?", (user.id, matter_id)).fetchone()
    return loads(r["wrote"], []) if r else None


def claim_send(user: User, matter_id: str, text_hash: str, again_after: datetime.datetime) -> bool:
    """Take the right to send this text, so two taps send once: False when the same text went, or may have, since
    ``again_after``, whatever else went after it."""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")     # two taps at once: the second one reads what the first one wrote
        wrote = _wrote(conn, user, matter_id)
        lately = [w for w in wrote or [] if w[1] >= utc(again_after)]
        if wrote is None or any(w[0] == text_hash for w in lately):
            return False
        conn.execute("UPDATE matters SET wrote_at = ?, wrote = ? WHERE user_id = ? AND id = ?",
                     (utc(), json.dumps([*lately, [text_hash, utc()]]), user.id, matter_id))
        conn.commit()
    return True


def not_sent(user: User, matter_id: str, text_hash: str, before: Optional[datetime.datetime]) -> None:
    """This text did not go for certain: it may be sent again."""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        left = [w for w in _wrote(conn, user, matter_id) or [] if w[0] != text_hash]
        conn.execute("UPDATE matters SET wrote_at = ?, wrote = ? WHERE user_id = ? AND id = ?",
                     (utc(before) if before else None, json.dumps(left), user.id, matter_id))
        conn.commit()


# --- Keeping it small ----------------------------------------------------------------------------------

def prune(user: User) -> None:
    """Closed matters go after a year, what is known of read messages after a month."""
    now = clock.now()
    with connection() as conn:
        conn.execute("DELETE FROM matters WHERE user_id = ? AND state != 'open' AND closed_at < ?", (user.id, utc(now - KEEP_CLOSED)))
        conn.execute("DELETE FROM matter_queue WHERE user_id = ? AND state != 'waiting' AND read_at < ?", (user.id, utc(now - KEEP_READ)))
        conn.execute("DELETE FROM matter_calls WHERE user_id = ? AND day < ?", (user.id, (now - KEEP_READ).date().isoformat()))
        conn.commit()
