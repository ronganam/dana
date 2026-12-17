"""What a connector call may do (docs/connector.md, "Classes" and "Acting without asking").

Every call of an add-on's tool made for a connected app, by any path, goes through
:func:`judge`: a direct call over ``/mcp`` (core/connector/protocol.py) and every tool call
Dana's agent makes in work done for the app (``ask_dana``'s runs, a watch the app made:
:func:`judge_in_run`, from core/agent.py). It checks the arguments against the tool's input
schema, pins loose targets (``Connector(pin=)``) and asks :func:`decide`: run it, hold it for
the user's OK (a held call over ``/mcp``, the chat's approval in a run), or refuse it. The rule is Dana's own for a turn that carries others' text,
``registry.needs_confirmation(name, args, untrusted=True)`` (the other assistant may
have read a web page a minute ago), never a second copy of it: reads and reversible
changes run, ``confirm`` calls and ``acts_outside`` calls are held. The one exception
is the app's ``allowed`` list: an ``acts_outside`` tool the user let this app run
without asking runs, unless its ``confirm`` rule or its ``Connector(ask=)`` rule
matches these arguments. A tool the app does not see is refused.
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, Optional

from core import approval_text, tool_failure
from core.addons import registry
from core.addons.addon import Tool, find_tool
from core.addons.hooks import CARD_MAX
from core.connector import apps, arguments, catalog
from core.users import User

logger = logging.getLogger(__name__)

RUN, HOLD, REFUSE = "run", "hold", "refuse"
NOT_AVAILABLE = "That isn't available to this app."
TOO_LONG = (f"This is too long for the user to read in full before approving it (at most {CARD_MAX:,} characters a "
            "part): make it shorter.")
APP_GONE = "The app this was done for is paused or removed, so nothing was done."


@dataclass(frozen=True)
class Decision:
    """What happens to one call: ``action`` (:data:`RUN`, :data:`HOLD`, :data:`REFUSE`) and why, in a few words."""
    action: str
    why: str


def decide(app: apps.App, user: User, tool: Tool, args: Dict[str, Any]) -> Decision:
    """What ``app`` of ``user`` may do with this call of ``tool``."""
    if tool.connector is None or all(t.name != tool.name for t in apps.tools(app, user)):
        return Decision(REFUSE, "not a tool this app sees")
    if catalog.asks(tool, user, args):
        return Decision(HOLD, "the tool always asks for these arguments")
    if not registry.needs_confirmation(tool.name, args, untrusted=True):
        return Decision(RUN, "a read or a change Dana can undo")
    if (tool.connector.name in app.allowed and catalog.allowable(tool)
            and not registry.needs_confirmation(tool.name, args)):
        return Decision(RUN, "allowed for this app")
    return Decision(HOLD, "sends, deletes or acts outside Dana")


@dataclass(frozen=True)
class Verdict:
    """What happens to one call once judged: ``action``, the arguments it runs or is held with (pinned)
    and, for a refusal, the sentence the app reads."""
    action: str
    args: Dict[str, Any]
    sentence: str = ""


def _schema_of(tool: Tool) -> Dict[str, Any]:
    return (tool.schema.get("function") or {}).get("parameters") or {}


async def judge(app: apps.App, user: User, tool: Tool, args: Dict[str, Any]) -> Verdict:
    """Judge ``app``'s call of ``tool`` for ``user``: the arguments checked against the tool's input
    schema, loose targets pinned (``catalog.pin``), then :func:`decide` on the pinned arguments. A
    call that would be held but whose approval card would be cut (``approval_text.too_long``) is
    refused: nobody approves what they could not read in full."""
    name = tool.connector.name if tool.connector is not None else tool.name
    bad = arguments.problem(name, _schema_of(tool), args)
    if bad is not None:
        return Verdict(REFUSE, args, bad)
    try:
        args = await catalog.pin(tool, user, args)
    except ValueError as e:
        return Verdict(REFUSE, args, str(e) or "Dana could not tell exactly what this call is for.")
    except Exception as e:
        logger.warning(f"Connector call of {tool.name}: pinning failed for user {user.id}: {type(e).__name__}: {e}")
        return Verdict(REFUSE, args, tool_failure.sentence(tool.name, "Error", e))
    decision = decide(app, user, tool, args)
    if decision.action == REFUSE:
        return Verdict(REFUSE, args, NOT_AVAILABLE)
    if decision.action == HOLD and approval_text.too_long(
            approval_text.asked_by(approval_text.describe(tool.name, args, user), app.name)):
        return Verdict(REFUSE, args, TOO_LONG)
    return Verdict(decision.action, args)


async def judge_in_run(user: User, app_id: Optional[str], name: str, args: Dict[str, Any]) -> Verdict:
    """Judge a tool call Dana's agent makes in work done for app ``app_id`` (core/connector/scope.py):
    :func:`judge` with the app's own policy (``use_tools`` runs; anything the app does not see, and
    everything once the app is paused or removed, is refused). A held call becomes the chat's
    approval of that run, made from the pinned arguments."""
    from core.connector import scope
    app = scope.usable_app(user, app_id)
    if app is None:
        return Verdict(REFUSE, args, APP_GONE)
    if name == registry.LOAD_TOOL:
        return Verdict(RUN, args)
    tool = find_tool(name)
    if tool is None or tool.connector is None:
        return Verdict(REFUSE, args, NOT_AVAILABLE)
    return await judge(app, user, tool, args)
