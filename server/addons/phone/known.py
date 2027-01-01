"""What Dana already knows, before a suggestion reaches the user, and keeping suggestions current.

A new task / event suggestion (from a call) is checked against
what is already there: the user's open tasks, their pending suggestions and what
they dismissed in the last :data:`HOLD_DAYS` days. Measured on a month of a
real user's suggestions: about a third repeated something Dana already knew (the
same errand from a call, then from WhatsApp, then again; a to-do already on the
list worded differently), and the old fuzzy title match caught almost none of it.

The check, cheapest first (``docs/notifications.md``, "What Dana already knows"):

0. **The analysis points**: the prompt that made the suggestion listed the open
   tasks and pending suggestions, numbered, and the item names the one it is about
   (``payload.points_at``: :func:`pointed_item`).
1. **Candidates in code**: the item pointed at, then the known items that share a
   content word with the new one (Hebrew prefixes stripped, a common 4-letter stem
   counts) or whose titles are alike, then the open tasks made in the last
   :data:`RECENT_HOURS` hours even with no word in common ("collect the package"
   after "pick up the parcel", Hebrew after English: :func:`with_recent`); at most
   :data:`MAX_CANDIDATES`. None: nothing more is asked.
2. **Typed judgments**: two questions per (new, known) pair — the same errand? the
   same matter? — answered by TypeSafe (Jev; when the phone addon's TypeSafe key is
   set, one request per pair) or else by the background model (one call for all the
   pairs, purpose ``suggestion_match``). With TypeSafe, a pair it leaves unsettled
   (between :data:`BAND_LOW` and the threshold) goes to the background model too:
   the deeper look only where the cheap one could not tell.
3. **The decision, in code** (:func:`decide`), so it is visible and testable:

   ============================  =======================================================
   known item                    the new suggestion
   ============================  =======================================================
   open task, same ≥ FOLD,       ``fold``: not shown (dismissed, ``result_ref``
   nothing new                   ``known:task:<id>``)
   open task, same ≥ SAME or     ``update``: shown as kind ``task_update`` — "add this
   matter ≥ MATTER               to <task>" (a note, a due date), or a new task anyway
   pending suggestion, same or   ``supersede``: shown; the older one is dismissed with
   matter                        ``result_ref`` ``superseded:<new id>``
   dismissed < HOLD_DAYS ago,    ``hold``: not shown (dismissed, ``known:dismissed:<id>``)
   same, nothing new
   anything else                 ``new``: shown as before
   ============================  =======================================================

   "Nothing new" = the new one brings no date the known one lacks. A failed judge
   never hides anything (``new``).

Choices stay visible: a folded, held, superseded or retired suggestion is an
ordinary dismissed one with its reason in ``result_ref`` (and ``payload.known``),
restorable like any other (``POST /api/suggestions/{id}/restore``); none of them
counts as the user's own decision in the prompts' feedback.

Keeping suggestions current (:func:`retire_passed`, hourly; :func:`on_task_created`):
a pending suggestion whose moment passed (an event that started, a due date gone)
is retired (``result_ref`` ``passed``); one the user then wrote as a task of their
own is folded into it (``known:task:<id>``): a new task is judged against the
pending suggestions that share a word with it and those made in the
:data:`RECENT_HOURS` hours before it, at most :data:`MAX_TASK_PAIRS` pairs.
"""
from __future__ import annotations

import asyncio
import datetime
import difflib
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core import budget, clock, llm, usage, user_profile
from core.db import connection
from core.text import untrusted
from core.users import User
from addons.phone.notifications import judges
from addons.phone.notifications.triage import TriageError
from addons.phone.suggestions import RESTORED

logger = logging.getLogger(__name__)

PURPOSE = "suggestion_match"
JOB = "notifications"
# Noul thresholds (TypeSafe's suggested 0.7, tuned on the replay: docs/notifications.md).
SAME = 0.7       # the same errand
MATTER = 0.8     # the same matter (a step of it, an update about it)
FOLD = 0.9       # so surely the same that, with nothing new, it is not shown at all
BAND_LOW = 0.5   # TypeSafe's answers between this and the threshold get a second look
HOLD_DAYS = 3    # a repeat of what the user dismissed this recently is held back
MAX_CANDIDATES = 5
RECENT_HOURS = 48    # a task and a suggestion this close in time are compared even with no word in common
MAX_TASK_PAIRS = 8   # how many pending suggestions a new task is judged against
# The kinds checked (an addon's own kinds, alerts: never).
KINDS = ("task", "event")

_STOP = set("""
את של עם על אל לגבי אם או גם כי זה זו הזה הזאת אני אתה את היא הוא הם לי לו לה שלי שלו שלה כל עוד רק מה מי איך מתי
איפה למה היום מחר אחרי לפני כדי בשביל עבור
the a an to for of with about and or in on at by from my your his her their it is be this that today tomorrow after
before
""".split())
# Generic verbs say what to do, not what it is about.
_VERBS = set("""
לבדוק לבחון לברר להחזיר תשובה לחזור לענות לשלוח לעדכן להתקשר לקבוע לתאם לסדר לטפל להגיש לשלם לקנות להזמין לאשר לבטל
לדבר לשאול להביא לקחת לאסוף להגיע ללכת לעשות להכין לחשוב לוודא להוריד להתקין להפעיל להדליק לכבות לרשום ליצור למצוא
check review reply answer send update call schedule fix pay buy order confirm cancel ask bring take pick get go do make
think verify download install activate create find set up remind
""".split())
_HE_PREFIX = "ולהבמשכ"
_HEBREW = re.compile(r"[֐-׿]+")


# --- Candidates (code only) ------------------------------------------------------------------

def _forms(word: str) -> set:
    """``word`` and, in Hebrew, what it may be without a one-letter prefix (ו / ה / ל / ב / מ / ש / כ,
    or ו and another) or a plural ending: "המנוי" → מנוי; "מנוי" keeps מנוי too (a prefix is a guess)."""
    out = {word}
    if _HEBREW.fullmatch(word):
        if len(word) > 3 and word[0] in _HE_PREFIX:
            out.add(word[1:])
            if word[0] == "ו" and len(word) > 4 and word[1] in _HE_PREFIX:
                out.add(word[2:])
        out |= {w[:-2] for w in list(out) if len(w) > 4 and w.endswith(("ים", "ות"))}
    return out


def content_words(text: str) -> set:
    """The words of ``text`` that say what it is about (stop words and generic verbs left out)."""
    out = set()
    for raw in re.findall(r"\w+", (text or "").lower()):
        if len(raw) < 2 or raw.isdigit() or _forms(raw) & (_STOP | _VERBS):
            continue
        out.add(raw)
    return out


def _alike_words(x: str, y: str) -> bool:
    fx, fy = _forms(x), _forms(y)
    return bool(fx & fy) or any(len(a) >= 4 and len(b) >= 4 and a[:4] == b[:4] for a in fx for b in fy)


def _shared(a: set, b: set) -> set:
    return {x for x in a for y in b if _alike_words(x, y)}


def _alike(a: str, b: str) -> float:
    strip = lambda s: re.sub(r"[^\w\s]", "", (s or "").lower()).strip()
    return difflib.SequenceMatcher(None, strip(a), strip(b)).ratio()


def candidates(text: str, items: Sequence[Dict[str, Any]], limit: int = MAX_CANDIDATES) -> List[Dict[str, Any]]:
    """The known ``items`` (``{text, …}``) worth asking about for a new item ``text``, best first."""
    mine = content_words(text)
    scored = []
    for it in items:
        common = _shared(mine, content_words(it["text"]))
        alike = _alike(text, it["text"])
        if common or alike >= 0.55:
            scored.append((len(common) + alike, it))
    scored.sort(key=lambda x: -x[0])
    return [it for _, it in scored[:limit]]


def _bare(title: str) -> str:
    """A task title without its leading emoji."""
    return re.sub(r"^[^\w]+", "", title or "").strip() or (title or "")


def _loads(raw: Any) -> Dict[str, Any]:
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except (TypeError, ValueError):
        return {}


def _origin(payload: Dict[str, Any]) -> str:
    return (payload.get("description") or "").split("\n")[0][:160]


def known_items(user: User, *, skip: Sequence[str] = ()) -> List[Dict[str, Any]]:
    """What ``user`` already has: open tasks, pending suggestions, suggestions they dismissed
    in the last :data:`HOLD_DAYS` days (not ones Dana retired). ``skip``: suggestion ids left out."""
    from addons.tasks import service as tasks_service  # the tasks addon may be off: then no tasks
    items: List[Dict[str, Any]] = []
    try:
        where, args = tasks_service.visible_sql(user, "")
        with connection() as conn:
            for r in conn.execute(f"SELECT id, title, description, due_date, triggers, created_at FROM tasks "
                                  f"WHERE status != 'completed' AND {where} ORDER BY updated_at DESC LIMIT 200", args):
                trig = _loads(r["triggers"])
                items.append({"type": "task", "id": r["id"], "text": _bare(r["title"]), "state": "open task",
                              "note": (r["description"] or "")[:300], "due": r["due_date"] or trig.get("time") or "",
                              "created": str(r["created_at"] or "")})
    except Exception as e:
        logger.debug(f"No tasks to check suggestions against: {e}")
    since = (datetime.datetime.now(datetime.timezone.utc)
             - datetime.timedelta(days=HOLD_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    with connection() as conn:
        rows = conn.execute(
            "SELECT id, kind, status, payload, resolved_at, created_at FROM call_suggestions WHERE user_id = ? "
            "AND kind IN ('task', 'event', 'task_update') AND (status = 'pending' OR (status = 'dismissed' "
            "AND result_ref IS NULL AND resolved_at >= ?)) ORDER BY created_at DESC LIMIT 200",
            (user.id, since)).fetchall()
    for r in rows:
        if r["id"] in skip:
            continue
        p = _loads(r["payload"])
        if not p.get("title"):
            continue
        items.append({"type": "suggestion", "id": r["id"], "text": p["title"],
                      "state": "pending suggestion" if r["status"] == "pending" else "dismissed suggestion",
                      "origin": _origin(p), "due": _moment(p) or "", "resolved_at": r["resolved_at"]})
    return items


# --- Judgments (TypeSafe, else the background model) -----------------------------------------

def questions() -> Dict[str, Any]:
    """The two questions asked about each (new, known) pair (made-up examples)."""
    return {
        "same": {"type": "noul", "instructions": "Is `new_todo` the same errand as `existing_todo`?",
                 "criteria": {"true": "Doing one would take care of the other, even when they are worded differently or "
                                      "one has more detail, e.g. 'buy an electric soap dispenser for Dad' and 'order two "
                                      "rechargeable soap pumps for Dad'",
                              "false": "They are separate things to do that only share a person, place or topic, e.g. "
                                       "'reply to Dan about Friday' and 'buy Dan a birthday present'"}},
        "matter": {"type": "noul", "instructions": "Are `new_todo` and `existing_todo` about the same matter?",
                   "criteria": {"true": "The same purchase, booking, appointment, payment, document, decision or problem, "
                                        "e.g. 'choose between two insurers for the dog' and 'get insurance for the dog'",
                                "false": "Different matters that share a person or a word, e.g. 'take the dog for a walk' "
                                         "and 'get insurance for the dog'"}},
    }


def pair_state(who: user_profile.Profile, new: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    """The state of one (new, known) pair, for TypeSafe."""
    me = who.first_name or "the user"
    _, _, his, _ = user_profile.pronoun_forms(who.pronoun)
    n: Dict[str, Any] = {"text": new["text"]}
    if new.get("origin"):
        n["where_it_came_from"] = new["origin"]
    if new.get("evidence"):
        n["words_it_came_from"] = new["evidence"][:300]
    e: Dict[str, Any] = {"text": item["text"], "state": item["state"]}
    if item.get("origin"):
        e["where_it_came_from"] = item["origin"]
    if item.get("note"):
        e["note"] = item["note"]
    return {"about": f"{me}'s assistant keeps {his} to-do list. It drafted `new_todo` and compares it with "
                     f"`existing_todo`, which it already knows about.",
            "new_todo": n, "existing_todo": e}


def _noul(answers: Dict[str, Any], q: str) -> Optional[float]:
    v = (answers.get(q) or {}).get("noul") if isinstance(answers.get(q), dict) else None
    return float(v) if isinstance(v, (int, float)) and 0 <= v <= 1 else None


async def _typesafe_pair(key: str, who: user_profile.Profile, new: Dict[str, Any],
                         item: Dict[str, Any]) -> Dict[str, float]:
    state, qs = pair_state(who, new, item), questions()
    started = time.perf_counter()
    tokens = usage.estimate_tokens({"state": state, "questions": qs})
    try:
        answers = await judges.send(state, qs, api_key=key)
        same, matter = _noul(answers, "same"), _noul(answers, "matter")
        if same is None or matter is None:
            raise TriageError("TypeSafe answer missing")
    except Exception as e:
        usage.record(kind="decision", purpose=PURPOSE, source="phone", ref=f"suggestion_match:{item['id']}",
                     provider="typesafe", model=judges.TYPESAFE_MODEL, input_tokens=tokens, cost=None, ok=False,
                     error=str(e)[:200], request={"state": state, "questions": qs}, ms=int((time.perf_counter() - started) * 1000))
        raise
    usage.record(kind="decision", purpose=PURPOSE, source="phone", ref=f"suggestion_match:{item['id']}",
                 provider="typesafe", model=judges.TYPESAFE_MODEL, input_tokens=tokens,
                 cost=usage.decision_cost(tokens), ms=int((time.perf_counter() - started) * 1000),
                 request={"state": state, "questions": qs}, answer=answers)
    return {"same": same, "matter": matter, "by": "typesafe"}


def build_prompt(who: user_profile.Profile, new: Dict[str, Any], items: Sequence[Dict[str, Any]]) -> str:
    """The background model's prompt: the same two questions, for every pair at once."""
    me = who.first_name or "the user"
    qs = questions()
    lines = [json.dumps({"id": f"c{i + 1}", "text": it["text"], "state": it["state"],
                         **({"where_it_came_from": it["origin"]} if it.get("origin") else {}),
                         **({"note": it["note"]} if it.get("note") else {})}, ensure_ascii=False)
             for i, it in enumerate(items)]
    new_line = json.dumps({"text": new["text"], "where_it_came_from": new.get("origin") or "",
                           "words_it_came_from": (new.get("evidence") or "")[:300]}, ensure_ascii=False)
    return f"""{me}'s assistant drafted a new to-do for {me} and checks it against what it already knows about, so it never suggests the same thing twice.

For each known item, answer two questions with the probability (0 to 1) that the answer is yes:
- same: {qs['same']['instructions'].replace('`new_todo`', 'the new to-do').replace('`existing_todo`', 'the known item')}
    yes: {qs['same']['criteria']['true']}
    no: {qs['same']['criteria']['false']}
- matter: {qs['matter']['instructions'].replace('`new_todo`', 'the new to-do').replace('`existing_todo`', 'the known item')}
    yes: {qs['matter']['criteria']['true']}
    no: {qs['matter']['criteria']['false']}

Answer with JSON only: {{"items": [{{"id": "c1", "same": <0-1>, "matter": <0-1>}}, …]}}, one per known item, its id as given.
{untrusted("the new to-do and the known items (written from other people's messages)", "New to-do: " + new_line + chr(10) + "Known items:" + chr(10) + chr(10).join(lines))}"""


def _schema() -> Dict[str, Any]:
    item = {"type": "object", "properties": {"id": {"type": "string"}, "same": {"type": "number"},
                                             "matter": {"type": "number"}}, "required": ["id", "same", "matter"]}
    return {"type": "object", "properties": {"items": {"type": "array", "items": item}}, "required": ["items"]}


async def _llm_pairs(who: user_profile.Profile, new: Dict[str, Any],
                     items: Sequence[Dict[str, Any]]) -> List[Optional[Dict[str, float]]]:
    data = await llm.complete_json(build_prompt(who, new, items), _schema(), job=JOB, purpose=PURPOSE,
                                   source="phone", ref=f"suggestion_match:{len(items)}", effort="low")
    by_id: Dict[str, Dict[str, float]] = {}
    for it in (data or {}).get("items") or []:
        if not isinstance(it, dict):
            continue
        same, matter = _noul({"s": {"noul": it.get("same")}}, "s"), _noul({"m": {"noul": it.get("matter")}}, "m")
        if same is not None and matter is not None:
            by_id[str(it.get("id"))] = {"same": same, "matter": matter, "by": "llm"}
    return [by_id.get(f"c{i + 1}") for i in range(len(items))]


def _threshold(item: Dict[str, Any]) -> float:
    return MATTER if item["state"] != "dismissed suggestion" else SAME


def unsettled(item: Dict[str, Any], a: Optional[Dict[str, float]]) -> bool:
    """TypeSafe's answer about ``item`` does not settle the table's row: worth the deeper look."""
    if not a:
        return False
    top = max(a["same"], a["matter"]) if item["state"] != "dismissed suggestion" else a["same"]
    return BAND_LOW <= top < _threshold(item) and a["same"] < SAME


async def judge(user: User, new: Dict[str, Any], items: Sequence[Dict[str, Any]]) -> List[Optional[Dict[str, float]]]:
    """The answers (``{same, matter, by}``, None: not answered) about each of ``items`` for ``new``."""
    if not items:
        return []
    who = user_profile.for_user(user)
    key = judges.api_key()
    if not key:
        if budget.holds(PURPOSE):
            return [None] * len(items)
        return await _llm_pairs(who, new, items)
    results = await asyncio.gather(*(_typesafe_pair(key, who, new, it) for it in items), return_exceptions=True)
    out: List[Optional[Dict[str, float]]] = []
    for r in results:
        if isinstance(r, asyncio.CancelledError):
            raise r
        if isinstance(r, BaseException):
            logger.warning(f"TypeSafe could not compare a suggestion: {r}")
            out.append(None)
        else:
            out.append(r)
    second = [i for i, (it, a) in enumerate(zip(items, out)) if unsettled(it, a)]
    if second and not budget.holds(PURPOSE):
        try:
            deeper = await _llm_pairs(who, new, [items[i] for i in second])
            for i, a in zip(second, deeper):
                if a is not None:
                    out[i] = a
        except Exception as e:
            logger.warning(f"The deeper look at a suggestion failed: {e}")
    return out


# --- The decision (code) ---------------------------------------------------------------------

def _moment(p: Dict[str, Any]) -> Optional[str]:
    """The date (YYYY-MM-DD) a suggestion is about: its event's start, due date or reminder time."""
    for v in (p.get("start"), p.get("due_date"), (p.get("triggers") or {}).get("time")
              if isinstance(p.get("triggers"), dict) else None):
        if isinstance(v, str) and re.match(r"\d{4}-\d{2}-\d{2}", v):
            return v[:10]
    return None


def brings_a_date(payload: Dict[str, Any], item: Dict[str, Any]) -> bool:
    """The new suggestion has a date the known item lacks (or another one)."""
    mine = _moment(payload)
    return bool(mine) and mine != str(item.get("due") or "")[:10]


def pointed_item(payload: Dict[str, Any], items: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The known item (an open task, a pending suggestion) the call analysis said the new suggestion
    is about (``payload.points_at``: addons/phone/calls/suggest.py), None when there is none."""
    pt = payload.get("points_at")
    if not isinstance(pt, dict) or not pt.get("id"):
        return None
    for it in items:
        if it["id"] == pt["id"] and it["type"] == pt.get("type") and it["state"] in ("open task", "pending suggestion"):
            return it
    return None


def with_pointed(cands: List[Dict[str, Any]], pointed: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The candidates to judge: the item the analysis pointed at first (when the word / title match
    missed it), then the others, at most :data:`MAX_CANDIDATES`."""
    if pointed is None or any(c is pointed for c in cands):
        return cands
    return [pointed, *cands][:MAX_CANDIDATES]


def _recent_since(now: Optional[datetime.datetime] = None) -> str:
    """The UTC moment :data:`RECENT_HOURS` hours ago, as the tables write ``created_at``."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return (now.astimezone(datetime.timezone.utc)
            - datetime.timedelta(hours=RECENT_HOURS)).strftime("%Y-%m-%d %H:%M:%S")


def with_recent(cands: List[Dict[str, Any]], items: Sequence[Dict[str, Any]],
                now: Optional[datetime.datetime] = None) -> List[Dict[str, Any]]:
    """The candidates to judge, then the open tasks made in the last :data:`RECENT_HOURS` hours (newest
    first) whatever their words, at most :data:`MAX_CANDIDATES` in all."""
    since = _recent_since(now)
    recent = sorted((it for it in items if it["state"] == "open task" and str(it.get("created") or "") >= since
                     and not any(c is it for c in cands)), key=lambda it: it["created"], reverse=True)
    return [*cands, *recent][:MAX_CANDIDATES]


def decide(payload: Dict[str, Any], judged: Sequence[Tuple[Dict[str, Any], Optional[Dict[str, float]]]],
           now: Optional[datetime.datetime] = None,
           pointed: Optional[Dict[str, Any]] = None) -> Tuple[str, Optional[Dict[str, Any]]]:
    """``new`` | ``fold`` | ``update`` | ``supersede`` | ``hold`` for the new suggestion ``payload``,
    and the known item it is about. ``judged``: (item, answers) pairs (answers None: not answered).
    ``pointed``: the item the analysis said it is about (:func:`pointed_item`); judged like the
    others, and when no judge answered about it, an update of that task / a newer version of that
    suggestion (shown: never hidden on the model's word alone)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    ranked = sorted([(it, a) for it, a in judged if a], key=lambda x: -max(x[1]["same"], x[1]["matter"]))
    for item, a in ranked:
        new_date = brings_a_date(payload, item)
        if item["state"] == "open task":
            if a["same"] >= FOLD and not new_date:
                return "fold", item
            if a["same"] >= SAME or a["matter"] >= MATTER:
                return "update", item
        elif item["state"] == "pending suggestion":
            if a["same"] >= SAME or a["matter"] >= MATTER:
                return "supersede", item
        elif item["state"] == "dismissed suggestion" and a["same"] >= SAME and not new_date:
            try:
                when = datetime.datetime.fromisoformat(str(item.get("resolved_at"))).replace(
                    tzinfo=datetime.timezone.utc)
            except ValueError:
                continue
            if now - when < datetime.timedelta(days=HOLD_DAYS):
                return "hold", item
    if pointed is not None and not any(a for it, a in judged if it is pointed):
        return ("update" if pointed["state"] == "open task" else "supersede"), pointed
    return "new", None


def pointer_answer(payload: Dict[str, Any]) -> Dict[str, Any]:
    """The record (``payload.known``) of a decision taken on the analysis' pointer alone."""
    return {"same": 0.0, "matter": 0.0, "by": "extract"}


# --- Applying it -----------------------------------------------------------------------------

def _set(conn, sid: str, **cols: Any) -> bool:
    """Write on a suggestion that is still pending. False: the user answered it meanwhile, and that stays."""
    sets = ", ".join(f"{k} = ?" for k in cols)
    # scoped: the caller read the row among the user's own suggestions
    return conn.execute(f"UPDATE call_suggestions SET {sets} WHERE id = ? AND status = 'pending'",
                        (*cols.values(), sid)).rowcount > 0


def _known(item: Dict[str, Any], a: Dict[str, float], action: str) -> Dict[str, Any]:
    return {"action": action, "type": item["type"], "id": item["id"], "title": item["text"],
            "same": round(a["same"], 2), "matter": round(a["matter"], 2), "by": a.get("by", "")}


def apply(user: User, row: Dict[str, Any], action: str, item: Optional[Dict[str, Any]],
          a: Optional[Dict[str, float]]) -> bool:
    """Carry out ``action`` on ``user``'s pending suggestion ``row``. True while it stays pending."""
    if action == "new" or item is None or a is None:
        return True
    p = dict(row["payload"])
    p["known"] = _known(item, a, action)
    with connection() as conn:
        if action in ("fold", "hold"):
            ref = f"known:task:{item['id']}" if action == "fold" else f"known:dismissed:{item['id']}"
            _set(conn, row["id"], status="dismissed", result_ref=ref, payload=json.dumps(p, ensure_ascii=False),
                 resolved_at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
            conn.commit()
            return False
        if action == "update":
            note = p.get("title") or ""
            if p.get("evidence"):
                note += f" — “{p['evidence']}”"
            update = {"title": p.get("title"), "task_id": item["id"], "task_title": item["text"], "note": note,
                      "description": p.get("description"), "evidence": p.get("evidence") or "",
                      "action_label": "Add to the reminder", "known": p["known"],
                      "original": {"kind": row["kind"], "payload": row["payload"]}}
            if _moment(row["payload"]) and not item.get("due"):
                update["due_date"] = _moment(row["payload"])
            pending = _set(conn, row["id"], kind="task_update", payload=json.dumps(update, ensure_ascii=False))
            conn.commit()
            return pending
        if action == "supersede":
            old = conn.execute("SELECT payload FROM call_suggestions WHERE id = ? AND user_id = ? AND status = 'pending'",
                               (item["id"], user.id)).fetchone()
            if old is None:
                return True
            op = _loads(old["payload"])
            if not _moment(p) and op.get("due_date"):
                p["due_date"] = op["due_date"]
            p["replaces"] = {"id": item["id"], "title": item["text"]}
            op["known"] = {**_known(item, a, "superseded"), "id": row["id"], "title": p.get("title")}
            if not _set(conn, row["id"], payload=json.dumps(p, ensure_ascii=False)):
                return False  # the new one was answered: the old one stays
            _set(conn, item["id"], status="dismissed", result_ref=f"superseded:{row['id']}",
                 payload=json.dumps(op, ensure_ascii=False),
                 resolved_at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
            conn.commit()
            return True
    return True


def _pending_of(user: User, call_id: str) -> List[Dict[str, Any]]:
    with connection() as conn:
        rows = conn.execute("SELECT id, kind, payload FROM call_suggestions WHERE user_id = ? AND source_type = 'call' "
                            "AND call_id = ? AND status = 'pending' AND kind IN ('task', 'event') ORDER BY rowid",
                            (user.id, call_id)).fetchall()
    return [{"id": r["id"], "kind": r["kind"], "payload": _loads(r["payload"])} for r in rows]


async def screen(user: User, call_id: str) -> int:
    """Check the new pending suggestions of ``user``'s call ``call_id`` against
    what they already have and act on each (:func:`decide`, :func:`apply`). Returns how many of
    that call's suggestions (of any kind) are still pending. Never raises: a failure leaves them
    as they were."""
    rows = _pending_of(user, call_id)
    later = [r["id"] for r in rows]
    for row in rows:
        later.remove(row["id"])
        try:
            p = row["payload"]
            new = {"text": p.get("title") or "", "origin": _origin(p), "evidence": p.get("evidence") or ""}
            items = known_items(user, skip=[row["id"], *later])
            pointed = pointed_item(p, items)
            cands = with_recent(with_pointed(candidates(new["text"], items), pointed), items)
            answers = await judge(user, new, cands) if cands else []
            action, item = decide(p, list(zip(cands, answers)), pointed=pointed)
            a = next((x for it, x in zip(cands, answers) if item is not None and it is item), None)
            if a is None and item is not None and item is pointed:
                a = pointer_answer(p)
            if action != "new":
                logger.info(f"Suggestion {row['id']} of user {user.id}: {action} ({item and item['type']} {item and item['id']})")
            apply(user, row, action, item, a)
        except Exception as e:
            logger.warning(f"Checking suggestion {row['id']} against what is known failed: {e}")
    with connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM call_suggestions WHERE user_id = ? AND source_type = 'call' "
                            "AND call_id = ? AND status = 'pending'", (user.id, call_id)).fetchone()[0]


# --- Keeping suggestions current -------------------------------------------------------------

def retire_passed(user: User, now: Optional[datetime.datetime] = None) -> int:
    """``user``'s pending suggestions whose moment passed go to the dismissed list
    (``result_ref`` ``passed``, restorable): an event that started, a due date before today,
    a reminder time more than a day ago without a due date. Not one the user brought back themselves.
    Returns how many."""
    now = now or clock.now()
    today = now.strftime("%Y-%m-%d")
    with connection() as conn:
        rows = conn.execute("SELECT id, kind, payload FROM call_suggestions WHERE user_id = ? AND status = 'pending' "
                            "AND kind IN ('task', 'event', 'task_update')", (user.id,)).fetchall()
        gone = []
        for r in rows:
            p = _loads(r["payload"])
            if p.get(RESTORED):
                continue
            start = p.get("start") if r["kind"] == "event" else None
            trig = p.get("triggers") if isinstance(p.get("triggers"), dict) else {}
            try:
                if start and datetime.datetime.fromisoformat(str(start)).replace(tzinfo=now.tzinfo) < now:
                    gone.append(r["id"])
                elif p.get("due_date") and str(p["due_date"])[:10] < today:
                    gone.append(r["id"])
                elif not p.get("due_date") and trig.get("time") and datetime.datetime.strptime(
                        str(trig["time"])[:16], "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo) < now - datetime.timedelta(days=1):
                    gone.append(r["id"])
            except ValueError:
                continue
        for sid in gone:
            _set(conn, sid, status="dismissed", result_ref="passed",
                 resolved_at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
        conn.commit()
    return len(gone)


async def on_task_created(user: User, task_id: str) -> int:
    """A task ``user`` just made: their pending suggestions of the same errand are folded into it
    (``known:task:<id>``): they wrote it themselves, or accepted another suggestion of it. Judged:
    the suggestions that share a word with the task, then those made in the last
    :data:`RECENT_HOURS` hours (the same thing in other words), :data:`MAX_TASK_PAIRS` at most.
    Those of the call the task came from are left alone. Returns how many were folded."""
    from addons.tasks import service as tasks_service
    task = tasks_service.get_task(user, task_id)
    if not task:
        return 0
    with connection() as conn:
        origins = {r["ref_id"] for r in conn.execute(
            "SELECT ref_id FROM task_links WHERE task_id = ? AND ref_type = 'call'", (task_id,))}
        rows = conn.execute("SELECT id, kind, payload, call_id, created_at FROM call_suggestions "
                            "WHERE user_id = ? AND status = 'pending' AND kind IN ('task', 'event') "
                            "ORDER BY created_at DESC LIMIT 30", (user.id,)).fetchall()
    item = {"type": "task", "id": task_id, "text": _bare(task["title"]), "state": "open task",
            "note": (task.get("description") or "")[:300], "due": task.get("due_date") or ""}
    since = _recent_since()
    worded, recent = [], []
    for r in rows:
        if r["call_id"] in origins:
            continue
        p = _loads(r["payload"])
        if candidates(p.get("title") or "", [item]):
            worded.append((r, p))
        elif str(r["created_at"] or "") >= since:
            recent.append((r, p))
    folded = 0
    for r, p in [*worded, *recent][:MAX_TASK_PAIRS]:
        try:
            [a] = await judge(user, {"text": p.get("title") or "", "origin": _origin(p),
                                     "evidence": p.get("evidence") or ""}, [item])
        except Exception as e:
            logger.warning(f"Comparing suggestion {r['id']} with the new task failed: {e}")
            continue
        if a and a["same"] >= SAME:
            apply(user, {"id": r["id"], "kind": r["kind"], "payload": p}, "fold", item, a)
            folded += 1
    return folded
