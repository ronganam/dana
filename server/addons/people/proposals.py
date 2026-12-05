"""Proposals that fill in a person from the user's calls (docs/people.md, "Proposals").

Dana never writes what it read in a call into a person by itself: it
proposes, and the user accepts (as is or edited), dismisses, or later
restores a dismissed one. Proposals are worked out without a model, from
what the call analysis already stored on the user's own calls
(``phone_calls.labels`` and ``analysis``: participants, key facts) and the
Google contact the person was filled in from:

- ``relation`` (while the person has none), for people with at least
  ``PEOPLE_PROPOSAL_MIN_CALLS`` analysed calls: one relation label (partner,
  family, friends, work) on at least 60% of their calls, or the
  organisation / job title of their Google contact;
- ``name`` for a hidden number-only person: the one name their calls'
  participants give the other side (the user's own name left out);
- ``notes``: an address, a phone number or a fact about a person from their
  calls, one line each (at most :data:`MAX_NOTE_LINES` per person, newest
  first), not already in the notes;
- ``birthday`` (while they have none): a date fact that says birthday;
- ``email``: an address in their calls' facts or summaries they do not have.

Rows (``person_proposals``, migration ``m0002_proposals``) are per user and
unique per person, field and value: a dismissed value is never proposed again
and stays listed (``status='dismissed'``) until restored. Accepting writes
the person record (``store.update_person``), never About you, and registers an
Undo that puts the person and the proposal back.
"""
from __future__ import annotations

import datetime
import json
import re
import sqlite3
import uuid
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from core import clock, undo, user_locale, user_profile
from core.db import get_db_connection
from core.users import User
from core.addons import store as connections
from addons.contacts import store as contacts
from addons.people import activity, store
from addons.people.values import (ADDON, PROPOSAL_MIN_CALLS, UNKNOWN_NAMES, clean_emails, loads,
                                  looks_like_number, norm_name, now_iso, valid_birthday)
from addons.phone.calls.labels import get_label

FIELDS = ("relation", "name", "notes", "birthday", "email")
STATUSES = ("pending", "accepted", "dismissed")
# Labels that say who someone is, when most of a person's calls carry one.
RELATION_LABELS = ("partner", "family", "friends", "work")
RELATION_SHARE = 0.6
MAX_NOTE_LINES = 3
# The Now card: at most one proposal a day (the ``proposals`` setting: now, page or off).
SETTING = "proposals"
CARD_PREFIX = "ppl_prop"
NOTE_KINDS = {"address": "Address", "phone": "Phone", "person": ""}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
BIRTHDAY_WORDS = re.compile(r"birthday|b-day|יום הולדת|יומולדת|יום ההולדת|cumpleaños|anniversaire|geburtstag", re.I)
DATE_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
DATE_DMY = re.compile(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b")


def setting(user: User) -> str:
    """Where ``user``'s proposals show: ``now`` (default: also the Now card), ``page`` (only on the
    person page and the weekly review) or ``off`` (none made)."""
    conn = connections.get(user, ADDON)
    raw = str((conn.settings.get(SETTING) if conn else None) or "now").strip().lower()
    return raw if raw in ("now", "page", "off") else "now"


# --- Reading the calls ----------------------------------------------------------------------

def _relation_word(user: User, label_id: str) -> str:
    """A relation label's name in ``user``'s first language (Hebrew or English)."""
    label = get_label(label_id) or {}
    lang = user_locale.languages(user)[0]
    return str(label.get("he") if lang == "he" else str(label.get("en") or label_id).lower())


def _birthday_in(text: str) -> str:
    """A ``YYYY-MM-DD`` / ``MM-DD`` birthday in a fact that says birthday ('' when none)."""
    if not BIRTHDAY_WORDS.search(text or ""):
        return ""
    m = DATE_ISO.search(text)
    if m:
        y, mo, d = m.groups()
        candidates = [f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"]
    else:
        m = DATE_DMY.search(text)
        if not m:
            return ""
        d, mo, y = m.groups()
        year = int(y) + (2000 if len(y) == 2 and int(y) < 30 else 1900 if len(y) == 2 else 0) if y else 0
        candidates = [f"{year:04d}-{int(mo):02d}-{int(d):02d}" if year else f"{int(mo):02d}-{int(d):02d}"]
    for c in candidates:
        try:
            return valid_birthday(c)
        except ValueError:
            pass
    return ""


def _other_names(people: List[Dict[str, Any]], me: str) -> List[str]:
    """The participants of one call who are not the user (by name), not numbers, not "unknown"."""
    mine = norm_name(me)
    out = []
    for p in people:
        name = re.sub(r"\s+", " ", str(p.get("name") or "")).strip()[:120]
        key = norm_name(name)
        if not key or key in UNKNOWN_NAMES or looks_like_number(name) or (mine and key == mine):
            continue
        if key in ("the other side", "other side", "הצד השני", "unknown caller"):
            continue
        out.append(name)
    return out


def candidates(user: User, r: sqlite3.Row, calls: List[sqlite3.Row]) -> List[Dict[str, Any]]:
    """What ``user``'s person ``r`` could be filled in with, from their analysed ``calls``
    (newest first): ``[{field, value, reason, sources}]`` (pure: nothing is stored)."""
    out: List[Dict[str, Any]] = []
    me = user_profile.for_user(user).first_name
    n = len(calls)
    analyses = [(c, loads(c["analysis"], {})) for c in calls]

    if not (r["relation"] or "").strip() and n >= PROPOSAL_MIN_CALLS:
        counts: Counter = Counter()
        for c in calls:
            for lid in set(loads(c["labels"], [])) & set(RELATION_LABELS):
                counts[lid] += 1
        if counts:
            lid, k = counts.most_common(1)[0]
            if k / n >= RELATION_SHARE:
                out.append({"field": "relation", "value": _relation_word(user, lid),
                            "reason": f"{k} of {n} calls are about {(get_label(lid) or {}).get('en', lid).lower()}",
                            "sources": [c["id"] for c in calls if lid in loads(c["labels"], [])][:5]})
        if r["contact_resource"]:
            contact = contacts.get(user, r["contact_resource"]) if contacts.has_contacts(user) else None
            org, title = ((contact or {}).get("organisation") or "").strip(), ((contact or {}).get("job_title") or "").strip()
            if org or title:
                value = f"{title} at {org}" if org and title else org or title
                out.append({"field": "relation", "value": value[:80], "reason": "From their Google contact",
                            "sources": []})

    if r["source"] == "auto" and looks_like_number(r["name"]):
        seen: Counter = Counter()
        first_seen: Dict[str, str] = {}
        single = None
        for c, a in analyses:
            names = _other_names(a.get("participants") or [], me)
            for name in dict.fromkeys(names):
                seen[norm_name(name)] += 1
                first_seen.setdefault(norm_name(name), name)
            if len(names) == 1 and single is None:
                single = names[0]
        best = [k for k, v in seen.items() if v >= 2]
        name = first_seen[max(best, key=lambda k: seen[k])] if best else (single if n >= 1 else None)
        if name:
            out.append({"field": "name", "value": name,
                        "reason": f"Named in {seen[norm_name(name)]} of {n} calls",
                        "sources": [c["id"] for c, a in analyses
                                    if norm_name(name) in {norm_name(x) for x in _other_names(a.get("participants") or [], me)}][:5]})

    if n >= PROPOSAL_MIN_CALLS:
        notes = norm_name(r["notes"] or "")
        lines: List[Dict[str, Any]] = []
        for c, a in analyses:
            for f in a.get("key_facts") or []:
                kind, text = str(f.get("kind") or ""), re.sub(r"\s+", " ", str(f.get("text") or "")).strip()
                if kind not in NOTE_KINDS or not text or len(text) > 200:
                    continue
                line = f"{NOTE_KINDS[kind]}: {text}" if NOTE_KINDS[kind] else text
                if norm_name(text) in notes or any(norm_name(x["value"]) == norm_name(line) for x in lines):
                    continue
                lines.append({"field": "notes", "value": line,
                              "reason": f"From the call on {str(c['call_timestamp'])[:10]}", "sources": [c["id"]]})
        out += lines[:MAX_NOTE_LINES]

    if not r["birthday"]:
        for c, a in analyses:
            found = next((b for b in (_birthday_in(str(f.get("text") or "")) for f in a.get("key_facts") or []
                                      if f.get("kind") in ("date", "person", "other")) if b), "")
            if found:
                out.append({"field": "birthday", "value": found,
                            "reason": f"Said in the call on {str(c['call_timestamp'])[:10]}", "sources": [c["id"]]})
                break

    have = {e.lower() for e in loads(r["emails"], [])}
    for c, a in analyses:
        texts = [str(f.get("text") or "") for f in a.get("key_facts") or []] + [c["summary"] or ""]
        for email in clean_emails(EMAIL.findall(" ".join(texts))):
            if email.lower() not in have:
                have.add(email.lower())
                out.append({"field": "email", "value": email,
                            "reason": f"Said in the call on {str(c['call_timestamp'])[:10]}", "sources": [c["id"]]})
    return out


# --- Storing ---------------------------------------------------------------------------------

def refresh(user: User, person_ids: Optional[List[str]] = None) -> int:
    """Work out new proposals for ``user``'s people (or ``person_ids``); returns how many were
    added. Values already proposed (pending, accepted or dismissed) are left as they are."""
    if not store.has_people(user) or setting(user) == "off":
        return 0
    added = 0
    with get_db_connection() as conn:
        people = {r["id"]: r for r in store.rows(conn, user)}
        ids = [p for p in (person_ids or list(people)) if p in people]
        for pid in ids:
            calls = activity.analysed_calls(conn, user, pid)
            if not calls:
                continue
            for c in candidates(user, people[pid], calls):
                cur = conn.execute(
                    "INSERT OR IGNORE INTO person_proposals (id, user_id, person_id, field, value, reason, sources, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (str(uuid.uuid4()), user.id, pid, c["field"], c["value"], c["reason"],
                     json.dumps(c["sources"]), now_iso()))
                added += cur.rowcount
        conn.commit()
    return added


def _payload(r: sqlite3.Row, person: Optional[sqlite3.Row] = None) -> Dict[str, Any]:
    return {"id": r["id"], "person_id": r["person_id"], "person_name": person["name"] if person else "",
            "field": r["field"], "value": r["value"], "accepted_value": r["accepted_value"],
            "reason": r["reason"], "sources": loads(r["sources"], []), "status": r["status"],
            "created_at": r["created_at"], "resolved_at": r["resolved_at"]}


def _open(person: sqlite3.Row, field: str) -> bool:
    """Whether a pending proposal for ``field`` still has something to fill in on ``person``."""
    if field == "relation":
        return not (person["relation"] or "").strip()
    if field == "birthday":
        return not person["birthday"]
    if field == "name":
        return person["source"] == "auto" and looks_like_number(person["name"])
    return True


def list_proposals(user: User, *, person_id: Optional[str] = None,
                   status: Optional[str] = "pending") -> List[Dict[str, Any]]:
    """``user``'s proposals (one person's, one status or every status when None), the people with
    the most calls first. A pending proposal whose field was filled in since is left out."""
    if not store.has_people(user):
        return []
    sql, args = "SELECT * FROM person_proposals WHERE user_id = ?", [user.id]
    if person_id:
        sql += " AND person_id = ?"
        args.append(person_id)
    if status:
        sql += " AND status = ?"
        args.append(status)
    with get_db_connection() as conn:
        rows = conn.execute(sql + " ORDER BY created_at DESC", args).fetchall()
        people = {r["id"]: r for r in store.rows(conn, user)}
        calls = {pid: v.get("call", (None, 0))[1] for pid, v in activity.last_activity(conn, user).items()}
    out = []
    for r in rows:
        person = people.get(r["person_id"])
        if person is None or (r["status"] == "pending" and not _open(person, r["field"])):
            continue
        out.append(_payload(r, person))
    out.sort(key=lambda p: (-(calls.get(p["person_id"]) or 0), FIELDS.index(p["field"]) if p["field"] in FIELDS else 9))
    return out


def get(user: User, proposal_id: str) -> Optional[Dict[str, Any]]:
    """``user``'s proposal (None for anyone else's or an unknown id)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM person_proposals WHERE id = ? AND user_id = ?",
                         (proposal_id, user.id)).fetchone()
        person = store.row(conn, user, r["person_id"]) if r else None
    return _payload(r, person) if r and person else None


def _set_status(user: User, proposal_id: str, status: str, *, accepted_value: Optional[str] = None,
                previous: Optional[Dict[str, Any]] = None) -> None:
    with get_db_connection() as conn:
        conn.execute("UPDATE person_proposals SET status = ?, accepted_value = ?, previous = ?, resolved_at = ? "
                     "WHERE id = ? AND user_id = ?",
                     (status, accepted_value, json.dumps(previous, ensure_ascii=False) if previous else None,
                      None if status == "pending" else now_iso(), proposal_id, user.id))
        conn.commit()


def _changes(person: Dict[str, Any], field: str, value: str) -> Dict[str, Any]:
    """The ``store.update_person`` changes that write ``value`` into ``field``."""
    if field == "name":
        return {"name": value, "hidden": False}
    if field == "notes":
        return {"notes": "\n".join(x for x in (person.get("notes") or "", value) if x)}
    if field == "email":
        return {"emails": [*person.get("emails", []), value]}
    return {field: value}


_RESTORE = ("name", "aliases", "relation", "notes", "birthday", "emails", "hidden")


def accept(user: User, proposal_id: str, value: Optional[str] = None) -> Dict[str, Any]:
    """Write ``user``'s proposal (or ``value``, the user's edit of it) into the person; returns
    ``{proposal, person, undo_id}``.

    Raises:
        LookupError: not their proposal (or the person is gone).
        ValueError: the value is not valid for the field (a birthday, an email) or it is not pending.
    """
    p = get(user, proposal_id)
    if not p:
        raise LookupError("Proposal not found")
    if p["status"] != "pending":
        raise ValueError(f"This proposal is already {p['status']}")
    value = re.sub(r"\s+", " ", (value if value is not None else p["value"]) or "").strip()
    if not value:
        raise ValueError("The value is empty")
    if p["field"] == "birthday":
        value = valid_birthday(value)
    if p["field"] == "email" and not clean_emails([value]):
        raise ValueError("That is not an email address")
    with get_db_connection() as conn:
        r = store.row(conn, user, p["person_id"])
        before = store.to_api(r, conn) if r else None
    if before is None:
        raise LookupError("Person not found")
    person = store.update_person(user, p["person_id"], _changes(before, p["field"], value))
    previous = {k: before[k] for k in _RESTORE}
    _set_status(user, proposal_id, "accepted", accepted_value=value, previous=previous)
    after = {k: person[k] for k in _RESTORE}

    def _undo() -> None:
        with get_db_connection() as conn:
            r = store.row(conn, user, p["person_id"])
            current = store.to_api(r, conn) if r else None
        if current is None:
            raise RuntimeError("The person was deleted in the meantime.")
        if {k: current[k] for k in _RESTORE} != after:
            raise RuntimeError("Their details were changed again since, so they were left as they are.")
        store.update_person(user, p["person_id"], dict(previous))
        store.update_person(user, p["person_id"], {"aliases": previous["aliases"]})  # a rename kept the old name
        _set_status(user, proposal_id, "pending")

    label = f"Saved {p['field']} for {before['name']}"
    return {"proposal": get(user, proposal_id), "person": person,
            "undo_id": undo.record(label, _undo, source="people.proposal")}


def dismiss(user: User, proposal_id: str) -> Dict[str, Any]:
    """Dismiss ``user``'s pending proposal (it stays listed, restorable); ``{proposal, undo_id}``.

    Raises:
        LookupError: not their proposal.
    """
    p = get(user, proposal_id)
    if not p:
        raise LookupError("Proposal not found")
    if p["status"] == "pending":
        _set_status(user, proposal_id, "dismissed")
    return {"proposal": get(user, proposal_id),
            "undo_id": undo.record("Dismissed the proposal", lambda: restore(user, proposal_id),
                                   source="people.proposal")}


def restore(user: User, proposal_id: str) -> Dict[str, Any]:
    """Put ``user``'s dismissed proposal back to pending.

    Raises:
        LookupError: not their proposal.
        ValueError: it was accepted (undo the accept instead).
    """
    p = get(user, proposal_id)
    if not p:
        raise LookupError("Proposal not found")
    if p["status"] == "accepted":
        raise ValueError("This proposal was accepted; change the person instead")
    if p["status"] == "dismissed":
        _set_status(user, proposal_id, "pending")
    return get(user, proposal_id) or p


# --- The Now card ----------------------------------------------------------------------------

FIELD_WORDS = {"relation": "who they are", "name": "a name", "notes": "a note", "birthday": "a birthday",
               "email": "an email"}


def card_proposal(user: User, today: datetime.date) -> Optional[Dict[str, Any]]:
    """The proposal today's Now card asks about: None when the user keeps them off the Now
    screen, already decided one today, or has none pending."""
    if setting(user) != "now":
        return None
    with get_db_connection() as conn:
        decided = conn.execute("SELECT 1 FROM person_proposals WHERE user_id = ? AND status != 'pending' "
                               "AND substr(resolved_at, 1, 10) = ? LIMIT 1", (user.id, today.isoformat())).fetchone()
    if decided:
        return None
    pending = list_proposals(user)
    return pending[0] if pending else None


def card_title(p: Dict[str, Any]) -> str:
    if p["field"] == "name":
        return f"Is {p['person_name']} “{p['value']}”?"
    if p["field"] == "relation":
        return f"{p['person_name']}: {p['value']}?"
    return f"Add {FIELD_WORDS.get(p['field'], p['field'])} to {p['person_name']}?"


def today_key() -> Tuple[str, datetime.date]:
    today = clock.now().date()
    return f"{CARD_PREFIX}:{today.isoformat()}", today
