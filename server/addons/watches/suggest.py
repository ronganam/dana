""""Watch this": follow-up watches proposed from one real event (docs/watches.md, "Watch this").

The client names an event by its type and id (a notification, a call, an
email, a transaction, …); the add-on that declares the type looks it up
(``EventType.lookup``: its data as emitted, for the acting user only). One call
of the watch builder (purpose ``watch_suggest``, the compiler's instructions
and catalog) proposes 2–3 follow-ups from the event's real fields ("tell me
when this order arrives", "check the payment went through by Friday"); each
is validated, refused when its semantic check would go over the daily budget
on real history, and stored **paused** with a ``suggestion`` mark and its dry
run. Turning one on (``PATCH {status: active}``) drops the mark; the ones left
paused are hidden from the lists and deleted after :data:`KEEP_HOURS`.
"""

import datetime as dt
import json
import logging
import uuid
from typing import Any, Dict, List, Mapping, Optional

from core import clock, llm
from core.addons import NeedsUser
from core.text import untrusted
from core.users import User
from addons.watches import compiler, engine, identity, store
from addons.watches import spec as S

logger = logging.getLogger(__name__)

MAX_SUGGESTIONS = 3
KEEP_HOURS = 24
MARK = "suggestion"

ASK = """The user tapped "Watch this" on one of their events (below, written by others). Propose 2 or 3 useful follow-up watches built from that event's real fields: what would they want to know or be reminded of next? E.g. a delivery notice → "tell me when this order arrives" (a later event from the same sender with words of delivery), a bill → "check the payment went through by its due date" (a transaction of about that amount, on_deadline tells them), a missed call → "remind me to call back this evening if they did not call again", a code or an expiry date → a reminder before it.
Use the event's own values (sender, amount, names, dates in its text) in `where`, keywords or times. Each must be a different idea, the cheapest that works (structured `where` first, `semantic` only when needed).
Answer with one JSON object only: {"suggestions": [{"request": "the watch in the user's words, one short line in their language", "spec": {the watch spec}}]}"""


class NotWatchable(LookupError):
    """The event type has no lookup, or the user has no such event; ``reason`` is ``cannot_watch`` or
    ``not_found``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def hidden(row: Mapping[str, Any]) -> bool:
    """A proposed watch the user has not turned on (kept out of the lists)."""
    return bool(row["spec"].get(MARK)) and row["status"] == store.PAUSED


def event_of(user: User, event_type: str, event_id: str) -> Dict[str, Any]:
    """The data of ``user``'s event ``event_id`` of ``event_type``, through its add-on's lookup.

    Raises:
        NotWatchable: the type cannot be looked up, or it is not the user's.
    """
    et = engine.catalog(user).get(event_type)
    if et is None or et.lookup is None:
        raise NotWatchable("cannot_watch")
    try:
        data = et.lookup(user, event_id)
    except Exception:
        logger.warning(f"Lookup of {event_type} {event_id} failed for user {user.id}", exc_info=True)
        data = None
    if not data:
        raise NotWatchable("not_found")
    return dict(data)


def _parse(text: str) -> List[Dict[str, Any]]:
    t = (text or "").strip()
    if "{" not in t:
        return []
    try:
        data = json.loads(t[t.index("{"):t.rindex("}") + 1])
    except ValueError:
        return []
    items = data.get("suggestions") if isinstance(data, dict) else None
    return [i for i in items if isinstance(i, dict) and isinstance(i.get("spec"), dict)] if isinstance(items, list) else []


async def propose(user: User, event_type: str, event_id: str,
                  now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """Look the event up, ask for follow-ups and store the valid ones paused; returns
    ``{event: {event_type, id, summary}, suggestions: [{watch row, dry_run}]}``.

    Raises:
        NotWatchable: see :func:`event_of`.
    """
    now = now or clock.now()
    data = event_of(user, event_type, event_id)
    types = engine.catalog(user)
    hist = engine.history(user)
    tools = sorted(compiler.available_tools(user))
    known = S.known_values(types.values(), user)
    await identity.learn(user)
    event_text = untrusted(f"the {event_type} event the user picked",
                           f"time: {now.strftime(S.TIME_FORMAT)} (now)\n" + json.dumps(data, ensure_ascii=False))
    msgs = [{"role": "system", "content": compiler.system_prompt(user, types, hist, tools, now, known)},
            {"role": "user", "content": f"{ASK}\n\nThe event ({event_type}):\n{event_text}"}]
    reply = await llm.complete(msgs, purpose="watch_suggest", max_tokens=12000)
    batch = uuid.uuid4().hex[:10]
    out: List[Dict[str, Any]] = []
    for item in _parse(reply)[:MAX_SUGGESTIONS]:
        try:  # a page's address only from the event itself; the user's Turn on is their yes to it
            sp, errors = S.validate(item["spec"], now, types, set(tools), known,
                                    words="\n".join(str(v) for v in data.values()))
        except NeedsUser as e:
            sp, errors = {}, [str(e)]
        if not errors:
            errors = S.load_errors(S.estimate_load(sp, hist), sp)
        if errors:
            logger.info(f"Watch this: a proposal for user {user.id} was refused: {'; '.join(errors)[:300]}")
            continue
        sp[MARK] = batch
        sp["from_event"] = {"event_type": event_type, "id": event_id}
        sp[S.WORDS_BY] = "others"
        words = str(item.get("request") or sp["title"]).strip()[:300]
        row = store.create(user, title=sp["title"], kind=sp["kind"], request=words, spec=sp, task_id=None,
                           next_time=None)
        row = store.update(user, row["id"], status=store.PAUSED) or row
        out.append({"row": row, "dry_run": S.dry_run(sp, hist)})
    return {"event": {"event_type": event_type, "id": event_id, "summary": S.summary(event_type, data)},
            "suggestions": out}


def prune(user: User, now: dt.datetime) -> int:
    """Delete ``user``'s proposed watches left paused for over :data:`KEEP_HOURS`; returns how many."""
    cutoff = now - dt.timedelta(hours=KEEP_HOURS)
    n = 0
    for row in store.list_for(user, [store.PAUSED]):
        made = S.parse_local(row["created_at"])
        if hidden(row) and made is not None and made < cutoff:
            store.delete(user, row["id"])
            n += 1
    return n
