"""What a connector call may do (docs/connector.md, "Classes" and "Acting without asking").

Every call of an add-on's tool goes through :func:`decide`: run it, hold it for the
user's OK, or refuse it. The rule is Dana's own for a turn that carries others' text,
``registry.needs_confirmation(name, args, untrusted=True)`` (the other assistant may
have read a web page a minute ago), never a second copy of it: reads and reversible
changes run, ``confirm`` calls and ``acts_outside`` calls are held. The one exception
is the app's ``allowed`` list: an ``acts_outside`` tool the user let this app run
without asking runs, unless its ``confirm`` rule or its ``Connector(ask=)`` rule
matches these arguments. A tool the app does not see is refused.
"""

from dataclasses import dataclass
from typing import Any, Dict

from core.addons import registry
from core.addons.addon import Tool
from core.connector import apps, catalog
from core.users import User

RUN, HOLD, REFUSE = "run", "hold", "refuse"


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
