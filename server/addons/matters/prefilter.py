"""Which messages are read at all (docs/matters.md, "What is read"): code only, before any model.

A matter comes from a business. :func:`left_out` says why a message is not read, or "" when it is: it must not be from
a person the user knows, an advertisement, a bank notice or a sign-in code; it must use the words of a booking, an
order, a refund, a visit…; and it must have a number or a day. A sender who may be a person (a chat, a name's own
mail address) must also speak as a business does ("your booking", "הזמנתך"), unless the sender is a business for
certain: WhatsApp names it one, an SMS has a name instead of a number, a mail came from a machine or an office.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Container

from core.text import norm_name
from core.text_guard import service_sender, verification
from addons.matters.records import normal, reference_key

GMAIL, WHATSAPP, PHONE, CALL = "gmail", "whatsapp", "phone", "call"


@dataclass(frozen=True)
class Incoming:
    """A message as it came. ``sender``: the name shown; ``sender_key``: what tells one sender from another (an
    address, a chat, an app and a name). ``service``: its kind of sender is a business for certain. ``ad``: the app
    it came through sorted it as advertising. ``to_key`` / ``reply_to``: where an answer would go ("" : nowhere)."""
    source: str
    ref: str
    text: str
    sender: str = ""
    sender_key: str = ""
    subject: str = ""
    at: str = ""
    to_key: str = ""
    reply_to: str = ""
    service: bool = False
    ad: bool = False

    @property
    def whole(self) -> str:
        return f"{self.subject}\n{self.text}" if self.subject else self.text


# Before a Hebrew word: the letters that may be joined to it; after it: nothing more.
_B, _E = r"(?<![א-ת])[והבלשמכ]{0,2}", r"(?![א-ת])"

_THINGS = r"order|booking|reservation|appointment|delivery|package|parcel|shipment|refund|invoice|quote|quotation|estimate|warranty|subscription|table|visit|stay|repair|installation"
_SERVICE = re.compile(
    rf"\b(?:your|the|this|an?|new) (?:\w+ )?(?:{_THINGS})\b|\b(?:{_THINGS}) ?(?:no\.?|number|id|#|:|confirm\w*|receiv\w*|ship\w*|cancel\w*|is|has|was|for|on|from|at|reminder|details|update)|"
    r"\bout for delivery\b|\bhas (?:been )?(?:shipped|delivered|dispatched)\b|\btracking\b|\b(?:technician|installer|engineer|courier)\b|\bfree cancellation\b|\bcancel (?:free|by|before)\b|"
    r"\b(?:auto-?)?renew(?:s|al|ed)?\b|\bexpir(?:es?|y|ation)\b|\bvalid (?:until|through)\b|\bwarranty\b|\brefund\w*\b|\bcheck-?in\b|\bcancell?ed\b|\binvoice\b|"
    rf"{_B}(?:הזמנה|הזמנת|הזמנתך|הזמנתכם|הזמנות|תור|תורך|תורים|התור|פגישה|פגישתך|משלוח|משלוחים|חבילה|חבילתך|החבילה|החזר|החזר כספי|זיכוי|חשבונית|חשבוניתך|הצעת מחיר|הצעת המחיר|"
    rf"ביקור|טכנאי|הטכנאי|מתקין|שליח|השליח|התקנה|נקבע לך|נקבע לכם|נקבעה לך|אישור הגעה|ביטול חינם|ביטול ללא עלות|חידוש|יחודש|תתחדש|יתחדש|תוקף|תוקפו|תוקפה|אחריות|האחריות|נמסר|נמסרה|מספר מעקב|בוטל|בוטלה|"
    rf"נדחה|נדחתה|הועבר|הוקדם){_E}", re.I)
# How a business speaks to a customer: what tells it from a friend with the same words.
_ADDRESSED = re.compile(
    rf"\byour (?:\w+ )?(?:{_THINGS})\b|\bthank you for (?:your|booking|choosing|ordering)\b|\bdear (?:customer|guest|client|\w+)\b|\bour (?:technician|courier|team|driver)\b|"
    rf"{_B}(?:הזמנתך|הזמנתכם|הזמנה שלך|הזמנה שלכם|הזמנת אצלנו|שהזמנת|תורך|תור שלך|נקבע לך|נקבע לכם|נקבעה לך|פגישתך|פגישה שלך|חבילתך|חבילה שלך|משלוח שלך|משלוח מספר|הזמנה מספר|מספר הזמנה|"
    rf"חשבונית שלך|חשבונית מספר|מצורפת חשבונית|מצורפת הצעת|הצעת המחיר|החזר שלך|זיכוי שלך|זוכית|טכנאי שלנו|השליח שלנו|נציג שלנו|לקוח יקר|לקוחה יקרה|לקוחות יקרים|לקוח/ה יקר/ה|תודה שבחרת|תודה שקנית){_E}", re.I)
_NUMBERED = re.compile(
    r"(?:order|booking|reservation|confirmation|invoice|quote|tracking|reference|ref|appointment|shipment|הזמנה|הזמנתך|אישור|חשבונית|משלוח|אסמכתא|מעקב|הצעה|הצעת מחיר|קריאה)"
    r"(?: ?(?:no|number|id|code|מספר|מס'|מס|קבלה))?[\s.:#-]{1,4}[#(]?[a-z]{0,4}-?\d[\w-]{2,}", re.I)
_AD = re.compile(
    rf"\d ?% ?(?:off|הנחה)|\b(?:sale|discount|coupon|promo(?:tion)?|deals?|special offer|limited time|shop now|buy now|book now|order now|newsletter|gift card|save up to|last chance)\b|"
    rf"{_B}(?:פרסומת|מבצע|מבצעים|הנחה|הנחות|קופון|קופונים|הטבה|הטבות|בלעדי|קנו|הזמינו עכשיו|להזמנות|מתנה|ניוזלטר|סייל){_E}|1\+1", re.I)
_MARKED_AD = re.compile(r"^\W*(?:פרסומת|advert(?:isement)?|\[ad\])", re.I)
_BANK = re.compile(
    rf"\bcard ending\b|\byour (?:credit |debit )?card\b|\baccount balance\b|\bdirect debit\b|\bwire transfer\b|\bstatement is ready\b|"
    rf"{_B}(?:כרטיסך|כרטיס האשראי|כרטיס אשראי|כרטיס המסתיים|כרטיסך המסתיים|בוצעה עסקה|עסקה|חשבונך|חשבון הבנק|יתרה|יתרת|עו\"ש|הוראת קבע|העברה בנקאית|דף פירוט){_E}", re.I)
_CODE = re.compile(r"\b(?:verification|security|log-?in|sign-?in|one[- ]time|access|authentication) (?:code|password|pin)\b|\botp\b|"
                   r"קוד (?:ה?אימות|ה?כניסה|ה?זיהוי|ה?גישה|חד[- ]פעמי)|סיסמה חד[- ]פעמית", re.I)
_WHEN = re.compile(rf"\d|\b(?:today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b|{_B}(?:יום|מחר|מחרתיים|ערב){_E}", re.I)
# Addresses anybody may have: such a sender may be a person.
_PERSONAL = frozenset("""gmail.com googlemail.com outlook.com hotmail.com live.com msn.com yahoo.com ymail.com icloud.com me.com mac.com
aol.com proton.me protonmail.com gmx.com gmx.net walla.com walla.co.il bezeqint.net netvision.net.il 012.net.il zahav.net.il""".split())
_NO_REPLY = re.compile(r"no[-_.]?reply|do[-_.]?not[-_.]?reply|donotreply|mailer-daemon|notifications?@|bounce", re.I)
_OFFICE = re.compile(r"(?:info|orders?|bookings?|reservations?|support|service|services|help|hello|contact|office|sales|billing|invoices?|"
                     r"accounts?|shop|store|customers?|customer[-_.]?\w+|appointments?|clinic|delivery|shipping|tracking|returns?|refunds?|"
                     r"team|mail|updates?|tickets?|receipts?|confirm\w*|auto\w*)(?:[-_.+]\w+)*\d*$")
# How the phone's sorting names what is never a matter.
NOT_MATTERS = frozenset({"promotion", "social_media", "news", "smart_home", "device_system", "security"})


def unanswerable(address: str) -> bool:
    """Whether mail to ``address`` reaches nobody."""
    return _NO_REPLY.search(address or "") is not None


def business_address(address: str) -> bool:
    """Whether mail from ``address`` is a business's for certain: a machine's, or an office's at a domain of its own
    (``orders@``). A name at a company's domain may be a colleague."""
    local, _, host = str(address or "").lower().rpartition("@")
    return bool(host) and (unanswerable(address) or host not in _PERSONAL and _OFFICE.match(local) is not None)


def business_sms(sender: str) -> bool:
    """Whether an SMS sender is a name or a short code, as only services have."""
    return service_sender(sender)


# Said of a mail's first words, these may not be so of all of it.
UNSURE = frozenset({"empty", "not about a booking, an order or the like", "not how a business writes", "no number and no day"})


def left_out(m: Incoming, known: Container[str]) -> str:
    """Why ``m`` is not read ("" when it is). ``known``: the names of people the user knows (``norm_name``)."""
    text = normal(m.whole)
    if len(text) < 12:
        return "empty"
    if _CODE.search(text) or verification(m.whole):
        return "a sign-in code"
    if not m.sender_key or not m.service and norm_name(m.sender) in known:
        return "from a person"
    numbered = _NUMBERED.search(text) is not None
    if _MARKED_AD.search(normal(m.subject)) or _MARKED_AD.search(normal(m.text)):
        return "an advertisement"
    if (m.ad or _AD.search(text)) and not numbered:
        return "an advertisement"
    if _BANK.search(text) and not numbered:
        return "a bank notice"
    if not _SERVICE.search(text):
        return "not about a booking, an order or the like"
    if not m.service and not numbered and not _ADDRESSED.search(text):
        return "not how a business writes"
    if not _WHEN.search(text):
        return "no number and no day"
    return ""


def fingerprint(m: Incoming) -> str:
    """What tells a copy of a message, without keeping it: ``<its start>:<all of it>``, both hashed. Two apps give the
    same start though one of them cut the rest (the phone shows the beginning of a chat's long message). "" when it
    is too short to tell."""
    text = reference_key(normal(m.text))
    return f"{_hash(text[:60])}:{_hash(text)}" if len(text) >= 25 else ""


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]
