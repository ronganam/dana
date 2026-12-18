"""What the call and notification prompts know about their user: their saved
contacts, open tasks and pending suggestions (numbered, so an extracted item
can point at the one it is about), task lists, active projects,
zones and recent decisions on suggestions.

Every piece comes from that user's own addons through the functions
the other addons offer, and is simply absent when they lack the addon; nothing
of anyone else's is read.
"""
from __future__ import annotations

import datetime
import json
import logging
from typing import Any, Dict, List, Optional

from core import authorship, clock, user_profile, zones
from core.db import get_db_connection
from core.users import User
from core.addons import store
from addons.knowledge import projects as knowledge_projects
from addons.people import store as people_store
from addons.phone.calls.values import text
from addons.tasks import groups as task_groups, service as tasks_service
from addons.whatsapp import contacts as whatsapp_contacts

logger = logging.getLogger(__name__)


def known_people(user: Optional[User]) -> List[str]:
    """The user's saved contacts for the call-analysis prompt (their WhatsApp
    contacts: addons/whatsapp/contacts.py); none without ``people``."""
    if user is None or not people_store.has_people(user):
        return []
    return whatsapp_contacts.known_people(user)


def active_projects(user: Optional[User]) -> List[Dict[str, str]]:
    """Active projects the user can see (none without ``knowledge``)."""
    try:
        return knowledge_projects.active_projects(user)
    except Exception:
        return []


def open_tasks(user: Optional[User]) -> List[Dict[str, str]]:
    """Open tasks the user can see (none without ``tasks``)."""
    try:
        where, args = tasks_service.visible_sql(user, "")
        with get_db_connection() as conn:
            rows = conn.execute(
                f"SELECT id, title, written_by_app, app_text FROM tasks WHERE status != 'completed' AND {where} "
                "ORDER BY created_at DESC LIMIT 60", args).fetchall()
        # a title a connected app wrote says so: the prompts frame it (core/authorship.py)
        return [authorship.item_of(r, {"id": r["id"], "title": r["title"]}, tasks_service.TEXT_COLUMNS) for r in rows]
    except Exception:
        return []


# How many of the user's pending suggestions the prompts list (the newest).
MAX_PROMPT_SUGGESTIONS = 20


def pending_suggestions(user: Optional[User], limit: int = MAX_PROMPT_SUGGESTIONS) -> List[Dict[str, str]]:
    """The user's newest pending task / event suggestions (id, title), for the prompts."""
    if user is None:
        return []
    with get_db_connection() as conn:
        rows = conn.execute("SELECT id, payload FROM call_suggestions WHERE user_id = ? AND status = 'pending' "
                            "AND kind IN ('task', 'event', 'task_update') ORDER BY created_at DESC LIMIT ?",
                            (user.id, limit)).fetchall()
    out = []
    for r in rows:
        try:
            title = text(json.loads(r["payload"] or "{}").get("title"))
        except (ValueError, TypeError, AttributeError):
            continue
        if title:
            out.append({"id": r["id"], "title": title})
    return out


def known_refs(tasks: List[Dict[str, str]], pending: List[Dict[str, str]]) -> Dict[str, Dict[str, str]]:
    """Short numbers for what the user already has, as the prompts list it: ``t1``… their open
    tasks, ``s1``… their pending suggestions → ``{type, id, title}``. An extracted item about one
    of them names its number (``about``; addons/phone/known.py takes it from there)."""
    refs = {f"t{i + 1}": {**t, "type": "task", "id": t["id"], "title": t["title"]} for i, t in enumerate(tasks)}
    refs.update({f"s{i + 1}": {"type": "suggestion", "id": s["id"], "title": s["title"]}
                 for i, s in enumerate(pending)})
    return refs


def refs_of(ctx: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """The context's numbers (:func:`known_refs`), worked out from its lists when it has none."""
    return ctx.get("refs") or known_refs(ctx.get("open_tasks") or [], ctx.get("pending") or [])


def known_block(ctx: Dict[str, Any]) -> str:
    """The prompts' numbered list of what the user already has (:func:`known_refs`)."""
    refs = refs_of(ctx)
    tasks = [f"- {k}: {authorship.for_prompt(v, 'title', 'a task title', v['title'][:100])}"
             for k, v in refs.items() if v["type"] == "task"]
    sugg = [f"- {k}: {v['title'][:100]}" for k, v in refs.items() if v["type"] == "suggestion"]
    return ("Open tasks:\n" + ("\n".join(tasks) or "- (none)") + "\nSuggestions waiting for an answer:\n"
            + ("\n".join(sugg) or "- (none)"))


def task_group_names(user: Optional[User]) -> List[str]:
    """Names of the user's task lists (the defaults when there are none)."""
    try:
        return task_groups.group_names(user) or [g["name"] for g in task_groups.DEFAULT_GROUPS]
    except Exception:
        return ["General", "Home", "Work", "Shopping", "Health", "Personal"]


# user id → (loop time, zone names)
def zone_names(user: Optional[User]) -> List[str]:
    """The names of ``user``'s zones (core/zones.py; empty without a user)."""
    return [z.name for z in zones.list_zones(user)] if user is not None else []


async def gather_context(user: Optional[User]) -> Dict[str, Any]:
    """Everything the prompts use about ``user`` (see the module docstring)."""
    tasks, pending = open_tasks(user), pending_suggestions(user)
    return {
        "people": known_people(user),
        "projects": active_projects(user),
        "open_tasks": tasks,
        "pending": pending,
        "refs": known_refs(tasks, pending),
        "groups": task_group_names(user),
        "zones": zone_names(user),
        "feedback": suggestion_feedback(user),
    }


# Dismissals resolved together in this number or more are a bulk clear-out, not a judgment of each.
BULK = 4


def suggestion_feedback(user: Optional[User], days: int = 45, accepted: int = 8,
                        dismissed: int = 12) -> Dict[str, List[str]]:
    """The user's recent decisions on their suggestions, as short lines for the
    prompts: what they accepted (and how they rewrote it) and what they dismissed.
    Not decisions, so left out: suggestions that expired unanswered or whose moment
    passed, those Dana set aside as already known (addons/phone/known.py:
    ``known:…``, ``superseded:…``) and those cleared in bulk (``BULK`` or more
    resolved in the same second)."""
    since = (clock.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d")
    out: Dict[str, List[str]] = {"call": [], "notification": []}
    if user is None:
        return out
    try:
        with get_db_connection() as conn:
            rows = conn.execute(
                "SELECT source_type, status, payload FROM call_suggestions s WHERE user_id = ? "
                "AND status IN ('accepted', 'dismissed') AND COALESCE(result_ref, '') NOT IN ('expired', 'passed') "
                "AND COALESCE(result_ref, '') NOT LIKE 'known:%' AND COALESCE(result_ref, '') NOT LIKE 'superseded:%' "
                "AND kind != 'alert' AND COALESCE(resolved_at, created_at) >= ? "
                "AND (status = 'accepted' OR resolved_at IS NULL OR (SELECT COUNT(*) FROM call_suggestions b "
                "     WHERE b.user_id = s.user_id AND b.status = 'dismissed' AND b.resolved_at = s.resolved_at) < ?) "
                "ORDER BY COALESCE(resolved_at, created_at) DESC LIMIT 200", (user.id, since, BULK)).fetchall()
    except Exception as e:
        logger.warning(f"Couldn't read suggestion feedback: {e}")
        return out
    counts: Dict[tuple, int] = {}
    for r in rows:
        src = r["source_type"] or "call"
        if src not in out:
            continue
        cap = accepted if r["status"] == "accepted" else dismissed
        if counts.get((src, r["status"]), 0) >= cap:
            continue
        try:
            p = json.loads(r["payload"] or "{}")
        except (ValueError, TypeError):
            continue
        origin = text((p.get("description") or "").split("\n")[0]).rstrip(".:")
        title = text(p.get("title"))
        if not title:
            continue
        if r["status"] == "accepted" and p.get("suggested_title"):
            line = f"- accepted, rewritten: “{p['suggested_title']}” → “{title}” ({origin})"
        else:
            line = f"- {r['status']}: “{title}” ({origin})"
        out[src].append(line)
        counts[(src, r["status"])] = counts.get((src, r["status"]), 0) + 1
    return out


def feedback_prompt(user: Optional[User], ctx: Dict[str, Any], source: str) -> str:
    """The prompts' block of ``user``'s recent decisions ("" when there are none)."""
    lines = (ctx.get("feedback") or {}).get(source) or []
    if not lines:
        return ""
    who = user_profile.for_user(user)
    return (f"\n{who.first_name}'s recent decisions on suggestions like these (learn what {who.pronoun} "
            f"{who.agree('finds', 'find')} useful; "
            "don't suggest things like the dismissed ones):\n" + "\n".join(lines) + "\n")
