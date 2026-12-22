"""The pages addon's background work (docs/pages.md): ``look`` every minute at the pages that are due, and whether a
page Dana gave up on is still paused when that is told later."""

from typing import Any, Dict

from core.addons import minutes
from core.users import User
from addons.pages import work
from addons.pages.addon import addon


@addon.job(every=minutes(1), delay=50, timeout=300.0)
async def look(user: User) -> int:
    return await work.round_for(user)


@addon.still_true("broken")
async def broken_still_true(user: User, key: str, data: Dict[str, Any]) -> bool:
    return await work.still_broken(user, data)
