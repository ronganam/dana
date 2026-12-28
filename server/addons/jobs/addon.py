"""The ``jobs`` addon (Jobs): something Dana takes care of for the user over days, until it is done
— a repair, a refund, a gift by Thursday (docs/jobs.md)."""

from core.addons import Addon, LlmJob, Nav, Need, Page, PromptPart, Touches

ADDON = "jobs"

addon = Addon(
    ADDON, order=175, default_on=True, title="Jobs", icon="briefcase",
    description="Dana takes care of things that take days, until they are done",
    features=("Hand Dana something that takes a few days: a repair, a refund, a gift by Thursday",
              "Dana works on it, waits for people and looks again when it said it would",
              "Asks you before it sends, pays or books anything"),
    examples=("Get the dishwasher fixed: Noam the technician needs the model number",
              "Get the ₪89 back from the internet company",
              "Find Maya a birthday gift and have it here by Thursday"),
    needs=(Need("addon", "watches", "Waiting for people to answer and for things to happen"),),
    touches=Touches(acts_outside=True, reads=("watches",)),
    llm_jobs={"job_work": LlmJob("balanced", "Jobs", background=True)},
    web=(Page("jobs", panel="jobs.js", style="jobs.css", nav=Nav("Jobs", icon="briefcase", order=22, text="What Dana takes care of for you")),),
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
