"""The knowledge addon's composer hooks (docs/knowledge.md): global search over projects and
entries; the project keeper's proposals from a call (``call_suggestions``) and accepting them
(``suggestion_kind:entry_update``), both read by the phone addon's suggestions."""

from typing import Any, Dict, List

from core.addons import Hit, helpers
from core.users import User
from addons.knowledge import entries, keeper, projects
from addons.knowledge.addon import addon


@addon.search
def search_notes(user: User, q: str, limit: int) -> List[Hit]:
    """Entries and projects ``user`` can see: own and shared."""
    like = helpers.like_pattern(q)
    out: List[Hit] = []
    for r in entries.search_rows(user, entries.matching_ids(user, helpers.fts_query(q), like)):
        score = helpers.match_score(r["title"], q) if q.casefold() in (r["title"] or "").casefold() else 0.5
        out.append(Hit("note", r["id"], r["title"], r["project"] or (r["kind"] or "note").capitalize(),
                       score=score, extra={"project_id": r["project_id"]}))
    for r in projects.search_titles(user, like):
        out.append(Hit("note", f"project:{r['id']}", r["title"], "Project",
                       score=helpers.match_score(r["title"], q), extra={"project_id": r["id"]}))
    return sorted(out, key=lambda h: -h.score)[:limit]


@addon.provide("call_suggestions")
def call_entry_updates(user: User, call: Dict[str, Any], analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A fresh call tagged with one of ``user``'s projects proposes changes to its options."""
    return keeper.entry_updates_for_call(user, call, analysis)


@addon.provide(f"suggestion_kind:{keeper.KIND}")
async def accept_entry_update(user: User, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Accepting an ``entry_update`` suggestion: the entry changes (or is made), with an Undo."""
    return await keeper.apply_entry_update(user, payload)
