"""Keeping things the user sends or buys in a project (docs/knowledge.md, "Keep this").

- :func:`keep_image` — a photo the user sent in chat (``/api/images/<name>``,
  theirs only: core/images.py) kept as a file on an entry: an existing one,
  or a new note in a project (in a section when one is named). The web chat's
  "Keep" action on a message and the ``keep_chat_images`` tool both end here.
- :func:`chat_images` — the photos of the user's latest messages in the
  conversation a tool runs in (newest first).
- :func:`keep_receipt` — a receipt / warranty entry for one of the user's
  money transactions: a record with the amount, date, merchant and warranty
  date, linked to the transaction (:mod:`.links`, role ``receipt``), in the
  project given (else the user's "Receipts" project, made on first use),
  with the photo or file when there is one.

Every change registers an Undo.
"""
from __future__ import annotations

import datetime
import mimetypes
from typing import Any, Dict, List, Optional

from core import images, runs, session, undoable
from core.users import User
from addons.knowledge import entries, files, links, projects
from addons.knowledge.entries import ENTRY_COLUMNS
from addons.knowledge.values import clean_str

RECEIPTS_TITLE = "Receipts"


def chat_images(user: User, count: int = 1) -> List[str]:
    """The ``/api/images/…`` URLs of the user's newest photos in the conversation the current run
    belongs to, newest first (at most ``count``); empty outside a run."""
    run = runs.current_run()
    if run is None or run.user.id != user.id:
        return []
    found: List[str] = []
    for entry in reversed(session.get_history(user.id, run.session_id)):
        if entry.get("role") != "user" or not isinstance(entry.get("content"), list):
            continue
        for part in reversed(entry["content"]):
            url = (part.get("image_url") or {}).get("url", "") if isinstance(part, dict) else ""
            if url.startswith(images.URL_PREFIX) and images.get_image_path(url, user) is not None and url not in found:
                found.append(url)
        if len(found) >= count:
            break
    return found[:count]


def _image_bytes(user: User, url: str) -> tuple:
    path = images.get_image_path(url, user)
    if path is None:
        raise LookupError("That photo is not one of yours")
    return path.read_bytes(), mimetypes.guess_type(path.name)[0] or "image/jpeg", path.name


def _record_created(user: User, entry_id: str, title: str) -> Optional[str]:
    """Undo of an entry made here: deleted with its files (and links) while it is unchanged."""
    after = undoable.row("entries", "id", entry_id, ENTRY_COLUMNS) or {}

    def _undo() -> None:
        current = undoable.row("entries", "id", entry_id, ENTRY_COLUMNS)
        if current is None:
            return
        if not entries.can_edit(user, entry_id):
            raise undoable.UndoConflict("You can no longer change this entry, so it was left as it is.")
        if not undoable.same(current, after, ENTRY_COLUMNS):
            raise undoable.UndoConflict("It was changed since it was kept, so it stays.")
        entries.delete_entry(user, entry_id)
    return undoable.safe_record(f"Kept “{title}”", _undo, "knowledge.keep")


def _record_file(user: User, entry_id: str, file_id: str, name: str) -> Optional[str]:
    def _undo() -> None:
        files.delete_file(user, entry_id, file_id)
    return undoable.safe_record(f"Kept {name}", _undo, "knowledge.keep")


async def keep_image(user: User, url: str, *, project_id: Optional[str] = None, entry_id: Optional[str] = None,
                     section_id: Optional[str] = None, title: str = "", note: str = "") -> Dict[str, Any]:
    """Keep the user's chat photo ``url`` on entry ``entry_id``, or on a new note in project
    ``project_id``; returns ``{entry_id, file, undo_id, created}``.

    Raises:
        LookupError: the photo, project, section or entry is not one they can see.
        projects.ReadOnly: read-only share.
        ValueError: neither a project nor an entry.
    """
    data, mime, name = _image_bytes(user, url)
    created = False
    if not entry_id:
        if not project_id:
            raise ValueError("Keep it in a project or on an entry")
        entry_id = await entries.create_entry(user, project_id, kind="note", title=clean_str(title) or "Photo",
                                              body=clean_str(note), section_id=section_id or None)
        if entry_id is None:
            raise LookupError("Project not found")
        created = True
    saved = files.add_file(user, entry_id, name, mime, data, note=clean_str(note))
    if saved is None:
        raise LookupError("Entry not found")
    undo_id = (_record_created(user, entry_id, clean_str(title) or "Photo") if created
               else _record_file(user, entry_id, saved["id"], saved["name"]))
    return {"entry_id": entry_id, "file": saved, "undo_id": undo_id, "created": created}


def receipts_project(user: User) -> str:
    """The id of ``user``'s own "Receipts" project (made the first time it is needed)."""
    found = projects.find_owned(user, RECEIPTS_TITLE)
    return found or projects.create_project(user, RECEIPTS_TITLE, "Receipts and warranties of things you bought",
                                            icon="🧾")


async def keep_receipt(user: User, transaction_id: str, *, project_id: Optional[str] = None,
                       warranty_until: str = "", note: str = "", image_url: Optional[str] = None,
                       upload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A receipt / warranty entry for ``user``'s transaction, linked to it; returns
    ``{entry_id, link, file, undo_id}``. ``upload``: ``{name, mime, data}`` of a file sent along.

    Raises:
        LookupError: the transaction, photo or project is not one they can see.
        ValueError: ``warranty_until`` is not a date (only a date is kept).
        NotConnected: they lack ``money``.
        projects.ReadOnly: read-only share.
    """
    t = links.item(user, "transaction", transaction_id)
    if t is None:
        raise LookupError("Transaction not found")
    project_id = project_id or receipts_project(user)
    merchant = t.get("merchant") or t.get("description") or "Purchase"
    fields = [{"name": "Amount", "type": "money", "value": abs(t.get("amount") or 0) / 100},
              {"name": "Date", "type": "date", "value": t.get("purchase_date")},
              {"name": "Merchant", "type": "text", "value": merchant}]
    if clean_str(warranty_until):
        try:
            until = datetime.date.fromisoformat(clean_str(warranty_until)).isoformat()
        except ValueError:
            raise ValueError(f"warranty_until {clean_str(warranty_until)!r}: use YYYY-MM-DD") from None
        fields.append({"name": "Warranty until", "type": "date", "value": until})
    title = f"Receipt · {merchant}"
    entry_id = await entries.create_entry(user, project_id, kind="record", title=title, body=clean_str(note),
                                          fields=fields, tags=["receipt"])
    if entry_id is None:
        raise LookupError("Project not found")
    saved = None
    if image_url:
        data, mime, name = _image_bytes(user, image_url)
        saved = files.add_file(user, entry_id, name, mime, data)
    elif upload:
        saved = files.add_file(user, entry_id, upload["name"], upload["mime"], upload["data"])
    linked = links.link(user, "transaction", transaction_id, project_id=project_id, entry_id=entry_id,
                        role="receipt")
    undo_id = _record_created(user, entry_id, title)  # the link and the file go with the entry
    return {"entry_id": entry_id, "link": linked["link"], "file": saved, "undo_id": undo_id}
