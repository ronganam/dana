"""Announcing urgent notifications on their user's phone, re-nudging until
seen, and staying quiet when an alert would not help.

Urgent ones (and every one from an app / sender with the ``alert`` rule) are
pushed once each to the user's phone (full-screen alert or a plain
notification, ``NOTIFICATION_ALERT_STYLE``), at most
``NOTIFICATION_ESCALATIONS_PER_HOUR`` per user. The re-nudge loop sends the
alert again at ``NOTIFICATION_RENUDGE_MINUTES`` while the user hasn't seen it,
once per user with ``phone``. Never escalated:

- a bot, a channel or a work tool in a chat, however urgent it sounds (:func:`takes_over`): it stays the app's own
  notification. A person who needs the user, and what is missed within minutes (the door, an alarm), take the screen;
- what the phone already rings: an alarm, a call, a reminder or calendar
  event (Android's notification category, :data:`RINGS`);
- a **kind** (app + the triage's category) whose alerts the user keeps
  ignoring: after :data:`STOP_AFTER` ignored alerts in :data:`RECORD_DAYS`
  days and none seen, Dana stops alerting for it (``notification_alert_kinds``,
  state ``stopped``) and says so in the user's choices, where "Alert again"
  (state ``alerting``) brings it back for good (:func:`set_kind`). Seen = the
  alert screen's Open / Ask Dana / Got it or the notification opened;
  ignored = not seen an hour after the alert. The ``alert`` rule always alerts;
- into a long screen-off stretch at night (``core.wake.presence``: asleep),
  unless it is urgent enough to wake for (:func:`wakes_for`): an app in
  ``NOTIFICATION_URGENT_APPS`` (on-call pages), the user's ``alert`` rule, or a
  person in a chat with the user saying it is urgent. Re-nudges wait the same way.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

from core import clock, undo, wake
from core.db import get_db_connection
from core.users import User
from addons.phone import push
from addons.phone.config import for_each_user
from addons.phone.notifications import rules, triage
from addons.phone.notifications.values import (ALERT_STYLE, ESCALATE, ESCALATION_PREFIX, ESCALATIONS_PER_HOUR,
                                                     RENUDGE_MINUTES, utc_now_iso)

logger = logging.getLogger(__name__)

# user id → times of the escalations sent in the last hour (the rate limit is per user).
_escalations: Dict[str, List[float]] = {}

# Android notification categories the phone already rings or shows full screen.
RINGS = ("alarm", "call", "reminder", "event")
STOP_AFTER = int(os.getenv("NOTIFICATION_ALERT_STOP_AFTER", "5"))
RECORD_DAYS = 30
# An alert not seen this long after it was sent counts as ignored.
IGNORED_AFTER_MINUTES = 60
URGENT_APPS = tuple(p.strip() for p in os.getenv("NOTIFICATION_URGENT_APPS", "com.pagerduty.android").split(",")
                    if p.strip())
KIND_STATES = ("stopped", "alerting")


def alert_data(n: Dict[str, Any], attempt: int = 1) -> Dict[str, Any]:
    """The phone's full-screen alert (``alert`` push event)."""
    return {
        "notification_id": n.get("id"), "key": n.get("device_key"), "package": n.get("package"),
        "app": n.get("app_name"), "title": (n.get("title") or "")[:200], "text": (n.get("text") or "")[:600],
        "priority": n.get("priority") or "urgent",
        "emoji": triage.CATEGORY_EMOJI.get(n.get("category") or "", "🔔"),
        "attempt": attempt,
    }


async def _alert_screen(user: User, n: Dict[str, Any], attempt: int = 1) -> bool:
    """Open the full-screen alert on ``user``'s phone (direct push)."""
    return await push.send(user, "alert", alert_data(n, attempt))


def _tri(n: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return json.loads(n.get("triage") or "{}") or {}
    except (TypeError, ValueError):
        return {}


def rings(n: Dict[str, Any]) -> bool:
    """Whether the phone already rings for ``n`` (an alarm, a call, a reminder or calendar event)."""
    return (n.get("android_category") or "") in RINGS


def wakes_for(n: Dict[str, Any]) -> bool:
    """Whether ``n`` is urgent enough to wake the user for: an app in
    ``NOTIFICATION_URGENT_APPS``, their ``alert`` rule, or a person in a chat
    with them saying it is urgent (the triage's ``urgent_request``)."""
    tri = _tri(n)
    if n.get("package") in URGENT_APPS or tri.get("rule") == "alert":
        return True
    try:
        return float(tri.get("urgent_request") or 0) >= triage.YES and float(tri.get("from_person") or 0) >= triage.YES
    except (TypeError, ValueError):
        return False


# Where people and bots write alike: only a person takes the screen from there.
CHATS = ("work", "personal_message")


def takes_over(user: User, n: Dict[str, Any]) -> bool:
    """Whether an urgent ``n`` may take ``user``'s whole screen: always from an app in ``NOTIFICATION_URGENT_APPS`` or one
    they marked important or ``alert``; from a chat or a work tool only when a person wrote it, or when they asked for
    this kind's alerts ("Alert again")."""
    tri = _tri(n)
    if n.get("package") in URGENT_APPS or tri.get("rule") in ("alert", "important"):
        return True
    try:
        if (n.get("category") or "other") not in CHATS or float(tri.get("from_person") or 0) >= triage.YES:
            return True
    except (TypeError, ValueError):
        pass
    with get_db_connection() as conn:
        chosen = _kind_row(conn, user, *_kind(n))
    return bool(chosen and chosen["state"] == "alerting")


def _kind(n: Dict[str, Any]) -> tuple:
    return n.get("package") or "", n.get("category") or "other"


def _kind_row(conn: sqlite3.Connection, user: User, package: str, category: str) -> Optional[Dict[str, Any]]:
    r = conn.execute("SELECT * FROM notification_alert_kinds WHERE user_id = ? AND package = ? AND category = ?",
                     (user.id, package, category)).fetchone()
    return dict(r) if r else None


def track_record(conn: sqlite3.Connection, user: User, package: str, category: str,
                 since: Optional[str] = None) -> Dict[str, int]:
    """How ``user`` met the alerts of one kind in the last :data:`RECORD_DAYS` days
    (after ``since``, an ISO time, when given): ``{seen, ignored}``."""
    now = clock.now()
    start = (now - datetime.timedelta(days=RECORD_DAYS)).isoformat(timespec="seconds")
    if since and since > start:
        start = since
    ignored_before = (now - datetime.timedelta(minutes=IGNORED_AFTER_MINUTES)).isoformat(timespec="seconds")
    r = conn.execute(
        "SELECT SUM(seen_at IS NOT NULL OR removed_reason = 'opened') AS seen, "
        "SUM(seen_at IS NULL AND COALESCE(removed_reason, '') != 'opened' AND escalated_at < ?) AS ignored "
        "FROM notifications WHERE user_id = ? AND package = ? AND COALESCE(category, 'other') = ? "
        "AND escalated_at IS NOT NULL AND escalated_at >= ?",
        (ignored_before, user.id, package, category, start)).fetchone()
    return {"seen": int(r["seen"] or 0), "ignored": int(r["ignored"] or 0)}


def kind_allowed(user: User, n: Dict[str, Any]) -> bool:
    """Whether ``n``'s kind may still alert ``user``: not stopped, and not ignored
    :data:`STOP_AFTER` times with none seen (then it is stopped here, visibly).
    The ``alert`` rule always may; so may a kind the user turned back on."""
    if _tri(n).get("rule") == "alert":
        return True
    package, category = _kind(n)
    with get_db_connection() as conn:
        row = _kind_row(conn, user, package, category)
        if row:
            return row["state"] == "alerting"
        rec = track_record(conn, user, package, category)
        if rec["seen"] or rec["ignored"] < STOP_AFTER:
            return True
        conn.execute("INSERT OR IGNORE INTO notification_alert_kinds (user_id, package, category, state, ignored, "
                     "changed_at) VALUES (?, ?, ?, 'stopped', ?, ?)",
                     (user.id, package, category, rec["ignored"], clock.now().isoformat(timespec="seconds")))
        conn.commit()
    logger.info(f"Escalation: stopped alerting user {user.id} for {package} / {category} "
                f"({rec['ignored']} ignored, none seen)")
    return False


def _label(app: str, category: str) -> str:
    return f"{app} ({category.replace('_', ' ')})" if category and category != "other" else app


def kinds(user: User) -> List[Dict[str, Any]]:
    """``user``'s alert choices, newest first: ``{package, app, category, state,
    ignored, changed_at, message}`` (stopped by Dana, or alerting again by them)."""
    with get_db_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT package, category, state, ignored, changed_at FROM notification_alert_kinds WHERE user_id = ? "
            "ORDER BY changed_at DESC", (user.id,)).fetchall()]
        for r in rows:
            r["app"] = rules.app_name(conn, user, r["package"])
    for r in rows:
        what = _label(r["app"], r["category"])
        r["message"] = (f"Dana stopped alerting for {what}: you didn't open the last {r['ignored']}"
                        if r["state"] == "stopped" else f"{what} alerts you again")
    return rows


def set_kind(user: User, package: str, category: str, state: str) -> Dict[str, Any]:
    """Set ``user``'s choice for a kind of alert: ``alerting`` (alert again; its
    record starts over and Dana won't stop it again) or ``stopped``. Returns
    ``{package, category, state, message, undo_id}``.

    Raises:
        ValueError: no package, or an unknown state.
    """
    package, category = (package or "").strip()[:200], (category or "").strip()[:60] or "other"
    if not package:
        raise ValueError("package is required")
    if state not in KIND_STATES:
        raise ValueError("state must be stopped or alerting")
    with get_db_connection() as conn:
        before = _kind_row(conn, user, package, category)
        rec = track_record(conn, user, package, category)
        conn.execute("INSERT INTO notification_alert_kinds (user_id, package, category, state, ignored, changed_at) "
                     "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(user_id, package, category) DO UPDATE SET "
                     "state = excluded.state, ignored = excluded.ignored, changed_at = excluded.changed_at",
                     (user.id, package, category, state, rec["ignored"], clock.now().isoformat(timespec="seconds")))
        conn.commit()
        what = _label(rules.app_name(conn, user, package), category)
    message = f"{what} alerts you again" if state == "alerting" else f"Dana won't alert you for {what}"

    def _undo() -> None:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM notification_alert_kinds WHERE user_id = ? AND package = ? AND category = ?",
                         (user.id, package, category))
            if before:
                conn.execute("INSERT INTO notification_alert_kinds (user_id, package, category, state, ignored, "
                             "changed_at) VALUES (?, ?, ?, ?, ?, ?)",
                             (user.id, package, category, before["state"], before["ignored"], before["changed_at"]))
            conn.commit()
    return {"package": package, "category": category, "state": state, "message": message,
            "undo_id": undo.record(message, _undo, source="notifications.alerts")}


async def escalate(user: User, n: Dict[str, Any]) -> bool:
    """Push ``user``'s urgent notification (or one from an "alert" app) to
    their phone's full-screen alert once (rate limited per user), unless the
    phone already rings for it, it is a bot in a chat (:func:`takes_over`), its kind is stopped, or they are asleep and
    it can't wait (:func:`wakes_for`)."""
    if not ESCALATE or n.get("escalated_at") or rings(n) or not takes_over(user, n):
        return False
    if not kind_allowed(user, n):
        return False
    if not wakes_for(n) and (await wake.presence(user)).asleep:
        logger.info(f"Escalation of {n['id']} skipped: user {user.id} is asleep and it can wait")
        return False
    now = time.time()
    sent = _escalations.setdefault(user.id, [])
    sent[:] = [t for t in sent if now - t < 3600]
    if len(sent) >= ESCALATIONS_PER_HOUR:
        logger.info(f"Escalation of {n['id']} skipped: hourly limit reached")
        return False
    if ALERT_STYLE == "screen":
        ok = await _alert_screen(user, n)
    else:
        title = f"{ESCALATION_PREFIX} {n.get('app_name')}"
        body = " — ".join(x for x in (n.get("title"), n.get("text")) if x)[:300]
        ok = await push.notify(user, title, body, tag=f"dana_notif_{n['id']}", channel="important")
    if ok:
        sent.append(now)
        with get_db_connection() as conn:
            conn.execute("UPDATE notifications SET escalated_at = ? WHERE id = ? AND user_id = ?",
                         (clock.now().isoformat(timespec="seconds"), n["id"], user.id))
            conn.commit()
    return ok


def _unseen_latest(conn: sqlite3.Connection, user: User, n: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The notification to nudge about, or None once the user has seen it.

    Seen = opened / swiped / dismissed / snoozed, marked seen from the alert
    screen, or gone from the shade because its app cleared it (they read the
    chat, maybe on another device). A newer message in the same chat replaces
    the escalated row; the nudge then shows the newest text.
    """
    if n.get("seen_at"):
        return None
    if n.get("device_key"):
        row = conn.execute(
            "SELECT * FROM notifications WHERE device_key = ? AND package = ? AND posted_at >= ? AND user_id = ? "
            "ORDER BY posted_at DESC LIMIT 1", (n["device_key"], n["package"], n["posted_at"], user.id)).fetchone()
    else:
        row = conn.execute("SELECT * FROM notifications WHERE id = ? AND user_id = ?", (n["id"], user.id)).fetchone()
    latest = dict(row) if row else None
    if not latest or latest["status"] != "active" or latest.get("removed_at") or latest.get("seen_at"):
        return None
    if (latest.get("snoozed_until") or "") > utc_now_iso():
        return None
    return latest


async def renudge_due(user: User, now: Optional[datetime.datetime] = None) -> int:
    """Re-send the alert for ``user``'s escalated notifications they haven't seen yet."""
    if not ESCALATE or not RENUDGE_MINUTES:
        return 0
    now = now or clock.now()
    horizon = (now - datetime.timedelta(minutes=max(RENUDGE_MINUTES) + 30)).isoformat(timespec="seconds")
    sent = 0
    asleep: Optional[bool] = None
    with get_db_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? AND escalated_at IS NOT NULL AND escalated_at >= ? "
            "AND COALESCE(nudges, 0) < ?", (user.id, horizon, len(RENUDGE_MINUTES))).fetchall()]
    for n in rows:
        done = int(n.get("nudges") or 0)
        try:
            first = datetime.datetime.fromisoformat(n["escalated_at"])
        except (TypeError, ValueError):
            continue
        if first.tzinfo is None:
            first = first.replace(tzinfo=now.tzinfo)
        if now < first + datetime.timedelta(minutes=RENUDGE_MINUTES[done]):
            continue
        if not wakes_for(n):
            if asleep is None:
                asleep = (await wake.presence(user)).asleep
            if asleep:
                continue  # waits while they sleep (until the horizon passes)
        with get_db_connection() as conn:
            target = _unseen_latest(conn, user, n)
            if target is None:
                # scoped: ids from the user's notifications (query above)
                conn.execute("UPDATE notifications SET nudges = ? WHERE id = ?", (len(RENUDGE_MINUTES), n["id"]))
                conn.commit()
                continue
            # scoped: ids from the user's notifications (query above)
            conn.execute("UPDATE notifications SET nudges = ? WHERE id = ?", (done + 1, n["id"]))
            conn.commit()
        target = {**target, "id": n["id"] if target["id"] == n["id"] else target["id"],
                  "priority": n.get("priority") or "urgent", "category": target.get("category") or n.get("category")}
        if ALERT_STYLE == "screen":
            ok = await _alert_screen(user, target, attempt=done + 2)
        else:
            body = " — ".join(x for x in (target.get("title"), target.get("text")) if x)[:300]
            ok = await push.notify(user, f"{ESCALATION_PREFIX} {target.get('app_name')} (still waiting)", body,
                                   tag=f"dana_notif_{n['id']}", channel="important")
        logger.info(f"Re-nudged {n['id']} (#{done + 1}): {'sent' if ok else 'failed'}")
        sent += int(ok)
    return sent
