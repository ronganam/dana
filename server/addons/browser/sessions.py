"""Open browser sessions: who owns which browser in the worker, who has control, the
page it shows, and the viewers following it (docs/browser.md, "How it fits together").

Sessions live in memory here and in the worker; the worker keeps each one's owner, so
after a Dana restart :func:`adopt` takes them back."""

import asyncio
import logging
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

from core import clock, user_locale, users
from core.addons import store as addon_store
from core.users import User
from addons.browser import signin, store, worker
from addons.browser.addon import ADDON, ASK_MODES, DEFAULT_ASK, addon

logger = logging.getLogger(__name__)

# Open sessions per user (each is its own Chromium: about 400–500 MB on real pages, docs/browser.md
# "Configuration"); the worker's BROWSER_MAX_SESSIONS caps the server.
PER_USER = 5
IDLE_SECONDS = 15 * 60
VIEWPORT = {"width": 1280, "height": 800}
AGENT, USER = "agent", "user"
PERSISTENT, FRESH = "persistent", "fresh"


@dataclass
class Session:
    id: str
    user_id: str
    kind: str
    profile_id: Optional[str]
    control: str = AGENT
    page: Dict[str, Any] = field(default_factory=lambda: {"url": "about:blank", "title": "", "loading": False,
                                                          "tabs": []})
    viewport: Dict[str, int] = field(default_factory=lambda: dict(VIEWPORT))
    created_at: str = ""
    task_id: Optional[str] = None
    last_active: float = field(default_factory=time.monotonic)
    viewers: int = 0
    # Opened for a task that is about to start: not idle, so never closed to make room.
    held: bool = False
    # The home network is open to it (the user's setting, or off for a task that may not reach it).
    lan: bool = True
    # The worker no longer has it (it restarted, or the browser crashed).
    gone: bool = False
    # What a saved login typed into this browser: taken out of every text its pages give a model.
    secrets: Set[str] = field(default_factory=set)
    # Dana's own messages to the session's viewers ({type: session | task}), one queue per viewer.
    queues: Set[asyncio.Queue] = field(default_factory=set)
    # Set whenever control changes, so a waiting task looks again.
    control_changed: asyncio.Event = field(default_factory=asyncio.Event)


_sessions: Dict[str, Session] = {}
# Per user: one opening at a time decides on room (and what to close for it); sessions being created count.
_locks: Dict[str, asyncio.Lock] = {}
_opening: Dict[str, int] = {}
# Per (user, profile): one opening at a time; the next one finds it open.
_profile_locks: Dict[tuple[str, str], asyncio.Lock] = {}
# Set (and replaced) whenever a session closes or a task in one ends: queued tasks try again.
_freed: Optional[asyncio.Event] = None
# Called with (user, session) before a session closes: the agent stops the session's task.
on_close: List[Callable[[User, Session], Awaitable[None]]] = []
# Called with (user, session) when the user hands control back: the agent resumes a waiting task.
on_hand_back: List[Callable[[User, Session], Awaitable[None]]] = []


def settings(user: User) -> Dict[str, Any]:
    """The user's browser settings, valid values only."""
    conn = addon_store.get(user, ADDON)
    s = dict(conn.settings) if conn else {}
    ask = s.get("ask") if s.get("ask") in ASK_MODES else DEFAULT_ASK
    lan = s.get("lan") if isinstance(s.get("lan"), bool) else True
    default = str(s.get("default_session") or "")
    if default not in ("", FRESH) and store.get_profile(user, default) is None:
        default = ""
    return {"ask": ask, "lan": lan, "default_session": default}


def get(user: User, session_id: str) -> Optional[Session]:
    """The user's open session (another user's answers None, like a missing one)."""
    s = _sessions.get(session_id or "")
    return s if s is not None and s.user_id == user.id else None


def for_user(user: User) -> List[Session]:
    return sorted((s for s in _sessions.values() if s.user_id == user.id), key=lambda s: s.created_at)


def idle(s: Session) -> bool:
    """No task, none about to start, nobody watching: it may be closed to make room."""
    return s.task_id is None and not s.held and s.viewers == 0


def freed() -> None:
    """A session closed or a task in one ended: wake whoever waits for room."""
    global _freed
    if _freed is not None:
        _freed.set()
    _freed = None


async def wait_freed(timeout: float) -> None:
    """Until a session closes or a task ends (or ``timeout`` seconds)."""
    global _freed
    if _freed is None:
        _freed = asyncio.Event()
    try:
        await asyncio.wait_for(_freed.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        pass


def of_profile(user: User, profile_id: str) -> Optional[Session]:
    return next((s for s in for_user(user) if s.profile_id == profile_id), None)


def to_json(s: Session) -> Dict[str, Any]:
    profile = None
    if s.profile_id:
        user = users.get(s.user_id)
        row = store.get_profile(user, s.profile_id) if user else None
        profile = {"id": s.profile_id, "name": row["name"] if row else ""}
    return {"id": s.id, "kind": s.kind, "profile": profile, "control": s.control, "page": s.page,
            "viewport": s.viewport, "task_id": s.task_id, "created_at": s.created_at}


def publish(s: Session, message: Dict[str, Any]) -> None:
    """Send one of Dana's messages to every viewer of ``s`` (a slow viewer drops its oldest)."""
    for q in list(s.queues):
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        q.put_nowait(message)


def changed(s: Session) -> None:
    s.last_active = time.monotonic()
    publish(s, {"type": "session", "session": to_json(s)})


def set_page(s: Session, page: Optional[Dict[str, Any]]) -> None:
    """The page the browser shows now, as Dana may tell it (without what a saved login typed)."""
    page = signin.redact_page(page, s.secrets) if isinstance(page, dict) else None
    if page is not None and page != s.page:
        s.page = {"url": str(page.get("url") or ""), "title": str(page.get("title") or ""),
                  "loading": bool(page.get("loading")), "tabs": list(page.get("tabs") or [])}
        changed(s)


async def set_lan(s: Session, lan: bool) -> None:
    """An open browser follows the task (or the person) it is opened for: the home network on or off."""
    if s.lan == lan:
        return
    await worker.request("POST", f"/sessions/{s.id}/lan", body={"lan": lan})
    s.lan = lan


async def _still_there(user: User, s: Session) -> bool:
    """Whether the worker still has a browser that is about to be used again; one it lost is closed here too.
    Raises :class:`worker.WorkerError` when the worker does not say."""
    try:
        await worker.request("POST", f"/sessions/{s.id}/lan", body={"lan": s.lan})
        return True
    except worker.WorkerError as e:
        if e.code != "not_found":
            raise
    await close(user, s.id, "The browser stopped", gone=True)
    return False


def _locale(user: User) -> str:
    lang = (user_locale.languages(user) or ("en",))[0]
    return {"he": "he-IL", "en": "en-US", "ar": "ar", "ru": "ru-RU"}.get(lang, lang)


async def open_session(user: User, *, profile_id: Optional[str] = None, fresh: bool = False,
                       control: str = AGENT, hold: bool = False, lan: Optional[bool] = None) -> Session:
    """An open session for ``user``: the profile's own when it is open already (and the worker still has it), else a new
    one in the worker. With :data:`PER_USER` open, the least recently used :func:`idle` one is
    closed to make room, never one with a task. ``hold``: it is for a task about to start
    (:func:`agent.start` takes it), so nothing closes it meanwhile. Raises
    :class:`store.StoreError` (no such profile; ``too_many``: all of the user's are busy) or
    :class:`worker.WorkerError` (``too_many``: the server's are). ``lan=False``: this browser never reaches the
    home network, whatever the user's setting (a task from a conversation that read others' words); an open
    profile's browser is switched to it, except while a task works in it."""
    reach = settings(user)["lan"] and lan is not False
    profile: Optional[Dict[str, Any]] = None
    if not fresh:
        profile = store.get_profile(user, profile_id or "") if profile_id else store.ensure_default_profile(user)
        if profile is None:
            raise store.StoreError("not_found", "No such profile.")
    if profile is None:
        return await _open(user, None, reach, control, hold)
    async with _profile_locks.setdefault((user.id, profile["id"]), asyncio.Lock()):
        return await _open(user, profile, reach, control, hold)


async def _open(user: User, profile: Optional[Dict[str, Any]], reach: bool, control: str, hold: bool) -> Session:
    """:func:`open_session` in ``profile`` (None: a fresh one), one at a time per profile."""
    # One decision on room at a time per user (sessions still being created count), so tasks opened
    # side by side neither pass the cap nor close each other's new sessions.
    async with _locks.setdefault(user.id, asyncio.Lock()):
        if profile is not None:
            found = of_profile(user, profile["id"])
            if found is not None and found.task_id is None and not await _still_there(user, found):
                found = None
            if found is not None:
                if found.task_id is None and not found.held:
                    await set_lan(found, reach)
                found.held = found.held or hold
                return found
        mine = for_user(user)
        if len(mine) + _opening.get(user.id, 0) >= PER_USER:
            spare = [s for s in mine if idle(s)]
            if not spare:
                raise store.StoreError("too_many", f"All {PER_USER} of your browsers are busy; stop a task or "
                                                   "wait for one to end.")
            await close(user, min(spare, key=lambda s: s.last_active).id, "Closed to make room for a new one")
        _opening[user.id] = _opening.get(user.id, 0) + 1
    pid = None if profile is None else profile["id"]
    try:
        sid = store.new_id("s", 8)
        body = {"id": sid, "owner": {"user": user.id, "profile": pid},
                "profile_dir": None if pid is None else store.profile_rel(user, pid),
                "viewport": dict(VIEWPORT), "lan": reach, "locale": _locale(user),
                "timezone": str(clock.get_timezone())}
        try:
            info = await worker.request("POST", "/sessions", body=body, timeout=60)
        except worker.WorkerError as e:
            spare = [s for s in for_user(user) if idle(s)]
            if e.code != "too_many" or not spare:
                raise
            # The server is full: one of the user's own idle browsers makes room.
            await close(user, min(spare, key=lambda s: s.last_active).id, "Closed to make room for a new one")
            info = await worker.request("POST", "/sessions", body=body, timeout=60)
        s = Session(id=sid, user_id=user.id, kind=FRESH if pid is None else PERSISTENT, profile_id=pid,
                    control=control, created_at=store.stamp(), held=hold, lan=reach)
        set_page(s, (info or {}).get("page"))
        s.viewport = dict((info or {}).get("viewport") or VIEWPORT)
        _sessions[sid] = s
    finally:
        _opening[user.id] -= 1
    if pid:
        store.touch_profile(user, pid)
    logger.info(f"browser session {sid} opened for user {user.id} ({s.kind})")
    return s


async def close(user: User, session_id: str, reason: str = "Closed", *, gone: bool = False) -> bool:
    """Close a session; ``gone``: the worker no longer has it, so only Dana forgets it."""
    s = get(user, session_id)
    if s is None:
        return False
    s.gone = gone
    for hook in on_close:
        await hook(user, s)
    _sessions.pop(s.id, None)
    publish(s, {"type": "closed", "reason": reason})
    try:
        if not gone:
            await worker.request("DELETE", f"/sessions/{s.id}")
    except worker.WorkerError as e:
        logger.warning(f"browser session {s.id}: the worker did not close it: {e}")
    logger.info(f"browser session {s.id} closed ({reason})")
    freed()
    return True


async def set_control(user: User, s: Session, control: str) -> None:
    """Give the browser to the user or back to Dana (a task waiting on the user goes on)."""
    if control not in (AGENT, USER) or s.control == control:
        return
    s.control = control
    s.control_changed.set()
    s.control_changed = asyncio.Event()
    changed(s)
    if control == AGENT:
        for hook in on_hand_back:
            await hook(user, s)


async def adopt() -> int:
    """Take back the worker's open sessions after a Dana restart (closing those of users
    who no longer have the addon)."""
    try:
        data = await worker.request("GET", "/sessions")
    except worker.WorkerError:
        return 0
    adopted = 0
    for info in (data or {}).get("sessions") or []:
        owner = info.get("owner") or {}
        user = users.get(str(owner.get("user") or ""))
        sid = str(info.get("id") or "")
        if not sid or sid in _sessions:
            continue
        if user is None or addon_store.get(user, ADDON) is None:
            try:
                await worker.request("DELETE", f"/sessions/{sid}")
            except worker.WorkerError:
                pass
            continue
        pid = owner.get("profile") or None
        s = Session(id=sid, user_id=user.id, kind=PERSISTENT if pid else FRESH, profile_id=pid,
                    control=USER, created_at=str(info.get("created_at") or store.stamp()),
                    lan=bool(info.get("lan")))
        set_page(s, info.get("page"))
        s.viewport = dict(info.get("viewport") or VIEWPORT)
        _sessions[sid] = s
        adopted += 1
    return adopted


def after_change(user: User) -> None:
    """The addon was connected, changed or turned off for ``user``: turned off closes their
    sessions and deletes their profiles."""
    if addon_store.get(user, ADDON) is None:
        _forget(user)


@addon.removing_user
def profiles_of_user(user: User) -> List[Path]:
    """The folder of the user's profiles (the sites they are signed in to)."""
    return [store.user_dir(user)]


@addon.user_leaves
def close_browsers(user: User, conn: sqlite3.Connection) -> None:
    """The user's open browsers close right after; one may write to its profile once more, so the folder goes again."""
    async def end() -> None:
        try:
            for s in for_user(user):
                await close(user, s.id, "The browser was turned off")
        finally:
            if users.get(user.id) is None:
                shutil.rmtree(store.user_dir(user), ignore_errors=True)

    if for_user(user):  # never outside the server, which has the loop
        asyncio.get_running_loop().create_task(end())


def _forget(user: User) -> None:
    async def forget() -> None:
        try:
            for s in for_user(user):
                await close(user, s.id, "The browser was turned off")
        finally:
            store.forget_user(user)

    try:
        asyncio.get_running_loop().create_task(forget())
    except RuntimeError:  # no loop (the CLI): nothing can be open here
        store.forget_user(user)


@addon.service
async def keeper(app: Any) -> None:
    """Once per server: adopt the worker's sessions, end tasks a restart cut off, then close
    idle sessions every minute."""
    failed = store.fail_unfinished()
    if failed:
        logger.info(f"browser: {failed} task(s) cut off by a restart marked failed")
    await adopt()
    while True:
        await asyncio.sleep(60)
        now = time.monotonic()
        for s in list(_sessions.values()):
            if idle(s) and now - s.last_active > IDLE_SECONDS:
                user = users.get(s.user_id)
                if user is not None:
                    await close(user, s.id, "Closed after 15 minutes unused")
