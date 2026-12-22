"""HTTP routes of the jobs addon (docs/jobs.md, "Routes").

    GET    /api/jobs                        → {jobs: [JobCard], closed: [JobCard], counts: {active, needs_you},
                                               offers: {on, paused_until, declined: [{id, title}]}}
    POST   /api/jobs/offers                 {resume: true} | {again: <offer id>} → {offers}; 404
    POST   /api/jobs                        {request, due?} → 201 {job}; 409 too_many
    GET    /api/jobs/{id}                   → {job}
    PATCH  /api/jobs/{id}                   {title?, goal?, due?} → {job}
    POST   /api/jobs/{id}/tell              {text} → {job, run_id, session_id}
    POST   /api/jobs/{id}/answer            {action: approve|deny|select, call_id, selected?} → {job, run_id}; 409 gone
    POST   /api/jobs/{id}/act               {action: done|stop|reopen|check_now} → {job, undo_id?}; 409 busy
    DELETE /api/jobs/{id}                   → {ok}; 409 active
    DELETE /api/jobs/{id}/waits/{wait_id}   → {job}
    GET    /jobs, /jobs/{id}                the web app, opened on the Jobs page

Every route answers for the request's user, who must have ``jobs`` connected (403 ``not_connected``);
another user's job answers 404 like an unknown one.
"""

import json
from typing import Any, Dict, List, Optional

from aiohttp import web

from core import followup, pages_api
from core.addons import store as addon_store
from core.auth import request_user
from core.runs import SessionBusyError
from core.users import User
from core.same_origin import json_body
from addons.jobs import offers, payloads, service, store, waits
from addons.jobs.addon import ADDON
from addons.jobs.service import JobError

REQUEST_MAX = 4000


def jobs_user(request: web.Request) -> User:
    """The request's user, who must have ``jobs`` connected (``NotConnected`` → 403)."""
    user = request_user(request)
    addon_store.require(user, ADDON)
    return user


def _error(e: JobError) -> web.Response:
    return web.json_response({"error": str(e), "code": e.code}, status=e.status)


async def _body(request: web.Request) -> Dict[str, Any]:
    try:
        body = await json_body(request)
    except (ValueError, json.JSONDecodeError):
        return {}
    return body if isinstance(body, dict) else {}


def _job(user: User, request: web.Request) -> Dict[str, Any]:
    return service.get(user, request.match_info["id"])


def _out(user: User, job_id: int, **extra: Any) -> web.Response:
    row = store.get(user, job_id)
    if row is None:
        return web.json_response({"error": "Job not found", "code": "not_found"}, status=404)
    return web.json_response({"job": payloads.job(user, row), **extra})


async def list_api(request: web.Request) -> web.Response:
    user = jobs_user(request)
    return web.json_response({**payloads.listing(user), "offers": offers.payload(user)})


async def offers_api(request: web.Request) -> web.Response:
    """What the user changes about Dana's offers to take a task: ``{resume: true}`` ends the month's pause,
    ``{again: <offer id>}`` lets her offer a task they said no to."""
    user = jobs_user(request)
    body = await _body(request)
    if body.get("resume") is True:
        offers.resume(user)
    elif body.get("again") is None or not offers.allow_again(user, body["again"]):
        return web.json_response({"error": "No such offer", "code": "not_found"}, status=404)
    return web.json_response({"offers": offers.payload(user)})


async def get_api(request: web.Request) -> web.Response:
    user = jobs_user(request)
    try:
        row = _job(user, request)
    except JobError as e:
        return _error(e)
    return web.json_response({"job": payloads.job(user, row)})


async def create_api(request: web.Request) -> web.Response:
    """A job from the user's own words: the title is the first line (cut to 60) until the first run renames it."""
    user = jobs_user(request)
    body = await _body(request)
    text = str(body.get("request") or "").strip()[:REQUEST_MAX]
    if not text:
        return web.json_response({"error": "Say what Dana should take care of.", "code": "invalid"}, status=400)
    first = text.splitlines()[0]
    try:
        row = service.create(user, title=first, goal=text, due=body.get("due"))
    except JobError as e:
        return _error(e)
    service.start(user, row)
    out = store.get(user, row["id"]) or row
    return web.json_response({"job": payloads.job(user, out)}, status=201)


async def patch_api(request: web.Request) -> web.Response:
    user = jobs_user(request)
    body = await _body(request)
    try:
        row = _job(user, request)
        row = service.edit(user, row["id"], title=body.get("title"), goal=body.get("goal"),
                           due=body["due"] if "due" in body else ...)
    except JobError as e:
        return _error(e)
    return _out(user, row["id"])


async def tell_api(request: web.Request) -> web.Response:
    user = jobs_user(request)
    body = await _body(request)
    try:
        row = _job(user, request)
        out = service.tell(user, row["id"], body.get("text"))
    except JobError as e:
        return _error(e)
    run = out["run"]
    return _out(user, row["id"], run_id=run.run_id if run is not None else None, session_id=row["session_id"])


def _selection(prompt: Dict[str, Any], selected: Any) -> List[int]:
    """The picked options as indices: ``selected`` holds indices or the options' labels."""
    labels = [(o.get("label") if isinstance(o, dict) else str(o)) for o in prompt.get("options") or []]
    items = selected if isinstance(selected, list) else ([] if selected is None else [selected])
    out: List[int] = []
    for item in items:
        if isinstance(item, int) and not isinstance(item, bool):
            if 0 <= item < len(labels):
                out.append(item)
        elif isinstance(item, str) and item in labels:
            out.append(labels.index(item))
    return out


async def answer_api(request: web.Request) -> web.Response:
    """Answer the job's open prompt (approve / deny an approval, select options of a choice)."""
    user = jobs_user(request)
    body = await _body(request)
    try:
        row = _job(user, request)
    except JobError as e:
        return _error(e)
    action = str(body.get("action") or "")
    prompt = payloads.open_prompt(user, row)
    picks: Optional[List[int]] = None
    if action == "select":
        picks = _selection(prompt or {}, body.get("selected"))
    try:
        run = followup.answer(user, row["session_id"], action, call_id=str(body.get("call_id") or ""),
                              selection=picks, device="jobs")
    except followup.Gone as e:
        return web.json_response({"error": str(e), "code": "gone"}, status=409)
    except SessionBusyError:
        return web.json_response({"error": "Dana is working on it.", "code": "busy"}, status=409)
    except ValueError as e:
        return web.json_response({"error": str(e), "code": "invalid"}, status=400)
    return _out(user, row["id"], run_id=run.run_id)


async def act_api(request: web.Request) -> web.Response:
    user = jobs_user(request)
    body = await _body(request)
    action = str(body.get("action") or "")
    try:
        row = _job(user, request)
        if action == "done":
            out = service.close(user, row["id"], store.DONE, service.CLOSED_BY_YOU)
            return _out(user, row["id"], undo_id=out["undo_id"])
        if action == "stop":
            out = service.close(user, row["id"], store.STOPPED, "Stopped by you")
            return _out(user, row["id"], undo_id=out["undo_id"])
        if action == "reopen":
            service.reopen(user, row["id"])
            return _out(user, row["id"])
        if action == "check_now":
            service.check_now(user, row["id"])
            return _out(user, row["id"])
    except JobError as e:
        return _error(e)
    return web.json_response({"error": "action must be done, stop, reopen or check_now", "code": "invalid"},
                             status=400)


async def delete_api(request: web.Request) -> web.Response:
    user = jobs_user(request)
    try:
        row = _job(user, request)
        service.delete(user, row["id"])
    except JobError as e:
        return _error(e)
    return web.json_response({"ok": True})


async def delete_wait_api(request: web.Request) -> web.Response:
    user = jobs_user(request)
    try:
        row = _job(user, request)
    except JobError as e:
        return _error(e)
    w = store.get_wait(user, request.match_info["wait_id"])
    if w is None or w["job_id"] != row["id"]:
        return web.json_response({"error": "Wait not found", "code": "not_found"}, status=404)
    if w["status"] in (store.WAITING, store.PAUSED):
        waits.cancel_one(user, w)
        store.add_step(user, row["id"], "note", f"You stopped the wait for “{w['condition']}”")
    return _out(user, row["id"])


def setup(app: web.Application) -> None:
    r = app.router
    r.add_get("/api/jobs", list_api)
    r.add_post("/api/jobs", create_api)
    r.add_get("/api/jobs/{id}", get_api)
    r.add_patch("/api/jobs/{id}", patch_api)
    r.add_post("/api/jobs/offers", offers_api)
    r.add_post("/api/jobs/{id}/tell", tell_api)
    r.add_post("/api/jobs/{id}/answer", answer_api)
    r.add_post("/api/jobs/{id}/act", act_api)
    r.add_delete("/api/jobs/{id}", delete_api)
    r.add_delete("/api/jobs/{id}/waits/{wait_id}", delete_wait_api)
    r.add_get("/jobs", pages_api.index_handler)
    r.add_get("/jobs/{id}", pages_api.index_handler)
