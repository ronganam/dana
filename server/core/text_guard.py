"""What a connected app never reads (docs/connector.md, "Codes and card numbers"): verification and login
messages, and whole card numbers, in what other people wrote.

A net, not a guarantee. A message that reads like a verification or login message (a word such as "code",
"password", "sign in", "קוד", "אימות" with a code-like group close by; a sign-in or reset link that carries a
long token; any message of Telegram's own service account; a code-like group from an SMS short code or
alphanumeric sender) is replaced whole by :data:`HIDDEN`. A card number (13 to 19 digits, spaces or dashes
between groups, passing the Luhn check) is cut to its last four digits in every result. Prices, amounts,
dates, times, years and phone numbers are never a code-like group.

Only what goes to a connected app passes through here: ``registry.execute`` inside an app's work (a direct
call, a held call once approved, an ``ask_dana`` run, a watch the app made) and the connector's way out
(``core/connector/protocol.py``). Dana's own agent reads every message as it is.
"""

from __future__ import annotations

import json
import re
from typing import Any, List, Optional, Tuple

HIDDEN = "[A verification or login message was hidden from this app.]"
# Telegram's own service account: login codes and new-login warnings.
TELEGRAM_SERVICE_ID = 777000
# How far (characters) a code-like group may be from the word that makes it a verification message.
NEAR = 60

_HE = "\u05d0-\u05ea"
_KEYWORDS = re.compile(
    r"\b(?:codes?|otp|passcodes?|pass\s?code|passwords?|pins?|verify|verifying|verification|confirm|confirmation"
    r"|sign[\s-]?in|signin|log[\s-]?in|login|logon|security|2fa|mfa|two[\s-]?factor|one[\s-]?time"
    r"|authenticat\w*|auth)\b"
    rf"|(?<![{_HE}])[ובלהמשכ]{{0,3}}(?:קוד|אימות|לאמת|סיסמ[הא]|סיסמת[{_HE}]*|כניסה|התחברות|להתחבר|חד[\s-]?פעמי[{_HE}]*"
    rf"|הזדהות|אבטחה|אישור|לאשר)(?![{_HE}])",
    re.IGNORECASE)
# "code: ABCDEF", "הקוד הוא KXQ-PLM": letters only count right after the word code.
_CODE_IS = re.compile(rf"(?:\b(?i:codes?)\b|(?<![{_HE}])[ובלהמשכ]{{0,3}}קוד(?![{_HE}]))\s*(?:(?i:is)|הוא|:|-)?\s*"
                      r"([A-Z]{3,5}-[A-Z]{3,5}|[A-Z]{6,10})\b")
_RESET_WORDS = re.compile(r"sign[\s-]?in|signin|log[\s-]?in|login|reset|verify|verification|magic|password|auth|otp"
                          rf"|confirm|(?<![{_HE}])[ובלהמשכ]{{0,3}}(?:התחברות|כניסה|איפוס|אימות|סיסמ)", re.IGNORECASE)
_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z0-9_\-]{16,}")
# A run of digits with single separators: what it holds decides whether it is a code.
_RUN = re.compile(r"\d+(?:[ \-./:,]\d+)*")
_MONEY = re.compile(r"[₪$€£%]|ש[\"״]ח|\b(?:nis|ils|usd|eur|gbp|shekels?|dollars?|percent)\b", re.IGNORECASE)
_MIXED = re.compile(r"(?<![\w-])(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9]{1,12}(?:-[A-Za-z0-9]{1,12})?"
                    r"(?![\w-])")
_UNIT = re.compile(r"^\d+(?:km|kg|gb|mb|tb|kb|pm|am|st|nd|rd|th|x|p|k|m|g|ml|cm|mm|h|hr|hrs|min|s|sec|kw|w|v|mah"
                   r"|hz|fps|d)$", re.IGNORECASE)
_FRAME = re.compile(r"<<<UNTRUSTED_TEXT ([0-9a-f]{8})\n(.*?)\nUNTRUSTED_TEXT \1>>>", re.S)
_CARD = re.compile(r"(?<![\d.,])\d+(?:[ \-]\d+)*(?![.,]?\d)")


def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _card_in(run: str) -> str:
    """``run`` (digits, single spaces or dashes between groups) with the card number in it cut to its last four:
    the longest stretch of whole groups that holds 13 to 19 digits and passes the Luhn check."""
    groups = re.split(r"[ \-]", run)
    best: Optional[Tuple[int, int]] = None
    for i in range(len(groups)):
        for j in range(len(groups), i, -1):
            digits = "".join(groups[i:j])
            if 13 <= len(digits) <= 19 and len(set(digits)) > 1 and _luhn(digits):
                if best is None or j - i > best[1] - best[0]:
                    best = (i, j)
                break
    if best is None:
        return run
    i, j = best
    seps = re.findall(r"[ \-]", run)
    head = "".join(g + seps[k] for k, g in enumerate(groups[:i]))
    tail = "".join(seps[k - 1] + groups[k] for k in range(j, len(groups)))
    return f"{head}•••• {''.join(groups[i:j])[-4:]}{tail}"


def mask_cards(text: str) -> str:
    """``text`` with every card number (13 to 19 digits, single spaces or dashes between, Luhn) cut to its
    last four digits: ``•••• 1234``."""
    return _CARD.sub(lambda m: _card_in(m.group(0)), text) if text else text


def _code_runs(text: str) -> List[Tuple[int, int]]:
    """Where ``text`` has a code-like group: 4 to 8 digits (one space or dash between groups at most), not a
    price or amount, a date, a time, a year, a phone number or part of a word; or letters and digits mixed
    (``G-123456``, ``X7K9P2``)."""
    found: List[Tuple[int, int]] = []
    for m in _RUN.finditer(text):
        run = m.group(0)
        if re.search(r"[./:,]", run):  # a date, a time, an amount, a decimal
            continue
        digits = re.sub(r"\D", "", run)
        if not 4 <= len(digits) <= 8:
            continue  # too short to be a code; 9 or more: a phone, an account or a card
        if len(digits) == 4 and run == digits and 1900 <= int(digits) <= 2099:
            continue  # a year
        before, after = text[max(0, m.start() - 6):m.start()], text[m.end():m.end() + 8]
        if before[-1:] in ("+", "#") or before[-1:].isalpha() or before.endswith("•••• "):  # or a card's last four
            continue  # an international phone, a reference number, part of a word
        if _MONEY.search(before[-3:]) or _MONEY.match(after.strip()[:8] if after.strip() else ""):
            continue  # a price or an amount
        if after[:1].isalpha():
            continue  # part of a word or a unit (10km, 3pm)
        found.append((m.start(), m.end()))
    for m in _MIXED.finditer(text):
        token = m.group(0)
        digits = sum(c.isdigit() for c in token)
        if len(token.replace("-", "")) < 5 or digits < 2 or _UNIT.match(token.replace("-", "")):
            continue
        found.append((m.start(), m.end()))
    for m in _CODE_IS.finditer(text):
        found.append((m.start(1), m.end(1)))
    return found


def _spans(text: str, sender: Optional[str] = None) -> List[Tuple[int, int]]:
    """The stretches of ``text`` that make it a verification or login message (empty: it is not one)."""
    out: List[Tuple[int, int]] = []
    text = text.replace(HIDDEN, " " * len(HIDDEN))  # what was hidden already is no word near a code
    codes = _code_runs(text)
    if codes:
        words = [(m.start(), m.end()) for m in _KEYWORDS.finditer(text)]
        for cs, ce in codes:
            for ws, we in words:
                if ws - NEAR <= ce and cs <= we + NEAR:
                    out.append((min(cs, ws), max(ce, we)))
        if sender is not None and service_sender(sender):
            out.extend(codes)
    for m in _URL.finditer(text):
        url = m.group(0)
        if not _TOKEN.search(url):
            continue
        around = text[max(0, m.start() - NEAR):m.start()]
        if _RESET_WORDS.search(url) or _RESET_WORDS.search(around) or _KEYWORDS.search(around):
            out.append((m.start(), m.end()))
    return out


def service_sender(sender: str) -> bool:
    """``sender`` (an SMS's) is a short code (3 to 6 digits) or an alphanumeric sender id (Latin letters and
    digits, no spaces, at most 11), as services send codes from; a person's number or a contact's full name
    is neither."""
    s = (sender or "").strip()
    return bool(re.fullmatch(r"\d{3,6}", s) or (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-_]{1,10}", s)
                                                and any(c.isalpha() for c in s)))


def verification(text: str, sender: Optional[str] = None) -> bool:
    """``text`` (one message; ``sender``: its SMS sender, when known) reads like a verification or login
    message."""
    return bool(text) and bool(_spans(text, sender))


def message_for_app(text: str, sender: Optional[str] = None) -> str:
    """One message as a connected app reads it: :data:`HIDDEN` when it reads like a verification or login
    message, else with card numbers cut to their last four."""
    if verification(text or "", sender):
        return HIDDEN
    return mask_cards(text or "")


def _lines(text: str) -> str:
    """``text`` of many messages (a line each, mostly): the lines a verification message spans are replaced
    by one :data:`HIDDEN` line."""
    spans = _spans(text)
    if not spans:
        return text
    lines = text.split("\n")
    starts, at = [], 0
    for line in lines:
        starts.append(at)
        at += len(line) + 1
    hide = [any(s < st + len(line) + 1 and e > st for s, e in spans) for st, line in zip(starts, lines)]
    out: List[str] = []
    for line, hidden in zip(lines, hide):
        if not hidden:
            out.append(line)
        elif not out or out[-1] != HIDDEN:
            out.append(HIDDEN)
    return "\n".join(out)


def _value(value: Any) -> Any:
    """A JSON value as an app reads it: an object whose own strings, read together, are a verification
    message is replaced by ``{"hidden": HIDDEN}``; strings elsewhere are read alone."""
    if isinstance(value, dict):
        own = "\n".join(v for v in value.values() if isinstance(v, str))
        if own and _spans(own):
            return {"hidden": HIDDEN}
        return {k: _value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_value(v) for v in value]
    if isinstance(value, str):
        return _lines(value)
    return value


def others_for_app(text: str) -> str:
    """Text other people wrote (a tool's result, many messages) as a connected app reads it: verification
    messages hidden (a JSON result by object, other text by line), card numbers cut to their last four. A
    result that framed others' text itself is guarded inside its frames (:func:`framed_for_app`)."""
    if not text:
        return text
    if _FRAME.search(text):
        return framed_for_app(text)
    return mask_cards(_guard(text))


def _guard(text: str) -> str:
    stripped = text.strip()
    if stripped[:1] in "{[":
        try:
            parsed = json.loads(stripped)
        except ValueError:
            parsed = None
        if isinstance(parsed, (dict, list)):
            guarded = _value(parsed)
            return json.dumps(guarded, ensure_ascii=False) if guarded != parsed else text
    return _lines(text)


def _masked(value: Any) -> Any:
    if isinstance(value, str):
        return mask_cards(value)
    if isinstance(value, dict):
        return {k: _masked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_masked(v) for v in value]
    return value


def value_for_app(value: Any, others: bool) -> Any:
    """A tool's result inside a connected app's work (``registry.execute``): card numbers cut to their last
    four in any text; when ``others`` (the result carries what other people wrote), verification messages
    hidden too. Anything but text, a list or an object is left as it is."""
    if isinstance(value, str):
        return others_for_app(value) if others else mask_cards(value)
    if isinstance(value, (dict, list)):
        return _masked(_value(value) if others else value)
    return value


def framed_for_app(text: str) -> str:
    """A text on its way to a connected app (``core/connector/protocol.py``): inside each frame of others'
    text (``core.text.untrusted``) verification messages hidden; card numbers cut to their last four
    everywhere. Dana's own words around the frames are left as they are."""
    if not text:
        return text
    out, at = [], 0
    for m in _FRAME.finditer(text):
        out.append(text[at:m.start(2)])
        out.append(_guard(m.group(2)))
        at = m.end(2)
    out.append(text[at:])
    return mask_cards("".join(out))
