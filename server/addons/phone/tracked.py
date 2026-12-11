"""Notifications tracked on a reminder (docs/notifications.md, "Tracked on a reminder").

What arrives about something already on the user's reminders belongs to that
reminder, not to "Needs you" once more. After triage, an eligible
notification is offered to whichever add-on provides ``task_evidence`` (the
tasks add-on: it asks the model which open task the notification is about,
and may close the task or ask "Done?"; docs/tasks-and-triggers.md, "Noticing
it is done"). Without such an add-on nothing happens. On an answer:

- the row keeps the task in its ``triage`` JSON (``task``: ``{id, title,
  state}``; the API shows it, and ``notification_why`` says "On your
  reminders: …");
- a needs-you row that is not a person waiting for an answer
  (``from_person`` < :data:`PERSON_WAITING`) and that the user did not sort by
  hand moves to ``normal`` (``task.from_bucket`` keeps where it was, so a rule
  change does not put it back: ``buckets.reapply_rule``);
- a row whose notification showed the task done is dismissed with it.

A new task (``tasks.task.created``) gets the needs-you notifications of the
last :data:`CREATED_LOOKBACK_HOURS` checked against it alone; a completed one
(``tasks.task.completed``) takes with it the active notifications tracked on
it (dismissed as the Inbox dismisses, so the phone's shade is cleared and
they are in the Dismissed view) and the pending suggestions about it
(``result_ref`` ``known:done:<task id>``, restorable).
"""
from __future__ import annotations

import datetime
import json
import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence

from core import clock
from core.addons import registry
from core.db import get_db_connection
from core.users import User
from addons.phone.notifications import shade
from addons.phone.notifications.triage import YES
from addons.phone.notifications.values import age_seconds, row, triage_of

logger = logging.getLogger(__name__)

PROVIDER = "task_evidence"
# Only notifications posted this recently are offered after triage.
MAX_AGE_HOURS = 12
# A new task looks at the needs-you notifications of this long.
CREATED_LOOKBACK_HOURS = 48
CREATED_MAX = 30
# from_person at or above this: a person is waiting for an answer, it stays in Needs you.
PERSON_WAITING = 0.7
# Feeds, promotions and news are never about a reminder.
SKIP_CATEGORIES = ("promotion", "social_media", "news")
SOURCES = ("phone", "whatsapp")
# Where a WhatsApp burst's context starts (notifications/whatsapp.py): only the new messages count.
CONTEXT_MARK = "\n\n--- Earlier in this chat"
TEXT_CHARS = 600


def eligible(n: Mapping[str, Any], max_age_hours: float = MAX_AGE_HOURS) -> bool:
    """Whether a triaged notification may be about a reminder: not noise, not a feed, promotion
    or news, not a group chat unless the user wrote it, not what another person wrote in a chat, recent, the phone's or a WhatsApp burst."""
    tri = triage_of(n)
    if n.get("triage_status") != "done" or (n.get("bucket") or "normal") == "dismiss":
        return False
    if (n.get("category") or "") in SKIP_CATEGORIES or (n.get("source") or "phone") not in SOURCES:
        return False
    if n.get("is_group") and _signal(tri, "owner_wrote_it") < YES:
        return False
    if writer(n) == "person":
        return False  # another person's chat message is an open loop's business, and too loose a match for a task
    return age_seconds(n.get("posted_at")) <= max_age_hours * 3600


def _signal(tri: Mapping[str, Any], name: str) -> float:
    try:
        return float(tri.get(name))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.5  # not asked / not answered: unsettled


def item(n: Mapping[str, Any]) -> Dict[str, Any]:
    """A notification as the ``task_evidence`` provider takes it: the app, who or what it is
    from and its new text (a WhatsApp burst's earlier messages left out)."""
    app = (n.get("app_name") or n.get("package") or "An app").strip()
    who = (n.get("sender") or "").strip()
    title = (n.get("title") or "").strip()
    body = (n.get("text") or "").split(CONTEXT_MARK)[0].strip()
    head = " · ".join(x for x in dict.fromkeys((app, who or title)) if x)
    if who and title and title not in (who, app) and title not in body:
        body = f"{title}\n{body}"
    return {"key": n["id"], "text": f"{head}: {body or title}"[:TEXT_CHARS], "source": f"{app} notification",
            "at": str(n.get("posted_at") or ""), "ref_type": "notification", "ref_id": n["id"], "by": writer(n)}


def writer(n: Mapping[str, Any]) -> str:
    """Who wrote a notification, as the ``task_evidence`` provider takes it (``by``): ``you`` (the
    triage says the user wrote it), ``person`` (someone else, or a chat the triage did not settle)
    or ``app`` (an app or a service)."""
    tri = triage_of(n)
    if _signal(tri, "owner_wrote_it") >= PERSON_WAITING:
        return "you"
    person = _signal(tri, "from_person")
    chat = bool((n.get("sender") or "").strip()) or (n.get("source") or "phone") == "whatsapp"
    return "person" if person >= PERSON_WAITING or (chat and person >= 0.3) else "app"


async def _ask(user: User, rows: Sequence[Mapping[str, Any]], only_task: Optional[str] = None) -> int:
    """Offer ``rows`` to ``user``'s ``task_evidence`` provider and act on its answers. Returns how
    many are now tracked on a reminder. Never raises."""
    hook = registry.provider(PROVIDER, user)
    if hook is None or not rows:
        return 0
    try:
        outcomes = await hook.func(user, [item(n) for n in rows], only_task=only_task)
    except Exception as e:
        logger.warning(f"Checking {len(rows)} notification(s) of user {user.id} against their reminders failed: {e}",
                       exc_info=True)
        return 0
    n = 0
    for r in rows:
        outcome = (outcomes or {}).get(r["id"])
        if isinstance(outcome, dict) and outcome.get("task_id"):
            try:
                track(user, r["id"], outcome)
                n += 1
            except Exception as e:
                logger.warning(f"Tracking notification {r['id']} on a reminder failed: {e}", exc_info=True)
    return n


async def after_triage(user: User, ids: Sequence[str]) -> int:
    """``user``'s freshly triaged notifications ``ids``: those that may be about a reminder are
    checked in one call. Returns how many are now tracked on one."""
    if registry.provider(PROVIDER, user) is None:
        return 0
    with get_db_connection() as conn:
        rows = [n for n in (row(conn, user, nid) for nid in dict.fromkeys(ids)) if n and eligible(n)]
    return await _ask(user, [n for n in rows if not triage_of(n).get("task")])


async def on_task_created(user: User, task_id: str) -> int:
    """A task of ``user``'s was made: their needs-you notifications of the last
    :data:`CREATED_LOOKBACK_HOURS` (not the one it came from, not those already on a reminder)
    are checked against it alone. Returns how many are now tracked on it."""
    if not task_id or registry.provider(PROVIDER, user) is None:
        return 0
    since = (clock.now() - datetime.timedelta(hours=CREATED_LOOKBACK_HOURS)).isoformat(timespec="seconds")
    with get_db_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? AND status = 'active' AND bucket = 'needs_you' "
            "AND source IN ('phone', 'whatsapp') AND posted_at >= ? AND id NOT IN "
            "(SELECT ref_id FROM task_links WHERE task_id = ? AND ref_type = 'notification') "
            "ORDER BY posted_at DESC LIMIT ?", (user.id, since, task_id, CREATED_MAX))]
    rows = [n for n in rows if eligible(n, CREATED_LOOKBACK_HOURS) and not triage_of(n).get("task")]
    return await _ask(user, rows, only_task=task_id)


def track(user: User, nid: str, outcome: Mapping[str, Any]) -> None:
    """Keep the task ``outcome`` names on ``user``'s notification ``nid``; move it out of Needs
    you unless a person waits for an answer or the user sorted it by hand; dismiss it when it
    showed the task done."""
    with get_db_connection() as conn:
        n = row(conn, user, nid)
        if not n:
            return
        tri = triage_of(n)
        task: Dict[str, Any] = {"id": str(outcome["task_id"]), "title": str(outcome.get("title") or ""),
                                "state": str(outcome.get("state") or "")}
        bucket, priority = n.get("bucket") or "normal", n.get("priority") or "normal"
        if bucket == "needs_you" and _signal(tri, "from_person") < PERSON_WAITING and not tri.get("user_bucket"):
            task["from_bucket"] = bucket
            bucket = "normal"
            priority = "normal" if priority in ("important", "urgent") else priority
        tri["task"] = task
        conn.execute("UPDATE notifications SET triage = ?, bucket = ?, priority = ?, updated_at = CURRENT_TIMESTAMP "
                     "WHERE id = ? AND user_id = ?", (json.dumps(tri, ensure_ascii=False), bucket, priority, nid, user.id))
        conn.commit()
    if task["state"] == "completed" and n.get("status") == "active":
        shade.set_status(user, [nid], "dismissed")


def on_task_completed(user: User, task_id: str) -> Dict[str, List[str]]:
    """A task of ``user``'s is done: the active notifications tracked on it are dismissed (as the
    Inbox dismisses: the phone clears them from its shade, the Dismissed view restores them) and
    the pending suggestions about it go to the dismissed list (``known:done:<task id>``).
    Returns the ids of both (``notifications``, ``suggestions``)."""
    if not task_id:
        return {"notifications": [], "suggestions": []}
    with get_db_connection() as conn:
        notes = [r["id"] for r in conn.execute(
            "SELECT id FROM notifications WHERE user_id = ? AND status = 'active' AND "
            "(CASE WHEN json_valid(triage) THEN json_extract(triage, '$.task.id') END = ? OR id IN "
            "(SELECT ref_id FROM task_links WHERE task_id = ? AND ref_type = 'notification'))",
            (user.id, task_id, task_id))]
        suggestions = []
        for r in conn.execute("SELECT id, kind, payload FROM call_suggestions WHERE user_id = ? AND status = 'pending' "
                              "AND kind IN ('task', 'event', 'task_update')", (user.id,)).fetchall():
            try:
                p = json.loads(r["payload"] or "{}")
            except ValueError:
                continue
            points = p.get("points_at") if isinstance(p.get("points_at"), dict) else {}
            if (r["kind"] == "task_update" and p.get("task_id") == task_id) or \
                    (points.get("id") == task_id and (points.get("type") or "task") == "task"):
                suggestions.append(r["id"])
        resolved = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        for sid in suggestions:
            conn.execute("UPDATE call_suggestions SET status = 'dismissed', result_ref = ?, resolved_at = ? "
                         "WHERE id = ? AND user_id = ? AND status = 'pending'",
                         (f"known:done:{task_id}", resolved, sid, user.id))
        conn.commit()
    if notes:
        shade.set_status(user, notes, "dismissed")
    if notes or suggestions:
        logger.info(f"Task {task_id} of user {user.id} is done: {len(notes)} notification(s) and "
                    f"{len(suggestions)} suggestion(s) about it cleared")
    return {"notifications": notes, "suggestions": suggestions}
