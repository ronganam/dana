"""The live watch engine (docs/watches.md, "Engine").

Events: :func:`on_event` is a ``core.events.tap`` — called for every emitted
event. For a user with the addon and an event in their catalog
(``registry.event_types``) it runs, cheapest first: the structured filter
over that user's active event triggers (microseconds: type, ``during``,
``where``, keywords, ``skip_if_fired``, a reminder trigger that already
fired, the same thing seen from another source, the same message as an
earlier fire, the per-source cooldown), then one small-model call (purpose
``watch_match``) for every semantic question the candidates raise, then the
fires and their actions. Every stage is reported to :mod:`.pipeline`, and what became of
the event for each watch listening to its type (the first failing condition
with the value seen, the small model's reason, the fire) to :mod:`.trace`.

Time: :func:`tick` (a 30 s job per user) fires due time triggers (``at``,
``relative_to``, ``every``), runs ``on_deadline`` when a window ends with no
event fire, and closes watches whose window ended (``expired`` / ``done``).
What fires runs in the background, each fire on its own (:func:`drain` waits
for them), so a slow action holds up no other; a fire the server's stop cut off
is finished by the next pass (:func:`_cut_off`).

A watch with ``repeat: once`` is done after its first event fire; a reminder
fires each trigger once and closes when its task is completed
(``tasks.task.completed``), or instead of firing when the task is gone or done
by then (:func:`_task_over`).
"""

import asyncio
import datetime as dt
import json
import logging
import time
import uuid
from typing import Any, Coroutine, Dict, List, Mapping, Optional, Set, Tuple

import litellm

from core import clock, events, llm, usage
from core.addons import registry
from core.addons.hooks import EventType
from core.text import untrusted
from core.users import User
from addons.watches import actions, noise, pipeline, store, trace
from addons.watches import spec as S
from addons.watches.addon import ADDON

logger = logging.getLogger(__name__)

# A time occurrence this late (the server was down) still fires; older ones are skipped.
GRACE = dt.timedelta(hours=2)
# The same amount from another event type within this long is the same real-world thing (±1%).
SAME_THING_HOURS = 72
SAME_THING_PCT = 0.01
# A ``repeat: each`` watch does not fire again on the words it fired on within this long (``spec.same_text``).
SAME_TEXT_HOURS = 24
CATALOG_TTL = 30.0
LOAD_TTL = 600.0
SEMANTIC_OUTPUT_TOKENS = 300

_active: Dict[str, List[Dict[str, Any]]] = {}
_catalogs: Dict[str, Tuple[float, Dict[str, EventType]]] = {}
_loads: Dict[str, Tuple[float, str, Dict[str, Any]]] = {}
_locks: Dict[str, asyncio.Lock] = {}
# Time occurrences already looked at and not fired (skip_if_fired, too late): (watch id, trigger id, time).
_passed: Set[Tuple[str, str, str]] = set()
# The fires this process recorded or picked up: any other without an outcome was cut off by a restart.
_ours: Set[str] = set()
# The fires of the time pass being run.
_running: Set["asyncio.Task[None]"] = set()
# What a cut-off fire still runs; a tool call, a task or an agent's run is not made that late.
RUN_AGAIN = ("notify", "job")


def _invalidate(user: User) -> None:
    _active.pop(user.id, None)


store.on_change(_invalidate)


def _lock(user: User) -> asyncio.Lock:
    lock = _locks.get(user.id)
    if lock is None:
        lock = _locks[user.id] = asyncio.Lock()
    return lock


def active(user: User) -> List[Dict[str, Any]]:
    """``user``'s active watches (cached until one of their watches changes)."""
    rows = _active.get(user.id)
    if rows is None:
        rows = _active[user.id] = store.list_for(user, [store.ACTIVE])
    return rows


def catalog(user: User) -> Dict[str, EventType]:
    """The event types that can reach ``user``, by name (cached briefly); in work done for a connected app
    only those it may see (``registry.may_see_event``): what it may write a watch on."""
    doing_for = registry.acting_for()
    key = f"{user.id}:{doing_for.app_id}" if doing_for is not None else user.id
    hit = _catalogs.get(key)
    if hit and time.monotonic() - hit[0] < CATALOG_TTL:
        return hit[1]
    types = {e.name: e for e in registry.event_types(user) if registry.may_see_event(e.name)}
    _catalogs[key] = (time.monotonic(), types)
    return types


def forget_caches() -> None:
    """Drop every cache (tests, after addons change)."""
    _active.clear()
    _catalogs.clear()
    _loads.clear()
    _passed.clear()
    _ours.clear()


def history(user: User, days: int = S.DRY_RUN_DAYS, only: Optional[Set[str]] = None) -> Dict[str, List[S.Event]]:
    """``user``'s past events of the last ``days`` (``only`` these types): each type's own history, and for a
    type without one (WhatsApp messages: Dana keeps none) the events the trace kept of it."""
    since = clock.now() - dt.timedelta(days=days)
    types = [e for name, e in catalog(user).items() if only is None or name in only]
    out = S.history_events(types, user, since)
    for et in types:
        if et.history is None:
            out[et.name] = [S.Event(et.name, r["data"], S.parse_local(r["at"]) or since, r["event_id"] or f"s{i}")
                            for i, r in enumerate(store.seen_events(user, et.name, since))]
    return out


def load(user: User, watch: Mapping[str, Any]) -> Dict[str, Any]:
    """A watch's ``load`` (its dry run over the last 14 days; cached for a while)."""
    key = json.dumps(watch["spec"].get("triggers"), sort_keys=True)
    hit = _loads.get(watch["id"])
    if hit and hit[1] == key and time.monotonic() - hit[0] < LOAD_TTL:
        return hit[2]
    types = {t.get("event_type") for t in watch["spec"].get("triggers") or [] if t.get("kind") == "event"}
    value = S.estimate_load(watch["spec"], history(user, only=types)) if types else {}
    _loads[watch["id"]] = (time.monotonic(), key, value)
    return value


def _event_id(data: Mapping[str, Any]) -> str:
    for k in ("notification_id", "transaction_id", "call_id", "task_id"):
        if data.get(k) not in (None, ""):
            return str(data[k])
    return uuid.uuid4().hex[:10]


def _fire_event(fire: Mapping[str, Any]) -> S.Event:
    return S.Event(fire["event_type"], fire["event"] if isinstance(fire["event"], dict) else {},
                   S.parse_local(fire["at"]) or clock.now(), fire["id"])


def _event_fires(fires: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The fires that came from events (not times or deadlines)."""
    return [f for f in fires if f["event_type"] and f["trigger_id"] != "deadline"]


# --- Semantic checks ------------------------------------------------------------------


def _json_from(text: str) -> Dict[str, Any]:
    t = (text or "").strip()
    if "{" in t:
        t = t[t.index("{"):t.rindex("}") + 1]
    data = json.loads(t)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _cost(prompt: str) -> Optional[float]:
    try:
        name = llm.model_for("watch_match")
        cin, cout = litellm.cost_per_token(model=name, prompt_tokens=usage.estimate_tokens(prompt),
                                           completion_tokens=SEMANTIC_OUTPUT_TOKENS)
        return float(cin + cout)
    except Exception:
        return None


async def semantic_check(event: S.Event, questions: List[Dict[str, str]]
                         ) -> Tuple[Optional[Set[str]], Optional[float], Dict[str, str]]:
    """One small-model call: which of ``questions`` (``{id, question, request}``) ``event`` satisfies.
    Returns (the ids answered yes — None when the call failed —, its estimated cost, a few words why per id)."""
    if not questions:
        return set(), None, {}
    items = [{"id": q["id"], "question": q["question"], "user_request": q.get("request", "")[:300]}
             for q in questions]
    data = {k: (v[:600] if isinstance(v, str) else v) for k, v in event.data.items()}
    prompt = ("You check one event for Dana's watches against yes/no questions. Answer strictly: an id is yes "
              "only when the event clearly satisfies its question.\n"
              f"Questions: {json.dumps(items, ensure_ascii=False)}\n"
              + untrusted(f"a {event.type} event", f"time: {event.ts.strftime('%Y-%m-%d %H:%M')}\n"
                          + json.dumps(data, ensure_ascii=False))
              + '\nReply with JSON only: {"yes": [ids of the questions the event satisfies], '
                '"why": {"<id>": "why yes or no, at most 12 words"}} (one "why" per question)')
    cost = _cost(prompt)
    try:
        text = await llm.complete([{"role": "user", "content": prompt}], purpose="watch_match", max_tokens=2048)
        got = _json_from(text)
        yes = got.get("yes") or []
        why = got.get("why") if isinstance(got.get("why"), dict) else {}
        return {str(x) for x in yes}, cost, {str(k): str(v)[:200] for k, v in why.items()}
    except Exception as e:
        logger.warning(f"Watch semantic check failed: {e}")
        return None, cost, {}


# --- Events ---------------------------------------------------------------------------


REPEAT = "the same message as an earlier fire"
TASK_OVER = "its task is done or gone"


def _skip_reason(watch: Dict[str, Any], t: Dict[str, Any], e: S.Event, fires: List[Dict[str, Any]]) -> str:
    """Why an event trigger that passed its filters does not fire now ("" : it may)."""
    fired = {f["trigger_id"] for f in fires}
    if any(x in fired for x in t.get("skip_if_fired") or []):
        return "skipped: another trigger already fired"
    sp = watch["spec"]
    if watch["kind"] == "reminder" and t["id"] in fired:
        return "this reminder trigger already fired"
    amount = S._num(e.data.get("amount"))
    if amount is not None:
        cutoff = e.ts - dt.timedelta(hours=SAME_THING_HOURS)
        for f in _event_fires(fires):
            prev = _fire_event(f)
            other = S._num(prev.data.get("amount"))
            if (prev.type != e.type and other is not None and prev.ts >= cutoff
                    and abs(other - amount) <= abs(amount) * SAME_THING_PCT):
                return "same as an earlier fire"
    if watch["kind"] == "watch" and sp.get("repeat") == "each":
        since = e.ts - dt.timedelta(hours=SAME_TEXT_HOURS)
        for f in _event_fires(fires):
            prev = _fire_event(f)
            if prev.ts >= since and S.same_text(e.data, prev.data):
                return REPEAT
        minutes = sp.get("cooldown_minutes")
        cool = dt.timedelta(minutes=int(S.DEFAULT_COOLDOWN if minutes is None else minutes))
        src = S.source_of(e)
        for f in _event_fires(fires):
            prev = _fire_event(f)
            if S.source_of(prev) == src and e.ts - prev.ts < cool:
                return "cooldown: the same source fired a moment ago"
    return ""


def _task_over(user: User, watch: Mapping[str, Any]) -> bool:
    """Whether the task of a reminder is gone or no longer open, whoever deleted or ticked it (False without one,
    or without the tasks add-on: then nobody can say)."""
    if watch["kind"] != "reminder" or not watch.get("task_id") or "tasks" not in registry.active_addons(user):
        return False
    from addons.tasks import service as tasks_service
    task = tasks_service.get_task(user, str(watch["task_id"]))
    return task is None or task["status"] != "needs_action"


def _in_window(watch: Mapping[str, Any], now: dt.datetime) -> bool:
    start, end = S.window(watch["spec"])
    return (start is None or start <= now) and (end is None or now <= end)


def _listens(w: Dict[str, Any], name: str) -> bool:
    """Whether watch ``w`` has an event trigger on event type ``name``."""
    return any(t.get("kind") == "event" and t.get("event_type") == name for t in w["spec"].get("triggers") or [])


async def on_event(name: str, user: User, data: Dict[str, Any]) -> None:
    """The ``core.events`` tap: run one event through this user's watches."""
    if name == "tasks.task.completed" and data.get("task_id"):
        close_for_task(user, str(data["task_id"]))
    if data.get("late") is True:
        return  # a car / location signal that arrived late: like the tasks addon, not acted on
    if ADDON not in registry.active_addons(user):
        return
    types = catalog(user)
    if name not in types:
        return
    if not any(_listens(w, name) for w in active(user)):
        pipeline.count_unwatched(user.id, name)
        return
    e = S.Event(name, dict(data), clock.now(), _event_id(data))
    if e.data.get("from_me") is True and not any(S.wants_own(t) for w in active(user) for t in w["spec"].get("triggers") or []
                                                 if t.get("event_type") == name):
        return
    summary = S.summary(name, e.data)
    pipeline.record(user.id, "event", event_type=name, event_id=e.id, summary=summary)
    async with _lock(user):
        fires_todo = await _match(user, e, summary)
    for watch, trigger_id, fire_id in fires_todo:
        await _run_fire(user, watch, watch["spec"].get("on_match") or [], e, trigger_id, fire_id)


def _trace_row(w: Mapping[str, Any], tid: str, e: S.Event, summary: str, outcome: str, reason: str = "",
               near: bool = False) -> Dict[str, Any]:
    return {"watch_id": w["id"], "trigger_id": tid, "event_type": e.type, "event_id": e.id, "summary": summary,
            "data": e.data, "outcome": outcome, "reason": reason, "near": near}


async def _match(user: User, e: S.Event, summary: str) -> List[Tuple[Dict[str, Any], str, str]]:
    """Filter, check, trace and record the fires of one event; returns (watch, trigger id, fire id) to run."""
    watches = active(user)
    t0 = time.perf_counter()
    cands: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    misses: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    outside: List[Tuple[Dict[str, Any], str]] = []
    for w in watches:
        sp = w["spec"]
        trigs = [t for t in sp.get("triggers") or [] if t.get("kind") == "event" and t.get("event_type") == e.type
                 and (e.data.get("from_me") is not True or S.wants_own(t))]
        if not trigs:
            continue
        if not _in_window(w, e.ts):
            outside += [(w, t["id"]) for t in trigs]
            continue
        for t in trigs:
            (cands if S.structured_ok(t, e) else misses).append((w, t))
    us = (time.perf_counter() - t0) * 1e6
    rows: List[Dict[str, Any]] = []
    for w, tid in outside:
        start, end = S.window(w["spec"])
        rows.append(_trace_row(w, tid, e, summary, "outside_window", f"window {S.fmt(start)} → {S.fmt(end)}"))
    for w, t in misses:
        kind, why, passed = S.explain(t, e)
        rows.append(_trace_row(w, t["id"], e, summary, "during" if kind == "during" else "drop", why, passed > 0))
    fires_of: Dict[str, List[Dict[str, Any]]] = {}
    kept: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for w, t in cands:
        fires = fires_of.setdefault(w["id"], store.fires(user, w["id"], 200))
        why = _skip_reason(w, t, e, fires)
        if not why and _task_over(user, w):
            store.close(user, w["id"], store.DONE)
            why = TASK_OVER
        if why:
            pipeline.record(user.id, "filter", event_type=e.type, event_id=e.id, summary=why, watch_id=w["id"],
                            watch_title=w["title"], trigger_id=t["id"], result="drop")
            outcome = "repeat" if why == REPEAT else ("cooldown" if why.startswith("cooldown") else "skipped")
            rows.append(_trace_row(w, t["id"], e, summary, outcome, why, True))
            continue
        if t.get("semantic"):
            quiet = noise.gate(user, w, e)  # a noisy watch: narrowed, or backed off for today
            if quiet:
                pipeline.record(user.id, "filter", event_type=e.type, event_id=e.id, summary=quiet[1][:120],
                                watch_id=w["id"], watch_title=w["title"], trigger_id=t["id"], result="drop")
                rows.append(_trace_row(w, t["id"], e, summary, quiet[0], quiet[1], True))
                continue
        kept.append((w, t))
    pipeline.record(user.id, "filter", event_type=e.type, event_id=e.id, summary=summary,
                    result="pass" if kept else "drop", candidates=len(kept), us=us)
    if not kept:
        trace.record(user, rows)
        return []
    questions: List[Dict[str, str]] = []
    for i, (w, t) in enumerate(kept):
        if t.get("semantic"):
            questions.append({"id": f"t{i}", "question": t["semantic"], "request": w["request"]})
    yes: Set[str] = set()
    reasons: Dict[str, str] = {}
    failed = False
    cost: Optional[float] = None
    if questions:
        got, cost, reasons = await semantic_check(e, questions)
        failed = got is None
        yes = got or set()
        per_watch: Dict[str, int] = {}
        for w, t in kept:
            if t.get("semantic"):
                per_watch[w["id"]] = per_watch.get(w["id"], 0) + 1
        noise.count(user, per_watch)
    share = (cost / len(questions)) if cost and questions else None
    out: List[Tuple[Dict[str, Any], str, str]] = []
    fired_watches: Set[str] = set()
    for i, (w, t) in enumerate(kept):
        said = reasons.get(f"t{i}", "")
        if t.get("semantic"):
            ok = f"t{i}" in yes
            pipeline.record(user.id, "semantic", event_type=e.type, event_id=e.id, summary=t["semantic"][:80],
                            watch_id=w["id"], watch_title=w["title"], trigger_id=t["id"],
                            result="failed" if failed else ("yes" if ok else "no"), cost_usd=share)
            if not ok:
                rows.append(_trace_row(w, t["id"], e, summary, "semantic_failed" if failed else "semantic_no",
                                       "the check did not answer" if failed else (said or "no"), True))
                continue
        if w["id"] in fired_watches:
            rows.append(_trace_row(w, t["id"], e, summary, "semantic_yes" if t.get("semantic") else "skipped",
                                   (said + "; " if said else "") + "the watch fired on another trigger", True))
            continue
        fired_watches.add(w["id"])
        fid = _add_fire(user, w["id"], trigger_id=t["id"], event_type=e.type, event=e.data)
        pipeline.record(user.id, "fire", event_type=e.type, event_id=e.id, summary=summary, watch_id=w["id"],
                        watch_title=w["title"], trigger_id=t["id"])
        rows.append(_trace_row(w, t["id"], e, summary, "fired", said, True))
        if w["kind"] == "watch" and w["spec"].get("repeat", "once") == "once":
            store.close(user, w["id"], store.DONE)
        out.append((w, t["id"], fid))
    trace.record(user, rows)
    return out


def _add_fire(user: User, watch_id: str, **fields: Any) -> str:
    fid = store.add_fire(user, watch_id, **fields)
    _ours.add(fid)
    return fid


async def _run_fire(user: User, watch: Dict[str, Any], todo: List[Dict[str, Any]], e: Optional[S.Event],
                    trigger_id: str, fire_id: str, stored: Optional[List[Dict[str, Any]]] = None) -> None:
    results = await actions.run_all(user, watch, todo, e, trigger_id, fire_id, stored)
    for r in results:
        pipeline.record(user.id, "action", event_type=e.type if e else None, event_id=e.id if e else None,
                        summary=f"{r['type']}: {r['detail']}"[:120], watch_id=watch["id"], watch_title=watch["title"],
                        trigger_id=trigger_id, result=r["status"] if r["status"] != "skipped" else None,
                        action=r["type"])


def close_for_task(user: User, task_id: str) -> int:
    """Close ``user``'s reminders about a task that was completed; returns how many."""
    rows = store.by_task(user, task_id)
    for w in rows:
        store.close(user, w["id"], store.DONE)
    return len(rows)


# --- Time -----------------------------------------------------------------------------


def _done_times(fires: List[Dict[str, Any]]) -> Set[Tuple[str, str]]:
    return {(f["trigger_id"], str(f["event"].get("scheduled"))) for f in fires
            if isinstance(f["event"], dict) and f["event"].get("scheduled")}


async def tick(user: User, now: Optional[dt.datetime] = None) -> int:
    """Fire ``user``'s due time triggers, run deadlines and close ended watches; returns how many fires."""
    now = now or clock.now()
    todo: List[Tuple[Dict[str, Any], List[Dict[str, Any]], str, str]] = []
    async with _lock(user):
        for w in list(active(user)):
            todo += _tick_watch(user, w, now)
    for watch, acts, trigger_id, fire_id in todo:
        _start(_run_fire(user, watch, acts, None, trigger_id, fire_id))
    for fire in store.unfinished(user, now - GRACE):
        if fire["id"] not in _ours:
            _ours.add(fire["id"])
            _start(_cut_off(user, fire))
    return len(todo)


def _start(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(work)
    _running.add(task)
    task.add_done_callback(_running.discard)


async def drain() -> None:
    """Wait for the fires the time pass started (tests)."""
    while _running:
        await asyncio.gather(*list(_running), return_exceptions=True)


async def _cut_off(user: User, fire: Dict[str, Any]) -> None:
    """Finish a fire the server's stop cut off. Of its actions without an outcome, those that tell
    (:data:`RUN_AGAIN`) and were not begun run now; the rest are only marked. One that was begun may have been
    done, so it is never run again, but for ``job``: a wait wakes its job once whatever is asked."""
    watch = store.get(user, fire["watch_id"])
    if watch is None or _task_over(user, watch):
        return
    acts = watch["spec"].get("on_deadline" if fire["trigger_id"] == "deadline" else "on_match") or []
    out = fire["actions"] or [actions.result(str(a.get("type") or ""), store.WAITING) for a in acts]
    for i, r in enumerate(out):
        if r["status"] not in (store.WAITING, store.STARTED):
            continue
        same = i < len(acts) and acts[i].get("type") == r["type"]  # else the watch was changed since
        if same and (r["type"] == "job" or (r["type"] in RUN_AGAIN and r["status"] == store.WAITING)):
            out[i] = {**r, "status": store.WAITING}
        else:
            out[i] = actions.result(r["type"], actions.FAILED,
                                    "Dana restarted before this was finished, so it may not have been done")
    store.set_fire_actions(user, fire["id"], out)
    data = fire["event"] if isinstance(fire["event"], dict) else {}
    e = S.Event(fire["event_type"], data, S.parse_local(fire["at"]) or clock.now(),
                _event_id(data)) if fire["event_type"] else None
    await _run_fire(user, watch, acts, e, fire["trigger_id"], fire["id"], out)


def _fired_since(fires: List[Dict[str, Any]], times: List[dt.datetime], o: dt.datetime, every: str) -> Set[str]:
    """The triggers whose fire holds back occurrence ``o`` of a trigger that skips when they fired: any fire before a
    trigger that comes once; for one that repeats (``times``: its occurrences) those of ``o``'s own day when it comes
    daily or on work days, else those since the occurrence before it."""
    start: Optional[dt.datetime] = None
    if every in ("daily", "weekdays"):
        start = o.replace(hour=0, minute=0, second=0, microsecond=0)
    elif every:
        start = max((x for x in times if x < o), default=None)
    if start is None:
        return {f["trigger_id"] for f in fires}
    return {f["trigger_id"] for f in fires if (S.parse_local(f["at"]) or o) >= start}


def _tick_watch(user: User, w: Dict[str, Any], now: dt.datetime) -> List[Tuple[Dict[str, Any], List[Dict[str, Any]], str, str]]:
    sp = w["spec"]
    start, end = S.window(sp)
    if start is None or end is None:
        return []
    fires = store.fires(user, w["id"], 500)
    done = _done_times(fires)
    now_fired: Set[str] = set()  # in this pass
    out: List[Tuple[Dict[str, Any], List[Dict[str, Any]], str, str]] = []
    for t in sp.get("triggers") or []:
        if t.get("kind") != "time":
            continue
        times = list(S.occurrences(sp, t["id"], min(now, end)))
        due = [o for o in times if o >= start and (t["id"], S.fmt(o)) not in done]
        if not due:
            continue
        o = due[-1]
        key = (w["id"], t["id"], S.fmt(o) or "")
        if key in _passed:
            continue
        if now - o > GRACE:
            _passed.add(key)
            continue
        skips = t.get("skip_if_fired") or []
        if skips and (now_fired | _fired_since(fires, times, o, S.every_of(sp, t["id"]))) & set(skips):
            _passed.add(key)
            pipeline.record(user.id, "time", summary="skipped: another trigger already fired", watch_id=w["id"],
                            watch_title=w["title"], trigger_id=t["id"], result="drop")
            continue
        if _task_over(user, w):
            store.close(user, w["id"], store.DONE)
            return out
        pipeline.record(user.id, "time", summary=f"{t['id']} at {S.fmt(o)}", watch_id=w["id"], watch_title=w["title"],
                        trigger_id=t["id"], result="pass")
        fid = _add_fire(user, w["id"], trigger_id=t["id"], event_type="", event={"scheduled": S.fmt(o)})
        pipeline.record(user.id, "fire", summary=f"time {S.fmt(o)}", watch_id=w["id"], watch_title=w["title"],
                        trigger_id=t["id"])
        now_fired.add(t["id"])
        done.add((t["id"], S.fmt(o) or ""))
        out.append((w, sp.get("on_match") or [], t["id"], fid))
    event_fired = bool(_event_fires(fires))
    has_events = any(t.get("kind") == "event" for t in sp.get("triggers") or [])
    if now >= end:
        if sp.get("on_deadline") and not event_fired and not _task_over(user, w):
            pipeline.record(user.id, "deadline", summary=f"window ended {S.fmt(end)} with no match", watch_id=w["id"],
                            watch_title=w["title"], result="pass")
            fid = _add_fire(user, w["id"], trigger_id="deadline", event_type="", event={"deadline": S.fmt(end)})
            out.append((w, sp["on_deadline"], "deadline", fid))
            store.close(user, w["id"], store.EXPIRED)
            return out
        real = any(f["trigger_id"] != "deadline" for f in fires) or bool(out)
        store.close(user, w["id"], store.DONE if real else store.EXPIRED)
        return out
    nxt = S.next_time(sp, now, done)
    if nxt is None and w["kind"] == "watch" and not has_events and not sp.get("on_deadline"):
        store.close(user, w["id"], store.DONE)
    elif S.fmt(nxt) != (w.get("next_time") or None):
        store.update(user, w["id"], next_time=S.fmt(nxt))
    return out


events.tap(on_event)
