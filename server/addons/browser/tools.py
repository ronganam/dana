"""The browser's tools for Dana's main agent (docs/browser.md, "What the main agent gets"):
start a task, answer or continue one, read them, stop one. The browsing itself is the
sub-agent's (agent.py)."""

import asyncio
from typing import Any, Dict, List, Optional

from core import users
from core.addons import Approval, Connection
from core.users import User
from addons.browser import agent, sessions, store, worker
from addons.browser.addon import ASK_MODES, addon


_SANDBOX = (sessions.FRESH, "sandbox", "new")


def _profile(user: User, wanted: str) -> Dict[str, Any]:
    profile = store.find_profile(user, wanted)
    if profile is None:
        names = ", ".join(p["name"] for p in store.list_profiles(user)) or "none"
        raise store.StoreError("not_found", f"No browser profile called {wanted} (profiles: {names}; or fresh).")
    return profile


async def _open(user: User, session: str) -> sessions.Session:
    wanted = (session or "").strip()
    if not wanted:
        wanted = sessions.settings(user)["default_session"]
    if wanted.casefold() in _SANDBOX:
        return await sessions.open_session(user, fresh=True)
    if wanted:
        return await sessions.open_session(user, profile_id=_profile(user, wanted)["id"])
    return await sessions.open_session(user)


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
    texts = _texts(args)[:agent.MAX_TASKS]
    where = str(args.get("session") or "").strip()
    if len(texts) > 1:
        where = (f"{where} (the first), sandboxes (the others)" if where and where.casefold() not in _SANDBOX
                 else "A sandbox each")
        return Approval(title=f"Dana: {len(texts)} browser tasks at once", heading="Browser", emoji="🌐",
                        question=f"Start these {len(texts)} browser tasks?", body_label="Tasks",
                        body="\n".join(f"{n}. {x}" for n, x in enumerate(texts, 1)), facts=(("In", where),),
                        yes="Start", no="Don't")
    return Approval(title="Dana: a browser task", heading="Browser", emoji="🌐", question="Start this browser task?",
                    body_label="Task", body=texts[0] if texts else "", facts=(("In", where),), yes="Start", no="Don't")


def _guarded() -> bool:
    """The conversation read others' or a connected app's words (``core.authorship.taint``): a browse from it runs
    in a sandbox that is signed in nowhere and cannot reach the home network, and asks as the user's own setting
    does, at least before buying, sending, booking or deleting; the model's ``ask`` is ignored."""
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
        tasks: Instead of task: several independent tasks (up to 8), each complete on its own (its site
            or address and what to report), e.g. one per page to check. Each runs in a sandbox.
        session: A browser profile's name (stays signed in), "fresh" for a sandbox that keeps
            nothing, or "" for the user's default (with tasks: sandboxes; a profile goes to the first).
        ask: When to ask the user before a step: "never", "auto" (before buying, sending, booking,
            deleting), "always" (every step), or "" for the user's own setting. Only set it when the
            user said so in their own words.
    """
    user = conn.user
    texts = _texts({"task": task, "tasks": tasks})
    if not texts:
        return "Error: say what to do in the browser."
    if _guarded():  # a sandbox signed in nowhere, no home network, the model's ask ignored
        items = agent.fan_out(user, texts, None, _strictest(user), lan=False)
        await agent.wait_all(items)
        more = len(texts) - len(items)
        return agent.describe_set(items) + (f"\n{more} more not started: at most {agent.MAX_TASKS} at once."
                                            if more > 0 else "")
    if len(texts) > 1:
        wanted = (session or "").strip()
        try:
            pid = _profile(user, wanted)["id"] if wanted and wanted.casefold() not in _SANDBOX else None
        except store.StoreError as e:
            return f"Error: {e}"
        items = agent.fan_out(user, texts, pid, _ask(ask))
        await agent.wait_all(items)
        more = len(texts) - len(items)
        return agent.describe_set(items) + (f"\n{more} more not started: at most {agent.MAX_TASKS} at once."
                                            if more > 0 else "")
    try:
        s = await _open(user, session)
        t = await agent.start(user, texts[0], s, _ask(ask))
    except (store.StoreError, worker.WorkerError) as e:
        return f"Error: {e}"
    await agent.wait(t)
    return agent.describe(t.to_json(), t.page)


def _confirm(args: Dict[str, Any]) -> bool:
    """browser_continue asks (the approval card) only when it allows a step that waits."""
    user = users.current()
    return bool(args.get("approve")) and user is not None and \
        agent.pending_approval(user, str(args.get("task_id") or "")) is not None


def _describe(user: Optional[User], args: Dict[str, Any]) -> Approval:
    pending = agent.pending_approval(user, str(args.get("task_id") or "")) if user else None
    action = (pending or {}).get("action") or "a step"
    return Approval(title=f"Dana: {action}", heading="Browser", emoji="🌐", question=f"{action}?",
                    body_label="On", body=(pending or {}).get("detail") or "", yes="Allow", no="Don't")


# wary: more to do in an open browser (maybe signed in) asks in a conversation that read others' words (A4).
@addon.tool(stores={"note": "", "ask": ""}, confirm=_confirm, describe=_describe, untrusted_result=True,
            wary=lambda a: bool(str(a.get("note") or "").strip()))
async def browser_continue(conn: Connection, task_id: str, approve: Optional[bool] = None, note: str = "",
                           ask: str = "") -> str:
    """Answer or continue a browser task, then wait for it like browse. approve=true allows the
    step it waits on (the user gets an approval card), approve=false refuses it; note resumes a
    task that waits for the user, or gives a running or finished task more to do in the same
    browser ("now open the second result"); ask changes when it asks first. Not for waiting: a
    running task goes on by itself and the user is told when it ends.

    Args:
        task_id: The task's id (from browse or browser_tasks).
        approve: True to allow the waiting step, False to refuse it; leave out otherwise.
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
        if approve is not None and t is not None and t.status == agent.NEEDS_APPROVAL and t.pending:
            acted = agent.answer(user, task_id, t.pending["id"], bool(approve))
        elif note or (t is not None and t.status == agent.NEEDS_USER):
            t = await agent.resume(user, task_id, note)
            acted = t is not None
    except store.StoreError as e:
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
    return agent.describe(t.to_json(), t.page)


@addon.tool(untrusted_result=True)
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
