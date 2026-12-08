"""The browser's tools for Dana's main agent (docs/browser.md, "What the main agent gets"):
start a task, answer or continue one, read them, stop one. The browsing itself is the
sub-agent's (agent.py)."""

import asyncio
from typing import Any, Dict, Optional

from core import users
from core.addons import Approval, Connection
from core.users import User
from addons.browser import agent, sessions, store, worker
from addons.browser.addon import ASK_MODES, addon


async def _open(user: User, session: str) -> sessions.Session:
    wanted = (session or "").strip()
    if not wanted:
        wanted = sessions.settings(user)["default_session"]
    if wanted.casefold() in (sessions.FRESH, "sandbox", "new"):
        return await sessions.open_session(user, fresh=True)
    if wanted:
        profile = store.find_profile(user, wanted)
        if profile is None:
            names = ", ".join(p["name"] for p in store.list_profiles(user)) or "none"
            raise store.StoreError("not_found", f"No browser profile called {wanted} (profiles: {names}; or fresh).")
        return await sessions.open_session(user, profile_id=profile["id"])
    return await sessions.open_session(user)


def _ask(value: str) -> str:
    v = (value or "").strip().lower()
    return v if v in ASK_MODES else ""


@addon.tool(acts_outside=True, untrusted_result=True)
async def browse(conn: Connection, task: str, session: str = "", ask: str = "") -> str:
    """Do something in a real web browser: look something up on a site, compare, fill in a form,
    buy, book, sign in. A browsing agent works the task and the user can watch and take over.
    Waits up to two minutes, then tells where the task stands.

    Args:
        task: The whole task in one sentence with what matters (site, dates, amounts, which account).
        session: A browser profile's name (stays signed in), "fresh" for a sandbox that keeps
            nothing, or "" for the user's default.
        ask: When to ask the user before a step: "never", "auto" (before buying, sending, booking,
            deleting), "always" (every step), or "" for the user's own setting. Only set it when the
            user said so in their own words.
    """
    user = conn.user
    if not task.strip():
        return "Error: say what to do in the browser."
    try:
        s = await _open(user, session)
        t = await agent.start(user, task, s, _ask(ask))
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


@addon.tool(confirm=_confirm, describe=_describe, untrusted_result=True)
async def browser_continue(conn: Connection, task_id: str, approve: Optional[bool] = None, note: str = "",
                           ask: str = "") -> str:
    """Answer or continue a browser task, then wait for it like browse. approve=true allows the
    step it waits on (the user gets an approval card), approve=false refuses it; note resumes a
    task that waits for the user, or gives a running or finished task more to do in the same
    browser ("now open the second result"); ask changes when it asks first.

    Args:
        task_id: The task's id (from browse or browser_tasks).
        approve: True to allow the waiting step, False to refuse it; leave out otherwise.
        note: What to tell the browsing agent, or what to do next in the same browser.
        ask: "never", "auto" or "always" when the user asks to change it in their own words; else "".
    """
    user = conn.user
    t = agent.get(user, task_id)
    if t is None and store.get_task(user, task_id) is None:
        return "Error: no such browser task."
    moved = t.moved if t is not None else None
    acted = False
    try:
        if _ask(ask) and t is not None:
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
    for t in agent.recent(user, 10):
        lines.append(agent.describe(t))
    return "\n\n".join(lines) or "No browser tasks and no open browsers."


@addon.tool(is_write=True)
async def browser_stop(conn: Connection, task_id: str = "", close: bool = False) -> str:
    """Stop a browser task, and close its browser when asked (a profile keeps its sign-ins).

    Args:
        task_id: The task's id; "" for every running task of the user.
        close: Also close the browser it ran in.
    """
    user = conn.user
    ids = [task_id] if task_id else [s.task_id for s in sessions.for_user(user) if s.task_id]
    stopped = 0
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
