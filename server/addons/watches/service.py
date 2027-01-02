"""Creating, changing and describing a user's watches — what the tools and
the HTTP routes share (docs/watches.md)."""

import copy
import logging
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core import authorship, clock, notify, speak, undo
from core.addons import Follow, may_see, registry
from core.connector import apps as connector_apps, scope as connector_scope
from core.users import User
from addons.watches import actions, compiler, engine, noise, standing, store, suggest
from addons.watches import spec as S

logger = logging.getLogger(__name__)


class Invalid(ValueError):
    """A spec or change that is refused; ``errors`` says why."""

    def __init__(self, errors: List[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def watch_json(user: User, row: Mapping[str, Any], with_load: bool = True) -> Dict[str, Any]:
    """A watch as the API answers it."""
    sp = row["spec"]
    return {"id": row["id"], "title": row["title"], "kind": row["kind"], "status": row["status"],
            "request": row["request"], "spec": sp, "created_at": row["created_at"],
            "window": {"start": sp.get("window_start"), "end": sp.get("window_end")},
            "fires_count": row["fires_count"], "last_fired_at": row["last_fired_at"], "next_time": row["next_time"],
            "task_id": row["task_id"], "load": engine.load(user, row) if with_load else {},
            # model checks asked for it, and whether it is noisy (addons/watches/noise.py)
            "checks": int(row.get("checks") or 0), "noise": noise.describe(row),
            # the job this watch waits for (a job's wait, docs/jobs.md "Waits"), else None
            "job": job_of(user, sp),
            # the connected app it was made for ({id, name}; name "" once the app is removed), else None
            "app": made_by(user, row),
            # the calls the user was offered to stop being asked about: [{id, words, detail, on}] (standing.py)
            "standing": standing.payload(user, row),
            # when Dana last looked at what it follows (a page), and why she paused it herself ("" when she did not)
            "looked_at": _looked(user, row), "paused_why": paused_why(row)}


def paused_why(row: Mapping[str, Any]) -> str:
    """Why Dana paused watch ``row`` herself (:func:`stop`), "" when she did not or it is on again."""
    return str(row["spec"].get(S.PAUSED_WHY) or "") if row["status"] == store.PAUSED else ""


def followed(user: User, sp: Mapping[str, Any]) -> List[Tuple[Dict[str, Any], Follow]]:
    """The triggers of ``sp`` on something Dana goes to look at herself (a page), each with how."""
    types = engine.catalog(user)
    out = []
    for t in sp.get("triggers") or []:
        et = types.get(str(t.get("event_type"))) if t.get("kind") == "event" else None
        if et is not None and et.follow is not None:
            out.append((t, et.follow))
    return out


def _looked(user: User, row: Mapping[str, Any]) -> Optional[str]:
    if row["status"] != store.ACTIVE:
        return None
    times = [follow.looked(user, v) for t, follow in followed(user, row["spec"])
             for v in S.pinned_values([{"spec": {"triggers": [t]}}], t["event_type"], follow.field) or []]
    return max((t for t in times if t), default=None)


async def start(user: User, sp: Dict[str, Any]) -> str:
    """Before a watch with spec ``sp`` runs: ask whether what it follows can be followed (``Follow.start``, which may
    change its trigger); returns what is worth telling the user ("" nothing).

    Raises:
        Invalid: it can not be, in plain words.
    """
    notes = []
    for trigger, follow in followed(user, sp):
        try:
            notes.append(await follow.start(user, trigger))
        except ValueError as e:
            raise Invalid([str(e)]) from None
    return " ".join(n for n in notes if n)


def made_by(user: User, row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """``{id, name, usable}`` of the connected app watch ``row`` was made for (name "" once the app is gone;
    ``usable`` False once it is paused, expired or removed, or only reads now: the watch then stays paused,
    ``set_status``),
    else None."""
    app_id = row.get("app_id")
    if not app_id:
        return None
    app = connector_apps.get(user, app_id)
    return {"id": app_id, "name": app.name if app is not None else "",
            "usable": bool(app is not None and app.usable and app.acts)}


def outside_app(user: User, sp: Mapping[str, Any]) -> List[str]:
    """What of spec ``sp`` work done for a connected app may not use, in words (empty: nothing, and always for
    Dana's own work): an event of an add-on it may not see, a tool it does not have, a task without the tasks
    add-on, a job."""
    if registry.acting_for() is None:
        return []
    types, tools = engine.catalog(user), compiler.available_tools(user)
    out = [f"{t.get('event_type')} events" for t in sp.get("triggers") or []
           if t.get("kind") == "event" and t.get("event_type") not in types]
    acts = [a for k in ("on_match", "on_deadline") for a in sp.get(k) or [] if isinstance(a, Mapping)]
    out += [f"the tool {a.get('tool')}" for a in acts if a.get("type") == "tool" and a.get("tool") not in tools]
    if not may_see("tasks") and (sp.get("kind") == "reminder"
                                 or any(a.get("type") in ("create_task", "complete_task") for a in acts)):
        out.append("tasks")
    out += ["a job" for a in acts if a.get("type") == "job"][:1]
    return out


def app_sees(user: User, row: Mapping[str, Any]) -> bool:
    """Whether the current work may see watch ``row``: Dana's own work every watch; work done for a connected
    app its own watches and the user's own whose every event is one it may see (never another app's)."""
    doing_for = registry.acting_for()
    if doing_for is None:
        return True
    if row.get("app_id"):
        return row["app_id"] == doing_for.app_id
    return all(registry.may_see_event(str(t.get("event_type"))) for t in row["spec"].get("triggers") or []
               if t.get("kind") == "event")


def job_of(user: User, sp: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """``{id, title}`` of the job a watch's ``job`` action wakes (the jobs add-on's ``job_title`` provider);
    None for an ordinary watch, or when the job is gone or the add-on is off for ``user``."""
    ids = S.job_ids(sp)
    if not ids:
        return None
    hook = registry.provider("job_title", user)
    try:
        title = hook.func(user, ids[0]) if hook is not None else None
    except Exception:
        logger.warning(f"job_title failed for job {ids[0]}", exc_info=True)
        title = None
    return {"id": ids[0], "title": title} if title else None


def fire_json(f: Mapping[str, Any]) -> Dict[str, Any]:
    """One fire as the API answers it."""
    return {"id": f["id"], "at": f["at"], "trigger_id": f["trigger_id"], "event_type": f["event_type"] or None,
            "event": f["event"], "actions": [{"type": a.get("type"), "status": a.get("status"),
                                              "detail": a.get("detail", ""), "run_id": a.get("run_id"),
                                              "session_id": a.get("session_id")}
                                             for a in f["actions"] if a.get("status") not in (store.WAITING, store.STARTED)]}


def trace_json(t: Mapping[str, Any]) -> Dict[str, Any]:
    """One trace row as the API answers it."""
    return {"id": t["id"], "at": t["at"], "trigger_id": t["trigger_id"], "event_type": t["event_type"] or None,
            "event_id": t["event_id"] or None, "summary": t["summary"], "outcome": t["outcome"],
            "reason": t["reason"], "near": t["near"], "data": t["data"]}


def _next(sp: Mapping[str, Any]) -> Optional[str]:
    return S.fmt(S.next_time(sp, clock.now(), set()))


async def _with_task(user: User, sp: Dict[str, Any], task_id: Optional[str]) -> Optional[str]:
    """A reminder's task: the one it has, else a new one through the tasks addon (None: no tasks addon)."""
    if sp.get("kind") != "reminder":
        return task_id
    if task_id:
        return task_id
    return await actions.create_task(user, sp.get("task_title") or sp["title"])


async def save_new(user: User, sp: Dict[str, Any], request: str, say_kind: str = "") -> Dict[str, Any]:
    """Store a validated spec as a new active watch (a reminder gets its task now); returns the row, with ``note``:
    what :func:`start` says of it. ``say_kind``: only from the ``watch_create`` provider (hooks.py); never kept on a
    watch a connected app made.

    Raises:
        Invalid: ``say_kind`` is not a kind of an add-on the user has, or what it follows can not be followed.
    """
    if say_kind and say_kind not in speak.kinds(user):
        raise Invalid([f"say_kind: {say_kind} is not something Dana says to this user"])
    note = await start(user, sp)
    task_id = await _with_task(user, sp, sp.get("task_id"))
    sp["task_id"] = task_id
    # Made in work for a connected app, or from its words (a turn that read them, the request not typed by the
    # user: core/authorship.py): the watch is that app's (actions.run_all).
    doing_for = registry.acting_for()
    app_id = doing_for.app_id if doing_for is not None else authorship.writer("", request)
    row = store.create(user, title=sp["title"], kind=sp["kind"], request=request, spec=sp, task_id=task_id,
                       next_time=_next(sp), app_id=app_id or None, say_kind=(say_kind or None) if not app_id else None)
    return {**row, "note": note}


async def create_from_text(user: User, text: str) -> Tuple[Dict[str, Any], compiler.Compiled]:
    """Compile ``text`` and store the watch.

    Raises:
        compiler.CompileError: no valid spec could be built.
        Invalid: what it follows (a page) can not be followed.
    """
    compiled = await compiler.compile_request(user, text)
    row = await save_new(user, compiled.spec, text)
    return row, compiled


def validate(user: User, raw: Any, budget: bool = True) -> Dict[str, Any]:
    """A spec given as is (the page's editor), validated for ``user`` (a semantic trigger over the daily budget
    on the last 14 days of real events is refused too, unless ``budget`` is False: a dry run).

    Raises:
        Invalid: what is wrong with it.
    """
    types = engine.catalog(user)
    sp, errors = S.validate(raw, clock.now(), types, compiler.available_tools(user),
                            S.known_values(types.values(), user), internal=True)
    for job_id in S.job_ids(sp) if not errors else []:
        if job_of(user, sp) is None or len(S.job_ids(sp)) > 1:
            errors.append(f"job {job_id}: a job action names one of your jobs (and needs the jobs add-on)")
            break
    if not errors and budget:
        kinds = {t.get("event_type") for t in sp["triggers"] if t.get("kind") == "event" and t.get("semantic")}
        if kinds:
            errors = S.load_errors(S.estimate_load(sp, engine.history(user, only=kinds)), sp)
    if errors:
        raise Invalid(errors)
    return sp


def _tells_the_same(old: Mapping[str, Any], new: Mapping[str, Any]) -> bool:
    """Whether a changed spec still does the same on the same events (only its conditions, time or title differ)."""
    def events(sp: Mapping[str, Any]) -> List[Tuple[Any, Any]]:
        return sorted({(str(t.get("kind")), str(t.get("event_type"))) for t in sp.get("triggers") or []})
    return (all((old.get(k) or []) == (new.get(k) or []) for k in ("on_match", "on_deadline"))
            and events(old) == events(new) and old.get("kind") == new.get("kind"))


async def set_spec(user: User, row: Mapping[str, Any], sp: Dict[str, Any]) -> Dict[str, Any]:
    """Replace a watch's spec with a validated one (keeps its task, re-arms its times). One that Dana told as she
    saw fit (``say_kind``) and does something else now is the user's own: from here it tells them every time.

    Raises:
        Invalid: what it follows (a page) can not be followed.
    """
    before = [t for t, _ in followed(user, row["spec"])]
    if row["status"] != store.ACTIVE or [t for t, _ in followed(user, sp)] != before:
        await start(user, sp)
    task_id = await _with_task(user, sp, row.get("task_id"))
    sp["task_id"] = task_id
    S.keep_words(row["spec"], sp)
    status = row["status"] if row["status"] in (store.ACTIVE, store.PAUSED) else store.ACTIVE
    noise.reset(user, row["id"])  # a changed watch is counted afresh
    out = store.update(user, row["id"], spec=sp, title=sp["title"], kind=sp["kind"], task_id=task_id,
                       next_time=_next(sp), status=status, closed_at=None,
                       say_kind=row.get("say_kind") if _tells_the_same(row["spec"], sp) else None)
    return out or dict(row)


async def change(user: User, row: Mapping[str, Any], words: str) -> Dict[str, Any]:
    """Change a watch by plain words (compiled again from its spec).

    A job's wait (a ``job`` action) keeps its job actions, its kind and ``repeat: once``: the
    compiler, which never writes one, changes only what it watches for.

    Raises:
        compiler.CompileError: no valid spec could be built.
        Invalid: what it follows (a page) can not be followed.
    """
    old = row["spec"]
    bound = {k: [a for a in old.get(k) or [] if a.get("type") == "job"] for k in ("on_match", "on_deadline")}
    if any(bound.values()):
        shown = {k: v for k, v in old.items() if k not in ("on_match", "on_deadline")}
        compiled = await compiler.compile_request(user, words, old=shown)
        compiled.spec.update(kind="watch", task_title="", repeat="once", on_match=bound["on_match"],
                             on_deadline=bound["on_deadline"])
    else:
        compiled = await compiler.compile_request(user, words, old=old)
    if registry.acting_for() is not None or authorship.writer("", words):  # not the user's own words
        compiled.spec[S.WORDS_BY] = "others"
    out = await set_spec(user, row, compiled.spec)
    store.update(user, row["id"], request=f"{row['request']}\n+ {words}".strip())
    return store.get(user, row["id"]) or out


def visible(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The watches a list shows: not the proposals of "Watch this" the user has not turned on."""
    return [r for r in rows if not suggest.hidden(r)]


async def enable(user: User, row: Mapping[str, Any]) -> Dict[str, Any]:
    """Turn a proposed watch on: its mark goes, a reminder gets its task, it becomes active.

    Raises:
        Invalid: what it follows (a page) can not be followed.
    """
    sp = {k: v for k, v in row["spec"].items() if k != suggest.MARK}
    return await set_spec(user, {**row, "status": store.ACTIVE}, sp)


async def resume(user: User, row: Mapping[str, Any]) -> Dict[str, Any]:
    """Turn a paused (or ended) watch on again (:func:`set_status`), once what it follows was looked at.

    Raises:
        Invalid: as :func:`set_status`; its time is over; what it follows (a page) can not be followed.
    """
    _may_resume(user, row)
    sp = dict(row["spec"])
    if over(row):
        raise Invalid([f"Its time is over (until {sp.get('window_end')}). Change until when, and it goes on."])
    if row["status"] != store.ACTIVE:
        await start(user, sp)
    return set_status(user, {**row, "spec": sp}, store.ACTIVE)


def stop(user: User, event_type: str, field: str, value: str, why: str) -> List[Dict[str, Any]]:
    """Dana pauses ``user``'s active watches that follow ``value`` (an event's ``field``: a page's address), because
    she can no longer look at it; ``why`` is shown with each until it is turned on again. Returns those paused."""
    out = []
    for row in store.list_for(user, [store.ACTIVE]):
        if value in (S.pinned_values([row], event_type, field) or []):
            out.append(store.update(user, row["id"], status=store.PAUSED, spec={**row["spec"], S.PAUSED_WHY: why})
                       or row)
    return out


def over(row: Mapping[str, Any]) -> bool:
    """Whether the watch's window has ended: turned on, it would only end again."""
    end = S.window(row["spec"])[1]
    return end is not None and end <= clock.now()


async def zone_renamed(user: User, old: str, new: str) -> int:
    """``user`` renamed a zone: their watches that wait for it by name follow. Returns how many changed. A watch
    knows a zone by its name alone, so one that did something without asking asks again, and the user is told."""
    n = 0
    asks: List[str] = []
    for row in store.list_for(user):
        sp = copy.deepcopy(row["spec"])
        for c in (c for t in sp.get("triggers") or [] if t.get("event_type") == "core.signal.location"
                  for c in t.get("where") or [] if c.get("field") in ("zone", "target")):
            c["value"] = "|".join(new if S.norm(v) == S.norm(old) else v for v in str(c.get("value") or "").split("|"))
        if sp != row["spec"]:
            if row["status"] in (store.ACTIVE, store.PAUSED) and any(x["on"] for x in standing.payload(user, row)):
                asks.append(f"“{row['title']}”")
            store.update(user, row["id"], spec=sp)
            n += 1
    if asks:
        text = (f"You renamed “{old}” to “{new}”. {', '.join(asks)} now {'asks' if len(asks) == 1 else 'ask'} you again "
                "before doing what you had allowed without asking.")
        await notify.send(user, notify.Message(f"👀 {text}", kind="notify", data={
            "title": "A watch asks you again", "text": text, "tag": "watch-asks-again", "channel": "updates"},
            about="watches.asks_again", label="A watch asks you again", lane="need"))
    return n


def _may_resume(user: User, row: Mapping[str, Any]) -> None:
    if row.get("app_id") and connector_scope.acting_app(user, row["app_id"]) is None:
        raise Invalid([ORPHAN])


def set_status(user: User, row: Mapping[str, Any], status: str) -> Dict[str, Any]:
    """Pause or resume a watch (resuming a closed one makes it active again). A watch a connected app made stays
    that app's for good (``app_id`` is never cleared: its request and spec are the app's words, and its fires
    are the app's work): while the app can no longer act (paused, expired or removed) it cannot be resumed,
    by anyone, anywhere.

    Raises:
        Invalid: a status other than active / paused, or resuming a watch whose app can no longer act.
    """
    if status not in (store.ACTIVE, store.PAUSED):
        raise Invalid(["status must be active or paused"])
    sp = {k: v for k, v in row["spec"].items() if k != S.PAUSED_WHY}
    if status == store.ACTIVE:
        _may_resume(user, row)
    out = store.update(user, row["id"], status=status, closed_at=None, spec=sp,
                       next_time=_next(sp) if status == store.ACTIVE else row["next_time"])
    return out or dict(row)


# Why a watch a connected app made cannot be turned on while that app can no longer act.
ORPHAN = ("This watch was made by a connected app that can no longer act for you, so it stays paused: what it "
          "does was written by that app. Delete it, or ask for a watch of your own.")


def delete(user: User, watch_id: str) -> Optional[str]:
    """Delete a watch; returns the undo id (None: not the user's)."""
    gone = store.delete(user, watch_id)
    if gone is None:
        return None
    return undo.record(f"Deleted watch “{gone['title']}”", lambda: store.restore(user, gone), source="delete_watch")


def describe(row: Mapping[str, Any]) -> str:
    """A watch in a few lines for the agent: title, status, window, triggers in words, what it cannot do."""
    sp = row["spec"]
    lines = [f"“{row['title']}” (ID: {row['id']}, {row['kind']}, {row['status']}, "
             f"{sp.get('window_start')} → {sp.get('window_end')}, {sp.get('repeat')}"
             + (f", fired {row['fires_count']}×" if row["fires_count"] else "") + ")"]
    if row.get("app_id"):
        app = connector_apps.by_id(str(row["app_id"]))
        lines.append("  made by a connected app that acts like Dana: it acts only with that app's tools, as the "
                     "user's own watch does" if app is not None and app.as_user
                     else "  made by a connected app: it acts only with that app's tools and asks first")
    lines += [f"  - {d}" for d in S.describe(sp)]
    if row.get("say_kind"):
        lines.append("  set up by Dana: she picks when to tell it, or only shows it (the screen What Dana noticed)")
    acts = [a.get("type") for a in sp.get("on_match") or []]
    lines.append(f"  then: {', '.join(acts)}" + (f"; if nothing by the end: "
                                                    f"{', '.join(a.get('type') for a in sp['on_deadline'])}"
                                                    if sp.get("on_deadline") else ""))
    if row.get("task_id"):
        lines.append(f"  task: {row['task_id']}")
    if paused_why(row):
        lines.append(f"  Dana paused it: {paused_why(row)}")
    if sp.get("unsupported"):
        lines.append(f"  cannot do: {sp['unsupported']}")
    return "\n".join(lines)
