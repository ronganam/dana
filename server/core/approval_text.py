"""What Dana is about to do, in words, for a tool call waiting for the user's OK.

One description per pending call, rendered by two clients:

- the Telegram bot's Approve / Deny message (``core/telegram_bot.py``, Markdown);
- the ``approval`` card of ``GET /api/now`` (``core/now.py``, plain text).

:func:`describe` returns plain strings (no Markdown, nothing escaped)::

    {"title": "Send a WhatsApp message to ⁨דן⁩",   # the action, naming its target
     "heading": "WhatsApp message", "emoji": "💬",     # Telegram's header
     "body_label": "Message", "body": "בדרך, עשר דקות",  # the exact words it sends, if any
     "facts": [("When", "tomorrow 19:00"), …],        # other details, "label: value"
     "question": "Send a WhatsApp message to ⁨דן⁩?",  # the title as a question
     "yes": "Send", "no": "Don't send"}               # the buttons' words

Names and titles inside ``title`` / ``question`` are wrapped in FSI…PDI
(U+2068 / U+2069, ``core.addons.isolate`` / ``quoted``) so Hebrew content keeps
its direction inside the English sentence; clients show them as they are.

A call a connected app asked for (a held call, core/connector/held.py) carries who
asks (:func:`asked_by`): ``title`` "⁨Claude⁩ asks to send a WhatsApp message to ⁨דן⁩",
``question`` "Let ⁨Claude⁩ send a WhatsApp message to ⁨דן⁩?", ``action`` the title as
it was, ``asker`` the app's name. :func:`outcome` says how
such a call ended, in the same words.

The body and each fact are whole up to ``CARD_MAX`` (8,000) characters; a longer one is cut
one character past it, which :func:`too_long` tells.

Secrets are never shown: an argument or a fact whose name looks like one
(``core.text.secret_key``: a token, a password, a key) shows as "…".

Each tool declared with ``@addon.tool(describe=fn)`` provides its own wording
(``fn(user, args)`` → :class:`core.addons.Approval`, the same shape; called with
the user the call belongs to — ``user=`` or the current one — so a delete names
the item that user sees, falling back to the default card when ``fn`` raises). Tools
without a description of their own get a generic one: the tool name as the
action and every argument as "Label: value". Nothing here calls the network.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core import users
from core.addons.addon import find_tool
from core.addons.hooks import CARD_MAX, clean, collect_cuts, isolate, one_line
from core.text import HIDDEN, escape_markdown, secret_key

logger = logging.getLogger(__name__)

Fact = Tuple[str, str]
# The fact of a card whose target is still a name: the tool picks the chat when it sends.
BY_NAME = "picked by this name when it is sent"


def _label(key: str) -> str:
    key = re.sub(r"_id$", "", key)
    return key.replace("_", " ").strip().capitalize() or key


def _generic(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    action = clean(tool_name, 80).replace("_", " ").strip() or "an action"
    facts = [(one_line(_label(k)), HIDDEN if secret_key(k) else clean(one_line(v), CARD_MAX + 1))
             for k, v in args.items() if v not in (None, "", [], {})]
    return {"title": action[:1].upper() + action[1:], "heading": "Action", "emoji": "⚠️",
            "body_label": "", "body": "", "facts": facts, "question": "Go ahead?", "yes": "Approve", "no": "Deny"}


def describe(tool_name: str, tool_args: Optional[Dict[str, Any]],
             user: Optional[users.User] = None) -> Dict[str, Any]:
    """The pending call in words (see the module docstring for the shape), for
    ``user`` (default: the user the running work is for)."""
    a = tool_args if isinstance(tool_args, dict) else {}
    t = tool_name or ""
    tool = find_tool(t)
    if tool is not None and tool.describe is not None:
        try:
            with collect_cuts() as cut:
                card = tool.describe(user or users.current(), a).to_json()
            return _no_secrets(_whole(card, cut))
        except Exception:
            logger.warning(f"describe= of {t} failed; showing the default card", exc_info=True)
    return _generic(t, a)


def unsaid(tool_name: str, args: Dict[str, Any], user: users.User) -> List[str]:
    """The arguments of the call its card says nothing about: without them it would read the same."""
    tool = find_tool(tool_name)
    if tool is None or tool.describe is None:
        return []  # the default card says every one

    def said(a: Dict[str, Any]) -> Any:
        try:
            return tool.describe(user, a).to_json()
        except Exception:  # it can't do without the argument
            return None
    card = said(dict(args))
    return [k for k in args if card is not None and said({n: v for n, v in args.items() if n != k}) == card]


def with_all(card: Dict[str, Any], args: Dict[str, Any], keys: Sequence[str]) -> Dict[str, Any]:
    """``card`` with a fact for each of ``keys`` (:func:`unsaid`), so that it says everything the call does; an empty one
    is what the call removes."""
    more = [(one_line(_label(k)), HIDDEN if secret_key(k) else clean(one_line(args[k]), CARD_MAX + 1) or "removed")
            for k in keys if args.get(k) is not None]
    return {**card, "facts": [*(card.get("facts") or []), *more]}


def with_why(card: Dict[str, Any], why: Any) -> Dict[str, Any]:
    """``card`` with one more fact, "Why": the line saying the call asks only because of what the conversation read
    (``core.trust.why_asks``), on every client that shows the card; ``card`` itself when there is none."""
    if not why or any(label == "Why" for label, _ in card.get("facts") or []):
        return card
    return {**card, "facts": [*(card.get("facts") or []), ("Why", clean(str(why), 400))]}


def _whole(card: Dict[str, Any], cut: List[str]) -> Dict[str, Any]:
    """``card`` with every value its sentences cut (``isolate`` / ``quoted`` past their limit) shown whole as a
    fact ("In full"), unless the body or a fact already holds it whole: a title is never cut silently."""
    shown = [str(card.get("body") or "")] + [str(v) for _, v in card.get("facts") or []]
    extra = [("In full", clean(v, CARD_MAX + 1)) for v in cut if not any(v in s for s in shown)]
    return {**card, "facts": [*(card.get("facts") or []), *extra]} if extra else card


def too_long(desc: Dict[str, Any]) -> bool:
    """The card was cut: its title, question, body or a fact is longer than ``CARD_MAX`` characters, so a
    person could not read in full what they would approve (a connected app's call is refused then)."""
    parts = [desc.get("title"), desc.get("question"), desc.get("body")] + [v for _, v in desc.get("facts") or []]
    return any(len(str(p or "")) > CARD_MAX for p in parts)


# What a notification or a live activity shows of a card whole, so its Approve may be offered there (Dana's own
# calls only: :func:`approve_outside`): the same
# bounds as the phone's approval notification (android/app/src/phone/java/io/github/ronganam/dana/push/
# ConversationModel.kt: NOTIFY_MAX_CHARS, NOTIFY_MAX_LINES, NOTIFY_LINE_CHARS, NOTIFY_MAX_FACTS; keep them in step).
SHOWN_MAX_CHARS, SHOWN_MAX_LINES, SHOWN_LINE_CHARS, SHOWN_MAX_FACTS = 160, 4, 40, 2


def shown_text(desc: Dict[str, Any]) -> str:
    """The card in one text as a notification shows it (the phone's ``danaText``): the question when an app
    asks (its title is about the asking), else the title, ending in "?"; then the body and each fact."""
    base = str((desc.get("question") if desc.get("asker") else "") or desc.get("title") or desc.get("question") or "")
    base = base.strip()
    head = base if base[-1:] in (".", "?", "!") else f"{base}?"
    words = [str(desc.get("body") or "").strip()] + [
        f"{str(k).strip()}: {str(v).strip()}" if str(k).strip() else str(v).strip() for k, v in desc.get("facts") or []]
    return " ".join([head] + [w for w in words if w])


def fits(desc: Optional[Dict[str, Any]]) -> bool:
    """The whole card fits what a notification or a live activity shows (:func:`shown_text` at most
    :data:`SHOWN_MAX_CHARS` characters in at most :data:`SHOWN_MAX_LINES` lines of about
    :data:`SHOWN_LINE_CHARS`, at most :data:`SHOWN_MAX_FACTS` facts), so Approve may be offered there; anything
    longer is answered where the card opens whole (Deny and Open). No card never fits."""
    if not isinstance(desc, dict) or not (desc.get("title") or desc.get("question")):
        return False
    text = shown_text(desc)
    lines = sum(max(1, -(-len(line) // SHOWN_LINE_CHARS)) for line in text.split("\n"))
    return (len(text) <= SHOWN_MAX_CHARS and lines <= SHOWN_MAX_LINES
            and len(desc.get("facts") or []) <= SHOWN_MAX_FACTS)


def approve_outside(desc: Optional[Dict[str, Any]], by_app: bool = False) -> bool:
    """Approve may be offered outside the card (a notification, its heads-up form, a live activity, a browser
    push, the watch, the car): only for Dana's own call whose whole card :func:`fits`. A connected app's
    request (``by_app``, or a card that says who asks: :func:`asked_by`) never: its words come from another
    model's arguments, and a notification shows only their beginning, so it is answered on its card
    (docs/connector.md, "Approve only on the card"). Deny is offered everywhere."""
    return not by_app and not (isinstance(desc, dict) and desc.get("asker")) and fits(desc)


SPOKEN_MAX_CHARS = 600  # about 40 seconds of speech; keep in step with the car's CarApprovals (CarModels.kt)


def approve_by_voice(desc: Optional[Dict[str, Any]]) -> bool:
    """A spoken yes may approve the card (core/spoken_answer.py): only Dana's own call whose whole card the car
    reads aloud first, :func:`shown_text` at most :data:`SPOKEN_MAX_CHARS`. A longer one, and a connected app's,
    is answered on its card."""
    return (isinstance(desc, dict) and bool(desc.get("title") or desc.get("question")) and not desc.get("asker")
            and len(shown_text(desc)) <= SPOKEN_MAX_CHARS)


def _no_secrets(desc: Dict[str, Any]) -> Dict[str, Any]:
    """A tool's own card with the value of any fact (or body) whose label looks like a secret hidden."""
    facts = [(k, HIDDEN if secret_key(k) else v) for k, v in desc.get("facts") or []]
    hidden_body = bool(desc.get("body")) and secret_key(desc.get("body_label") or "")
    return {**desc, "facts": facts, **({"body": HIDDEN} if hidden_body else {})}


def _lower_first(text: str) -> str:
    """"Send a message" → "send a message"; a word in capitals ("TV on") stays."""
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def asked_by(desc: Dict[str, Any], who: str) -> Dict[str, Any]:
    """The card of a call a connected app ``who`` asked for: its ``title`` and ``question`` say who
    asks ("⁨Claude⁩ asks to delete the task …", "Let ⁨Claude⁩ delete the task …?"), ``action`` keeps
    the title as it was, ``asker`` the name."""
    action = str(desc.get("title") or "")
    doing = _lower_first(action)
    return {**desc, "title": f"{isolate(who)} asks to {doing}", "question": f"Let {isolate(who)} {doing}?",
            "action": action, "asker": who}


def outcome(desc: Dict[str, Any], status: str) -> str:
    """How a connected app's call (a card made by :func:`asked_by`) ended, in one sentence: ``status``
    ``approved``, ``failed``, ``denied`` or ``expired`` (``running``: approved, still running)."""
    action = _lower_first(str(desc.get("action") or desc.get("title") or ""))
    asked = f"{isolate(desc.get('asker') or '') or 'An app'} asked to {action}"
    return {"approved": f"{asked}: done.", "failed": f"{asked}, and it didn't work.",
            "denied": f"{asked}: you said no, so I didn't.",
            "expired": f"{asked}. Nobody answered in time, so I didn't.",
            "running": f"{asked}: on it."}.get(status, f"{asked}.")


def plain(desc: Dict[str, Any]) -> str:
    """One plain-text rendering (logs, clients without blocks)."""
    lines = [desc["title"]]
    if desc.get("body"):
        lines.append(f"{desc['body_label']}: {desc['body']}" if desc.get("body_label") else desc["body"])
    lines += [f"{k}: {v}" for k, v in desc.get("facts") or []]
    return "\n".join(lines)


def telegram(tool_name: str, tool_args: Optional[Dict[str, Any]], user: Optional[users.User] = None) -> str:
    """The Telegram Approve / Deny message of a pending call (legacy Markdown, values escaped)."""
    return telegram_text(describe(tool_name, tool_args, user))


def telegram_text(d: Dict[str, Any]) -> str:
    """The Telegram Approve / Deny message of a card (legacy Markdown, values escaped)."""
    msg = f"{d['emoji']} *{escape_markdown(d['heading'])}*\n\n{escape_markdown(d['title'])}\n"
    if d["body"]:
        msg += f"• *{escape_markdown(d['body_label'] or 'Content')}:* {escape_markdown(d['body'])}\n"
    for k, v in d["facts"]:
        msg += f"• *{escape_markdown(k)}:* {escape_markdown(v)}\n"
    return msg + f"\n{escape_markdown(d['question'])}"
