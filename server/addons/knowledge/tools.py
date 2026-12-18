"""The knowledge tools: projects and the entries saved in them, for the
calling user (their own projects and the ones shared with them;
docs/access.md, "Sharing"). Data access lives in :mod:`.projects` and
:mod:`.entries`; every change registers an undo (docs/agent-actions.md).
"""

import logging
from typing import Any, Callable, Dict, Optional

from core import authorship, outbound, undoable
from core.db import get_db_connection
from core.text import escape_markdown
from core.users import User
from core.addons import Approval, Color, Connection, Connector, Emoji, quoted, sharing
from core.addons.hooks import clean
from addons.knowledge import entries, files, keep, keeper, links, projects, sections
from addons.knowledge.entries import ENTRY_COLUMNS
from addons.knowledge.addon import addon
from addons.knowledge.projects import PROJECT_COLUMNS
from addons.knowledge.sections import SECTION_COLUMNS
from addons.tasks import service as tasks_service
from addons.knowledge.values import (DECISIONS, KINDS, STATUSES, as_number, clean_str, loads_json,
                                           norm_section_kind)

# A file's text shown by get_knowledge_item (tool results are capped at 12,000 characters).
FILE_TEXT_CHARS = 6000
DECISION_WORDS = {"": "option", "shortlist": "shortlisted", "chosen": "CHOSEN", "rejected": "rejected"}

logger = logging.getLogger(__name__)


# --- Undo support ---

def _record_project_created(user: User, project_id: str, title: str) -> None:
    created = undoable.row("projects", "id", project_id, PROJECT_COLUMNS)
    if not created:
        return

    def _undo():
        with get_db_connection() as conn:
            # scoped: undo of the project this user just created: anything saved into it since keeps it
            busy = conn.execute("SELECT 1 FROM entries WHERE project_id = ?", (project_id,)).fetchone() \
                or tasks_service.project_in_use(project_id)
        if busy:
            raise undoable.UndoConflict("Things were saved into the project since, so it was kept.")
        current = undoable.row("projects", "id", project_id, PROJECT_COLUMNS)
        if current is None:
            return
        if not undoable.same(current, created, PROJECT_COLUMNS):
            raise undoable.UndoConflict("The project was changed since, so it was kept.")
        projects.delete_project(user, project_id)

    undoable.safe_record(f"Created project “{clean_str(title)}”", _undo, "create_project")


def _entry_guard(user: User, entry_id: str) -> Callable[[], None]:
    """An undo guard: refuse once ``user`` can no longer change the entry (its
    project unshared or made read-only for them); an entry that is gone is
    left to the undo itself."""
    def _guard() -> None:
        if undoable.row("entries", "id", entry_id, ("id",)) is not None and not entries.can_edit(user, entry_id):
            raise undoable.UndoConflict("You can no longer change this entry, so it was left as it is.")
    return _guard


def _error(e: Exception) -> str:
    return f"Error: {e}"


def _section_id(user: User, project_id: Optional[str], ref: Optional[str]) -> Optional[str]:
    """The id of the section ``ref`` (id or title) of ``project_id``; "" for "no section";
    None when ``ref`` is None (leave as is).

    Raises:
        LookupError: no such section in the project.
    """
    if ref is None:
        return None
    if not clean_str(ref):
        return ""
    found = sections.find_section(user, project_id or "", ref)
    if found is None:
        raise LookupError(f"No section '{clean_str(ref)}' in this project. Use `list_project_entries` to see its "
                          "sections, or `create_section`.")
    return found["id"]


def _project_id(user: User, ref: str) -> str:
    """The id of the project ``ref`` (id or title, an active one first) that ``user`` sees.

    Raises:
        LookupError: no such project.
    """
    ref = clean_str(ref)
    found = [p for p in projects.list_projects(user) if p["id"] == ref or p["title"].lower() == ref.lower()]
    found.sort(key=lambda p: (p["id"] != ref, p["status"] != "active"))
    if not found:
        raise LookupError(f"No project '{ref}'. Use `list_projects` to find it.")
    return found[0]["id"]


def _find_file(user: User, entry_id: str, ref: str) -> Optional[dict]:
    """The file ``ref`` (id or name, as `get_knowledge_item` lists it) on an entry ``user`` sees."""
    entry = entries.get_entry(user, entry_id)
    ref = clean_str(ref)
    for f in (entry or {}).get("files") or []:
        if f["id"] == ref:
            return f
    return next((f for f in (entry or {}).get("files") or [] if f["name"].lower() == ref.lower()), None)


def _merge_columns(current: list, given: Any) -> list:
    """``current`` columns with ``given`` merged in by key, else name (case-insensitive): a match is
    updated, ``"remove": true`` drops it, anything else is added; untouched ones stay."""
    merged = [dict(c) for c in current if isinstance(c, dict)]
    for raw in loads_json(given, []) if not isinstance(given, list) else given:
        raw = {"name": raw} if isinstance(raw, str) else raw
        if not isinstance(raw, dict):
            continue
        key, name = clean_str(raw.get("key")), clean_str(raw.get("name")).lower()
        at = next((i for i, c in enumerate(merged) if key and c.get("key") == key), None)
        if at is None:
            at = next((i for i, c in enumerate(merged) if name and c.get("name", "").lower() == name), None)
        if raw.get("remove"):
            if at is not None:
                merged.pop(at)
        elif at is not None:
            merged[at] = {**merged[at], **{k: v for k, v in raw.items() if k not in ("remove", "key")}}
        else:
            merged.append(raw)
    return merged


def _value_text(field: dict, currency: str) -> str:
    value = field.get("value")
    if value is None or value == "":
        return "—"
    if field.get("type") == "checkbox":
        return "yes" if value else "no"
    if field.get("type") == "money" and as_number(value) is not None:
        return f"{as_number(value):,} {currency}"
    return str(value)


# --- Agent tools ---

@addon.tool(stores={"title": "projects.title", "description": "projects.description", "tags": "projects.tags"}, is_write=True)
async def create_project(conn: Connection, title: str, description: str = "", icon: Emoji = "📁", color: Color = "#6366f1",
                         tags: Optional[list] = None, target_date: Optional[str] = None,
                         budget: Optional[float] = None) -> str:
    """Create a new project/topic that groups related sections, entries and tasks (e.g. wedding, trip, flat hunt).

    Call this only after `list_projects` shows no matching active project, and only when the topic
    clearly will collect multiple notes/links/tasks. The project title is a short label in the user's
    language; description is one sentence. The returned ID is passed to `create_section` / `save_knowledge_item`.

    Args:
        title: The name of the project (e.g. "Paris Trip 2026").
        description: Optional one-line details about the project.
        icon: Optional emoji icon for the project, one emoji (e.g. "💍" for a wedding).
        color: Optional accent color as a hex value (e.g. "#e11d48"), or a color's name.
        tags: Optional list of short labels for the project.
        target_date: Optional ISO date the project points at (the wedding day, the flight), shown as a countdown.
        budget: Optional total budget in the user's currency; chosen options' prices are counted against it.
    """
    try:
        project_id = projects.create_project(conn.user, title, description, icon, color, tags, target_date, budget)
        _record_project_created(conn.user, project_id, title)
        return f"Successfully created project '{escape_markdown(title)}' with ID `{project_id}`."
    except Exception as e:
        logger.error(f"Error creating project: {e}", exc_info=True)
        return f"Error creating project: {e}"


@addon.tool(connector=Connector(
    "list_knowledge_projects", "List knowledge projects", gives="your projects", others_text=True,
    description=("List the projects (topics) of the user's knowledge base in Dana, with their IDs and entry and task "
                 "counts, optionally by status ('active' or 'archived'). Every saved entry belongs to one.")))
async def list_projects(conn: Connection, status: Optional[str] = None) -> str:
    """List all projects/topics (titles + IDs + entry/task counts), optionally filtered by status.

    Use as the first step before saving anything, to find the project to save into.

    Args:
        status: Status to filter by ('active' or 'archived'). Defaults to None (all projects).
    """
    try:
        found = projects.list_projects(conn.user, status)
        if not found:
            return "No projects found" + (f" with status '{status}'." if status else ".")

        res = (status.capitalize() if status else "All") + " Projects:\n"
        for p in found:
            icon = p.get("icon") or "📁"
            title = escape_markdown(p["title"])
            desc = escape_markdown(p["description"])
            st = escape_markdown(p["status"])
            counts = f"({p['entry_count']} entries, {p['task_count']} tasks"
            if p.get("decisions"):
                counts += f", {p['decided']}/{p['decisions']} decisions made"
            if p.get("target_date"):
                counts += f", date {p['target_date']}"
            if p.get("budget"):
                counts += f", budget {as_number(p['budget']):,}, committed {as_number(p['committed']) or 0:,}"
            counts += ")"
            shared = ""
            if p.get("shared_by") is not None:
                shared = (f" [shared by {escape_markdown(p['shared_by'])}"
                          f"{', read-only' if p['access'] == sharing.READ else ''}]")
            res += f"- {icon} **{title}** (`{p['id']}`) [{st}]{shared} {counts}: {desc}\n"
        return res
    except Exception as e:
        logger.error(f"Error listing projects: {e}", exc_info=True)
        return f"Error listing projects: {e}"


# Entry titles and previews can come from outside (a linked page's or video's title, a received file's name).
@addon.tool(untrusted_result=True, connector=Connector("list_knowledge_entries", "List a project's entries",
            gives="every entry of a project: notes, links and records with their fields (vendors, prices, contracts)"))
async def list_project_entries(conn: Connection, project_id: str, kind: Optional[str] = None,
                               status: Optional[str] = None, limit: int = 80) -> str:
    """Show a project's structure: its sections (with their columns and summary state) and every entry
    in each (id, title, decision, column values, file count, short preview).

    Use this to see what a project already contains BEFORE saving anything, so you never create a
    duplicate of something that is already there, and to find the section to save into. Bodies are
    truncated — call `get_knowledge_item` with the entry ID to read one in full (with its files).

    Args:
        project_id: The ID of the project to list (from `list_projects`).
        kind: Optional filter by kind ('note', 'record' or 'link'). Defaults to None (all kinds).
        status: Optional filter by status ('open', 'in_progress', 'done' or 'archived').
        limit: Maximum number of entries to return. Defaults to 80.
    """
    try:
        project = projects.get_project(conn.user, project_id)
        if project is None:
            return f"Error: Project with ID `{project_id}` not found. Use `list_projects` to find the right ID."
        if kind and kind not in KINDS:
            return f"Error: kind must be one of {', '.join(KINDS)}."
        if status and status not in STATUSES:
            return f"Error: status must be one of {', '.join(STATUSES)}."

        money = project["currency"]  # the owner's, also through a share
        rows = entries.entry_previews(conn.user, project_id, kind, status, limit)
        secs = sections.list_sections(conn.user, project_id)
        head = f"Project {project.get('icon') or ''} {escape_markdown(project['title'])}"
        if project.get("target_date"):
            head += f" | date {project['target_date']}"
        if project.get("budget"):
            head += f" | budget {as_number(project['budget']):,} {money}"
        res = head + "\n"
        if not rows and not secs:
            return res + "No sections and no entries yet. Nothing saved."

        def entry_line(e: dict, columns: Optional[list] = None) -> str:
            title = escape_markdown(e["title"] or "Untitled")
            bits = [e["kind"]]
            if e.get("decision"):
                bits.append(DECISION_WORDS.get(e["decision"], e["decision"]))
            if e.get("file_count"):
                bits.append(f"{e['file_count']} file{'s' if e['file_count'] != 1 else ''}")
            line = f"- **[{e['id']}]** {title} ({', '.join(bits)})"
            fields = [f for f in loads_json(e.get("fields"), []) if isinstance(f, dict)]
            if columns:
                names = [c["name"] for c in columns]
                by_name = {f.get("name"): f for f in fields}
                values = [f"{escape_markdown(n)}: {escape_markdown(_value_text(by_name[n], money))}" for n in names if n in by_name]
                if values:
                    line += "\n  " + " | ".join(values)
            preview = " ".join((e["body"] or "").split())[:120]
            if preview:
                line += f"\n  {escape_markdown(preview)}"
            return line + "\n"

        by_section: dict = {}
        for e in rows:
            by_section.setdefault(e.get("section_id") or "", []).append(e)
        for sec in secs:
            items = by_section.pop(sec["id"], [])
            res += f"\n## Section {sec.get('icon') or ''} {escape_markdown(sec['title'])} (`{sec['id']}`, {sec['kind']})\n"
            if sec["kind"] == "options":
                cols = ", ".join(f"{escape_markdown(c['name'])} ({c['type']}{', price' if c.get('role') == 'price' else ''})"
                                 for c in sec["columns"])
                res += f"Columns: {cols or 'none yet'}\n"
            res += f"Summary: {'written (' + str(len(sec['summary'])) + ' chars)' if sec.get('summary') else 'none yet'}\n"
            res += "".join(entry_line(e, sec["columns"]) for e in items) or "(no entries)\n"
        loose = [e for items in by_section.values() for e in items]
        if loose:
            res += "\n## Not in a section\n" + "".join(entry_line(e) for e in loose)
        res += "\nUse `get_knowledge_item(entry_id)` to read one in full."
        return res
    except Exception as e:
        logger.error(f"Error listing project entries: {e}", exc_info=True)
        return f"Error listing project entries: {e}"


@addon.tool(untrusted_result=True, connector=Connector(
    "get_knowledge_item", "Get a saved entry", gives="an entry in full: its text, fields, comments and the text of its files (PDFs, photos, recordings)",
    description=("Read one saved entry of the user's knowledge base in full: its Markdown body, fields, summary, tags, "
                 "comments and the text of its files (a PDF's or a photo's text, a recording's transcript). "
                 "search_knowledge and list_knowledge_entries give only a short preview.")))
async def get_knowledge_item(conn: Connection, item_id: str) -> str:
    """Read one saved entry in full: its Markdown body, fields, summary, tags, comments and the
    text of its files (a PDF's or a photo's text, a recording's transcript; read now if not yet).

    `search_knowledge` and `list_project_entries` only return a short preview. Use this whenever
    you need the actual details of a specific item (prices, contacts, decisions, dates).

    Args:
        item_id: The entry ID, as returned by `search_knowledge` or `list_project_entries`.
    """
    try:
        row = entries.entry_row(conn.user, item_id)
        entry = entries.get_entry(conn.user, item_id) if row else None
        if entry is None:
            return f"Error: No entry with ID `{item_id}`. Use `list_project_entries` or `search_knowledge` to find valid IDs."
        await files.fill_texts(row["user_id"], entry.get("files") or [])

        # An entry a connected app wrote: its words framed, naming the app (core/authorship.py).
        title = authorship.for_prompt(row, "title", "an entry's title", escape_markdown(entry.get("title") or "Untitled"))
        res = f"### {title}\n"
        res += f"- ID: `{entry['id']}` | kind: {entry['kind']} | status: {entry['status']} | priority: {entry['priority']}\n"
        if entry.get("section_id"):
            sec = sections.get_section(conn.user, entry["section_id"])
            if sec:
                res += f"- Section: {escape_markdown(sec['title'])} (`{sec['id']}`)\n"
        if entry.get("decision"):
            res += f"- Decision: {DECISION_WORDS.get(entry['decision'], entry['decision'])}\n"
        for label, key in (("Created", "created_at"), ("Updated", "updated_at"), ("Due", "due_at")):
            if entry.get(key):
                res += f"- {label}: {escape_markdown(str(entry[key]))}\n"
        if entry.get("url"):
            res += f"- URL: {authorship.for_prompt(row, 'url', 'an entry link', escape_markdown(str(entry['url'])))}\n"
        if entry.get("tags"):
            tags = ', '.join(escape_markdown(str(t)) for t in entry['tags'])
            res += "- Tags: " + authorship.for_prompt(row, "tags", "an entry's tags", tags) + "\n"
        if entry.get("shared_by") is not None:
            res += (f"- Shared by {escape_markdown(entry['shared_by'])}"
                    f"{' (read-only)' if entry['access'] == sharing.READ else ''}\n")

        if entry.get("fields"):
            res += "\n**Fields:**\n"
            for f in entry["fields"]:
                if isinstance(f, dict):
                    value = authorship.for_prompt(row, "fields", "an entry's field", escape_markdown(str(f.get('value', ''))))
                    res += f"- {escape_markdown(str(f.get('name', '?')))}: {value}\n"
        for label, key in (("Summary", "summary"), ("Transcript", "transcript")):
            if entry.get(key):
                text = escape_markdown(str(entry[key]))
                res += f"\n**{label}:**\n" + authorship.for_prompt(row, key, f"an entry's {key}", text) + "\n"
        if entry.get("body"):
            res += f"\n**Body:**\n{authorship.for_prompt(row, 'body', 'an entry body', entry['body'])}"
        if entry.get("files"):
            res += "\n\n**Files:**\n"
            for f in entry["files"]:
                note = f" — {escape_markdown(f['note'])}" if f.get("note") else ""
                res += (f"- {escape_markdown(f['name'])} (`{f['id']}`, {f['mime']}, "
                        f"{round((f.get('size') or 0) / 1024)} KB){note}\n")
                text = f.get("transcript") or ""
                if text:
                    cut = f" … (cut, {len(text):,} chars)" if len(text) > FILE_TEXT_CHARS else ""
                    label = "Transcript" if f["mime"].startswith("audio/") else "Text"
                    res += f"  {label}:\n{escape_markdown(text[:FILE_TEXT_CHARS])}{cut}\n"
                elif f.get("reading"):
                    res += "  (still being read: open the entry again in a minute)\n"
        if entry.get("comments"):
            res += "\n\n**Comments:**\n"
            for c in entry["comments"]:
                if isinstance(c, dict):
                    who = escape_markdown(str(c.get("author") or c.get("by") or ""))
                    text = escape_markdown(str(c.get("text") or c.get("body") or ""))
                    res += f"- {who}: {text}\n" if who else f"- {text}\n"
        return res
    except Exception as e:
        logger.error(f"Error getting knowledge item: {e}", exc_info=True)
        return f"Error getting knowledge item: {e}"


@addon.tool(is_write=True, connector=Connector(
    "add_knowledge_item", "Add a knowledge entry", stores={"title": "entries.title", "body": "entries.body", "fields": "entries.fields", "tags": "entries.tags", "url": "entries.url", "section": "", "decision": "entries.fields", "priority": ""}, gives="saving entries, and links Dana's server then downloads (a video, a recording, a page)", model=True,
    description=("Save an entry into a project of the user's knowledge base and return its ID: a note (free text), a "
                 "record (structured, with fields) or a link (a URL Dana turns into a transcript, summary and media). "
                 "list_knowledge_entries shows what a project already holds. In an 'options' section the entry is "
                 "one option: name its `fields` exactly as the section's columns, in their types.")))
async def save_knowledge_item(conn: Connection, project_id: str, kind: str = "note", title: str = "", body: str = "",
                              fields: Optional[list] = None, tags: Optional[list] = None,
                              priority: str = "medium", due_at: Optional[str] = None,
                              url: Optional[str] = None, section: Optional[str] = None,
                              decision: str = "") -> str:
    """Save an entry (note, record or link) into a project and return its ID (for
    update_knowledge_item / delete_knowledge_item / save_whatsapp_file). Check `list_project_entries`
    first so you never duplicate one. In an 'options' section the entry is one option: name its
    `fields` exactly as the section's columns, in their types.

    Args:
        project_id: The project's ID.
        kind: 'note' (free text), 'record' (structured: a vendor, a contract; give fields) or 'link'
            (a URL, auto-processed into a transcript, summary and media).
        title: Short label (max ~8 words, no markdown) in the user's language, e.g. "Photographer — Yanai".
        body: The full details as clean Markdown ('##' headings, **bold** key figures, '-' bullets);
            keep the user's facts, numbers, dates and wording verbatim.
        fields: Optional facts to compare or query later: [{"name": "Price", "type": "money", "value": 4500}];
            type: text, number, money (a plain number in the user's currency), phone, checkbox, date,
            url, select, rating (1-5).
        tags: Optional 2-4 short labels in the user's language (e.g. ["צלם", "תקציב"]).
        priority: 'low', 'medium' or 'high'.
        due_at: Optional ISO date (YYYY-MM-DD) when a deadline matters.
        url: Optional URL to attach and auto-process (usually with kind 'link').
        section: Optional section (title or ID) of the project to put the entry in.
        decision: For an option: '' (just an option), 'shortlist', 'chosen' or 'rejected'.
    """
    try:
        section_id = _section_id(conn.user, project_id, section) if projects.get_project(conn.user, project_id) else None
        entry_id = await entries.create_entry(
            conn.user, project_id, kind=kind, title=title, body=body, fields=fields, tags=tags,
            priority=priority, due_at=due_at, url=url, section_id=section_id, decision=decision,
        )
        if entry_id is None:
            return f"Error: Project with ID `{project_id}` not found."
        # Columns the user edits; link processing fills other ones (summary,
        # transcript, media) without blocking the undo.
        cols = ("title", "body", "fields", "status", "priority", "due_at", "tags", "section_id", "decision")
        created = undoable.row("entries", "id", entry_id, cols)
        if created:
            undoable.delete_created_row(f"Saved “{clean_str(title) or 'Untitled'}”", "entries", "id", entry_id,
                                        created, cols, "save_knowledge_item",
                                        guard=_entry_guard(conn.user, entry_id))
        return f"Successfully saved {kind} entry `{escape_markdown(title or 'Untitled')}` to project. ID: `{entry_id}`."
    except (projects.ReadOnly, outbound.Refused, entries.WrongSection, LookupError) as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error saving knowledge item: {e}", exc_info=True)
        return f"Error saving knowledge item: {e}"


# Matches AI summaries and transcripts of linked pages, videos and received files.
@addon.tool(untrusted_result=True, connector=Connector("search_knowledge", "Search saved knowledge",
            gives="searching all of it"))
async def search_knowledge(conn: Connection, query: str, project_id: Optional[str] = None) -> str:
    """Search the knowledge base (titles, bodies, AI summaries, transcripts, tags, fields, the text of
    attached files) by word prefix; shows the text around each hit.

    Use to answer the user's questions like 'what did I save/find about X?'. Prefer 1-2 concrete
    keywords (in the language the content is in) over full sentences. Pass project_id to scope the search to a project.

    Args:
        query: The search term(s), e.g. "צלם" or "insurance policy".
        project_id: Optional project ID to restrict the search to a specific project.
    """
    if not query.strip():
        return "Error: Search query cannot be empty."
    try:
        results = entries.search_entries(conn.user, query, project_id)
        if not results:
            return f"No results found for '{escape_markdown(query.strip())}'."

        res = f"Top results for '{escape_markdown(query.strip())}':\n"
        for item in results:
            proj = escape_markdown(item.get("project_title") or "unknown")
            title = escape_markdown(item["title"] or "Untitled")
            bits = [item["kind"]]
            if item.get("section_title"):
                bits.append(f"section {escape_markdown(item['section_title'])}")
            if item.get("decision"):
                bits.append(DECISION_WORDS.get(item["decision"], item["decision"]))
            where = ""
            if item.get("matched_file"):
                where = f"in file “{escape_markdown(item['matched_file'])}”: "
            elif item.get("matched") not in ("", "body", "title"):
                where = f"in {item['matched']}: "
            snippet = " ".join(escape_markdown(item.get("snippet") or "").split())
            snippet = snippet.replace(entries.HIT[0], "**").replace(entries.HIT[1], "**")
            if not snippet and item.get("matched") != "title":
                snippet = " ".join(escape_markdown((item.get("body") or "")[:200]).split())
            res += f"- **[{item['id']}]** [{proj}] {title} ({', '.join(bits)})"
            res += f" — {where}{snippet}\n" if snippet else "\n"
        return res + "Use `get_knowledge_item(item_id)` to read one in full."
    except Exception as e:
        logger.error(f"Error searching knowledge: {e}", exc_info=True)
        return f"Error searching knowledge: {e}"


@addon.tool(stores={"title": "projects.title", "description": "projects.description", "tags": "projects.tags"}, is_write=True)
async def update_project(conn: Connection, project_id: str, title: Optional[str] = None, description: Optional[str] = None,
                         status: Optional[str] = None, icon: Optional[Emoji] = None,
                         color: Optional[Color] = None, tags: Optional[list] = None,
                         target_date: Optional[str] = None, budget: Optional[float] = None) -> str:
    """Update a project's metadata (partial update: only provided arguments change). Entries and tasks
    are not touched here — use update_knowledge_item for entries. Rename the topic, change its icon/
    color/tags, or archive the whole project with status='archived' when it is finished.

    Args:
        project_id: The ID of the project to update.
        title: Optional new title.
        description: Optional new description.
        status: Optional new status ('active' or 'archived').
        icon: Optional new emoji icon, one emoji.
        color: Optional new accent color (hex, or a color's name).
        tags: Optional new list of labels.
        target_date: Optional ISO date the project points at (e.g. the wedding day), or "" to clear.
        budget: Optional total budget in the user's currency.
    """
    try:
        before = undoable.row("projects", "id", project_id, PROJECT_COLUMNS)
        updated = projects.update_project(
            conn.user, project_id, title=title, description=description, status=status,
            icon=icon, color=color, tags=tags, target_date=target_date, budget=budget,
        )
        if updated is None:
            return f"Error: Project `{project_id}` not found."
        after = undoable.row("projects", "id", project_id, PROJECT_COLUMNS)
        if before and after and not undoable.same(after, before, PROJECT_COLUMNS):
            label = (f"Archived “{after['title']}”" if after["status"] == "archived" != before["status"]
                     else f"Changed project “{after['title']}”")
            undoable.restore_row(label, "projects", "id", project_id, before, after, PROJECT_COLUMNS, "update_project")
        return f"Successfully updated project `{project_id}`."
    except sharing.NotOwner as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error updating project: {e}", exc_info=True)
        return f"Error updating project: {e}"


def _describe_delete_project(user: Optional[User], a: Dict[str, Any]) -> Approval:
    project = projects.get_project(user, clean(a.get("project_id"), 200))
    name = (project.get("title") or "") if project else ""
    title = f"Delete the project {quoted(name)} and everything in it" if name else "Delete a project"
    return Approval(title, "Delete project", "❌", title + "?", yes="Delete", no="Keep it")


@addon.tool(stores={}, is_write=True, confirm=True, describe=_describe_delete_project)
async def delete_project(conn: Connection, project_id: str) -> str:
    """Delete a project and its associated entries and tasks.

    Args:
        project_id: The ID of the project to delete.
    """
    try:
        project = projects.get_project(conn.user, project_id)
        if project is None:
            return f"Error: Project `{project_id}` not found."
        projects.delete_project(conn.user, project_id)
        return f"Successfully deleted project '{escape_markdown(project['title'])}' and its associated items."
    except sharing.NotOwner as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error deleting project: {e}", exc_info=True)
        return f"Error deleting project: {e}"


def _merged_fields(current: list, changes: list) -> list:
    """``current`` fields with ``changes`` applied by name: a known name is updated, a new one
    added, one given with "value": null removed (one without a value keeps it)."""
    out = [dict(f) for f in current if isinstance(f, dict)]
    for change in changes:
        name = clean_str(change.get("name")) if isinstance(change, dict) else ""
        if not name:
            continue
        at = next((i for i, f in enumerate(out) if clean_str(f.get("name")).casefold() == name.casefold()), None)
        if "value" in change and change["value"] is None:
            if at is not None:
                out.pop(at)
        elif at is None:
            out.append({"value": None, **change})
        else:
            out[at] = {**out[at], **change, "name": out[at].get("name")}
    return out


def _edited_body(body: str, edits: list) -> str:
    """``body`` with each {"old", "new"} edit applied; an empty "old" appends.

    Raises:
        LookupError: an "old" passage is not in the body exactly once.
    """
    for edit in edits:
        old, new = (str(edit.get(k) or "") for k in ("old", "new")) if isinstance(edit, dict) else ("", "")
        if not old:
            body = f"{body.rstrip()}\n\n{new.strip()}" if body.strip() else new.strip()
            continue
        found = body.count(old)
        if found != 1:
            raise LookupError(f"body_edits: {'no' if not found else found} matches for {old[:60]!r}; quote one exact, "
                              "unique passage of the body as `get_knowledge_item` shows it.")
        body = body.replace(old, new, 1)
    return body


CHANGE_WORDS = {"title": "title", "body": "body", "kind": "kind", "fields": "fields", "tags": "tags",
                "status": "status", "priority": "priority", "due_at": "due date", "url": "URL",
                "section_id": "section", "decision": "decision"}


@addon.tool(is_write=True, connector=Connector("update_knowledge_item", "Update a knowledge entry", stores={"title": "entries.title", "body": "entries.body", "body_edits": "entries.body", "fields": "entries.fields", "tags": "entries.tags", "url": "entries.url", "section": "", "decision": "entries.fields", "priority": "", "project": ""}, gives="changing entries, and a new link Dana's server then downloads", model=True))
async def update_knowledge_item(conn: Connection, item_id: str, title: Optional[str] = None, body: Optional[str] = None,
                                body_edits: Optional[list] = None, kind: Optional[str] = None,
                                fields: Optional[list] = None, tags: Optional[list] = None,
                                status: Optional[str] = None, priority: Optional[str] = None,
                                due_at: Optional[str] = None, url: Optional[str] = None,
                                section: Optional[str] = None, decision: Optional[str] = None,
                                project: Optional[str] = None) -> str:
    """Edit an existing entry; only the arguments you pass change. Send only what changes: the
    fields that change (not the whole list) and `body_edits` for a few lines (not the whole body).
    Record a decision on an option with decision='chosen' / 'shortlist' / 'rejected' ('' resets);
    move it along with status 'in_progress' / 'done', or 'archived' to sweep it away; move it to
    another project with `project`.

    Args:
        item_id: The ID of the entry to update.
        title: Optional new short title.
        body: Optional whole new Markdown body (to rewrite it; prefer body_edits for changes).
        body_edits: Optional exact replacements in the body, applied in order:
            [{"old": "Price: 13,400", "new": "Price: 12,400"}]; each "old" must appear exactly once.
            {"old": "", "new": "## Update\n- ..."} appends at the end.
        kind: Optional new kind ('note', 'record' or 'link').
        fields: Optional fields to set, matched by name (others are kept):
            [{"name": "Price", "type": "money", "value": 12400}]; "value": null removes that field.
        tags: Optional new list of labels (replaces them).
        status: Optional new status ('open', 'in_progress', 'done' or 'archived').
        priority: Optional new priority ('low', 'medium' or 'high').
        due_at: Optional new ISO date, or "" to clear.
        url: Optional new URL, or "" to clear.
        section: Optional section (title or ID) to move the entry to, or "" for none.
        decision: Optional decision: '', 'shortlist', 'chosen' or 'rejected'.
        project: Optional project (ID or title) to move the entry to; its section is cleared unless
            `section` names one of the new project's.
    """
    # An undo puts the link back with who had set it, and a moved entry back in its project and owner's hands.
    cols = (*ENTRY_COLUMNS, entries.URL_SETTER, "project_id", "user_id")
    try:
        if decision is not None and decision not in DECISIONS:
            return "Error: decision must be '', 'shortlist', 'chosen' or 'rejected'."
        if body is not None and body_edits:
            return "Error: pass either body (the whole new body) or body_edits, not both."
        current = entries.entry_row(conn.user, item_id)
        if current is None:
            return f"Error: Knowledge item `{item_id}` not found. Use `list_project_entries` or `search_knowledge`."
        if body_edits:
            body = _edited_body(current.get("body") or "", body_edits)
        if fields is not None:
            fields = _merged_fields(loads_json(current.get("fields"), []), fields)
        before = undoable.row("entries", "id", item_id, cols)
        project_id = _project_id(conn.user, project) if clean_str(project) else None
        section_id = _section_id(conn.user, project_id or current.get("project_id"), section)
        updated = entries.update_entry(
            conn.user, item_id, title=title, body=body, kind=kind, fields=fields, tags=tags,
            status=status, priority=priority, due_at=due_at, url=url, section_id=section_id, decision=decision,
            project_id=project_id,
        )
        if updated is None:
            return f"Error: Knowledge item `{item_id}` not found."
        after = undoable.row("entries", "id", item_id, cols)
        moved = bool(before and after and before["project_id"] != after["project_id"])
        changed = [w for k, w in CHANGE_WORDS.items() if before and after and before.get(k) != after.get(k)]
        if moved:
            changed.append("project")
        if changed:
            entry_guard = _entry_guard(conn.user, item_id)

            def _guard() -> None:
                entry_guard()
                if moved:  # moving it back needs the old project still writable
                    try:
                        projects.writable_project(conn.user, before["project_id"])
                    except (LookupError, projects.ReadOnly):
                        raise undoable.UndoConflict("You can no longer change the project it came from, "
                                                    "so it was left where it is.")

            undoable.restore_row(f"Changed “{after['title'] or 'Untitled'}”", "entries", "id", item_id,
                                 before, after, cols, "update_knowledge_item", guard=_guard)
        out = (f"Updated “{escape_markdown(after['title'] or 'Untitled')}” (`{item_id}`): {', '.join(changed)}."
               if changed and after else f"Nothing changed on `{item_id}`.")
        if moved:
            out += f" It is now in “{escape_markdown(projects.title_of(after['project_id']) or '')}”."
        sec = sections.get_section(conn.user, after["section_id"]) if after and after.get("section_id") else None
        if sec and sec.get("summary") and {"fields", "decision"} & set(changed):
            out += (f" The summary of section “{escape_markdown(sec['title'])}” was written before this change: "
                    "refresh it with `update_section` if it mentions this entry.")
        return out
    except (projects.ReadOnly, outbound.Refused, entries.WrongSection, LookupError) as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error updating knowledge item: {e}", exc_info=True)
        return f"Error updating knowledge item: {e}"


def _describe_delete_item(user: Optional[User], a: Dict[str, Any]) -> Approval:
    entry = entries.entry_row(user, clean(a.get("item_id"), 200))
    name = (entry.get("title") or "") if entry else ""
    title = f"Delete the note {quoted(name)}" if name else "Delete a note"
    return Approval(title, "Delete note", "❌", title + "?", yes="Delete", no="Keep it")


@addon.tool(stores={}, is_write=True, confirm=True, describe=_describe_delete_item)
async def delete_knowledge_item(conn: Connection, item_id: str) -> str:
    """Delete a specific knowledge entry.

    Args:
        item_id: The ID of the entry to delete.
    """
    try:
        if not entries.delete_entry(conn.user, item_id):
            return f"Error: Knowledge item `{item_id}` not found."
        return f"Successfully deleted knowledge item `{item_id}`."
    except projects.ReadOnly as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error deleting knowledge item: {e}", exc_info=True)
        return f"Error deleting knowledge item: {e}"


def _describe_update_file(user: Optional[User], a: Dict[str, Any]) -> Approval:
    found = _find_file(user, clean(a.get("item_id"), 200), clean(a.get("file"), 200)) if user else None
    name = found["name"] if found else ""
    title = f"Remove the file {quoted(name)}" if name else "Remove a file"
    return Approval(title, "Remove file", "❌", title + "?", yes="Remove", no="Keep it")


@addon.tool(stores={"name": "entry_files.name", "note": "entry_files.note", "file": ""}, is_write=True, confirm=lambda a: bool(a.get("remove")), describe=_describe_update_file)
async def update_entry_file(conn: Connection, item_id: str, file: str, name: Optional[str] = None,
                            note: Optional[str] = None, remove: bool = False) -> str:
    """Rename a file kept on an entry, change its note, or remove it (remove=true).

    Args:
        item_id: The entry's ID.
        file: The file's ID or name, as `get_knowledge_item` lists it.
        name: Optional new file name.
        note: Optional new note ("" clears it).
        remove: Remove the file from the entry.
    """
    try:
        found = _find_file(conn.user, item_id, file)
        if found is None:
            return f"Error: No file '{clean_str(file)}' on entry `{item_id}`. Use `get_knowledge_item` to see its files."
        if remove:
            files.delete_file(conn.user, item_id, found["id"])
            return f"Removed the file '{escape_markdown(found['name'])}'."
        before = undoable.row("entry_files", "id", found["id"], ("name", "note"))
        saved = files.update_file(conn.user, item_id, found["id"], name=name, note=note)
        after = undoable.row("entry_files", "id", found["id"], ("name", "note"))
        if saved and before and after and not undoable.same(after, before, ("name", "note")):
            undoable.restore_row(f"Changed file “{saved['name']}”", "entry_files", "id", found["id"], before, after,
                                 ("name", "note"), "update_entry_file", touch_updated_at=False,
                                 guard=_entry_guard(conn.user, item_id))
        return f"Updated the file '{escape_markdown(saved['name'] if saved else found['name'])}'."
    except projects.ReadOnly as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error updating entry file: {e}", exc_info=True)
        return f"Error updating entry file: {e}"


# --- Sections ---

@addon.tool(stores={"title": "project_sections.title", "columns": "project_sections.columns", "summary": "project_sections.summary"}, is_write=True)
async def create_section(conn: Connection, project_id: str, title: str, kind: str = "notes",
                         columns: Optional[list] = None, icon: Emoji = "", summary: str = "") -> str:
    """Add a section to a project. Use kind='options' for a decision among alternatives (photographers,
    venues, flats, flights): the options are entries in it that share the section's `columns`, and the
    user compares them side by side and marks one chosen. Use kind='notes' for free items (ideas,
    links, reminders). Check `list_project_entries` first so you never duplicate a section.

    Args:
        project_id: The project's ID.
        title: Short name in the user's language (e.g. "צלמים", "Venues").
        kind: 'options' or 'notes'.
        columns: For 'options': the facts every option is compared on, as
            [{"name": "מחיר", "type": "money", "role": "price"}, {"name": "טלפון", "type": "phone"}, ...].
            type: text, number, money, phone, checkbox, date, url, select, rating. role "price" marks the
            column counted toward the project's budget once an option is chosen. best: "low"/"high" marks
            which value wins a comparison (money defaults to low, rating to high). 3-8 columns.
        icon: Optional emoji, one (e.g. "📸").
        summary: Optional Markdown write-up of the section (the TL;DR / recommendation).
    """
    try:
        section_id = sections.create_section(conn.user, project_id, title, kind=kind, columns=columns,
                                             icon=icon, summary=summary)
        if section_id is None:
            return f"Error: Project `{project_id}` not found (or the title is empty)."
        created = undoable.row("project_sections", "id", section_id, SECTION_COLUMNS)

        def _undo():
            with get_db_connection() as db:
                # scoped: undo of the section this user just created: anything saved into it since keeps it
                busy = db.execute("SELECT 1 FROM entries WHERE section_id = ?", (section_id,)).fetchone()
            if busy:
                raise undoable.UndoConflict("Things were saved into the section since, so it was kept.")
            current = undoable.row("project_sections", "id", section_id, SECTION_COLUMNS)
            if current is None:
                return
            if created and not undoable.same(current, created, SECTION_COLUMNS):
                raise undoable.UndoConflict("The section was changed since, so it was kept.")
            sections.delete_section(conn.user, section_id)

        undoable.safe_record(f"Added section “{clean_str(title)}”", _undo, "create_section")
        return f"Created section '{escape_markdown(clean_str(title))}' ({norm_section_kind(kind)}). ID: `{section_id}`."
    except projects.ReadOnly as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error creating section: {e}", exc_info=True)
        return f"Error creating section: {e}"


@addon.tool(stores={"title": "project_sections.title", "columns": "project_sections.columns", "summary": "project_sections.summary"}, is_write=True)
async def update_section(conn: Connection, section_id: str, title: Optional[str] = None,
                         columns: Optional[list] = None, summary: Optional[str] = None,
                         icon: Optional[Emoji] = None, kind: Optional[str] = None) -> str:
    """Change a section (partial update). Use `summary` to write or refresh the section's Markdown
    write-up — for an options section: a short TL;DR comparison table, the recommendation, and what
    is still open — after options are added or change. `columns` are merged into the existing ones
    by `key` (else name): a given column changes that one (pass its `key` to rename it, keeping its
    values), a new one is added, {"name": ..., "remove": true} drops one; others stay.

    Args:
        section_id: The section's ID (from `list_project_entries`).
        title: Optional new title.
        columns: Optional columns to change, add or remove (see `create_section`).
        summary: Optional new Markdown summary ("" clears it).
        icon: Optional new emoji, one.
        kind: Optional 'options' or 'notes'.
    """
    try:
        before = undoable.row("project_sections", "id", section_id, SECTION_COLUMNS)
        if columns is not None and before:
            columns = _merge_columns(loads_json(before["columns"], []), columns)
        updated = sections.update_section(conn.user, section_id, title=title, columns=columns, summary=summary,
                                          icon=icon, kind=kind)
        if updated is None:
            return f"Error: Section `{section_id}` not found."
        after = undoable.row("project_sections", "id", section_id, SECTION_COLUMNS)
        if before and after and not undoable.same(after, before, SECTION_COLUMNS) and columns is None:
            # A column change also renames values inside entries; only plain changes are undoable.
            undoable.restore_row(f"Changed section “{after['title']}”", "project_sections", "id", section_id,
                                 before, after, SECTION_COLUMNS, "update_section")
        return f"Updated section `{section_id}`."
    except projects.ReadOnly as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error updating section: {e}", exc_info=True)
        return f"Error updating section: {e}"


def _describe_delete_section(user: Optional[User], a: Dict[str, Any]) -> Approval:
    section = sections.section_row(user, clean(a.get("section_id"), 200))
    name = (section.get("title") or "") if section else ""
    what = f"the section {quoted(name)}" if name else "a section"
    title = f"Delete {what}" + (" and the entries in it" if a.get("with_entries") else "")
    return Approval(title, "Delete section", "❌", title + "?", yes="Delete", no="Keep it")


@addon.tool(stores={}, is_write=True, confirm=True, describe=_describe_delete_section)
async def delete_section(conn: Connection, section_id: str, with_entries: bool = False) -> str:
    """Delete a section. Its entries stay in the project without a section, unless with_entries is true.

    Args:
        section_id: The section's ID.
        with_entries: Also delete the entries (and their files) in it.
    """
    try:
        section = sections.get_section(conn.user, section_id)
        if section is None:
            return f"Error: Section `{section_id}` not found."
        sections.delete_section(conn.user, section_id, with_entries=with_entries)
        return f"Deleted section '{escape_markdown(section['title'])}'."
    except projects.ReadOnly as e:
        return _error(e)
    except Exception as e:
        logger.error(f"Error deleting section: {e}", exc_info=True)
        return f"Error deleting section: {e}"


def record_file_added(user: User, entry_id: str, saved: dict) -> None:
    """Register the undo of a file just kept on an entry (removes it again)."""
    def _undo():
        if not entries.can_edit(user, entry_id):
            raise undoable.UndoConflict("You can no longer change this entry, so it was left as it is.")
        files.delete_file(user, entry_id, saved["id"])

    undoable.safe_record(f"Saved file “{saved['name']}”", _undo, "save_file")


# --- The project keeper and keeping things (keeper.py, keep.py, links.py) ---

def _money(value: Any, currency: str) -> str:
    return f"{as_number(value) or 0:,} {currency}".strip()


@addon.tool(untrusted_result=True)
async def get_project_overview(conn: Connection, project: str) -> str:
    """What a project gathered: its calls (date, who, summary), the people in them, amounts quoted in
    those calls, options chosen / rejected with prices, linked tasks and payments, and budget vs paid
    vs remaining. Use it for "how much did we pay / are we on budget / who did we talk to about X".

    Args:
        project: The project's ID or title.
    """
    try:
        pid = _project_id(conn.user, project)
        o = keeper.overview(conn.user, pid)
        p = projects.get_project(conn.user, pid)
        if o is None or p is None:
            return f"Error: no project '{project}'."
        cur = p.get("currency") or ""
        b = o["budget"]
        out = [f"{p.get('icon') or '📁'} {p['title']} (`{pid}`)",
               "Budget: " + (_money(b["budget"], cur) if b["budget"] else "not set")
               + f"; committed (chosen options) {_money(b['committed'], cur)}; paid {_money(b['paid'], cur)}"
               + (f"; remaining {_money(b['remaining'], cur)}" if b["remaining"] is not None else "")
               + f"; left to pay on chosen options {_money(b['left_to_pay'], cur)}."]
        if o["decisions"]:
            out.append("Decisions:")
            out += [f"- {d['section_title']}: {d['title']} — {d['decision']}"
                    + (f", {_money(d['price'], cur)}" if d["price"] else "") for d in o["decisions"]]
        if o["payments"]:
            out.append("Payments linked:")
            out += [f"- {x['date']} {x['merchant']}: {_money(x['amount'], cur)} (`{x['transaction_id']}`)"
                    for x in o["payments"]]
        if o["people"]:
            out.append("People in its calls: " + ", ".join(f"{x['name']} ({x['calls']})" for x in o["people"][:15]))
        if o["amounts"]:
            out.append("Amounts quoted in calls:")
            out += [f"- {str(a['at'])[:10]} {a['contact']}: {a['text']}" for a in o["amounts"][:20]]
        if o["calls"]:
            out.append(f"Calls ({len(o['calls'])}, newest first):")
            out += [f"- {str(c['at'])[:10]} [{c['id']}] {c['contact']}: {c['title']} — {c['summary'][:200]}"
                    for c in o["calls"][:15]]
        if o["tasks"]:
            out.append("Tasks: " + "; ".join(f"{t['title']} ({t['status']})" for t in o["tasks"][:15]))
        if o["proposals"]:
            out.append(f"Proposals waiting ({len(o['proposals'])}):")
            out += keeper.proposal_lines(o["proposals"][:10])
        return "\n".join(out)
    except LookupError as e:
        return _error(e)


@addon.tool(stores={"project": ""}, is_write=True, untrusted_result=True)
async def update_project_from_calls(conn: Connection, project: str) -> str:
    """Compile a project from its calls in one step: every call tagged with the project is read
    (no model) and each change it implies to the project's options — a new option for a caller who
    is none of them, a phone number or a price an option lacks or quotes differently, what was
    agreed — becomes a proposal the user accepts or dismisses (with Undo) on the project page or
    the Now screen. Use this for "find my calls about X and add what's missing"; do not go call by
    call. A proposal made before is not made again.

    Args:
        project: The project's ID or title.
    """
    try:
        pid = _project_id(conn.user, project)
        res = keeper.compile_from_calls(conn.user, pid)
    except (LookupError, projects.ReadOnly) as e:
        return _error(e)
    head = (f"Read {res['calls']} call(s) of the project: {res['new']} new proposal(s); "
            f"{len(res['proposals'])} waiting in all.")
    if not res["proposals"]:
        return head + " Nothing to change."
    return "\n".join([head, *keeper.proposal_lines(res["proposals"][:25]),
                      "They wait for the user on the project page (Proposals from calls); accept one only when "
                      "the user asks, with accept_call_suggestion."])


@addon.tool(stores={"project": ""}, is_write=True, needs=("money",))
async def link_transaction_to_project(conn: Connection, transaction_id: str, project: str) -> str:
    """Count a money transaction as a payment toward a project (its budget's "paid").

    Args:
        transaction_id: The transaction's ID (from the money tools).
        project: The project's ID or title.
    """
    try:
        pid = _project_id(conn.user, project)
        res = links.link(conn.user, "transaction", transaction_id, project_id=pid, role="payment")
    except (LookupError, ValueError, projects.ReadOnly) as e:
        return _error(e)
    title = projects.title_of(pid) or project
    return f"Already linked to “{title}”." if res["already"] else f"Linked the payment to “{title}”."


@addon.tool(stores={"project": "", "section": "", "title": "entries.title", "note": "entry_files.note"}, is_write=True)
async def keep_chat_images(conn: Connection, project: Optional[str] = None, item_id: Optional[str] = None,
                           section: Optional[str] = None, title: str = "", note: str = "", count: int = 1) -> str:
    """Keep the photo(s) the user just sent in this chat in a project: on an existing entry
    (`item_id`) or as a new note in `project` (in `section` when given). Use it when the user sends a
    photo of a quote, a venue, a receipt… and says to keep or save it.

    Args:
        project: The project's ID or title (for a new note).
        item_id: An existing entry to attach the photo(s) to instead.
        section: Optional section (title or ID) of the project for the new note.
        title: The new note's short title.
        note: A line about the photo.
        count: How many of the newest photos to keep (default 1, at most 10).
    """
    urls = keep.chat_images(conn.user, max(1, min(count, 10)))
    if not urls:
        return "Error: no photo from the user in this conversation."
    try:
        pid = _project_id(conn.user, project) if clean_str(project) and not item_id else None
        sid = _section_id(conn.user, pid, section) if pid and section else None
        target, kept = item_id, 0
        for url in reversed(urls):  # oldest first, on one entry
            res = await keep.keep_image(conn.user, url, project_id=pid, entry_id=target, section_id=sid or None,
                                        title=title, note=note)
            target, kept = res["entry_id"], kept + 1
    except (LookupError, ValueError, projects.ReadOnly, files.TooLarge, entries.WrongSection) as e:
        return _error(e)
    entry = entries.get_entry(conn.user, target) or {}
    return f"Kept {kept} photo(s) on “{escape_markdown(entry.get('title') or 'Photo')}” (`{target}`)."


@addon.tool(stores={"project": "", "note": "entries.body, entry_files.note", "warranty_until": ""}, is_write=True, needs=("money",))
async def keep_receipt(conn: Connection, transaction_id: str, project: Optional[str] = None,
                       warranty_until: Optional[str] = None, note: str = "", photo_from_chat: bool = False) -> str:
    """Keep a receipt / warranty for a purchase: an entry with the amount, date, merchant and warranty
    date, linked to the transaction, in `project` (else the user's "Receipts" project).

    Args:
        transaction_id: The purchase's transaction ID (from the money tools).
        project: Optional project (ID or title) to keep it in.
        warranty_until: Optional YYYY-MM-DD the warranty lasts until.
        note: Optional details (model, serial, where it was bought).
        photo_from_chat: Attach the photo the user just sent in this chat (the receipt).
    """
    try:
        pid = _project_id(conn.user, project) if clean_str(project) else None
        photo = keep.chat_images(conn.user, 1) if photo_from_chat else []
        if photo_from_chat and not photo:
            return "Error: no photo from the user in this conversation."
        res = await keep.keep_receipt(conn.user, transaction_id, project_id=pid, warranty_until=warranty_until or "",
                                      note=note, image_url=photo[0] if photo else None)
    except (LookupError, ValueError, projects.ReadOnly, files.TooLarge) as e:
        return _error(e)
    return f"Kept the receipt as `{res['entry_id']}`" + (" with the photo." if res["file"] else ".")
