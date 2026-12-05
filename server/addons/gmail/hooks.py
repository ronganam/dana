"""The gmail addon's jobs: ``inbox`` (``gmail.email.received`` for new mail,
about every minute: event_types.py) and its daily prune; the ``money_evidence``
provider (an announced email naming a charge's amount: docs/money.md,
"Explaining a charge")."""

import datetime
import json
from typing import Any, Dict, List

from core.db import get_db_connection
from core.text import mentions_amount
from core.users import User
from addons.gmail import event_types
from addons.gmail.addon import addon


@addon.job(every=datetime.timedelta(minutes=1), delay=60, timeout=50.0)
async def inbox(user: User) -> int:
    """Announce the messages added to the user's Gmail inbox since the last poll."""
    return await event_types.poll(user)


@addon.job(daily="03:55")
async def prune_received(user: User) -> int:
    """Forget announced emails older than 30 days."""
    return event_types.prune(user)


@addon.provide("money_evidence")
def money_evidence(user: User, amount: float, start: datetime.datetime, end: datetime.datetime) -> List[Dict[str, Any]]:
    """The emails announced between ``start`` and ``end`` whose subject or snippet names ``amount``."""
    utc = datetime.timezone.utc
    with get_db_connection() as conn:
        rows = conn.execute("SELECT emitted_at, data FROM gmail_received WHERE user_id = ? AND emitted_at >= ? "
                            "AND emitted_at < ?", (user.id, start.astimezone(utc).isoformat(timespec="seconds"),
                                                   end.astimezone(utc).isoformat(timespec="seconds"))).fetchall()
    out = []
    for r in rows:
        try:
            d = json.loads(r["data"] or "{}")
        except ValueError:
            continue
        subject, snippet = str(d.get("subject") or ""), str(d.get("snippet") or "")
        if not d.get("message_id") or not mentions_amount(f"{subject}\n{snippet}", amount):
            continue
        who = d.get("from_name") or d.get("from_email") or "someone"
        out.append({"source": "email", "title": f"the email from {who}" + (f" (“{subject[:60]}”)" if subject else ""),
                    "detail": snippet or subject, "at": r["emitted_at"],
                    "ref": {"type": "email", "id": d["message_id"]}})
    return out
