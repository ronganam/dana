"""A failed tool step in plain words, for the clients' step line ("Couldn't send:
WhatsApp isn't connected").

A tool fails by raising, or — the usual way — by returning text that starts
with "Error" (the model reads that text and explains it in its reply). Both the
live ``tool_end`` event (core/runs.py) and the stored thread's tool cards
(core/session.py ``format_session_history``) carry ``ok: false`` and
:func:`sentence`: one short sentence a person can read ("WhatsApp didn't
answer.", "Home Assistant refused Dana's sign-in.", "You said no."), never the
raw error (that stays in ``result`` / ``response`` and in the log). Nothing
here calls the network.
"""
from __future__ import annotations

import re
from typing import Optional

from core.addons.addon import find_tool, get_addon
from core.addons.store import NotConnected

# The text of a frame made by core.text.untrusted (a tool whose result other people wrote).
_FRAMED = re.compile(r"<<<UNTRUSTED_TEXT ([0-9a-f]{8})\n(.*)\nUNTRUSTED_TEXT \1>>>", re.S)
_PREFIX = re.compile(r"^\s*(error( executing tool)?|failed)\s*[:\-]?\s*", re.I)
DENIED = "User denied/cancelled"
FALLBACK = "Something went wrong."

# (pattern on the raw error, sentence; {service} is the tool's add-on), first match wins.
_RULES = (
    (re.compile(r"user denied|cancelled this action", re.I), "You said no."),
    (re.compile(r"not available to (you|the user)|unknown tool|isn.t a tool|no such tool|is not registered|ToolNotAvailable", re.I),
     "That isn't available to you."),
    (re.compile(r"\b(401|403)\b|unauthori[sz]ed|forbidden|invalid authentication|refused the (key|token)|sign-?in", re.I),
     "{service} refused Dana's sign-in."),
    (re.compile(r"SCAN_QR|session (is )?(not working|stopped|failed)|(?-i:\bSTOPPED\b|\bFAILED\b)"
                r"|^\W*(error\W*)?not connected", re.I), "{service} isn't connected."),
    (re.compile(r"connect(ion)?( error|ing to)|could not be reached|couldn't reach|unreachable|timed? ?out|timeout"
                r"|didn't answer|did not answer|name or service not known|\b50[0234]\b|ConnectError|ReadTimeout", re.I),
     "{service} didn't answer."),
)


def own_words(tool_name: str, content: object) -> bool:
    """:func:`sentence` of ``content`` (no exception) is the tool's own first sentence, not one of the plain
    sentences above: it can quote what the tool read (a name someone chose, a task's title)."""
    raw = unframed(content)
    if any(pattern.search(raw) for pattern, _ in _RULES):
        return False
    return _readable(_PREFIX.sub("", raw)) is not None


def unframed(content: object) -> str:
    """``content`` without core.text.untrusted's frame (the text inside it; an error that frames only what others wrote:
    its own words before it), stripped."""
    s = str(content or "")
    m = _FRAMED.search(s)
    if m and _PREFIX.match(s):
        return s[:m.start()].strip()
    return (m.group(2) if m else s).strip()


def looks_failed(content: object) -> bool:
    """A tool result that reports a failure (it starts with "Error" / "Failed")."""
    return bool(_PREFIX.match(unframed(content)) and unframed(content)[:1].isalpha())


def _service(tool_name: str) -> str:
    tool = find_tool(tool_name or "")
    if tool is not None:
        try:
            return get_addon(tool.addon).title or tool.addon
        except KeyError:
            return tool.addon
    return "The service"


def _readable(text: str) -> Optional[str]:
    """The first sentence of ``text`` when a person can read it as is (short, no code or payload)."""
    first = re.split(r"(?<=[.!?])\s|\n", text.strip(), maxsplit=1)[0].strip()
    if not first or len(first) > 140 or re.search(r"[{}<>\[\]`]|https?://|Traceback|\w+Error\b|\bHTTP\b|WAHA|API", first):
        return None
    first = first[0].upper() + first[1:]
    return first if first[-1] in ".!?" else first + "."


def sentence(tool_name: str, content: object, exc: Optional[BaseException] = None) -> str:
    """Why the step failed, in one short sentence (see the module docstring)."""
    raw = unframed(content)
    if isinstance(exc, NotConnected):
        try:
            return f"{get_addon(exc.addon).title or exc.addon} isn't connected."
        except KeyError:
            return f"{exc.addon} isn't connected."
    if exc is not None:
        raw = f"{type(exc).__name__}: {exc} {raw}"
    service = _service(tool_name)
    for pattern, words in _RULES:
        if pattern.search(raw):
            return words.format(service=service)
    return _readable(_PREFIX.sub("", unframed(content))) or FALLBACK
