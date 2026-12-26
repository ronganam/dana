"""What Matters does in the background and gives the rest of Dana (docs/matters.md):

- events: new mail, WhatsApp messages from businesses, the phone's sorted notifications and SMS, analysed calls. Each
  only keeps the message in a queue when it may be about a matter (prefilter.py);
- jobs: ``read`` (each minute: what waits), ``look_over`` (every half hour: what is finished, late or does not add
  up), ``whole`` (daily: also what is far ahead, and what is old goes);
- ``still_true`` of its four kinds: the check again, on fresh data;
- Now: a card for each thing one tap mends (``matter:<flag>``: fix / fine).
"""

import datetime
from typing import Any, Dict, List

from core import cards, speak
from core.addons import Card, NowContext, minutes, registry
from core.addons.hooks import NEVER
from core.db import connection
from core.users import User
from core.text import norm_name
from addons.matters import store, work
from addons.matters.addon import addon
from addons.matters.checks import CANCEL_BY, EXPIRES, LATE, MISMATCH
from addons.matters.prefilter import CALL, GMAIL, NOT_MATTERS, PHONE, WHATSAPP, Incoming, business_address, business_sms

MAX_CARDS = 3
# Mail the user sent, and what Gmail itself sorts as advertising.
SENT, ADS = "SENT", {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS"}
# Mail apps: their notifications are the mail Gmail gives whole.
MAIL_APPS = {"com.google.android.gm", "com.microsoft.office.outlook", "com.samsung.android.email.provider"}


# --- Messages coming in ------------------------------------------------------------------------------

@addon.on("gmail.email.received")
async def mail_came(user: User, data: Dict[str, Any]) -> None:
    labels = {x.strip() for x in data["labels"].split(",")}
    if SENT in labels or not data["from_email"]:
        return
    work.offer(user, Incoming(
        GMAIL, data["message_id"], data["snippet"], data["from_name"] or data["from_email"], data["from_email"].lower(),
        data["subject"], to_key=data["thread_id"], reply_to=data["message_id"],
        service=business_address(data["from_email"]) or "CATEGORY_UPDATES" in labels, ad=bool(labels & ADS)))


@addon.on("whatsapp.message.received")
async def chat_came(user: User, data: Dict[str, Any]) -> None:
    if data["from_me"] or data["chat_kind"] != "person":
        return
    work.offer(user, Incoming(WHATSAPP, data["message_id"], data["text"], data["chat"] or data["sender"], data["chat_id"],
                              at=data["at"], to_key=data["chat_id"], reply_to=data["message_id"], service=data["business"]))


@addon.on("phone.notification.sorted")
async def notifications_came(user: User, data: Dict[str, Any]) -> None:
    has_mail = "gmail" in registry.active_addons(user)
    for n in data["items"]:
        if n["is_group"] or n["category"] in NOT_MATTERS or (has_mail and n["package"] in MAIL_APPS):
            continue
        who = n["sender"] or n["conversation"]
        # Without a sender it is the app's own notification: "Your parcel is waiting".
        text = n["text"] if who else f"{n['title']}\n{n['text']}"
        work.offer(user, Incoming(PHONE, n["id"], text, who or n["app"], f"{n['package']}:{who}", at=n["posted_at"],
                                  service=business_sms(who) if who else True, app=not who))


@addon.on("phone.call.ended")
async def call_came(user: User, data: Dict[str, Any]) -> None:
    if data["person_id"] or norm_name(data["person"]) in work.known_people(user):
        return
    text = "\n".join([data["title"], data["summary"], *(i["text"] for i in data["action_items"])])
    work.offer(user, Incoming(CALL, data["call_id"], text, data["person"], f"call:{norm_name(data['person'])}", service=True))


# --- Jobs --------------------------------------------------------------------------------------------

@addon.job(every=minutes(1), delay=40, timeout=300.0)
async def read(user: User) -> int:
    return await work.read_waiting(user)


@addon.job(every=minutes(30), delay=120, timeout=300.0)
async def look_over(user: User) -> None:
    await work.review_all(user)


@addon.job(daily="05:10", timeout=600.0)
async def whole(user: User) -> None:
    store.prune(user)
    await work.review(user, calendar=True, every_day=True)


# --- Whether what waited is still so --------------------------------------------------------------------

async def _still(user: User, key: str, data: Dict[str, Any]) -> bool:
    return await work.holds(user, key, str(data.get("matter") or ""))


for _name in (MISMATCH, CANCEL_BY, LATE, EXPIRES):
    addon.still_true(_name)(_still)


# --- Now ---------------------------------------------------------------------------------------------

@addon.now_cards(order=35)
def matter_cards(user: User, ctx: NowContext) -> List[Card]:
    """What one tap mends in the calendar. Nothing when the user asked never to hear of it."""
    found = [f for f in store.flags(user) if f["fix"] and (store.when(f["until_at"]) or cards.FAR) > ctx.now]
    if not found:
        return []
    with connection() as conn:
        levels = speak.levels(conn, user)
    out = []
    for f in sorted(found, key=lambda f: f["by_at"] or "9"):
        if levels.get(f"{store.ADDON}.{f['kind']}") == NEVER:
            continue
        by = store.when(f["by_at"])
        out.append(Card(f"matter:{f['id']}", "matter", "Matters", cards.clip(f["title"], 160), why=f["text"],
                        primary=cards.action("fix", f["fix"]["label"]), secondary=[cards.action("fine", "Leave it")],
                        schedulable=False, can_wait=by is None or by - ctx.now > datetime.timedelta(days=1),
                        ref={"type": "matter", "id": f["matter_id"]},
                        about=f"{store.ADDON}.{CANCEL_BY}" if f["kind"] == CANCEL_BY else ""))
    return out[:MAX_CARDS]


@addon.now_action("matter")
async def act(user: User, ref: str, action: str, args: Dict[str, Any], now: datetime.datetime) -> Dict[str, Any]:
    f = store.flag(user, ref)
    if f is None or f["state"] != store.CURRENT:
        raise cards.ActError("This is not so any more.", 409)
    if action == "fine":
        return cards.result("Dana leaves it as it is", work.leave(user, f))
    if action != "fix":
        raise cards.ActError("That is not a choice")
    try:
        said, undo_id = await work.fix(user, f)
    except work.NotSo as e:
        raise cards.ActError(str(e), 409) from None
    except ValueError as e:
        raise cards.ActError(str(e), 502) from None
    return cards.result(said, undo_id)
