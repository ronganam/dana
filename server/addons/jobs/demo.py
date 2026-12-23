"""The jobs add-on's sample data for the demo household (core/demo.py): one task Dana offers to take."""

from core.addons import DemoContext
from core.users import User
from addons.jobs import offers
from addons.jobs.addon import addon

TASK = "Book a vet visit for Biscuit"


@addon.demo
def demo_jobs(user: User, ctx: DemoContext) -> int:
    """An offer for the first demo user's vet visit (when the tasks add-on made it), nothing for the others."""
    task = next((t for t in offers.candidates(user) if t["title"] == TASK), None) if ctx.index == 0 else None
    if task is None:
        return 0
    offers.add(user, task, first_step="Write to the clinic and ask which times are free this week",
               needs="the days that suit you", confidence=0.9)
    return 1
