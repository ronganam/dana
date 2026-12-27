"""A watch spec in words for its approval card (docs/watches.md, "Made by a connected app"): what
triggers it, what it does and until when, in the words the Watches page uses for a watch
(``web/watches-core.js``: ``eventLabel``, ``conditionWords``, ``triggerWords``, ``actionWords``).
A connected app's ``add_watch_rule`` is compiled before it is held, so the card shows exactly the
watch approving creates (:func:`card`)."""

from typing import Any, Dict, List, Mapping, Optional

from core.addons import Approval, quoted
from core.users import User
from addons.watches import spec as S

OP_WORDS = {"eq": "is", "ne": "is not", "in": "is one of", "contains": "contains", "contains_any": "contains any of",
            "not_contains": "doesn't contain", "gt": "is more than", "gte": "is at least", "lt": "is less than",
            "lte": "is at most", "between": "is between", "approx": "is about", "exists": "is present"}
EVENT_WORDS = {"phone.notification.received": "Notification", "phone.email.received": "Email",
               "phone.call.ended": "Call ended", "money.transaction.added": "Money", "core.signal.car": "Car", "core.signal.train": "Train",
               "core.signal.location": "Place", "core.user.woke": "Woke up", "tasks.task.created": "Task added",
               "tasks.task.completed": "Task done", "pages.page.changed": "Web page"}
EVERY_WORDS = {"daily": "every day", "weekdays": "on weekdays", "weekly": "every week", "monthly": "every month"}
LIST_OPS = ("in", "contains_any")


def _words(s: Any) -> str:
    return " ".join(str(s or "").replace(".", " ").replace("_", " ").split())


def event_label(event_type: Any) -> str:
    """An event type's name for people ("Money", "Notification"); others from the name itself."""
    if not event_type:
        return "Time"
    known = EVENT_WORDS.get(str(event_type))
    if known:
        return known
    text = _words(" ".join(str(event_type).split(".")[-2:]))
    return text[:1].upper() + text[1:]


def _quote(s: Any) -> str:
    return f"“{s}”"


def condition_words(c: Mapping[str, Any]) -> str:
    """One condition: "amount is about 22000 (±10%)", "sender is one of “Noa” / “Maya”"."""
    field = _words(c.get("field")) or "field"
    op = str(c.get("op") or "eq")
    value = "" if c.get("value") is None else str(c.get("value"))
    if op == "exists":
        return f"{field} {OP_WORDS['exists']}"
    if op == "between":
        return f"{field} is between {value} and {c.get('value2') if c.get('value2') not in (None, '') else '…'}"
    if op == "approx":
        return f"{field} is about {value} (±{c.get('tolerance_pct') or 10}%)"
    if op in LIST_OPS:
        return f"{field} {OP_WORDS[op]} " + " / ".join(_quote(x.strip()) for x in value.split("|") if x.strip())
    return f"{field} {OP_WORDS.get(op, op)} {_quote(value)}"


def _when(value: Any) -> str:
    when = S.parse_local(value)
    return when.strftime("%a %d %b %H:%M") if when is not None else str(value or "")


def trigger_words(t: Mapping[str, Any], spec: Mapping[str, Any]) -> str:
    """A trigger: "Mon 24 Nov 20:30", "every day at 20:30", "30 min before …", "Money: amount is more than 500 ·
    mentions “rent” · 08:00-20:00 · asks: …" (an AI check says its question)."""
    if t.get("kind") == "time":
        if t.get("relative_to"):
            base = next((x for x in spec.get("triggers") or [] if x.get("id") == t["relative_to"]), {})
            minutes = int(t.get("offset_minutes") or 0)
            base_words = _when(base.get("at")) if base.get("at") else str(t["relative_to"])
            if not minutes:
                return f"at {base_words}"
            return f"{abs(minutes)} min {'before' if minutes < 0 else 'after'} {base_words}"
        if t.get("every"):
            when = S.parse_local(t.get("at"))
            return EVERY_WORDS.get(str(t["every"]), str(t["every"])) + (f" at {when:%H:%M}" if when else "")
        return _when(t.get("at")) or "a time"
    out = event_label(t.get("event_type"))
    parts = [condition_words(c) for c in t.get("where") or [] if isinstance(c, Mapping)]
    if parts:
        out += ": " + ", ".join(parts)
    keywords = [str(k) for k in t.get("keywords") or [] if str(k).strip()]
    if keywords:
        out += " · mentions " + " or ".join(_quote(k) for k in keywords)
    if t.get("during"):
        out += f" · {t['during']}"
    if t.get("semantic"):
        out += f" · asks: {t['semantic']}"
    return out


def action_words(a: Mapping[str, Any]) -> str:
    """An action: "Tell me “Rent arrived”", "Run add_task", "Agent: … (asks you first)", "Add the task “…”"."""
    asks = " (asks you first)" if (a.get("autonomy") or "ask_first") == "ask_first" else ""
    kind = a.get("type")
    if kind == "notify":
        return f"Tell me {_quote(a['text'])}" if a.get("text") else "Tell me"
    if kind == "tool":
        return f"Run {a.get('tool') or 'a tool'}" + (f" with {a['args_json']}" if a.get("args_json") else "") + asks
    if kind == "agent":
        return "Agent" + (f": {a['instructions']}" if a.get("instructions") else "") + asks
    if kind == "create_task":
        return f"Add the task {_quote(a['text'])}" if a.get("text") else "Add a task"
    if kind == "complete_task":
        return "Complete the task"
    return _words(kind) or "Something"


def card(user: Optional[User], spec: Mapping[str, Any]) -> Approval:
    """The approval card of a compiled watch: its title, then what triggers it, what it does (and if nothing
    by the end), and until when (each a fact; the card says exactly what approving creates)."""
    when = "; or ".join(trigger_words(t, spec) for t in spec.get("triggers") or [])
    then = "; ".join(action_words(a) for a in spec.get("on_match") or [])
    facts: List[Any] = [("When", when), ("Then", then)]
    if spec.get("on_deadline"):
        facts.append(("If nothing by the end", "; ".join(action_words(a) for a in spec["on_deadline"])))
    _, end = S.window(spec)
    repeat = "once" if spec.get("repeat", "once") == "once" else "each time"
    facts.append(("Until", (_when(S.fmt(end)) if end is not None else "you stop it") + f" ({repeat})"))
    title = f"Watch {quoted(spec.get('title') or 'this')}"
    return Approval(title, "New watch", "👀", f"Start the watch {quoted(spec.get('title') or 'this')}?",
                    facts=facts, yes="Start", no="Don't")


def request_card(request: str) -> Approval:
    """Dana's own agent's card for a watch it would make (no compiled spec yet): the request as given."""
    return Approval("Create watch", "Action", "⚠️", "Go ahead?", facts=[("Request", request)], yes="Approve", no="Deny")


def describe(user: Optional[User], args: Dict[str, Any]) -> Approval:
    """``create_watch``'s card: a pinned call (a connected app's: ``_spec``) shows the compiled watch, anything
    else the request as given."""
    spec = args.get("_spec")
    return card(user, spec) if isinstance(spec, Mapping) else request_card(str(args.get("request") or ""))
