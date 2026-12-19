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

An app that acts like Dana (level ``full``: ``App.as_user``) has another rule, Dana's own for a turn the user
typed in her chat, ``registry.needs_confirmation(name, args)``: only what Dana would ask about asks (sending to
people, deleting, paying), and neither ``allowed`` nor ``Connector(ask=)`` applies to it (its pins and limits
do). A direct call of such an app is judged as a trusted turn whatever the app read before (no safety net, by
the owner's choice); in a run done for it (``ask_dana``) the run's own reading counts, as in Dana's chat
(:func:`judge_in_run`'s ``untrusted`` and ``wary``).
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, Optional

from core import approval_text, tool_failure
from core.addons import registry
from core.addons.addon import Tool, find_tool
from core.addons.hooks import CARD_MAX
from core.connector import apps, arguments, catalog, limits, record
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


def decide(app: apps.App, user: User, tool: Tool, args: Dict[str, Any], *, untrusted: bool = False,
           wary: bool = False) -> Decision:
    """What ``app`` of ``user`` may do with this call of ``tool``. ``untrusted`` / ``wary``: what the run this call
    is made in read (core/trust.py), which counts only for an app that acts like Dana (any other app's calls are
    always judged as a turn carrying others' text)."""
    if tool.connector is None or all(t.name != tool.name for t in apps.tools(app, user)):
        return Decision(REFUSE, "not a tool this app sees")
    if app.as_user:
        if registry.needs_confirmation(tool.name, args, untrusted=untrusted, wary=wary):
            return Decision(HOLD, "Dana would ask the user about this")
        return Decision(RUN, "as if the user asked Dana")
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


def schema_of(tool: Tool) -> Dict[str, Any]:
    return (tool.schema.get("function") or {}).get("parameters") or {}


async def judge(app: apps.App, user: User, tool: Tool, args: Dict[str, Any], *, untrusted: bool = False,
                wary: bool = False) -> Verdict:
    """Judge ``app``'s call of ``tool`` for ``user``: the arguments checked against the tool's input
    schema, loose targets pinned (``catalog.pin``), then :func:`decide` on the pinned arguments. A
    call that would be held but whose approval card would be cut (``approval_text.too_long``) is
    refused: nobody approves what they could not read in full. ``untrusted`` / ``wary``: :func:`decide`'s."""
    name = tool.connector.name if tool.connector is not None else tool.name
    bad = arguments.problem(name, schema_of(tool), args)
    if bad is not None:
        return Verdict(REFUSE, args, bad)
    try:
        args = await catalog.pin(tool, user, args)
    except ValueError as e:
        return Verdict(REFUSE, args, str(e) or "Dana could not tell exactly what this call is for.")
    except Exception as e:
        logger.warning(f"Connector call of {tool.name}: pinning failed for user {user.id}: {type(e).__name__}: {e}")
        return Verdict(REFUSE, args, tool_failure.sentence(tool.name, "Error", e))
    decision = decide(app, user, tool, args, untrusted=untrusted, wary=wary)
    if decision.action == REFUSE:
        return Verdict(REFUSE, args, NOT_AVAILABLE)
    if decision.action == HOLD and approval_text.too_long(
            approval_text.asked_by(approval_text.describe(tool.name, args, user), app.name)):
        return Verdict(REFUSE, args, TOO_LONG)
    return Verdict(decision.action, args)


async def judge_in_run(user: User, app_id: Optional[str], name: str, args: Dict[str, Any], *,
                       untrusted: bool = False, wary: bool = False) -> Verdict:
    """Judge a tool call Dana's agent makes in work done for app ``app_id`` (core/connector/scope.py):
    :func:`judge` with the app's own policy (``use_tools`` runs; anything the app does not see, and
    everything once the app is paused or removed, is refused), and the app's limits, as for its own calls
    (core/connector/limits.py): the result characters a day before any tool reads more, the model-backed calls
    a day before a tool marked ``Connector(model=True)``, the held calls a day (and the sends) before a prompt
    is held. A held call becomes the chat's approval of that run, made from the pinned arguments, and is
    recorded (``via`` ``run``) so it counts; so is every call that runs (:func:`ran_in_run`). ``untrusted`` /
    ``wary``: what the run read so far (core/trust.py), for an app that acts like Dana."""
    from core.connector import scope
    app = scope.usable_app(user, app_id)
    if app is None:
        return Verdict(REFUSE, args, APP_GONE)
    if name == registry.LOAD_TOOL:
        return Verdict(RUN, args)
    tool = find_tool(name)
    if tool is None or tool.connector is None:
        return Verdict(REFUSE, args, NOT_AVAILABLE)
    reached = limits.before_reading(user.id, app.id)
    if reached is None and tool.connector.model:
        reached = limits.before_model(user.id, app.id, catalog.model_names())
    if reached is not None:
        return _over_limit(user, app, reached, args)
    verdict = await judge(app, user, tool, args, untrusted=untrusted, wary=wary)
    if verdict.action == HOLD:
        cls = catalog.tool_class(tool, verdict.args)
        reached = limits.before_hold(user.id, app.id, cls, app.kind)
        if reached is not None:
            return _over_limit(user, app, reached, verdict.args)
        record.add(user, app.id, tool.connector.name, cls, verdict.args, "held", via=limits.VIA_RUN)
    return verdict


def _over_limit(user: User, app: apps.App, reached: limits.Reached, args: Dict[str, Any]) -> Verdict:
    from core.connector import notices  # notices reads apps and the record: at call time
    notices.limit_reached(user, app, reached)
    return Verdict(REFUSE, args, reached.sentence)


def ran_in_run(user: User, app_id: Optional[str], name: str, args: Dict[str, Any], ok: bool, result: str) -> None:
    """Record a tool call Dana's agent ran in work done for app ``app_id`` (``via`` ``run``): its size counts in
    the app's result characters a day, a model-backed one in its model-backed calls."""
    tool = find_tool(name)
    if not app_id or tool is None or tool.connector is None:
        return
    record.add(user, app_id, tool.connector.name, catalog.tool_class(tool, args), args, "ran" if ok else "failed",
               result_chars=len(result or ""), via=limits.VIA_RUN)


def before_approved_run(user: User, app_id: Optional[str], name: str, args: Dict[str, Any]) -> Optional[str]:
    """Before a prompt a run of app ``app_id`` asked runs once the user approved it: the sentence of the limit
    it would pass (the sends a day for a send or a delete), else None."""
    from core.connector import scope
    tool = find_tool(name)
    app = scope.usable_app(user, app_id) if app_id else None
    if app is None or tool is None or tool.connector is None:
        return None
    if catalog.changes(tool) and not app.acts:  # an app over the internet once such apps only read: nothing runs
        return apps.APPROVE_READS_ONLY
    if catalog.tool_class(tool, args) == catalog.SEND:
        reached = limits.before_send(user.id, app.id)
        if reached is not None:
            return _over_limit(user, app, reached, args).sentence
    return None


def answered_in_run(user: User, app_id: Optional[str], name: str, outcome: str, result: str = "") -> None:
    """The user answered a prompt a run of app ``app_id`` asked: its record (``via`` ``run``) says so, and an
    approved send counts in the app's sends a day."""
    tool = find_tool(name)
    if not app_id or tool is None or tool.connector is None:
        return
    record.settle_run(user, app_id, tool.connector.name, outcome, len(result or ""))
