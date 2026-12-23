"""The watches add-on's sample data for the demo household (core/demo.py): a watch on a web page, one that acts without
asking and one that waits for a message. Nothing runs for a demo user, so no page is opened."""

import datetime
import json
from typing import Any, Dict

from core import standing as answers
from core.addons import DemoContext
from core.users import User
from addons.watches import service, spec, standing, store
from addons.watches.addon import addon

SALARY = "When the salary comes in"
TOOL, TASK = "add_task", {"title": "Put 10% of the salary aside"}


def _event(event_type: str, *where: Dict[str, Any], semantic: str = "") -> Dict[str, Any]:
    return {"id": "t", "kind": "event", "event_type": event_type, "where": list(where), **({"semantic": semantic} if semantic else {})}


def _spec(title: str, trigger: Dict[str, Any], action: Dict[str, Any], repeat: str, days: int, ctx: DemoContext) -> Dict[str, Any]:
    return {"title": title, "kind": "watch", "triggers": [trigger], "repeat": repeat, "cooldown_minutes": 10,
            "on_match": [action], "on_deadline": [], "window_start": spec.fmt(ctx.ago(days=9)),
            "window_end": spec.fmt(ctx.now + datetime.timedelta(days=days))}


@addon.demo
def demo_watches(user: User, ctx: DemoContext) -> int:
    """Three watches for the first demo user, nothing for the others."""
    if ctx.index:
        return 0
    page = "https://hall.example/winter"
    salary = _event("money.transaction.added", {"field": "direction", "op": "eq", "value": "in"},
                    {"field": "counterparty", "op": "contains", "value": "Example Studio"})
    wanted = (
        (f"Tell me when tickets for the winter concert go on sale on {page}",
         _spec("Winter concert tickets", _event("pages.page.changed", {"field": "url", "op": "eq", "value": page},
                                                semantic="Can tickets be bought now?"),
               {"type": "notify", "text": "{what}\n{url}", "urgency": "now"}, "once", 21, ctx)),
        ("When my salary comes in, remind me to put 10% aside",
         _spec(SALARY, salary, {"type": "tool", "tool": TOOL, "args_json": json.dumps(TASK)},
               "each", 300, ctx)),
        ("תגידי לי כשנועה כותבת על החוג בשבת",
         _spec("נועה כותבת על החוג", _event("phone.notification.received", {"field": "sender", "op": "contains", "value": "נועה"},
                                            semantic="Is it about the Saturday class?"),
               {"type": "notify", "text": "{sender}: {text}", "urgency": "now"}, "each", 14, ctx)),
    )
    for request, raw in wanted:
        sp = service.validate(user, raw, budget=False)
        row = store.create(user, title=sp["title"], kind=sp["kind"], request=request, spec=sp, task_id=None, next_time=None)
        if raw["title"] == SALARY:
            for _ in range(answers.TIMES):
                answers.answered(user, standing.SOURCE, row["id"], TOOL, TASK, approved=True)
            offered = answers.find(user, standing.SOURCE, row["id"], TOOL, TASK)
            if offered:
                answers.choose(user, offered["id"], True)
    return len(wanted)
