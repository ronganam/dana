"""What a web page says, read from its bytes' text in code: the readable text, the title, and the one clear price
(docs/pages.md, "Reading a page"). Pure: nothing is fetched, no script runs."""

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from core.cards import clip
from core.html_text import HtmlText

# The readable text kept of a page (UTF-8 bytes), cut at the end of a line.
TEXT_MAX = 200_000
TITLE_MAX = 200
# A page with scripts and less readable text than this is drawn by them.
FEW_CHARS = 80
# A page with more tags than this is not read: each takes its time, and a real page of the size read has far fewer.
MAX_TAGS = 150_000
# A price is looked for in this many lines from the page's main heading, in the beginning of each.
NEAR_LINES, NEAR_CHARS = 30, 300

INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2060\u2061"
                                   "\u2066\u2067\u2068\u2069\ufeff"))


class TooMuch(Exception):
    """The page has too many tags to read."""


@dataclass(frozen=True)
class Reading:
    """``cut``: the text was longer than what is kept. ``scripted``: nearly nothing to read, and scripts that draw
    the rest. ``price`` with its ``currency`` ("ILS", "" when the page names none), or None."""
    title: str
    text: str
    cut: bool = False
    scripted: bool = False
    price: Optional[float] = None
    currency: str = ""


class _Page(HtmlText):
    """The page's own words: no menus, footers or hidden parts; beside them the title, where the main heading is
    and the JSON-LD blocks."""

    SHOW_LINKS = False
    MENUS = {"nav", "footer", "menu"}
    SKIPPED = {"script", "style", "template", "noscript", "svg", "object", "iframe", "title"}
    LINES = HtmlText.LINES | {"button", "option", "label", "dt", "dd", "main", "aside", "form", "figure", "figcaption",
                              "summary", "details", "nav", "footer"}
    # Elements that are always closed, so a hidden or a menu one can be left out up to its end.
    CLOSED = {"div", "section", "ul", "ol", "aside", "header", "span", "table", "form", "dialog", "details", "button"}
    MENU_ROLES = {"navigation", "menu", "menubar"}

    def __init__(self, menus: bool) -> None:
        super().__init__()
        if not menus:
            self.SKIPPED = self.SKIPPED | self.MENUS
        self.menus = menus
        self.titled: List[str] = []
        self.heading = -1
        self.ld: List[List[str]] = []
        self.scripts = False
        self._reading = ""
        self._out: Tuple[str, int] = ("", 0)  # the left-out element, and how deep inside elements of its name

    def _left_out(self, tag: str, attrs: Dict[str, str]) -> bool:
        if tag not in self.CLOSED:
            return False
        style = re.sub(r"\s", "", attrs.get("style", "")).lower()
        return ("hidden" in attrs or "display:none" in style
                or not self.menus and attrs.get("role", "").lower() in self.MENU_ROLES)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        name, depth = self._out
        if depth:
            self._out = (name, depth + (tag == name))
        given = {k: v or "" for k, v in attrs}
        if tag == "script":
            if given.get("type", "").split(";")[0].strip().lower() == "application/ld+json":
                self._reading = "ld"
                self.ld.append([])
            else:
                self.scripts = True
        elif tag == "title" and not self.skipping and not self.titled:
            self._reading = "title"
        if depth:
            return
        if not self.skipping and self._left_out(tag, given):
            self._break()
            self._out = (tag, 1)
            return
        super().handle_starttag(tag, attrs)
        if tag == "h1" and self.heading < 0 and not self.skipping:
            self.heading = len(self.lines)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "title"):
            self._reading = ""
        name, depth = self._out
        if depth:
            self._out = (name, depth - (tag == name))
            return
        super().handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if self._reading == "ld":
            self.ld[-1].append(data)
        elif self._reading == "title":
            self.titled.append(data)
        elif not self._out[1]:
            super().handle_data(data)

    @property
    def unfinished(self) -> bool:
        return bool(self.skipping or self._out[1])


def _parse(markup: str, menus: bool) -> _Page:
    page = _Page(menus)
    page.feed(markup)
    page.close()
    return page


def _cut(text: str) -> Tuple[str, bool]:
    raw = text.encode("utf-8", "replace")
    if len(raw) <= TEXT_MAX:
        return raw.decode("utf-8"), False
    kept = raw[:TEXT_MAX].decode("utf-8", "ignore")
    return (kept[:kept.rfind("\n")] if "\n" in kept else kept).rstrip(), True


def _tidy(text: str) -> str:
    """Without invisible characters, spaces in a row or empty lines in a row."""
    lines = (" ".join(line.split()) for line in text.translate(INVISIBLE).splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def read(body: str, kind: str) -> Reading:
    """``body`` (``kind``: its media type) as :class:`Reading`; HTML without its tags, JSON one value a line, other
    text as it is.

    Raises:
        TooMuch: it is made to take long.
    """
    if kind in ("text/html", "application/xhtml+xml"):
        return _html(body)
    if kind == "application/json" or kind.endswith("+json"):
        try:
            body = json.dumps(json.loads(body), ensure_ascii=False, indent=0)
        except (ValueError, RecursionError):
            pass
    text, cut = _cut(_tidy(body))
    return Reading("", text, cut)


def _html(markup: str) -> Reading:
    if markup.count("<") > MAX_TAGS:
        raise TooMuch()
    page = _parse(markup, menus=False)
    if page.unfinished:  # a menu that is never closed would hide the page
        page = _parse(markup, menus=True)
    heading = page.heading
    whole = page.text()
    near = "\n".join(line[:NEAR_CHARS] for line in page.lines[heading:heading + NEAR_LINES]).translate(INVISIBLE) if heading >= 0 else ""
    text, cut = _cut(_tidy(whole))
    title = clip(" ".join("".join(page.titled)[:10_000].translate(INVISIBLE).split()), TITLE_MAX)
    price, currency = _offered(["".join(x) for x in page.ld], title) or _written(near) or (None, "")
    return Reading(title, text, cut, page.scripts and len("".join(text.split())) < FEW_CHARS, price, currency)


# --- The price ------------------------------------------------------------------------------------

_SIGNS = {"₪": "ILS", "$": "USD", "€": "EUR", "£": "GBP", "ils": "ILS", "nis": "ILS", "usd": "USD", "eur": "EUR",
          "gbp": "GBP", 'ש"ח': "ILS", "ש״ח": "ILS", "שח": "ILS"}
_SIGN = "|".join(sorted(map(re.escape, _SIGNS), key=len, reverse=True))
# At most five groups: a longer row of them is no amount (:func:`number`), and is not gone through again from each one.
_NUMBER = r"\d{1,3}(?:[,.\u00a0 ]\d{3}){1,4}(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_MONEY = re.compile(rf"(?<![\w.,])(?:(?P<before>{_SIGN})\s?(?P<a>{_NUMBER})|(?P<b>{_NUMBER})\s?(?P<after>{_SIGN}))(?![\w%])",
                    re.I)
# Money on such a line is not what the thing costs.
_OTHER_MONEY = re.compile(r"shipping|delivery|deposit|\bsave\b|\boff\b|per month|/ ?month|instal?lments|coupon|"
                          r"משלוח|הנחה|חסכ|חיסכון|תשלומים|פיקדון|קופון|לחודש", re.I)


SOLD = {"Product", "ProductGroup", "Event", "MusicEvent", "TheaterEvent", "SportsEvent", "Course"}


def number(text: str) -> Optional[float]:
    """``1,299.90``, ``1.299,90`` or ``1 299`` as a number; None when it is none."""
    text = re.sub(r"\s", "", str(text))
    last = max(text.rfind(","), text.rfind("."))
    if last >= 0:
        decimals = len(text) - last - 1
        whole = re.sub(r"[.,]", "", text[:last])
        text = f"{whole}.{text[last + 1:]}" if decimals != 3 else whole + text[last + 1:]
    try:
        value = float(text)
    except ValueError:
        return None
    return value if 0 < value < 1e12 else None


def amounts(text: str) -> Set[Tuple[float, str]]:
    """The money amounts written in ``text``, each ``(amount, currency)``."""
    found = set()
    for m in _MONEY.finditer(text):
        value = number(m.group("a") or m.group("b"))
        if value is not None:
            found.add((value, _SIGNS[(m.group("before") or m.group("after")).lower()]))
    return found


def _written(near: str) -> Optional[Tuple[float, str]]:
    """The one amount written near the main heading; None when there is none, or more than one to choose from."""
    found = amounts("\n".join(line for line in near.splitlines() if not _OTHER_MONEY.search(line)))
    return next(iter(found)) if len(found) == 1 else None


def _nodes(value: Any, depth: int = 0) -> Iterator[Dict[str, Any]]:
    """The things a JSON-LD block is about (not what they merely mention)."""
    if depth > 6:
        return
    if isinstance(value, list):
        for item in value[:200]:
            yield from _nodes(item, depth + 1)
    elif isinstance(value, dict):
        yield value
        for key in ("@graph", "mainEntity", "itemListElement", "item", "hasVariant"):
            yield from _nodes(value.get(key), depth + 1)


def _types(node: Dict[str, Any]) -> Set[str]:
    kinds = node.get("@type")
    return {str(k).rsplit("/", 1)[-1] for k in (kinds if isinstance(kinds, list) else [kinds])}


def _offers(node: Dict[str, Any]) -> Set[Tuple[float, str]]:
    found = set()
    offers = node.get("offers")
    for offer in offers if isinstance(offers, list) else [offers]:
        if not isinstance(offer, dict):
            continue
        low, high = offer.get("lowPrice"), offer.get("highPrice")
        spec = offer.get("priceSpecification")
        spec = spec[0] if isinstance(spec, list) and spec else spec
        spec = spec if isinstance(spec, dict) else {}
        price = offer.get("price", spec.get("price", low if low is not None and low == high else None))
        if price in (None, "") and low is not None:
            return set()  # a range
        try:
            value = float(price)  # the format's own way to write one: a point, no thousands
        except (TypeError, ValueError):
            value = number(str(price or "")) or 0.0
        if 0 < value < 1e12:
            found.add((value, str(offer.get("priceCurrency") or spec.get("priceCurrency") or "").upper()[:3]))
    return found


def _offered(blocks: List[str], title: str) -> Optional[Tuple[float, str]]:
    """The price the page states for programs (JSON-LD ``offers``): one product's one price; with several products,
    the one the page is named after."""
    sold: List[Tuple[str, Set[Tuple[float, str]]]] = []
    for block in blocks:
        try:
            data = json.loads(block)
        except (ValueError, RecursionError):
            continue
        for node in _nodes(data):
            if _types(node) & SOLD:
                found = _offers(node)
                if found:
                    sold.append((str(node.get("name") or ""), found))
    if len(sold) > 1:
        named = [(name, found) for name, found in sold if name and name.casefold() in title.casefold()]
        sold = named or sold
    prices = set().union(*(found for _, found in sold)) if sold else set()
    return next(iter(prices)) if len(prices) == 1 else None
