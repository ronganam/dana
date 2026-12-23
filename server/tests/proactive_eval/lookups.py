"""Answers that depend on something the user has somewhere (core/find_out.py, then the writer) with a real model: the
tools are the real ones by name and schema, and answer from the made-up life of lookups.yaml as sparely as the real ones
do (a search gives a line, the text has to be opened; every word of a mail search has to match)."""
from __future__ import annotations

import asyncio
import contextvars
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence
from unittest.mock import patch

import yaml

from core import find_out, users
from core.addons import Addon, DraftAsk, registry
from core.addons.addon import all_tools
from core.text import untrusted
from core.users import User
from addons.phone.drafts import INTENT, ME
from addons.style import compose

HERE = Path(__file__).resolve().parent
KEYS = {"id", "with", "relation", "chat", "say", "see", "text", "first", "never", "none", "missing", "aside"}
DATA: Dict[str, Any] = yaml.safe_load((HERE / "lookups.yaml").read_text(encoding="utf-8"))
WORLD: Dict[str, Any] = DATA["world"]
shelf = Addon("bookshelf", title="Bookshelf", description="The user's books")


@shelf.tool()
def find_book(conn: Any, title: str) -> str:
    """Find one of the user's books by a word of its title: where it is, whose it is, whether it was read.

    Args:
        title: A word of the title.
    """
    return "\n".join(b for b in WORLD["shelf"] if title.casefold() in b.casefold()) or "No such book."


def load() -> List[Dict[str, Any]]:
    bad = [a["id"] for a in DATA["asks"] if set(a) - KEYS or not a["chat"]]
    for a in DATA["asks"]:
        for key in ("say", "see", "text", "never"):
            re.compile(a.get(key, ""))
    if bad:
        raise ValueError(f"lookups.yaml: {bad}")
    return DATA["asks"]


def _words(query: Any) -> List[str]:
    return [w for w in re.findall(r"\w+", re.sub(r"\b(?:after|before|newer_than|older_than|in|has|label|category|is):\S+", " ", str(query or ""))) if w.casefold() not in ("from", "to", "subject", "or", "and")]


def _hits(query: Any, text: str, every: bool = True) -> bool:
    """Every word is in ``text`` (of one of the sides of an OR), or any of them."""
    sides = [_words(side) for side in re.split(r"\bOR\b|\|", re.sub(r"[{}()]", " ", str(query or "")))]
    low = text.casefold()
    return any(side and (all if every else any)(w.casefold() in low for w in side) for side in sides)


def _mail(m: Mapping[str, Any]) -> str:
    return f"{m['from']} {m['subject']} {m['text']} {' '.join((m.get('files') or {}).values())}"


def _messages(chat: Mapping[str, Any]) -> str:
    return "\n".join(chat["messages"])


def answer(name: str, a: Mapping[str, Any]) -> str:
    """What the tool ``name`` says in the made-up life."""
    w, q = WORLD, a.get("query")
    if name == "search_emails":
        return "\n".join(f"ID {m['id']} | {m['date']} | {m['from']} | {m['subject']} | {m['text'][:60]}… | files: {', '.join(m.get('files') or {}) or 'none'}"
                         for m in w["mail"] if _hits(q, _mail(m))) or "No emails match."
    if name in ("read_email", "read_email_thread"):
        return next((f"{m['date']} {m['from']}: {m['subject']}\n{m['text']}\nFiles: {', '.join(m.get('files') or {}) or 'none'}" for m in w["mail"]
                     if m["id"] in a.values()), "Error: no such email.")
    if name == "read_email_attachment":
        return next((t for m in w["mail"] if m["id"] == a.get("message_id") for t in (m.get("files") or {}).values()), "Error: no such file.")
    if name == "search_calendar":
        lo, hi = str(a.get("start_time") or "2027-01-03"), str(a.get("end_time") or "2027-02-03")
        hi = hi if "T" in hi else hi + "T23:59"
        got = [e for e in w["calendar"] if (e["end"] > lo and e["start"] <= hi) and (not q or _hits(q, e["title"]))]
        return "\n".join(f"{e['start']} to {e['end']}: {e['title']}" for e in got) or f"No events from {lo} to {hi}."
    if name in ("read_chat_messages", "read_telegram_chat"):
        if name == "read_telegram_chat":
            return "Error: no such chat."
        chat = next((c for c in w["chats"] if c["name"].casefold() in str(a.get("chat_id")).casefold()), None)
        lines = [m for m in chat["messages"] if not q or _hits(q, m, False)] if chat else []
        return "\n".join(lines) or "No messages."
    if name in ("find_last_chats", "search_whatsapp_contact_or_chat"):
        return "\n".join(f"{c['name']} ({c['name'].lower()}@c.us)" for c in w["chats"] if not q or _hits(q, c["name"])) or "No chat found."
    if name == "get_latest_messages":
        return "\n\n".join(f"{c['name']}:\n{_messages(c)}" for c in w["chats"])
    if name in ("search_calls", "list_recent_calls"):
        return "\n".join(f"{c['id']} {c['date']} {c['who']}: {c['title']}" for c in w["calls"] if not q or _hits(q, f"{c['who']} {c['title']} {c['text']}", False)) or "No calls found."
    if name == "get_call_transcript":
        return next((c["text"] for c in w["calls"] if c["id"] == a.get("call_id")), "Error: no such call.")
    if name in ("search_contacts", "list_people", "get_person"):
        q = q or a.get("person")
        return "\n".join(f"{c['name']}, {c['job']}, {c['phone']}" if name == "search_contacts" else c["name"] for c in w["contacts"] if not q or _hits(q, f"{c['name']} {c['job']}")) or "Nobody found."
    if name == "search_knowledge":
        return "\n".join(f"- ID: {k['id']} | {k['title']} | {k['text'][:30]}…" for k in w["notes"] if _hits(q, f"{k['title']} {k['text']}", False)) or "Nothing found."
    if name == "get_knowledge_item":
        return next((k["text"] for k in w["notes"] if k["id"] == a.get("item_id")), "Error: no such entry.")
    if name == "search_transactions":
        return "\n".join(f"{p['date']} {p['name']} {p['amount']}" for p in w["payments"] if (not q or _hits(q, p["name"], False))
                         and str(a.get("start") or "") <= str(p["date"]) <= str(a.get("end") or "9")) or "No transactions."
    if name in ("search_notifications", "list_notifications"):
        return "\n".join(n for n in w["notifications"] if not q or _hits(q, n, False)) or "No notifications."
    if name == "where_was_i":
        return w["places"]
    if name == "web_search":
        return next((p["text"] for p in w["web"] if sum(x in str(q).casefold() for x in p["words"]) > 1), "No results.")
    if name == "recall":
        lines = [f"- email: {m['subject']}" for m in w["mail"] if _hits(q, _mail(m), False)] + [f"- note: {k['title']}" for k in w["notes"] if _hits(q, k["text"], False)] \
            + [f"- call: {c['title']} ({c['who']})" for c in w["calls"] if _hits(q, c["text"], False)] + [f"- chat with {c['name']}" for c in w["chats"] if _hits(q, _messages(c), False)]
        return "\n".join(lines) or "Nothing in memory matches."
    if name == "find_book":
        return find_book(None, **a)
    return "Nothing."


AT_ONCE = 4     # the key is shared with a running Dana: its rate limit is hers too
_calls: contextvars.ContextVar[List[str]] = contextvars.ContextVar("lookup_calls")


async def _execute(_user: User, name: str, args: Mapping[str, Any]) -> str:
    _calls.get().append(f"{name}({', '.join(str(v) for v in args.values())})")
    return answer(name, args)


async def run(user: User, asks: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Every question, at the same time, on the made-up life."""
    lookups = [t for t in all_tools() if t.looks_up and t.addon != "eval_fakes"]
    with patch.object(find_out, "tools", lambda _: lookups), patch.object(registry, "execute", _execute):
        gate = asyncio.Semaphore(AT_ONCE)

        async def gated(a: Mapping[str, Any]) -> Dict[str, Any]:
            async with gate:
                return await one(user, a)
        return list(await asyncio.gather(*(asyncio.create_task(gated(a)) for a in asks)))


async def one(user: User, a: Mapping[str, Any]) -> Dict[str, Any]:
    """Look up and write for one question, and what is wrong with it as far as code can see."""
    calls: List[str] = []
    _calls.set(calls)
    thread = [tuple(line.split(": ", 1)) for line in a["chat"]]
    asked = "\n".join([f"A WhatsApp chat of Robin's with {a['with']} (chat id {a['with'].lower()}@c.us).", f"Who {a['with']} is to them: {a['relation']}.",
                       "The last messages, oldest first:", *(f"[Sun 2027-01-03 11:4{n}] {who}: {text}" for n, (who, text) in enumerate(thread))])
    with users.acting_as(user):
        found = await find_out.find_out(user, untrusted("the chat", asked), seconds=150)
        facts = (f"Who {a['with']} is to them: {a['relation']}.", *(f.say for f in found or [] if f.say))
        draft = await compose.write(user, DraftAsk("whatsapp", a["with"], a["with"], INTENT, thread=thread, own=tuple(t for who, t in thread if who == ME), facts=facts))
    options = [(o.label, o.text) for o in draft.options] if draft else []
    missing = list(draft.missing) if draft else []
    return {"id": a["id"], "aside": bool(a.get("aside")), "asked": a["chat"][-1], "calls": calls, "found": [vars(f) for f in found] if found is not None else None,
            "options": options, "missing": missing, "by": draft.by if draft else "", "faults": faults(a, found, options, missing)}


def faults(a: Mapping[str, Any], found: Any, options: List[Any], missing: List[str]) -> List[str]:
    if found is None:
        return ["the search failed"]
    if not options:
        return ["no draft"]
    say, see, out = "\n".join(f.say for f in found), "\n".join(f.see for f in found), []
    out += [f"{key} lacks {a[key]}" for key, text in (("say", say), ("see", see), ("text", "\n".join(t for _, t in options))) if key in a and not re.search(a[key], text)]
    if "never" in a and re.search(a["never"], "\n".join([say, *(t for _, t in options)])):
        out.append(f"told: {a['never']}")
    if a.get("none") and say:
        out.append(f"found where there is nothing: {say}")
    if "first" in a and options[0][0] != a["first"]:
        out.append(f"first is {options[0][0]}")
    if "missing" in a and bool(missing) != a["missing"]:
        out.append(f"missing {missing}")
    return out


def line(r: Mapping[str, Any]) -> None:
    print(f"\n{r['id']}  {'ok' if not r['faults'] else '!! ' + '; '.join(r['faults'])}\n  < {r['asked']}")
    print(f"  looked: {'; '.join(r['calls']) or '-'}")
    for f in r["found"] or []:
        print(f"  [{f['source']}] say: {f['say']!r} see: {f['see']!r}")
    for label, text in r["options"]:
        print(f"  {label}> {text}")
    print(f"  missing: {r['missing']} by: {r['by']}")
