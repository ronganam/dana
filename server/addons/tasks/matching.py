"""Comparing things with a user's open tasks: one model call for several items
(docs/tasks-and-triggers.md, "Already on the list" and "Noticing it is done").

An item is a to-do about to be added (``kind`` ``todo``) or something that
happened (``kind`` ``event``: a notification, the user's own message, a
payment, a call). The model gets the whole open list (the tasks the user
created and may change, at most :data:`MAX_TASKS`, most recently touched
first) and answers per item the one task it is about, or none, with three
probabilities: ``same`` (a to-do that is the same errand), ``about`` (the
same matter) and ``done`` (the event shows it was done, or no longer needs
doing). Tasks and items are often in different languages, so nothing is
filtered by words first; what the answers mean for a task is decided by the
callers, in code (``tools.add_task``, :mod:`.evidence`).

The purpose ``task_match`` is background work on the background model: while
the monthly budget holds it, with no open task, or when the model fails or
answers something unusable, :func:`match` returns ``{}`` (never a guess).
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence

from core import budget, clock, llm, user_profile
from core.addons import sharing
from core.db import connection
from core.text import untrusted
from core.users import User
from addons.tasks import service

logger = logging.getLogger(__name__)

PURPOSE = "task_match"
KINDS = ("todo", "event")
MAX_TASKS = 60     # open tasks in one prompt
ITEM_CHARS = 600   # of an item's text
NOTE_CHARS = 200   # of a task's note
WHY_CHARS = 160
TIMEOUT_SECONDS = 25.0


@dataclass(frozen=True)
class Match:
    """The open task an item is about, with the model's answers (0-1 each)."""
    task_id: str
    title: str
    same: float
    about: float
    done: float
    why: str


def plain_title(title: str) -> str:
    """A task's title without its leading emoji."""
    return re.sub(r"^\W+", "", (title or "").strip()) or (title or "").strip()


def open_tasks(user: User, only_task: Optional[str] = None) -> List[Dict[str, Any]]:
    """The open tasks an item of ``user``'s is compared with: those they created, can see and may
    change, most recently touched first, at most :data:`MAX_TASKS`; or just ``only_task`` (any open
    task they may change)."""
    where, args = service.visible_sql(user)
    if only_task:
        where, args = f"{where} AND t.id = ?", [*args, only_task]
    else:
        where, args = f"{where} AND t.created_by = ?", [*args, user.id]
    with connection() as conn:
        rows = [dict(r) for r in conn.execute(
            f"SELECT t.* FROM tasks t WHERE t.status = 'needs_action' AND {where} "
            "ORDER BY t.updated_at DESC, t.created_at DESC LIMIT ?", (*args, MAX_TASKS * 2))]
    return [t for t in rows if service.level_of(user, t) != sharing.READ][:MAX_TASKS]


def has_open_tasks(user: User) -> bool:
    """Whether ``user`` has any open task an item could be about."""
    return bool(open_tasks(user))


def _task_line(ref: str, task: Mapping[str, Any]) -> str:
    out: Dict[str, Any] = {"id": ref, "title": plain_title(str(task.get("title") or ""))}
    note = " ".join(str(task.get("description") or "").split())
    if note:
        out["note"] = note[:NOTE_CHARS]
    if task.get("due_date"):
        out["due"] = str(task["due_date"])[:16]
    if task.get("created_at"):
        out["created"] = str(task["created_at"])[:10]
    return json.dumps(out, ensure_ascii=False)


def _item_line(item: Mapping[str, Any]) -> str:
    out = {"key": item["key"], "kind": item["kind"], "text": item["text"]}
    for field in ("by", "source", "at"):
        if item.get(field):
            out[field] = str(item[field])[:80]
    return json.dumps(out, ensure_ascii=False)


def clean_items(items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """``items`` as the prompt takes them: a key, a kind of :data:`KINDS` and a text (clipped);
    those without one are left out, a repeated key keeps its first item."""
    out: Dict[str, Dict[str, Any]] = {}
    for it in items or []:
        key, text = str(it.get("key") or "").strip(), " ".join(str(it.get("text") or "").split())
        if not key or not text or it.get("kind") not in KINDS or key in out:
            continue
        out[key] = {"key": key, "kind": it["kind"], "text": text[:ITEM_CHARS],
                    "by": str(it.get("by") or ""), "source": str(it.get("source") or ""),
                    "at": str(it.get("at") or "")}
    return list(out.values())


def build_prompt(user: User, tasks: Sequence[Mapping[str, Any]], items: Sequence[Mapping[str, Any]]) -> str:
    """The prompt for ``items`` against ``tasks`` (named ``t1``…), written for ``user``."""
    who = user_profile.for_user(user)
    me = who.first_name or "the user"
    listed = "\n".join(_task_line(f"t{i + 1}", t) for i, t in enumerate(tasks))
    new = "\n".join(_item_line(it) for it in items)
    return f"""{who.name}'s assistant keeps {who.possessive} reminders: the list of what {me} has to do. It compares new things with the open reminders, so nothing is on the list twice and a reminder that was taken care of gets closed.

{who.about()}Now: {clock.describe_now()}

The open reminders, one JSON object a line (id, title, note, due, created):
{untrusted(f"{me}'s reminders (their notes may quote other people's messages)", listed)}

The new things, one JSON object a line. kind "todo": a to-do about to be added to the list. kind "event": something that happened (a notification on {who.possessive} phone, a message, a payment, a call); "You" in a text is {me}.
{untrusted("new to-dos and events (notifications, messages, payments, calls)", new)}

For each new thing pick the ONE open reminder it is most about, or none: most things are about none of them. The reminders and the new things are often in different languages (a reminder in English, a message in Hebrew): compare what they mean, never their words.
Answer each with the probability (0 to 1) that the answer is yes:
- same (a todo; 0 for an event): the new to-do is the same errand as the reminder: doing one takes care of the other. A different step of the same matter (order it / pick it up) is not the same errand.
- about: it is about the same matter as the reminder: the same parcel, booking, payment, document, appointment, person's request.
- done (an event; 0 for a todo): the event shows {me} already did what the reminder says, or that it no longer needs doing (collected, paid, sent, confirmed received, cancelled, someone else did it). An event that only announces it, reminds of it or asks for it again is not done. "by" says who wrote an event: "you" ({me}), "app" (an app, a shop, a bank, a service) or "person" (someone else). A short message from another person ("done", "I took it", "it's set") that does not itself say what it is about is about none of the reminders, however well it would fit one.
- why: a few words, in English, a person can check ("the shop confirmed the parcel was collected").

JSON only: {{"items": [{{"key": "<the new thing's key>", "task": "<the reminder's id, or empty when none fits>", "same": <0-1>, "about": <0-1>, "done": <0-1>, "why": "<a few words>"}}]}}, one per new thing."""


def _schema() -> Dict[str, Any]:
    item = {"type": "object",
            "properties": {"key": {"type": "string"}, "task": {"type": "string"}, "same": {"type": "number"},
                           "about": {"type": "number"}, "done": {"type": "number"}, "why": {"type": "string"}},
            "required": ["key", "task", "same", "about", "done", "why"]}
    return {"type": "object", "properties": {"items": {"type": "array", "items": item}}, "required": ["items"]}


def _probability(value: Any) -> Optional[float]:
    """A model's 0-1 answer; None for anything else (a word, a number out of range, a boolean)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= float(value) <= 1.0:
        return None
    return float(value)


def read_answer(data: Any, tasks: Sequence[Mapping[str, Any]],
                items: Sequence[Mapping[str, Any]]) -> Dict[str, Match]:
    """The model's answer as key → :class:`Match`: only items that were asked about, naming one
    of ``tasks``, with three usable probabilities; anything else is left out."""
    by_ref = {f"t{i + 1}": t for i, t in enumerate(tasks)}
    kinds = {it["key"]: it["kind"] for it in items}
    out: Dict[str, Match] = {}
    answers = data.get("items") if isinstance(data, dict) else None
    for a in answers if isinstance(answers, list) else []:
        if not isinstance(a, dict):
            continue
        key, task = str(a.get("key") or ""), by_ref.get(str(a.get("task") or "").strip())
        same, about, done = (_probability(a.get(q)) for q in ("same", "about", "done"))
        if key not in kinds or key in out or task is None or same is None or about is None or done is None:
            continue
        todo = kinds[key] == "todo"
        out[key] = Match(task_id=task["id"], title=str(task.get("title") or ""), same=same if todo else 0.0,
                         about=about, done=0.0 if todo else done,
                         why=" ".join(str(a.get("why") or "").split())[:WHY_CHARS])
    return out


async def match(user: User, items: Sequence[Mapping[str, Any]], *,
                only_task: Optional[str] = None, promises: Sequence[Mapping[str, Any]] = (),
                tasks_too: bool = True) -> Dict[str, Match]:
    """For each of ``items`` (``{key, kind: "todo" | "event", text, source, at}``) the open task of
    ``user``'s it is about (``only_task``: compared with that task alone); keys about none are
    absent. ``promises``: what they said on calls they would do, compared like the tasks (alone without
    ``tasks_too``). ``{}`` without a model call when nothing can be compared, and when the model fails."""
    asked = clean_items(items)
    if not asked or budget.holds(PURPOSE):
        return {}
    tasks = [*(open_tasks(user, only_task) if tasks_too else []), *promises]
    if not tasks:
        return {}
    try:
        data = await llm.complete_json(build_prompt(user, tasks, asked), _schema(), purpose=PURPOSE, source="tasks",
                                       ref=f"task_match:{len(asked)}", effort="low", timeout=TIMEOUT_SECONDS,
                                       attempts=2)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.warning(f"Comparing {len(asked)} item(s) with the open tasks of user {user.id} failed: {e}")
        return {}
    return read_answer(data, tasks, asked)
