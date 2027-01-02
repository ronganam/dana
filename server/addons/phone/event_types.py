"""The events the ``phone`` addon emits for the event catalog (../docs/addons.md,
"Events"): a new notification, a new email (from an email app's notification),
a missed call, an analysed call and an open loop opened or closed
(addons/phone/loops.py), with the data each is emitted with and their history
from the user's own tables (dry runs of watches).

:func:`announce_notifications` is called with the rows :mod:`.notifications.ingest`
just inserted (the same dedupe as the Inbox: a notification seen before is not
new; a missed call's is also ``phone.call.missed``); :func:`announce_call` once
a call's first analysis is stored; the loop events by :mod:`.loops`.
"""
from __future__ import annotations

import datetime
import json
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Mapping, Optional

from core import clock, events
from core.addons import EventType
from core.addons.hooks import PastEvent
from core.db import connection
from core.users import User
from addons.phone import loops, parties
from addons.phone.notifications import messages

# Email apps by package: their notifications are emails (phone.email.received), not notifications.
EMAIL_APPS = {"com.google.android.gm": "Gmail", "com.microsoft.office.outlook": "Outlook"}
# The Inbox's priority labels, lowest first: the index is the event's priority (0-4).
PRIORITIES = ("noise", "low", "normal", "important", "urgent")

_NUMBER = r"(?<![\d.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_SHEKEL = r"(?:₪|ש\"ח|ש״ח|ש''ח|(?<![A-Za-z])(?:NIS|ILS)(?![A-Za-z]))"
_ILS = re.compile(rf"{_SHEKEL}\s?{_NUMBER}|{_NUMBER}\s?{_SHEKEL}", re.IGNORECASE)


def ils_amount(text: Optional[str]) -> Optional[float]:
    """The first amount in shekels in ``text`` ("₪120", "1,250.50 ש״ח", "NIS 40",
    "99 ILS"), as a positive number; None when it names none."""
    m = _ILS.search(text or "")
    if not m:
        return None
    return float((m.group(1) or m.group(2)).replace(",", ""))


def email_account(package: str, app_name: str = "") -> str:
    """"Gmail" / "Outlook" when the notification is an email app's, else ""."""
    if package in EMAIL_APPS:
        return EMAIL_APPS[package]
    return next((name for name in EMAIL_APPS.values() if (app_name or "").strip().lower() == name.lower()), "")


def _priority(label: Any) -> Optional[int]:
    return PRIORITIES.index(label) if label in PRIORITIES else None


def chat_kind(n: Mapping[str, Any]) -> str:
    """group for a group chat's notification, person for one with a sender, "" when it is no chat's."""
    if n.get("is_group"):
        return "group"
    return "person" if (n.get("sender") or "").strip() else ""


def notification_data(n: Mapping[str, Any]) -> Dict[str, Any]:
    """``phone.notification.received``'s data of a notification row (or the
    values ingest inserts): category and priority only once triaged."""
    text = messages.new_text(n)  # a chat posts its unread messages again with each one: only the new ones are news
    return {"notification_id": n.get("id") or "", "app": n.get("app_name") or n.get("package") or "",
            "sender": n.get("sender") or "", "conversation": n.get("conversation") or "",
            "is_group": bool(n.get("is_group")), "chat_kind": chat_kind(n), "title": n.get("title") or "", "text": text,
            "category": n.get("category") or "", "priority": _priority(n.get("priority")),
            "amount": ils_amount(f"{n.get('title') or ''}\n{text}")}


def email_data(n: Mapping[str, Any]) -> Dict[str, Any]:
    """``phone.email.received``'s data of an email app's notification: the
    sender is its title (or sender), the subject the text's first line."""
    lines = (n.get("text") or "").strip().split("\n", 1)
    subject = lines[0].strip()
    body = lines[1].strip() if len(lines) > 1 else ""
    return {"notification_id": n.get("id") or "", "account": email_account(n.get("package") or "", n.get("app_name") or ""),
            "from": n.get("sender") or n.get("title") or "", "subject": subject, "text": body,
            "amount": ils_amount(f"{subject}\n{body}")}


def missed_call_data(user: User, n: Mapping[str, Any]) -> Dict[str, Any]:
    """``phone.call.missed``'s data of a missed-call notification (the caller through
    :func:`parties.missed_caller`: the person when the people add-on knows them)."""
    who = parties.missed_caller(user, n)
    return {"notification_id": n.get("id") or "", "app": n.get("app_name") or n.get("package") or "",
            "person": who.who, "person_id": who.person_id, "number": who.phone}


def announce_notifications(user: User, rows: Iterable[Mapping[str, Any]]) -> int:
    """Emit ``phone.email.received`` / ``phone.notification.received`` for each
    of ``user``'s newly stored notifications (and ``phone.call.missed`` for a
    missed call's); returns how many."""
    n = 0
    for row in rows:
        if email_account(row.get("package") or "", row.get("app_name") or ""):
            events.emit("phone.email.received", user, **email_data(row))
        else:
            events.emit("phone.notification.received", user, **notification_data(row))
            if parties.is_missed_call(row):
                events.emit("phone.call.missed", user, **missed_call_data(user, row))
        n += 1
    return n


def _parse(value: Any) -> Optional[datetime.datetime]:
    try:
        when = datetime.datetime.fromisoformat(str(value or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.replace(tzinfo=clock.get_timezone()) if when.tzinfo is None else when


def _from(since: datetime.datetime) -> str:
    """A lower bound for a local ISO column (a day early: offsets differ around DST)."""
    return (since.astimezone(clock.get_timezone()) - datetime.timedelta(days=1)).isoformat(timespec="seconds")


def _notification_rows(user: User, since: datetime.datetime, email: bool) -> List[sqlite3.Row]:
    marks = ", ".join("?" * len(EMAIL_APPS))
    where = f"package IN ({marks})" if email else f"package NOT IN ({marks})"
    with connection() as conn:
        return conn.execute(
            f"SELECT id, package, app_name, title, text, sender, conversation, is_group, category, priority, posted_at, messages "
            f"FROM notifications WHERE user_id = ? AND posted_at >= ? AND {where} "
            "AND COALESCE(messages, '') != '[]' ORDER BY posted_at",
            (user.id, _from(since), *EMAIL_APPS)).fetchall()


def _history(user: User, since: datetime.datetime, email: bool) -> List[PastEvent]:
    out: List[PastEvent] = []
    for row in _notification_rows(user, since, email):
        when = _parse(row["posted_at"])
        if when is not None and when >= since:
            out.append((when, email_data(dict(row)) if email else notification_data(dict(row))))
    out.sort(key=lambda item: item[0])
    return out


def _notification_row(user: User, notification_id: str, email: bool) -> Optional[sqlite3.Row]:
    marks = ", ".join("?" * len(EMAIL_APPS))
    where = f"package IN ({marks})" if email else f"package NOT IN ({marks})"
    with connection() as conn:
        return conn.execute(
            f"SELECT id, package, app_name, title, text, sender, conversation, is_group, category, priority, posted_at, messages "
            f"FROM notifications WHERE user_id = ? AND id = ? AND {where}",
            (user.id, notification_id, *EMAIL_APPS)).fetchone()


def notification_lookup(user: User, notification_id: str) -> Optional[Dict[str, Any]]:
    """The data of ``user``'s notification ``notification_id`` (None: not theirs, or an email app's)."""
    row = _notification_row(user, notification_id, email=False)
    return notification_data(dict(row)) if row else None


def email_lookup(user: User, notification_id: str) -> Optional[Dict[str, Any]]:
    """The data of ``user``'s email app notification ``notification_id`` (None: not theirs, or not an email's)."""
    row = _notification_row(user, notification_id, email=True)
    return email_data(dict(row)) if row else None


def notification_history(user: User, since: datetime.datetime) -> List[PastEvent]:
    """``user``'s notifications (not email apps') since ``since``, oldest first."""
    return _history(user, since, email=False)


def email_history(user: User, since: datetime.datetime) -> List[PastEvent]:
    """``user``'s email apps' notifications since ``since``, oldest first."""
    return _history(user, since, email=True)


# --- Calls ------------------------------------------------------------------------------


def _json(raw: Any, default: Any) -> Any:
    try:
        v = json.loads(raw) if isinstance(raw, str) and raw else raw
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def call_data(user: Optional[User], row: Mapping[str, Any]) -> Dict[str, Any]:
    """``phone.call.ended``'s data of ``user``'s ``phone_calls`` row: who (the person
    when the people add-on knows them), labels, action items, amounts mentioned, project."""
    caller, receiver = (row.get("caller") or "").strip(), (row.get("receiver") or "").strip()
    direction = row.get("direction") or ""
    if direction not in ("incoming", "outgoing"):
        direction = "outgoing" if caller == "Me" else "incoming"
    person = receiver if caller == "Me" else (caller or "Unknown")
    analysis = _json(row.get("analysis"), {})
    who = parties.party(user, person, row.get("phone_number") or "", row.get("person_id") or "")
    items = [{"text": it.get("text") or "", "owner": it.get("owner") or "", "kind": it.get("kind") or "",
              "due_date": it.get("due_date")} for it in analysis.get("action_items") or [] if isinstance(it, dict)]
    amounts = [a for a in (ils_amount(f.get("text")) for f in analysis.get("key_facts") or []
                           if isinstance(f, dict) and f.get("kind") == "money") if a is not None]
    return {"call_id": row.get("id") or "", "person": person, "person_id": who.person_id, "direction": direction,
            "duration_s": int(row.get("duration_seconds") or 0), "title": row.get("title") or "",
            "summary": row.get("summary") or "", "labels": _json(row.get("labels"), []), "action_items": items,
            "amounts": amounts, "project_id": row.get("project_id") or ""}


def announce_call(user: User, call_id: str) -> bool:
    """Emit ``phone.call.ended`` for ``user``'s call ``call_id``; False when it is not theirs."""
    with connection() as conn:
        row = conn.execute("SELECT * FROM phone_calls WHERE id = ? AND user_id = ?", (call_id, user.id)).fetchone()
    if not row:
        return False
    events.emit("phone.call.ended", user, **call_data(user, dict(row)))
    return True


def call_lookup(user: User, call_id: str) -> Optional[Dict[str, Any]]:
    """The data of ``user``'s call ``call_id`` (None: not theirs)."""
    with connection() as conn:
        row = conn.execute("SELECT * FROM phone_calls WHERE id = ? AND user_id = ?", (call_id, user.id)).fetchone()
    return call_data(user, dict(row)) if row else None


def call_history(user: User, since: datetime.datetime) -> List[PastEvent]:
    """``user``'s analysed calls since ``since``, oldest first."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM phone_calls WHERE user_id = ? AND status = 'ready' AND analysis IS NOT NULL "
                            "AND call_timestamp >= ?", (user.id, _from(since)[:10])).fetchall()
    out: List[PastEvent] = []
    for row in rows:
        when = _parse(row["call_timestamp"])
        if when is not None and when >= since:
            out.append((when, call_data(user, dict(row))))
    out.sort(key=lambda item: item[0])
    return out


def missed_call_history(user: User, since: datetime.datetime) -> List[PastEvent]:
    """``user``'s missed calls (their missed-call notifications) since ``since``, oldest first."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM notifications WHERE user_id = ? AND android_category = ? AND posted_at >= ? "
                            "ORDER BY posted_at", (user.id, parties.MISSED_CALL, _from(since))).fetchall()
    out: List[PastEvent] = []
    for row in rows:
        when = _parse(row["posted_at"])
        if when is not None and when >= since:
            out.append((when, missed_call_data(user, dict(row))))
    return out


def _loop_history(user: User, since: datetime.datetime, column: str) -> List[PastEvent]:
    with connection() as conn:
        rows = conn.execute(f"SELECT * FROM phone_loops WHERE user_id = ? AND {column} IS NOT NULL AND {column} >= ? "
                            f"AND shown_at IS NOT NULL ORDER BY {column}",
                            (user.id, since.astimezone(datetime.timezone.utc).isoformat(timespec="seconds"))).fetchall()
    out: List[PastEvent] = []
    for row in rows:
        when = _parse(row[column])
        if when is not None and when >= since:
            out.append((when, loops.event_data(dict(row))))
    return out


def loop_opened_history(user: User, since: datetime.datetime) -> List[PastEvent]:
    """``user``'s open loops by when they showed, since ``since``."""
    return _loop_history(user, since, "shown_at")


def loop_closed_history(user: User, since: datetime.datetime) -> List[PastEvent]:
    """``user``'s loops by when they were closed (done or dismissed), since ``since``."""
    return [e for e in _loop_history(user, since, "closed_at") if e[1]["state"] in ("done", "dismissed")]


_LOOP_DATA = {"loop_id": "the loop's id (GET /api/loops)",
              "direction": "waiting_on_me (the user owes it) | waiting_on_them (someone owes the user)",
              "source": "notification | chat | call | missed_call",
              "person": "the other side (a name or number)",
              "person_id": "their id in the people add-on, empty when unknown",
              "title": "what is owed (\"Reply to Gal\", \"Call back Maya\", \"Send the quote\")",
              "deadline": "YYYY-MM-DD or YYYY-MM-DD HH:MM, empty without one",
              "state": "open | done | dismissed",
              "closed_by": "you | reply | call | expired (closed only; empty when opened)"}


PHONE_EVENTS = (
    EventType("phone.notification.received",
              "A new notification on the user's phone (chats, SMS, banks, apps; not email apps).",
              {"notification_id": "the Inbox notification's id",
               "app": "the app's name (\"WhatsApp\")",
               "sender": "who sent it, for chats (else empty)",
               "conversation": "the chat or group it is in (else empty)",
               "is_group": "true for a group chat",
               "chat_kind": "person (a private chat) | group, empty for a notification that is no chat's",
               "title": "the notification's title",
               "text": "its text",
               "category": "the Inbox's category once sorted; empty when emitted (sorting runs after)",
               "priority": "0 (noise) to 4 (urgent) once sorted; null when emitted",
               "amount": "the first amount in shekels in the title or text (ILS, positive), else null"},
              history=notification_history, lookup=notification_lookup),
    EventType("phone.email.received", "A new email, from the Gmail or Outlook app's notification on the phone "
                                         "(no recipients; the sender as the notification shows it): prefer "
                                         "gmail.email.received when the user has the gmail add-on.",
              {"notification_id": "the Inbox notification's id",
               "account": "Gmail | Outlook",
               "from": "the sender as the notification shows it (a name or an address)",
               "subject": "the subject",
               "text": "the start of the body the notification shows (may be empty)",
               "amount": "the first amount in shekels in the subject or text (ILS, positive), else null"},
              history=email_history, lookup=email_lookup),
    EventType("phone.call.ended", "A recorded phone call was transcribed and analysed.",
              {"call_id": "the call's id",
               "person": "the other side (a name or number)",
               "person_id": "their id in the people add-on, empty when unknown",
               "direction": "incoming | outgoing",
               "duration_s": "length in seconds",
               "title": "a short title of what it was about",
               "summary": "a summary of the call",
               "labels": "the call's labels (ids such as \"money\", \"health\", \"home\")",
               "action_items": "what was agreed: [{text, owner: me | them | both, kind: task | event | info | reply, "
                               "due_date}]",
               "amounts": "amounts in shekels mentioned in the call (ILS, positive numbers), [] when none",
               "project_id": "the project the call belongs to, empty when none"},
              history=call_history, lookup=call_lookup),
    EventType("phone.call.missed", "A missed call on the user's phone (the dialer's or a chat app's missed-call "
                                   "notification).",
              {"notification_id": "the Inbox notification's id",
               "app": "the app that showed it (the phone's dialer, WhatsApp…)",
               "person": "the caller as shown (a name or number)",
               "person_id": "their id in the people add-on, empty when unknown",
               "number": "the caller's number's last 9 digits, empty when the notification shows none"},
              history=missed_call_history),
    EventType("phone.loop.opened", "An open loop showed: something waits on the user (a question unanswered for two "
                                   "hours, a missed call not called back, an answer they owe) or on someone else "
                                   "(what the other side of a call took on).",
              _LOOP_DATA, history=loop_opened_history),
    EventType("phone.loop.closed", "An open loop was closed: done by the user, by their reply or a call with that "
                                   "person, dismissed, or expired.",
              _LOOP_DATA, history=loop_closed_history),
)
