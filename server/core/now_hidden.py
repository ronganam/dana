"""Hidden Now cards, per user: snoozed checks / review / suggestions, ignored
checks, reminders dismissed from Now (table ``now_hidden``, key ``(user_id,
item_id)``; docs/now.md, "Hidden"). Used by the Now screen (core/now.py) and the
self-checks (core/checks.py).

Each row keeps what the card was when it was hidden (``kind``, ``title``,
``source``): the Now screen remembers the cards it last showed each user
(:func:`remember`, in memory) and :func:`hide` copies the card's from there,
so the Hidden list (:func:`listed`) still shows it after its source is gone.
Rows hidden before Dana kept them show a generic title.

**Fewer like this**: a card kind the user asked to see fewer of is a row
``fewer:<kind>`` (reason ``fewer``, kept for good): Now then shows one card of
that kind at a time (:func:`fewer_kinds`). It is listed with the hidden cards
and can be turned off again (:func:`set_fewer`).
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from core import clock
from core.db import get_db_connection
from core.users import User

FEWER = "fewer"
FEWER_PREFIX = "fewer:"
# Kinds that cannot be turned down (Dana waits for an answer to these).
ALWAYS = ("approval",)
FAR_YEAR = 9999
_SNAPSHOTS = 400
_COLUMNS = "item_id, until, reason, created_at, kind, title, source"

# user id → item id → (kind, title, source) of the cards Now last showed them.
_shown: Dict[str, Dict[str, Tuple[str, str, str]]] = {}


def utc_iso(dt: Optional[datetime.datetime] = None) -> str:
    return (dt or datetime.datetime.now(datetime.timezone.utc)).astimezone(
        datetime.timezone.utc).isoformat(timespec="seconds")


def remember(user: User, cards: Iterable[Dict[str, Any]]) -> None:
    """Keep what each card Now shows ``user`` is (kind, title, source), for :func:`hide`."""
    seen = _shown.setdefault(user.id, {})
    for c in cards:
        if isinstance(c, dict) and c.get("id"):
            seen.pop(str(c["id"]), None)
            seen[str(c["id"])] = (str(c.get("kind") or ""), str(c.get("title") or "")[:200],
                                  str(c.get("source") or "")[:200])
    while len(seen) > _SNAPSHOTS:
        seen.pop(next(iter(seen)))


def hide(user: User, item_id: str, until: datetime.datetime, reason: str = "snooze", *, kind: str = "",
         title: str = "", source: str = "") -> None:
    """Hide ``user``'s card ``item_id`` until ``until``, with what it was (given, else what Now last showed)."""
    known = _shown.get(user.id, {}).get(item_id, ("", "", ""))
    kind, title, source = kind or known[0], title or known[1], source or known[2]
    with get_db_connection() as conn:
        conn.execute("INSERT OR REPLACE INTO now_hidden (user_id, item_id, until, reason, created_at, kind, title, "
                     "source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (user.id, item_id, utc_iso(until), reason, utc_iso(), kind or None, title or None, source or None))
        conn.commit()


def unhide(user: User, item_id: str) -> None:
    with get_db_connection() as conn:
        conn.execute("DELETE FROM now_hidden WHERE user_id = ? AND item_id = ?", (user.id, item_id))
        conn.commit()


def row(user: User, item_id: str) -> Optional[Dict[str, Any]]:
    """The stored row of ``user``'s hidden card (without ``user_id``), or None."""
    with get_db_connection() as conn:
        r = conn.execute(f"SELECT {_COLUMNS} FROM now_hidden WHERE user_id = ? AND item_id = ?",
                         (user.id, item_id)).fetchone()
    return dict(r) if r else None


def restore(user: User, item_id: str, before: Optional[Dict[str, Any]]) -> None:
    """Undo of hide / unhide: put ``user``'s row back as it was (or remove it)."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM now_hidden WHERE user_id = ? AND item_id = ?", (user.id, item_id))
        if before:
            conn.execute("INSERT INTO now_hidden (user_id, item_id, until, reason, created_at, kind, title, source) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (user.id, item_id, before["until"], before.get("reason"), before["created_at"],
                          before.get("kind"), before.get("title"), before.get("source")))
        conn.commit()


def active(user: User) -> Dict[str, Dict[str, Any]]:
    """item id → row of the cards ``user`` has hidden right now (expired rows dropped)."""
    now = utc_iso()
    with get_db_connection() as conn:
        # scoped: server-wide expiry of hidden-card rows
        conn.execute("DELETE FROM now_hidden WHERE until <= ?", (now,))
        conn.commit()
        return {r["item_id"]: dict(r) for r in conn.execute(
            f"SELECT {_COLUMNS} FROM now_hidden WHERE user_id = ?", (user.id,)).fetchall()}


def _local(raw: Any) -> Optional[str]:
    try:
        dt = datetime.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(clock.get_timezone()).isoformat(timespec="seconds")


def until(user: User, item_id: str) -> Optional[str]:
    """Local ISO time ``user``'s card is hidden until, or None when it shows."""
    r = row(user, item_id)
    if not r or r["until"] <= utc_iso():
        return None
    return _local(r["until"])


def kind_label(kind: str) -> str:
    """"Money cards": the words for a card kind in "Fewer like this"."""
    return (kind or "other").replace("_", " ").capitalize() + " cards"


def fewer_kinds(user: User, hidden: Optional[Dict[str, Dict[str, Any]]] = None) -> Set[str]:
    """The card kinds ``user`` sees fewer of (from :func:`active`'s rows when given)."""
    rows = hidden if hidden is not None else active(user)
    return {i[len(FEWER_PREFIX):] for i in rows if i.startswith(FEWER_PREFIX)}


def fewer_row(kind: str) -> str:
    """The row id of "fewer" for ``kind``."""
    return FEWER_PREFIX + kind


def listed(user: User) -> Dict[str, Any]:
    """``user``'s Hidden list: the cards hidden now (newest first, with what they were) and the kinds turned
    down (``GET /api/now/hidden``, docs/now.md)."""
    items: List[Dict[str, Any]] = []
    fewer: List[Dict[str, Any]] = []
    rows = sorted(active(user).values(), key=lambda r: r["created_at"], reverse=True)
    for r in rows:
        if r["item_id"].startswith(FEWER_PREFIX):
            kind = r["item_id"][len(FEWER_PREFIX):]
            fewer.append({"kind": kind, "label": kind_label(kind), "since": _local(r["created_at"])})
            continue
        prefix = r["item_id"].partition(":")[0]
        forever = str(r["until"]).startswith(str(FAR_YEAR))
        items.append({"id": r["item_id"], "kind": r.get("kind") or prefix,
                      "title": r.get("title") or "A card you hid",
                      "source": r.get("source") or prefix.replace("_", " ").capitalize(),
                      "reason": r.get("reason") or "snooze",
                      "until": None if forever else _local(r["until"]),
                      "hidden_at": _local(r["created_at"])})
    return {"items": items, "fewer": fewer}
