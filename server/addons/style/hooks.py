"""How you write's background work and what it gives others (docs/style.md):

- at start: each user's line in Dana's prompt;
- daily at 04:20: a learning when a week passed since the last, and old drafts emptied;
- providers: ``style_source`` (what they typed to Dana, the samples they pasted), ``write_as_user`` (a text
  the user could send) and ``draft_sent`` (what was sent instead of a draft).
"""

from typing import List, Optional

from core.addons import Draft, DraftAsk, StyleSource
from core.users import User
from addons.style import compose, learner, prompt, sources, store
from addons.style.addon import addon


@addon.job(at_start=True)
async def load_prompt(user: User) -> None:
    prompt.refresh(user)


@addon.job(daily="04:20", timeout=1200.0)
async def learn(user: User) -> bool:
    store.prune(user)
    return await learner.learn_if_due(user)


@addon.provide("style_source")
def style_source(user: User) -> List[StyleSource]:
    return sources.own(user)


@addon.provide("write_as_user")
async def write_as_user(user: User, ask: DraftAsk) -> Optional[Draft]:
    return await compose.write(user, ask)


@addon.provide("draft_sent")
def draft_sent(user: User, draft_id: str, text: str) -> bool:
    """The user sent ``text`` instead of draft ``draft_id`` (or the draft itself): learned from next time."""
    return store.note_sent(user, draft_id, text)
