"""What came up in a call that just happened (the ``suggestions`` push event): a card for each suggestion on the watch
(docs/wrist.md), or the phone's full-screen review. Dana says it unasked (kind ``phone.call_suggestions``, docs/speak.md), so it waits
for the end of a drive, stays quiet at night and is worth nothing :data:`SUGGESTION_POPUP_MAX_AGE_HOURS` after the
call. Suggestions from notifications never pop up: they wait quietly in Now.
"""
from __future__ import annotations

import datetime
import logging
import os
from typing import Any, Dict, List

from core import notify, speak, wrist
from core.db import connection
from core.users import User
from addons.phone import now_cards, suggestions as phone_suggestions
from addons.phone.addon import addon
from addons.phone.suggestions import visible_sql

logger = logging.getLogger(__name__)

SUGGESTION_POPUP = os.getenv("SUGGESTION_POPUP", "1").strip().lower() not in ("0", "false", "no", "off")
SUGGESTION_POPUP_MAX_AGE_HOURS = float(os.getenv("SUGGESTION_POPUP_MAX_AGE_HOURS", "6"))


def _pending(user: User, call_id: str) -> List[str]:
    """The ids of the suggestions of ``user``'s call that still wait for an answer."""
    vis, vis_args = visible_sql(user)
    with connection() as conn:
        return [r["id"] for r in conn.execute(
            "SELECT s.id FROM call_suggestions s "
            f"WHERE s.call_id = ? AND COALESCE(s.source_type, 'call') = 'call' AND s.status = 'pending' AND {vis} "
            "ORDER BY s.created_at", (call_id, *vis_args)).fetchall()]


async def announce_suggestions(user: User, call_id: str, contact: str, when: datetime.datetime) -> bool:
    """Tell ``user`` about the pending suggestions of their call with ``contact`` at ``when`` (once per call): a card for
    each on the watch, or, with none in reach, the review screen on the phone. True when it was said now."""
    if not SUGGESTION_POPUP or not call_id:
        return False
    ids = _pending(user, call_id)
    if not ids:
        return False
    until = when + datetime.timedelta(hours=SUGGESTION_POPUP_MAX_AGE_HOURS)
    waiting = phone_suggestions.list_suggestions(user, "pending", call_id=call_id)
    heading = f"From the call with {contact}"[:120]
    decision = await speak.say(user, speak.Say(
        "phone.call_suggestions", key=call_id, title=heading,
        text=f"{len(ids)} suggestion{'s' if len(ids) != 1 else ''} to look at", why="Dana read the call's recording",
        until=until, link="/calls", data={"call_id": call_id},
        message=notify.Message(kind="suggestions", data={"ids": ids, "source_type": "call", "source_id": call_id,
                                                         "heading": heading,
                                                         wrist.KEY: [now_cards.on_the_wrist(user, s, until) for s in waiting]}, card=f"call:{call_id}")))
    logger.info(f"Suggestion pop-up for call {call_id}: {len(ids)} suggestion(s), {decision.state}")
    return decision.state == speak.SAID


@addon.still_true("call_suggestions")
async def still_pending(user: User, key: str, data: Dict[str, Any]) -> bool:
    return bool(_pending(user, str(data["call_id"])))
