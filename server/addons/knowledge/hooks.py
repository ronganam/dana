"""The knowledge addon's composer hooks (docs/knowledge.md): global search over projects and
entries; the project keeper's proposals from a call (``call_suggestions``) and accepting them
(``suggestion_kind:entry_update``), both read by the phone addon's suggestions; and the
``money_evidence`` provider (an entry's field naming a charge's amount, such as an option's price:
docs/money.md, "Explaining a charge")."""

import datetime
from typing import Any, Dict, List

from core.addons import Hit, helpers
from core.db import get_db_connection
from core.text import mentions_amount
from core.users import User
from addons.knowledge import entries, keeper, projects, values
from addons.knowledge.addon import addon

# An option's price is quoted well before it is paid: entries changed this long before the window count.
EVIDENCE_LEAD_DAYS = 120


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


@addon.provide("money_evidence")
def money_evidence(user: User, amount: float, start: datetime.datetime, end: datetime.datetime) -> List[Dict[str, Any]]:
    """Entries ``user`` can see, changed from :data:`EVIDENCE_LEAD_DAYS` before ``start`` to ``end``, whose title
    or a field names ``amount`` (a decision's option with that price)."""
    where, args = entries.visible_sql(user)
    since = (start - datetime.timedelta(days=EVIDENCE_LEAD_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection() as conn:
        rows = conn.execute(f"SELECT e.id, e.title, e.fields, e.updated_at, p.title AS project FROM entries e "
                            f"LEFT JOIN projects p ON p.id = e.project_id WHERE {where} AND e.updated_at >= ? "
                            f"AND e.updated_at < ?", (*args, since, end.strftime("%Y-%m-%d %H:%M:%S"))).fetchall()
    out = []
    for r in rows:
        fields = [f for f in values.loads_json(r["fields"], []) if isinstance(f, dict)]
        hit = next((f for f in fields if mentions_amount(str(f.get("value") or ""), amount)), None)
        if hit is None and not mentions_amount(r["title"], amount):
            continue
        where_ = f" in {r['project']}" if r["project"] else ""
        detail = f"{hit.get('name') or 'Value'}: {hit.get('value')}" if hit else r["title"]
        out.append({"source": "entry", "title": f"“{r['title']}”{where_}", "detail": detail,
                    "at": str(r["updated_at"] or "").replace(" ", "T"), "ref": {"type": "entry", "id": r["id"]}})
    return out
