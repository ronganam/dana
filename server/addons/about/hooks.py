"""The about addon's background work (docs/about.md):

- at start: the old memories copied into their owner's facts (once per key),
  then each user's prompt block built;
- every minute (after two): the learner's pass for each user whose pass is
  due (off with ``ABOUT_LEARN=0``);
- every 10 minutes: summaries of the user's closed past conversations;
- daily at 04:30: past conversations older than the user's retention deleted.
"""

import datetime

from typing import List, Optional

from core.users import User
from addons.about import archive, facts, learner, legacy
from addons.about.addon import addon


@addon.provide("legacy_memory_categories")
def legacy_categories(user: Optional[User]) -> List[str]:
    return legacy.memory_categories(user)


@addon.provide("legacy_memory_keys")
def legacy_keys(user: Optional[User]) -> List[str]:
    return legacy.memory_keys(user)


@addon.job(at_start=True)
async def load_prompt(user: User) -> None:
    if user.id == legacy.owner_id():
        legacy.migrate_legacy()
    facts.refresh_prompt(user)


@addon.job(every=datetime.timedelta(seconds=learner.LOOP_TICK_SECONDS), delay=120)
async def learn(user: User) -> bool:
    return await learner.run_if_due(user)


@addon.job(every=datetime.timedelta(minutes=10), delay=300)
async def summarize_conversations(user: User) -> bool:
    return await archive.summarize_pending(user) > 0


@addon.job(daily="04:30")
async def expire_conversations(user: User) -> bool:
    return archive.expire(user) > 0
