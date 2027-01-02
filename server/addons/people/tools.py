"""Agent tools for people: who someone is, what's going on with them, what's open between us.
``get_person`` offers the person's facts as a dataset ``show`` can draw (core/answer_ui.py)."""
import datetime
import json
import sqlite3
from typing import Any, Dict, List, Literal, Optional, Tuple

from core import answer_ui, authorship
from core.addons import Approval, Connection, Connector
from core.addons.hooks import quoted
from core.addons import registry
from core.db import connection
from core.runs import current_run
from addons.people.addon import addon
from core.undoable import UndoConflict, safe_record
from core.users import User
from addons.people import cadence, detail, store
from addons.people.values import shown_phone
from addons.tasks import links as task_links, service as tasks_service

# What update_person can change, as returned by store.to_api.
# With which app wrote the text (core/authorship.py): an undo gives each column back to whoever wrote it.
_PERSON_FIELDS = ("name", "aliases", "phones", "relation", "notes", "birthday", "pinned", "app_text")


def _person_state(user: User, pid: str) -> Optional[dict]:
    """The fields update_person changes, as they are now (None when not ``user``'s person)."""
    with connection() as conn:
        r = store.row(conn, user, pid)
        p = store.to_api(r, conn) if r else None
    if not p:
        return None
    return {k: (sorted(p.get(k) or []) if k in ("aliases", "phones") else p.get(k)) for k in _PERSON_FIELDS}


def _record_person_restore(user: User, pid: str, before: dict, after: Optional[dict]) -> None:
    if not after or after == before:
        return

    def _undo():
        current = _person_state(user, pid)
        if current is None:
            raise UndoConflict("The person was deleted in the meantime.")
        if current != after:
            raise UndoConflict("Their details were changed again since, so they were left as they are.")
        store.update_person(user, pid, {k: before[k] for k in _PERSON_FIELDS})
        if before["name"] != after.get("name"):
            # A rename keeps the old name as an alias; put the aliases back exactly.
            store.update_person(user, pid, {"aliases": before["aliases"], "app_text": before["app_text"]})

    safe_record(f"Updated {after.get('name') or before.get('name')}", _undo, "update_person")


def _person_line(p: dict) -> str:
    s = p.get("stats") or {}
    # a connected app's words framed, naming the app (core/authorship.py)
    bits = [authorship.for_prompt(p, "name", "a person name")]
    if p.get("relation"):
        bits.append(authorship.for_prompt(p, "relation", "who this person is to the user"))
    if s.get("last_contact_ago"):
        bits.append(f"last contact {s['last_contact_ago']}")
    if s.get("drifting"):
        bits.append(f"usually every ~{s.get('typical_gap_days')} days")
    if p.get("open_tasks"):
        bits.append(f"{p['open_tasks']} open task(s)")
    return f"- [{p['id']}] " + " · ".join(bits)


# Names come from contacts and from senders' own display names (chosen by others).
@addon.tool(untrusted_result=True, connector=Connector("list_people", "List people",
            gives="the people you talk to: names, how they relate to you, phone numbers, birthdays"))
async def list_people(conn: Connection, query: Optional[str] = None,
                      sort: Literal["recent", "drifting", "pinned", "name"] = "recent", limit: int = 15) -> str:
    """List the people the user talks to (built from calls and messages), e.g. who they talked to lately or who they haven't talked to in a while.

    Args:
        query: Optional name, relation or phone number to filter by (in any language or script).
        sort: 'recent' (last contact first), 'drifting' (only people they talk to regularly but not lately), 'pinned' or 'name'.
        limit: Max people to return (default 15, at most 50).
    """
    items = cadence.list_people(conn.user, q=query or "", sort=sort if sort in ("recent", "drifting", "pinned", "name") else "recent")
    if not items:
        return "No people found."
    shown = max(1, min(limit, 50))
    more = f"\n({len(items) - shown} more: narrow with query or raise limit.)" if len(items) > shown else ""
    return "\n".join(_person_line(p) for p in items[:shown]) + more


def _birthday_text(value: str) -> str:
    """A stored birthday (``YYYY-MM-DD`` or ``MM-DD``) as "3 March" / "3 March 1990"."""
    try:
        d = datetime.date.fromisoformat(value if len(value) == 10 else f"2000-{value}")
    except ValueError:
        return value
    return f"{d.day} {d.strftime('%B')}" + (f" {d.year}" if len(value) == 10 else "")


def _offer_person(p: Dict[str, Any]) -> None:
    s = p["stats"]
    row = {"name": p["name"], "relation": (p["relation"] or "").capitalize(),
           "birthday": _birthday_text(p["birthday"]) if p["birthday"] else "",
           "phone": shown_phone(p["phones"][0]) if p["phones"] else "", "email": (p["emails"] or [""])[0],
           "last_contact": s["last_contact_ago"] or "", "calls": s["calls"], "messages": s["messages"]}
    answer_ui.offer(p["name"], [row], fields=[
        answer_ui.Field("name", "Name"), answer_ui.Field("relation", "Relation"),
        answer_ui.Field("birthday", "Birthday"), answer_ui.Field("phone", "Phone"), answer_ui.Field("email", "Email"),
        answer_ui.Field("last_contact", "Last contact"), answer_ui.Field("calls", "Calls", "number"),
        answer_ui.Field("messages", "Messages", "number")])


@addon.tool(untrusted_result=True, connector=Connector("get_person", "Get a person's details",
            gives="a person in full: your notes, a brief written from your calls and messages with them, their tasks"))
async def get_person(conn: Connection, person: str) -> str:
    """Everything Dana knows about one person: relation, notes, birthday, how often they talk, the AI brief (what's going on, open loops), recent calls with summaries, recent messages from them and open tasks involving them.

    Args:
        person: The person's name (in any language or script, partial is fine), phone number or id.
    """
    pid = store.resolve(conn.user, person)
    # A brief costs a model call: rewritten when the user or their app asked, not when Dana looks something up herself.
    p = detail.get_person(conn.user, pid, schedule_brief=bool(current_run() or registry.acting_for())) if pid else None
    if not p:
        return f"Error: no person matching '{person}'. Use list_people to search."
    _offer_person(p)
    s = p["stats"]
    b = p.get("brief") or {}
    out = [f"{authorship.for_prompt(p, 'name', 'a person name')} [{p['id']}]"
           + (f" — {authorship.for_prompt(p, 'relation', 'who this person is to the user')}" if p["relation"] else "")]
    if p["aliases"]:
        out.append("Also known as: " + authorship.for_prompt(p, "aliases", "other names of this person",
                                                             ", ".join(p["aliases"])))
    if p["phones"]:
        out.append("Phones: " + ", ".join(shown_phone(x) for x in p["phones"]))
    if p["emails"]:
        out.append("Emails: " + ", ".join(p["emails"]))
    if p["birthday"]:
        out.append(f"Birthday: {p['birthday']}")
    if p["notes"]:  # notes a connected app wrote are framed, naming the app (core/authorship.py)
        out.append(f"Notes: {authorship.for_prompt(p, 'notes', 'notes about this person')}")
    out.append(f"Last contact: {s['last_contact_ago'] or 'never'} ({s['calls']} calls, {s['messages']} messages on record)"
               + (f"; usually every ~{s['typical_gap_days']} days" if s.get("typical_gap_days") else ""))
    if b.get("points"):
        out.append("Lately: " + "; ".join(b["points"]))
    if b.get("open"):
        out.append("Open between them: " + "; ".join(b["open"]))
    calls = [e for e in p["timeline"] if e["type"] == "call"][:5]
    if calls:
        out.append("Recent calls:")
        out += [f"- {c['at'][:10]} [{c['id']}] {c['title']}: {c['summary'][:400]}" for c in calls]
    msgs = [e for e in p["timeline"] if e["type"] == "messages"][:5]
    if msgs:
        out.append("Recent messages from them:")
        out += [f"- {m['at'][:10]} {m['app']}{' in ' + m['chat'] if m['chat'] else ''} ({m['count']}): "
                + " / ".join(m["texts"]) for m in msgs]
    if p["tasks"]:
        out.append("Open tasks:")
        out += [f"- [{t['id']}] {authorship.for_prompt(t, 'title', 'a task title')}"
                + (f" (due {t['due_date']})" if t["due_date"] else "") for t in p["tasks"]]
    if p["suggestions"]:
        out.append("Suggestions waiting: " + "; ".join(f"[{x['id']}] {x['title']}" for x in p["suggestions"]))
    return "\n".join(out)


def _changes_who(user: User, args: Dict[str, Any]) -> bool:
    """A connected app's ``update_person`` that changes whom a later approval card names (a number, another
    name, a new display name) waits for the user's OK (``Connector(ask=)``)."""
    return any(args.get(k) not in (None, "") for k in ("add_phone", "add_alias", "rename_to"))


def _whom(user: User, person: str, new: bool = False) -> Tuple[Optional[str], List[sqlite3.Row]]:
    """(the one person ``person`` says, []), or (None, who it may mean: several with that name, or names much like it).
    ``new``: somebody else with that name, so nobody; an id or a number somebody has is still them."""
    if new:
        somebody = store.known(user, person)
        return (somebody["id"] if somebody else None), []
    found = store.matching(user, person)
    return (found[0]["id"], []) if len(found) == 1 else (None, found or store.near(user, person))


def _which(person: str, found: List[sqlite3.Row]) -> str:
    names = "; ".join(f"{authorship.for_prompt(r, 'name', 'a person name')} [{r['id']}]" for r in found[:8])
    return f"Error: nothing was changed: '{person}' may be {names}. Ask the user which one, and call again with the id."


def _pin_person(user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    """``update_person``'s arguments with the person pinned to their id (``Connector(pin=)``), so the card
    and the run name the same person; nobody near stays a name (the person is created).

    Raises:
        ValueError: the name may mean somebody the user has, and not surely one of them.
    """
    pid, found = _whom(user, str(args.get("person") or ""), bool(args.get("new")))
    if found:
        raise ValueError("That name may mean somebody already in People. Find them with list_people and pass the id, "
                         "or pass new=true for somebody else.")
    return {**args, "person": pid} if pid else args


_CARD_FIELDS = (("rename_to", "New name"), ("add_phone", "Add phone"), ("add_alias", "Add alias"),
                ("relation", "Relation"), ("birthday", "Birthday"), ("notes", "Notes"), ("append_note", "Add note"))


def _person_card(user: Optional[User], args: Dict[str, Any]) -> Approval:
    """The Approve card of ``update_person``: the person by the name the user saved, then each change."""
    raw = str(args.get("person") or "")
    with connection() as c:
        p = store.row(c, user, raw) if user is not None and raw else None
    name = quoted(p["name"] if p else raw, 80)
    title = f"Update {name}" if p else f"Add {name} to people"
    return Approval(title, "Update person", "👤", title + "?", facts=[(label, args.get(k)) for k, label in _CARD_FIELDS],
                    yes="Update", no="Don't change")


@addon.tool(is_write=True, describe=_person_card, connector=Connector(
    "update_person", "Update a person", stores={"person": "people.name", "relation": "people.relation", "notes": "people.notes", "append_note": "people.notes", "add_alias": "people.aliases", "rename_to": "people.name", "birthday": "", "add_phone": ""}, gives="changing a person's details and notes, and adding people", ask=_changes_who, pin=_pin_person, others_text=True))
async def update_person(conn: Connection, person: str, relation: Optional[str] = None, notes: Optional[str] = None,
                        append_note: Optional[str] = None, birthday: Optional[str] = None,
                        add_alias: Optional[str] = None, add_phone: Optional[str] = None,
                        pinned: Optional[bool] = None, rename_to: Optional[str] = None, new: bool = False) -> str:
    """Update what Dana knows about a person; only what you pass changes. Creates them when nobody has that name or one like it (unless rename_to is given).

    Args:
        person: The person's name, phone number or id.
        relation: Who they are to the user, e.g. 'mother', 'colleague at Wix', 'plumber'.
        notes: Replace the free-text notes ('' clears them).
        append_note: Add a line to the notes (keeps what's there).
        birthday: YYYY-MM-DD, or MM-DD when the year is unknown.
        add_alias: Another name they go by (e.g. their name in another script, a nickname).
        add_phone: Another phone number for them.
        pinned: Pin (true) or unpin (false) them in the People list and the home-screen widget.
        rename_to: A new display name (the old one stays as an alias).
        new: True only when they are somebody new although a person with that name or one like it is known; pass their name, not an id.
    """
    user = conn.user
    pid, found = _whom(user, person, new)
    if found:
        return _which(person, found) + ("" if rename_to else " If it is somebody else, pass new=true.")
    try:
        if not pid:
            if rename_to:
                return f"Error: no person matching '{person}' to rename. Use list_people to find them."
            p = store.create_person(user, person, phones=[add_phone] if add_phone else [],
                                     aliases=[add_alias] if add_alias else [], relation=relation or "",
                                     notes=(notes or append_note or ""), birthday=birthday or "", pinned=bool(pinned))
            created = _person_state(user, p["id"])

            def _undo_create(new_id=p["id"]):
                current = _person_state(user, new_id)
                if current is None:
                    return
                if current != created:
                    raise UndoConflict("They were edited since, so they were kept.")
                store.delete_person(user, new_id)

            safe_record(f"Added {p['name']} to people", _undo_create, "update_person")
            return f"Created {p['name']} [{p['id']}]."
        before = _person_state(user, pid)
        changes = {"relation": relation, "birthday": birthday, "pinned": pinned, "add_alias": add_alias,
                   "add_phone": add_phone, "name": rename_to, "notes": notes}
        if notes is None and append_note:
            changes["notes"] = "\n".join(x for x in ((before or {}).get("notes") or "", append_note) if x)
        changes = {k: v for k, v in changes.items() if v is not None}
        if not changes:
            return "Error: nothing to change: pass at least one field."
        p = store.update_person(user, pid, changes)
        if before:
            _record_person_restore(user, pid, before, _person_state(user, pid))
        if notes is None and append_note:  # report the line added, not the whole notes
            changes = {**{k: v for k, v in changes.items() if k != "notes"}, "append_note": append_note}
        return f"Updated {p['name']} [{p['id']}]: " + json.dumps(changes, ensure_ascii=False)
    except (LookupError, ValueError) as e:
        return f"Error: {e}"


@addon.tool(stores={"person": ""}, is_write=True, needs=("tasks",))
async def link_task_to_person(conn: Connection, task_id: str, person: str) -> str:
    """Attach a task to a person so it shows on their page and on the card when they call.

    Args:
        task_id: The task's ID (from list_tasks) or its title.
        person: The person's name, phone number or id.
    """
    user = conn.user
    pid, found = _whom(user, person)
    if found:
        return _which(person, found)
    if not pid:
        return f"Error: no person matching '{person}'. Use list_people to search."
    task, candidates = tasks_service.find_task(user, task_id)
    if task is None:
        if candidates:
            return "Error: several open tasks match: " + "; ".join(
                f"{c['title']} (ID: {c['id']})" for c in candidates[:8]) + ". Call again with the ID."
        return f"Error: no task matches '{task_id}'. Use list_tasks to find it."
    task_id = task["id"]
    try:
        tasks_service.writable_task(user, task_id)
    except LookupError:
        return f"Error: no task matches '{task_id}'. Use list_tasks to find it."
    except tasks_service.ReadOnly as e:
        return f"Error: {e}"
    already = task_links.is_linked(task_id, "person", pid)
    task_links.link_task(task_id, "person", pid, "related")
    name = store.name_of(user, pid) or person
    if already:
        return f"'{task['title']}' was already linked to {name}."

    def _undo() -> None:
        tasks_service.check_still_writable(user, task_id)  # the task's list may have been unshared since
        task_links.unlink_task(task_id, "person", pid)
    safe_record("Linked the task to the person", _undo, "link_task_to_person")
    return f"Linked '{task['title']}' to {name}."
