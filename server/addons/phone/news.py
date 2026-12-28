"""What Dana reads of the phone when she goes over everything (docs/looks.md): the notifications that matter, by
conversation; calls; and who waits for the user, or the user for them. An app that an add-on of its own reads in full
(WhatsApp, Telegram, Gmail) is left to it."""

import datetime
from typing import Any, Dict, List, Optional, Tuple

from core import cards, clock
from core.addons import News, NewsContext, store as addon_store
from core.addons.helpers import ago, at_most, fmt_date, parse_time
from core.db import connection
from core.users import User
from addons.phone import draft_block, suggestions
from addons.phone.addon import addon
from addons.phone.calls import store as calls
from addons.phone.calls.chat import suggestion_line
from addons.phone.notifications import store, whatsapp

# The add-on that reads an app's messages itself → the app's packages.
READ_ELSEWHERE = {"whatsapp": whatsapp.PACKAGES, "telegram_account": ("org.telegram.messenger", "org.telegram.messenger.web"),
                  "gmail": ("com.google.android.gm",)}
# Kinds of a notification from no person that can still matter; the rest only when it needs the user.
MATTER = ("personal_message", "work", "delivery", "money")
LIKELY = 0.5                                                        # a signal is how likely it is
CONVERSATIONS, LOOPS_MOST, SUGGESTIONS = 30, 28, 10


@addon.news(rank=25)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    waiting = [s for s in suggestions.list_suggestions(user, "pending", limit=SUGGESTIONS + 1)]
    return News(_calls(user, ctx) + _notifications(user, ctx),
                at_most(_loops(user, ctx.now), LOOPS_MOST, "the page What's open")
                + at_most([_suggestion(s) for s in waiting], SUGGESTIONS, "list_call_suggestions"))


# --- Notifications ----------------------------------------------------------------------------------

def _notifications(user: User, ctx: NewsContext) -> List[str]:
    skipped = {p for name, packages in READ_ELSEWHERE.items() if addon_store.get(user, name) is not None for p in packages}
    talks: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for n in store.list_notifications(user, status="all", since=ctx.since.astimezone(clock.get_timezone()).isoformat(timespec="seconds"),
                                      limit=500, with_suggestions=False):
        if n["package"] not in skipped and _matters(n):
            talks.setdefault((n["package"], n["conversation"] or n["sender"] or n["title"] or ""), []).append(n)
    return at_most([_talk(t, ctx.now) for t in talks.values()], CONVERSATIONS, "search_notifications, list_notifications")


def _matters(n: Dict[str, Any]) -> bool:
    signals = n["signals"] or {}
    if n["bucket"] == "dismiss" or (signals.get("promotional") or 0) >= LIKELY:      # sorted as noise, or muted by a rule of the user's
        return False
    return n["bucket"] == "needs_you" or (signals.get("from_person") or 0) >= LIKELY or n["category"] in MATTER


def _talk(notes: List[Dict[str, Any]], now: datetime.datetime) -> str:
    last = notes[0]                                                 # newest first
    who = last["conversation"] or last["sender"] or last["title"] or ""
    said = last["text"] or last["title"] or ""
    if last["is_group"] and last["sender"] and last["sender"] != who:
        said = f"{last['sender']}: {said}"
    elif last["title"] and last["title"] not in (who, last["text"]):
        said = f"{last['title']}: {said}"
    bits = [last["app_name"] or last["package"], _at(last["posted_at"], now)]
    if last["is_group"]:
        bits.append("group")
    if len(notes) > 1:
        bits.append(f"{len(notes)} messages, the last")
    state = ("still on the phone" if last["on_phone"] else "the user opened it" if last["removed_reason"] == "opened"
             else "the user swiped it away" if last["removed_reason"] == "swiped" else "no longer on the phone")
    task = ". A reminder was made of it" if last.get("task") else ""
    return (f"{who} ({', '.join(b for b in bits if b)}): {cards.clip(said, 300)} ({state}"
            f"{', needs the user' if last['bucket'] == 'needs_you' else ''}){task} [notification_ids {last['id']}]")


def _at(value: Any, now: datetime.datetime) -> str:
    at = cards.parse_local(value)
    if at is None:
        return ""
    at = at.astimezone(now.tzinfo)
    return f"{at:%H:%M}" if at.date() == now.date() else f"{at:%a} {at.day} {at:%b} {at:%H:%M}"


# --- Calls ------------------------------------------------------------------------------------------

def _calls(user: User, ctx: NewsContext) -> List[str]:
    out = []
    for row in calls.list_rows(user):
        at = calls.parse_call_time(row["call_timestamp"])
        if at is None or row["status"] == "duplicate":
            continue
        if at < ctx.since:
            break                                                   # newest first
        found = cards.loads(row["analysis"], {}) or {}
        todo = "; ".join(f"{i.get('text')}" + (" (theirs to do)" if i.get("owner") == "them" else "")
                         for i in found.get("action_items") or [] if i.get("text"))
        said = cards.clip(row["summary"] or row["title"] or "not transcribed yet", 260)
        out.append(f"Call with {calls.contact_of(row)}, {_at(at.isoformat(), ctx.now)}: {said}"
                   + (f" Agreed or to do: {cards.clip(todo, 200)}." if todo else "") + f" [call_id {row['id']}]")
    return out[:15]


# --- What is open ------------------------------------------------------------------------------------

def _loops(user: User, now: datetime.datetime) -> List[str]:
    utc = now.astimezone(datetime.timezone.utc).isoformat()
    with connection() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM phone_loops WHERE user_id = ? AND state = 'open' AND show_at <= ? ORDER BY direction, opened_at DESC",
            (user.id, utc))]
    rows.sort(key=lambda r: (r["direction"] != "waiting_on_me", r["deadline"] or "9"))
    return [_loop(r, now) for r in rows]


def _loop(r: Dict[str, Any], now: datetime.datetime) -> str:
    mine = r["direction"] == "waiting_on_me"
    bits = [f"{r['who'] or 'Someone'} waits for the user" if mine else f"The user waits for {r['who'] or 'someone'}",
            r["app"], f"since {ago(parse_time(r['opened_at']), now)}"]
    if r["deadline"]:
        bits.append(f"by {fmt_date(r['deadline'])}")
    if int(r["count"] or 1) > 1:
        bits.append(f"{r['count']} messages")
    said = cards.clip(r["title"], 160) + (f": {cards.clip(r['detail'], 200)}" if r["detail"] and r["detail"] != r["title"] else "")
    more = " (AN ANSWER IS READY for the user to send)" if draft_block.ready(r) else ""
    more += " (it may be settled already)" if r["proposal"] else ""
    return f"{', '.join(b for b in bits if b)}: {said}{more}{_where(r)}"


def _where(r: Dict[str, Any]) -> str:
    """The id its app's own reading tool takes."""
    if r["channel"] == "gmail" and r["message_id"]:
        return f" [message_id {r['message_id']}]"
    if r["channel"] in ("whatsapp", "telegram") and r["chat_id"]:
        return f" [{'chat_id' if r['channel'] == 'whatsapp' else 'chat'} {r['chat_id']}]"
    return f" [call_id {r['source_id']}]" if r["source"] == "call" and r["source_id"] else ""


def _suggestion(s: Dict[str, Any]) -> str:
    call, note = s.get("call") or {}, s.get("notification") or {}
    source = f"a call with {call.get('contact')}" if call else f"a message of {note.get('sender') or note.get('app_name')}" if note else ""
    return f"Suggested, not answered: {suggestion_line(s)}" + (f", from {source}" if source else "") + f" [suggestion_id {s['id']}]"
