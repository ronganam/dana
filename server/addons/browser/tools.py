"""The browser's tools for Dana's main agent (docs/browser.md, "What the main agent gets"):
start a task, answer or continue one, read them, stop one. The browsing itself is the
sub-agent's (agent.py)."""

import asyncio
from typing import Any, Dict, List, Optional, Tuple

from core import action_log, users
from core.addons import Approval, Connection
from core.users import User
from addons.browser import agent, sessions, store, worker
from addons.browser.addon import ASK_MODES, addon


_SANDBOX = (sessions.FRESH, "sandbox", "new")


def _place(user: User, session: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Where a browse runs: the profile (None: a sandbox) and what to add to the answer. A name the user has no
    profile of is the model's guess (a site's name, mostly): the default one it is, and the answer says so."""
    wanted, note = (session or "").strip(), ""
    if wanted.casefold() in _SANDBOX:
        return None, note
    found = store.find_profile(user, wanted) if wanted else None
    if wanted and found is None:
        names = ", ".join(p["name"] for p in store.list_profiles(user))
        note = f"\nThere is no browser profile called {wanted[:40]} (there are: {names}), so the default was used."
    if found is None:
        default = sessions.settings(user)["default_session"]
        if default in _SANDBOX:
            return None, note
        found = store.get_profile(user, default) or store.ensure_default_profile(user)
    return found, note


def _first_of_many(user: User, session: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """The same for several tasks at once: sandboxes unless a profile is named."""
    return _place(user, session) if (session or "").strip() else (None, "")


def _ask(value: str) -> str:
    v = (value or "").strip().lower()
    return v if v in ASK_MODES else ""


def _texts(args: Dict[str, Any]) -> List[str]:
    """What browse was given to do: ``task`` and / or each of ``tasks``."""
    many = args.get("tasks")
    many = many if isinstance(many, list) else []
    return [str(x).strip() for x in [args.get("task") or "", *many] if str(x or "").strip()]


def _describe_browse(user: Optional[User], args: Dict[str, Any]) -> Approval:
    """The card of a browse that asks first (a turn that read text from others): every task it starts."""
    texts, session = _texts(args)[:agent.MAX_TASKS], str(args.get("session") or "")
    profile = None
    if user is not None:
        profile, _ = _first_of_many(user, session) if len(texts) > 1 else _place(user, session)
    where = f"{profile['name']}, signed in to your sites" if profile else "A sandbox, signed in nowhere"
    if len(texts) > 1:
        where = f"{where} (the first); sandboxes (the others)" if profile else "A sandbox each, signed in nowhere"
        return Approval(title=f"Dana: {len(texts)} browser tasks at once", heading="Browser", emoji="🌐",
                        question=f"Start these {len(texts)} browser tasks?", body_label="Tasks",
                        body="\n".join(f"{n}. {x}" for n, x in enumerate(texts, 1)), facts=(("In", where),),
                        yes="Start", no="Don't")
    return Approval(title="Dana: a browser task", heading="Browser", emoji="🌐", question="Start this browser task?",
                    body_label="Task", body=texts[0] if texts else "", facts=(("In", where),), yes="Start", no="Don't")


def _guarded() -> bool:
    """The conversation read others' or a connected app's words (``core.authorship.taint``). A browse from it
    cannot reach the home network and asks as the user's own setting does, at least before buying, sending, booking
    or deleting (the model's ``ask`` is ignored). It runs where its card said once the user approved that card, else
    in a sandbox that is signed in nowhere and is offered no saved login."""
    from core import authorship
    return bool(authorship.taint())


def _strictest(user: User) -> str:
    """The stricter of the user's own ask setting and ``auto``."""
    own = sessions.settings(user)["ask"]
    return own if own == "always" else "auto"


# wary: it asks in any conversation that read others' or an app's words, even earlier (finding A4).
@addon.tool(stores={"task": "", "tasks": "", "session": "", "ask": ""}, acts_outside=True, wary=True, untrusted_result=True,
            describe=_describe_browse)
async def browse(conn: Connection, task: str = "", tasks: Optional[List[str]] = None, session: str = "",
                 ask: str = "") -> str:
    """Do something in a real web browser: look something up on a site, compare, fill in a form,
    buy, book, sign in. A browsing agent works each task and the user can watch and take over.
    Several independent things (checking several shops, pages or sites) go in ONE call as tasks:
    they run at the same time, each in its own browser; never one browse after another for them.
    Waits up to two minutes, then tells where each task stands; unfinished ones go on by themselves.

    Args:
        task: The whole task in one sentence with what matters (site, dates, amounts, which account).
            What to do, not how to sign in: the browser handles sign-ins, and the user, by itself.
        tasks: Instead of task: several independent tasks (up to 8), each complete on its own (its site
            or address and what to report), e.g. one per page to check. Each runs in a sandbox.
        session: "" for the user's default profile, which stays signed in to their sites: right for
            anything with an account. Another profile's name only when the user named it (never a
            site's name); "fresh" for a sandbox that keeps nothing. With tasks: sandboxes, or a
            profile for the first.
        ask: When to ask the user before a step: "never", "auto" (before buying, sending, booking,
            deleting), "always" (every step), or "" for the user's own setting. Only set it when the
            user said so in their own words.
    """
    user = conn.user
    texts = _texts({"task": task, "tasks": tasks})
    if not texts:
        return "Error: say what to do in the browser."
    guarded = _guarded()
    alone = guarded and not action_log.approved("browse")  # nobody saw a card: signed in nowhere
    asks, lan = (_strictest(user), False) if guarded else (_ask(ask), None)
    if alone or len(texts) > 1:
        profile, note = (None, "") if alone else _first_of_many(user, session)
        items = agent.fan_out(user, texts, profile["id"] if profile else None, asks, lan=lan, logins=not alone)
        await agent.wait_all(items)
        more = len(texts) - len(items)
        return agent.describe_set(items) + note + (f"\n{more} more not started: at most {agent.MAX_TASKS} at once."
                                                   if more > 0 else "")
    profile, note = _place(user, session)
    try:
        s = await sessions.open_session(user, profile_id=profile["id"] if profile else None, fresh=profile is None,
                                        lan=lan)
        t = await agent.start(user, texts[0], s, asks)
    except (store.StoreError, worker.WorkerError) as e:
        return f"Error: {e}"
    await agent.wait(t)
    return agent.describe(t.to_json(), t.page) + note


def _named_step(user: Optional[User], args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The waiting step the call names (``step``), None when another one, or none, waits."""
    pending = agent.pending_approval(user, str(args.get("task_id") or "")) if user else None
    return pending if pending and pending["id"] == str(args.get("step") or "").strip() else None


def _more(args: Dict[str, Any]) -> str:
    """The note the call gives the browser; "" when it answers a step (it then gives none)."""
    return "" if args.get("approve") is not None else str(args.get("note") or "").strip()


def _confirm(args: Dict[str, Any]) -> bool:
    """browser_continue asks (the approval card) only when it allows the step that waits; naming another one it
    does nothing."""
    return bool(args.get("approve")) and _named_step(users.current(), args) is not None


def _describe(user: Optional[User], args: Dict[str, Any]) -> Approval:
    """The step it allows, or the whole note it gives the browser and where that will run."""
    note = _more(args)
    if note:
        task_id = str(args.get("task_id") or "")
        t = agent.wire(user, task_id) if user else None
        facts = []
        if user is not None and t:
            row = store.get_task(user, task_id) or {}
            profile = store.get_profile(user, row["profile_id"]) if row.get("profile_id") else None
            s = sessions.get(user, t.get("session_id") or "")
            facts = [("Task", str(t["text"])), ("In", f"{profile['name']}, signed in to your sites" if profile
                                                else "A sandbox"),
                     *([("On", str(s.page["url"]))] if s is not None and s.page.get("url") else [])]
        return Approval(title="Dana: more to do in the browser", heading="Browser", emoji="🌐",
                        question="Go on with this in the browser?", body_label="To do", body=note, facts=tuple(facts),
                        yes="Go on", no="Don't")
    pending = _named_step(user, args)
    if pending is None:
        return Approval(title="Dana: a browser step that no longer waits", heading="Browser", emoji="🌐",
                        question="This step was already answered", yes="Allow", no="Don't")
    return Approval(title=f"Dana: {pending['action']}", heading="Browser", emoji="🌐", question=f"{pending['action']}?",
                    body_label="On", body=pending.get("detail") or "", yes="Allow", no="Don't")


# wary: more to do in an open browser (maybe signed in) asks in a conversation that read others' words (A4).
@addon.tool(stores={"step": "", "note": "", "ask": ""}, confirm=_confirm, describe=_describe, untrusted_result=True,
            wary=lambda a: bool(_more(a)))
async def browser_continue(conn: Connection, task_id: str, approve: Optional[bool] = None, step: str = "",
                           note: str = "", ask: str = "") -> str:
    """Answer or continue a browser task, then wait for it like browse. approve=true allows the
    step it waits on (the user gets an approval card), approve=false refuses it, step names it; note resumes a
    task that waits for the user, or gives a running or finished task more to do in the same
    browser ("now open the second result"), never together with approve; ask changes when it asks first. Not for waiting: a
    running task goes on by itself and the user is told when it ends.

    Args:
        task_id: The task's id (from browse or browser_tasks).
        approve: True to allow the waiting step, False to refuse it; leave out otherwise.
        step: With approve: the id of the waiting step, as the task's state gives it.
        note: New instructions for the browsing agent, or what to do next in the same browser.
        ask: "never", "auto" or "always" when the user asks to change it in their own words; else "".
    """
    user = conn.user
    t = agent.get(user, task_id)
    if t is None and store.get_task(user, task_id) is None:
        return "Error: no such browser task."
    moved = t.moved if t is not None else None
    acted = False
    try:
        if _ask(ask) and t is not None and not _guarded():  # the model never loosens it in such a conversation
            agent.set_ask(user, task_id, _ask(ask))
        if approve is not None:
            # Only the step the card showed: by now it may be answered elsewhere, and a later one waits.
            acted = t is not None and agent.answer(user, task_id, step.strip(), bool(approve))
            if not acted:
                return ("Nothing was answered: the step named is not the one that waits now (it was answered already, or "
                        "none was named). A note goes without approve.\n"
                        + agent.describe(agent.wire(user, task_id) or {}, t.page if t is not None else None))
        elif note or (t is not None and t.status == agent.NEEDS_USER):
            t = await agent.resume(user, task_id, note, guarded=_guarded())
            acted = t is not None
    except (store.StoreError, worker.WorkerError) as e:
        return f"Error: {e}"
    t = agent.get(user, task_id)
    if t is None:
        return agent.describe(agent.wire(user, task_id) or {"id": task_id, "text": "", "status": "", "ask": ""})
    if acted and moved is not None and t.status in agent.WAITING:
        try:  # the task picks the answer up at once; then wait for its next outcome
            await asyncio.wait_for(moved.wait(), timeout=5)
        except asyncio.TimeoutError:
            pass
    await agent.wait(t)
    unsent = "The note was not given to the browser: send it without approve.\n" if approve is not None and note else ""
    return unsent + agent.describe(t.to_json(), t.page)


@addon.tool(lookup=False, untrusted_result=True)
def browser_tasks(conn: Connection) -> str:
    """The user's open browsers and recent browser tasks: status, what each waits on, results."""
    user = conn.user
    lines = []
    for s in sessions.for_user(user):
        name = (sessions.to_json(s)["profile"] or {}).get("name") or "sandbox"
        lines.append(f"Open browser {s.id} ({name}, {s.control} has control): {s.page.get('title') or ''} — "
                     f"{s.page.get('url') or ''}")
    for q in agent.queued(user):
        lines.append(f"Queued browser task ({q.text[:200]}): waits for a free browser, starts by itself.")
    for t in agent.recent(user, 10):
        lines.append(agent.describe(t))
    return "\n\n".join(lines) or "No browser tasks and no open browsers."


@addon.tool(stores={}, is_write=True)
async def browser_stop(conn: Connection, task_id: str = "", close: bool = False) -> str:
    """Stop a browser task, and close its browser when asked (a profile keeps its sign-ins).

    Args:
        task_id: The task's id; "" for every running or queued task of the user.
        close: Also close the browser it ran in.
    """
    user = conn.user
    ids = [task_id] if task_id else [s.task_id for s in sessions.for_user(user) if s.task_id]
    stopped = 0 if task_id else agent.cancel_queued(user)
    for tid in ids:
        t = await agent.stop(user, tid)
        if t is None:
            continue
        stopped += 1
        if close:
            await sessions.close(user, t.session_id, "Closed by Dana")
    if not stopped:
        return "Nothing to stop."
    return f"Stopped {stopped} task(s){' and closed the browser' if close else ''}."
