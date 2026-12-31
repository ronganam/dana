"""Which messages a chat's notification brought (docs/notifications.md, "What is new in a chat").

A chat app keeps one notification per chat and posts it again with every message, the unread ones included. So a stored
row is the shade as it was, and its ``text`` repeats what earlier rows had. What the row *brought* is kept beside it in
``notifications.messages``: a JSON list ``[{ts, sender, text}]`` (``ts``: when it was written, epoch ms; 0 from an app
that does not send it). Everything that counts, quotes or reacts to messages reads that, never ``text``. NULL: not a chat.

The phone sends each message with its time, which is what tells a second "ok" from the first one. An older app sends the
text alone: then the lines the chat's last row had are left out.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

from core.text import redact_otp as redact
from addons.phone.notifications.values import s

MAX_MESSAGES = 25  # Android keeps no more in one notification


def clean(raw: Any) -> List[Dict[str, Any]]:
    """The phone's ``messages`` (oldest first), the user's own (``mine``: a reply from the shade) left out."""
    out = []
    for m in raw[-MAX_MESSAGES:] if isinstance(raw, list) else []:
        if not isinstance(m, dict) or m.get("mine") or not s(m.get("text")):
            continue
        ts = m.get("at")
        out.append({"ts": int(ts) if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0 else 0,
                    "sender": s(m.get("sender"), 200), "text": redact(s(m.get("text")))})
    return out


def loads(value: Any) -> Optional[List[Dict[str, Any]]]:
    """A row's ``messages`` (None: not a chat, or a row that does not say)."""
    try:
        found = json.loads(value) if value else None
    except (TypeError, ValueError):
        return None
    return found if isinstance(found, list) else None


def added(before: str, now: str) -> str:
    """What the text ``now`` has after the lines it shares with ``before`` (its end, as far as it is still shown)."""
    old, new = [[x.strip() for x in t.split("\n") if x.strip()] for t in (before or "", now or "")]
    shared = next((k for k in range(min(len(old), len(new)), 0, -1) if old[-k:] == new[:k]), 0)
    return "\n".join(new[shared:])


def brought(n: Mapping[str, Any], told: Sequence[Mapping[str, Any]], earlier: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The messages the chat notification ``n`` brings that no ``earlier`` row of its shade entry (newest first) had;
    ``told``: those the phone sent with it (:func:`clean`)."""
    last = max((int(m.get("ts") or 0) for r in earlier for m in loads(r["messages"]) or []), default=0)
    if last and any(m["ts"] for m in told):
        return [m for m in told if m["ts"] > last]
    if not earlier and told:
        return list(told)
    text = added(earlier[0]["text"], n["text"]) if earlier else n["text"]
    if told and text:  # the first time the phone says when: its last ones are the new lines
        lines = set(text.split("\n"))
        found = [m for m in told if lines & {x.strip() for x in m["text"].split("\n")} or m["text"] in text]
        if found:
            return found
    return [{"ts": 0, "sender": n["sender"], "text": text}] if text else []


def new_text(n: Mapping[str, Any]) -> str:
    """What the row ``n`` says that no earlier one did: its new messages (a group's with who wrote each), else its text."""
    found = loads(n.get("messages"))
    if found is None:
        return n.get("text") or ""
    named = bool(n.get("is_group")) and any(m.get("ts") for m in found)
    return "\n".join(f"{m['sender']}: {m['text']}" if named and m.get("sender") else m["text"] for m in found)
