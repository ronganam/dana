"""What a watch does when it fires (docs/watches.md, "Actions").

Each action returns ``{type, status, detail, run_id, session_id}`` with status
``done``, ``held`` (waiting for the user's approval), ``failed`` or
``skipped``; an agent run that ended adds ``reply`` (what Dana told the user).

- ``notify``: ``core.notify.send``; a reminder goes as kind ``reminder`` like
  the tasks addon's, so phones show it full screen. A watch the user did not ask
  for (``say_kind``: an add-on's default watch) hands its words to
  ``core.speak`` instead (:func:`say_action`), which says them now, at a good
  moment, or only shows them.
- ``create_task`` / ``complete_task``: through ``registry.execute(user,
  "add_task" / "update_task")``, so the tasks addon stays its own.
- ``tool``: run at once when it neither asks nor acts outside Dana and the
  action says ``act_and_tell``, or when the user said to make this exact call
  without asking (``standing.py``); otherwise through an agent run, so the
  normal Approve card appears.
- ``job``: the watch is a job's wait (docs/jobs.md): ``registry.answer("job_wake", user, job_id,
  watch_id, "wait" | "deadline", event)`` wakes the job; no answer (the jobs add-on off, the job
  closed or gone) → ``skipped``.
- ``agent``: a run of Dana's agent for the user (``core.session_runner``) in
  the watch's own session ``watch-<watch id>`` titled "👀 <watch title>",
  never the shared thread. Its message starts with who the user is and how to
  reach them (``identity.py``). The triggering event is text others wrote,
  framed with ``core.text.untrusted``, so that run asks before every tool that
  acts outside Dana. ``ask_first`` without an event frames the watch's request
  the same way. An event that holds only what Dana measured herself (:func:`measured`:
  getting in the car, reaching a place the watch names, waking up) is not others' text: the user's own
  watch on it runs like one at a set time.

A watch made for a connected app (``app_id``, docs/watches.md "Made by a connected app")
runs every action as that app's work (core/connector/scope.py ``acting_for``): only the
app's tools, decided by the connector's policy for that app, its runs untrusted, never
``act_and_tell``. When the app is paused, expired or removed, the fire pauses the watch
and tells the user instead (:func:`run_all`); so does a fire on an event of an add-on the app
may not see. A watch of an app that acts like Dana at fire time (``ForApp.as_user``,
docs/connector.md "Acts like Dana") keeps the app's tools, add-ons and limits but otherwise fires
exactly as the user's own watch does (:func:`_app_rules` is false): a ``tool`` action may act and
tell, an ``agent`` action keeps its autonomy, its runs are judged as the user's.

A run waiting for an approval turns its live activity into the card (:func:`approval_activity`):
Approve only when the whole card fits what the activity shows and Dana's own agent asks
(``approval_text.approve_outside``), else Deny and a tap that opens it whole; the activity's Approve
answers only the call it showed (:func:`answer`). A run of a watch a connected app made never offers
Approve there, and :func:`answer` refuses one (``card_only``) whatever the client sent: it is approved
on its card, in the run's chat (docs/connector.md, "Approve only on the card").

One run at a time per watch: the agent runs of one user's watch go one after
another (:func:`start_agent` queues, in memory), so each sees in its session
and in its message what the earlier ones did ("What this watch already did in
the last 24 hours"). A run that waited :data:`WAIT_SECONDS` for its turn
fails. While the session holds an approval the user has not answered, the next
run uses ``watch-<id>-2`` (then ``-3``): a new message there would leave the
Approve card with nothing to resume. A run whose reply starts with
:data:`NOTHING_NEW` (the event was another copy of something already handled)
ends silently: no final on its live activity, the detail "nothing new: <why>".
"""

import asyncio
import datetime as dt
import json
import logging
import re
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from core import action_log, approval_text, budget, clock, live, notify, runs, session_runner, speak
from core.addons import loader, may_see, registry
from core.connector import apps as connector_apps, asks as connector_asks, scope as connector_scope
from core.session import create_new_session_db, get_pending, set_session_title
from core.text import untrusted
from core.users import User
from addons.watches import identity, pipeline, standing, store, trace
from addons.watches import spec as S
from addons.watches.addon import addon

logger = logging.getLogger(__name__)

DONE, HELD, FAILED, SKIPPED = "done", "held", "failed", "skipped"
_TASK_ID = re.compile(r"\(ID: ([^)]+)\)")
# The agent runs started by actions, kept until they end (they update their fire).
_followers: Set["asyncio.Task[Any]"] = set()
# One agent run at a time per (user id, watch id).
_turns: Dict[Tuple[str, str], asyncio.Lock] = {}
# How long a fire's agent run waits for its watch's earlier runs before it fails.
WAIT_SECONDS = 600.0
# The first line of a run's reply when the event was another copy of something the watch already handled.
NOTHING_NEW = "NOTHING_NEW"
EARLIER_HOURS = 24
EARLIER_FIRES = 8
REPLY_CHARS = 600


def result(kind: str, status: str, detail: str = "", run_id: Optional[str] = None,
           session_id: Optional[str] = None) -> Dict[str, Any]:
    """One action's outcome as a fire stores it (``run_id`` / ``session_id``: the agent run it started)."""
    return {"type": kind, "status": status, "detail": detail[:300], "run_id": run_id, "session_id": session_id}


def _event_lines(event: Optional[S.Event]) -> str:
    if event is None:
        return ""
    data = {k: (v[:600] if isinstance(v, str) else v) for k, v in event.data.items()}
    return f"{event.type} at {event.ts.strftime('%Y-%m-%d %H:%M')}: {json.dumps(data, ensure_ascii=False)}"


# ``{{field}}`` too: the watch builder sometimes writes the double-brace form (seen in production).
_FIELD = re.compile(r"\{\{?([a-z_][a-z0-9_]*)\}?\}")


def fill(text: str, event: Optional[S.Event]) -> str:
    """``text`` with each ``{field}`` the triggering event carries replaced by its value (others left as they are)."""
    if event is None:
        return text
    return _FIELD.sub(lambda m: str(event.data[m.group(1)]) if event.data.get(m.group(1)) not in (None, "")
                      else m.group(0), text)


async def notify_action(user: User, watch: Dict[str, Any], action: Dict[str, Any],
                        event: Optional[S.Event], trigger_id: str) -> Dict[str, Any]:
    """Tell the user (a reminder full screen on the phone, anything else as a notification); ``{field}`` in the
    text is the triggering event's value (:func:`fill`)."""
    text = fill(str(action.get("text") or watch["title"]).strip(), event)
    # Where this watch's messages show (docs/shade.md): each watch is a kind of its own.
    lane = {"about": f"watch.{watch['id']}", "label": f"Watch: {watch['title']}",
            "lane": "need" if action.get("urgency") == "now" or watch["kind"] == "reminder" else "know"}
    if watch["kind"] == "reminder":
        data = notify.reminder_data([{
            "task_id": str(watch.get("task_id") or ""), "task_title": watch["spec"].get("task_title") or text,
            "priority": "high" if action.get("urgency") == "now" else "medium", "trigger_type": "watch",
            "watch_id": watch["id"], "text": text}])
        message = notify.Message(f"🔔 {text}", kind="reminder", data={**data, "tag": f"watch-{watch['id']}"}, **lane,
                                 ref=f"task:{watch['task_id']}" if watch.get("task_id") else "")
    else:
        why = f"\n{S.summary(event.type, event.data)}" if event is not None else ""
        message = notify.Message(f"👀 {watch['title']}\n{text}{why}", kind="notify",
                                 data={"title": watch["title"][:200], "text": (text + why)[:4000],
                                       "tag": f"watch-{watch['id']}",
                                       "channel": "messages" if action.get("urgency") == "now" else "updates",
                                       "open": "/watching"}, **lane)
    sent = await notify.send(user, message)
    if any(sent.values()):
        return result("notify", DONE, ", ".join(k for k, v in sent.items() if v))
    return result("notify", FAILED, "no channel delivered it (no Telegram chat or phone)")


def _aware(value: Any) -> Optional[dt.datetime]:
    try:
        at = dt.datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


async def say_action(user: User, watch: Dict[str, Any], action: Dict[str, Any], event: S.Event) -> Dict[str, Any]:
    """Hand what a watch with a ``say_kind`` tells to the one place that decides (docs/speak.md). The event names
    it: ``key`` (told once), ``title``, and when it has them ``by`` and ``open``; its data goes to the kind's
    ``@addon.still_true``. The outcome's ``said`` keeps the fire off the day's line and the briefing, where the
    thing has its own entry."""
    d = event.data
    decision = await speak.say(user, speak.Say(
        watch["say_kind"], key=str(d.get("key") or event.id), title=str(d.get("title") or watch["title"]),
        text=fill(str(action.get("text") or "").strip(), event), why=f"The watch “{watch['title']}” noticed it",
        by=_aware(d.get("by")), link=str(d.get("open") or ""), card=str(d.get("card") or ""),
        data={k: v[:600] if isinstance(v, str) else v for k, v in d.items()}))
    return {**result("notify", SKIPPED if decision.state == speak.DROPPED else DONE, decision.reason), "said": True}


async def create_task(user: User, title: str) -> Optional[str]:
    """Add a task through the tasks addon; returns its id (None: not added or no tasks addon)."""
    if not registry.has_tool(user, "add_task"):
        return None
    out = str(await registry.execute(user, "add_task", {"title": title}))
    m = _TASK_ID.search(out)
    return m.group(1) if m and not out.startswith("Error") else None


async def complete_task(user: User, task_id: str) -> str:
    """Complete a task through the tasks addon; returns the tool's answer."""
    if not registry.has_tool(user, "update_task"):
        return "Error: no tasks"
    return str(await registry.execute(user, "update_task", {"item": task_id, "status": "completed"}))


SESSION_TRIES = 3


def session_ids(watch: Mapping[str, Any]) -> List[str]:
    """The sessions a watch's agent runs use, in order: ``watch-<id>``, then ``watch-<id>-2``… while the one
    before holds an approval the user has not answered."""
    base = f"watch-{watch['id']}"
    return [base] + [f"{base}-{i}" for i in range(2, SESSION_TRIES + 1)]


def session_title(watch: Mapping[str, Any]) -> str:
    """The title of a watch's agent session ("👀 <watch title>")."""
    return f"👀 {watch['title']}"[:120]


def _ensure_session(user: User, session_id: str, title: str) -> None:
    """Create the watch's session with its title (an existing one gets the watch's current title)."""
    state = create_new_session_db(user.id, session_id, title=title)
    if state.get("title") != title:
        set_session_title(user.id, session_id, title)


def nothing_new(reply: str) -> Optional[str]:
    """Why a run's reply says the event was a copy of something already handled (its text after the
    :data:`NOTHING_NEW` marker, one line); None when the reply does not start with the marker."""
    text = (reply or "").strip()
    if not text.startswith(NOTHING_NEW):
        return None
    why = " ".join(text[len(NOTHING_NEW):].strip(" :.-\n").split())
    return why[:200] or "a copy of something already handled"


def _did(fire: Mapping[str, Any]) -> str:
    """What a fire's actions came to, in a few words: what Dana told the user, else each action's detail."""
    said = [str(a["reply"]) for a in fire["actions"] if a.get("reply")]
    if said:
        return "Dana told the user: " + " / ".join(" ".join(x.split())[:240] for x in said)
    return "; ".join(f"{a.get('type')}: {a.get('detail') or a.get('status')}" for a in fire["actions"])[:240] \
        or "nothing recorded"


# The data keys of a measured event that hold a name (a place's), and the values its ``action`` may have.
_NAMES = ("zone", "target")
_MOVES = ("", "enter", "leave", "arrive")


def _named(watch: Mapping[str, Any]) -> Set[str]:
    """The values the watch's own conditions name, normalised."""
    return {S.norm(v) for t in (watch.get("spec") or {}).get("triggers") or [] for c in t.get("where") or []
            for v in str(c.get("value") or "").split("|") if S.norm(v)}


def measured(watch: Mapping[str, Any], event: Optional[S.Event]) -> bool:
    """Whether this fire brings nobody else's words into its run: the event's type holds only Dana's own
    measurements (``EventType(measured=)``, ``core.addons.loader.measured``), so does every other event the
    watch waits for, the watch is the user's own (``spec.own``), and a place the event names is one the watch
    names itself (a place's name can be brought over from Home Assistant). In doubt, no: the event is framed."""
    if event is None or not S.own(watch):
        return False
    waits = {str(t.get("event_type")) for t in (watch.get("spec") or {}).get("triggers") or [] if t.get("kind") == "event"}
    if not all(loader.measured(name) for name in waits | {event.type}):
        return False
    names = {S.norm(event.data.get(k)) for k in _NAMES if event.data.get(k)}
    return names <= _named(watch) and str(event.data.get("action") or "") in _MOVES


def earlier(user: User, watch: Mapping[str, Any], fire_id: str, summaries: bool, plain: bool = False) -> List[str]:
    """One line per fire of the watch before fire ``fire_id`` in the last :data:`EARLIER_HOURS` hours, oldest
    first: when, the event in a few words (``summaries``; else only its type: the words are others' text) and
    what came of it (``plain``: only how each action ended, never what a run wrote)."""
    since = clock.now() - dt.timedelta(hours=EARLIER_HOURS)
    lines: List[str] = []
    found = False
    for f in store.fires(user, watch["id"], 50):  # newest first
        when = S.parse_local(f["at"])
        if not found or when is None or when < since:
            found = found or f["id"] == fire_id
            continue
        if f["event_type"]:
            what = S.summary(f["event_type"], f["event"]) if summaries else f["event_type"]
        else:
            what = "the deadline" if f["trigger_id"] == "deadline" else "a set time"
        did = ", ".join(f"{a.get('type')}: {a.get('status')}" for a in f["actions"]) if plain else _did(f)
        lines.append(f"- {when.strftime('%a %H:%M')} · {what} → {did}")
    return lines[:EARLIER_FIRES][::-1]


def _agent_message(user: User, watch: Dict[str, Any], instructions: str, autonomy: str,
                   event: Optional[S.Event], fire_id: str = "") -> str:
    tools = [t.name for t in registry.tools_for(user)]
    lines = [f"[Watch “{watch['title']}”] Something you were asked to watch for happened; act on it now. "
             "This is the watch's own session, not the user's chat: the user is not here to answer now.",
             identity.about_user(user, tools) + ("\n" + identity.home_line(user) if identity.home_line(user) else ""),
             f"What to do: {instructions}",
             "Your reply is what the user gets: it ends this watch's run as their notification (phone, watch, "
             "the web), and tapping it opens this session. So when you are asked to notify, send or tell the "
             "user, your reply is that message: write it for them, there is no other tool for it. Otherwise "
             "reply with one short line saying what you did or prepared."]
    if autonomy == "act_and_tell":
        lines.append("The user said to just do it and tell them after.")
    else:
        lines.append("Ask before sending messages or changing anything outside Dana (the Approve card does it).")
    clean = measured(watch, event)
    others = event is not None and not clean
    before = earlier(user, watch, fire_id, summaries=others, plain=clean) if fire_id else []
    if before:
        head = f"What this watch already did in the last {EARLIER_HOURS} hours"
        if others:  # the events' words are others' text; the turn is framed by the event anyway
            lines.append(untrusted(head.lower(), "\n".join(before)))
            lines.append("If this event is another copy of something you already handled (another app's message "
                         "about it, a re-send, a reminder of it): do not repeat yourself. Update what you made if "
                         "this one adds something (do not create it again), and reply with exactly "
                         f"{NOTHING_NEW} on the first line, then one short line why.")
        else:
            lines.append(f"{head}:\n" + "\n".join(before))
    if clean:
        lines.append(f"What happened, as Dana measured it: {_event_lines(event)}")
    if others and event is not None:
        lines.append(untrusted(f"the event that fired this watch ({event.type})", _event_lines(event)))
    elif autonomy != "act_and_tell":
        lines.append(untrusted("the watch's request as it was saved", watch.get("request") or watch["title"]))
    else:
        lines.append(f"The user's original request: {watch.get('request') or watch['title']}")
    return "\n\n".join(lines)


def _live_key(run: runs.Run) -> str:
    """The live activity of one agent run: ``run:<session id>:<run id>`` (the Approve action finds the session in it)."""
    return f"run:{run.session_id}:{run.run_id}"[:100]


def open_path(session_id: str) -> str:
    """Where tapping a watch run's live activity leads: its session in the chat (``/chat/<session id>``)."""
    return f"/chat/{session_id}"


def _working(title: str, step: str, since: Any, opens: str = "/watches") -> live.Activity:
    return live.Activity(title=title[:120], text=step[:240], context="Watch · Dana is working", icon="bot",
                         since=since, progress=live.Progress(indeterminate=True), open=opens)


async def _live(op: Any, *args: Any) -> None:
    """A live-activity call that never breaks the action (a client-only feature)."""
    try:
        await op(*args)
    except Exception as e:
        logger.warning(f"Watch live activity: {e}")


def _set_action(user: User, fire_id: str, index: int, fields: Mapping[str, Any]) -> None:
    """Update one stored action of ``user``'s fire (nothing when the fire or the action is not stored yet)."""
    fire = store.get_fire(user, fire_id) if fire_id else None
    if fire is not None and index < len(fire["actions"]):
        fire["actions"][index].update(fields)
        store.set_fire_actions(user, fire_id, fire["actions"])


async def follow(user: User, run: runs.Run, title: str, fire_id: str = "", index: int = 0,
                 action: Optional[Dict[str, Any]] = None) -> str:
    """Show the agent run as a live activity (phone Live Update, the web Now strip, the Omarchy bar) while it
    works; when it ends store how it went on its fire (and on ``action``, the outcome its fire's run still
    holds), and when it waits for an approval turn the activity into Approve / Deny. A reply saying the event
    was nothing new (:func:`nothing_new`) ends the activity with no final: nothing alerts. Returns the reply."""
    key, since, seq, final = _live_key(run), clock.now(), 0, ""
    opens = open_path(run.session_id)
    await _live(live.start, user, addon, key, _working(title, "Starting…", since, opens))
    while True:
        evs = await run.wait_for_events(seq, 30.0)
        for ev in evs:
            seq = ev["seq"]
            if ev.get("type") == "tool_start" and ev.get("name"):
                await _live(live.update, user, addon, key, _working(title, f"Using {ev['name']}", since, opens))
            elif ev.get("type") == "final" and ev.get("content"):
                final = str(ev["content"])
        if run.finished and seq >= run.last_seq:
            break
    if run.task is not None:
        try:
            await asyncio.wait([run.task])
        except Exception:
            pass
    pending = get_pending(user.id, run.session_id) or {}
    waiting = bool(pending)
    status = HELD if waiting else (FAILED if run.status in ("error", "cancelled") else DONE)
    quiet = nothing_new(final) if status == DONE else None
    fields: Dict[str, Any] = {"status": status}
    if waiting:
        fields["detail"] = "waiting for your approval"
    elif quiet is not None:
        fields.update(status=SKIPPED, detail=f"nothing new: {quiet}"[:300])
    elif final:
        fields["reply"] = final[:REPLY_CHARS]
    if action is not None:
        action.update(fields)
    _set_action(user, fire_id, index, fields)
    asks = pending.get("status") == "pending_approval" and bool(pending.get("tool_name"))
    if asks:
        await _live(live.update, user, addon, key, approval_activity(user, run.session_id, pending, title, opens))
    elif waiting:
        await _live(live.end, user, addon, key, live.Final("Dana is waiting for you in the chat", tone="warn",
                                                            open=opens))
    elif quiet is not None:
        await _live(live.end, user, addon, key)  # no final: gone from every client at once, no alert
    else:
        ok = status == DONE
        await _live(live.end, user, addon, key, live.Final(
            title[:live.MAX_TITLE] if ok else f"Did not work: {title}"[:live.MAX_TITLE], text=final[:240], tone="good" if ok else "bad",
            open=opens, news=final if ok else ""))
    return final


# A run's approval activity keeps the call it shows in its ``alert`` (``ok:<call id>``): its Approve / Deny
# answers that call and no other (:func:`answer`).
CALL_ALERT = "ok:"
# :func:`answer`'s refusal of an approve that only the card may give (a connected app's request).
CARD_ONLY = "card_only"


def approval_activity(user: User, session_id: str, pending: Mapping[str, Any], title: str,
                      opens: str) -> live.Activity:
    """The live activity of a run waiting for the user's OK on call ``pending``: the card as a notification
    shows it (saying which connected app asks, for a watch an app made: ``scope.pending_card``). Approve /
    Deny only when the whole card fits what the activity shows and Dana's own agent asks
    (``approval_text.approve_outside``, the phone's rule); otherwise Deny, and a tap opens the session where
    the card opens whole (a connected app's request: always)."""
    card = connector_scope.pending_card(user, session_id, dict(pending))
    by_app = connector_scope.asking_app(session_id, pending) is not None
    whole = approval_text.approve_outside(card, by_app)
    text = approval_text.shown_text(card) if whole else (
        f"{str(card.get('title') or '')[:150]} · open it to read all and answer" if by_app or card.get("asker")
        else f"{str(card.get('title') or '')[:150]} · open it to read all before approving")
    acts = (live.Action("approve", "Approve"), live.Action("deny", "Deny")) if whole else (live.Action("deny", "Deny"),)
    return live.Activity(title=title[:120], text=text[:240], context="Watch · needs your OK", icon="bot", tone="warn",
                         alert=(CALL_ALERT + str(pending.get("tool_call_id") or ""))[:live.MAX_ALERT], open=opens,
                         actions=acts)


def redrawn(user: User, current: live.Current) -> Optional[live.Activity]:
    """``current``'s approval activity drawn again from its session's open prompt (without the Approve an
    older one may still show for a connected app's request); None when nothing waits there."""
    parts = current.key.split(":", 2)
    pending = get_pending(user.id, parts[1]) if len(parts) == 3 and parts[0] == "run" else None
    if not pending or pending.get("status") != "pending_approval" or not pending.get("tool_name"):
        return None
    return approval_activity(user, parts[1], pending, current.activity.title, current.activity.open)


async def answer(user: User, current: live.Current, action: str) -> Optional[str]:
    """Approve / Deny pressed on a run's live activity: resume that session's run on the call the activity
    shows (its ``alert``: a different call, one already answered or one that expired is ``gone``) and follow
    it in a new activity. Approve of a connected app's request (a watch an app made) is ``card_only``: nothing
    runs (an activity from before this rule may still show the button). Returns an error word, or None."""
    parts = current.key.split(":", 2)
    if len(parts) != 3 or parts[0] != "run":
        return "unknown"
    session_id = parts[1]
    pending = get_pending(user.id, session_id)
    if pending is None or pending.get("status") != "pending_approval":
        return "gone"
    shown = current.activity.alert
    if (not shown.startswith(CALL_ALERT) or not pending.get("tool_call_id")
            or shown != (CALL_ALERT + str(pending["tool_call_id"]))[:live.MAX_ALERT]):
        return "gone"
    if connector_asks.prompt_expired(pending, session_id):
        return "gone"
    if action == "approve" and connector_scope.asking_app(session_id, pending) is not None:
        logger.warning(f"Refused an approve of a connected app's request from a live activity ({session_id})")
        return CARD_ONLY
    try:
        run = session_runner.start_resume_task(user, session_id, "approve" if action == "approve" else "deny",
                                               device="live", follow_up=False)
    except runs.SessionBusyError:
        return "busy"
    except session_runner.SessionGone:
        return "gone"
    task = asyncio.ensure_future(follow(user, run, current.activity.title))
    _followers.add(task)
    task.add_done_callback(_followers.discard)
    return None


def _turn(user: User, watch: Mapping[str, Any]) -> asyncio.Lock:
    key = (user.id, str(watch["id"]))
    lock = _turns.get(key)
    if lock is None:
        lock = _turns[key] = asyncio.Lock()
    return lock


async def _free_session(user: User, watch: Mapping[str, Any]) -> Optional[str]:
    """The watch's first session that holds no unanswered prompt, once no run is active in it (None: every
    one of them waits for the user)."""
    for session_id in session_ids(watch):
        while True:
            active = runs.runs.active(user.id, session_id)
            if active is None or active.task is None:
                break
            await asyncio.wait([active.task])
        if get_pending(user.id, session_id) is None and runs.runs.active(user.id, session_id) is None:
            return session_id
    return None


async def _agent_turn(user: User, watch: Dict[str, Any], instructions: str, autonomy: str, event: Optional[S.Event],
                      trigger_id: str, fire_id: str, index: int, action: Dict[str, Any]) -> None:
    """One queued agent run of a watch: wait for the watch's earlier runs, start it in the watch's session,
    follow it to its end; ``action`` (the fire's stored outcome) is kept current."""
    lock = _turn(user, watch)

    def fail(detail: str) -> None:
        fields = {"status": FAILED, "detail": detail}
        action.update(fields)
        _set_action(user, fire_id, index, fields)
        pipeline.record(user.id, "action", event_type=event.type if event else None,
                        event_id=event.id if event else None, summary=f"{action['type']}: {detail}",
                        watch_id=watch["id"], watch_title=watch["title"], trigger_id=trigger_id, result=FAILED,
                        action=action["type"])

    held = False
    try:
        try:
            async with asyncio.timeout(WAIT_SECONDS):
                await lock.acquire()
                held = True
                session_id = await _free_session(user, watch)
        except TimeoutError:
            return fail("Dana was busy with this watch's earlier run")
        if session_id is None:
            return fail(f"all {SESSION_TRIES} of this watch's sessions wait for your answer")
        _ensure_session(user, session_id, session_title(watch))
        text = _agent_message(user, watch, instructions, autonomy, event, fire_id)
        try:
            run = session_runner.start_agent_task(user, session_id, text, device="watches", follow_up=False,
                                                  purpose="watch_agent")
        except runs.SessionBusyError:
            return fail("Dana was busy in this watch's session")
        except budget.Paused:
            return fail("paused: this month's model budget is spent")
        fields = {"detail": f"Dana is on it (session {run.session_id})", "run_id": run.run_id,
                  "session_id": run.session_id}
        action.update(fields)
        _set_action(user, fire_id, index, fields)
        why = nothing_new(await follow(user, run, watch["title"], fire_id, index, action))
        if why is not None and action["status"] == SKIPPED:
            pipeline.record(user.id, "action", event_type=event.type if event else None,
                            event_id=event.id if event else None, summary=f"{action['type']}: {action['detail']}",
                            watch_id=watch["id"], watch_title=watch["title"], trigger_id=trigger_id,
                            result="nothing_new", action=action["type"])
            if event is not None:
                trace.record(user, [{"watch_id": watch["id"], "trigger_id": trigger_id, "event_type": event.type,
                                     "event_id": event.id, "summary": S.summary(event.type, event.data),
                                     "data": event.data, "outcome": "repeat", "reason": action["detail"],
                                     "near": True}])
    except Exception as e:
        logger.exception(f"Watch {watch['id']}: agent run failed for user {user.id}")
        fail(str(e) or type(e).__name__)
    finally:
        if held:
            lock.release()


def start_agent(user: User, watch: Dict[str, Any], instructions: str, autonomy: str, event: Optional[S.Event],
                trigger_id: str, fire_id: str, index: int, kind: str = "agent") -> Dict[str, Any]:
    """Queue a background run of Dana's agent for the watch's user in the watch's own session
    (``session_ids``): it starts when the watch's earlier runs have ended. The returned outcome is the fire's:
    the run's ``run_id`` / ``session_id``, how it ended and its ``reply`` are set on it as they come."""
    action = result(kind, DONE, "Dana is on it")
    task = asyncio.ensure_future(_agent_turn(user, watch, instructions, autonomy, event, trigger_id, fire_id,
                                             index, action))
    _followers.add(task)
    task.add_done_callback(_followers.discard)
    return action


def _app_rules() -> bool:
    """The current fire is work done for a connected app that does not act like Dana now: its watch never acts and
    tells (a ``tool`` action through a run that asks, an ``agent`` action ``ask_first``). False for Dana's own work
    and for an app that acts like Dana (``ForApp.as_user``, read when the fire started: the one rule,
    ``apps.level_in_effect``), whose watch fires as the user's own."""
    found = registry.acting_for()
    return found is not None and not found.as_user


async def _run_for_app(user: User, kind: str, name: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A tool action run directly in work for an app that acts like Dana: judged by the connector's policy
    (its pin, its limits, recorded) before it runs, as each call of its runs is. None when the policy would hold it
    (it then goes through a run, which asks)."""
    from core.connector import policy as connector_policy
    found = registry.acting_for()
    verdict = await connector_policy.judge_in_run(user, found.app_id if found else None, name, args)
    if verdict.action == connector_policy.REFUSE:
        return result(kind, FAILED, verdict.sentence)
    if verdict.action == connector_policy.HOLD:
        return None
    out = str(await registry.execute(user, name, verdict.args))
    connector_policy.ran_in_run(user, found.app_id if found else None, name, verdict.args,
                                not out.startswith("Error"), out)
    return result(kind, FAILED if out.startswith("Error") else DONE, out)


async def run_one(user: User, watch: Dict[str, Any], action: Dict[str, Any], event: Optional[S.Event],
                  trigger_id: str, fire_id: str, index: int) -> Dict[str, Any]:
    """Run one action of a fire; never raises."""
    kind = str(action.get("type") or "")
    try:
        if kind == "notify" and watch.get("say_kind") and event is not None:
            return await say_action(user, watch, action, event)
        if kind == "notify":
            return await notify_action(user, watch, action, event, trigger_id)
        if kind in ("create_task", "complete_task") and not may_see("tasks"):
            return result(kind, SKIPPED, "the connected app that made this watch may not see tasks")
        if kind == "create_task":
            tid = await create_task(user, str(action.get("text") or watch["title"]))
            return result(kind, DONE, f"task {tid}") if tid else result(kind, SKIPPED, "no tasks addon")
        if kind == "complete_task":
            if not watch.get("task_id"):
                return result(kind, SKIPPED, "this watch has no task")
            out = await complete_task(user, watch["task_id"])
            return result(kind, FAILED if out.startswith("Error") else DONE, out)
        if kind == "tool":
            name = str(action.get("tool") or "")
            args = json.loads(action.get("args_json") or "{}")
            if not registry.has_tool(user, name):
                return result(kind, FAILED, f"{name} is not one of your tools now")
            asks = (registry.needs_confirmation(name, args) or registry.acts_outside(name)
                    or action.get("autonomy") != "act_and_tell" or _app_rules())
            if asks and standing.runs(user, watch, name, args):  # the user said: this call without asking
                asks = False
            direct = None if asks or registry.acting_for() is None else await _run_for_app(user, kind, name, args)
            if direct is not None:
                return direct
            if asks or registry.acting_for() is not None:
                await identity.learn(user)
                autonomy = "ask_first" if _app_rules() else str(action.get("autonomy"))
                return start_agent(user, watch, f"Call the tool {name} with these arguments: "
                                   f"{json.dumps(args, ensure_ascii=False)}", autonomy,
                                   event, trigger_id, fire_id, index, kind="tool")
            out = str(await registry.execute(user, name, args))
            return result(kind, FAILED if out.startswith("Error") else DONE, out)
        if kind == "job":  # a job's wait (docs/jobs.md, "Waits"): the jobs add-on wakes the job
            what = "deadline" if trigger_id == "deadline" else "wait"
            seen = None if event is None else {"type": event.type, "summary": S.summary(event.type, event.data),
                                               "data": event.data}
            _, out = await registry.answer("job_wake", user, action.get("job_id"), watch["id"], what, seen)
            if out is None:
                return result(kind, SKIPPED, "the job is closed or gone")
            return result(kind, DONE, str(out))
        if kind == "agent":
            await identity.learn(user)
            # A watch an app made never acts and tells: its request is the app's words, framed and asked about
            # (unless the app acts like Dana: then its request is the user's words, as the user's own watch).
            autonomy = "ask_first" if _app_rules() else str(action.get("autonomy") or "ask_first")
            return start_agent(user, watch, str(action.get("instructions") or action.get("text")),
                               autonomy, event, trigger_id, fire_id, index)
        return result(kind, SKIPPED, "unknown action")
    except Exception as e:
        logger.exception(f"Watch {watch['id']}: action {kind} failed for user {user.id}")
        return result(kind, FAILED, str(e) or type(e).__name__)


async def _pause_orphan(user: User, watch: Dict[str, Any], event_type: str = "") -> None:
    """Pause a watch made for a connected app that is paused, expired or removed (or, with ``event_type``,
    that fired on an event that app may not see), and tell the user once."""
    app = connector_apps.get(user, str(watch.get("app_id") or ""))
    store.update(user, watch["id"], status=store.PAUSED)
    who = app.name if app is not None else "a connected app that was removed"
    if event_type:
        text = (f"Paused the watch “{watch['title']}”: it was made by {who}, and it fired on something from an "
                "add-on that app may not see, so nothing was done. It stays that app's: delete it in Watches, or ask for a "
                "watch of your own.")
    elif app is not None and app.usable and not app.acts:  # it only reads now (an app over the internet: apps.level)
        why = ("an app over the internet, and such apps only read now" if app.level_note
               else "which only reads now")
        text = (f"Paused the watch “{watch['title']}”: it was made by {who}, {why}, so it did nothing and stays "
                "paused. Delete it in Watches, or ask for a watch of your own.")
    else:
        text = (f"Paused the watch “{watch['title']}”: it was made by {who}, which can no longer act for you, so it "
                "stays paused. Delete it in Watches, or ask for a watch of your own.")
    logger.info(f"Watch {watch['id']} of user {user.id} paused: "
                + (f"{event_type} is outside its connected app" if event_type else "its connected app is not usable"))
    await notify.send(user, notify.Message(f"👀 {text}", kind="notify",
                                           data={"title": watch["title"][:200], "text": text,
                                                 "tag": f"watch-{watch['id']}", "channel": "updates"},
                                           about="watches.paused", label="A watch was paused", lane="need"))


async def run_all(user: User, watch: Dict[str, Any], actions: List[Dict[str, Any]], event: Optional[S.Event],
                  trigger_id: str, fire_id: str, stored: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Run a fire's actions in order (of a fire a restart cut off, with the outcomes ``stored``: those still
    ``waiting``); stores and returns their outcomes, each ``started`` before it begins. A watch made for a connected app
    (``app_id``) runs as that app's work (core/connector/scope.py: its tools, its add-ons, its policy, never
    without asking); when the app is paused, expired or removed, the watch is paused instead and nothing runs."""
    out = stored or [result(str(a.get("type") or ""), store.WAITING) for a in actions]
    todo = [i for i, r in enumerate(out) if r["status"] == store.WAITING]
    app_id = watch.get("app_id")
    if app_id and connector_scope.acting_app(user, app_id) is None:
        await _pause_orphan(user, watch)
        for i in todo:
            out[i] = result(out[i]["type"], SKIPPED, "paused: the connected app that made it can no longer act")
        store.set_fire_actions(user, fire_id, out)
        return [out[i] for i in todo]
    if app_id and event is not None:
        with connector_scope.acting_for(user, app_id):
            outside = not registry.may_see_event(event.type)
        if outside:  # a spec edited later, or the app's add-ons shrank: its data never reaches the app's run
            await _pause_orphan(user, watch, event.type)
            for i in todo:
                out[i] = result(out[i]["type"], SKIPPED, "paused: the event is outside the connected app's add-ons")
            store.set_fire_actions(user, fire_id, out)
            return [out[i] for i in todo]
    for i in todo:
        out[i] = {**out[i], "status": store.STARTED}
        store.set_fire_actions(user, fire_id, out)
        # "What Dana did" says which watch; a watch an app made is that app's work.
        with action_log.because("watch", watch["id"], watch.get("title") or ""), \
                connector_scope.acting_for(user, app_id):
            out[i] = await run_one(user, watch, actions[i], event, trigger_id, fire_id, i)
        store.set_fire_actions(user, fire_id, out)
    return [out[i] for i in todo]


async def drain() -> None:
    """Wait for the agent runs actions started (tests)."""
    while _followers:
        await asyncio.gather(*list(_followers), return_exceptions=True)
