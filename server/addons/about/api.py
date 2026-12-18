"""HTTP routes for "About you" (the learner runs as a job: hooks.py).

    GET    /api/about                 → {sections: [{key, label, facts: [...]}], used_chars, max_chars, proposed, removed}
    POST   /api/about/facts           {text, section?}   → 201 {ok, fact, undo_id}
    PUT    /api/about/facts/{id}      {text?, section?}  → {ok, fact, undo_id}
    DELETE /api/about/facts/{id}                          → {ok, undo_id}
    POST   /api/about/facts/{id}/accept  {text?, section?} → {ok, fact, accepted, undo_id}
    POST   /api/about/facts/{id}/dismiss                  → {ok, undo_id}
    POST   /api/about/facts/{id}/restore                  → {ok, fact, undo_id}
    GET    /api/about/recall?q=&section=                  → the recall tool's findings as JSON
    GET    /api/about/conversations?q=&before=&limit=     → {conversations, before, keep_days, keep_choices}
    GET    /api/about/conversations/{id}                  → {conversation}
    DELETE /api/about/conversations/{id}                  → {ok}
    DELETE /api/about/conversations   {confirm: true}     → {ok, deleted_messages} (the thread and the archive)
    PUT    /api/about/conversations/keep  {keep}          → {ok, keep_days}

Every route answers for the request's user, who must have ``about``
connected (else 403 ``not_connected`` from the addon middleware);
another user's fact id is 404 like an unknown one. Undo ids go to
``POST /api/undo/{id}`` (core/undo.py). Shapes: docs/about.md. Registered with
the app by the addon loader (``setup(app)``). The old ``/api/memories`` routes (old
clients, the old shape) are here too:

    GET    /api/memories              → [{key: "fact_<id>", value, category, updated_at}]
    POST   /api/memories              {key, value, category?} → {status, key}
    DELETE /api/memories/{key}                            → {status, key, undo_id?}
"""
import logging
from typing import Any, Dict, Optional

from aiohttp import web

from core import thread, thread_archive, undo
from core.auth import request_user
from core.runs import runs
from core.users import User
from addons.about import archive, facts, legacy, recall
from addons.about.values import SECTION_KEYS
from core.addons import store
from core.same_origin import json_body

logger = logging.getLogger(__name__)


def about_user(request: web.Request) -> User:
    """The request's user, who must have ``about`` connected (``store.NotConnected``
    → 403 ``not_connected`` from the middleware)."""
    user = request_user(request)
    store.require(user, facts.ADDON)
    return user


def _err(message: str, status: int = 400) -> web.Response:
    return web.json_response({"ok": False, "error": message}, status=status)


async def _body(request: web.Request) -> Optional[Dict[str, Any]]:
    try:
        data = await json_body(request)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


async def get_about_api(request: web.Request) -> web.Response:
    user = about_user(request)
    try:
        return web.json_response(facts.grouped(user))
    except Exception as e:
        logger.error(f"GET /api/about failed: {e}", exc_info=True)
        return _err(str(e), 500)


async def add_fact_api(request: web.Request) -> web.Response:
    user = about_user(request)
    data = await _body(request)
    if data is None:
        return _err("Expected a JSON object.")
    section = data.get("section")
    if section is not None and section not in SECTION_KEYS:
        return _err(f"section must be one of: {', '.join(SECTION_KEYS)}")
    try:
        fact, created = facts.add_fact(user, str(data.get("text") or ""), section, source_kind="owner")
    except ValueError as e:
        return _err(str(e))
    undo_id = None
    if created:
        fid = fact["id"]
        undo_id = undo.record(f"Added: {fact['text']}", lambda: facts.forget_fact(user, fid), source="about_api")
    return web.json_response({"ok": True, "fact": facts.public(fact), "created": created, "undo_id": undo_id},
                             status=201 if created else 200)


async def update_fact_api(request: web.Request) -> web.Response:
    user = about_user(request)
    fact_id = request.match_info["id"]
    data = await _body(request)
    if data is None:
        return _err("Expected a JSON object.")
    if "text" not in data and "section" not in data:
        return _err("Send text and/or section.")
    snap = facts.snapshot(user, fact_id)
    try:
        fact = facts.update_fact(user, fact_id, text=data.get("text"), section=data.get("section"))
    except LookupError:
        return _err("No such fact.", 404)
    except ValueError as e:
        return _err(str(e))
    undo_id = undo.record(f"Changed back: {snap['text']}", lambda: facts.restore_snapshot(user, snap),
                          source="about_api") if snap else None
    return web.json_response({"ok": True, "fact": facts.public(fact), "undo_id": undo_id})


async def delete_fact_api(request: web.Request) -> web.Response:
    user = about_user(request)
    fact_id = request.match_info["id"]
    current = facts.get_fact(user, fact_id)
    if not current or current["status"] != "active" or not facts.forget_fact(user, fact_id):
        return _err("No such fact.", 404)
    undo_id = undo.record(f"Forgot: {current['text']}", lambda: facts.restore_fact(user, fact_id),
                          source="about_api")
    return web.json_response({"ok": True, "undo_id": undo_id})


async def accept_fact_api(request: web.Request) -> web.Response:
    """Accept a proposal (its text / section edited when given)."""
    user = about_user(request)
    fact_id = request.match_info["id"]
    data = await _body(request) or {}
    snap = facts.snapshot(user, fact_id)
    try:
        fact, accepted = facts.accept_fact(user, fact_id, text=data.get("text"), section=data.get("section"))
    except LookupError:
        return _err("No such proposal.", 404)
    except ValueError as e:
        return _err(str(e))
    undo_id = undo.record(f"Back to proposed: {snap['text']}", lambda: facts.restore_snapshot(user, snap),
                          source="about_api") if snap else None
    return web.json_response({"ok": True, "fact": facts.public(fact), "accepted": accepted, "undo_id": undo_id})


async def dismiss_fact_api(request: web.Request) -> web.Response:
    """Turn down a proposal (it stays listed under Dismissed, restorable)."""
    user = about_user(request)
    fact_id = request.match_info["id"]
    snap = facts.snapshot(user, fact_id)
    if not snap or snap["status"] != "proposed" or not facts.dismiss_fact(user, fact_id):
        return _err("No such proposal.", 404)
    undo_id = undo.record(f"Back to proposed: {snap['text']}", lambda: facts.restore_snapshot(user, snap),
                          source="about_api")
    return web.json_response({"ok": True, "undo_id": undo_id})


async def restore_fact_api(request: web.Request) -> web.Response:
    """Bring back a dismissed proposal (proposed again) or a removed fact (active again)."""
    user = about_user(request)
    fact_id = request.match_info["id"]
    snap = facts.snapshot(user, fact_id)
    if not snap or snap["status"] in ("active", "proposed") or not facts.restore_fact(user, fact_id):
        return _err("No such fact.", 404)
    undo_id = undo.record(f"Removed again: {snap['text']}", lambda: facts.restore_snapshot(user, snap),
                          source="about_api")
    return web.json_response({"ok": True, "fact": facts.public(facts.get_fact(user, fact_id) or {}), "undo_id": undo_id})


async def recall_api(request: web.Request) -> web.Response:
    """What the ``recall`` tool finds for ``q`` (docs/about.md, "Recall")."""
    user = about_user(request)
    section = request.query.get("section") or None
    if section is not None and section not in SECTION_KEYS:
        return _err(f"section must be one of: {', '.join(SECTION_KEYS)}")
    return web.json_response(await recall.search(user, request.query.get("q", ""), section))


def _int(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


async def conversations_api(request: web.Request) -> web.Response:
    """A page of past conversations, newest first, or those matching ``q``."""
    user = about_user(request)
    q = (request.query.get("q") or "").strip()
    limit = _int(request.query.get("limit")) or 30
    if q:
        body: Dict[str, Any] = {"conversations": thread_archive.search_conversations(user.id, q, min(limit, 50)),
                                "before": None}
    else:
        body = thread_archive.conversations(user.id, before=_int(request.query.get("before")), limit=limit)
    body.update({"keep_days": archive.keep_days(user), "keep_choices": list(archive.KEEP_CHOICES)})
    return web.json_response(body)


async def conversation_api(request: web.Request) -> web.Response:
    user = about_user(request)
    conv = thread_archive.conversation(user.id, _int(request.match_info["id"]) or 0)
    if conv is None:
        return _err("No such conversation.", 404)
    return web.json_response({"conversation": conv})


async def delete_conversation_api(request: web.Request) -> web.Response:
    user = about_user(request)
    if not thread_archive.delete_conversation(user.id, _int(request.match_info["id"]) or 0):
        return _err("No such conversation.", 404)
    return web.json_response({"ok": True})


async def delete_history_api(request: web.Request) -> web.Response:
    """Delete the whole conversation history: every message of the shared
    thread and every past conversation (no undo). Needs ``{"confirm": true}``;
    409 ``session_busy`` while Dana is answering in the thread."""
    user = about_user(request)
    data = await _body(request) or {}
    if data.get("confirm") is not True:
        return _err('Send {"confirm": true} to delete every message and past conversation.')
    busy = runs.active(user.id, thread.THREAD_ID)
    if busy is not None:
        return web.json_response({"ok": False, "error": "Dana is still answering; try again in a moment.",
                                  "code": "session_busy", "active_run": busy.info()}, status=409)
    n = thread.delete_history(user.id)
    logger.info(f"About: user {user.id} deleted their conversation history ({n} thread messages)")
    return web.json_response({"ok": True, "deleted_messages": n})


async def keep_api(request: web.Request) -> web.Response:
    """Set how long past conversations are kept (``forever`` or days)."""
    user = about_user(request)
    data = await _body(request)
    if data is None:
        return _err("Expected a JSON object.")
    try:
        days = archive.set_keep(user, str(data.get("keep") or ""))
    except ValueError as e:
        return _err(str(e))
    return web.json_response({"ok": True, "keep_days": days})


# --- Old /api/memories endpoints -------------------------------------------------

def legacy_delete(user: User, key: str) -> Optional[Dict[str, Any]]:
    """``DELETE /api/memories/{key}`` for a ``fact_<id>`` key of ``user``: forget it.
    Returns the response body, or None when the key is not one of their active facts."""
    if not key.startswith("fact_"):
        return None
    fact_id = key[5:]
    current = facts.get_fact(user, fact_id)
    if not current or current["status"] != "active" or not facts.forget_fact(user, fact_id):
        return None
    undo_id = undo.record(f"Forgot: {current['text']}", lambda: facts.restore_fact(user, fact_id),
                          source="api_memories")
    return {"status": "deleted", "key": key, "undo_id": undo_id}


async def get_memories_api(request: web.Request) -> web.Response:
    """GET /api/memories — old clients: "About you" facts in the old shape
    ({key: "fact_<id>", value, category: section, updated_at}); docs/about.md."""
    user = about_user(request)
    try:
        memories = legacy.legacy_list(user)
        return web.json_response(memories)
    except Exception as e:
        logger.error(f"API Error fetching memories: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


async def create_memory_api(request: web.Request) -> web.Response:
    """POST /api/memories — old clients: key "fact_<id>" edits that fact, any
    other key adds a fact ("key: value")."""
    user = about_user(request)
    try:
        data = await json_body(request)
        key = (data.get("key") or "").strip()
        value = (data.get("value") or "").strip()
        category = (data.get("category") or "general").strip()

        if not key or not value:
            return web.json_response({"error": "Key and Value are required"}, status=400)

        try:
            fact = legacy.legacy_upsert(user, key, value, category)
        except ValueError as e:
            return web.json_response({"error": str(e)}, status=400)
        return web.json_response({"status": "created", "key": f"fact_{fact['id']}"})
    except Exception as e:
        logger.error(f"API Error creating memory: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


async def delete_memory_api(request: web.Request) -> web.Response:
    """DELETE /api/memories/{key} — "fact_<id>" forgets that fact (+ undo_id);
    any other key deletes an old memories row as before (only for the user who
    owns the old memories, docs/about.md)."""
    user = about_user(request)
    key = request.match_info.get("key")
    if key is None:
        return web.json_response({"error": "Key is required"}, status=400)
    try:
        forgotten = legacy_delete(user, key)
        if forgotten:
            return web.json_response(forgotten)
        success = legacy.delete_old_memory(user, key)
        if not success:
            return web.json_response({"error": "Memory not found"}, status=404)
        return web.json_response({"status": "deleted", "key": key})
    except Exception as e:
        logger.error(f"API Error deleting memory {key}: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


def setup(app: web.Application) -> None:
    app.router.add_get("/api/about", get_about_api)
    app.router.add_post("/api/about/facts", add_fact_api)
    app.router.add_put("/api/about/facts/{id}", update_fact_api)
    app.router.add_delete("/api/about/facts/{id}", delete_fact_api)
    app.router.add_post("/api/about/facts/{id}/accept", accept_fact_api)
    app.router.add_post("/api/about/facts/{id}/dismiss", dismiss_fact_api)
    app.router.add_post("/api/about/facts/{id}/restore", restore_fact_api)
    app.router.add_get("/api/about/recall", recall_api)
    app.router.add_get("/api/about/conversations", conversations_api)
    app.router.add_delete("/api/about/conversations", delete_history_api)
    app.router.add_put("/api/about/conversations/keep", keep_api)
    app.router.add_get("/api/about/conversations/{id}", conversation_api)
    app.router.add_delete("/api/about/conversations/{id}", delete_conversation_api)
    app.router.add_get("/api/memories", get_memories_api)
    app.router.add_post("/api/memories", create_memory_api)
    app.router.add_delete("/api/memories/{key}", delete_memory_api)
