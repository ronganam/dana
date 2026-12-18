"""A deadline around every call on the connector listener (server/docs/connector.md, "Time").

:func:`within` answers one JSON-RPC message within ``seconds``. The work runs in a task of its
own and is never cancelled: a tool cut off half-way could leave a change half made, so a call
that takes longer goes on in the background, is recorded when it ends (as every call is), and
its answer is kept for :data:`KEEP_SECONDS`. The caller gets, in time:

- for ``tools/call``: a result (not an error) ``{"status": "working", "action_id": "call-…"}``
  with a sentence saying not to repeat it and to ask ``get_action_status`` with that id, which
  then answers ``working`` or the call's own result (:func:`status`);
- for anything else (``tools/list`` on a slow day): a JSON-RPC error saying to try again.

Held calls and ``ask_dana`` return on their own at ``CONNECTOR_HOLD_SECONDS`` (25), inside the
deadline. Kept in memory: a restart forgets the answers of calls still running (their record
stays). At most :data:`MAX_KEPT` answers per app. A call that ends while every connected app is
paused (core/connector/state.py) keeps no answer: its action_id is then unknown.
"""

import asyncio
import json
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional, Set

from core.connector import state

PREFIX = "call-"
KEEP_SECONDS = 600.0
MAX_KEPT = 20
STATUS_TOOL = "get_action_status"


@dataclass
class _Slow:
    app_id: str
    task: "asyncio.Task[Optional[Dict[str, Any]]]"
    ended_at: Optional[float] = None


_kept: "OrderedDict[str, _Slow]" = OrderedDict()
_running: Set["asyncio.Task[Any]"] = set()


def _forget_old() -> None:
    now = time.monotonic()
    for key in [k for k, s in _kept.items() if s.ended_at is not None and now - s.ended_at > KEEP_SECONDS]:
        _kept.pop(key, None)


def _keep(app_id: str, task: "asyncio.Task[Optional[Dict[str, Any]]]") -> str:
    _forget_old()
    mine = [k for k, s in _kept.items() if s.app_id == app_id]
    for key in mine[:max(0, len(mine) - MAX_KEPT + 1)]:
        _kept.pop(key, None)
    action_id = PREFIX + uuid.uuid4().hex
    slow = _Slow(app_id, task)
    _kept[action_id] = slow

    def ended(_: Any) -> None:
        slow.ended_at = time.monotonic()
        if state.paused():  # every app was paused while it ran: its answer is not kept for anyone to ask for
            _kept.pop(action_id, None)
    task.add_done_callback(ended)
    return action_id


def working(id_: Any, action_id: str, seconds: float) -> Dict[str, Any]:
    """The answer to a ``tools/call`` still running at the deadline."""
    structured = {"status": "working", "action_id": action_id}
    sentence = (f"This is taking longer than {seconds:g} seconds, so Dana lets it finish on its own and keeps the "
                f"result. Do not call it again: check it later with {STATUS_TOOL} and this action_id.")
    return {"jsonrpc": "2.0", "id": id_, "result": {"content": [{"type": "text", "text": json.dumps(structured)},
                                                                 {"type": "text", "text": sentence}],
                                                    "isError": False, "structuredContent": structured}}


def too_slow(id_: Any, seconds: float) -> Dict[str, Any]:
    """The answer to any other request still running at the deadline."""
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": -32603, "message": f"Dana took longer than {seconds:g} "
                                                                                "seconds to answer; try again."}}


async def within(make: Callable[[], Awaitable[Optional[Dict[str, Any]]]], message: Any, app_id: str,
                 seconds: float) -> Optional[Dict[str, Any]]:
    """The answer ``make()`` gives to ``message`` from app ``app_id``, or, after ``seconds``, the answer
    that says it is still running (the work goes on: it is never cancelled)."""
    task: "asyncio.Task[Optional[Dict[str, Any]]]" = asyncio.ensure_future(make())
    _running.add(task)
    task.add_done_callback(_running.discard)
    try:
        return await asyncio.wait_for(asyncio.shield(task), seconds)
    except asyncio.TimeoutError:
        pass
    id_ = message.get("id") if isinstance(message, dict) else None
    if isinstance(message, dict) and message.get("method") == "tools/call":
        return working(id_, _keep(app_id, task), seconds)
    return too_slow(id_, seconds)


def status(app_id: str, action_id: str) -> Optional[Dict[str, Any]]:
    """What ``get_action_status`` answers for a slow call of app ``app_id``: ``{status, texts, structured,
    error}`` (``status`` ``working`` or ``done``, the call's own result's parts once done); None for an id
    this app has not been given (or one forgotten)."""
    _forget_old()
    slow = _kept.get(action_id)
    if slow is None or slow.app_id != app_id:
        return None
    structured: Dict[str, Any] = {"status": "working", "action_id": action_id}
    if not slow.task.done():
        return {"structured": structured, "texts": [json.dumps(structured), "Dana is still working on it."],
                "error": False}
    try:
        answer = slow.task.result() or {}
    except Exception:
        answer = {}
    result = answer.get("result") or {}
    texts = [c.get("text", "") for c in result.get("content") or [] if isinstance(c, dict)]
    if not result:
        texts = ["Dana could not finish it."]
    structured = {"status": "done", "action_id": action_id}
    return {"structured": structured, "texts": [json.dumps(structured), *texts],
            "error": bool(result.get("isError")) or not result}


def clear() -> None:
    """Forget every kept answer (tests)."""
    _kept.clear()
