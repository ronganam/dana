"""Noticing that a task is done, and keeping what arrives about an open task
on that task (docs/tasks-and-triggers.md, "Noticing it is done").

:func:`check` takes things that happened (a notification, the user's own
message, a payment, a call: ``{key, text, source, at, ref_type, ref_id}``),
asks the model once which open task each is about (:func:`matching.match`,
kind ``event``) and decides in code (:func:`decide`, the constants below):

================================  ===========================================
the model's answers               what happens (``task_evidence.state``)
================================  ===========================================
done ≥ 0.9 and about ≥ 0.8        ``completed``: the task is marked done
                                  (``done_by`` 'dana', ``done_why``), the
                                  reminder cleared on the phone, an Undo, a
                                  "Done: …" card for 24 h; Dana says so
                                  quietly (``tasks.marked_done``)
done ≥ 0.6                        ``proposed``: a "Done? …" card asks, at once
                                  on the watch too (:func:`_ask`; one open
                                  proposal per task: a newer one replaces it
                                  and asks no second time that day)
about ≥ 0.75                      ``linked``: the thing is linked to the task
                                  (``task_links``, role ``about``)
anything else                     nothing, no row
================================  ===========================================

Never for the task's own origin (the message that created it is not proof it
is done), for a thing the user already answered "Not yet" or "Not done"
about, or for a task completed meanwhile; and something that happened before
the task was added is at most ``linked``. Every row belongs to the user the
thing happened to; another user's task is never touched.

Other add-ons reach :func:`check` through the provider key ``task_evidence``
(hooks.py); the tasks add-on's own sources (the user's own WhatsApp message,
a new transaction, an analysed call: hooks.py) go through :func:`offer`,
which gathers a user's events for :data:`BATCH_SECONDS` so several make one
model call.
"""

import asyncio
import datetime
import json
import logging
import uuid
from collections import deque
from typing import Any, Deque, Dict, List, Mapping, Optional, Sequence, TypedDict

from core import cards, clock, notify, speak, undoable, users, wrist
from core.addons import helpers, registry
from core.db import connection
from core.users import User
from addons.tasks import links, matching, service

logger = logging.getLogger(__name__)

# The model's answers (0-1) a decision needs.
COMPLETE_DONE = 0.9    # so surely done that Dana closes the task itself…
COMPLETE_ABOUT = 0.8   # …when it is as surely about that task
PROPOSE_DONE = 0.6     # probably done: ask…
PROPOSE_ABOUT = 0.6    # …when it is likely about that task
PERSON_DONE = 0.8      # what another person wrote asks only from here (and COMPLETE_ABOUT)
LINK_ABOUT = 0.75      # about the task: keep it on the task
# How long the "Done: …" card of a task Dana closed stays on Now.
AUTO_CARD_HOURS = 24
# Events of one user wait this long for more, so several make one model call.
BATCH_SECONDS = 5.0

# Who wrote an event (an item's ``by``): the user, an app or a service (a payment too), another person.
YOU, APP, PERSON = "you", "app", "person"
WRITERS = (YOU, APP, PERSON)
LINKED, PROPOSED, COMPLETED, NOT_YET, UNDONE = "linked", "proposed", "completed", "not_yet", "undone"
STATES = (LINKED, PROPOSED, COMPLETED, NOT_YET, UNDONE)
# The user's own answers: that thing is not used for that task again.
ANSWERED = (NOT_YET, UNDONE)
_RANK = {LINKED: 1, PROPOSED: 2, COMPLETED: 3}
ROLE = "about"
# What asks "done?" (addon.py ``says``), and how long the question is worth answering with one press.
QUESTION = "tasks.done_question"
ASKS_FOR = datetime.timedelta(hours=24)
SUMMARY_CHARS = 300

# user id → the events waiting for the next batched check, and the task that will run it.
_pending: Dict[str, List[Dict[str, Any]]] = {}
_timers: Dict[str, "asyncio.Task[None]"] = {}
# user id → what they wrote lately, for the promises of a call that is not understood yet.
_own: Dict[str, Deque[Dict[str, Any]]] = {}
OWN_KEPT = 30


class Outcome(TypedDict):
    """What :func:`check` did with one item: the task it is on and the state of its row."""
    task_id: str
    title: str
    state: str
    about: float
    done: float
    why: str


def decide(about: float, done: float, *, before_task: bool = False, by: str = "") -> Optional[str]:
    """What the model's answers about an event and a task mean: ``completed``, ``proposed``,
    ``linked`` or None (nothing). ``before_task``: the event is older than the task, so it can be
    about it but never proof it is done. ``by``: who wrote the event (:data:`WRITERS`): only the
    user's own words, an app's or a service's message and a payment complete a task; what another
    person wrote (a chat message, a call: a short "done" or "I took it" may be about anything) at
    most asks, and only when it is clearly about that task."""
    if before_task:
        return LINKED if about >= LINK_ABOUT else None
    if by == PERSON:
        if done >= PERSON_DONE and about >= COMPLETE_ABOUT:
            return PROPOSED
        return LINKED if about >= LINK_ABOUT else None
    if done >= COMPLETE_DONE and about >= COMPLETE_ABOUT:
        return COMPLETED
    if done >= PROPOSE_DONE and about >= PROPOSE_ABOUT:
        return PROPOSED
    if about >= LINK_ABOUT:
        return LINKED
    return None


# --- The rows ------------------------------------------------------------------------------

def _now() -> str:
    return clock.now().isoformat(timespec="seconds")


def _outcome(row: Mapping[str, Any], title: str) -> Outcome:
    return Outcome(task_id=row["task_id"], title=title, state=row["state"], about=round(float(row["about"]), 3),
                   done=round(float(row["done"]), 3), why=row["why"] or "")


def _set_state(user: User, evidence_id: str, state: str) -> None:
    with connection() as conn:
        conn.execute("UPDATE task_evidence SET state = ? WHERE id = ? AND user_id = ?", (state, evidence_id, user.id))
        conn.commit()


def latest(user: User, task_id: str, state: str) -> Optional[Dict[str, Any]]:
    """``user``'s newest evidence row of ``task_id`` in ``state`` (None: none)."""
    with connection() as conn:
        row = conn.execute("SELECT * FROM task_evidence WHERE user_id = ? AND task_id = ? AND state = ? "
                           "ORDER BY at DESC, rowid DESC LIMIT 1", (user.id, task_id, state)).fetchone()
    return dict(row) if row else None


def proposals(user: User) -> List[Dict[str, Any]]:
    """``user``'s open "done?" proposals, newest first, each with its task (``task``): only
    tasks still open that they may change."""
    with connection() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM task_evidence WHERE user_id = ? AND state = ? "
                                              "ORDER BY at DESC, rowid DESC", (user.id, PROPOSED))]
    return _with_task(user, rows, "needs_action")


def auto_completed(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    """The tasks Dana marked done for ``user`` in the last :data:`AUTO_CARD_HOURS`, newest first
    (the evidence row with its ``task``): only those still done by Dana."""
    since = (now - datetime.timedelta(hours=AUTO_CARD_HOURS)).isoformat(timespec="seconds")
    with connection() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM task_evidence WHERE user_id = ? AND state = ? AND at >= ? "
                                              "ORDER BY at DESC, rowid DESC", (user.id, COMPLETED, since))]
    return [r for r in _with_task(user, rows, "completed") if r["task"].get("done_by") == "dana"]


def _with_task(user: User, rows: Sequence[Dict[str, Any]], status: str) -> List[Dict[str, Any]]:
    """``rows`` whose task ``user`` can see in ``status``, one (the first) per task, with the task."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for r in rows:
        if r["task_id"] in seen:
            continue
        seen.add(r["task_id"])
        task = service.get_task(user, r["task_id"])
        if task and task.get("status") == status:
            out.append({**r, "task": task})
    return out


def answer_not_yet(user: User, task_id: str) -> Optional[Dict[str, Any]]:
    """The user says the task is not done yet: its open proposal becomes ``not_yet`` (that thing
    never proposes it again). Returns the row as it was (None: no open proposal)."""
    row = latest(user, task_id, PROPOSED)
    if row:
        _set_state(user, row["id"], NOT_YET)
    return row


def reopen_proposal(user: User, evidence_id: str) -> None:
    """Undo of :func:`answer_not_yet` / of confirming a proposal: the row asks again."""
    _set_state(user, evidence_id, PROPOSED)


def confirm(user: User, task_id: str) -> Optional[Dict[str, Any]]:
    """The user confirmed the proposal (the caller completes the task): its row becomes
    ``completed``. Returns the row as it was (None: no open proposal)."""
    row = latest(user, task_id, PROPOSED)
    if row:
        _set_state(user, row["id"], COMPLETED)
    return row


def reopen(user: User, task_id: str) -> Dict[str, Any]:
    """Dana marked ``task_id`` done and the user says it is not: the task is open again exactly as
    it was (status, triggers, snooze count, when it was last touched), and that thing is not used
    for it again (``undone``). Returns the task row as it was while done.

    Raises:
        LookupError: not a task of theirs that Dana marked done.
        service.ReadOnly: they can no longer change it.
        undoable.UndoConflict: it was changed since Dana marked it done.
    """
    task = service.writable_task(user, task_id)
    row = latest(user, task_id, COMPLETED)
    if row is None or task.get("done_by") != "dana":
        raise LookupError("Not a task Dana marked done")
    if task.get("status") != "completed":
        raise undoable.UndoConflict("It was changed again since, so it was left as it is.")
    try:
        before = json.loads(row["before"] or "{}")
    except ValueError:
        before = {}
    with connection() as conn:
        # scoped: service.writable_task(user, task_id) above
        conn.execute("UPDATE tasks SET status = 'needs_action', done_by = '', done_why = '', triggers = ?, "
                     "snooze_count = ?, updated_at = COALESCE(?, updated_at) WHERE id = ?",
                     (before.get("triggers", task.get("triggers")), before.get("snooze_count", task.get("snooze_count") or 0),
                      before.get("updated_at"), task_id))
        conn.execute("UPDATE task_evidence SET state = ? WHERE id = ? AND user_id = ?", (UNDONE, row["id"], user.id))
        conn.commit()
    return task


def _undo_completed(user: User, task_id: str) -> None:
    """The Undo of a task Dana marked done (:func:`reopen`; refused once it is no longer that)."""
    try:
        reopen(user, task_id)
    except service.ReadOnly:
        raise undoable.UndoConflict(service.NO_LONGER) from None
    except LookupError:
        raise undoable.UndoConflict("It was changed again since, so it was left as it is.") from None


# --- Checking ------------------------------------------------------------------------------

def _clean(items: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for it in items or []:
        key, text = str(it.get("key") or "").strip(), str(it.get("text") or "").strip()
        if key and text and key not in out:
            out[key] = {"key": key, "kind": "event", "text": text, "source": str(it.get("source") or "").strip(),
                        "by": str(it.get("by") or ""), "at": str(it.get("at") or "") or _now(), "ref_type": str(it.get("ref_type") or "").strip(),
                        "ref_id": str(it.get("ref_id") or "").strip()}
    return out


def promises(user: User) -> List[Dict[str, Any]]:
    """What ``user`` said on calls they would do (the phone add-on's; none without it)."""
    return [p for h in registry.providers("open_promises", user) for p in h.func(user)]


def _promise(user: User, item: Mapping[str, Any], m: matching.Match, promise: Mapping[str, Any]) -> None:
    """Act on one item the model says is about a promise: it closes, or asks "done?"."""
    happened, said = cards.parse_local(item["at"]), helpers.parse_time(promise["created_at"])
    state = decide(m.about, m.done, before_task=bool(happened and said and happened < said), by=item["by"])
    if state in (COMPLETED, PROPOSED):
        for hook in registry.providers("promise_kept", user):
            hook.func(user, promise["id"], state == COMPLETED, m.why)
        logger.info(f"Promise {promise['id']} of user {user.id}: {state} (about {m.about:.2f}, done {m.done:.2f})")


async def recheck_promises(user: User, since: datetime.datetime) -> None:
    """What ``user`` wrote since ``since`` against the promises alone: a call is understood minutes after it ended."""
    since = since if since.tzinfo else since.replace(tzinfo=clock.get_timezone())
    items = [i for i in _own.get(user.id, ()) if (cards.parse_local(i["at"]) or since) >= since]
    if items:
        await check(user, items, tasks_too=False)


async def check(user: User, items: Sequence[Mapping[str, Any]], *,
                only_task: Optional[str] = None, tasks_too: bool = True) -> Dict[str, Outcome]:
    """Check things that happened to ``user`` (``{key, text, source, at, ref_type, ref_id}``)
    against their open tasks (``only_task``: against that task alone) and act on each (the table
    in the module's docstring). Returns key → :class:`Outcome` for the items that got a row."""
    asked = _clean(items)
    out: Dict[str, Outcome] = {}
    with users.acting_as(user):
        if not asked or not service.has_tasks(user):
            return out
        said = {} if only_task else {p["id"]: p for p in promises(user)}
        matches = await matching.match(user, list(asked.values()), only_task=only_task, promises=list(said.values()), tasks_too=tasks_too)
        for key, m in matches.items():
            try:
                if m.task_id in said:
                    _promise(user, asked[key], m, said[m.task_id])
                    continue
                outcome = await _apply(user, asked[key], m)
            except Exception as e:
                logger.warning(f"Evidence {key} about task {m.task_id} of user {user.id} failed: {e}", exc_info=True)
                continue
            if outcome is not None:
                out[key] = outcome
    return out


async def _apply(user: User, item: Mapping[str, Any], m: matching.Match) -> Optional[Outcome]:
    """Act on one item the model says is about task ``m.task_id``."""
    task = service.get_task(user, m.task_id)
    if task is None or task.get("status") != "needs_action":
        return None
    happened, created = cards.parse_local(item["at"]), helpers.parse_time(task.get("created_at"))
    state = decide(m.about, m.done, before_task=bool(happened and created and happened < created),
                   by=str(item.get("by") or ""))
    if state is None:
        return None
    ref_type, ref_id = item["ref_type"], item["ref_id"]
    has_ref = bool(ref_type and ref_id)
    earlier: List[Dict[str, Any]] = []
    if has_ref:
        with connection() as conn:
            # scoped: the task was read for this user above (service.get_task)
            if conn.execute("SELECT 1 FROM task_links WHERE task_id = ? AND ref_type = ? AND ref_id = ? "
                            "AND role = 'origin'", (task["id"], ref_type, ref_id)).fetchone():
                return None
            earlier = [dict(r) for r in conn.execute(
                "SELECT * FROM task_evidence WHERE user_id = ? AND task_id = ? AND ref_type = ? AND ref_id = ?",
                (user.id, task["id"], ref_type, ref_id))]
        if any(r["state"] in ANSWERED for r in earlier):
            return None
        kept = next((r for r in earlier if _RANK.get(r["state"], 0) >= _RANK[state]), None)
        if kept is not None:
            return _outcome(kept, task["title"])
        if m.about >= LINK_ABOUT:
            links.link_task(task["id"], ref_type, ref_id, ROLE)
    if state == COMPLETED:
        try:
            service.complete_task(user, task["id"], done_by="dana", done_why=m.why)
        except (LookupError, service.ReadOnly):
            return None
    row = {"id": str(uuid.uuid4()), "user_id": user.id, "task_id": task["id"], "at": _now(),
           "source": item["source"], "ref_type": ref_type, "ref_id": ref_id,
           "summary": " ".join(item["text"].split())[:SUMMARY_CHARS], "about": m.about, "done": m.done, "why": m.why,
           "state": state,
           "before": json.dumps({k: task.get(k) for k in ("triggers", "snooze_count", "updated_at")}, ensure_ascii=False)
           if state == COMPLETED else ""}
    before = latest(user, task["id"], PROPOSED) if state == PROPOSED else None
    _keep(user, row, earlier)
    if state == COMPLETED:
        await _announce(user, task, row)
    elif state == PROPOSED and not (before and clock.now() - (helpers.parse_time(before["at"]) or clock.now()) < ASKS_FOR):
        await _ask(user, task, row)
    logger.info(f"Task {task['id']} of user {user.id}: {state} by {ref_type or 'an event'} {ref_id} "
                f"(about {m.about:.2f}, done {m.done:.2f})")
    return _outcome(row, task["title"])


def _keep(user: User, row: Mapping[str, Any], earlier: Sequence[Mapping[str, Any]] = ()) -> None:
    """Store evidence ``row`` in place of ``earlier`` ones about the same thing."""
    with connection() as conn:
        for r in earlier:
            conn.execute("DELETE FROM task_evidence WHERE id = ? AND user_id = ?", (r["id"], user.id))
        if row["state"] == PROPOSED:
            # One open proposal per task: the older one stays as a thing about the task.
            conn.execute("UPDATE task_evidence SET state = ? WHERE user_id = ? AND task_id = ? AND state = ?",
                         (LINKED, user.id, row["task_id"], PROPOSED))
        # scoped: the row carries this user's id (its callers build it)
        conn.execute(f"INSERT INTO task_evidence ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                     tuple(row.values()))
        conn.commit()


def reason(row: Mapping[str, Any]) -> str:
    """An evidence row in words: "<why> · <source>"."""
    return " · ".join(x for x in (str(row.get("why") or "").strip(), str(row.get("source") or "").strip()) if x)


async def _announce(user: User, task: Mapping[str, Any], row: Mapping[str, Any]) -> None:
    """Dana marked ``task`` done: its reminder leaves the user's devices at once, an Undo is registered,
    and Dana says so as the user chose for ``tasks.marked_done`` (docs/speak.md)."""
    task_id, title = str(task["id"]), str(task.get("title") or "")
    undoable.safe_record(f"Marked “{title[:60]}” done", lambda: _undo_completed(user, task_id), "task_evidence")
    try:
        await notify.send(user, notify.Message(kind="reminder_clear", data={"task_id": task_id}))
        await speak.say(user, speak.Say("tasks.marked_done", key=str(row["id"]), title=f"Done: {title}",
                                        text="Not done? Open Dana.", why=reason(row) or "It looks done",
                                        link="/tasks", data={"task_id": task_id}))
    except Exception as e:
        logger.warning(f"Telling user {user.id} that task {task_id} was marked done failed: {e}")


def question(task_id: str) -> str:
    """The Now card that asks whether the task is done; the key of the same thing among what needs the user."""
    return f"taskdone:{task_id}"


def question_tag(task_id: str) -> str:
    return f"taskdone-{task_id}"


async def _ask(user: User, task: Mapping[str, Any], row: Mapping[str, Any]) -> None:
    """Ask at once whether ``task`` is done: a card on the watch answered with one press, else the phone's notification."""
    task_id, title, why = str(task["id"]), helpers.one_line(task.get("title") or ""), reason(row)
    item, until = question(task_id), clock.now() + ASKS_FOR
    data = {"title": f"Done? {cards.clip(title, 150)}", "text": why, "tag": question_tag(task_id), "channel": "messages",
            wrist.KEY: wrist.card(question_tag(task_id), title, why, kicker="Done?", options=[wrist.act("Done", item, "done")],
                                  no=wrist.act("Not yet", item, "dismiss"), talk=("task", task_id), until=until)}
    try:
        await speak.say(user, speak.Say(
            QUESTION, key=str(row["id"]), title=data["title"], text=why, why="Something that happened looks like it", until=until,
            link="/tasks", card=item, data={"task_id": task_id},
            message=notify.Message(text=f"{data['title']}\n{why}", kind="notify", data=data, card=item, hours=ASKS_FOR.total_seconds() / 3600)))
    except Exception as e:
        logger.warning(f"Asking user {user.id} whether task {task_id} is done failed: {e}")


def still_asks(user: User, task_id: str) -> bool:
    """Whether "done?" still waits for ``user``'s answer about the task."""
    return any(p["task_id"] == task_id for p in proposals(user))


def still_marked(user: User, task_id: str) -> bool:
    """Whether ``user``'s task is still done, by Dana."""
    task = service.get_task(user, task_id) or {}
    return task.get("status") == "completed" and task.get("done_by") == "dana"


# --- The tasks add-on's own sources, batched --------------------------------------------------

def offer(user: User, item: Mapping[str, Any]) -> bool:
    """Queue one thing that happened to ``user`` for their next batched :func:`check` (in
    :data:`BATCH_SECONDS`). False, and nothing queued, when they have no open task or no text."""
    if not str(item.get("text") or "").strip() or not service.has_tasks(user):
        return False
    if item.get("by") == YOU:
        _own.setdefault(user.id, deque(maxlen=OWN_KEPT)).append(dict(item))
    if not matching.has_open_tasks(user) and not promises(user):
        return False
    _pending.setdefault(user.id, []).append(dict(item))
    timer = _timers.get(user.id)
    if timer is None or timer.done():
        try:
            _timers[user.id] = asyncio.get_running_loop().create_task(_later(user))
        except RuntimeError:
            pass  # no loop (a script): flush() runs it
    return True


async def _later(user: User) -> None:
    await asyncio.sleep(BATCH_SECONDS)
    _timers.pop(user.id, None)
    try:
        await flush(user)
    except Exception as e:
        logger.warning(f"Checking what happened to user {user.id} against their tasks failed: {e}", exc_info=True)


async def flush(user: User) -> Dict[str, Outcome]:
    """Check what :func:`offer` queued for ``user`` now (the batch timer, and tests)."""
    timer = _timers.pop(user.id, None)
    if timer is not None and timer is not asyncio.current_task():
        timer.cancel()
    items = _pending.pop(user.id, [])
    return await check(user, items) if items else {}
