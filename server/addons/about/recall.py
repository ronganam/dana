"""About you: one search over everything Dana remembers for a user (the
``recall`` tool and ``GET /api/about/recall``; docs/about.md, "Recall").

In one call, for ``user`` only: their About facts (and, for the owner of the
old memories, the old notes not turned into facts), their past conversations
(archived summaries first, then archived messages, then messages still in the
shared thread), and what each add-on they have finds through the global
search (core/search.py: calls, notifications, people, notes, tasks…). Every
snippet is dated and says where it is from. An empty query lists the About
facts (optionally one section) and nothing else.

Add-on results may hold other people's words: :func:`as_text` frames them
with ``core.text.untrusted``, which makes ``acts_outside`` tools ask first for
the rest of that turn; facts and conversations are the user's own and Dana's.
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from core import clock, search as global_search, thread, thread_archive, user_profile
from core.text import escape_markdown, untrusted
from core.users import User
from addons.about import facts, legacy
from addons.about.values import SECTIONS

MAX_FACTS = 12
MAX_CONVERSATIONS = 5
MAX_MESSAGES = 8
MAX_LIVE = 6
MAX_ITEMS = 5            # per add-on (core/search.py's limit)


def _at(ts: float) -> str:
    """Epoch seconds → the user's local time, ISO 8601."""
    return clock.from_timestamp(ts).isoformat(timespec="minutes")


def _when(ts: float) -> str:
    """Epoch seconds → "Tue 3 Nov 2026 09:12" in the server's zone."""
    d = clock.from_timestamp(ts)
    return f"{d:%a} {d.day} {d:%b %Y %H:%M}"


def _fact(f: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": f["id"], "text": f["text"], "section": f["section"], "source": f["source"],
            "learned_at": f["learned_at"]}


def _message(m: Dict[str, Any], where: str) -> Dict[str, Any]:
    out = {"where": where, "seq": m["seq"], "at": _at(m["ts"]), "ts": m["ts"], "role": m["role"],
           "device": m["device"], "snippet": m["snippet"]}
    if where == "archive":
        out["conversation_id"] = m["conversation_id"]
    return out


async def search(user: User, query: str, section: Optional[str] = None) -> Dict[str, Any]:
    """What ``user``'s memory holds about ``query`` (shape: docs/about.md, "Recall")."""
    q = " ".join(str(query or "").split())[:200]
    out: Dict[str, Any] = {"query": q, "facts": [], "older_notes": [], "conversations": [], "messages": [],
                           "items": []}
    if not q:
        listed = facts.list_facts(user)
        out["facts"] = [_fact(f) for f in listed if not section or f["section"] == section]
        return out
    out["facts"] = [_fact(f) for f in facts.search(user, q, MAX_FACTS)]
    out["older_notes"] = [{"key": r["key"], "value": r["value"]} for r in legacy.unmigrated_rows(user, q)]
    convs = await asyncio.to_thread(thread_archive.search_summaries, user.id, q, MAX_CONVERSATIONS)
    out["conversations"] = [{"id": c["id"], "started_at": _at(c["started_at"]), "ended_at": _at(c["ended_at"]),
                             "ts": c["started_at"], "summary": c["summary"]} for c in convs]
    shown = {c["id"] for c in convs}
    archived = await asyncio.to_thread(thread_archive.search_messages, user.id, q, MAX_MESSAGES * 2)
    live = await asyncio.to_thread(thread_archive.search_live, user.id, thread.THREAD_ID, q, MAX_LIVE)
    picked = [m for m in archived if m["conversation_id"] not in shown][:MAX_MESSAGES] or archived[:MAX_MESSAGES // 2]
    out["messages"] = [_message(m, "thread") for m in live] + [_message(m, "archive") for m in picked]
    # Whose words each conversation read: Dana's summaries and replies there may repeat them (as_text frames them).
    whose = await asyncio.to_thread(thread_archive.carried, user.id,
                                    [c["id"] for c in convs] + [m["conversation_id"] for m in picked],
                                    thread.THREAD_ID if live else "")
    for c in out["conversations"]:
        c["read"] = whose.get(c["id"], "")
    for m in out["messages"]:
        m["read"] = whose.get(m["conversation_id"] if m["where"] == "archive" else "live", "")
    hits = await asyncio.to_thread(global_search.search, user, q, MAX_ITEMS)
    out["items"] = [{"kind": h.get("kind", ""), "id": h.get("id", ""), "title": h.get("title", ""),
                     "subtitle": h.get("subtitle", "")} for h in hits]
    return out


def _framed_lines(head: str, lines: List[Any]) -> List[str]:
    """``lines`` (``(whose, line)``: ``app`` or ``others``) of past conversations that read others' words, framed
    as such: Dana's summaries and replies there may repeat them (docs/connector.md, "Whose words")."""
    out = []
    for whose in ("app", "others"):
        picked = [line for w, line in lines if w == whose]
        if not picked:
            continue
        source = ("past conversations that read words written by the connected app named there, not by the user"
                  if whose == "app" else "past conversations that read words other people wrote")
        out.append(f"{head}:\n" + untrusted(source, escape_markdown("\n".join(picked))))
    return out


def as_text(user: User, found: Dict[str, Any]) -> str:
    """The ``recall`` tool's answer: one block per kind, dated and sourced;
    add-on results framed as other people's words. Telegram-safe Markdown."""
    owner = user_profile.for_user(user).name
    q = found["query"]
    blocks: List[str] = []
    if found["facts"]:
        if q:
            head = f"About {owner} (already in your instructions):"
            lines = [f"- {f['text']} ({f['section']}, from {f['source']}; id {f['id']})" for f in found["facts"]]
        else:
            head, lines = f"About {owner}:", []
            for key, label in SECTIONS:
                group = [f for f in found["facts"] if f["section"] == key]
                if group:
                    lines.append(f"{label}:")
                    lines += [f"- {f['text']} (from {f['source']}; id {f['id']})" for f in group]
        blocks.append(escape_markdown("\n".join([head, *lines])))
    if found["older_notes"]:
        blocks.append(escape_markdown("\n".join(["Older saved notes:",
                                                 *[f"- {r['key']}: {r['value']}" for r in found["older_notes"]]])))
    if found["conversations"]:
        plain = [c for c in found["conversations"] if not c.get("read")]
        if plain:
            blocks.append(escape_markdown("\n".join(
                ["Past conversations (summaries):",
                 *[f"- {_when(c['ts'])} [conversation {c['id']}]: {c['summary']}" for c in plain]])))
        blocks += _framed_lines("Past conversations (summaries) that read words others wrote",
                                [(c.get("read"), f"- {_when(c['ts'])} [conversation {c['id']}]: {c['summary']}")
                                 for c in found["conversations"] if c.get("read")])
    if found["messages"]:
        lines, framed = ["Messages from your conversations with " + owner + ":"], []
        for m in found["messages"]:
            who = owner if m["role"] == "user" else "Dana"
            where = f" [conversation {m['conversation_id']}]" if m["where"] == "archive" else ""
            line = f"- {_when(m['ts'])}, {who}: “{m['snippet']}”{where}"
            if m.get("read"):
                framed.append((m["read"], line))
            else:
                lines.append(line)
        if len(lines) > 1:
            blocks.append(escape_markdown("\n".join(lines)))
        blocks += _framed_lines("Messages from conversations with " + owner + " that read words others wrote", framed)
    if found["items"]:
        lines = [f"- {i['kind']}: {i['title']}" + (f" — {i['subtitle']}" if i["subtitle"] else "")
                 for i in found["items"]]
        blocks.append("From " + owner + "'s add-ons (calls, messages, notes, tasks…):\n"
                      + untrusted("the add-ons' search results", escape_markdown("\n".join(lines))))
    if not blocks:
        if not q:
            return f"Nothing is saved about {escape_markdown(owner)} yet."
        return f"Nothing in {escape_markdown(owner)}'s memory matches '{escape_markdown(q)}'."
    return "\n\n".join(blocks)

