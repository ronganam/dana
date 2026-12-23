"""A record: one thing a business's message says (docs/matters.md), validated and joined to what is known. All pure.

:func:`validate` turns what the model answered into a :class:`Record`, or into nothing: every part must be found in the
message itself. :func:`same_as` finds the matter a record belongs to; :func:`label` makes the words people read, from
the type and the party, never the model's sentences.
"""
from __future__ import annotations

import datetime
import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any, Dict, FrozenSet, Mapping, Optional, Sequence, Set, Tuple

from core.text import mentions_amount
from addons.matters import moments
from addons.matters.moments import Moment

# type → (its name, the word before the party).
TYPES: Dict[str, Tuple[str, str]] = {
    "booking": ("Booking", "at"), "appointment": ("Appointment", "at"), "visit": ("Visit", "from"),
    "order": ("Order", "from"), "delivery": ("Delivery", "from"), "refund": ("Refund", "from"),
    "invoice": ("Invoice", "from"), "quote": ("Quote", "from"), "renewal": ("Renewal", "with"),
    "document": ("Document", "from"), "warranty": ("Warranty", "from"),
}
PLURALS = {"delivery": "Deliveries"}
# Types that are one matter seen at different times: an order that ships, a booking the clinic calls an appointment.
FAMILIES: Dict[str, str] = {"booking": "date", "appointment": "date", "visit": "date", "order": "parcel", "delivery": "parcel",
                            "renewal": "expiry", "document": "expiry", "warranty": "expiry"}
CONFIRMED, CHANGED, CANCELLED = "confirmed", "changed", "cancelled"
ON_THE_WAY, READY, DELIVERED, REFUNDED, PAID = "on_the_way", "ready", "delivered", "refunded", "paid"
STATUSES = (CONFIRMED, CHANGED, CANCELLED, ON_THE_WAY, READY, DELIVERED, REFUNDED, PAID)
YEARS = datetime.timedelta(days=731)
PARTY_MAX, WHAT_MAX, EVIDENCE_MAX, EVIDENCE_MIN, REFERENCE_MAX = 60, 60, 200, 6, 40
AMOUNT_MAX = 10_000_000
NEAR = datetime.timedelta(days=2)
CURRENCIES = {"ILS": r"₪|ש\"ח|ש''ח|(?<![א-ת])שח(?![א-ת])|\b(?:nis|ils)\b|שקל", "USD": r"\$|\busd\b|דולר", "EUR": r"€|\beur\b|אירו|יורו",
              "GBP": r"£|\bgbp\b"}


@dataclass(frozen=True)
class Record:
    type: str
    party: str
    evidence: str
    status: str = CONFIRMED
    what: str = ""
    starts_at: Optional[Moment] = None
    ends_at: Optional[Moment] = None
    due_at: Optional[Moment] = None
    cancel_by: Optional[Moment] = None
    amount: Optional[int] = None    # hundredths
    currency: str = ""
    reference: str = ""


@dataclass(frozen=True)
class Matter(Record):
    """A record as it is followed: the latest its messages say. ``was``: when it was before a message moved it;
    ``first`` / ``told``: when its first and its latest message came."""
    id: str = ""
    state: str = "open"
    was: Optional[Moment] = None
    first: Optional[datetime.datetime] = None
    told: Optional[datetime.datetime] = None
    refused: FrozenSet[str] = field(default_factory=frozenset)
    claims: Tuple["Claim", ...] = ()


@dataclass(frozen=True)
class Claim:
    """A cancellation or another time that a message says and nobody may take from it alone (docs/matters.md, "What a
    message only says"). ``record``: what the matter takes when the user says so. ``own``: under the name of the matter's
    own sender. ``left``: the user left the matter as it is."""
    record: Record
    source: str
    sender: str
    at: datetime.datetime
    own: bool = False
    left: bool = False

    @property
    def to(self) -> Optional[Moment]:
        return self.record.starts_at or self.record.due_at

    @property
    def key(self) -> str:
        """The same thing said again through the same app is the same claim."""
        return f"{self.record.status}/{self.to if self.record.status != CANCELLED else ''}/{self.source}/{int(self.own)}"


def family(type_: str) -> str:
    return FAMILIES.get(type_, type_)


# --- Text -----------------------------------------------------------------------------------------

def normal(text: Any) -> str:
    """``text`` as it is compared: one case, single spaces, plain quotes, no invisible characters."""
    s = "".join(ch for ch in unicodedata.normalize("NFKC", str(text or "")) if unicodedata.category(ch) != "Cf")
    for a, b in (("׳", "'"), ("’", "'"), ("‘", "'"), ("״", '"'), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-")):
        s = s.replace(a, b)
    return " ".join(s.casefold().split())


def one_line(text: Any, limit: int) -> str:
    """Others' words as one short plain line: no links, no control or invisible characters."""
    s = "".join(ch if unicodedata.category(ch)[0] != "C" else " " for ch in str(text or "").replace("\n", " "))
    s = " ".join(re.sub(r"https?://\S+|www\.\S+", " ", s).split()).strip(" ,;:|-")
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


# Words that say what kind of business it is, not which.
_COMMON = set("""the a an of and for at in by to from ltd inc llc gmbh co company group store shop online service services
your my customer support team info mail noreply reply clinic hotel restaurant dr mr mrs ms cafe bar israel center centre orders order
בע"מ בעמ חברת חברה מרפאת מרפאה מלון מסעדת מסעדה ד"ר דר מר גב' חנות שירות שירותי לקוחות מכון מרכז קפה ישראל של שלך שלי את על עם
booking appointment visit delivery refund invoice quote renewal warranty document table technician
הזמנה הזמנת תור פגישה פגישת ביקור טכנאי משלוח חבילה החזר חשבונית הצעת מחיר אחריות מסמך שולחן""".split())


def words(text: Any) -> Set[str]:
    """The words of ``text`` that tell one business from another."""
    found = {re.sub(r"'s$", "", w.strip("'\"")) for w in re.findall(r"[\w'\"]+", normal(text))}
    return {w for w in found if len(w) >= 2 and not w.isdigit() and not _forms(w) & _COMMON}


def _forms(word: str) -> Set[str]:
    """A Hebrew word also without a letter that may be its prefix ("לכהן" → "כהן")."""
    return {word, word[1:]} if len(word) > 3 and word[0] in "ולהבמשכ" and re.fullmatch(r"[א-ת'\"]+", word) else {word}


def _shares(a: Set[str], b: Set[str]) -> int:
    """How many words of ``a`` are in ``b``."""
    known = {f for w in b for f in _forms(w)}
    return sum(1 for w in a if _forms(w) & known)


def alike(a: str, b: str) -> bool:
    """Whether two parties are one business: all the telling words of the shorter name are in the longer ("Noga
    Clinic", "Noga Clinic, Haifa"), or one is the first words of the other written without spaces ("DrStone", "Dr Stone's
    Clinic")."""
    if normal(a) == normal(b):
        return bool(normal(a))
    x, y = sorted((words(a), words(b)), key=len)
    if x and _shares(x, y) == len(x):
        return True
    glued = [re.sub(r"[\W_]", "", normal(t)) for t in (a, b)]
    return len(glued[0]) >= 4 and glued[0] == glued[1] or any(len(one) >= 6 and one in _beginnings(whole) for one, whole in ((glued[0], b), (glued[1], a)))


def _beginnings(text: str) -> Set[str]:
    """The first words of ``text`` written as one: the first, the first two, and so on."""
    parts = [re.sub(r"[\W_]", "", re.sub(r"'s$", "", w)) for w in normal(text).split()]
    return {"".join(parts[:n]) for n in range(1, len(parts) + 1)}


def named_in(party: str, text: str) -> bool:
    """Whether ``text`` (a calendar title, a statement line) names ``party``: at least half of its telling words, or all
    of it written without spaces ("DrStone")."""
    own = words(party)
    joined = re.sub(r"[\W_]", "", normal(party))
    return bool(own) and (_shares(own, words(text)) * 2 >= len(own) or len(joined) >= 6 and joined in re.sub(r"[\W_]", "", normal(text)))


def told_of(title: str, quote: str) -> bool:
    """Whether ``quote`` (a message's own words) has every telling word of ``title`` (a calendar title)."""
    own = words(title)
    return bool(own) and _shares(own, words(quote)) == len(own)


def reference_key(reference: str) -> str:
    """A reference as it is compared: letters and digits only ("#AB-1234" → "AB1234")."""
    return re.sub(r"[\W_]", "", str(reference or "")).upper()


# --- What a message must say for a status -------------------------------------------------------------

_SAYS = {
    CANCELLED: re.compile(r"(?:has been|have been|was|were|is|are|been|successfully) (?:now |successfully )?cancell?ed|^(?:re: )?cancell?ed\b|"
                          r"we(?:'ve| have) cancell?ed|(?:cancellation (?:confirmed|confirmation|is confirmed|of your))|"
                          r"(?<![א-ת])(?:ה?תבטלה?|ו?בוטלה?|מבוטלת?|ביטלנו|ביטול (?:ה?הזמנה|ה?תור|ה?פגישה)(?: מספר \S+)? (?:אושר|בוצע|התקבל))(?![א-ת])", re.I | re.M),
    CHANGED: re.compile(r"\b(?:moved|changed?|rescheduled|updated?|new (?:time|date)|postponed|brought forward|push(?:ed)?|instead of)\b|"
                        r"(?<![א-ת])ו?(?:הועברה?|הוזזה?|שונתה|שונה|נדחתה|נדחה|הוקדמה?|עודכנה?|שינוי|עדכון)(?![א-ת])|מועד חדש|שעה חדשה", re.I),
    READY: re.compile(r"\b(?:ready|waiting|available|held) (?:for you )?(?:for|to|at) (?:pick ?up|collect\w*|be (?:collected|picked up)|(?:the|your) (?:\w+ )?(?:shop|store|locker|counter|point))|"
                      r"(?<![א-ת])(?:ממתינה?|מחכה|מוכנה?) (?:לך )?(?:לאיסוף|לאיסופך|בנקודת|בסניף|בלוקר|בחנות)(?![א-ת])", re.I),
    DELIVERED: re.compile(r"(?<!will be )(?<!to be )(?<!not been )(?<!not )(?<!be )\b(?:delivered|collected|picked up)\b|\b(?:has|have) arrived\b|"
                          r"(?<![א-ת])ו?(?:נמסרה?|סופקה?|נאספה?|התקבלה? (?:אצל|על ידי))(?![א-ת])", re.I),
    REFUNDED: re.compile(r"(?<!will be )(?<!to be )(?<!not been )(?<!be )\brefunded\b|refund (?:has been |was )?(?:issued|processed|completed|sent|credited)|"
                         r"(?:issued|processed|sent) (?:you )?(?:a|the|your) (?:\w+ )?refund|(?<![א-ת])ו?(?:זוכית|זוכה|זיכינו|בוצע (?:החזר|זיכוי)|ההחזר (?:בוצע|הועבר)|הזיכוי בוצע)(?![א-ת])", re.I),
    PAID: re.compile(r"\bpaid\b|payment (?:was |has been )?received|(?<![א-ת])ו?(?:שולמה?|התשלום התקבל|התקבל תשלום)(?![א-ת])", re.I),
}


def says(status: str, text: str) -> bool:
    """Whether ``text`` itself says ``status`` (a model's word alone never cancels or finishes a thing)."""
    rx = _SAYS.get(status)
    return rx is None or rx.search(normal(text)) is not None


# A link to pay before a parcel is let go: how a swindler writes, and no courier's news.
_RANSOM = re.compile(r"\b(?:pay|payment|fee|customs)\b|(?<![א-ת])ו?(?:שלם|שלמו|שלמי|לשלם|תשלום|לתשלום|עמלת|מכס)(?![א-ת])", re.I)
_LINK = re.compile(r"https?://|www\.", re.I)


# --- Validation --------------------------------------------------------------------------------------

# What each type cannot do without: (a start, a deadline, an amount).
_NEEDS = {"booking": "starts_at", "appointment": "starts_at", "visit": "starts_at", "invoice": "amount", "quote": "amount",
          "renewal": "due_at", "document": "due_at", "warranty": "due_at"}


def validate(raw: Mapping[str, Any], text: str, sender: str, sent: datetime.datetime, *,
             month_first: bool = False) -> Optional[Record]:
    """The record ``raw`` says, or None when any of it is not in the message ``text`` (from ``sender``, sent at
    ``sent``): an unknown type, words quoted that are not there, a date that is no date, years away or never
    written, an amount the message does not give. A deadline that is not written is only left out."""
    type_ = str(raw.get("type") or "").strip().lower()
    status = str(raw.get("status") or CONFIRMED).strip().lower()
    plain = normal(text)
    evidence = one_line(raw.get("evidence"), EVIDENCE_MAX * 4)
    if type_ not in TYPES or len(evidence) < EVIDENCE_MIN or normal(raw.get("evidence")) not in plain:
        return None
    day = sent.date()
    found: Dict[str, Optional[Moment]] = {}
    for name in ("starts_at", "ends_at", "due_at", "cancel_by"):
        try:
            at = moments.parse(raw.get(name))
        except ValueError:
            return None
        if at is not None and abs(at.day - day) > YEARS:
            return None
        found[name] = at
    start = found["starts_at"]
    if start is not None:
        if not moments.day_written(start.day, plain, day, month_first=month_first):
            return None
        if family(type_) == "date" and status != CANCELLED and (found["ends_at"] or start).day < day:
            return None     # it is over: "how was your visit on Thursday?"
        found["starts_at"] = start = _hour_checked(start, plain)
    end = found["ends_at"]
    if end is not None and (start is None or end.begins < start.begins or (end.time is None) != (start.time is None)
                            or not (end.day == start.day or moments.deadline_written(end.day, plain, day, month_first=month_first))
                            or (end.time is not None and not moments.time_written(end.time, plain))):
        found["ends_at"] = None
    for name in ("due_at", "cancel_by"):
        at = found[name]
        if at is not None:
            written = moments.deadline_written(at.day, plain, day, month_first=month_first) \
                or (name == "cancel_by" and start is not None and moments.deadline_written(
                    start.day + (start.day - at.day), plain, start.day, month_first=month_first))  # "up to 24 hours before"
            found[name] = _hour_checked(at, plain) if written else None
    amount, currency = _amount(raw, text)
    if amount is None and raw.get("amount"):
        return None
    if status not in STATUSES:
        return None
    if type_ == "delivery" and _LINK.search(plain) and _RANSOM.search(plain):
        return None
    if family(type_) == "parcel" and status != DELIVERED and says(READY, text):
        status, found["due_at"] = READY, None       # it came, and waits for the user: a day to fetch it by is no promise
    if status in (CANCELLED, DELIVERED) and not says(status, text):
        return None     # it says so, and the message does not: nothing here can be trusted
    if status in (CHANGED, READY, REFUNDED, PAID) and not says(status, text):
        status = CONFIRMED
    if status != CANCELLED and family(type_) in ("date", "parcel") and says(CANCELLED, evidence):
        return None
    reference = one_line(raw.get("reference"), REFERENCE_MAX)
    key = reference_key(reference)
    if len(key) < 3 or not re.search(r"\d", key) or key not in re.sub(r"[\W_]", "", plain).upper():
        reference = ""
    party = one_line(raw.get("party"), PARTY_MAX)
    if not party or not (normal(party) in plain or normal(party) in normal(sender)):
        party = one_line(sender, PARTY_MAX)
    if not party:
        return None
    what = one_line(raw.get("title"), WHAT_MAX)
    if normal(what) not in plain or normal(what) == normal(party):
        what = ""
    out = Record(type_, party, one_line(evidence, EVIDENCE_MAX), status, what, found["starts_at"], found["ends_at"],
                 found["due_at"], found["cancel_by"], amount, currency, reference)
    return out if stands_alone(out) or status in (CANCELLED, PAID) else None


def stands_alone(r: Record) -> bool:
    """Whether ``r`` can be followed by itself. "Your appointment is cancelled" with no date only tells something
    about a matter already known."""
    needed = _NEEDS.get(r.type)
    return needed is None or getattr(r, needed) is not None


def _hour_checked(at: Moment, plain: str) -> Moment:
    """``at`` without its hour when the text does not give it (or gives it on another clock)."""
    return at if at.time is None or moments.time_written(at.time, plain) else Moment(at.day)


def _amount(raw: Mapping[str, Any], text: str) -> Tuple[Optional[int], str]:
    try:
        value = float(raw.get("amount") or 0)
    except (TypeError, ValueError):
        return None, ""
    if not 0 < value < AMOUNT_MAX or not mentions_amount(text, value):
        return None, ""
    code = str(raw.get("currency") or "").strip().upper()
    known = CURRENCIES.get(code)
    return round(value * 100), code if known and re.search(known, normal(text), re.I) else ""


# --- Joining ----------------------------------------------------------------------------------------

SAME, ASK = "same", "ask"


def _clash(a: Record, b: Record) -> bool:
    """Two numbers of one kind that differ. A shop's order and the courier's parcel have a number each."""
    x, y = reference_key(a.reference), reference_key(b.reference)
    return bool(x and y) and x != y and not (family(a.type) == "parcel" and a.type != b.type)


def _one_party(m: Record, r: Record) -> bool:
    """The same business; or, for one hour, one that the other's message names too (the clinic here, its doctor there)."""
    if alike(m.party, r.party):
        return True
    return (family(m.type) == "date" and m.starts_at is not None and m.starts_at.time is not None and m.starts_at == r.starts_at
            and (named_in(m.party, f"{r.what} {r.evidence}") or named_in(r.party, f"{m.what} {m.evidence}")))


def _near(a: Record, b: Record) -> Optional[bool]:
    """Whether the dates of two records are one date: True, False, or None when that cannot be told."""
    x, y = a.starts_at or a.due_at, b.starts_at or b.due_at
    if x is None or y is None:
        return True if a.amount and a.amount == b.amount and a.currency == b.currency else None
    if abs(x.day - y.day) > NEAR:
        return False
    if family(a.type) == "date" and (x.day != y.day or (x.time and y.time and x.time != y.time)):
        return None     # the same place on the same days: moved, or a second one
    return True


def _days_apart(a: Record, b: Record) -> int:
    x, y = a.starts_at or a.due_at, b.starts_at or b.due_at
    return abs((x.day - y.day).days) if x and y else 0


def same_as(record: Record, matters: Sequence[Matter]) -> Tuple[str, Optional[Matter]]:
    """The matter ``record`` is about: ``(SAME, matter)``; ``(ASK, matter)`` when one could be it and code cannot
    tell; ``("", None)`` when it is a new one.

    The same reference is the same matter (from the same business, or a reference long enough to be its own). Else
    the same business and kind with one date and no other reference. A message that moves something is about the
    only thing that could be moved."""
    kin = [m for m in matters if family(m.type) == family(record.type)]
    key = reference_key(record.reference)
    if key:
        numbered = [m for m in kin if reference_key(m.reference) == key and (len(key) >= OWN_NUMBER or alike(m.party, record.party))]
        if numbered:    # one number may hold two dates (a flight there and back): the nearest one
            return SAME, min(numbered, key=lambda m: _days_apart(record, m))
    could = [m for m in kin if _one_party(m, record) and not _clash(m, record)]
    near = {m.id: _near(record, m) for m in could}
    sure = [m for m in could if near[m.id] is True and _amounts_agree(record, m)]
    if len(sure) == 1:
        return SAME, sure[0]
    if sure:
        return "", None
    open_ = [m for m in could if m.state == "open"]
    if record.status == CHANGED and len(open_) == 1:
        return SAME, open_[0]
    maybe = [m for m in could if near[m.id] is None or near[m.id] is True]
    return (ASK, maybe[0]) if len(maybe) == 1 else ("", None)


def _amounts_agree(a: Record, b: Record) -> bool:
    return a.amount is None or b.amount is None or a.amount == b.amount or family(a.type) == "date"


OWN_NUMBER = 6      # a reference this long is one matter's alone, whoever writes it


def carrier_news(m: Matter, r: Record) -> Optional[Record]:
    """What a sender who is not the matter's own may tell about it: only a parcel's news under the parcel's own number
    (a courier writes about a shop's order), and of that only when it comes and how far it is. None: nothing."""
    key = reference_key(m.reference)
    if family(m.type) != "parcel" or r.type != "delivery" or len(key) < OWN_NUMBER or key != reference_key(r.reference) or r.status == CANCELLED:
        return None
    return Record(r.type, m.party, m.evidence, r.status, starts_at=r.starts_at, ends_at=r.ends_at, due_at=r.due_at)


CLAIMS_KEPT = 5


def same_number(a: Record, b: Record) -> bool:
    return bool(reference_key(a.reference)) and reference_key(a.reference) == reference_key(b.reference)


def _moves(m: Matter, r: Record) -> bool:
    """Whether ``r`` gives ``m`` another day or hour than the one it has. A parcel's day is only an estimate."""
    a, b = (m.starts_at, r.starts_at) if family(m.type) == "date" else (m.due_at, r.due_at)
    if a is None or b is None or family(m.type) == "parcel":
        return False
    return a.day != b.day or a.time is not None and b.time is not None and a.time != b.time


def claim_of(m: Matter, r: Record, *, source: str, sender: str, at: datetime.datetime, own: bool) -> Optional[Claim]:
    """What ``r`` says against ``m`` when its message is no proof of who wrote it: that it was cancelled, or another
    time. Of a sender who is not the matter's own a time counts only with the matter's number, or in a message that
    says it was moved, and nothing else of the message is kept. None: it says neither."""
    if m.status == CANCELLED:
        return None
    if r.status != CANCELLED:
        if not _moves(m, r) or not (own or same_number(m, r) or r.status == CHANGED):
            return None
        r = replace(r, status=CHANGED)
    if not own:
        r = Record(m.type, m.party, r.evidence, r.status, starts_at=r.starts_at, ends_at=r.ends_at, due_at=r.due_at)
    return Claim(r, source, sender, at, own)


def with_claim(m: Matter, c: Claim) -> Matter:
    """``m`` with one more claim, once each, the latest first."""
    if any(x.key == c.key for x in m.claims):
        return m
    return replace(m, claims=(c, *m.claims)[:CLAIMS_KEPT])


def settled(m: Matter, r: Record, told: datetime.datetime) -> Matter:
    """``m`` after its own business wrote ``r``: what was said before of its time or its end is answered."""
    if not m.claims or r.status != CANCELLED and (r.starts_at if family(m.type) == "date" else r.due_at) is None:
        return m
    return replace(m, claims=tuple(c for c in m.claims if c.at > told))


def merge(m: Matter, r: Record, told: datetime.datetime) -> Matter:
    """``m`` with what a later message says. An older one only fills what was not known; a finished status is never
    taken back by an ordinary message."""
    newer = m.told is None or told >= m.told
    out = m
    for name in ("what", "starts_at", "ends_at", "due_at", "cancel_by", "amount", "reference"):
        value = getattr(r, name)
        if value in (None, "") or (getattr(m, name) not in (None, "") and not newer):
            continue
        if name == "starts_at" and m.starts_at is not None:
            if value.day == m.starts_at.day and value.time is None:
                continue    # it knows less, not something else
            if value != m.starts_at and m.starts_at.time is not None or value.day != m.starts_at.day:
                out = replace(out, was=m.starts_at)
                if r.ends_at is None:
                    out = replace(out, ends_at=None)
        out = replace(out, **{name: value})
        if name == "amount":
            out = replace(out, currency=r.currency)
    if newer:
        back = m.status in (CANCELLED, DELIVERED, REFUNDED, PAID) and r.status in (CONFIRMED, ON_THE_WAY, READY)
        out = replace(out, status=m.status if back else r.status, evidence=r.evidence, told=told)
        if m.type == "order" and r.type == "delivery":
            out = replace(out, type="delivery")
    if m.first is None or told < m.first:
        out = replace(out, first=told)
    return out


# --- Words people read -------------------------------------------------------------------------------

def label(type_: str, party: str) -> str:
    """"Appointment at Noga Clinic"."""
    name, joint = TYPES[type_]
    return f"{name} {joint} {party}"


def plural(type_: str) -> str:
    """"Orders", "Deliveries"."""
    return PLURALS.get(type_) or TYPES[type_][0] + "s"
