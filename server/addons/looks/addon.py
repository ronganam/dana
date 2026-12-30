"""The ``looks`` addon: a few times a day Dana goes over everything new and everything open, and comes back with at most a
few **ideas**, each with its first step already done (docs/looks.md)."""

from core.addons import Addon, LlmJob, SayKind, Touches
from addons.looks import store

addon = Addon(
    store.ADDON, order=178, default_on=True, title="Looks", icon="sparkles",
    description="Goes over what is new a few times a day and suggests what to do, with the first step ready",
    features=("Reads what is new and what is open a few times a day, by itself",
              "Suggests at most a few things, each with a message, an event or a note ready for your OK",
              "Offers to put a plan in the calendar minutes after it was made in a chat",
              "Chooses how to show each: only in the list, as a notification, or full screen on the watch or the phone when it can't wait",
              "Says nothing when nothing is worth it, and shows you what it looked at",
              "A longer look once a week"),
    examples=("What do you suggest I do?", "Go over my things now", "Don't suggest anything about the gym"),
    touches=Touches(reads=("gmail", "whatsapp", "phone", "calendar", "money", "people", "tasks", "telegram_account"), acts_outside=True),
    llm_jobs={store.LOOK: LlmJob("balanced", "Going over what is new", background=True, effort="high"),
              store.MOMENT: LlmJob("fast", "Whether something was agreed or asked in a chat", background=True),
              store.CHECK: LlmJob("balanced", "Checking an idea before you see it", background=True)},
    says=(SayKind("ideas", "Dana suggests something", "now", per_day=store.A_DAY_MAX, counted="Suggestions", own_place=True),),
    prompt_section=lambda user: """
<looks>
A few times a day Dana goes over everything new and keeps ideas for the user, each with its first step ready. "What do you
suggest", "anything I should do": get_ideas. "Go over my things now": look_now. "Don't suggest things like that", "always
tell me about X": add_look_rule, in the user's words.
</looks>""",
    modules=("tools", "api", "screens"),
)
