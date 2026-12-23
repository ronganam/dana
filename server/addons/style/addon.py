"""The ``style`` addon (How you write): learns how the user writes from the places they turn on, and writes
messages that sound like them (docs/style.md)."""

from core.addons import Addon, LlmJob, Need, PromptPart, Touches, store as connections
from core.users import User
from addons.style import prompt, store

GUIDE = (
    "WRITING AS {user}: when asked to write to someone or answer them in {user}'s name without the exact words, call "
    "draft_as_me with every fact {user} gave, show the text, and send it with the ordinary send tool. Two options: let "
    "{user} pick. Something not known: ask {user}, never guess. When {user} dictated the words, send those and don't "
    "call it. "
)


def _changed(user: User) -> None:
    """Turned off, the texts of drafts go; what was learned stays until "Forget everything"."""
    if not connections.is_connected(user, store.ADDON):
        store.forget_texts(user)
    prompt.refresh(user)


addon = Addon(
    store.ADDON, order=178, default_on=True, title="How you write", icon="sparkles",
    description="Writes messages that sound like you, learned only from the places you turn on",
    features=("Learns how you write in each language, to people, in groups and in mail",
              "Learns only from the places you turn on; everything is off at first",
              "You can read, change and delete all it learned"),
    examples=("Answer Maya that I'll be there", "Write to Gal and ask whether Thursday still works"),
    needs=(Need("addon", "whatsapp", "Learning from your WhatsApp messages and writing in them", optional=True),
           Need("addon", "gmail", "Learning from the mail you sent and writing mail", optional=True),
           Need("addon", "telegram_account", "Learning from your Telegram messages and writing in them", optional=True)),
    touches=Touches(reads=("whatsapp", "gmail", "telegram_account", "people", "contacts")),
    llm_jobs={"style_learn": LlmJob("balanced", "Learning how you write", background=True),
              "style_draft": LlmJob("balanced", "Drafts in your words", background=True)},
    modules=("screens",),
    on_change=_changed, prompt_section=prompt.section,
    prompt_parts=(PromptPart("tools", "writing messages the way {user} writes", rank=38),
                  PromptPart("guides", GUIDE, rank=46)),
)
