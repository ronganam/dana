"""A call as a conversation: the transcript's turns with whose side each is on (the web page and the app draw
them as a chat), and the whole call as one text to paste into another assistant."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from core import clock, llm, user_profile
from core.users import User
from addons.phone.calls import speakers


def turns(user: Optional[User], call: Dict[str, Any]) -> List[Dict[str, str]]:
    """The transcript in order as ``{who, name, text}``: ``who`` is ``me`` / ``contact`` / ``other`` for a named
    voice, "" for words nobody is named for (a transcript from before the voices were told apart, a part that could
    not be transcribed). ``call``: a call as the API gives it (``contact``, ``transcript``)."""
    raw = str(call.get("transcript") or "").strip()
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    me, contact = speakers.shown_names(user, call)
    named = speakers.is_named(raw)
    out = []
    for line in lines:
        name, words = speakers.split_line(line)
        who = {me: "me", contact: "contact"}.get(name, "other" if name and named else "")
        out.append({"who": who, "name": name, "text": words} if who else {"who": "", "name": "", "text": line})
    return out


def can_name(call: Dict[str, Any]) -> bool:
    """Whether "Write the summary again" would tell this call's voices apart: they are not yet, and they can be."""
    return (bool(call.get("transcript")) and not speakers.is_named(call["transcript"])
            and bool(call.get("audio_available")) and bool(llm.speaker_model("call_transcript")))


def fact_texts(call: Dict[str, Any]) -> List[str]:
    """The key facts as text (the demo's calls keep them as plain strings)."""
    texts = [str((f.get("text") if isinstance(f, dict) else f) or "").strip() for f in call.get("key_facts") or []]
    return [t for t in texts if t]


def as_text(user: Optional[User], call: Dict[str, Any], said: List[Dict[str, str]]) -> str:
    """The call as Markdown for another assistant: what it is, who speaks, what Dana made of it, and every word."""
    me = user_profile.for_user(user).first_name or "Me"
    seconds = int(call.get("duration_seconds") or 0)
    when = str(call.get("call_timestamp") or "")[:16].replace("T", " ")
    direction = {"incoming": f"{call['contact']} called {me}", "outgoing": f"{me} called {call['contact']}",
                 "missed": "missed"}.get(call.get("direction") or "", "")
    others = list(dict.fromkeys(t["name"] for t in said if t["who"] == "other"))
    head = [f"# Phone call: {call.get('title') or 'Call with ' + call['contact']}", "",
            f"- Me: {me}", f"- With: {call['contact']}",
            *([f"- Also heard: {', '.join(others)}"] if others else []),
            *([f"- When: {when} ({clock.get_timezone().key})"] if when else []),
            *([f"- Length: {seconds // 60}:{seconds % 60:02d}"] if seconds else []),
            *([f"- Direction: {direction}"] if direction else [])]
    parts = ["\n".join(head)]
    if call.get("summary"):
        parts.append(f"## Summary\n\n{str(call['summary']).strip()}")
    facts = fact_texts(call)
    if facts:
        parts.append("## Key facts\n\n" + "\n".join(f"- {f}" for f in facts))
    if said:
        note = ("Transcribed by a machine: some words can be wrong"
                + (", and so can who said a short line." if any(t["who"] for t in said) else "; who said what is not marked."))
        parts.append(f"## Transcript\n\n{note}\n\n"
                     + "\n\n".join(f"**{t['name']}:** {t['text']}" if t["name"] else t["text"] for t in said))
    return "\n\n".join(parts) + "\n"
