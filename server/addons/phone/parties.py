"""Who is on the other side of a chat, a call or a missed call: a :class:`Party`
(the name as shown, a key to match it by, the number's digits and the person
the people add-on knows them as).

Anybody can choose the name of somebody the user knows. So of a chat Dana can answer in, only what the other side did not
choose tells who they are (:func:`contact`): their number, and the user's own name for it.

A person is found only through the people add-on's lookups
(``addons.people.store.find_by_phone`` / ``only``) and only for a user who
has it; without it a party is matched by name and number alone. Missed calls
come from any dialer or chat app's notification in Android's standard
``missed_call`` category; which of its title and text names the caller differs
by app (one shows "Missed call" over the name, another the name over "Missed
voice call"), so :func:`missed_caller` takes the field that is a number or a
known person, else the one that is not the app's repeated label; one that counts
several calls names the callers in its other field (:func:`missed_callers`).
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional

from core.addons import helpers, registry
from core.db import connection
from core.text import looks_like_number, norm_name, norm_phone
from core.users import User
from addons.contacts import store as contacts_store
from addons.people import store as people_store

MISSED_CALL = "missed_call"  # Android's Notification.CATEGORY_MISSED_CALL


@dataclass(frozen=True)
class Party:
    """The other side: ``who`` as shown, ``who_key`` (normalised name, '' when they chose it themselves), ``phone``
    (the number's last 9 digits), ``person_id`` and ``chat_id``, the one chat they wrote in ('' when unknown)."""
    who: str = ""
    who_key: str = ""
    phone: str = ""
    person_id: str = ""
    chat_id: str = ""

    def __bool__(self) -> bool:
        return bool(self.who_key or self.phone or self.person_id or self.chat_id)


@dataclass(frozen=True)
class Contact:
    """The other side of one chat, by what they did not choose. ``own``: the user's own name for them; ``called``: what
    they call themselves; ``number``: its digits."""
    own: str = ""
    called: str = ""
    number: str = ""
    person_id: str = ""

    @property
    def known(self) -> bool:
        """The user knows them: a person of theirs, or a contact they named."""
        return bool(self.own or self.person_id)

    @property
    def who(self) -> str:
        return helpers.shown_as(self.own, self.called, self.number)


def tail(number: Optional[str]) -> str:
    """The last 9 digits of a phone number ('' when it is none)."""
    d = norm_phone(number)
    return d[-9:] if d else ""


def not_theirs(user: User, person_id: str, digits: str) -> bool:
    """The person has numbers, and the known number ending in ``digits`` is none of them."""
    if not digits:
        return False
    with connection() as conn:
        numbers = people_store.phones_of(conn, person_id)
    return bool(numbers) and digits not in {tail(n) for n in numbers}


def _named_exactly(user: User, person_id: str, name: str) -> bool:
    with connection() as conn:
        r = people_store.row(conn, user, person_id)
    return r is not None and norm_name(name) in people_store.names_of(r)


def contact(user: User, channel: str, chat_id: str, called: str = "") -> Contact:
    """Who is on the other side of the chat ``chat_id``, which calls itself ``called``: the person with its number, else
    the one with the name the user gave it (their contacts, the app's saved names)."""
    hook = next((h for h in registry.providers("chat_contact", user) if registry.source_of(h) == channel), None)
    told = hook.func(user, chat_id) if hook is not None else {"own": "", "number": ""}
    number, people = told["number"], people_store.has_people(user)
    pid = (people_store.find_by_phone(user, number) or "") if people and number else ""
    own = (people_store.name_of(user, pid) or "") if pid else told["own"] or contacts_store.caller_name(user, number) or ""
    if own and not pid and people:
        found = people_store.only(user, own) or ""
        if found and _named_exactly(user, found, own) and not not_theirs(user, found, tail(number)):
            pid = found
    called = " ".join(called.split())
    return Contact(own, "" if called in (chat_id, chat_id.split("@")[0]) or looks_like_number(called) else called, number, pid)


def of_chat(user: User, channel: str, chat_id: str, called: str = "") -> Party:
    """:func:`contact` as a party. The name they chose is only shown: nothing is matched by it."""
    c = contact(user, channel, chat_id, called)
    return Party(who=c.who, who_key=norm_name(c.own), phone=tail(c.number), person_id=c.person_id, chat_id=chat_id)


def party(user: Optional[User], name: str = "", phone: str = "", person_id: str = "") -> Party:
    """The party called ``name`` with number ``phone``, its person looked up in
    ``user``'s people when they have the add-on and none is given: by the number; by the name
    only when it is exactly one person's and no number says it is somebody else."""
    name = (name or "").strip()
    if not phone and looks_like_number(name):
        phone = name
    digits = tail(phone)
    pid = person_id or ""
    if not pid and user is not None and people_store.has_people(user):
        if digits:
            pid = people_store.find_by_phone(user, phone) or ""
        if not pid and name and not looks_like_number(name):
            pid = people_store.only(user, name) or ""
            if pid and not_theirs(user, pid, digits):
                pid = ""
    who = name or (people_store.name_of(user, pid) if pid else "") or phone
    key = "" if looks_like_number(name) else norm_name(name)
    return Party(who=who, who_key=key, phone=digits, person_id=pid)


def same(a: Mapping[str, Any], b: Party) -> bool:
    """Whether a stored party (a row with ``person_id``, ``phone``, ``who_key``, ``chat_id``) is ``b``."""
    if a.get("chat_id") and a["chat_id"] == b.chat_id:
        return True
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


# What a missed call's notification says around the name: how many calls ("4 missed calls", then the callers in the
# other field), "Missed voice call from Noa", and the bare label. English and Hebrew, as the phone's apps write them.
_COUNT = re.compile(r"^\d+\s+(?:missed\b.*\bcalls?|unanswered\b.*|שיחות\b.*)$", re.I)
_FROM = re.compile(r"^(?:\d+\s+)?(?:missed\s+(?:\w+\s+){0,2}calls?\s+from\s+|שיח(?:ה|ות)\s.*?שלא\s+נענ(?:תה|ו)\s+(?:מאת\s+|מ[-־]?\s*))(.+)$", re.I)
_LABEL = re.compile(r"^(?:missed\s+(?:\w+\s+){0,2}calls?|שיחה\s.*?שלא\s+נענתה)$", re.I)
_OTHERS = re.compile(r"^(?:\d+\s+others?|ועוד\s+\d+.*|עוד\s+\d+.*|\d+\s+(?:אחרים|נוספים))$", re.I)
_MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_AND = re.compile(r"\s*,\s*|\s+and\s+|\s+&\s+")
MAX_CALLERS = 5


def _plain(value: Any) -> str:
    return " ".join(_MARKS.sub("", str(value or "")).split())


def missed_callers(user: User, n: Mapping[str, Any]) -> List[Party]:
    """The callers of ``user``'s missed-call notification ``n``: one that counts several calls names them all."""
    fields = {k: _plain(n.get(k)) for k in ("sender", "title", "text")}
    counted = any(_COUNT.match(fields[k]) for k in ("title", "text"))
    out: List[Party] = []
    names = [f for k, f in fields.items() if k != "sender" and f and not _COUNT.match(f) and not _LABEL.match(f)]
    if counted and not fields["sender"] and names:
        for name in [x for x in _AND.split(names[0]) if x and not _OTHERS.match(x)][:MAX_CALLERS]:
            p = party(user, _FROM.sub(r"\1", name))
            if p and not any(same({"person_id": o.person_id, "phone": o.phone, "who_key": o.who_key}, p) for o in out):
                out.append(p)
        return out
    if counted and not names and not fields["sender"]:
        return []  # it says how many called, not who
    p = missed_caller(user, {**n, **{k: "" if _COUNT.match(f) else _FROM.sub(r"\1", f) for k, f in fields.items()}})
    return [p] if p else []


def missed_caller(user: User, n: Mapping[str, Any]) -> Party:
    """The one caller of ``user``'s missed-call notification ``n``."""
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
    with connection() as conn:
        labels = _labels(conn, user, n.get("package") or "")
    rest = [f for f in fields if norm_name(f) not in labels]
    return party(user, rest[0] if rest else (fields[0] if fields else ""))
