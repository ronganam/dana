"""The ``jobs`` addon (Jobs): something Dana takes care of for the user over days, until it is done
— a repair, a refund, a gift by Thursday (docs/jobs.md)."""

from core.addons import Addon, Field, LlmJob, Nav, Need, Page, PromptPart, Touches, store as connections
from core.users import User
from addons.jobs import store

ADDON = "jobs"
OFFER_TASKS = "offer_tasks"  # the setting "Offer to take tasks" (offers.py)


def _turned_off(user: User) -> None:
    if not connections.is_connected(user, ADDON):
        store.drop_offer(user)


addon = Addon(
    ADDON, order=175, default_on=True, title="Jobs", icon="briefcase",
    description="Dana takes care of things that take days, until they are done",
    features=("Hand Dana something that takes a few days: a repair, a refund, a gift by Thursday",
              "Dana works on it, waits for people and looks again when it said it would",
              "Asks you before it sends, pays or books anything",
              "Offers, once a day at most, to take one of your tasks"),
    examples=("Get the dishwasher fixed: Noam the technician needs the model number",
              "Get the ₪89 back from the internet company",
              "Find Maya a birthday gift and have it here by Thursday"),
    needs=(Need("addon", "watches", "Waiting for people to answer and for things to happen"),
           Need("addon", "tasks", "Offering to take one of your tasks", optional=True)),
    touches=Touches(acts_outside=True, reads=("watches", "tasks")),
    settings=(Field(OFFER_TASKS, "Once a day at most, offer to take one of the user's open tasks as a job",
                    required=False, default=True, label="Offer to take tasks",
                    help="A card that waits in Now, never a notification. Nothing starts until you say yes."),),
    llm_jobs={"job_work": LlmJob("balanced", "Jobs", background=True),
              "job_offer": LlmJob("fast", "A task Dana could take", background=True)},
    web=(Page("jobs", panel="jobs.js", style="jobs.css", nav=Nav("Jobs", icon="briefcase", order=22, text="What Dana takes care of for you")),),
    on_change=_turned_off,
    modules=("runner", "waits", "context", "news"),
    prompt_parts=(
        PromptPart("tools", "jobs (things Dana takes care of over days)", rank=36),
        PromptPart("routing_heading", "JOBS", rank=40),
        PromptPart("routing", "Use start_job when the user asks Dana to take care of something that needs several "
                   "steps or waiting for others over days ('get X fixed', 'get my money back', 'find and book…', "
                   "'handle…', 'sort out…'); not for a reminder (add_task), a rule (create_watch), something done in "
                   "this turn, or a topic to keep notes on (projects). When a request is a job the user did not hand "
                   "over, offer: 'Want me to take this on as a job?'. Put everything the conversation knows (names, "
                   "numbers, phone numbers, constraints, the deadline) in goal / due.", rank=45),
        PromptPart("guides", "JOBS: when the user says something about one of their active jobs in another chat "
                   "('Noam said Thursday is fine'), pass it on with tell_job; list_jobs and get_job show where each "
                   "one stands.", rank=45),
    ),
)
