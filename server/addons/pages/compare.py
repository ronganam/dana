"""What is new on a page between two looks, apart from what changes by itself (docs/pages.md, "Comparing"). Pure.

A page is compared line by line. Left out: today's date, times near now and "5 minutes ago" (:func:`key`), and what
the first three looks showed to be different every time (:func:`learn`): lines that differ only in numbers and ids,
and places where another line stands each time (a tip of the day, "people also viewed")."""

import datetime as dt
import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from core.cards import clip
from addons.pages.readable import amounts

WHAT_MAX, AROUND_MAX = 300, 600
# Pieces of news one look gives at most, and how many unchanged lines between two changes make them one piece.
MAX_PIECES, JOIN_LINES = 4, 2
CONTEXT_LINES = 2
# A long stretch of new text is told in pieces of about this length, so that each is read whole by who judges it.
PIECE_CHARS = 450
# Longer stretches than this are compared as sets of lines (a page rewritten whole).
MAX_ALIGNED = 2000
# A page that suddenly has less than this part of its text is taken as not shown properly.
SHRUNK, SHRUNK_FROM = 0.25, 2000
NEAR_NOW = dt.timedelta(minutes=90)

_MONTHS = (("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may", "may"), ("june", "jun"),
           ("july", "jul"), ("august", "aug"), ("september", "sep"), ("october", "oct"), ("november", "nov"),
           ("december", "dec"))
_HE_MONTHS = ("ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר")
_WEEKDAY = (r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|mon|tue|wed|thu|fri|sat|sun|"
            r"יום\s+(?:ראשון|שני|שלישי|רביעי|חמישי|שישי)|(?:יום\s+)?שבת)")
_AGO = re.compile(r"\b(?:\d+|an?|one|a few)\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)\s+ago\b|"
                  r"\bjust now\b|הרגע|לפני\s+(?:כ-?\s?)?(?:\d+\s+)?(?:שניי?ה|שניות|דקה|דקות|דק[׳']|שעה|שעתיים|שעות|יום|יומיים|ימים)")
_CLOCK = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?![\d:])(\s?[ap]\.?m\b\.?)?")
_ID = re.compile(r"\b(?=\w*\d)(?=\w*[a-z])\w{6,}\b|\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")


@dataclass(frozen=True)
class Noise:
    """What changes on a page by itself: ``shapes`` of lines that differ only in their numbers and ids, ``places``
    (the lines around them) where another line stands every time."""
    shapes: Collection[str] = field(default_factory=frozenset)
    places: Collection[str] = field(default_factory=frozenset)

    def to_json(self) -> Dict[str, List[str]]:
        return {"shapes": sorted(self.shapes), "places": sorted(self.places)}

    @staticmethod
    def of(data: Mapping[str, Any]) -> "Noise":
        return Noise(frozenset(data.get("shapes") or ()), frozenset(data.get("places") or ()))


@dataclass(frozen=True)
class Piece:
    """One piece of news: ``what`` is new (or gone) in a line; the place ``before`` and ``after``."""
    what: str
    before: str
    after: str


def digest(text: str) -> str:
    return hashlib.blake2b(text.encode("utf-8", "replace"), digest_size=8).hexdigest()


def _dates(day: dt.date) -> str:
    """A pattern of the ways to write ``day`` in full."""
    d, m, y = day.day, day.month, day.year
    names = "|".join(_MONTHS[m - 1])
    return "|".join((
        rf"{y}[-/.]0?{m}[-/.]0?{d}(?!\d)", rf"(?<!\d)0?{d}[-/.]0?{m}[-/.](?:{y}|{y % 100:02d})(?!\d)",
        rf"(?<!\d)0?{m}/0?{d}/(?:{y}|{y % 100:02d})(?!\d)",
        rf"(?<!\d){d}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{names})\b\.?(?:,?\s+{y})?",
        rf"\b(?:{names})\b\.?\s+{d}(?:st|nd|rd|th)?(?!\d)(?:,?\s+{y})?", rf"(?<!\d){d}\s+ב?{_HE_MONTHS[m - 1]}(?:,?\s+{y})?"))


class Keys:
    """How lines are told apart in a look made at ``at`` (local time): :meth:`of` a line."""

    def __init__(self, at: dt.datetime) -> None:
        self.at = at
        # The site's day may be a few hours off this server's.
        days = "|".join(_dates(at.date() + dt.timedelta(days=n)) for n in (-1, 0, 1))
        self._today = re.compile(rf"(?:\b{_WEEKDAY}\b\.?,?\s+)?(?:{days})")

    def _near(self, m: "re.Match[str]") -> str:
        hour, minute, half = int(m.group(1)), int(m.group(2)), (m.group(3) or "").strip()
        if half:
            hour = hour % 12 + (12 if half.startswith("p") else 0)
        apart = abs((hour * 60 + minute) - (self.at.hour * 60 + self.at.minute))
        return "<now>" if min(apart, 1440 - apart) <= NEAR_NOW.seconds // 60 else m.group(0)

    def of(self, line: str) -> str:
        text = _AGO.sub("<ago>", " ".join(line.lower().split()))
        return _CLOCK.sub(self._near, self._today.sub("<today>", text))


def lines_of(text: str) -> List[str]:
    return [line for line in text.split("\n") if line.strip()]


def _shape(key: str) -> str:
    """``key`` with its numbers and ids masked; "" when no words are left to know the line by."""
    shape = _NUMBER.sub("#", _ID.sub("@", key))
    return digest(shape) if len(re.findall(r"[^\W\d_]", shape)) >= 3 else ""


def _place(before: str, after: str) -> str:
    return digest(f"{before}\n{after}") if before or after else ""


Block = Tuple[int, int, int, int]


def _blocks(a: Sequence[str], b: Sequence[str]) -> List[Block]:
    """Where ``a`` and ``b`` differ, as ``(a from, a to, b from, b to)``."""
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and a[-1 - end] == b[-1 - end]:
        end += 1
    left, right = a[start:len(a) - end], b[start:len(b) - end]
    if not left and not right:
        return []
    if max(len(left), len(right)) > MAX_ALIGNED:
        return [(start, len(a) - end, start, len(b) - end)]
    return [(start + i1, start + i2, start + j1, start + j2)
            for tag, i1, i2, j1, j2 in SequenceMatcher(None, left, right).get_opcodes() if tag != "equal"]


def hashes(text: str, at: dt.datetime) -> List[str]:
    """The lines of a look, as :func:`learn` asks for the second one."""
    keys = Keys(at)
    return sorted({digest(keys.of(line)) for line in lines_of(text)})


def learn(first: str, first_at: dt.datetime, second: Collection[str], third: str, third_at: dt.datetime) -> Noise:
    """What changes by itself: what was different in each of three looks. A line that stood in two of them and then
    changed is news, not noise."""
    known: Set[str] = set(second)
    a, b = [Keys(first_at).of(x) for x in lines_of(first)], [Keys(third_at).of(x) for x in lines_of(third)]
    shapes, places = set(), set()
    for i1, i2, j1, j2 in _blocks(a, b):
        old, new = a[i1:i2], b[j1:j2]
        if len(old) == len(new):
            for x, y in zip(old, new):
                shape = _shape(x)
                if shape and shape == _shape(y) and digest(x) not in known and digest(y) not in known:
                    shapes.add(shape)
        if old and new and not any(digest(x) in known for x in [*old, *new]):
            place = _place(a[i1 - 1] if i1 else "", a[i2] if i2 < len(a) else "")
            if place:
                places.add(place)
    return Noise(frozenset(shapes), frozenset(places))


def shrunk(old: str, new: str) -> bool:
    """Nearly all the text went at once: more likely a fault or a wall than news."""
    return len(old) >= SHRUNK_FROM and len(new) < len(old) * SHRUNK


def _around(lines: Sequence[str], start: int, end: int) -> str:
    return " / ".join(lines[max(0, start - CONTEXT_LINES):end + CONTEXT_LINES])


def _split(block: Block, b: Sequence[str]) -> List[Block]:
    """``block`` in parts with about :data:`PIECE_CHARS` characters of the new text each."""
    i1, i2, start, end = block
    out: List[Block] = []
    size = 0
    for j in range(start, end):
        if size and size + len(b[j]) > PIECE_CHARS:
            out.append((i1, i2, start, j))
            i1, start, size = i2, j, 0
        size += len(b[j])
    return [*out, (i1, i2, start, end)]


def _without_price(lines: List[str], others: Sequence[str], price: float, keys: Keys) -> List[str]:
    """``lines`` without those that changed only in their price, which is told on its own."""
    priced = [{a for a, _ in amounts(line)} == {price} for line in lines]
    shapes = {_shape(keys.of(x)) for x in others} if any(priced) else set()
    return [line for line, only in zip(lines, priced) if not only or _shape(keys.of(line)) not in shapes]


def changes(old: str, old_at: dt.datetime, new: str, new_at: dt.datetime, noise: Noise, *, cut: bool = False,
            prices: Optional[Tuple[float, float]] = None) -> List[Piece]:
    """What is new on the page, at most :data:`MAX_PIECES` pieces in the page's order. ``cut``: one of the texts was
    cut at its end, so what differs there says nothing. ``prices``: ``(old, new)`` when the price changed too: lines
    that say only that are left out."""
    a_lines, b_lines = lines_of(old), lines_of(new)
    a_keys, b_keys = Keys(old_at), Keys(new_at)
    a, b = [a_keys.of(x) for x in a_lines], [b_keys.of(x) for x in b_lines]
    had, has = Counter(a), Counter(b)
    found: List[Tuple[Block, List[str], List[str]]] = []
    for i1, i2, j1, j2 in _blocks(a, b):
        if cut and (i2 == len(a) or j2 == len(b)):
            continue
        if _place(a[i1 - 1] if i1 else "", a[i2] if i2 < len(a) else "") in noise.places:
            continue
        for i1, i2, j1, j2 in _split((i1, i2, j1, j2), b_lines):
            # A line that only moved stands on the page as often as it did.
            gone = [a_lines[i] for i in range(i1, i2) if had[a[i]] > has[a[i]] and _shape(a[i]) not in noise.shapes]
            come = [b_lines[j] for j in range(j1, j2) if has[b[j]] > had[b[j]] and _shape(b[j]) not in noise.shapes]
            if prices:
                gone, come = _without_price(gone, come, prices[0], a_keys), _without_price(come, gone, prices[1], b_keys)
            if not gone and not come:
                continue
            last = found[-1] if found else None
            if (last is not None and i1 - last[0][1] <= JOIN_LINES and j1 - last[0][3] <= JOIN_LINES
                    and sum(map(len, [*last[2], *come])) <= PIECE_CHARS):
                found[-1] = ((last[0][0], i2, last[0][2], j2), last[1] + gone, last[2] + come)
            else:
                found.append(((i1, i2, j1, j2), gone, come))
    size = -(-len(found) // MAX_PIECES) or 1
    return [_piece(found[i:i + size], a_lines, b_lines) for i in range(0, len(found), size)]


def _piece(group: Sequence[Tuple[Block, List[str], List[str]]], a: Sequence[str], b: Sequence[str]) -> Piece:
    come = [x for _, _, new in group for x in new]
    gone = [x for _, old, _ in group for x in old]
    what = " · ".join(x.removeprefix("- ") for x in come or gone)
    each = AROUND_MAX // len(group)
    was = [clip(_around(a, i1, i2), each - 3) for (i1, i2, _, _), _, _ in group]
    now = [clip(_around(b, j1, j2), each - 3) for (_, _, j1, j2), _, _ in group]
    return Piece(clip(what if come else f"No longer there: {what}", WHAT_MAX), " … ".join(was)[:AROUND_MAX],
                 " … ".join(now)[:AROUND_MAX])
