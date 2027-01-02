"""The browser's routes (docs/browser.md, "Dana's API"): the overview, settings, profiles,
sessions, tasks, and the live view WebSocket proxied to the worker with Dana's own
session / task messages mixed in. Every route needs the addon (403 ``not_connected``);
another user's ids answer 404 like missing ones."""

import asyncio
import json
import logging
import time
from typing import Any, Dict, Optional

import aiohttp
from aiohttp import web

from core.addons import store as addon_store
from core.auth import request_user, still_signed_in
from core.users import User
from core.same_origin import json_body
from addons.browser import agent, sessions, store, worker
from addons.browser.addon import ADDON, ASK_MODES

logger = logging.getLogger(__name__)

# Viewer → browser messages passed on (only while the user has control).
INPUT_TYPES = ("mouse", "key", "text", "navigate", "back", "forward", "reload", "tab", "resize")
MAX_INPUT = 8192
_STATUS = {"not_found": 404, "exists": 409, "busy": 409, "closed": 409, "not_waiting": 409, "too_many": 429,
           "invalid": 400, "profile_busy": 409, "timeout": 504}


def _user(request: web.Request) -> User:
    user = request_user(request)
    addon_store.require(user, ADDON)  # NotConnected → 403 in the middleware
    return user


def _error(code: str, message: str, status: Optional[int] = None) -> web.Response:
    return web.json_response({"error": code, "message": message}, status=status or _STATUS.get(code, 400))


def _worker_error(e: worker.WorkerError) -> web.Response:
    if e.code == "unreachable":
        return _error("worker_unavailable", str(e), 503)
    return _error(e.code, str(e), _STATUS.get(e.code, 502))


async def _body(request: web.Request) -> Dict[str, Any]:
    try:
        body = await json_body(request)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        raise web.HTTPBadRequest(text=json.dumps({"error": "invalid", "message": "The body must be JSON."}),
                                 content_type="application/json")
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text=json.dumps({"error": "invalid", "message": "The body must be an object."}),
                                 content_type="application/json")
    return body


def _profile_json(user: User, row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": row["id"], "name": row["name"], "created_at": row["created_at"],
            "last_used_at": row["last_used_at"], "open": sessions.of_profile(user, row["id"]) is not None,
            "accounts": store.signed_in(user, row["id"])}


def overview(user: User) -> Dict[str, Any]:
    """``GET /api/browser``'s answer."""
    return {"settings": sessions.settings(user),
            "profiles": [_profile_json(user, p) for p in store.list_profiles(user)],
            "sessions": [sessions.to_json(s) for s in sessions.for_user(user)],
            "tasks": agent.recent(user, 20)}


async def get_overview(request: web.Request) -> web.Response:
    return web.json_response(overview(_user(request)))


async def put_settings(request: web.Request) -> web.Response:
    user = _user(request)
    body = await _body(request)
    change: Dict[str, Any] = {}
    if "ask" in body:
        if body["ask"] not in ASK_MODES:
            return _error("invalid", "ask is never, auto or always.")
        change["ask"] = body["ask"]
    if "lan" in body:
        if not isinstance(body["lan"], bool):
            return _error("invalid", "lan is true or false.")
        change["lan"] = body["lan"]
    if "default_session" in body:
        value = str(body["default_session"] or "")
        if value not in ("", sessions.FRESH) and store.get_profile(user, value) is None:
            return _error("not_found", "No such profile.")
        change["default_session"] = value
    if change:
        addon_store.update(user, ADDON, settings=change, by=user)
    return web.json_response({"settings": sessions.settings(user)})


async def add_profile(request: web.Request) -> web.Response:
    user = _user(request)
    body = await _body(request)
    try:
        row = store.add_profile(user, body.get("name"))
    except store.StoreError as e:
        return _error(e.code, str(e))
    return web.json_response({"profile": _profile_json(user, row)}, status=201)


async def rename_profile(request: web.Request) -> web.Response:
    user = _user(request)
    body = await _body(request)
    try:
        row = store.rename_profile(user, request.match_info["id"], body.get("name"))
    except store.StoreError as e:
        return _error(e.code, str(e))
    return web.json_response({"profile": _profile_json(user, row)})


async def delete_profile(request: web.Request) -> web.Response:
    user = _user(request)
    pid = request.match_info["id"]
    if store.get_profile(user, pid) is None:
        return _error("not_found", "No such profile.")
    open_one = sessions.of_profile(user, pid)
    if open_one is not None:
        await sessions.close(user, open_one.id, "Its profile was deleted")
    store.delete_profile(user, pid)
    if sessions.settings(user)["default_session"] == pid:
        addon_store.update(user, ADDON, settings={"default_session": ""}, by=user)
    return web.json_response({"ok": True})


async def open_session(request: web.Request) -> web.Response:
    user = _user(request)
    body = await _body(request)
    try:
        if body.get("fresh"):
            s = await sessions.open_session(user, fresh=True, control=sessions.USER)
        else:
            pid = str(body.get("profile_id") or "")
            if not pid:
                return _error("invalid", "Give profile_id, or fresh: true.")
            s = await sessions.open_session(user, profile_id=pid, control=sessions.USER)
    except store.StoreError as e:
        return _error(e.code, str(e))
    except worker.WorkerError as e:
        return _worker_error(e)
    return web.json_response({"session": sessions.to_json(s)}, status=201)


async def close_session(request: web.Request) -> web.Response:
    user = _user(request)
    if not await sessions.close(user, request.match_info["id"], "Closed by the user"):
        return _error("not_found", "No such browser.")
    return web.json_response({"ok": True})


async def set_control(request: web.Request) -> web.Response:
    user = _user(request)
    s = sessions.get(user, request.match_info["id"])
    if s is None:
        return _error("not_found", "No such browser.")
    body = await _body(request)
    control = body.get("control")
    if control not in (sessions.AGENT, sessions.USER):
        return _error("invalid", "control is user or agent.")
    await sessions.set_control(user, s, control)
    return web.json_response({"session": sessions.to_json(s)})


async def start_task(request: web.Request) -> web.Response:
    user = _user(request)
    body = await _body(request)
    text = str(body.get("text") or "").strip()
    if not text:
        return _error("invalid", "Say what Dana should do.")
    ask = body.get("ask") or ""
    if ask and ask not in ASK_MODES:
        return _error("invalid", "ask is never, auto or always.")
    try:
        if body.get("session_id"):
            s = sessions.get(user, str(body["session_id"]))
            if s is None:
                return _error("not_found", "No such browser.")
        elif body.get("fresh"):
            s = await sessions.open_session(user, fresh=True)
        else:
            s = await sessions.open_session(user, profile_id=str(body.get("profile_id") or "") or None)
        t = await agent.start(user, text, s, ask)
    except store.StoreError as e:
        return _error(e.code, str(e))
    except worker.WorkerError as e:
        return _worker_error(e)
    return web.json_response({"task": t.to_json()}, status=201)


def _task_or_404(user: User, task_id: str) -> Optional[web.Response]:
    return None if agent.wire(user, task_id) is not None else _error("not_found", "No such task.")


async def answer(request: web.Request) -> web.Response:
    user = _user(request)
    tid = request.match_info["id"]
    missing = _task_or_404(user, tid)
    if missing:
        return missing
    body = await _body(request)
    if not isinstance(body.get("approve"), bool):
        return _error("invalid", "approve is true or false.")
    if not agent.answer(user, tid, str(body.get("approval_id") or ""), body["approve"]):
        return _error("not_waiting", "That question is no longer open.")
    return web.json_response({"task": agent.wire(user, tid)})


async def resume(request: web.Request) -> web.Response:
    user = _user(request)
    tid = request.match_info["id"]
    missing = _task_or_404(user, tid)
    if missing:
        return missing
    body = await _body(request)
    try:
        await agent.resume(user, tid, str(body.get("note") or ""))
    except store.StoreError as e:
        return _error(e.code, str(e))
    return web.json_response({"task": agent.wire(user, tid)})


async def set_ask(request: web.Request) -> web.Response:
    user = _user(request)
    tid = request.match_info["id"]
    missing = _task_or_404(user, tid)
    if missing:
        return missing
    body = await _body(request)
    if body.get("ask") not in ASK_MODES:
        return _error("invalid", "ask is never, auto or always.")
    if agent.set_ask(user, tid, body["ask"]) is None:
        return _error("not_waiting", "That task is not running.")
    return web.json_response({"task": agent.wire(user, tid)})


async def stop(request: web.Request) -> web.Response:
    user = _user(request)
    tid = request.match_info["id"]
    missing = _task_or_404(user, tid)
    if missing:
        return missing
    await agent.stop(user, tid)
    return web.json_response({"task": agent.wire(user, tid)})


# --- The live view ------------------------------------------------------------------------------

def _valid_input(message: Any) -> bool:
    return isinstance(message, dict) and message.get("type") in INPUT_TYPES


async def view(request: web.Request) -> web.StreamResponse:
    """The live view: the worker's frames and page messages, Dana's session / task messages,
    and the viewer's input passed on while the user has control."""
    user = _user(request)
    s = sessions.get(user, request.match_info["id"])
    if s is None:
        return _error("not_found", "No such browser.")
    try:
        upstream = await worker.view(s.id)
    except worker.WorkerError as e:
        if e.code == "not_found":
            await sessions.close(user, s.id, "The browser stopped", gone=True)
        return _worker_error(e)
    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=MAX_INPUT)
    await ws.prepare(request)
    queue: asyncio.Queue = asyncio.Queue(maxsize=64)
    s.queues.add(queue)
    s.viewers += 1
    s.last_active = time.monotonic()
    # Frames never queue: a slow viewer gets the newest one when it is ready for it.
    frame: Dict[str, Any] = {"data": None}
    frame_ready = asyncio.Event()

    async def from_worker() -> None:
        async for msg in upstream:
            if msg.type == aiohttp.WSMsgType.BINARY:
                frame["data"] = msg.data
                frame_ready.set()
            elif msg.type == aiohttp.WSMsgType.TEXT:
                try:
                    data = json.loads(msg.data)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and data.get("type") == "page":
                    sessions.set_page(s, data.get("page"))
                await queue.put(data)
            elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                break

    async def frames_out() -> None:
        while True:
            await frame_ready.wait()
            frame_ready.clear()
            data, frame["data"] = frame["data"], None
            if not still_signed_in(request):
                return
            if data is not None:
                await ws.send_bytes(data)

    async def messages_out() -> None:
        await ws.send_json({"type": "session", "session": sessions.to_json(s)})
        task = agent.wire(user, s.task_id) if s.task_id else None
        if task:
            await ws.send_json({"type": "task", "task": task})
        while True:
            message = await queue.get()
            if not still_signed_in(request):
                return
            await ws.send_json(message)
            if message.get("type") == "closed":
                return

    async def from_viewer() -> None:
        async for msg in ws:
            if not still_signed_in(request):
                return
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except json.JSONDecodeError:
                continue
            s.last_active = time.monotonic()
            if _valid_input(data) and s.control == sessions.USER and sessions.get(user, s.id) is s:
                await upstream.send_json(data)

    jobs = [asyncio.create_task(j()) for j in (from_worker, frames_out, messages_out, from_viewer)]
    try:
        await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for j in jobs:
            j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        s.queues.discard(queue)
        s.viewers = max(0, s.viewers - 1)
        s.last_active = time.monotonic()
        await upstream.close()
        await ws.close()
    return ws


def setup(app: web.Application) -> None:
    r = app.router
    r.add_get("/api/browser", get_overview)
    r.add_put("/api/browser/settings", put_settings)
    r.add_post("/api/browser/profiles", add_profile)
    r.add_patch("/api/browser/profiles/{id}", rename_profile)
    r.add_delete("/api/browser/profiles/{id}", delete_profile)
    r.add_post("/api/browser/sessions", open_session)
    r.add_delete("/api/browser/sessions/{id}", close_session)
    r.add_post("/api/browser/sessions/{id}/control", set_control)
    r.add_get("/api/browser/sessions/{id}/view", view)
    r.add_post("/api/browser/tasks", start_task)
    r.add_post("/api/browser/tasks/{id}/answer", answer)
    r.add_post("/api/browser/tasks/{id}/resume", resume)
    r.add_post("/api/browser/tasks/{id}/ask", set_ask)
    r.add_post("/api/browser/tasks/{id}/stop", stop)
