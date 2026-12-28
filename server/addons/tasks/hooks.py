"""What the tasks addon gives the rest of Dana (docs/tasks-and-triggers.md,
docs/now.md; the hooks: docs/writing-an-addon.md):

- jobs: every ``TIME_CHECK_INTERVAL`` seconds (30) each user's due time
  triggers fire; at start every user gets the default lists they lack;
- events: core's ``core.signal.location`` / ``core.signal.car`` (from the
  active source, Dana's phone app: core/signals.py) fire
  location / car triggers (a ``late`` one only records the transition),
  ``core.user.woke`` the wake ones;
  ``knowledge.project.deleted`` deletes the owner's tasks that carried the
  project and clears it from everyone else's (``tasks.project_id`` has no
  foreign key: the projects table is the knowledge addon's);
- the Now screen: a card per reminder that fired and nobody handled
  (``task:<id>``: done / snooze / schedule / dismiss), reminders in the day
  strip (at their hour, "At home", "On waking");
- the morning briefing (due, overdue, high priority, today's reminders) and
  the weekly review (overdue / snoozed often / stale tasks, the week's
  numbers; complete / reschedule / delete / move_group, and for a task
  snoozed again and again: a natural moment (``moments.py``), drop it, or
  make it a project's note through the ``project_note`` provider);
- the dashboard's Reminders widget (``reminders``: due today, overdue, high
  priority, today's timed reminders, and the morning's briefing; drawn by
  ``web/widget.js``);
- the day line (docs/day.md): the day items above, what was finished today (``day_past``) and one reminder without
  a moment offered a day (``day_someday``, ``someday:<id>``: ``someday.py``);
- noticing a task is done (``evidence.py``): the provider ``task_evidence``
  other add-ons hand what happened to (the phone add-on: notifications), the
  add-on's own sources (the user's own WhatsApp message in a private chat, a
  new transaction, an analysed call), and on Now a "Done? …" card per
  proposal (``taskdone:<id>``: done / dismiss "Not yet") and for 24 h a
  "Done: …" card per task Dana closed (``taskauto:<id>``: undo "Not done" /
  dismiss "OK");
- accepting a ``task_update`` suggestion (``suggestion_kind:task_update``: a new
  detail for a task already on the list, from addons/phone/known.py) adds its
  note and due date, with an Undo;
- the global search ("reminder" results), the "Reminder checks" self-check
  (the time-trigger job is alive; a check of the server), the context of a
  chat opened from a task.

The core composers are imported as modules and read when a hook runs (they
import addons themselves).
"""

import datetime
import json
import logging
import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional

from core import briefing as briefings, budget, cards, clock, llm, notify, now as now_screen, shade, undo, undoable
from core import authorship, user_locale
from core.addons import BriefingContext, Card, Check, ContextRequest, DayItem, Hit, NowContext, Section, Soon, WidgetContext
from core.addons import helpers, registry, scheduler
from core.db import connection
from core.text import untrusted
from core.users import User
from addons.tasks import evidence, groups, links, matching, moments, service, someday as someday_offer, triggers
from addons.tasks.addon import addon

logger = logging.getLogger(__name__)

TIME_CHECK_SECONDS = int(os.getenv("TIME_CHECK_INTERVAL", "30"))
MAX_REMINDERS = int(os.getenv("NOW_MAX_REMINDERS", "8"))
# A reminder that fired longer ago than this is left to the Reminders screen.
REMINDER_MAX_HOURS = float(os.getenv("NOW_REMINDER_MAX_HOURS", "48"))
# On the day line a reminder that fired asks for this long; then it is one of those that can wait.
ASKS_HOURS = 24
FIRE_TOLERANCE_SECONDS = 300
# The time-trigger job is "stopped" after this long without a pass.
TIME_CHECKER_MINUTES = 5
STALE_DAYS = int(os.getenv("REVIEW_STALE_DAYS", "21"))
SNOOZE_MIN = int(os.getenv("REVIEW_SNOOZE_MIN", "3"))
# Worn out: put off this many times, or untouched this many days. The review offers to drop it,
# park it on the Someday list or break it down, not another date (docs/weekly-review.md).
WORN_SNOOZES = int(os.getenv("REVIEW_WORN_SNOOZES", "5"))
WORN_DAYS = int(os.getenv("REVIEW_WORN_DAYS", "60"))
WORN_ACTIONS = ("delete", "someday", "break_down")
# "Done? …" / "Done: …" cards on Now at once (the rest wait their turn).
MAX_DONE_CARDS = int(os.getenv("NOW_MAX_DONE_CARDS", "3"))
SOMEDAY = "Someday"

_STARTED = time.monotonic()


# --- Background work ----------------------------------------------------------------

@addon.job(every=datetime.timedelta(seconds=TIME_CHECK_SECONDS))
async def check_time_triggers(user: User) -> int:
    return await triggers.check_time_triggers(user)


@addon.job(at_start=True)
async def ensure_default_groups(user: User) -> None:
    groups.ensure_default_groups(user)


@addon.on("core.signal.location")
async def on_location(user: User, data: Dict[str, Any]) -> None:
    action, target = str(data.get("action") or ""), str(data.get("target") or "")
    if data.get("late"):
        triggers.record_transition(user, "location", action.strip().lower(), target.strip().lower())
        return
    await triggers.fire(user, "location", action=action, target=target)


@addon.on("core.signal.car")
async def on_car(user: User, data: Dict[str, Any]) -> None:
    action = str(data.get("action") or "")
    if data.get("late"):
        triggers.record_transition(user, "car", action.strip().lower())
        return
    await triggers.fire(user, "car", action=action)


@addon.on("core.signal.train")
async def on_train(user: User, data: Dict[str, Any]) -> None:
    action = str(data.get("action") or "")
    if data.get("late"):
        triggers.record_transition(user, "train", action.strip().lower())
        return
    await triggers.fire(user, "train", action=action)


@addon.on("core.user.woke")
async def on_wake(user: User, data: Dict[str, Any]) -> None:
    await triggers.fire(user, "wake")


@addon.on("knowledge.project.deleted")
async def on_project_deleted(user: User, data: Dict[str, Any]) -> None:
    """The project's owner deleted it: their tasks that carry it go, others' lose the link."""
    service.forget_project(user, str(data.get("project_id") or ""))


# --- Now: reminders that fired --------------------------------------------------------

_FIRED_PHRASE = {"time": "due", "location_arrive": "arrived", "location_leave": "left",
                 "car_enter": "in the car", "car_leave": "out of the car", "train_enter": "on the train",
                 "train_leave": "off the train", "wake": "on waking"}


def due_reminders(user: User, now: datetime.datetime, hidden: Dict[str, Any]) -> List[Dict[str, Any]]:
    """``user``'s open tasks whose reminder fired (or whose time trigger
    passed) and that nobody handled since: not completed, snoozed, edited or
    dismissed in Now."""
    fires = triggers.last_fired(user)
    where, args = service.visible_sql(user, "")
    with connection() as conn:
        tasks = [dict(r) for r in conn.execute(f"SELECT * FROM tasks WHERE status = 'needs_action' AND {where}",
                                               args).fetchall()]
    out = []
    for t in tasks:
        fired = None
        if t["id"] in fires:
            at, ttype = fires[t["id"]]
            updated = helpers.parse_time(t.get("updated_at"))
            fresh = (now - at).total_seconds() <= REMINDER_MAX_HOURS * 3600
            if fresh and (not updated or updated <= at + datetime.timedelta(seconds=FIRE_TOLERANCE_SECONDS)):
                fired = (at, ttype)
        trig = cards.loads(t.get("triggers"), {}) or {}
        if not fired and isinstance(trig, dict) and trig.get("time"):
            due = triggers.parse_trigger_time(str(trig["time"]))
            if due and due <= now and (now - due).total_seconds() <= REMINDER_MAX_HOURS * 3600:
                fired = (due, "time")
        if not fired:
            continue
        h = hidden.get(f"task:{t['id']}")
        if h and (helpers.parse_time(h["created_at"]) or cards.FAR) >= fired[0]:
            continue  # dismissed / snoozed in Now after this firing
        out.append({**t, "_fired_at": fired[0], "_fired": fired[1], "_triggers": trig if isinstance(trig, dict) else {}})
    out.sort(key=lambda t: t["_fired_at"], reverse=True)
    return out


def _task_facts(t: Dict[str, Any], task_links: List[Dict[str, Any]], now: datetime.datetime) -> List[str]:
    facts = []
    created = helpers.parse_time(t.get("created_at"))
    origin = ""
    for l in task_links:
        if l["ref_type"] == "call" and l.get("contact"):
            origin = f", from a call with {l['contact']}"
            break
        if l["ref_type"] == "notification" and l.get("app_name"):
            origin = f", from a {l['app_name']} notification"
            break
    if created:
        facts.append(f"Created {created.day} {created.strftime('%b')}{origin}")
    for l in task_links:
        if l["ref_type"] == "person" and l.get("title"):
            facts.append(f"Linked to {l['title']}")
    n = int(t.get("snooze_count") or 0)
    if n:
        facts.append(f"Moved {n} time{'s' if n != 1 else ''}")
    if t.get("due_date"):
        facts.append(f"Due {helpers.fmt_date(t['due_date'])}")
    fired = t.get("_fired_at")
    if fired:
        facts.append(f"Reminded {helpers.ago(fired, now)}")
    return facts


@addon.now_cards
def reminder_cards(user: User, ctx: NowContext) -> List[Card]:
    now = ctx.now
    due = due_reminders(user, now, ctx.hidden)[:MAX_REMINDERS]
    if not due:
        return []
    task_links = links.links_for_tasks(user, [t["id"] for t in due])
    out = []
    for t in due:
        n = int(t.get("snooze_count") or 0)
        if n >= 2:
            why = f"You moved this {n} times."
        elif (t.get("priority") or "") == "high":
            why = "Marked important."
        elif t.get("due_date"):
            why = f"Due {helpers.fmt_date(t['due_date'])}."
        else:
            why = "Its reminder went off."
        blocks: List[Dict[str, Any]] = [{"type": "facts", "label": "History",
                                         "items": _task_facts(t, task_links.get(t["id"], []), now)}]
        desc = (t.get("description") or "").strip()
        if desc:
            blocks.append({"type": "text", "label": "Note", "text": cards.clip(desc, 400)})
        fired_phrase = _FIRED_PHRASE.get(t["_fired"], "due")
        out.append(Card(
            id=f"task:{t['id']}", kind="reminder",
            source=f"Reminder · {fired_phrase} " + ("now" if (now - t["_fired_at"]).total_seconds() < 300
                                                    else helpers.ago(t["_fired_at"], now)),
            title=cards.clip(t["title"], 160), why=why,
            primary=cards.action("done", "Done"),
            secondary=now_screen.snooze_options(user, now) + [cards.action("dismiss", "Dismiss")],
            schedulable=True, ref={"type": "task", "id": t["id"]}, blocks=blocks, about="tasks.reminder",
            asks=[{"key": f"task:{t['id']}", "title": cards.clip(t["title"], 160), "text": why,
                   "acts": [{"id": f"task:{t['id']}", "action": "done", "label": "Done"}]}],
            asks_until=t["_fired_at"] + datetime.timedelta(hours=ASKS_HOURS)))
    return out


@addon.day_items
def reminder_day_items(user: User, ctx: NowContext) -> List[DayItem]:
    """Open reminders at their time, at their moment (home, a place, the car, waking), and those
    due today without a time (the ``today`` slot: all day)."""
    where, args = service.visible_sql(user, "")
    with connection() as conn:
        tasks = [dict(r) for r in conn.execute(
            "SELECT id, title, triggers, due_date, status FROM tasks WHERE status = 'needs_action' AND "
            f"((triggers IS NOT NULL AND triggers NOT IN ('', '{{}}')) OR due_date IS NOT NULL) AND {where}",
            args).fetchall()]
    out = []
    for t in tasks:
        trig = cards.loads(t["triggers"] or "{}", {})
        if not isinstance(trig, dict):
            continue
        fields = {"task_id": t["id"]}
        if not trig.get("time") and service.moment_of(t, ctx.now) == "today":
            out.append(DayItem(t["title"], "reminder", slot="today", fields=fields))
        if trig.get("time"):
            dt = cards.parse_local(trig["time"])
            if dt:
                out.append(DayItem(t["title"], "reminder", at=dt, fields=fields))
        loc = trig.get("location")
        if now_screen.is_home(loc):
            out.append(DayItem(t["title"], "reminder", slot="home", fields=fields))
        elif isinstance(loc, dict) and loc.get("location"):
            event = "leave" if loc.get("event") == "leave" else "arrive"
            out.append(DayItem(t["title"], "reminder", slot=f"place:{event}:{loc['location']}", fields=fields))
        if trig.get("car"):
            out.append(DayItem(t["title"], "reminder", slot="car:leave" if trig["car"] == "leave" else "car:enter",
                               fields=fields))
        if trig.get("train"):
            out.append(DayItem(t["title"], "reminder", slot="train:leave" if trig["train"] == "leave" else "train:enter",
                               fields=fields))
        if trig.get("wake"):
            out.append(DayItem(t["title"], "reminder", slot="wake", fields=fields))
    return out


def _completed(user: User, since: datetime.datetime) -> List[Dict[str, Any]]:
    """``user``'s own reminders finished since ``since``, by them (Dana's own: ``evidence.auto_completed``)."""
    with connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, title, updated_at FROM tasks WHERE status = 'completed' AND done_by = '' AND user_id = ? "
            "AND datetime(updated_at) >= datetime(?) ORDER BY updated_at DESC LIMIT 40",
            (user.id, since.isoformat())).fetchall()]


@addon.day_past
def finished_today(user: User, ctx: NowContext) -> List[DayItem]:
    """What was finished today: by the user, and by Dana when she noticed it was done (with "Not done")."""
    since = ctx.since or ctx.now
    out = [DayItem(t["title"], "done", at=helpers.parse_time(t["updated_at"]), fields={"task_id": t["id"]})
           for t in _completed(user, since)]
    for row in evidence.auto_completed(user, ctx.now):
        t = row["task"]
        out.append(DayItem(t["title"], "done", at=helpers.parse_time(row.get("at")), fields={
            "task_id": t["id"], "by": "dana", "note": f"Dana marked it done: {evidence.reason(row)}",
            "act": {"id": f"taskauto:{t['id']}", "action": "undo", "label": "Not done"}}))
    return out


@addon.still_true("marked_done")
async def still_marked_done(user: User, key: str, data: Dict[str, Any]) -> bool:
    return evidence.still_marked(user, str(data["task_id"]))


# --- Now: someday (someday.py) --------------------------------------------------------

@addon.provide("day_someday")
def day_someday(user: User, now: datetime.datetime, hidden: Dict[str, Any], asking: int) -> Optional[Dict[str, Any]]:
    """The reminders without a moment for the day line, with the one offered today."""
    shown = {t["id"] for t in due_reminders(user, now, hidden)[:MAX_REMINDERS]}
    return someday_offer.overview(user, now, hidden, asking, shown)


@addon.now_action(someday_offer.PREFIX)
async def act_on_someday(user: User, task_id: str, action: str, args: Dict[str, Any],
                         now: datetime.datetime) -> Dict[str, Any]:
    t = _writable(user, task_id)
    if t["status"] == "completed":
        raise cards.ActError("Already done.", 409)
    trig: Dict[str, Any] = {}
    if action == "accept":
        if not isinstance(args.get("triggers"), dict) or not args["triggers"]:
            raise cards.ActError("accept needs args.triggers")
        trig = await now_screen.fix_home(user, dict(args["triggers"]))
    return await someday_offer.act(user, t, action, json.dumps(trig, ensure_ascii=False), now_screen.trigger_phrase(trig, now),
                             now)


# --- Now: acting on a reminder ----------------------------------------------------------

def _writable(user: User, task_id: str) -> Dict[str, Any]:
    """A reminder ``user`` may change (404 when they cannot see it, 403 when
    it is shared with them read-only)."""
    try:
        return service.writable_task(user, task_id)
    except LookupError:
        raise cards.ActError("Reminder not found", 404)
    except service.ReadOnly as e:
        raise cards.ActError(str(e), 403)


async def clear_on_phone(user: User, task_id: str) -> None:
    """Take the reminder off ``user``'s devices (the push channel's ``reminder_clear``)."""
    shade.settle(user, ref=f"task:{task_id}")
    await notify.send(user, notify.Message(kind="reminder_clear", data={"task_id": str(task_id)}))


def _restore(user: User, task_id: str, before: Dict[str, Any], expect: Dict[str, Any]) -> None:
    cols = ("status", "triggers", "snooze_count", "updated_at")
    service.check_still_writable(user, task_id)
    with connection() as conn:
        # scoped: service.check_still_writable(user, task_id) above
        cur = conn.execute("SELECT status, triggers FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not cur:
            raise RuntimeError("The reminder was deleted in the meantime.")
        if any(expect.get(k) is not None and cur[k] != expect[k] for k in ("status", "triggers")):
            raise RuntimeError("The reminder was changed again since, so it was left as it is.")
        # scoped: service.check_still_writable(user, task_id) above
        conn.execute(f"UPDATE tasks SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?",
                     (*[before.get(c) for c in cols], task_id))
        conn.commit()


@addon.now_action("task")
async def act_on_reminder(user: User, task_id: str, action: str, args: Dict[str, Any],
                          now: datetime.datetime) -> Dict[str, Any]:
    t = _writable(user, task_id)
    if action == "done":
        if t["status"] == "completed":
            raise cards.ActError("Already done.", 409)
        service.complete_task(user, task_id)
        await clear_on_phone(user, task_id)
        return cards.result("Completed", undo.record(
            f"Completed “{cards.clip(t['title'], 60)}”",
            lambda: _restore(user, task_id, t, {"status": "completed"}), source="now.done"))
    if action in ("snooze", "schedule"):
        if action == "schedule" or args.get("slot"):
            slot = str(args.get("slot") or "")
            if not slot:
                raise cards.ActError("schedule needs args.slot")
            trig = await now_screen.slot_trigger(user, slot, now)
        elif isinstance(args.get("trigger"), dict) and args["trigger"]:
            trig = await now_screen.fix_home(user, dict(args["trigger"]))
        else:
            until = cards.until_from(args, now)
            if not until:
                raise cards.ActError("snooze needs minutes, until, slot or trigger")
            trig = {"time": until.strftime("%Y-%m-%d %H:%M")}
        service.snooze_task(user, task_id, json.dumps(trig, ensure_ascii=False))
        await clear_on_phone(user, task_id)
        phrase = now_screen.trigger_phrase(trig, now)
        msg = (f"Moved to {phrase}" if action == "schedule" else f"Snoozed · {phrase}")
        new_trig = json.dumps(trig, ensure_ascii=False)
        return cards.result(msg, undo.record(msg, lambda: _restore(user, task_id, t, {"triggers": new_trig}),
                                             source=f"now.{action}"))
    if action == "dismiss":
        msg = "Dismissed · still on your reminders"
        return cards.result(msg, cards.hide_with_undo(user, f"task:{task_id}", cards.FAR, msg, reason="dismiss"))
    raise cards.ActError(f"'{action}' isn't an action for a reminder")


# --- Noticing it is done (evidence.py) ---------------------------------------------------

@addon.provide("task_evidence")
async def task_evidence(user: User, items: List[Dict[str, Any]],
                        only_task: Optional[str] = None) -> Dict[str, evidence.Outcome]:
    """What happened to ``user`` (``items``: ``{key, text, source, at, ref_type, ref_id}``), checked
    against their open tasks (``only_task``: that task alone): key → ``{task_id, title, state,
    about, done, why}`` for each item now kept on a task (:func:`evidence.check`)."""
    return await evidence.check(user, items, only_task=only_task)


@addon.provide("open_tasks")
def open_tasks(user: User) -> List[Dict[str, Any]]:
    """The open tasks ``user`` made and may change, most recently touched first: ``{id, title, description,
    due_date, written_by}`` (``written_by``: the connected app, or others, whose words are in it; '' the user's)."""
    return [{"id": t["id"], "title": matching.plain_title(t["title"]), "description": t.get("description") or "",
             "due_date": t.get("due_date") or "", "written_by": authorship.any_app(t, service.TEXT_COLUMNS)}
            for t in matching.open_tasks(user)]


@addon.provide("task_looks_done")
def task_looks_done(user: User, task_id: str, ref_type: str, ref_id: str, why: str, source: str) -> bool:
    """Something of Dana's own that was about the task is finished (its job): ask whether the task is done."""
    return evidence.propose(user, task_id, ref_type, ref_id, why, source)


@addon.provide("task_not_done")
def task_not_done(user: User, task_id: str, ref_type: str, ref_id: str) -> None:
    """That thing is open again: :func:`task_looks_done`'s question goes."""
    evidence.withdraw(user, task_id, ref_type, ref_id)


@addon.on("whatsapp.message.received")
async def own_whatsapp_message(user: User, data: Dict[str, Any]) -> None:
    """What the user wrote to one person may show a task is done ("picked it up, thanks")."""
    text, message_id = str(data.get("text") or "").strip(), str(data.get("message_id") or "")
    if not data.get("from_me") or data.get("chat_kind") != "person" or not text:
        return
    chat = str(data.get("chat") or "").strip() or "someone"
    evidence.offer(user, {"key": f"whatsapp:{message_id or uuid.uuid4().hex}", "text": f"You wrote to {chat}: {text}",
                          "source": f"your WhatsApp message to {chat}", "at": clock.now().isoformat(timespec="seconds"),
                          "ref_type": "whatsapp", "ref_id": message_id, "by": evidence.YOU})


@addon.on("money.transaction.added")
async def new_transaction(user: User, data: Dict[str, Any]) -> None:
    """A payment (or money coming in) may be the thing a task was about."""
    who = str(data.get("counterparty") or "").strip()
    try:
        amount = abs(float(data.get("amount") or 0))
    except (TypeError, ValueError):
        return
    if not who or not amount:
        return
    money = f"{user_locale.currency_symbol(user_locale.currency(user))}{amount:,.2f}".removesuffix(".00")
    text = f"Received {money} from {who}" if data.get("direction") == "in" else f"Paid {money} at {who}"
    transaction_id = str(data.get("transaction_id") or "")
    evidence.offer(user, {"key": f"transaction:{transaction_id or uuid.uuid4().hex}", "text": text, "source": "bank transaction",
                          "at": clock.now().isoformat(timespec="seconds"), "ref_type": "transaction",
                          "ref_id": transaction_id, "by": evidence.APP})


@addon.on("phone.call.ended")
async def call_analysed(user: User, data: Dict[str, Any]) -> None:
    """What was said in a call may show a task is done, or be about one."""
    summary, call_id = str(data.get("summary") or "").strip(), str(data.get("call_id") or "")
    if not summary:
        return
    person = str(data.get("person") or "").strip() or "someone"
    title = str(data.get("title") or "").strip()
    evidence.offer(user, {"key": f"call:{call_id or uuid.uuid4().hex}",
                          "text": f"A phone call with {person}" + (f" ({title})" if title else "") + f": {summary}",
                          "source": f"a call with {person}", "at": clock.now().isoformat(timespec="seconds"),
                          "ref_type": "call", "ref_id": call_id, "by": evidence.PERSON})


def _evidence_source(row: Dict[str, Any], now: datetime.datetime) -> str:
    at = helpers.parse_time(row.get("at"))
    return "Reminder" + (f" · {helpers.ago(at, now)}" if at else "")


@addon.now_cards(order=40)
def done_cards(user: User, ctx: NowContext) -> List[Card]:
    """A "Done? …" card per open proposal, and for a day a "Done: …" card per task Dana closed."""
    out: List[Card] = []
    for row in evidence.proposals(user):
        t = row["task"]
        out.append(Card(
            id=f"taskdone:{t['id']}", kind="reminder", source=_evidence_source(row, ctx.now),
            title=f"Done? {cards.clip(t['title'], 150)}", why=f"Looks done: {evidence.reason(row)}",
            primary=cards.action("done", "Done"), secondary=[cards.action("dismiss", "Not yet")],
            asks_until=(helpers.parse_time(row.get("at")) or ctx.now) + datetime.timedelta(hours=ASKS_HOURS),
            asks=[{"key": f"taskdone:{t['id']}", "title": f"Done? {cards.clip(t['title'], 150)}", "text": evidence.reason(row),
                   "acts": [{"id": f"taskdone:{t['id']}", "action": "done", "label": "Done"},
                            {"id": f"taskdone:{t['id']}", "action": "dismiss", "label": "Not yet"}]}],
            schedulable=False, ref={"type": "task", "id": t["id"]}))
    for row in evidence.auto_completed(user, ctx.now):
        t = row["task"]
        hidden = ctx.hidden.get(f"taskauto:{t['id']}")
        at = helpers.parse_time(row.get("at"))
        if hidden and at and (helpers.parse_time(hidden["created_at"]) or cards.FAR) >= at:
            continue  # "OK" after Dana closed it
        out.append(Card(
            id=f"taskauto:{t['id']}", kind="reminder", source=_evidence_source(row, ctx.now),
            title=f"Done: {cards.clip(t['title'], 150)}",
            why=" · ".join(x for x in (evidence.reason(row), "Dana marked it done") if x),
            primary=cards.action("undo", "Not done"), secondary=[cards.action("dismiss", "OK")], can_wait=True,
            schedulable=False, ref={"type": "task", "id": t["id"]}))
    return out[:MAX_DONE_CARDS]


@addon.now_action("taskdone")
async def act_on_proposal(user: User, task_id: str, action: str, args: Dict[str, Any],
                          now: datetime.datetime) -> Dict[str, Any]:
    """``done`` completes the task (the user's own Done); ``dismiss`` ("Not yet") keeps it and
    its reminders, and what proposed it never proposes it again."""
    t = _writable(user, task_id)
    if action == "done":
        if t["status"] == "completed":
            raise cards.ActError("Already done.", 409)
        row = evidence.confirm(user, task_id)
        service.complete_task(user, task_id)
        await clear_on_phone(user, task_id)

        def _reopen() -> None:
            _restore(user, task_id, t, {"status": "completed"})
            if row:
                evidence.reopen_proposal(user, row["id"])
        return cards.result("Completed", undo.record(f"Completed “{cards.clip(t['title'], 60)}”", _reopen,
                                                     source="now.done"))
    if action == "dismiss":
        row = evidence.answer_not_yet(user, task_id)
        if row is None:
            raise cards.ActError("Nothing is asking about this reminder.", 404)
        msg = "Not yet · still on your reminders"
        return cards.result(msg, undo.record(msg, lambda: evidence.reopen_proposal(user, row["id"]),
                                             source="now.not_yet"))
    raise cards.ActError(f"'{action}' isn't an action for this card")


@addon.now_action("taskauto")
async def act_on_auto_done(user: User, task_id: str, action: str, args: Dict[str, Any],
                           now: datetime.datetime) -> Dict[str, Any]:
    """``undo`` ("Not done") reopens a task Dana marked done exactly as it was; ``dismiss`` ("OK")
    hides the card."""
    _writable(user, task_id)
    row = evidence.latest(user, task_id, evidence.COMPLETED)
    if row is None:
        raise cards.ActError("Dana did not mark this reminder done.", 404)
    if action == "undo":
        try:
            evidence.reopen(user, task_id)
        except (LookupError, undoable.UndoConflict):
            raise cards.ActError("It was changed since, so it was left as it is.", 409)
        return cards.result("Reopened · back on your reminders")
    if action == "dismiss":
        until = (helpers.parse_time(row["at"]) or now) + datetime.timedelta(hours=evidence.AUTO_CARD_HOURS + 1)
        return cards.result("OK", cards.hide_with_undo(user, f"taskauto:{task_id}", until, "OK", reason="dismiss"))
    raise cards.ActError(f"'{action}' isn't an action for this card")


# --- Briefing / weekly review ----------------------------------------------------------

def _hhmm(iso: Optional[str]) -> str:
    dt = cards.parse_local(iso)
    return dt.strftime("%H:%M") if dt else ""


def _briefing(user: User, today: str) -> Section:
    where, args = service.visible_sql(user, "")
    with connection() as conn:
        rows = conn.execute(
            "SELECT id, title, priority, due_date, triggers, written_by_app, app_text FROM tasks "
            "WHERE status = 'needs_action' "
            f"AND due_date IS NOT NULL AND due_date != '' AND substr(due_date, 1, 10) <= ? AND {where} "
            "ORDER BY due_date, CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END LIMIT 12",
            (today, *args)).fetchall()
        high = conn.execute(
            "SELECT id, title, written_by_app, app_text FROM tasks WHERE status = 'needs_action' AND priority = 'high' "
            f"AND (due_date IS NULL OR due_date = '') AND {where} ORDER BY updated_at DESC LIMIT 3", args).fetchall()
        timed_rows = conn.execute("SELECT id, title, triggers, written_by_app, app_text FROM tasks "
                                  "WHERE status = 'needs_action' "
                                  f"AND triggers LIKE '%\"time\"%' AND {where}", args).fetchall()
    # A title a connected app wrote says so: the briefing's prompt frames it (core/authorship.py).
    due = [authorship.item_of(r, {"id": r["id"], "title": r["title"], "priority": r["priority"],
                                  "due_date": r["due_date"][:10], "overdue": r["due_date"][:10] < today},
                              service.TEXT_COLUMNS) for r in rows]
    timed = []
    for r in timed_rows:
        try:
            t = json.loads(r["triggers"] or "{}").get("time")
        except Exception:
            t = None
        if t and str(t)[:10] == today:
            timed.append(authorship.item_of(r, {"id": r["id"], "title": r["title"], "time": _hhmm(t) or str(t)[11:16]},
                                            service.TEXT_COLUMNS))
    timed.sort(key=lambda x: x["time"])
    data = {"due": due, "high_priority": [authorship.item_of(r, {"id": r["id"], "title": r["title"]},
                                                             service.TEXT_COLUMNS) for r in high],
            "reminders_today": timed[:6]}
    today_due = [x for x in due if not x["overdue"]]
    return Section(data, points=[f"Due today: {x['title']}" for x in today_due[:3]], headline=f", {len(today_due)} due" if today_due else "",
                   counts={"due": len(today_due)})


def _future_time_trigger(trig: Dict[str, Any], now: datetime.datetime) -> bool:
    t = trig.get("time")
    if not t:
        return False
    dt = triggers.parse_trigger_time(str(t))
    return bool(dt and dt > now)


def _review(user: User, now: datetime.datetime) -> Section:
    """What needs a decision among ``user``'s tasks, and the week's numbers."""
    today = now.date().isoformat()
    week_ago = (now - datetime.timedelta(days=7)).astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    where, args = service.visible_sql(user, "")
    names = {g["id"]: g["name"] for g in groups.list_groups(user)}
    with connection() as conn:
        tasks = [dict(r) for r in conn.execute(f"SELECT * FROM tasks WHERE status = 'needs_action' AND {where}", args)]
        done = [dict(r) for r in conn.execute(
            f"SELECT title, updated_at, written_by_app, app_text FROM tasks WHERE status = 'completed' "
            f"AND updated_at >= ? AND {where} "
            "ORDER BY updated_at DESC", (week_ago, *args))]
        created = conn.execute(f"SELECT COUNT(*) FROM tasks WHERE created_at >= ? AND {where}",
                               (week_ago, *args)).fetchone()[0]
    items: List[Dict[str, Any]] = []
    seen = set()

    def item(t: Dict[str, Any], why: str, facts: List[str]) -> None:
        if t["id"] in seen:
            return
        seen.add(t["id"])
        entry = authorship.item_of(t, {
            "ref": t["id"], "type": "task", "title": t["title"], "why": why,
            "facts": [f for f in facts if f], "group": names.get(t["group_id"] or "", ""),
            "due_date": (t["due_date"] or "")[:10] or None, "priority": t["priority"],
            # what "changed since the last review" means for a task (core/weekly_review.passed_over)
            "state": f"{t['updated_at']}|{t.get('snooze_count') or 0}"}, service.TEXT_COLUMNS)
        snoozes, age = t.get("snooze_count") or 0, helpers.age_days(t["updated_at"], now)
        if snoozes >= WORN_SNOOZES or (age is not None and age >= WORN_DAYS):
            entry.update(why="worn_out", allowed=list(WORN_ACTIONS), default="someday",
                         default_reason="Put off again and again" if snoozes >= WORN_SNOOZES else "Untouched for months")
            entry["facts"].append("offer: delete (drop it), someday (no date or reminder, on the Someday list), "
                                  "or break_down (its first small step as a task of its own)")
        items.append(entry)

    for t in sorted(tasks, key=lambda t: t["due_date"] or "9999"):
        due = (t["due_date"] or "")[:10]
        if due and due < today:
            days = (now.date() - datetime.date.fromisoformat(due)).days if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due) \
                else None
            item(t, "overdue", [f"due {due}" + (f" ({days} days ago)" if days else ""),
                                f"snoozed {t['snooze_count']}×" if t.get("snooze_count") else ""])
    snoozed = [t for t in tasks if (t.get("snooze_count") or 0) >= SNOOZE_MIN]
    moment = moments.next_moment(user, now) if snoozed else None
    for t in snoozed:
        if moment is not None:
            item(t, "snoozed_often", [f"snoozed {t['snooze_count']}×",
                                      f"offer: remind_at_moment ({moment.words}), delete, or to_project "
                                      "(a note in a project instead of a reminder)"])
    for t in sorted(tasks, key=lambda t: t["updated_at"] or ""):
        age = helpers.age_days(t["updated_at"], now)
        trig = cards.loads(t["triggers"], {})
        trig = trig if isinstance(trig, dict) else {}
        if age is not None and age >= STALE_DAYS and not _future_time_trigger(trig, now):
            waiting = [k for k in ("location", "car", "train", "wake") if trig.get(k)]
            item(t, "stale", [f"untouched {age} days", f"waits for a {'/'.join(waiting)} trigger" if waiting else ""])
    stats = {"done": len(done), "done_titles": [d["title"] for d in done[:8]], "created": created, "open": len(tasks)}
    if any(authorship.marks(d, service.TEXT_COLUMNS) for d in done[:8]):  # the prompt frames an app's titles
        stats["done_items"] = [authorship.item_of(d, {"title": d["title"]}, service.TEXT_COLUMNS) for d in done[:8]]
    return Section({"stats": stats, "groups": sorted(set(names.values()))}, items=items)


@addon.briefing("tasks", counts=("due",))
def briefing_section(user: User, ctx: BriefingContext) -> Section:
    """What is due today; overdue tasks, high priority ones and today's reminders in its data; ``soon``: what is due in
    the next days, but for low priority."""
    section = _briefing(user, ctx.today)
    where, args = service.visible_sql(user, "")
    until = (ctx.now.date() + datetime.timedelta(days=max(briefings.REACH))).isoformat()
    with connection() as conn:
        rows = conn.execute("SELECT id, title, due_date, written_by_app, app_text FROM tasks WHERE status = 'needs_action' "
                            f"AND substr(due_date, 1, 10) > ? AND substr(due_date, 1, 10) <= ? AND priority != 'low' AND {where} "
                            "ORDER BY due_date LIMIT 5", (ctx.today, until, *args)).fetchall()
    section.data["soon"] = [authorship.item_of(r, {"id": r["id"], "title": r["title"], "due_date": r["due_date"][:10]},
                                               service.TEXT_COLUMNS) for r in rows]
    section.soon = [Soon(str(r["id"]), f"Due: {r['title']}", r["due_date"][:10]) for r in rows]
    return section


# The morning's briefing shows on the Reminders widget until this hour.
WIDGET_BRIEFING_UNTIL = 12


@addon.widget("reminders", title="Reminders", script="widget.js", icon="list-checks", refresh=60,
              sizes=("medium", "small", "large"),
              description="Due today and overdue, high priority, today's timed reminders; the briefing in the morning")
def reminders_widget(user: User, ctx: WidgetContext) -> Dict[str, Any]:
    """``due`` (``{id, title, priority, due_date, overdue}``), ``high_priority``,
    ``reminders_today`` (``{id, title, time}``) of the tasks the user sees, and
    before noon today's briefing (``{headline, points}``) or None."""
    data = _briefing(user, ctx.now.date().isoformat()).data
    brief = briefings.get_today(user) if ctx.now.hour < WIDGET_BRIEFING_UNTIL else None
    data["briefing"] = ({"headline": brief.get("headline") or "", "points": list(brief.get("points") or [])[:3]}
                        if brief else None)
    return data


@addon.review("tasks", title="Tasks", max_items=15)
def review_section(user: User, ctx: BriefingContext) -> Section:
    """Overdue, snoozed-often and stale tasks to decide on; the week's numbers and the groups."""
    return _review(user, ctx.now)


@addon.review_action("task", ("complete", "reschedule", "delete", "move_group", "remind_at_moment", "to_project",
                              "someday", "break_down", "keep"))
async def apply_review_item(user: User, item: Dict[str, Any], action: str, decision: Dict[str, Any],
                            today: datetime.date) -> str:
    """Do ``action`` to the task, with its undo registered (a step or a project note made on the way has none)."""
    ref = item["ref"]
    columns = (*service.TASK_COLUMNS, "snooze_count")
    try:
        service.writable_task(user, ref)
    except LookupError:
        raise LookupError("task no longer exists")
    before = undoable.row("tasks", "id", ref, columns)
    if action == "delete":
        service.record_delete_undo(user, f"Deleted “{item['title']}”", ref, "weekly_review")
    said = await _apply_review_action(user, ref, action, decision, today)
    after = undoable.row("tasks", "id", ref, columns)
    if action in ("complete", "reschedule", "move_group", "remind_at_moment", "someday") and before and after:
        undoable.safe_record(f"Changed “{item['title']}”",
                             lambda: service.restore_task(user, ref, before, after, columns), "weekly_review")
    return said


async def _apply_review_action(user: User, ref: str, action: str, decision: Dict[str, Any],
                               today: datetime.date) -> str:
    if action == "complete":
        service.complete_task(user, ref)
    elif action == "delete":
        service.delete_task(user, ref)
    elif action == "reschedule":
        due = helpers.valid_future_date(decision.get("due_date"), today) \
            or helpers.next_weekday(today, 6).isoformat()
        service.save_task(user, ref, {"due_date": due, "snooze_count": 0})
        return f"due {due}"
    elif action == "move_group":
        g = groups.find_group(user, str(decision.get("group") or ""))
        if not g:
            raise ValueError(f"no group '{decision.get('group')}'")
        service.save_task(user, ref, {"group_id": g["id"]})
        return f"moved to {g['name']}"
    elif action == "remind_at_moment":
        moment = moments.next_moment(user, clock.now())
        service.save_task(user, ref, {"triggers": json.dumps(moment.triggers), "snooze_count": 0})
        return f"reminder {moment.words}"
    elif action == "to_project":
        return await to_project(user, ref)
    elif action == "someday":
        return await someday(user, ref)
    elif action == "break_down":
        return await break_down(user, ref, today)
    if action in ("complete", "delete"):
        await clear_on_phone(user, ref)
    return action


async def someday(user: User, task_id: str) -> str:
    """Park the task: no due date, no reminder, on the user's Someday list (made when missing)."""
    g = groups.find_group(user, SOMEDAY)
    gid = g["id"] if g else groups.create_group(user, SOMEDAY, emoji="💭", description="Things for later, without a date")
    service.save_task(user, task_id, {"due_date": None, "triggers": "{}", "snooze_count": 0, "group_id": gid})
    await clear_on_phone(user, task_id)
    return f"on the {SOMEDAY} list"


async def first_step(title: str) -> str:
    """The first small, concrete step of ``title`` (the background model; a plain one without it)."""
    if llm.configured("briefs") and not budget.holds("weekly_review"):
        try:
            text = await llm.complete([{"role": "user", "content": (
                "A to-do kept being put off because it is too big to start. Write its first small, concrete step "
                "(a few words, starting with the verb, in the to-do's language), nothing else.\n"
                + untrusted("the to-do", title))}], job="briefs", purpose="weekly_review", source="tasks",
                timeout=30)
            step = re.sub(r"\s+", " ", (text or "").strip().strip('"“”')).strip()
            if 0 < len(step) <= 120:
                return step
        except Exception as e:
            logger.info(f"No first step from the model ({e})")
    return f"Pick the first step: {title}"


async def break_down(user: User, task_id: str, today: datetime.date) -> str:
    """The task's first small step becomes a task of its own (same list, due on the week's first day);
    the task itself loses its date and its count of put-offs."""
    task = service.writable_task(user, task_id)
    step = await first_step(task["title"])
    due = helpers.next_weekday(today, clock.week_start_day()).isoformat()
    service.create_task(user, title=step, description=f"A first step of: {task['title']}", due_date=due,
                        priority=task.get("priority") or "medium", group_id=task.get("group_id"), carries=task)
    service.save_task(user, task_id, {"due_date": None, "snooze_count": 0})
    return f"first step: {step} (due {due})"


async def to_project(user: User, task_id: str) -> str:
    """Turn the task into a note of a project (its own project, else a new one named after it)
    through whichever addon provides ``project_note`` (the knowledge addon), then delete it.

    Raises:
        ValueError: no addon of the user keeps project notes.
    """
    task = service.writable_task(user, task_id)
    with authorship.carrying(authorship.any_app(task, service.TEXT_COLUMNS)):  # the note keeps the app's mark
        _, made = await registry.answer("project_note", user, title=task["title"],
                                        body=task.get("description") or "", project_id=task.get("project_id"))
    if not made:
        raise ValueError("projects are not on for this user")
    service.delete_task(user, task_id)
    await clear_on_phone(user, task_id)
    return f"now a note in the project {made['project']}"


# --- Search -------------------------------------------------------------------------------

@addon.search
def search_reminders(user: User, q: str, limit: int) -> List[Hit]:
    """``user``'s open tasks (own and on lists shared with them) whose title or note matches."""
    like = helpers.like_pattern(q)
    where, args = service.visible_sql(user, "")
    with connection() as conn:
        rows = conn.execute(
            "SELECT id, title, description, triggers, due_date FROM tasks WHERE status = 'needs_action' "
            f"AND (title LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\') AND {where} "
            "ORDER BY updated_at DESC LIMIT 50",
            (like, like, *args)).fetchall()
    out = []
    for r in rows:
        trig = cards.loads(r["triggers"], {})
        sub = now_screen.trigger_phrase(trig) if isinstance(trig, dict) else ""
        sub = (sub[:1].upper() + sub[1:]) if sub else (f"Due {r['due_date'][:10]}" if r["due_date"] else "No reminder set")
        title_hit = q.casefold() in (r["title"] or "").casefold()
        out.append(Hit("reminder", r["id"], r["title"], sub, score=helpers.match_score(r["title"], q) if title_hit else 0.6))
    return sorted(out, key=lambda h: -h.score)[:limit]


# --- Self-check -----------------------------------------------------------------------------

@addon.selfcheck("reminders", "Reminder checks", server=True, after="wake")
def reminder_checks(user: Optional[User], now: datetime.datetime) -> Check:
    """The time-trigger job is alive (its last pass, ``scheduler.last_run``)."""
    last_utc = scheduler.last_run(addon.name, check_time_triggers.__name__)
    last = helpers.parse_time(last_utc.isoformat()) if last_utc else None
    why = "Time reminders won't fire until the server restarts."
    if not last:
        if time.monotonic() - _STARTED < TIME_CHECKER_MINUTES * 60:
            return Check(True, "starting")
        return Check(False, "never ran", title="Reminder checks aren't running", why=why)
    quiet = (now - last).total_seconds()
    if quiet > TIME_CHECKER_MINUTES * 60:
        return Check(False, f"stopped {helpers.ago(last, now)}", last, title="Reminder checks stopped", why=why)
    return Check(True, f"last {helpers.ago(last, now)}", last)


# --- Context chats --------------------------------------------------------------------------

def _call_link(user: User, task_id: str) -> Optional[Dict[str, Any]]:
    return next((l for l in links.links_for_tasks(user, [task_id]).get(task_id, []) if l["ref_type"] == "call"), None)


@addon.context_card("task")
def task_card(user: User, ref_id: str) -> Dict[str, Any]:
    row = service.get_task(user, ref_id)
    if not row:
        raise LookupError("Task not found")
    call_link = _call_link(user, row["id"])
    return {
        "kind": "task", "ref_id": row["id"], "call_id": call_link["ref_id"] if call_link else None,
        "emoji": "✅", "title": row["title"],
        "subtitle": (f"From call with {call_link['contact']}" if call_link else "Task")
                    + (f" · due {row['due_date']}" if row["due_date"] else ""),
        "quick_prompts": ["Change the reminder", "Break it into steps", "Mark it done"],
    }


@addon.context("task")
def task_context(user: User, ref_id: str, req: ContextRequest) -> Optional[str]:
    t = service.get_task(user, ref_id)
    if not t:
        return None
    # A connected app's words are framed, naming the app: the turn then carries others' text (core/authorship.py).
    block = (f"## Opened from a task\nTask {t['id']}: “{authorship.for_prompt(t, 'title', 'a task title')}” "
             f"status={t['status']} priority={t['priority']} due={t['due_date']} triggers={t['triggers']}\n"
             f"Description: {authorship.for_prompt(t, 'description', 'a task note')}\n"
             "Use update_task with this id for changes.")
    link = _call_link(user, ref_id)
    if link:
        call_block = req.block("call", link["ref_id"])
        if call_block:
            block += f"\n\n### Source call\n{call_block}"
    return block


@addon.provide("suggestion_kind:task_update")
async def accept_task_update(user: User, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Accepting a ``task_update`` suggestion (a new detail about a task already on the list,
    addons/phone/known.py): its note goes under the task's description, its due date on a task
    without one, with an Undo. Raises LookupError / service.ReadOnly as :func:`service.save_task`."""
    task = service.writable_task(user, payload.get("task_id"))
    note = str(payload.get("note") or payload.get("title") or "").strip()
    fields: Dict[str, Any] = {}
    description = task.get("description") or ""
    if note and note not in description:
        line = f"{clock.now().strftime('%d/%m')}: {note}"
        fields["description"] = f"{description.rstrip()}\n{line}" if description.strip() else line
    if payload.get("due_date") and not task.get("due_date"):
        fields["due_date"] = str(payload["due_date"])[:10]
    if not fields:
        return {"message": f"“{task['title']}” already has it", "result_ref": f"task:{task['id']}", "undo_id": None}
    before = service.save_task(user, task["id"], fields)
    after = service.get_task(user, task["id"]) or {}
    undo_id = service.record_change_undo(user, f"Updated “{task['title']}”", task["id"], before, after, "task_update")
    return {"message": f"Added to “{task['title']}”", "result_ref": f"task:{task['id']}", "undo_id": undo_id}
