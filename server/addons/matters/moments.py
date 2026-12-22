"""Days and times as messages write them (docs/matters.md, "What counts as written").

A message gives a local day, often with an hour and never with a zone: a :class:`Moment` keeps exactly that, and is
read in Dana's zone (``core.clock``). One without an hour stays a day and is never compared by the hour.

:func:`day_written` and :func:`time_written` say whether a day or an hour the model gave is really in the text, so a
date it made up never becomes a record. All pure.
"""
from __future__ import annotations

import datetime
import math
import re
from dataclasses import dataclass
from typing import Iterator, Optional, Set, Tuple

from core import clock

DAY = datetime.timedelta(days=1)


@dataclass(frozen=True)
class Moment:
    """A local day, with an hour when the message gave one."""
    day: datetime.date
    time: Optional[datetime.time] = None

    def __str__(self) -> str:
        return self.day.isoformat() + (f"T{self.time.strftime('%H:%M')}" if self.time else "")

    @property
    def begins(self) -> datetime.datetime:
        """When it starts, aware (a day: its midnight)."""
        return datetime.datetime.combine(self.day, self.time or datetime.time(), tzinfo=clock.get_timezone())

    @property
    def passes(self) -> datetime.datetime:
        """When it is behind us: the hour itself, or the end of the day."""
        return self.begins if self.time else datetime.datetime.combine(self.day + DAY, datetime.time(),
                                                                       tzinfo=clock.get_timezone())

    def words(self, now: Optional[datetime.datetime] = None) -> str:
        """"Mon 4 Jan, 10:00" (with the year when it is not ``now``'s)."""
        year = f" {self.day.year}" if self.day.year != (now or clock.now()).year else ""
        return f"{self.day.strftime('%a')} {self.day.day} {self.day.strftime('%b')}{year}" \
            + (f", {self.time.strftime('%H:%M')}" if self.time else "")


def parse(value: object) -> Optional[Moment]:
    """``YYYY-MM-DD`` or ``YYYY-MM-DDTHH:MM`` (seconds and a space allowed; an offset is not: a message gives none).

    Raises:
        ValueError: anything else that is not empty.
    """
    text = str(value or "").strip()
    if not text:
        return None
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2})(?::\d{2})?)?", text)
    if m is None:
        raise ValueError(f"{text[:40]!r} is not a day or a local time")
    return Moment(datetime.date.fromisoformat(m.group(1)), datetime.time.fromisoformat(m.group(2)) if m.group(2) else None)


def stored(value: Optional[str]) -> Optional[Moment]:
    """A moment this add-on stored (None for an empty column)."""
    return parse(value) if value else None


# --- Whether a day is in the text -----------------------------------------------------------------

_MONTHS = ("jan(?:uary)?|ינואר", "feb(?:ruary)?|פברואר", "mar(?:ch)?|מרץ|מרס", "apr(?:il)?|אפריל", "may|מאי",
           "june?|יוני", "july?|יולי", "aug(?:ust)?|אוגוסט", "sept?(?:ember)?|ספטמבר", "oct(?:ober)?|אוקטובר",
           "nov(?:ember)?|נובמבר", "dec(?:ember)?|דצמבר")
_MONTH = "|".join(f"(?P<m{i}>{names})" for i, names in enumerate(_MONTHS, 1))
_DAY_MONTH = re.compile(rf"(?<!\d)(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[\s.,-]*(?:of\s+)?[בל]?(?:{_MONTH})(?![a-zא-ת])", re.I)
_MONTH_DAY = re.compile(rf"(?<![a-zא-ת])(?:{_MONTH})\.?\s*(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?![\d:])", re.I)
_MONTH_YEAR = re.compile(rf"(?<![a-zא-ת])[בל]?(?:{_MONTH})\.?,?\s*(?P<y>20\d\d)(?!\d)", re.I)
# ("ב-15/01": a dash after a letter belongs to the word, not to the date.)
_NUMBERS = re.compile(r"(?<![\d./])(?<!\d-)(\d{1,4})([./-])(\d{1,2})(?:\2(\d{2,4}))?(?![\d]|[./-]\d)")
# The first day of a range that names its month once: "12-14/01", "27 to 29 December".
_RANGE = re.compile(rf"(?<![\d./:])(?P<a>\d{{1,2}})\s?(?:-|to|עד)\s?(?P<d>\d{{1,2}})(?:[./](?P<n>\d{{1,2}})(?!\d)|\s(?:of\s)?[בל]?(?:{_MONTH})(?![a-zא-ת]))", re.I)
_WEEKDAYS = (("mon(?:day)?", "שני"), ("tue(?:s|sday)?", "שלישי"), ("wed(?:nesday)?", "רביעי"), ("thu(?:rs?|rsday)?", "חמישי"),
             ("fri(?:day)?", "שישי"), ("sat(?:urday)?", "שבת"), ("sun(?:day)?", "ראשון"))
_WEEKDAY = [re.compile(rf"(?<![a-z])(?:{en})(?![a-z])|(?:יום |(?<![א-ת])[בל]){he}(?![א-ת])", re.I) for en, he in _WEEKDAYS]
_RELATIVE = ((re.compile(r"\b(?:today|tonight)\b|(?<![א-ת])ה(?:יום|ערב)(?![א-ת])", re.I), 0),
             (re.compile(r"\btomorrow\b|(?<![א-ת])ל?מחר(?![א-ת])", re.I), 1),
             (re.compile(r"\bday after tomorrow\b|(?<![א-ת])ל?מחרתיים(?![א-ת])", re.I), 2))
_SPAN = re.compile(r"(?<!\d)(\d{1,3})(?:\s*(?:-|–|to|עד)\s*(\d{1,3}))?\s*(?:(?:business|working|calendar)\s+)?"
                   r"(days?|weeks?|months?|years?|hours?|hrs|ימים|ימי|יום|שבועות|חודשים|חודשי|שנים|שעות)", re.I)
_UNIT = {"d": 1, "w": 7, "m": 30.5, "y": 365.25, "h": 1 / 24, "י": 1, "ש": 7, "ח": 30.5}


def _month_of(m: "re.Match[str]") -> int:
    return next(i for i in range(1, 13) if m.group(f"m{i}"))


def _numeric(text: str, month_first: bool) -> Iterator[Tuple[int, int, Optional[int]]]:
    """(day, month, year) of every date in figures. ``03/04`` is read the way the household writes dates; the
    other way only when it cannot be a month."""
    for m in _NUMBERS.finditer(text):
        a, b, c = m.group(1), int(m.group(3)), m.group(4)
        if len(a) == 4:
            if c and len(c) <= 2:
                yield int(c), b, int(a)
            continue
        if len(a) == 3:
            continue
        year = None if not c else int(c) if len(c) == 4 else 2000 + int(c)
        first, second = int(a), b
        day, month = (second, first) if month_first else (first, second)
        if month > 12 >= day:
            day, month = month, day
        yield day, month, year


def day_written(day: datetime.date, text: str, sent: datetime.date, *, month_first: bool = False) -> bool:
    """Whether ``text``, sent on ``sent``, names ``day``: in figures, with the month's name, as a weekday of the next
    two weeks, or as today or tomorrow."""
    for d, m, y in _numeric(text, month_first):
        if (d, m) == (day.day, day.month) and y in (None, day.year):
            return True
    for rx in (_DAY_MONTH, _MONTH_DAY):
        if any((int(m.group("d")), _month_of(m)) == (day.day, day.month) for m in rx.finditer(text)):
            return True
    for m in _RANGE.finditer(text):
        if day.day in (int(m.group("a")), int(m.group("d"))) and day.month == (int(m.group("n")) if m.group("n") else _month_of(m)):
            return True
    ahead = (day - sent).days
    if any(ahead == n and rx.search(text) for rx, n in _RELATIVE):
        return True
    return 0 <= ahead < 14 and _WEEKDAY[day.weekday()].search(text) is not None


def deadline_written(day: datetime.date, text: str, sent: datetime.date, *, month_first: bool = False) -> bool:
    """Whether ``text`` gives ``day`` as the end of something: :func:`day_written`, "within 14 days" (business days
    may take longer, so some days more pass), or the last day of a month it names ("until 12/2027")."""
    if day_written(day, text, sent, month_first=month_first):
        return True
    ahead = (day - sent).days
    for m in _SPAN.finditer(text):
        word = m.group(3).lower()
        unit = 365.25 if word == "שנים" else 1 / 24 if word == "שעות" else _UNIT[word[0]]
        low, high = int(m.group(1)) * unit, int(m.group(2) or m.group(1)) * unit
        slack = 2 if unit > 7 else 0 if unit < 1 else math.ceil(high * 0.4) + 2
        if math.floor(low) - (2 if unit > 7 else 0) <= ahead <= math.ceil(high) + slack:
            return True
    if (day + DAY).day != 1:
        return False
    months = {(_month_of(m), int(m.group("y"))) for m in _MONTH_YEAR.finditer(text)}
    months |= {(int(a), int(b)) for a, b in re.findall(r"(?<![\d./-])(\d{1,2})[/.](20\d\d)(?!\d)", text)}
    return (day.month, day.year) in months


# --- Whether an hour is in the text ----------------------------------------------------------------

_CLOCK = re.compile(r"(?<![\d.:/])(\d{1,2})[:.](\d{2})(?![\d/]|[.:]\d)\s*(a\.?m|p\.?m|ב?בוקר|ב?צהריים|אחה\"צ|אחר הצהריים|ב?ערב)?", re.I)
_HOUR = re.compile(r"(?<![\d.:/])(\d{1,2})\s*(a\.?m|p\.?m|בבוקר|בצהריים|אחה\"צ|אחר הצהריים|בערב)(?![a-zא-ת])", re.I)
_BARE = re.compile(r"(?:\bat|\bbetween|\bfrom|\bto|\band|\buntil|[-–]|(?<![א-ת])(?:ב?שעה|בין|מ|ל|ב|עד|לשעה))\s?-?(\d{1,2})(?![\d.:/%]|\s?[%₪$€£])", re.I)
_ZONES = "utc|gmt|est|edt|cst|cdt|mst|mdt|pst|pdt|cet|cest|bst|eet|eest"
_ELSEWHERE = re.compile(rf"\d\s?(?:[ap]\.?m\.?)?\s?\(?(?:{_ZONES})\b|\b(?:utc|gmt)\s?[+-]\s?\d|\blocal time\b|שעון מקומי|"
                        r"t\d{2}:\d{2}(?::\d{2})?[+-]\d{2}:?\d{2}\b|\d{2}:\d{2}\s?\+\d{2}:?\d{2}\b|\d{2}:\d{2}\s-\d{4}\b", re.I)


def other_zone(text: str) -> bool:
    """Whether the text names a time zone: its hours may not be the user's, so none of them is taken."""
    return _ELSEWHERE.search(text) is not None


def times_in(text: str) -> Set[datetime.time]:
    """Every hour ``text`` may name (a bare "at 8" is both 08:00 and 20:00)."""
    out: Set[datetime.time] = set()

    def add(hour: int, minute: int, half: Optional[str]) -> None:
        if hour > 23 or minute > 59:
            return
        half = (half or "").lower()
        later = half.startswith("p") or "צהריים" in half or half == 'אחה"צ' or "ערב" in half
        if later and hour < 12:
            hour += 12
        elif half.startswith("a") and hour == 12:
            hour = 0
        out.add(datetime.time(hour, minute))

    for m in _CLOCK.finditer(text):
        add(int(m.group(1)), int(m.group(2)), m.group(3))
    for m in _HOUR.finditer(text):
        add(int(m.group(1)), 0, m.group(2))
    for m in _BARE.finditer(text):
        hour = int(m.group(1))
        add(hour, 0, None)
        if hour < 12:
            out.add(datetime.time(hour + 12))
    return out


def time_written(time: datetime.time, text: str) -> bool:
    return not other_zone(text) and time in times_in(text)
