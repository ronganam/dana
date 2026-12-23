"""Writing to the business a matter came from (docs/matters.md, "Write to them"): who, a draft, and the sending.

The recipient is always the sender the matter began with, kept by the server: a message of anybody else that joined the
matter is never answered. The page shows where the text goes, and its Send carries an id of that (:attr:`Target.pin`),
which can only match: when it is not what would be sent to now, nothing is. Only a tap on "Send" sends."""
from __future__ import annotations

import datetime
import hashlib
import logging
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence

from core import clock
from core.addons import Draft, DraftAsk, MaybeSent, helpers, registry
from core.addons.hooks import Hook
from core.users import User
from addons.matters import checks, records, store
from addons.matters.moments import Moment
from addons.matters.prefilter import GMAIL, WHATSAPP
from addons.matters.records import Matter

logger = logging.getLogger(__name__)

TEXT_MAX = 2000
TWICE = datetime.timedelta(minutes=30)
CHANNELS = {GMAIL: "mail", WHATSAPP: "WhatsApp"}
NUMBERED = ("c.us", "s.whatsapp.net")     # WhatsApp chats whose id is the number


class NotRead(Exception):
    """Where an answer goes could not be read now."""


class NotShown(Exception):
    """What was on the screen is not what would be answered now; nothing was sent."""


@dataclass(frozen=True)
class Target:
    """Where a message to the business goes. ``to``: its name; ``address``: the mail address or number itself, "" when the
    channel shows none; ``way``: "mail"."""
    source: str
    to: str
    to_key: str
    reply_to: str
    address: str

    @property
    def way(self) -> str:
        return CHANNELS[self.source]

    @property
    def pin(self) -> str:
        """What tells this recipient, and the message answered, from any other."""
        return hashlib.sha256("\n".join((self.source, self.to_key, self.reply_to, self.address.lower())).encode()).hexdigest()[:16]


async def target(user: User, matter_id: str) -> Optional[Target]:
    """The latest message of the sender the matter began with, when it can be answered; else None.

    Raises:
        NotRead: the mail could not be read now.
    """
    s = next((s for s in store.sources(user, matter_id) if s["own"]), None)
    if s is None or s["source"] not in CHANNELS or not s["to_key"] or _sender(user, s["source"]) is None:
        return None
    if s["source"] == WHATSAPP:
        number, _, kind = s["to_key"].partition("@")
        address = f"+{number}" if kind in NUMBERED and number.isdigit() else ""
    else:
        hook = registry.provider("answer_address", user)
        try:
            address = await hook.func(user, s["reply_to"]) if hook is not None else ""
        except Exception as e:
            logger.info(f"Matters: no address to answer for user {user.id}: {type(e).__name__}: {e}")
            raise NotRead() from None
        if not address:
            return None
    # A chat without a number: the name is only what they call themselves, unless the user saved it.
    known = next((h.func(user, s["to_key"])["own"] for h in registry.providers("chat_contact", user)
                  if registry.source_of(h) == s["source"]), "") if not address else ""
    name = helpers.shown_as(known, s["sender"]) if not address else s["sender"] or s["sender_key"]
    return Target(s["source"], name, s["to_key"], s["reply_to"], address)


def _sender(user: User, source: str) -> Optional[Hook]:
    return next((h for h in registry.providers("send_text", user) if registry.source_of(h) == source), None)


def intent(m: Matter, names: Sequence[str]) -> str:
    """What the message should say, from what does not add up (``names``: the checks that found something)."""
    if checks.LATE in names:
        return ("Ask politely when the refund will arrive" if m.type == "refund" else "Ask politely where the delivery is and when it arrives") \
            + ", since the time they gave has passed"
    if "charged_twice" in names:
        return "Say that the same amount was charged twice, and ask them to check and give one of them back"
    if "over_quote" in names:
        return "Say that the invoice is higher than their quote, and ask why"
    if "twice" in names:
        return "Say that there seem to be two bookings for the same time, and ask them to cancel one of them"
    return "Ask them politely about the state of this"


def facts(m: Matter, now: datetime.datetime) -> List[str]:
    rows = [f"It is about: {records.label(m.type, m.party)}" + (f" ({m.what})" if m.what else "")]
    if m.reference:
        rows.append(f"Its number: {m.reference}")
    if m.amount:
        rows.append(f"Amount: {checks.money(m.amount, m.currency)}")
    if m.starts_at:
        rows.append(f"When: {m.starts_at.words(now)}")
    if m.due_at:
        rows.append(f"Promised by: {m.due_at.words(now)}")
    if m.first:
        rows.append(f"First message about it: {Moment(m.first.astimezone(clock.get_timezone()).date()).words(now)}")
    return rows


def plain(m: Matter, names: Sequence[str]) -> str:
    """A text for when none could be drafted: short, in the language the business wrote."""
    hebrew = re.search("[א-ת]", m.evidence or m.party) is not None
    number = f" {m.reference}" if m.reference else ""
    if hebrew:
        about = {"refund": "ההחזר", "order": "ההזמנה", "delivery": "המשלוח", "invoice": "החשבונית", "quote": "הצעת המחיר",
                 "visit": "הביקור", "appointment": "התור"}.get(m.type, "ההזמנה")
        if checks.LATE in names:
            return f"היי, מה קורה עם {about}{number}? המועד שנמסר כבר עבר. תודה"
        if "charged_twice" in names:
            return f"היי, נראה שבוצע חיוב כפול עבור {about}{number}. אפשר לבדוק? תודה"
        return f"היי, יש לי שאלה לגבי {about}{number}. תודה"
    about = f"the {records.TYPES[m.type][0].lower()}{number}"
    if checks.LATE in names:
        return f"Hi, could you tell me what is happening with {about}? The time you gave has passed. Thanks"
    if "charged_twice" in names:
        return f"Hi, it looks like I was charged twice for {about}. Could you check? Thanks"
    return f"Hi, I have a question about {about}. Thanks"


async def draft(user: User, m: Matter, to: Optional[Target], names: Sequence[str]) -> Optional[Draft]:
    """A text in the user's own words, or None when none could be written."""
    hook = registry.provider("write_as_user", user)
    if hook is None:
        return None
    ask = DraftAsk(to.source if to else GMAIL, to.to if to else m.party, to.to_key if to else "", intent(m, names),
                   ((m.party, m.evidence),) if m.evidence else (), facts=tuple(facts(m, clock.now())))
    try:
        return await hook.func(user, ask)
    except Exception as e:
        logger.warning(f"Matters: no draft for user {user.id}: {type(e).__name__}: {e}")
        return None


async def send(user: User, matter_id: str, text: str, shown: str, draft_id: str = "") -> Target:
    """Send ``text`` where the matter came from, once. ``shown``: the :attr:`Target.pin` of what was on the screen.

    Raises:
        NotShown: that is not where it would go now.
        MaybeSent: nobody knows whether it was sent (plain words); the same words are not sent again for half an hour.
        ValueError: it was not sent (plain words).
    """
    text = text.strip()
    if not text:
        raise ValueError("Write something first.")
    if len(text) > TEXT_MAX:
        raise ValueError(f"That is too long: {TEXT_MAX} characters at most.")
    try:
        e, to = store.entry(user, matter_id), await target(user, matter_id)
    except NotRead:
        raise ValueError("Your mail can't be read now, so nothing was sent. Try again in a minute.") from None
    hook = _sender(user, to.source) if to is not None else None
    if e is None or to is None or hook is None:
        raise ValueError("Dana can't send there. Copy the text and send it yourself.")
    if shown != to.pin:
        raise NotShown()
    words = hashlib.sha256(text.encode()).hexdigest()
    if not store.claim_send(user, matter_id, words, clock.now() - TWICE):
        raise ValueError("You just sent them this, or it may have been sent. Look there first.")
    try:
        await hook.func(user, to.to_key, text, reply_to=to.reply_to)
    except MaybeSent:
        raise
    except ValueError:
        store.not_sent(user, matter_id, words, e.wrote_at)
        raise
    except Exception as err:
        logger.warning(f"Matters: what became of a message of user {user.id} is not known: {type(err).__name__}: {err}")
        raise MaybeSent("It may have been sent. Look there first.") from None
    learned = registry.provider("draft_sent", user)
    if draft_id and learned is not None:
        try:
            learned.func(user, draft_id, text)
        except Exception as err:
            logger.warning(f"Matters: a sent draft was not noted: {type(err).__name__}: {err}")
    return to
