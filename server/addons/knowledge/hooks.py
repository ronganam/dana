"""The knowledge addon's composer hooks: global search over projects and entries, the files on
entries other addons send (``@addon.provide("file")``) and notes other addons add to a project
(``@addon.provide("project_note")``) (docs/knowledge.md)."""

from typing import Any, Dict, List, Optional

from core.addons import Hit, helpers
from core.users import User
from addons.knowledge import entries, files, projects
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


@addon.provide("project_note")
async def project_note(user: User, title: str, body: str = "", project_id: Optional[str] = None) -> Dict[str, Any]:
    """A note ``title`` (``body``) in the project ``project_id`` when ``user`` can see it, else in a new
    project of theirs named ``title`` (the tasks addon's weekly review turns a task into one).
    Returns ``{project_id, project, entry_id}``."""
    project = projects.get_project(user, project_id) if project_id else None
    if project is None:
        project = projects.get_project(user, projects.create_project(user, title))
    entry_id = await entries.create_entry(user, project["id"], kind="note", title=title, body=body)
    return {"project_id": project["id"], "project": project["title"], "entry_id": entry_id}
