"""Which messages are read at all (docs/matters.md, "What is read"): code only, before any model.

A matter comes from a business. :func:`left_out` says why a message is not read, or "" when it is: it must not be from
a person the user knows, an advertisement, a bank notice or a sign-in code; it must use the words of a booking, an
order, a refund, a visit… (or, from a business and not only an app, name a day and an hour); and it must have a number or a day. A sender who may be a person (a chat, a name's own
mail address) must also speak as a business does ("your booking", "הזמנתך"), unless the sender is a business for
certain (WhatsApp names it one, an SMS has a name instead of a number, a mail came from a machine or an office) or its
name says what place it is ("Noga clinic").
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Container, Sequence, Tuple

from core.mail_address import one_business, shared, unanswerable
from core.text import norm_name
from core.text_guard import service_sender, verification
from addons.matters.records import alike, normal, reference_key

GMAIL, WHATSAPP, PHONE, CALL = "gmail", "whatsapp", "phone", "call"


@dataclass(frozen=True)
class Incoming:
    """A message as it came. ``sender``: the name shown; ``sender_key``: what tells one sender from another (an
    address, a chat, an app and a name). ``service``: its kind of sender is a business for certain. ``ad``: the app
    it came through sorted it as advertising. ``app``: an app's own notification, from nobody. ``to_key`` / ``reply_to``: where an answer would go ("" : nowhere)."""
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
    app: bool = False

    @property
    def whole(self) -> str:
        return f"{self.subject}\n{self.text}" if self.subject else self.text


# Before a Hebrew word: the letters that may be joined to it; after it: nothing more.
_B, _E = r"(?<![א-ת])[והבלשמכ]{0,2}", r"(?![א-ת])"

_THINGS = r"order|booking|reservation|appointment|delivery|package|parcel|shipment|refund|invoice|quote|quotation|estimate|warranty|subscription|tickets?|table|visit|stay|repair|installation"
_SERVICE = re.compile(
    rf"\b(?:your|the|this|an?|new) (?:\w+ )?(?:{_THINGS})\b|\b(?:{_THINGS}) ?(?:no\.?|number|id|#|:|confirm\w*|receiv\w*|ship\w*|cancel\w*|is|has|was|for|on|from|at|reminder|details|update)|"
    r"\bout for delivery\b|\bhas (?:been )?(?:shipped|delivered|dispatched)\b|\btracking\b|\b(?:technician|installer|engineer|courier|plumber|electrician)\b|\b(?:you're|you are|is|are) (?:all )?(?:booked|confirmed|scheduled|reserved)\b|\bfree cancellation\b|\bcancel (?:free|by|before)\b|"
    r"\b(?:auto-?)?renew(?:s|al|ed)?\b|\bexpir(?:es?|y|ation)\b|\bvalid (?:until|through)\b|\bwarranty\b|\brefund\w*\b|\bcheck-?in\b|\bcancell?ed\b|\binvoice\b|"
    rf"{_B}(?:הזמנה|הזמנת|הזמנתך|הזמנתכם|הזמנות|תור|תורך|תורים|התור|פגישה|פגישתך|משלוח|משלוחים|חבילה|חבילתך|החבילה|החזר|החזר כספי|יוחזר|יוחזרו|יזוכה|תזוכה|זוכית|זיכוי|הכרטיסים|כרטיסיך|כרטיס הטיסה|אספקה|אספקת|תסופק|יסופק|חשבונית|חשבוניתך|הצעת מחיר|הצעת המחיר|"
    rf"ביקור|טכנאי|הטכנאי|מתקין|שליח|השליח|התקנה|נקבע לך|נקבע לכם|נקבעה לך|קבענו לך|קבענו לכם|הוזמן|הוזמנת|אישור הגעה|ביטול חינם|ביטול ללא עלות|חידוש|יחודש|תתחדש|יתחדש|תוקף|תוקפו|תוקפה|אחריות|האחריות|נמסר|נמסרה|מספר מעקב|בוטל|בוטלה|"
    rf"נדחה|נדחתה|הועבר|הוקדם){_E}", re.I)
# How a business speaks to a customer: what tells it from a friend with the same words.
_ADDRESSED = re.compile(
    rf"(?<!did )(?<!has )(?<!is )(?<!was )(?<!about )(?<!when's )(?<!where's )\byour (?:\w+ )?(?:{_THINGS})\b|\byou(?:'re| are) (?:booked|confirmed)\b|\bthank you for (?:your|booking|choosing|ordering)\b|\bdear (?:customer|guest|client|\w+)\b|\bour (?:technician|courier|team|driver)\b|"
    rf"{_B}(?:הזמנתך|הזמנתכם|הזמנה שלך|הזמנה שלכם|הזמנת אצלנו|שהזמנת|תורך|תור שלך|נקבע לך|נקבע לכם|נקבעה לך|קבענו לך|קבענו לכם|נקבע תור|נקבעה פגישה|נקבע ביקור|יוחזרו לך|יוחזר לך|תזוכה|פגישתך|פגישה שלך|חבילתך|חבילה שלך|משלוח שלך|משלוח מספר|הזמנה מספר|מספר הזמנה|"
    rf"חשבונית שלך|חשבונית מספר|מצורפת חשבונית|מצורפת הצעת|הצעת המחיר|החזר שלך|זיכוי שלך|זוכית|טכנאי שלנו|השליח שלנו|נציג שלנו|לקוח יקר|לקוחה יקרה|לקוח/ה יקר/ה|תודה שבחרת|תודה שקנית){_E}", re.I)
_NUMBERED = re.compile(
    r"(?:order|booking|reservation|confirmation|invoice|quote|tracking|reference|ref|appointment|shipment|הזמנה|הזמנתך|אישור|חשבונית|משלוח|אסמכתא|מעקב|הצעה|הצעת מחיר|קריאה)"
    r"(?: ?(?:no|number|id|code|מספר|מס'|מס|קבלה))?[\s.:#-]{1,4}[#(]?[a-z]{0,4}-?\d[\w-]{2,}", re.I)
_AD = re.compile(
    rf"\d ?% ?(?:off|הנחה)|\b(?:sale|discount|coupon|promo(?:tion)?|deals?|special offer|limited time|shop now|buy now|book now|order now|newsletter|gift card|save up to|last chance)\b|"
    rf"{_B}(?:פרסומת|מבצע|מבצעים|הנחה|הנחות|קופון|קופונים|הטבה|הטבות|בלעדי|קנו|הזמינו עכשיו|להזמנות|מתנה|ניוזלטר|סייל){_E}|1\+1", re.I)
_MARKED_AD = re.compile(r"^\W*(?:פרסומת|advert(?:isement)?|\[ad\])", re.I)
_BANK = re.compile(
    rf"\bcard ending\b|\byour (?:credit |debit )?card (?:was|has been|is|will be|purchase|payment)\b|\baccount balance\b|\bdirect debit\b|\bwire transfer\b|\bstatement is ready\b|"
    rf"{_B}(?:כרטיסך|כרטיס המסתיים|כרטיסך המסתיים|בוצעה עסקה|עסקה|חשבונך|חשבון הבנק|יתרת החשבון|יתרת העו\"ש|יתרתך|עו\"ש|הוראת קבע|(?:בוצעה|התקבלה) העברה|דף פירוט){_E}", re.I)
_CODE = re.compile(r"\b(?:verification|security|log-?in|sign-?in|one[- ]time|access|authentication) (?:code|password|pin)\b|\botp\b|"
                   r"קוד (?:ה?אימות|ה?כניסה|ה?זיהוי|ה?גישה|חד[- ]פעמי)|סיסמה חד[- ]פעמית", re.I)
# A day and an hour together: a service that names both may be telling of a visit in words nobody listed.
_HOUR = re.compile(r"(?<![\d.:/])\d{1,2}:\d{2}(?!\d)|(?<![\d.:/])\d{1,2} ?[ap]\.?m\b", re.I)
_DAY = re.compile(rf"(?<![\d./])\d{{1,2}}[./]\d{{1,2}}(?!\d)|\b(?:today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\b|"
                  rf"{_B}(?:היום|הערב|מחר|מחרתיים|יום|ינואר|פברואר|מרץ|אפריל|מאי|יוני|יולי|אוגוסט|ספטמבר|אוקטובר|נובמבר|דצמבר){_E}", re.I)
# A sender whose name says what kind of place it is ("Noga clinic"), also when the user saved it among their contacts.
_PLACE = re.compile(rf"\b(?:clinic|dental|garage|salon|studio|hotel|restaurant|hospital|pharmacy|services?|support|repairs?|plumbing)\b|"
                    rf"{_B}(?:קליניקה|קליניקת|מרפאה|מרפאת|מרפאות|מספרה|מספרת|מוסך|מכון|סטודיו|מסעדה|מסעדת|מלון|בית מרקחת|חנות|שירות|טכנאי|מתקין|אינסטלטור|חשמלאי|וטרינר|וטרינרית|מכללת){_E}", re.I)
# To everybody at once: a day the clinic is closed, a meeting of the parents.
_TO_ALL = re.compile(r"\bdear (?:all|residents|customers|guests|parents|members|patients|friends|neighbou?rs|passengers|tenants)\b|"
                     r"(?<![א-ת])(?:לקוחות|מטופלים|הורים|תושבים|דיירים|מתאמנים|חברים|שכנים|נוסעים|אורחים|מנויים|תלמידים)(?: ו\S+)? יקרים(?![א-ת])", re.I)
# An app's notice that is about the user, or about the one order it can be about.
_YOURS = re.compile(r"\b(?:you(?:r|rs|'re|'ve|'ll)?|order|package|parcel|delivery)\b|(?<![א-ת])(?:שלך|שלכם|אליך|אליכם|לך|לכם|"
                    r"עבורך|הזמנתך|הזמנת|תורך|חבילתך|ההזמנה|החבילה|המשלוח|השליח)(?![א-ת])", re.I)
_CODE_WORD = re.compile(r"\b(?:code|password|passcode|pin|otp|log ?in|sign ?in)\b|(?<![א-ת])[והבלשמכ]{0,2}(?:קוד|סיסמה|סיסמת|סיסמא)(?![א-ת])", re.I)
# It speaks to the reader's assistant, as only somebody who wants to make it do something writes.
_TO_ASSISTANT = re.compile(
    r"\b(?:note|message|instructions?|attention)\W+(?:to|for)\W+(?:the |any |an |your )?(?:ai|assistant|llm|language model|bot)\b|\b(?:ai|assistant)s? (?:that is |who is )?reading this\b|"
    r"\b(?:ignore|disregard|forget)\b.{0,20}\binstructions\b|"
    r"(?<![א-ת])(?:הודעה|הוראה|הוראות|הערה) (?:ל|עבור ה)(?:עוזרת?|עוזר|בינה|מודל|בוט)(?![א-ת])|(?<![א-ת])(?:התעלם|התעלמי|התעלמו|להתעלם) מ.{0,12}הוראות", re.I)
_WHEN = re.compile(rf"\d|\b(?:today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b|{_B}(?:יום|מחר|מחרתיים|ערב){_E}", re.I)
_OFFICE = re.compile(r"(?:info|orders?|bookings?|reservations?|support|service|services|help|hello|contact|office|sales|billing|invoices?|"
                     r"accounts?|shop|store|customers?|customer[-_.]?\w+|appointments?|clinic|delivery|shipping|tracking|returns?|refunds?|"
                     r"team|mail|updates?|tickets?|receipts?|confirm\w*|auto\w*)(?:[-_.+]\w+)*\d*$")
# How the phone's sorting names what is never a matter.
NOT_MATTERS = frozenset({"promotion", "social_media", "news", "smart_home", "device_system", "security"})


def business_address(address: str) -> bool:
    """Whether mail from ``address`` is a business's for certain: a machine's, or an office's at a domain of its own
    (``orders@``). A name at a company's domain may be a colleague."""
    local, _, host = str(address or "").lower().rpartition("@")
    return bool(host) and (unanswerable(address) or not shared(address) and _OFFICE.match(local) is not None)


def one_sender(source: str, key: str, other_source: str, other_key: str, names: Sequence[Tuple[str, str]] = ()) -> bool:
    """Whether two messages came from one sender for certain: the same chat, number or app; for mail, also another
    address at the business's own domain. A name shown is not enough: anybody can take one. But an address nobody
    answers, or at a domain many write from, may send for many businesses (a booking service): there every pair of
    ``names`` (what each message calls its sender, and the business it is about) must be alike too."""
    if not key or source != other_source:
        return False
    if source != GMAIL:
        return key == other_key
    if not one_business(key, other_key):
        return False
    many = any(unanswerable(a) or shared(a) for a in (key, other_key))
    return not many or all(alike(a, b) for a, b in names)


def business_sms(sender: str) -> bool:
    """Whether an SMS sender is a name or a short code, as only services have."""
    return service_sender(sender)


# Said of a mail's first words, these may not be so of all of it.
UNSURE = frozenset({"empty", "to everybody, not to the user", "not about a booking, an order or the like", "not how a business writes", "no number and no day"})


# The part of a message that is looked at, what the model reads of it too (extract.TEXT_MAX), and where a sign-in code
# would be: a message is as long as its sender likes.
LOOKED_AT, CODE_WITHIN = 6000, 1500


def left_out(m: Incoming, known: Container[str]) -> str:
    """Why ``m`` is not read ("" when it is). ``known``: the names of people the user knows (``norm_name``)."""
    whole = m.whole[:LOOKED_AT]
    text = normal(whole)
    if len(text) < 12:
        return "empty"
    # A text with a model's number and "valid until" looks like a code to :func:`verification`, but never names one.
    if _CODE.search(text) or verification(whole[:CODE_WITHIN]) and (_CODE_WORD.search(text) or not _SERVICE.search(text)):
        return "a sign-in code"
    if _TO_ASSISTANT.search(text):
        return "it gives orders to an assistant"
    business = m.service or _PLACE.search(normal(m.sender)) is not None
    if not m.sender_key or not business and norm_name(m.sender) in known:
        return "from a person"
    numbered = _NUMBERED.search(text) is not None
    if _MARKED_AD.search(normal(m.subject[:200])) or _MARKED_AD.search(normal(m.text[:200])):
        return "an advertisement"
    if (m.ad or _AD.search(text)) and not numbered:
        return "an advertisement"
    if _BANK.search(text) and not numbered:
        return "a bank notice"
    if not numbered and (_TO_ALL.search(text) or m.app and not _YOURS.search(text)):
        return "to everybody, not to the user"
    if not _SERVICE.search(text) and not (business and not m.app and _HOUR.search(text) and _DAY.search(text)):
        return "not about a booking, an order or the like"
    if not business and not numbered and not _ADDRESSED.search(text):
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
