"""The project keeper (docs/knowledge.md, "The project keeper"): what a
project gathered from outside, and the changes its calls propose to its entries.

- :func:`overview` — a project's calls (the viewer's own calls the call
  analysis tagged with it: ``phone_calls.project_id``), the people in them,
  the amounts quoted (the calls' money facts), the options chosen and
  rejected with their prices, its tasks and the viewer's linked payments
  (:mod:`.links`), with budget / committed / paid / remaining.
- :func:`entry_updates_for_call` — no model: what a call tagged with a
  project proposes to its options (a new option for a caller none of them
  is, a phone number or a price an option lacks or quotes differently, a
  line of what was agreed), as suggestions of kind ``entry_update`` (the
  phone addon's ``call_suggestions``; offered to it with
  ``@addon.provide("call_suggestions")``).
- :func:`compile_from_calls` — the same over every call of a project at once
  (the ``update_project_from_calls`` tool), stored as quiet suggestions.
- :func:`apply_entry_update` — accepting one (``@addon.provide("suggestion_kind:entry_update")``):
  the entry is changed or created with an Undo.

Calls, people and payments are read for the viewer only: a project shared
with someone shows them their own calls and payments, never the owner's.
"""
from __future__ import annotations

import difflib
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from core import undoable, user_profile
from core.db import get_db_connection
from core.users import User
from core.addons import store
from addons.knowledge import entries, links, projects, sections
from addons.knowledge.entries import ENTRY_COLUMNS
from addons.knowledge.values import as_number, clean_str, loads_json
from addons.money import store as money_store
from addons.people import store as people_store
from addons.phone.calls import suggest as call_suggest

KIND = "entry_update"
# Confidence of a proposal from a fresh call (loud on Now) and from compiling old calls (quiet).
FRESH_CONFIDENCE = 0.8
COMPILED_CONFIDENCE = 0.3
MAX_CALLS = 200
UNKNOWN = {"", "unknown", "me", "private number", "the other side", "other side", "no caller id"}
CURRENCY_NUMBER = re.compile(
    r"(?:[₪$€£]\s*(\d[\d,]*(?:\.\d+)?)\s*(k|K|אלף)?)"
    r"|(?:(\d[\d,]*(?:\.\d+)?)\s*(k|K|אלף)?\s*(?:₪|ש\"?ח|שקל(?:ים)?|nis\b|ils\b|shekels?\b|dollars?\b|euros?\b|\$|€|£))",
    re.IGNORECASE)


def _norm(text: Any) -> str:
    """Lower case, punctuation as spaces, single spaces."""
    return " ".join(re.sub(r"[^\w\s]", " ", clean_str(text).casefold()).split())


def amount_in(text: str) -> Optional[float]:
    """The amount a money fact quotes: the first number written with a currency ("13,400 ₪",
    "$1.2k", "8 אלף ש\"ח"); None when no number carries one."""
    m = CURRENCY_NUMBER.search(text or "")
    if not m:
        return None
    number, thousands = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    value = as_number(number)
    if value is None:
        return None
    if thousands:
        value = value * 1000
    return int(value) if float(value).is_integer() else value


def _digits(phone: Any) -> str:
    return re.sub(r"\D", "", clean_str(phone))[-9:]


# --- Reading the calls --------------------------------------------------------------------

def _calls(conn: sqlite3.Connection, user: User, project_id: str) -> List[sqlite3.Row]:
    """``user``'s analysed calls tagged with ``project_id``, newest first."""
    return conn.execute(
        "SELECT id, call_timestamp, title, summary, caller, receiver, phone_number, person_id, analysis "
        "FROM phone_calls WHERE project_id = ? AND user_id = ? AND status = 'ready' "
        "ORDER BY call_timestamp DESC LIMIT ?", (project_id, user.id, MAX_CALLS)).fetchall()


def _contact(r: Any) -> str:
    caller = clean_str(r["caller"])
    return clean_str(r["receiver"]) if caller == "Me" else caller


def _call_payload(r: sqlite3.Row, person_name: Optional[str]) -> Dict[str, Any]:
    a = loads_json(r["analysis"], {})
    money = [clean_str(f.get("text")) for f in a.get("key_facts") or []
             if isinstance(f, dict) and f.get("kind") == "money" and clean_str(f.get("text"))]
    return {"id": r["id"], "at": r["call_timestamp"], "title": r["title"] or "",
            "summary": (r["summary"] or "")[:600], "contact": person_name or _contact(r),
            "person_id": r["person_id"] or None, "amounts": money}


# --- The overview ------------------------------------------------------------------------

def _options(user: User, project_id: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(options sections with their price / phone column names, their entries)."""
    secs = [s for s in sections.list_sections(user, project_id) if s["kind"] == "options"]
    out = []
    for s in secs:
        cols = [c for c in s["columns"] if isinstance(c, dict)]
        out.append({**s, "price_col": next((c["name"] for c in cols if c.get("role") == "price"), None),
                    "phone_col": next((c["name"] for c in cols if c.get("type") == "phone"), None)})
    ids = {s["id"] for s in out}
    opts = [e for e in entries.list_entries(user, project_id) if e.get("section_id") in ids]
    return out, opts


def _field(entry: Dict[str, Any], name: Optional[str]) -> Any:
    if not name:
        return None
    for f in entry.get("fields") or []:
        if isinstance(f, dict) and clean_str(f.get("name")).casefold() == name.casefold():
            return f.get("value")
    return None


def overview(user: User, project_id: str) -> Optional[Dict[str, Any]]:
    """What project ``project_id`` gathered, for ``user`` (None when they cannot see it):
    ``{calls, people, amounts, decisions, tasks, payments, budget, proposals}``."""
    project = projects.get_project(user, project_id)
    if project is None:
        return None
    secs, opts = _options(user, project_id)
    by_section = {s["id"]: s for s in secs}
    with get_db_connection() as conn:
        rows = _calls(conn, user, project_id)
        names: Dict[str, str] = {}
        if people_store.has_people(user):
            for pid in {r["person_id"] for r in rows if r["person_id"]}:
                pr = people_store.row(conn, user, pid)
                if pr:
                    names[pid] = pr["name"]
    calls = [_call_payload(r, names.get(r["person_id"] or "")) for r in rows]
    people: Dict[str, Dict[str, Any]] = {}
    for c in calls:
        key = c["person_id"] or f"contact:{c['contact']}"
        if not c["contact"] or c["contact"].casefold() in UNKNOWN:
            continue
        p = people.setdefault(key, {"person_id": c["person_id"], "name": c["contact"], "calls": 0, "last_call_at": c["at"]})
        p["calls"] += 1
    amounts = [{"call_id": c["id"], "at": c["at"], "contact": c["contact"], "text": t, "value": amount_in(t)}
               for c in calls for t in c["amounts"]]
    decisions = []
    committed = 0.0
    for e in opts:
        if e.get("decision") not in ("chosen", "rejected"):
            continue
        s = by_section[e["section_id"]]
        price = as_number(_field(e, s["price_col"]))
        decisions.append({"entry_id": e["id"], "title": e["title"], "decision": e["decision"],
                          "section_id": s["id"], "section_title": s["title"], "price": price})
        if e["decision"] == "chosen" and price:
            committed += price
    payments = []
    paid = 0.0
    for lk in links.project_links(user, project_id, "transaction"):
        t = money_store.get_transaction(user, lk["ref_id"]) if store.is_connected(user, links.MONEY) else None
        if not t:
            continue
        amount = -(t["amount"] or 0) / 100  # stored in minor units, spending negative
        paid += amount
        payments.append({"link_id": lk["id"], "transaction_id": t["id"], "role": lk["role"], "entry_id": lk["entry_id"],
                         "date": t["purchase_date"], "merchant": t["merchant"] or t["description"] or "",
                         "amount": round(amount, 2)})
    budget = project.get("budget")
    tasks = projects.project_tasks(user, project_id)
    return {
        "calls": calls, "people": sorted(people.values(), key=lambda p: -p["calls"]),
        "amounts": amounts, "decisions": decisions,
        "tasks": [{"id": t["id"], "title": t["title"], "status": t["status"], "due_date": t.get("due_date")}
                  for t in tasks],
        "payments": payments,
        "budget": {"budget": budget, "committed": round(committed, 2), "paid": round(paid, 2),
                   "remaining": round(budget - paid, 2) if budget else None,
                   "left_to_pay": round(max(committed - paid, 0), 2), "currency": project.get("currency")},
        "proposals": pending_proposals(user, project_id),
    }


def pending_proposals(user: User, project_id: str) -> List[Dict[str, Any]]:
    """``user``'s pending ``entry_update`` suggestions for project ``project_id``, newest first."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT id, call_id, payload, created_at FROM call_suggestions WHERE user_id = ? "
                            "AND kind = ? AND status = 'pending' ORDER BY created_at DESC", (user.id, KIND)).fetchall()
    out = []
    for r in rows:
        p = loads_json(r["payload"], {})
        if p.get("project_id") == project_id:
            out.append({"id": r["id"], "call_id": r["call_id"], "created_at": r["created_at"], **p})
    return out


# --- Proposals from a call ------------------------------------------------------------------

def _names(call: Dict[str, Any], analysis: Dict[str, Any], me: str) -> List[str]:
    """Who the call was with: the contact, then the participants who are not the user."""
    out = []
    for n in [call.get("contact"), *[p.get("name") for p in analysis.get("participants") or [] if isinstance(p, dict)]]:
        n = clean_str(n)
        if n and n.casefold() not in UNKNOWN and _norm(n) != _norm(me) and not re.fullmatch(r"[\d\s+\-().]+", n) \
                and n not in out:
            out.append(n)
    return out


def _matches(title: str, name: str) -> bool:
    a, b = _norm(title), _norm(name)
    if len(a) < 3 or len(b) < 3:
        return False
    return a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _target_section(secs: List[Dict[str, Any]], call: Dict[str, Any], analysis: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The options section a new option from this call goes to: the only one, else the one
    whose title the call's title, summary or participants' roles name."""
    if len(secs) == 1:
        return secs[0]
    hay = _norm(" ".join([call.get("title") or "", call.get("summary") or "",
                          *[clean_str(p.get("role")) for p in analysis.get("participants") or [] if isinstance(p, dict)]]))
    hits = [s for s in secs if any(len(w) >= 3 and w in hay.split() for w in _norm(s["title"]).split())]
    return hits[0] if len(hits) == 1 else None


def entry_updates_for_call(user: User, call: Dict[str, Any], analysis: Dict[str, Any], *,
                           confidence: float = FRESH_CONFIDENCE) -> List[Dict[str, Any]]:
    """What ``user``'s call (``{id, contact, phone_number, call_timestamp, title, summary}``)
    tagged with ``analysis['project_id']`` proposes to that project's options:
    ``[{kind: "entry_update", payload}]``; none when the project is not one they can change."""
    project_id = analysis.get("project_id")
    if not project_id or not projects.has_knowledge(user):
        return []
    try:
        projects.writable_project(user, project_id)
    except (LookupError, projects.ReadOnly):
        return []
    project = projects.get_project(user, project_id) or {}
    secs, opts = _options(user, project_id)
    if not secs:
        return []
    by_section = {s["id"]: s for s in secs}
    names = _names(call, analysis, user_profile.for_user(user).first_name)
    digits = _digits(call.get("phone_number"))
    money = [clean_str(f.get("text")) for f in analysis.get("key_facts") or []
             if isinstance(f, dict) and f.get("kind") == "money" and clean_str(f.get("text"))]
    quoted = next(((amount_in(t), t) for t in money if amount_in(t) is not None), (None, ""))
    day = str(call.get("call_timestamp") or "")[:10]
    who = names[0] if names else (call.get("contact") or "")
    origin = f"From the call with {who}" + (f" ({day})" if day else "")
    base = {"project_id": project_id, "project_title": project.get("title") or "", "call_id": call.get("id"),
            "confidence": confidence, "description": origin, "action_label": "Update the project"}
    out: List[Dict[str, Any]] = []

    entry = None
    for e in opts:
        s = by_section[e["section_id"]]
        if (digits and _digits(_field(e, s["phone_col"])) == digits) or any(_matches(e["title"], n) for n in names):
            entry = e
            break
    if entry is not None:
        s = by_section[entry["section_id"]]
        common = {**base, "entry_id": entry["id"], "entry_title": entry["title"], "section_id": s["id"],
                  "section_title": s["title"]}
        if s["phone_col"] and digits and not _field(entry, s["phone_col"]) and call.get("phone_number"):
            out.append({"kind": KIND, "payload": {**common, "change": "set_field", "field": s["phone_col"],
                                                  "type": "phone", "value": call["phone_number"], "old": None,
                                                  "title": f"{entry['title']}: add the phone number",
                                                  "evidence": call["phone_number"]}})
        price, fact = quoted
        if s["price_col"] and price is not None and as_number(_field(entry, s["price_col"])) != price:
            old = _field(entry, s["price_col"])
            out.append({"kind": KIND, "payload": {**common, "change": "set_field", "field": s["price_col"],
                                                  "type": "money", "value": price, "old": old,
                                                  "title": f"{entry['title']}: {s['price_col']} {price:,}"
                                                           + (f" (was {old})" if old not in (None, "") else ""),
                                                  "evidence": fact}})
        summary = clean_str(call.get("summary"))
        marker = f"{day} · {clean_str(call.get('title'))}" if day else clean_str(call.get("title"))
        if summary and marker and marker not in (entry.get("body") or ""):
            text = f"**{marker}**\n{summary}"
            out.append({"kind": KIND, "payload": {**common, "change": "append_note", "text": text,
                                                  "title": f"{entry['title']}: note what was agreed",
                                                  "evidence": summary[:300]}})
        return out

    target = _target_section(secs, call, analysis)
    if target is not None and who and not re.fullmatch(r"[\d\s+\-().]+", who):
        fields = []
        if target["phone_col"] and call.get("phone_number"):
            fields.append({"name": target["phone_col"], "type": "phone", "value": call["phone_number"]})
        if target["price_col"] and quoted[0] is not None:
            fields.append({"name": target["price_col"], "type": "money", "value": quoted[0]})
        out.append({"kind": KIND, "payload": {**base, "action_label": "Add the option",
                                              "change": "new_option", "section_id": target["id"],
                                              "section_title": target["title"], "entry_title": who,
                                              "fields": fields, "text": clean_str(call.get("summary")),
                                              "title": f"Add {who} to {target['title']}",
                                              "evidence": "; ".join(money)[:300]}})
    return out


def _key(payload: Dict[str, Any]) -> str:
    """What makes two proposals the same (one per call, change, entry / section and field)."""
    return "|".join(str(payload.get(k) or "") for k in ("call_id", "change", "entry_id", "section_id", "field",
                                                        "entry_title"))


def compile_from_calls(user: User, project_id: str) -> Dict[str, Any]:
    """Propose entry changes from every call of ``user``'s tagged with ``project_id`` at once,
    stored as quiet ``entry_update`` suggestions (a proposal made before — pending, accepted or
    dismissed — is not made again). Returns ``{calls, proposals, new}``.

    Raises:
        LookupError: they cannot see the project.
        projects.ReadOnly: it is shared with them read-only.
    """
    projects.writable_project(user, project_id)
    with get_db_connection() as conn:
        rows = _calls(conn, user, project_id)
        seen = {_key(loads_json(r["payload"], {})) for r in conn.execute(
            "SELECT payload FROM call_suggestions WHERE user_id = ? AND kind = ?", (user.id, KIND))}
    made: List[Tuple[str, Dict[str, Any]]] = []
    for r in reversed(rows):  # oldest first: a later call's price wins over an earlier one's
        call = {"id": r["id"], "contact": _contact(r), "phone_number": r["phone_number"],
                "call_timestamp": r["call_timestamp"], "title": r["title"], "summary": r["summary"]}
        analysis = {**loads_json(r["analysis"], {}), "project_id": project_id}
        for s in entry_updates_for_call(user, call, analysis, confidence=COMPILED_CONFIDENCE):
            k = _key(s["payload"])
            # A new option is proposed once per name, not once per call with that caller.
            name_key = f"new|{_norm(s['payload'].get('entry_title'))}" if s["payload"]["change"] == "new_option" else ""
            if k in seen or (name_key and name_key in seen):
                continue
            seen.add(k)
            if name_key:
                seen.add(name_key)
            made.append((r["id"], s))
    with get_db_connection() as conn:
        for call_id, s in made:
            call_suggest.add_suggestions(conn, user, call_id, [s])
        conn.commit()
    return {"calls": len(rows), "new": len(made), "proposals": pending_proposals(user, project_id)}


# --- Accepting a proposal -------------------------------------------------------------------

def _guard(user: User, entry_id: str):
    def _check() -> None:
        if undoable.row("entries", "id", entry_id, ("id",)) is not None and not entries.can_edit(user, entry_id):
            raise undoable.UndoConflict("You can no longer change this entry, so it was left as it is.")
    return _check


async def apply_entry_update(user: User, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Make the change an ``entry_update`` suggestion describes, for ``user``, with an Undo:
    ``{message, result_ref, undo_id}``.

    Raises:
        LookupError: the project, section or entry is not one they can see any more.
        projects.ReadOnly: the project is shared with them read-only.
        ValueError: a payload that says no known change.
    """
    change = payload.get("change")
    project_id = payload.get("project_id")
    projects.writable_project(user, project_id)
    if change == "new_option":
        section = sections.get_section(user, payload.get("section_id"))
        if section is None or section["project_id"] != project_id:
            raise LookupError("The section is gone")
        title = clean_str(payload.get("entry_title")) or "Option"
        entry_id = await entries.create_entry(user, project_id, kind="record", title=title,
                                              body=clean_str(payload.get("text")), fields=payload.get("fields") or [],
                                              section_id=section["id"])
        if entry_id is None:
            raise LookupError("Project not found")
        after = undoable.row("entries", "id", entry_id, ENTRY_COLUMNS)
        undo_id = undoable.delete_created_row(f"Added “{title}”", "entries", "id", entry_id, after or {},
                                              ENTRY_COLUMNS, "entry_update", guard=_guard(user, entry_id))
        return {"message": f"Added {title} to {section['title']}", "result_ref": f"entry:{entry_id}",
                "undo_id": undo_id}
    entry = entries.entry_row(user, payload.get("entry_id"))
    if entry is None or entry.get("project_id") != project_id:
        raise LookupError("The entry is gone")
    before = undoable.row("entries", "id", entry["id"], ENTRY_COLUMNS)
    if change == "set_field":
        name = clean_str(payload.get("field"))
        fields = [dict(f) for f in loads_json(entry.get("fields"), []) if isinstance(f, dict)]
        at = next((i for i, f in enumerate(fields) if clean_str(f.get("name")).casefold() == name.casefold()), None)
        new = {"name": name, "type": payload.get("type") or "text", "value": payload.get("value")}
        if at is None:
            fields.append(new)
        else:
            fields[at] = {**fields[at], "value": payload.get("value")}
        entries.update_entry(user, entry["id"], fields=fields)
        message = f"{entry['title']}: {name} set"
    elif change == "append_note":
        body = entry.get("body") or ""
        text = clean_str(payload.get("text"))
        entries.update_entry(user, entry["id"], body=f"{body.rstrip()}\n\n{text}" if body.strip() else text)
        message = f"Noted on {entry['title']}"
    else:
        raise ValueError(f"Unknown change {change!r}")
    after = undoable.row("entries", "id", entry["id"], ENTRY_COLUMNS)
    undo_id = undoable.restore_row(f"Changed “{entry['title']}”", "entries", "id", entry["id"], before or {},
                                   after or {}, ENTRY_COLUMNS, "entry_update", guard=_guard(user, entry["id"]))
    return {"message": message, "result_ref": f"entry:{entry['id']}", "undo_id": undo_id}


def proposal_lines(items: List[Dict[str, Any]]) -> List[str]:
    """Proposals in words for a tool result."""
    return [f"- [{p['id']}] {p.get('title') or p.get('change')}" + (f" — “{clean_str(p.get('evidence'))[:120]}”"
                                                                     if p.get("evidence") else "") for p in items]

