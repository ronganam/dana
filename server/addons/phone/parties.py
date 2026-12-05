"""Who is on the other side of a chat, a call or a missed call: a :class:`Party`
(the name as shown, a key to match it by, the number's digits and the person
the people add-on knows them as).

A person is found only through the people add-on's lookups
(``addons.people.store.find_by_phone`` / ``resolve``) and only for a user who
has it; without it a party is matched by name and number alone. Missed calls
come from any dialer or chat app's notification in Android's standard
``missed_call`` category; which of its title and text names the caller differs
by app (one shows "Missed call" over the name, another the name over "Missed
voice call"), so :func:`missed_caller` takes the field that is a number or a
known person, else the one that is not the app's repeated label.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional

from core.db import get_db_connection
from core.text import looks_like_number, norm_name, norm_phone
from core.users import User
from addons.people import store as people_store

MISSED_CALL = "missed_call"  # Android's Notification.CATEGORY_MISSED_CALL


@dataclass(frozen=True)
class Party:
    """The other side: ``who`` as shown, ``who_key`` (normalised name), ``phone``
    (the number's last 9 digits) and ``person_id`` ('' when unknown)."""
    who: str = ""
    who_key: str = ""
    phone: str = ""
    person_id: str = ""

    def __bool__(self) -> bool:
        return bool(self.who_key or self.phone or self.person_id)


def tail(number: Optional[str]) -> str:
    """The last 9 digits of a phone number ('' when it is none)."""
    d = norm_phone(number)
    return d[-9:] if d else ""


def party(user: Optional[User], name: str = "", phone: str = "", person_id: str = "") -> Party:
    """The party called ``name`` with number ``phone``, its person looked up in
    ``user``'s people when they have the add-on and none is given."""
    name = (name or "").strip()
    if not phone and looks_like_number(name):
        phone = name
    digits = tail(phone)
    pid = person_id or ""
    if not pid and user is not None and people_store.has_people(user):
        if digits:
            pid = people_store.find_by_phone(user, phone) or ""
        if not pid and name and not looks_like_number(name):
            pid = people_store.resolve(user, name) or ""
    who = name or (people_store.name_of(user, pid) if pid else "") or phone
    key = "" if looks_like_number(name) else norm_name(name)
    return Party(who=who, who_key=key, phone=digits, person_id=pid)


def same(a: Mapping[str, Any], b: Party) -> bool:
    """Whether a stored party (a row with ``person_id``, ``phone``, ``who_key``) is ``b``."""
    if a.get("person_id") and b.person_id:
        return a["person_id"] == b.person_id
    if a.get("phone") and b.phone and a["phone"] == b.phone:
        return True
    ka = a.get("who_key") or ""
    return bool(ka and b.who_key and (ka == b.who_key or ka.startswith(b.who_key + " ")
                                      or b.who_key.startswith(ka + " ")))


def is_missed_call(n: Mapping[str, Any]) -> bool:
    """A notification of a missed call (Android's standard category)."""
    return (n.get("android_category") or "") == MISSED_CALL


def _labels(conn: sqlite3.Connection, user: User, package: str) -> List[str]:
    """The titles and texts repeated across ``user``'s missed calls from ``package`` (the app's labels)."""
    rows = conn.execute("SELECT title, text FROM notifications WHERE user_id = ? AND package = ? "
                        "AND android_category = ? ORDER BY posted_at DESC LIMIT 30",
                        (user.id, package, MISSED_CALL)).fetchall()
    seen: dict = {}
    for r in rows:
        for v in {norm_name(r["title"]), norm_name(r["text"])} - {""}:
            seen[v] = seen.get(v, 0) + 1
    return [v for v, n in seen.items() if n >= 2]


def missed_caller(user: User, n: Mapping[str, Any]) -> Party:
    """The caller of ``user``'s missed-call notification ``n``."""
    fields = [f for f in ((n.get("sender") or "").strip(), (n.get("title") or "").strip(),
                          (n.get("text") or "").strip()) if f]
    for f in fields:
        if looks_like_number(f):
            return party(user, "", f) if not n.get("sender") else party(user, n["sender"], f)
    for f in fields:
        p = party(user, f)
        if p.person_id:
            return p
    if n.get("sender"):
        return party(user, n["sender"])
    with get_db_connection() as conn:
        labels = _labels(conn, user, n.get("package") or "")
    rest = [f for f in fields if norm_name(f) not in labels]
    return party(user, rest[0] if rest else (fields[0] if fields else ""))
