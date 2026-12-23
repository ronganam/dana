"""The text rules of How you write, all in code (docs/style.md): which language a message is in, which
messages count as the user's own words, the hash a text is recognised by, and masking (names, numbers,
addresses, links) before anything reaches a model or the database.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Iterable, List, Optional, Set, Tuple

from core import user_locale
from core.text import carries_untrusted, redact_otp
from core.users import User

MAX_CHARS = 1200            # a longer message is pasted text, not the user talking
NAME, NUMBER, ADDRESS, LINK, MAIL = "[name]", "[number]", "[address]", "[link]", "[mail]"
PLACEHOLDER = re.compile(r"\[(?:name|number|address|link|mail)\]")

# --- Language ---------------------------------------------------------------------------

_SCRIPTS = (("he", re.compile(r"[֐-׿]")), ("ar", re.compile(r"[؀-ۿ]")), ("ru", re.compile(r"[Ѐ-ӿ]")))
_LATIN = re.compile(r"[A-Za-zÀ-ɏ]")
_SAME_SCRIPT = {"he": ("he", "yi"), "ar": ("ar", "fa", "ur"), "ru": ("ru", "uk", "bg", "sr")}
_NOT_LATIN = {c for group in _SAME_SCRIPT.values() for c in group} | {"el", "hi", "am", "th", "zh", "ja", "ko"}
# A message is in its non-Latin script from this share of its letters: people who write Hebrew mix in
# English words ("שלחתי לך את ה-invoice"), hardly ever the other way round.
OTHER_SCRIPT_SHARE = 0.35


def _letters(text: str) -> Tuple[int, List[Tuple[str, int]]]:
    bare = _MAIL_RE.sub(" ", _LINK_RE.sub(" ", PLACEHOLDER.sub(" ", text or "")))
    return len(_LATIN.findall(bare)), [(code, len(rx.findall(bare))) for code, rx in _SCRIPTS]


def language(text: str, user: Optional[User] = None) -> str:
    """The language code of ``text`` by the share of its letters in each script ("" without letters). Two
    languages of one script cannot be told apart: the script's first among the user's languages is taken."""
    latin, others = _letters(text)
    code, most = max(others, key=lambda o: o[1])
    total = latin + sum(n for _, n in others)
    if not total:
        return ""
    known = user_locale.languages(user)
    if most and most / total >= OTHER_SCRIPT_SHARE:
        return next((c for c in known if c in _SAME_SCRIPT[code]), code)
    return next((c for c in known if c not in _NOT_LATIN), "en")


def script(code: str) -> str:
    """The script a language is written in, as far as it is told apart here ("latin", "he", …)."""
    group = next((k for k, codes in _SAME_SCRIPT.items() if code in codes), "")
    return group or (code if code in _NOT_LATIN else "latin")


def mixes(text: str) -> bool:
    """``text`` uses words of two scripts."""
    latin, others = _letters(text)
    return latin >= 2 and sum(n for _, n in others) >= 2


# --- Recognising a text again --------------------------------------------------------------

def normal(text: str) -> str:
    """``text`` as it is compared: one case, single spaces, no invisible characters or closing punctuation."""
    s = "".join(ch for ch in unicodedata.normalize("NFKC", str(text or "")) if unicodedata.category(ch) != "Cf")
    return " ".join(s.casefold().split()).rstrip(" .!,;")


def digest(text: str) -> str:
    return hashlib.sha256(normal(text).encode()).hexdigest()[:32]


# --- The user's own words -------------------------------------------------------------------

# Others' messages are searched too: every pattern starts at one place of a run of characters, so none takes long.
_MAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LINK_RE = re.compile(r"(?:https?://|www\.)\S+|(?<![\w@.-])[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|co|il|me|app|dev|gov|edu|info|"
                      r"ai|ly|gl|be|uk|de|fr|ru|tv|link|shop|site|xyz)(?:/\S*)?(?![\w.])", re.I)
_LONG_DIGITS = re.compile(r"\d(?:[ \-.]?\d){6,}")
_FORWARDED = re.compile(r"^(?:\[\s*)?forwarded\b|(?<!-)-{3,}\s*forwarded message|begin forwarded message|(?<!-)-{3,}\s*הודעה שהועברה",
                        re.I)
_CODE_WORD = re.compile(r"(?=.*\d)[A-Za-z0-9-]{4,}")
_SYMBOLS = re.compile(r"[{}<>=;|\\\[\]_$]")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2764]")
WORD = re.compile(r"[^\W\d_]+(?:['’׳\"״][^\W\d_]+)*")


def own_words(text: str, limit: int = MAX_CHARS) -> str:
    """``text`` when it is the user talking, else "": dropped are forwards, links alone, codes, long
    digits, program code, others' framed text, pasted text over ``limit`` characters and texts with
    neither a letter nor an emoji."""
    s = str(text or "").strip()
    if not s or len(s) > limit or carries_untrusted(s) or "<<<" in s or _FORWARDED.search(s):
        return ""
    bare = _MAIL_RE.sub(" ", _LINK_RE.sub(" ", s)).strip()
    if not (WORD.search(bare) or EMOJI.search(bare)):
        return ""
    if _LONG_DIGITS.search(bare) or redact_otp(s) != s or (" " not in s and _CODE_WORD.fullmatch(s)):
        return ""
    if len(s) >= 40 and len(_SYMBOLS.findall(bare)) / len(s) > 0.08:
        return ""
    return s


# --- Masking ---------------------------------------------------------------------------------

# Words that are part of saved names but are words first: never masked, or (English) only when written as a name.
_WORDS = {"לי", "לו", "לך", "בן", "בת", "אבא", "אמא", "סבא", "סבתא", "אח", "אחי", "אחות", "של", "עם", "אני", "כן", "לא", "טוב",
          "יש", "אין", "זה", "מה", "מי", "הבית", "בית", "עבודה", "חדש", "ישן", "משפחה", "קבוצה", "רופא", "גן", "כל", "על", "את",
          "the", "and", "for", "from", "work", "home", "mom", "dad", "mum", "office", "new", "old", "group", "family",
          "team", "school", "doctor", "friends", "you", "all", "day", "not", "with", "his", "her", "our", "yes", "bot"}
_NAMES_TOO = {"will", "may", "mark", "hope", "grace", "joy", "art", "bill", "rose", "sun", "june", "april", "august",
              "summer", "dawn", "faith", "max", "rich", "bob", "pat", "sky", "ray", "miles", "chase", "drew", "sue"}
_PREFIXES = "ושלבכמה"
_HEBREW = _SCRIPTS[0][1]
_NUMBER_RE = re.compile(r"[+#₪$€£]?\d+(?:[.,:/\-]\d+)*%?")
_STREET_HE = re.compile(r"(?<![֐-׿])[ובלמה]{0,2}(?:רחוב|רח['׳]|שדרות|שד['׳]|סמטת|דרך)\s+[֐-׿][֐-׿\"'״׳\- ]{1,30}?\s*\d+[א-ת]?(?![֐-׿])")
_STREET_EN = re.compile(r"\b\d+[A-Za-z]?\s+(?:[A-Z][\w'.-]*\s+){1,4}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|"
                        r"Boulevard|Blvd|Way|Square|Sq)\b\.?")
_GREETED = re.compile(r"^(\s*(?:hi|hey|hello|dear|good morning|good evening|היי|הי|שלום|אהלן|בוקר טוב|ערב טוב|привет)[ ,]+)"
                      r"([^\W\d_]+)(?=\s*(?:[,!.:\n-]|$))", re.I)
_GREETED_WORDS = {"all", "there", "everyone", "again", "team", "guys", "you", "לך", "לכם", "לכולם", "רב", "מה", "שוב", "ומבורך"}
_REPEATED = re.compile(r"(\[(?:name|number)\])(?:[\s,/-]*\1)+")
_MIXED_CODE = re.compile(r"\b(?=\w*\d)(?=\w*[A-Za-z])\w{6,}\b")
_LEFT_UNSAFE = re.compile(r"\d{4,}|://|@\w+\.")


class Masker:
    """Masks names, numbers, addresses, links and mail addresses in one user's texts.

    ``people``: names of persons (each word of a name is masked, also behind Hebrew's one-letter
    prefixes); ``titles``: names of chats and groups, masked only as a whole; ``own``: the user's own
    names, left as they are (how they sign)."""

    def __init__(self, people: Iterable[str] = (), titles: Iterable[str] = (), own: Iterable[str] = ()) -> None:
        mine = {w.casefold() for n in own for w in WORD.findall(n or "")}
        self.names: Set[str] = set()
        for name in people:
            for w in WORD.findall(str(name or "")):
                w = w.casefold()
                if w not in mine and w not in _WORDS and len(w) >= (2 if _HEBREW.search(w) else 3):
                    self.names.add(w)
        whole = {" ".join(str(t or "").split()) for t in titles}
        self.titles = sorted((t for t in whole if len(t) >= 4 and WORD.search(t) and t.casefold() not in _WORDS
                              and t.casefold() not in mine), key=len, reverse=True)

    def _word(self, m: "re.Match[str]", strict: bool) -> str:
        w = m.group(0)
        key = w.casefold()
        if key in self.names:
            if _LATIN.match(w) and not w[0].isupper() and (strict or key in _NAMES_TOO):
                return w
            if key in _NAMES_TOO and not m.string[:m.start()].strip():
                return w  # the first word of a text is capitalised anyway
            return NAME
        if _HEBREW.match(w):
            for n in (1, 2):
                rest = key[n:]
                if len(rest) >= n + 1 and rest in self.names and all(c in _PREFIXES for c in key[:n]):
                    return w[:n] + NAME
        elif key.endswith(("'s", "’s")) and key[:-2] in self.names and w[0].isupper():
            return NAME + w[-2:]
        return w

    def mask(self, text: str, *, strict: bool = False) -> str:
        """``text`` masked. ``strict``: for a card's own sentences: English names only where they are written as names
        (they hold the words people are named after), and a small count stays ("about 10 words", "1-2 lines")."""
        s = str(text or "")
        s = _MAIL_RE.sub(MAIL, s)
        s = _LINK_RE.sub(LINK, s)
        for title in self.titles:
            if title.casefold() in s.casefold():
                s = re.sub(r"(?<!\w)" + re.escape(title) + r"(?!\w)", NAME, s, flags=re.I)
        s = _STREET_EN.sub(ADDRESS, _STREET_HE.sub(ADDRESS, s))
        s = _NUMBER_RE.sub(lambda m: m.group(0) if strict and re.fullmatch(r"\d{1,2}(?:[-–]\d{1,2})?", m.group(0)) else NUMBER, s)
        parts = re.split(r"(\[(?:name|number|address|link|mail)\])", s)
        s = "".join(p if PLACEHOLDER.fullmatch(p) else WORD.sub(lambda m: self._word(m, strict), p) for p in parts)
        if not strict:
            s = _GREETED.sub(self._greeted, s)
        return _REPEATED.sub(r"\1", s).strip()

    @staticmethod
    def _greeted(m: "re.Match[str]") -> str:
        who = m.group(2)
        if who.casefold() in _GREETED_WORDS or (_LATIN.match(who) and not who[0].isupper()):
            return m.group(0)
        return m.group(1) + NAME

    def example(self, text: str) -> str:
        """``text`` masked for keeping; "" when a long number, a code or a link is left in it."""
        s = str(text or "")
        if _MIXED_CODE.search(_MAIL_RE.sub(" ", _LINK_RE.sub(" ", s))):
            return ""
        masked = self.mask(s)
        return "" if unsafe(masked) or not WORD.search(PLACEHOLDER.sub(" ", masked)) else masked


def unsafe(text: str) -> bool:
    """A long number, a link or an address is still in ``text``."""
    pathlike = any("." in w[1:w.rfind("/") - 1] for w in text.split() if "/" in w[3:])     # "site.example/page"
    return bool(pathlike or _LEFT_UNSAFE.search(text) or _LINK_RE.search(text) or _MAIL_RE.search(text))


def links(text: str) -> List[str]:
    """The links and mail addresses in ``text``, without closing punctuation."""
    mails = _MAIL_RE.findall(text or "")
    rest = _MAIL_RE.sub(" ", text or "")
    return [x.rstrip(".,;:!?)\"'").casefold() for x in [*mails, *(m.group(0) for m in _LINK_RE.finditer(rest))]]


def numbers(text: str) -> List[str]:
    """The numbers in ``text`` outside links ("18:30", "1,200", "050-1234567")."""
    rest = _LINK_RE.sub(" ", _MAIL_RE.sub(" ", text or ""))
    return [m.group(0).strip("+#₪$€£%") for m in _NUMBER_RE.finditer(rest)]
