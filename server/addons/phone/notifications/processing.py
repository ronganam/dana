"""Processing a user's new notifications: triage → open loops → escalation.

:func:`schedule` first hands the new ids to the other addons' observers
(``phone.notification.ingested``, e.g. money's payment signals), then queues
them for triage. Each user has one queue; a worker takes up to the judge's
batch size (:mod:`.judges`: the LLM, or TypeSafe) at a time, at most
``CONCURRENCY`` batches at once across users, so notifications that arrive
while a call is running go together in the next one. :func:`process_batch`
(run as the user) asks the judge, then :func:`triage.decide` →
``category``, ``priority``, ``bucket``. A notification the judge did not
answer stays ``triage_status='pending'`` (``bucket='normal'``, never a guessed
answer) with its attempts counted in ``triage``; :func:`retry_pending` tries
it again later, and after :data:`MAX_ATTEMPTS` it is ``failed``. A
question left unanswered and a missed call become open loops
(addons/phone/loops.py, :func:`loops.on_notification` after triage). No
reminder is suggested out of a single notification: what is worth doing about
them is seen with everything else by the looks (docs/looks.md). Urgent ones are announced on the user's phone
(:mod:`.escalation`).
Beside these follow-ups, the batch is checked against the user's open
reminders (addons/phone/tracked.py): a notification about one is kept on it
instead of in Needs you.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from core import budget, clock, events, user_profile, users
from core.db import connection
from core.users import User
from addons.phone import draft_block, found_chat, loops, tracked
from addons.phone.notifications import escalation, judges, rules, triage
from addons.phone.notifications import whatsapp as notif_whatsapp
from addons.phone.notifications.values import BUCKETS, CONCURRENCY, ESCALATE_MAX_AGE_SECONDS, age_seconds, row, triage_of

logger = logging.getLogger(__name__)

# A notification the judge did not answer this many times is marked failed.
MAX_ATTEMPTS = 3
# retry_pending leaves alone what was tried less than this long ago.
RETRY_AFTER_SECONDS = 120

_sem: Optional[asyncio.Semaphore] = None
_scheduled: Set[str] = set()
_tasks: Set[asyncio.Task] = set()
_queues: Dict[str, Dict[str, None]] = {}   # user id → ids waiting for triage, in order
_workers: Dict[str, asyncio.Task] = {}     # user id → the task draining their queue


def _semaphore() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(CONCURRENCY)
    return _sem


def _start(user: User, coro) -> Optional[asyncio.Task]:
    """Run ``coro`` in the background as ``user`` (None without a running loop)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return None
    with users.acting_as(user):  # the task copies the context: it runs as the user
        t = loop.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return t


def schedule(user: User, ids: Iterable[str]) -> int:
    """Emit ``phone.notification.ingested`` for other addons (e.g. money's
    payment signals), then queue background triage. Returns how many were queued."""
    ids = [i for i in dict.fromkeys(ids or []) if isinstance(i, str) and i]
    if ids:
        events.emit("phone.notification.ingested", user, ids=ids)
    return _enqueue(user, ids)


def queue(user: User, ids: Iterable[str]) -> int:
    """Queue ``user``'s ``ids`` for triage without telling other addons (rows that are not
    the phone's own notifications, e.g. WhatsApp bursts from WAHA). Returns how many."""
    return _enqueue(user, [i for i in dict.fromkeys(ids or []) if isinstance(i, str) and i])


def _enqueue(user: User, ids: Sequence[str]) -> int:
    """Queue ``user``'s ``ids`` for triage (those not already queued or running)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return 0
    queue = _queues.setdefault(user.id, {})
    n = 0
    for nid in ids:
        if nid in _scheduled:
            continue
        _scheduled.add(nid)
        queue[nid] = None
        n += 1
    worker = _workers.get(user.id)
    if queue and (worker is None or worker.done() or worker.get_loop() is not loop):
        started = _start(user, _drain(user))
        if started is not None:
            _workers[user.id] = started
    return n


async def _drain(user: User) -> None:
    """Hand ``user``'s queue to the judge a batch at a time, waiting for a free slot
    before taking each batch (so what arrives meanwhile joins it)."""
    queue = _queues.get(user.id)
    while queue:
        await _semaphore().acquire()
        chunk = list(queue)[:judges.judge().batch_size]
        if not chunk:
            _semaphore().release()
            break
        for nid in chunk:
            del queue[nid]
        if _start(user, _run(user, chunk)) is None:
            _semaphore().release()
            break


async def _run(user: User, ids: List[str]) -> None:
    try:
        await process_batch(user, ids)
    except Exception as e:
        logger.error(f"Notifications {ids} processing failed: {e}", exc_info=True)
    finally:
        _semaphore().release()
        for nid in ids:
            _scheduled.discard(nid)


async def process_notification(user: User, nid: str) -> Optional[Dict[str, Any]]:
    """Triage ``user``'s notification ``nid`` now (as ``user``), then open loops / escalate.
    None when not found or not judged."""
    return (await process_batch(user, [nid])).get(nid)


async def process_batch(user: User, ids: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """Triage ``user``'s notifications ``ids`` (as ``user``; ids that are not theirs are
    skipped), then open loops / escalate. Returns the decision per notification judged."""
    with users.acting_as(user):
        return await _process(user, ids)


async def _process(user: User, ids: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    todo: List[Dict[str, Any]] = []
    with connection() as conn:
        for nid in dict.fromkeys(ids):
            n = row(conn, user, nid)
            if not n:
                continue
            n["_rule"] = rules.rule_for(conn, user, n["package"], n.get("sender") or "",
                                        n.get("conversation") if n.get("is_group") else "")
            n["_low"] = rules.is_low_engagement(rules.engagement(conn, user, n["package"]))
            todo.append(n)

    await found_chat.identify(user, todo)
    decided: Dict[str, Dict[str, Any]] = {}
    for n in [n for n in todo if n["_rule"] == "mute"]:
        decided[n["id"]] = _store(user, n, triage.decide_rule_only("mute"), "skipped", "")
    ask = [n for n in todo if n["_rule"] != "mute"]
    judge = judges.judge()
    if ask and judge.name == "llm" and budget.holds(judges.PURPOSE):
        ask = []  # the monthly budget holds the model: they stay pending, judged once it lets go
    if ask:
        who = user_profile.for_user(user)
        for i in range(0, len(ask), judge.batch_size):
            part = ask[i:i + judge.batch_size]
            error = "not judged"
            try:
                answers = await judge.judge(who, part)
            except triage.TriageError as e:
                answers, error = {}, str(e)
                logger.warning(f"Triage failed for {len(part)} notification(s) of user {user.id}: {e}")
            for n in part:
                if n["id"] in answers:
                    d = _source_rules(n, triage.decide(answers[n["id"]], rule=n["_rule"],
                                                             low_engagement=n["_low"],
                                                             direct=bool(draft_block.chat_of(n)["chat_id"])))
                    decided[n["id"]] = _store(user, n, d, "done", judge.model())
                else:
                    _not_judged(user, n, error)

    # About a reminder already on the list? Asked beside the follow-ups, so an alert never waits for it.
    on_reminders = asyncio.ensure_future(tracked.after_triage(user, list(decided)))
    try:
        _announce_sorted(user, todo, decided)
        for n in todo:
            if n["id"] in decided:
                await _follow_up(user, n["id"], decided[n["id"]])
    finally:
        try:
            await on_reminders
        except Exception as e:
            logger.warning(f"Checking notifications of user {user.id} against their reminders failed: {e}",
                           exc_info=True)
    return decided


def _announce_sorted(user: User, rows: Sequence[Dict[str, Any]], decided: Dict[str, Dict[str, Any]]) -> None:
    """Emit ``phone.notification.sorted`` for other addons (matters): the phone's own notifications that were just
    judged, each with its category (``items``: ``{id, package, app, sender, conversation, title, text, is_group,
    posted_at, category, from_person}``). Not the muted ones, nor the WhatsApp bursts from WAHA, nor
    the phone's WhatsApp while WAHA brings the chats themselves."""
    items = []
    for n in rows:
        d = decided.get(n["id"])
        if d is None or n["_rule"] == "mute" or (n.get("source") or "phone") != "phone" \
                or notif_whatsapp.suppresses(user, n):
            continue
        items.append({"id": n["id"], "package": n.get("package") or "", "app": n.get("app_name") or "",
                      **{k: n.get(k) or "" for k in ("sender", "conversation", "title", "text", "posted_at")},
                      "is_group": bool(n.get("is_group")), "category": d["category"],
                      "from_person": float(d["signals"].get("from_person") or 0)})
    if items:
        events.emit("phone.notification.sorted", user, items=items)


def _source_rules(n: Dict[str, Any], decision: Dict[str, Any]) -> Dict[str, Any]:
    """WhatsApp through WAHA (:mod:`.whatsapp`): its bursts are never announced (the phone's own notification is)."""
    if (n.get("source") or "phone") != "phone":
        return {**decision, "escalate": False}
    return decision


def _store(user: User, n: Dict[str, Any], decision: Dict[str, Any], status: str, model: str) -> Dict[str, Any]:
    """Write ``decision`` on ``user``'s notification ``n``. Where the user sorted it by hand (``buckets.move``) it
    stays, and is not announced. Returns the decision as it is now."""
    with connection() as conn:
        mine = _by_hand(conn, user, n["id"])
        if mine:
            need, high = mine["user_bucket"] == "needs_you", decision["priority"] in ("important", "urgent")
            priority = decision["priority"] if need == high else "important" if need else "normal"  # as move() does
            decision = {**decision, "bucket": mine["user_bucket"], "priority": priority, "escalate": False}
        conn.execute(
            "UPDATE notifications SET triage_status = ?, category = ?, priority = ?, priority_score = ?, bucket = ?, "
            "triage = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
            (status, decision["category"], decision["priority"], decision["priority_score"], decision["bucket"],
             json.dumps({"model": model, "low_engagement": n["_low"], "rule": n["_rule"], **decision["signals"], **mine},
                        ensure_ascii=False), n["id"], user.id))
        conn.commit()
    return decision


def _by_hand(conn: sqlite3.Connection, user: User, nid: str) -> Dict[str, str]:
    """Where the user put the notification by hand, as ``triage`` keeps it (``{}``: they did not)."""
    bucket = triage_of(row(conn, user, nid) or {}).get("user_bucket")
    return {"user_bucket": bucket} if bucket in BUCKETS else {}


def _attempts(n: Dict[str, Any]) -> int:
    """How many times the judge has failed ``n`` so far (kept in ``triage`` while it is unanswered)."""
    if n.get("triage_status") not in ("pending", "failed"):
        return 0
    try:
        return int((json.loads(n.get("triage") or "{}") or {}).get("attempts") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0


def _not_judged(user: User, n: Dict[str, Any], error: str) -> None:
    """``n`` got no answer: pending for a later try, failed after :data:`MAX_ATTEMPTS`."""
    attempts = _attempts(n) + 1
    with connection() as conn:
        conn.execute("UPDATE notifications SET triage_status = ?, triage = ?, updated_at = CURRENT_TIMESTAMP "
                     "WHERE id = ? AND user_id = ?",
                     ("failed" if attempts >= MAX_ATTEMPTS else "pending",
                      json.dumps({"error": error[:300], "attempts": attempts, **_by_hand(conn, user, n["id"])}),
                      n["id"], user.id))
        conn.commit()


async def _follow_up(user: User, nid: str, decision: Dict[str, Any]) -> None:
    """Escalate a freshly triaged notification and keep its question or missed call as an open loop."""
    with connection() as conn:
        n = row(conn, user, nid)
    if not n:
        return
    # The first sync after access is granted (and a phone that was offline)
    # delivers old notifications: announcing them now is noise.
    age = age_seconds(n.get("posted_at"))
    if decision["escalate"] and n["status"] == "active" and age <= ESCALATE_MAX_AGE_SECONDS:
        await escalation.escalate(user, n)
    try:
        n = await found_chat.with_chat(user, n, decision)
        loops.on_notification(user, n, decision)
    except Exception as e:
        logger.warning(f"Open loops for notification {nid} failed: {e}", exc_info=True)


def retry_pending(user: User, max_age_hours: int = 24) -> int:
    """Queue ``user``'s recent notifications still pending (not answered yet, under
    :data:`MAX_ATTEMPTS`, not tried in the last :data:`RETRY_AFTER_SECONDS`). Returns how many."""
    since = (clock.now() - datetime.timedelta(hours=max_age_hours)).isoformat(timespec="seconds")
    before = (datetime.datetime.now(datetime.timezone.utc)
              - datetime.timedelta(seconds=RETRY_AFTER_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
    with connection() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, triage, triage_status FROM notifications WHERE user_id = ? AND triage_status = 'pending' "
            "AND posted_at >= ? AND updated_at <= ? ORDER BY posted_at DESC LIMIT 300",
            (user.id, since, before)).fetchall()]
    return _enqueue(user, [r["id"] for r in rows if _attempts(r) < MAX_ATTEMPTS])


def resume_unfinished(user: User, max_age_hours: int = 24) -> int:
    """After a restart: triage what ``user`` had queued, retry their recent failures."""
    since = (clock.now() - datetime.timedelta(hours=max_age_hours)).isoformat(timespec="seconds")
    with connection() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM notifications WHERE user_id = ? AND triage_status IN ('pending', 'failed') "
            "AND posted_at >= ? ORDER BY posted_at DESC LIMIT 300", (user.id, since)).fetchall()]
    n = schedule(user, ids)
    if n:
        logger.info(f"Notifications: resumed {n} triage(s) for user {user.id}")
    return n

