"""The ``essentials`` addon: what every user has."""

from core.addons import Addon, PromptPart, SayKind, Touches

# Every user has it: no row, no credentials. Its parts of the agent's
# instructions (core/agent.py) are the ones every user gets.
addon = Addon(
    "essentials", order=10, modules=("noticed", "shade_screens", "drive", "drive_brief"), everyone=True, title="Essentials", icon="sparkles",
    touches=Touches(hosts=("The web search chosen in Settings (Google, Claude, OpenAI or DuckDuckGo)",
                           "api.open-meteo.com")),
    description="The time, what's going on, asking you to pick, web search, the weather at Home, Python in a sandbox, "
                "your dashboards",
    says=(SayKind("drive", "A few words when you start driving", level="now"),),
    prompt_parts=(
        PromptPart("tools", "web search", rank=40),
        PromptPart("action_examples", "set a timer", rank=20),
        PromptPart("choice_examples", "which of several matching events/items to act on", rank=30),
        PromptPart("guides", "WHAT'S GOING ON: for \"what's going on?\", \"what's up?\", \"what do I have today?\" "
                             "or \"anything I should know?\", call `whats_up` once and answer from it: it is the "
                             "home screen's own picture (what needs {user}, the rest of today, the briefing, "
                             "approvals waiting, what is live). Call other tools only for a detail it lacks.",
                   rank=5),
    ),
)
