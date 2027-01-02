"""Answering a follow-up push (core/followup.py; docs/live.md, "Follow-up push").

- ``POST /api/followup/reply {token? | session_id?, text, device?, input?, surface?}`` → ``{ok, session_id, run_id}``:
  the text continues the session as the user's message (``input``: ``spoken`` | ``typed``; ``surface``: where it
  was typed or said, core/thread.py ``SURFACES``: ``app``, ``car``, ``watch``, ``web``…; both stored on the message,
  and ``car`` gives the turn the driving context, core/session_runner.py ``DRIVING``)
- ``POST /api/followup/answer {token? | session_id + call_id, action, selection?}`` → ``{ok, session_id, run_id}``:
  ``approve`` / ``deny`` the waiting call, or ``select`` options (indices)

A held call's push (session ``held-<held id>``, core/followup.py) is answered by ``/api/followup/answer`` too:
``deny`` decides the held call (core/connector/held.py ``answer``) → ``{ok, session_id, run_id: "", held}``;
``/api/followup/reply`` refuses it (400 ``invalid``: no reply).

**A connected app's request is never approved here** (docs/connector.md, "Approve only on the card"): an
``approve`` of a held call, or of a prompt asked in work done for an app (``followup.app_asks``), answers
403 ``card_only`` and nothing runs, with the push's token or with the device's credentials alike: this
route answers notifications, browser pushes and the car, which show only the start of a card. The token
stays unused (its Deny still works). Such a request is approved on its card: Now
(``POST /api/connector/held/{id}``, ``POST /api/now/act``), the chat, the Connected apps page.

Both take the device's own credentials (Bearer token or session cookie: then ``session_id`` names the session,
``main`` by default, and ``call_id`` the call an answer is for) or, without any, the push's ``token`` (its session,
run and call; it expires after ``followup.TOKEN_HOURS``, an approve / deny uses it up). Neither streams: the
outcome comes as the next push, or in any client that attaches to the run. Errors: 400 ``invalid``, 401 without
credentials or a valid token, 404 ``not_found`` (another user's session), 409 ``gone`` (the call was answered
elsewhere or the token used), ``session_busy`` or ``session_gone`` (the session's item was deleted: a job's),
403 ``card_only`` (above).
"""

import logging
from typing import Any, Dict, Optional, Tuple, Union

from aiohttp import web

from core import followup, users
from core.connector import held as held_calls
from core.runs import SessionBusyError
from core.session_runner import SessionGone
from core.session import owned_by_someone_else
from core.users import User
from core.same_origin import json_body

logger = logging.getLogger(__name__)

def _error(code: str, message: str, status: int) -> web.Response:
    return web.json_response({"ok": False, "error": code, "message": message}, status=status)


async def _body(request: web.Request) -> Union[Dict[str, Any], web.Response]:
    try:
        body = await json_body(request)
    except Exception:
        body = None
    if not isinstance(body, dict):
        return _error("invalid", "Send a JSON object.", 400)
    return body


def _who(request: web.Request, body: Dict[str, Any]) -> Union[Tuple[User, str, str, Optional[str], Optional[Dict[str, Any]]], web.Response]:
    """(user, session id, call id, token, token row) from the credentials, else from the push's token."""
    user = request.get("user")
    if user is not None:
        session_id = str(body.get("session_id") or "main")
        if owned_by_someone_else(user.id, session_id):
            return _error("not_found", "No such session.", 404)
        return user, session_id, str(body.get("call_id") or ""), None, None
    token = str(body.get("token") or "")
    row = followup.redeem(token)
    owner = users.get(row["user_id"]) if row else None
    if row is None or owner is None:
        return _error("unauthorized", "Sign in, or use a push that is less than a few hours old.", 401)
    return owner, row["session_id"], row["call_id"], token, row


def _card_only() -> web.Response:
    return _error("card_only", followup.CARD_ONLY, 403)


def _started(session_id: str, run: Any) -> web.Response:
    return web.json_response({"ok": True, "session_id": session_id, "run_id": run.run_id})


async def reply_api(request: web.Request) -> web.Response:
    """POST /api/followup/reply — the reply typed or said on a notification, a car or a watch."""
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    who = _who(request, body)
    if isinstance(who, web.Response):
        return who
    user, session_id, _, token, row = who
    if row is not None and row.get("used_at"):
        return _error("gone", "That was already answered.", 409)
    surface = str(body.get("surface") or "")[:20]
    with users.acting_as(user):
        try:
            run = followup.reply(user, session_id, str(body.get("text") or ""), device=str(body.get("device") or ""),
                                 input=str(body.get("input") or ""), surface=surface)
        except ValueError as e:
            return _error("invalid", str(e), 400)
        except SessionBusyError:
            return _error("session_busy", "Dana is still working on the previous request.", 409)
        except SessionGone as e:
            return _error("session_gone", str(e), 409)
    if token is not None:
        followup.use_up(token)
    logger.info(f"Follow-up reply in {session_id} of user {user.id}" + (f" from {surface}" if surface else ""))
    return _started(session_id, run)


async def answer_api(request: web.Request) -> web.Response:
    """POST /api/followup/answer — Approve / Deny (or a pick) pressed on a notification, a car or a room screen."""
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    who = _who(request, body)
    if isinstance(who, web.Response):
        return who
    user, session_id, call_id, token, row = who
    action = str(body.get("action") or "")
    selection = body.get("selection")
    held_id = followup.held_of(session_id)
    is_held = held_id is not None or (row is not None and row.get("kind") == followup.HELD_KIND)
    # A connected app's request is approved only on its card: never from a notification, whoever sends it.
    if action == "approve" and (is_held or followup.app_asks(user, session_id)):
        logger.warning(f"Refused an approve of a connected app's request from outside its card ({session_id}, "
                       f"user {user.id}, {'token' if token is not None else 'credentials'})")
        return _card_only()
    if is_held:
        return await _answer_held(user, session_id, held_id or "", call_id, action, token, row,
                                  str(body.get("device") or ""))
    if row is not None:
        kind = row.get("kind")
        if not call_id or not ((kind == "approval" and action in ("approve", "deny"))
                               or (kind == "selection" and action == "select")):
            return _error("invalid", "This notification cannot answer that.", 400)
        if row.get("used_at") or not followup.consume(token):
            return _error("gone", "That was already answered.", 409)
    with users.acting_as(user):
        try:
            run = followup.answer(user, session_id, action, call_id,
                                  selection=selection if isinstance(selection, list) else None,
                                  device=str(body.get("device") or ""))
        except followup.Gone as e:
            return _error("gone", str(e), 409)
        except followup.CardOnly:
            if token is not None:
                followup.unconsume(token)
            return _card_only()
        except ValueError as e:
            if token is not None:
                followup.unconsume(token)
            return _error("invalid", str(e), 400)
        except SessionBusyError:
            if token is not None:
                followup.unconsume(token)
            return _error("session_busy", "Dana is still working on the previous request.", 409)
        except SessionGone as e:  # expired, or its item was deleted: closed, nothing is left to answer
            return _error("session_gone", str(e), 409)
    return _started(session_id, run)


async def _answer_held(user: User, session_id: str, held_id: str, call_id: str, action: str, token: Optional[str],
                       row: Optional[Dict[str, Any]], device: str) -> web.Response:
    """Deny on a held call's push: decides the held call (once). Approve never reaches here (``answer_api``)."""
    if action == "approve":
        return _card_only()
    if action not in held_calls.ACTIONS:
        return _error("invalid", "This notification cannot answer that.", 400)
    if not held_id or (call_id and call_id != held_id):
        return _error("gone", "That was already answered.", 409)
    if row is not None and (row.get("used_at") or not followup.consume(token or "")):
        return _error("gone", "That was already answered.", 409)
    found, decided = await held_calls.answer(user, held_id, action, surface=device or "push")
    if found is None:
        return _error("not_found", "No such request.", 404)
    if not decided:
        return _error("gone", "That was already answered, or it expired.", 409)
    return web.json_response({"ok": True, "session_id": session_id, "run_id": "",
                              "held": held_calls.to_wire(user, found)})


def setup(app: web.Application) -> None:
    """Register the follow-up routes and start following runs' ends."""
    followup.install()
    app.router.add_post("/api/followup/reply", reply_api)
    app.router.add_post("/api/followup/answer", answer_api)
