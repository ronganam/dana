"""The knowledge addon's composer hooks (docs/knowledge.md): global search over projects and
entries; the project keeper's proposals from a call (``call_suggestions``) and accepting them
(``suggestion_kind:entry_update``), both read by the phone addon's suggestions; the
``money_evidence`` provider (an entry's field naming a charge's amount, such as an option's price:
docs/money.md, "Explaining a charge"); what goes with a person removed from Dana (``removing_user``, ``user_leaves``); the files on entries other addons send (``@addon.provide("file")``)
and the projects' titles as words the user says (``spoken_words``: core/spoken_words.py);
daily at 04:50 the media files no entry has are removed (``media.sweep``)."""

import asyncio
import datetime
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from core import authorship, clock
from core.addons import Hit, helpers
from core.db import connection
from core.text import mentions_amount
from core.users import User
from addons.knowledge import entries, files, keeper, media, projects, values
from addons.knowledge.addon import addon
from addons.tasks import service as tasks_service

# An option's price is quoted well before it is paid: entries changed this long before the window count.
EVIDENCE_LEAD_DAYS = 120


_swept: Optional[datetime.date] = None  # the day of the last sweep


@addon.job(daily="04:50")
async def sweep_media(user: User) -> int:
    """Remove the media files no entry has: once a day, by the first user's run (the files are the server's)."""
    global _swept
    if _swept == clock.now().date():
        return 0
    _swept = clock.now().date()
    return await asyncio.to_thread(media.sweep)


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


@addon.removing_user
def files_of_user(user: User) -> List[Path]:
    """The files and media of the entries that go with ``user`` (theirs, and every entry of their projects).
    What they added to somebody else's project stays: it is that project's."""
    return files.of_user(user) + media.of_user(user)


@addon.user_leaves
def unlink_tasks(user: User, conn: sqlite3.Connection) -> None:
    """Others' tasks on the projects that go with ``user`` stay and lose the link."""
    tasks_service.unlink_projects_of(user, conn)


@addon.provide("spoken_words")
def spoken_words(user: User) -> List[str]:
    """The active projects, as the user calls them."""
    return [p["title"] for p in projects.active_projects(user)]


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
    with connection() as conn:
        rows = conn.execute(f"SELECT e.id, e.title, e.fields, e.updated_at, e.written_by_app, e.app_text, "
                            f"p.title AS project FROM entries e "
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
        found = {"source": "entry", "title": f"“{r['title']}”{where_}", "detail": detail,
                 "at": str(r["updated_at"] or "").replace(" ", "T"), "ref": {"type": "entry", "id": r["id"]}}
        # A connected app's words: named, so the prompt that shows them says whose they are (core/authorship.py).
        written = authorship.any_app(r, values.TEXT_COLUMNS)
        if written:
            found["added_by_app"] = authorship.app_name(written)
        out.append(found)
    return out


@addon.provide("file")
def entry_file(user: User, ref: str) -> Optional[Dict[str, Any]]:
    """The file ``file:<file id>`` (or a bare file id) on an entry ``user`` can see, as
    ``{name, mime, path}``; None for anything else."""
    file_id = ref.strip().removeprefix("file:").strip()
    entry_id = files.entry_of(file_id) if file_id else None
    row = files.file_row(user, entry_id, file_id) if entry_id else None
    path = files.file_path(user, entry_id, file_id) if row else None
    if row is None or path is None:
        return None
    return {"name": row["name"], "mime": row["mime"], "path": str(path)}
