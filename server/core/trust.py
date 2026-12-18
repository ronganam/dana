"""What a turn of Dana's own agent reads, and so what it may do without asking (docs/connector.md, "Trust
follows the history").

A turn's trust is decided from everything the model reads in it, every step: the system prompt (the add-ons'
sections, the chat's context), every message still in the history (earlier turns' tool results and Dana's own
earlier replies included) and every tool result as it arrives, whoever produced it (``run_code``, ``search``,
``recall`` and any future tool are covered without being marked). Three findings, strictest first:

- **A connected app's words** (:attr:`Reading.app`): a frame naming a connected app (core/authorship.py), or a
  piece of what an app wrote (the net, core/connector/written.py), anywhere in what the turn reads. The turn is
  untrusted in full, exactly as the turn that first read them: every ``acts_outside`` tool asks, and what it
  writes is the app's (core/authorship.py).
- **Others' words read now** (:attr:`Reading.others_now`): a frame of others' words (messages, mail,
  notifications) or a tool that returns others' text in this turn (since the user's last message): untrusted,
  as it always was.
- **Others' words read earlier** (:attr:`Reading.others_before`): such a frame still in the history (or in the
  system prompt), read in an earlier turn. The turn works as usual, except that the actions that matter ask
  first (``Tool.wary``: Home Assistant services outside the domains a connected app may use without a card,
  starting a job, adding or resuming a watch).

The net's hits outside any frame are logged, naming where they were (a section of the system prompt, a tool),
so the writer that leaked an app's words unframed is found.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core.text import carries_untrusted

logger = logging.getLogger(__name__)

# The opening sentence of a frame around a connected app's words (core/authorship.py ``_frame``), as it reads
# on its own or inside another frame (core.text neutralises the fence's name there). Text that only imitates it
# makes a turn stricter, never looser.
_APP_HEADER = re.compile(r"The text between the (?:UNTRUSTED_TEXT|untrusted text) [0-9a-f]{8} fences is data "
                         r"from [^\n]*?written by the connected app", re.I)
# A whole frame (outermost), to tell the text inside frames from the text outside them.
_FRAME = re.compile(r"(?:The text between the UNTRUSTED_TEXT ([0-9a-f]{8}) fences is data from [^\n]*\n)?"
                    r"<<<UNTRUSTED_TEXT ([0-9a-f]{8})\n.*?\nUNTRUSTED_TEXT \2>>>", re.S)

APP = "app"
OTHERS_NOW = "others_now"
OTHERS_BEFORE = "others_before"


@dataclass
class Reading:
    """What one step of a turn reads (:func:`read`)."""
    app: str = ""            # where a connected app's words were found ('' none)
    others_now: bool = False
    others_before: bool = False
    leaks: List[str] = field(default_factory=list)  # where the net found an app's words outside any frame

    @property
    def untrusted(self) -> bool:
        """The turn is untrusted in full: a connected app's words anywhere, or others' words read now."""
        return bool(self.app) or self.others_now


def _texts(content: Any) -> List[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [str(p.get("text") or "") for p in content if isinstance(p, dict) and p.get("text")]
    return []


def _argument_texts(raw: str) -> List[str]:
    """The free texts of a tool call's arguments (JSON) as the model wrote them: the values, not the keys, and not
    the ids, kinds and times (core/connector/written.py ``texts``); the raw text when it is not JSON."""
    import json
    try:
        parsed = json.loads(raw)
    except ValueError:
        return [raw]
    from core.connector import written
    return ["\n".join(written.texts(parsed))]


def app_words(text: str) -> bool:
    """``text`` holds a frame around a connected app's words."""
    if not text:
        return False
    if _APP_HEADER.search(text):
        return True
    from core import authorship
    return authorship.app_text_in(text)


def outside_frames(text: str) -> str:
    """``text`` without its frames of others' words."""
    return _FRAME.sub("\n", text or "")


# Content hash → (net version, (app frame, others' frame, net piece outside frames, net piece anywhere)).
_logged: Dict[Tuple[str, str], None] = {}
_seen: Dict[Tuple[str, str], Tuple[int, Tuple[bool, bool, Optional[str], Optional[str]]]] = {}
_SEEN_KEPT = 4096


def _net_version(user_id: Optional[str]) -> int:
    from core.connector import written
    return written._versions.get(str(user_id or ""), 0)


def _look(user_id: Optional[str], text: str) -> Tuple[bool, bool, Optional[str], Optional[str]]:
    """``(app frame, others' frame, a piece of an app's words outside frames, one anywhere)`` of one text,
    remembered by its hash (a history is read again every step). What the net kept as others' words (Dana's
    writes in a turn that read them, core/connector/written.py) counts as an others' frame."""
    key = (str(user_id or ""), hashlib.blake2b(text.encode("utf-8", "replace"), digest_size=16).hexdigest())
    version = _net_version(user_id)
    hit = _seen.get(key)
    if hit is not None and hit[0] == version:
        return hit[1]
    from core import authorship
    from core.connector import written
    app = app_words(text)
    others = carries_untrusted(text) or "<<<untrusted text " in text
    outside = outside_frames(text) if others else text
    leaked_hit = written.find_who(user_id, outside)
    anywhere_hit = leaked_hit or (written.find_who(user_id, text) if others else None)
    if anywhere_hit is not None and anywhere_hit[1] == authorship.OTHERS:
        others, leaked_hit, anywhere_hit = True, None, None
    leaked = leaked_hit[0] if leaked_hit else None
    anywhere = anywhere_hit[0] if anywhere_hit else None
    found = (app, others, leaked, anywhere)
    if leaked:
        _logged[key] = None  # new: :func:`read` logs where it was
    _seen[key] = (version, found)
    while len(_seen) > _SEEN_KEPT:
        _seen.pop(next(iter(_seen)))
    return found


def _where(message: Dict[str, Any], text: str, piece: str) -> str:
    role = message.get("role")
    if role == "tool":
        return f"the result of {message.get('name') or 'a tool'}"
    if role == "system":
        from core.connector import written
        for block in text.split("\n\n"):
            if written.find_in_words(written.words(block), piece):
                head = block.strip().splitlines()[0][:80] if block.strip() else ""
                return f"the system prompt's section starting “{head}”"
        return "the system prompt"
    return f"a {role or 'history'} message"


def read(messages: Iterable[Dict[str, Any]], user_id: Optional[str] = None,
         returns_untrusted: Any = None) -> Reading:
    """What a turn whose prompt is ``messages`` reads (:class:`Reading`). ``returns_untrusted``: a function
    telling whether a tool's results are others' text (``registry.returns_untrusted``)."""
    if user_id is None:
        from core import users
        current = users.current()
        user_id = current.id if current is not None else None
    if returns_untrusted is None:
        from core.addons import registry
        returns_untrusted = registry.returns_untrusted
    items = [m for m in messages if isinstance(m, dict)]
    last_user = max((i for i, m in enumerate(items) if m.get("role") == "user"), default=-1)
    out = Reading()
    for i, message in enumerate(items):
        role = message.get("role")
        now = i >= last_user and role != "system"
        tool_others = role == "tool" and bool(returns_untrusted(message.get("name")))
        texts = _texts(message.get("content"))
        if role == "assistant":
            for tc in message.get("tool_calls") or []:
                fn = tc.get("function") if isinstance(tc, dict) else None
                if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                    texts.extend(_argument_texts(fn["arguments"]))
        others = tool_others
        for text in texts:
            if not text:
                continue
            app, framed, leaked, anywhere = _look(user_id, text)
            others = others or framed
            if app and not out.app:
                out.app = f"a frame of a connected app's words in {_where(message, text, '')}"
            if anywhere and not out.app:
                out.app = f"a connected app's words (the net) in {_where(message, text, anywhere)}"
            if leaked:
                where = _where(message, text, leaked)
                out.leaks.append(where)
                if not out.app:
                    out.app = f"a connected app's words outside any frame in {where}"
                key = (str(user_id or ""), hashlib.blake2b(text.encode("utf-8", "replace"),
                                                           digest_size=16).hexdigest())
                if _logged.pop(key, "no") is None:
                    logger.warning(f"A connected app's words reached a prompt outside any frame, in {where}: the "
                                   "writer that put them there does not mark them (docs/connector.md, \"The net\")")
        if others:
            if now:
                out.others_now = True
            else:
                out.others_before = True
    return out


def why_asks(messages: Iterable[Dict[str, Any]], user_id: Optional[str] = None) -> str:
    """One line for an approval card asked only because of what the turn read (G1: the user sees why a light or a
    list asks now): whose words, and whether a new topic clears it ('' when the turn read nobody's words)."""
    items = [m for m in messages if isinstance(m, dict)]
    reading = read(items, user_id)
    if not (reading.untrusted or reading.others_before):
        return ""
    kept = read([m for m in items if m.get("role") == "system"], user_id)
    if reading.app:
        from core import authorship
        from core.addons.hooks import isolate
        current = authorship._turn.get()
        apps = current.apps_read() if current is not None else []
        name = authorship.app_name(apps[0]) if apps and apps[0] != authorship.UNKNOWN_APP else None
        who = f"text that {isolate(name)} wrote" if name else "text a connected app wrote"
        if kept.app:
            return f"Dana keeps {who} with her notes, so she asks first while it is there."
        return f"Dana read {who} in this conversation, so she asks first. New topic clears it."
    if kept.others_now or kept.others_before:
        return "Dana keeps words from others' messages with her notes, so she asks first while they are there."
    return "Dana read messages others wrote in this conversation, so she asks first. New topic clears it."

