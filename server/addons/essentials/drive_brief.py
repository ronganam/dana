"""What Dana says when a drive starts, and when the driver asks to be caught up (docs/speak.md, "Said aloud";
android/docs/car.md, "The start of a drive"): at most three things this drive can use, in the user's language, made to be heard.

Each add-on gives what it knows with ``@addon.provide("drive_facts")`` (``def f(user, now) -> list[core.aloud.Fact]``, sync
or async). At the start of a drive what was said on another drive in the last hours is left out, so three short drives in a
row don't say one thing three times. The user chooses on "How Dana tells you" whether it is said, only shown, or neither."""
from __future__ import annotations

import asyncio
import datetime
import inspect
import json
import logging
from typing import Any, Dict, List

from core import aloud, checks, clock, speak
from core.addons import registry
from core.addons.helpers import parse_time
from core.addons.hooks import NEVER, QUIET
from core.aloud import Fact
from core.db import connection
from core.users import User
from addons.essentials.addon import addon

KIND = "essentials.drive"
MOST = 3
SECONDS = 4.0
AGAIN = datetime.timedelta(hours=4)
STARTED = "driving, the drive just started"
ASKED = "driving, and they asked to be caught up"

logger = logging.getLogger(__name__)


async def _ask(hook: Any, user: User, now: datetime.datetime) -> List[Fact]:
    try:
        call = hook.func(user, now) if inspect.iscoroutinefunction(hook.func) else asyncio.to_thread(hook.func, user, now)
        return list(await asyncio.wait_for(call, SECONDS) or [])
    except Exception as e:
        logger.info(f"Nothing for the drive from {hook.addon} for user {user.id}: {type(e).__name__}: {e}")
        return []


async def facts(user: User, now: datetime.datetime) -> List[Fact]:
    found = await asyncio.gather(*(_ask(h, user, now) for h in registry.providers("drive_facts", user)))
    return [f for some in found for f in some]


def _mark(user: User) -> str:
    return f"speak:{user.id}:drive"


def _said(user: User, now: datetime.datetime) -> List[str]:
    """The keys said at the start of a drive in the last :data:`AGAIN`."""
    m = checks.get_mark(_mark(user))
    at = parse_time(m.get("last_at"))
    try:
        return list(json.loads(m.get("detail") or "[]")) if at and now - at < AGAIN else []
    except ValueError:
        return []


async def at_start(user: User) -> Dict[str, Any]:
    """``{say, aloud}``: what to tell now that the car is on, "" for nothing new."""
    with connection() as conn:
        level = speak.levels(conn, user).get(KIND)
    if level in (None, NEVER):
        return {"say": "", "aloud": False}
    now = clock.now()
    before = _said(user, now)
    picked = aloud.chosen([f for f in await facts(user, now) if f.key not in before], MOST)
    text = await aloud.say(user, picked, STARTED)
    if text:
        keys = list(dict.fromkeys(f.key for f in picked)) + before
        while len(json.dumps(keys)) > 290:  # a mark keeps 300 characters
            keys.pop()
        checks.mark(_mark(user), detail=json.dumps(keys))
    return {"say": text, "aloud": level != QUIET}


async def when_asked(user: User) -> Dict[str, Any]:
    """What ``whats_up`` answers in the car: ``{say}``, the words to say, and only when they could not be worded ``{about}``, the
    facts themselves (both at once and the model tells them again its own way, as a list)."""
    now = clock.now()
    picked = aloud.chosen(await facts(user, now), MOST)
    text = await aloud.say(user, picked, ASKED)
    return {"say": text} if text else {"about": [f.text for f in picked]}


@addon.still_true("drive")
async def still(user: User, key: str, data: Dict[str, Any]) -> bool:
    return False  # said as the car starts or not at all: it never waits
