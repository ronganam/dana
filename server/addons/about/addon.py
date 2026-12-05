"""The ``about`` addon (About you)."""

from addons.about import facts, prompt
from core.addons import Addon, Field, PromptPart, LlmJob, Page, Nav

# ``{user}``: what the agent's instructions call the user (core/agent.py).
MEMORY_GUIDE = (
    "What you know about {user} is listed in the About section of this prompt when there is one: use it without "
    "looking it up and without mentioning the list. When you learn something durable about {user} (who a person "
    "is to them, what a nickname or device name refers to, a standing preference, a contact chat ID), save it with "
    "remember_info in one short sentence without being asked; never save secrets or one-time codes. When a task "
    "needs something about {user} that you don't know (their phone number, an address, an account), ask them for it, "
    "then save it with remember_info so it is never asked again. "
)
CONTACTS_GUIDE = (
    "When asked to invite or message someone by name (like 'dan'), first search your persistent memories/contacts "
    "using recall to find their details (like email or chat ID) before asking the user for them. "
)
RECALL_GUIDE = (
    "You remember past conversations with {user}: when they refer to something from before, or a question needs "
    "what was said, decided or seen earlier (in chats, calls, messages, notes), call recall once with a few words "
    "before answering that you don't know, instead of several separate lookups. "
)

# Connecting it builds the user's prompt block; the block is the addon's
# section of their system prompt (core/agent.py asks for it every turn).
addon = Addon(
    facts.ADDON, title="About you", icon="star", order=50, default_on=True,
    web=(Page("memory", panel="about.js", style="about.css", nav=Nav("About you", icon="star", order=60)),),
    llm_jobs={"about_learner": LlmJob("fast", "About you learner", background=True),
              "thread_summary": LlmJob("fast", "Conversation summaries", background=True)},
    settings=(Field("keep_conversations", "How many days past conversations are kept (empty: forever)", "",
                    required=False, label="Keep past conversations", placeholder="forever, or days (e.g. 90)",
                    help="Leave empty to keep them; older conversations are deleted after this many days."),),
    description="What Dana remembers about you",
    features=("Remembers short facts about you and uses them in every answer",
              "Learns them from your chats and add-ons; facts from other people's words wait for your OK",
              "Keeps your past conversations, summarised and searchable"),
    on_connect=facts.refresh_prompt, prompt_section=prompt.section,
    prompt_parts=(
        PromptPart("tools", "persistent memory", rank=70),
        PromptPart("read_examples", "recalling memories and past conversations", rank=30),
        PromptPart("id_examples", "memory keys", rank=50),
        PromptPart("guides", MEMORY_GUIDE, rank=10),
        PromptPart("guides", RECALL_GUIDE, rank=20),
        PromptPart("guides", CONTACTS_GUIDE, rank=30),
    ))
