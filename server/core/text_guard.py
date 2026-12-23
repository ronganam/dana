"""What a connected app never reads (docs/connector.md, "Codes and card numbers"): verification and login
messages, sign-in links, secret keys and tokens, and whole card numbers, in what other people wrote.

A net, not a guarantee. Each code-like group in a message (4 to 8 digits; letters and digits mixed; a letters-only
code right after "code") is weighed by signals, the way a person reads the message: a word that names a code
("code", "OTP", "password", "PIN", "verification", "sign in", "קוד", "אימות", "código", "код"…) close by counts
most; a weaker word ("confirm", "enter", "security", "הזן", "לזיהוי", "הרשמה"…) less; "don't share it" and "valid
for 10 minutes" count; so does the message's form (the code alone, or after a sender's name: "Microsoft: 482915";
a short message) and its sender (an SMS short code or alphanumeric sender, Telegram's service account). A message
in the first person ("I'll…"), a code for a gate, a door or a locker, and an amount of money count against. A
number right after a word that names a reference (an order, a booking, a room, a flight, "confirmation number",
"אישור הזמנה") or an amount (a deposit, a price), a date, a time, a year, a phone number or part of a word is no
code. A message that weighs enough is replaced whole by :data:`HIDDEN`. A sign-in, reset or magic link (a long
token, with a sign-in word in the link or around it) hides its message too. Text is read as written and as meant:
zero-width characters dropped, "c 0 d e" and "4 8 2 9 1 5" joined, "c0de" read as "code", digits of any script,
digits spelled out ("four one seven two") read as digits. A sign-in's number to match ("Approve with 73") counts
with a sign-in word on its line; a service's automated text ("Reply STOP") counts; the code alone in its sentence
after a name ("Uber: 4417.") counts as alone. What it catches, measured: docs/connector.md, "Codes and card
numbers".

Whatever the words around them, secret keys and tokens of known shapes (``ghp_…``, ``sk-…``, ``xoxb-…``, AWS
keys, JWTs, private keys) become :data:`SECRET_HIDDEN`, and a card number (13 to 19 digits, spaces, dashes, dots,
slashes or underscores between groups, passing the Luhn check) is cut to its last four digits, in every result;
only digits inside what is an identifier by its shape are left (:data:`_ID_SHAPED`), and an id field of a structured
result is never read as text (:func:`_masked`).

Only what goes to a connected app passes through here: ``registry.execute`` inside an app's work (a direct
call, a held call once approved, an ``ask_dana`` run, a watch the app made), every step's prompt of Dana's agent
working for an app (``core/agent.py``), and the connector's way out (``core/connector/protocol.py``). Dana's own
agent reads every message as it is.
"""

from __future__ import annotations

import bisect
import json
import re
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple

HIDDEN = "[A verification or login message was hidden from this app.]"
SECRET_HIDDEN = "[a secret key or token was hidden from this app]"
# Telegram's own service account: login codes and new-login warnings.
TELEGRAM_SERVICE_ID = 777000
# How far (characters) a word may be from a code-like group to count as about it.
NEAR = 60
# How much of a line is read on each side of a code-like group or a link: longer than any message a service sends, and
# one endless line full of them doesn't take seconds.
LINE = 400
# How much a code-like group must weigh for its message to be hidden.
ENOUGH = 2

_HE = "\u05d0-\u05ea"
_PFX = rf"(?<![{_HE}])[ובלהמשכ]{{0,3}}"  # Hebrew's one-letter prefixes
_NOT_HE = rf"(?![{_HE}])"


def _words(latin: str, hebrew: str, other: str = "") -> re.Pattern:
    return re.compile(rf"\b(?:{latin})\b" + (rf"|{_PFX}(?:{hebrew}){_NOT_HE}" if hebrew else "")
                      + (rf"|(?<!\w)(?:{other})(?!\w)" if other else ""), re.IGNORECASE)


# Words that name a code (they weigh most).
_STRONG = _words(
    r"codes?|otp|passcodes?|pass\s?code|passwords?|passwd|pins?|verify|verifying|verification|verified"
    r"|sign[\s-]?in|signin|log[\s-]?in|login|logon|2fa|mfa|two[\s-]?factor|2[\s-]?step|two[\s-]?step"
    r"|one[\s-]?time|authenticat\w*|auth|tokens?",
    r"קוד|הקוד|אימות|לאמת|סיסמ[הא]|סיסמת[\u05d0-\u05ea]*|התחברות|להתחבר|חד[\s-]?פעמי[\u05d0-\u05ea]*|הזדהות|כניסה",
    r"código|codigo|clave|contraseña|verificación|mot de passe|vérification|passwort|bestätigungscode|anmeldecode"
    r"|codice|senha|код|кода|пароль|подтверждени\w*|رمز|كود|كلمة المرور"
    # the roots most languages build these words on: kod / kode / kodu (Polish, Indonesian, Turkish, Nordic…),
    # verif- / weryfik- / doğrula-, parol / passw-
    r"|k[oó]d[a-ząęıüşğ]{0,5}|verifi\w*|weryfik\w*|doğrula\w*|parol\w*|passw\w*")
# Chinese, Japanese and Korean words for a code: no spaces around them to look for.
_STRONG = re.compile(_STRONG.pattern + r"|验证码|校验码|动态码|動態碼|驗證碼|認証コード|確認コード|인증번호|인증 ?코드",
                     re.IGNORECASE)
# Words that make a code-like group likely one (they weigh less).
_WEAK = _words(
    r"confirm|confirmation|security|secure|enter|type|access|validate|validation|identify|identification"
    r"|register|registration|activate|activation",
    r"אישור|לאשר|אבטחה|הזן|הזינו|הזיני|הקש|הקישו|הקלד|הקלידו|זיהוי|הרשמה|רישום|גישה",
    r"ingresa|introduce|saisissez|введите|eingeben")
_USE = re.compile(r"\b(?:use|enter|type|הזן|הזינו|הקש)\W{0,3}$", re.IGNORECASE)  # "use 482915"
_NO_SHARE = re.compile(
    r"(?:don'?t|do not|never|not to)\s+(?:share|give|forward|tell|send)|will never ask|nobody else|no one else"
    r"|אל\s+ת(?:מסור|מסרו|עביר|עבירו|שתף|שתפו|גלה)|אין\s+ל(?:מסור|העביר|שתף)|לא\s+ל(?:מסור|העביר)"
    r"|no lo compartas|ne le partagez|никому не|не сообщайте|nicht weiter", re.IGNORECASE)
_VALID = re.compile(r"valid (?:for|until)|expires? (?:in|at|after)|expiring|בתוקף|תקף ל|יפוג|válido|действителен",
                    re.IGNORECASE)
_FIRST_PERSON = re.compile(rf"\b(?:i|i'm|i'll|i've|we're|we'll|let's|im)\b|{_PFX}(?:אני|אנחנו|אגיע|נגיע|אשלח)"
                           rf"{_NOT_HE}", re.IGNORECASE)
_PHYSICAL = _words(r"gates?|doors?|building|lobby|lockers?|intercom|parking|garage|entrance|alarm|keypad|mailbox"
                   r"|elevator|lift",
                   r"שער|דלת|בניין|לובי|לוקר|אינטרקום|חניה|חנייה|חניון|מעלית|אזעקה|תיבת דואר")
_REFERENCE = _words(
    r"order|orders|booking|reservation|ref|reference|invoice|receipt|ticket|tracking|shipment|parcel no"
    r"|flight|room|apartment|apt|unit|floor|seat|case|policy|account no|customer|member|claim|serial"
    r"|confirmation\s+(?:number|no\.?|#)|confirmation\s+id|order\s+number",
    r"הזמנה|הזמנתך|אסמכתא|חשבונית|קבלה|משלוח|מעקב|טיסה|דירה|חדר|קומה|מושב|תיק|פוליסה|לקוח|מספר אישור|מס'")
_MONEY_WORD = _words(r"deposit|price|prices|cost|costs|paid|pay|payment|total|balance|rent|fee|fees|amount|salary"
                     r"|refund|budget|charged|charge|bill|owe|owes",
                     r"מחיר|תשלום|סכום|פיקדון|פקדון|יתרה|עלות|שכר|החזר|חיוב|שילמתי|שולם")
_MONEY = re.compile(r"[₪$€£%]|ש[\"״]ח|\b(?:nis|ils|usd|eur|gbp|shekels?|dollars?|percent)\b", re.IGNORECASE)
# "code" that names no secret: a dress code, a promo code, a code review.
_DRESS = re.compile(r"(?:dress|promo|promotional|discount|coupon|voucher|referral|zip|postal|area|country|source|qr"
                    r"|bar|tracking|colou?r|error|status|tax|product|sku|order|school|institution|branch|class|course|item"
                    r"|station|airport|country|language|dialing|bank|swift|iban)\s*codes?|code\s+(?:review|freeze|red|blue"
                    r"|name|base|style)|קוד\s+(?:הנחה|קופון|קופה|לבוש|מוצר|שגיאה|מוסד|סניף|בנק)|סמל\s+מוסד",
                    re.IGNORECASE)
# "code: ABCDEF", "הקוד הוא KXQ-PLM", "your code is kxqplm": letters only count right after a word for a code.
_CODE_IS = re.compile(rf"(?:\b(?:codes?|otp|passcodes?|pin)\b|{_PFX}קוד{_NOT_HE}|código|код)\s*"
                      r"(?:is|הוא|es|est)?\s*[:\-]?\s*([A-Za-z]{3,5}-[A-Za-z]{3,5}|[A-Za-z]{6,10})\b", re.IGNORECASE)
# The number a sign-in asks to match or pick on another device: two or three digits right after "approve with",
# "tap", "select"… (counted only when a sign-in word is on the line).
_MATCH_NUMBER = re.compile(r"\b(?:approve|confirm|tap|select|choose|pick|enter)\s+(?:with\s+|the\s+number\s+)?(\d{2,3})"
                           r"\b(?![.,:/]\d)", re.IGNORECASE)
_SALE = _words(r"off|discount|sale|promo|coupon|voucher|deal", r"הנחה|מבצע|קופון|שובר")
_RESET_WORDS = re.compile(r"sign[\s_-]?in|signin|log[\s_-]?in|login|reset|verify|verification|magic|password|passwd"
                          r"|auth|otp|sso|session|activate|activation|confirm|invite|one[\s_-]?time"
                          rf"|{_PFX}(?:התחברות|כניסה|איפוס|אימות|סיסמ)", re.IGNORECASE)
_LINK_HOST = re.compile(r"^https?://(?:[\w-]+\.)*(?:accounts?|auth|login|signin|sso|id|identity|secure)[\w-]*\.",
                        re.IGNORECASE)
_LINK_PARAM = re.compile(r"[?&#](?:t|k|key|token|code|otp|auth|sig|signature|access_token|id_token|magic)=",
                         re.IGNORECASE)
_LINK_AROUND = re.compile(r"to (?:continue|proceed|access|log|sign|finish|complete)|this link|the link|expires?"
                          r"|valid for|tap|click|press|בקישור|הקישור|להמשך|לחצו|לחץ", re.IGNORECASE)
_MEETING = re.compile(r"meeting|join|webinar|zoom|teams|meet\b|call\b|פגישה|ישיבה|זום|שיחה", re.IGNORECASE)
_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z0-9_\-]{16,}")
# A run of digits with single separators: what it holds decides whether it is a code.
_RUN = re.compile(r"\d+(?:[ \-./:,]\d+)*")
_MIXED = re.compile(r"(?<![\w-])(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9]{1,12}(?:-[A-Za-z0-9]{1,12})?"
                    r"(?![\w-])")
_UNIT = re.compile(r"^\d+(?:km|kg|gb|mb|tb|kb|pm|am|st|nd|rd|th|x|p|k|m|g|ml|cm|mm|h|hr|hrs|min|s|sec|kw|w|v|mah"
                   r"|hz|fps|d|y|yr|yrs|mo)$", re.IGNORECASE)
_FRAME = re.compile(r"<<<UNTRUSTED_TEXT ([0-9a-f]{8})\n(.*?)\nUNTRUSTED_TEXT \1>>>", re.S)
_ZERO_WIDTH = re.compile(r"[\u00ad\u200b-\u200f\u2060-\u2064\ufeff]")
# Letters or digits one by one, a space between ("c o d e", "4 8 2 9 1 5"): read joined.
_SPACED = re.compile(r"(?<!\S)(?:\w ){2,}\w(?!\S)")
_LEET = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
_LEET_AT = re.compile(r"(?<=[A-Za-z])[013457@$](?=[A-Za-z])")
_LIST_HEAD = re.compile(r"^\s*(?:[-*•·]\s*)?(?:\[[^\]\n]{0,40}\]\s*)?")

# Secret keys and tokens of a known shape: hidden wherever they are.
_SECRET = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_\-]{20,}"
    r"|sk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_\-]{20,}|[rs]k_(?:live|test)_[A-Za-z0-9]{16,}"
    r"|xox[abposr]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{35}"
    r"|ya29\.[0-9A-Za-z_\-]{20,}|npm_[A-Za-z0-9]{36}|hf_[A-Za-z0-9]{30,}|SG\.[\w-]{16,}\.[\w-]{16,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)
# A card number: groups of digits, one or two spaces or a dash, dot, slash or underscore between them. Glued to a
# letter it is still a card ("Visa4580…", "4580…USD").
_CARD = re.compile(r"(?<![\d.,/])\d+(?:(?: {1,2}|\s?[\-./_]\s?)\d+)*(?![.,/]?\d)")
# What is an identifier by its shape, whose digits pass Luhn now and then and must reach the app whole: a token of
# lowercase hex of 20 characters or more with a letter in it, or a uuid with its dashes (a held call's id, its
# ``call-<hex>`` form, a record's id: ``uuid4().hex``); digits right before ``@`` and a name (a WhatsApp chat or
# message id, ``120363…@g.us``, ``…@lid``; an address). A card glued to anything else is a card.
_ID_SHAPED = re.compile(r"(?<![0-9A-Za-z])(?:(?=[0-9]*[a-f])[0-9a-f]{20,}"
                        r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?![0-9A-Za-z])"
                        r"|(?<![0-9A-Za-z])\d+(?=@[A-Za-z])")
_ID_KEY = re.compile(r"(?:^|_)id$")
_CARD_SEP = re.compile(r"( {1,2}|\s?[\-./_]\s?)")


def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _card_in(run: str) -> str:
    """``run`` (groups of digits and separators) with the card number in it cut to its last four: the longest
    stretch of whole groups that holds 13 to 19 digits and passes the Luhn check."""
    parts = _CARD_SEP.split(run)
    groups, seps = parts[0::2], parts[1::2]
    best: Optional[Tuple[int, int]] = None
    for i in range(len(groups)):
        end, size = i, 0  # no further than a card is long, or a long run of short groups takes seconds
        while end < len(groups) and size + len(groups[end]) <= 19:
            size += len(groups[end])
            end += 1
        for j in range(end, i, -1):
            digits = "".join(groups[i:j])
            if 13 <= len(digits) <= 19 and len(set(digits)) > 1 and _luhn(digits):
                if best is None or j - i > best[1] - best[0]:
                    best = (i, j)
                break
    if best is None:
        return run
    i, j = best
    head = "".join(g + seps[k] for k, g in enumerate(groups[:i]))
    tail = "".join(seps[k - 1] + groups[k] for k in range(j, len(groups)))
    return f"{head}•••• {''.join(groups[i:j])[-4:]}{tail}"


def mask_cards(text: str) -> str:
    """``text`` with every card number (13 to 19 digits, spaces, dashes, dots, slashes or underscores between
    groups, Luhn) cut to its last four digits: ``•••• 1234``. Digits inside an identifier by its shape
    (:data:`_ID_SHAPED`) are left."""
    if not text:
        return text
    ids = [m.span() for m in _ID_SHAPED.finditer(text)]

    def cut(m: "re.Match[str]") -> str:
        if any(a <= m.start() and m.end() <= b for a, b in ids):
            return m.group(0)
        return _card_in(m.group(0))
    return _CARD.sub(cut, text)


def mask_secrets(text: str) -> str:
    """``text`` with secret keys and tokens of a known shape replaced by :data:`SECRET_HIDDEN`, and card numbers
    cut to their last four (:func:`mask_cards`)."""
    if not text:
        return text
    return mask_cards(_SECRET.sub(SECRET_HIDDEN, text))


_DIGIT_WORDS = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
                "seven": "7", "eight": "8", "nine": "9"}
# Four or more digits spelled out ("four one seven two nine three"): read as the digits.
_SPELLED = re.compile(r"\b(?:(?:" + "|".join(_DIGIT_WORDS) + r")[\s,-]+){3,}(?:" + "|".join(_DIGIT_WORDS) + r")\b",
                      re.IGNORECASE)


def _read(text: str) -> Tuple[str, str]:
    """``text`` as meant (zero-width characters dropped, spaced-out letters and digits joined, digits spelled out
    read as digits), and the same with digits inside words read as letters ("c0de"), for the words. Lines stay
    where they are."""
    text = _SPELLED.sub(lambda m: "".join(_DIGIT_WORDS[w.lower()] for w in re.findall(r"[A-Za-z]+", m.group(0))),
                        text)
    base = _SPACED.sub(lambda m: m.group(0).replace(" ", ""), _ZERO_WIDTH.sub("", text))
    return base, _LEET_AT.sub(lambda m: _LEET[m.group(0)], base)


def _strong_before(words: str, at: int) -> bool:
    """A word for a code ends within a few characters before ``at`` ("code: 2024", "OTP is 1999")."""
    before = words[max(0, at - 16):at]
    return bool(re.search(rf"(?:{_STRONG.pattern})\W*(?:is|הוא|es|est)?\W*$", before, re.IGNORECASE))


def _line(text: str, start: int, end: int) -> Tuple[int, int]:
    """Where the line of ``text`` around ``start``..``end`` is, about :data:`LINE` characters on each side at most, the same
    for neighbours in a long line (in steps of 100, so that it is read once for all of them)."""
    floor, top = max(0, start // 100 * 100 - LINE), min(len(text), (end // 100 + 1) * 100 + LINE)
    after = text.find("\n", end, top)
    return text.rfind("\n", floor, start) + 1 or floor, after if after >= 0 else top


def _is_reference(words: str, start: int) -> bool:
    """A number at ``start`` names a reference or an amount: such a word just before it ("order 4829157",
    "deposit is 4500", "אישור הזמנה 482915"), with no word for a code between."""
    before = words[max(0, start - 40):start]
    for pattern in (_REFERENCE, _MONEY_WORD):
        last = None
        for last in pattern.finditer(before):
            pass
        if last is not None and not _STRONG.search(before[last.end():]):
            return True
    after = re.match(r"\W*(?:\w+\W+){0,4}", words[start:start + 40])
    return bool(after and _MONEY_WORD.search(after.group(0)))  # "4500 in the amount field"


def _code_runs(base: str, words: str) -> List[Tuple[int, int]]:
    """Where ``base`` has a code-like group: 4 to 8 digits (9 or 10, or a year, right after a word for a code;
    one space or dash between groups at most), not a price or an amount, a reference, a date, a time, a year, a
    phone number or part of a word; or letters and digits mixed (``G-123456``, ``X7K9P2``); or letters right
    after a word for a code (``KXQPLM``, ``kxqplm``)."""
    found: List[Tuple[int, int]] = []
    for m in _RUN.finditer(base):
        run = m.group(0)
        if re.search(r"[./:,]", run):  # a date, a time, an amount, a decimal
            continue
        digits = re.sub(r"\D", "", run)
        strong = _strong_before(words, m.start())
        if not (4 <= len(digits) <= 8 or strong and len(digits) <= 10):
            continue  # too short to be a code; 9 or more: a phone, an account or a card
        if len(digits) == 4 and run == digits and 1900 <= int(digits) <= 2099 and not strong:
            continue  # a year
        before, after = base[max(0, m.start() - 6):m.start()], base[m.end():m.end() + 8]
        if before[-1:] in ("+", "#") or before[-1:].isalpha() or before.endswith("•••• "):  # or a card's last four
            continue  # an international phone, a reference number, part of a word
        if _MONEY.search(before[-3:]) or _MONEY.match(after.strip()[:8] if after.strip() else ""):
            continue  # a price or an amount
        if after[:1].isalpha():
            continue  # part of a word or a unit (10km, 3pm)
        if not strong and _is_reference(words, m.start()):
            continue
        found.append((m.start(), m.end()))
    for m in _MIXED.finditer(base):
        token = m.group(0)
        digits = sum(c.isdigit() for c in token)
        if len(token.replace("-", "")) < 5 or digits < 2 or _UNIT.match(token.replace("-", "")):
            continue
        if not _strong_before(words, m.start()) and _is_reference(words, m.start()):
            continue
        found.append((m.start(), m.end()))
    for m in _MATCH_NUMBER.finditer(words):  # a sign-in's number to match ("Approve with 73 on your phone")
        if _STRONG.search(words[slice(*_line(words, m.start(), m.end()))]):
            found.append((m.start(1), m.end(1)))
    for m in _CODE_IS.finditer(words):
        token = base[m.start(1):m.end(1)]
        if _DRESS.search(words[max(0, m.start() - 14):m.end()]):
            continue
        letters = token.replace("-", "")
        vowels = sum(c in "aeiouyAEIOUY" for c in letters) / max(1, len(letters))
        if "-" in token or token.isupper() and vowels <= 0.34 or vowels <= 0.2:
            found.append((m.start(1), m.end(1)))
    return found


_AUTOMATED = re.compile(r"reply\s+stop|stop\s+to\s+(?:unsubscribe|opt|end|cancel)|unsubscribe|msg\s*&\s*data"
                        r"|להסרה|הסרה\s+השב", re.IGNORECASE)


def _sentence(line: str, code: str) -> str:
    """The sentence of ``line`` that holds ``code`` ("Uber: 4417" of "Uber: 4417. Reply STOP to unsubscribe")."""
    at = line.find(code)
    if at < 0:
        return line
    stops = [e + 2 for e in (line.rfind(p, 0, at) for p in (". ", "! ", "? ")) if e >= 0]
    start = max(stops) if stops else 0
    ends = [e for e in (line.find(p, at + len(code)) for p in (". ", "! ", "? ")) if e >= 0]
    return line[start:min(ends) + 1 if ends else len(line)]


class _Signs(NamedTuple):
    """What the words of a line say about any code in it."""
    strong: bool
    dress: bool
    no_share: bool
    valid: bool
    automated: bool
    sale: bool
    first_person: bool
    money: bool


def _signs(line: str, line_words: str) -> _Signs:
    return _Signs(*(bool(p.search(line_words)) for p in (_STRONG, _DRESS, _NO_SHARE, _VALID, _AUTOMATED, _SALE, _FIRST_PERSON)),
                  bool(_MONEY.search(line)))


def _weight(base: str, words: str, line: str, signs: _Signs, code: Tuple[int, int], service: bool,
            near: List[Tuple[int, int, int]]) -> int:
    """How much the code-like group ``code`` in ``line`` weighs as a verification code (:data:`ENOUGH` hides)."""
    cs, ce = code
    weight = 0
    strong = [w for w in near if w[2] == 2]
    if strong:
        weight += 2
    elif signs.strong and not signs.dress:
        weight += 1
    if any(w[2] == 1 for w in near) or _USE.search(words[max(0, cs - 12):cs]):
        weight += 1
    around = words[max(0, cs - NEAR):ce + NEAR]
    if signs.no_share or _NO_SHARE.search(around):
        weight += 2
    if signs.valid:
        weight += 1
    if service:
        weight += 2
    if signs.automated:
        weight += 1  # a service's automated text ("Reply STOP to unsubscribe")
    head = _sentence(_LIST_HEAD.sub("", line, count=1), base[cs:ce])
    rest = head.replace(base[cs:ce], " ", 1).strip(" .!:-–—")
    if signs.dress or signs.sale and not base[cs:ce].replace(" ", "").isdigit():
        weight -= 2  # a promo code, a discount (SUMMER2024: an OTP is digits)
    elif not rest or (len(rest.split()) <= 2 and not re.search(r"\d", rest) and head.split(base[cs:ce])[0].rstrip()
                    .endswith((":", "-", "–"))):
        # the code alone, or after a sender's name ("Microsoft: 482915"); four digits alone weigh less
        weight += 2 if len(re.sub(r"\W", "", base[cs:ce])) >= 5 else 1
    elif weight > 0 and len(line.split()) <= 12:
        weight += 1  # a short message with a sign of a code
    if signs.first_person:
        weight -= 1
    if _PHYSICAL.search(around):
        weight -= 2  # a code for a gate, a door, a locker: not an account's
    if signs.money:
        weight -= 1
    return weight


def _secret_link(base: str, words: str, m: re.Match) -> bool:
    """The URL ``m`` is a sign-in, reset or magic link: it carries a long token, and a sign-in word is in the
    link (its host, its path, a parameter named for a token) or around it."""
    url = m.group(0)
    tokens = [t for t in _TOKEN.findall(url) if re.search(r"\d", t) or len(t) >= 24]
    if not tokens:
        return False
    if _RESET_WORDS.search(url) or _LINK_HOST.search(url) or _LINK_PARAM.search(url):
        return True
    line = words[slice(*_line(words, m.start(), m.end()))]
    if _MEETING.search(line):
        return False  # a meeting's link ("Login to the meeting: …zoom…?pwd=…")
    around = words[max(0, m.start() - NEAR):m.start()] + " " + words[m.end():m.end() + 30]
    return bool(_RESET_WORDS.search(around) or _STRONG.search(around)
                or _LINK_AROUND.search(around) and len(line.split()) <= 15)


def _hidden_lines(text: str, sender: Optional[str] = None) -> Set[int]:
    """The lines of ``text`` that make up a verification or login message (empty: there is none)."""
    if not text:
        return set()
    base, words = _read(text.replace(HIDDEN, " "))  # what was hidden already is no word near a code
    starts = [0] + [i + 1 for i, c in enumerate(base) if c == "\n"]

    def line_of(at: int) -> int:
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= at:
                lo = mid
            else:
                hi = mid - 1
        return lo

    hidden: Set[int] = set()
    service = sender is not None and service_sender(sender)
    codes = _code_runs(base, words)
    if codes:
        found = [(m.start(), m.end(), 2) for m in _STRONG.finditer(words) if not _DRESS.search(
            words[max(0, m.start() - 14):m.end() + 8])] + [(m.start(), m.end(), 1) for m in _WEAK.finditer(words)]
        found.sort()
        at_start, longest = [w[0] for w in found], max((w[1] - w[0] for w in found), default=0)
        read: Dict[Tuple[int, int], _Signs] = {}
        for cs, ce in codes:
            close = found[bisect.bisect_left(at_start, cs - NEAR - longest):bisect.bisect_right(at_start, ce + NEAR)]
            near = [w for w in close if cs <= w[1] + NEAR]
            at = _line(base, cs, ce)
            line = base[slice(*at)]
            if at not in read:
                read[at] = _signs(line, words[slice(*at)])
            if _weight(base, words, line, read[at], (cs, ce), service, near) >= ENOUGH:
                first = min([cs] + [w[0] for w in near])
                last = max([ce] + [w[1] for w in near])
                hidden.update(range(line_of(first), line_of(max(first, last - 1)) + 1))
    for m in _URL.finditer(base):
        if _secret_link(base, words, m):
            hidden.add(line_of(m.start()))
    return hidden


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
    return bool(text) and bool(_hidden_lines(text, sender))


def message_for_app(text: str, sender: Optional[str] = None) -> str:
    """One message as a connected app reads it: :data:`HIDDEN` when it reads like a verification or login
    message, else with secret keys hidden and card numbers cut to their last four."""
    if verification(text or "", sender):
        return HIDDEN
    return mask_secrets(text or "")


def _lines(text: str) -> str:
    """``text`` of many messages (a line each, mostly): the lines a verification message spans are replaced
    by one :data:`HIDDEN` line."""
    hide = _hidden_lines(text)
    if not hide:
        return text
    out: List[str] = []
    for i, line in enumerate(text.split("\n")):
        if i not in hide:
            out.append(line)
        elif not out or out[-1] != HIDDEN:
            out.append(HIDDEN)
    return "\n".join(out)


def _value(value: Any) -> Any:
    """A JSON value as an app reads it: an object whose own strings, read together, are a verification
    message is replaced by ``{"hidden": HIDDEN}``; strings elsewhere are read alone."""
    if isinstance(value, dict):
        own = "\n".join(v for v in value.values() if isinstance(v, str))
        if own and _hidden_lines(own):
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
    return mask_secrets(_guard(text))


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
    """``value`` with secrets and card numbers hidden in its text; an id field (``id``, ``action_id``,
    ``chat_id``…) is an identifier, not text someone wrote, and is left whole."""
    if isinstance(value, str):
        return mask_secrets(value)
    if isinstance(value, dict):
        return {k: v if isinstance(v, str) and isinstance(k, str) and _ID_KEY.search(k) else _masked(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [_masked(v) for v in value]
    return value


def value_for_app(value: Any, others: bool) -> Any:
    """A tool's result inside a connected app's work (``registry.execute``): card numbers cut to their last
    four in any text; when ``others`` (the result carries what other people wrote), verification messages
    hidden too. Anything but text, a list or an object is left as it is."""
    if isinstance(value, str):
        return others_for_app(value) if others else mask_secrets(value)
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
    return mask_secrets("".join(out))


def messages_for_app(messages: List[Any]) -> List[Any]:
    """The prompt of one step of work done for a connected app (core/agent.py, the one place each step's
    messages are assembled): every text in it as :func:`framed_for_app` leaves it (verification messages
    hidden inside each frame of others' text: an event that fired the app's watch, earlier fires, a context;
    card numbers cut everywhere). Dana's own words around the frames are left as they are."""
    out: List[Any] = []
    for message in messages:
        if not isinstance(message, dict):
            out.append(message)
            continue
        content = message.get("content")
        if isinstance(content, str):
            message = {**message, "content": framed_for_app(content)}
        elif isinstance(content, list):
            message = {**message, "content": [
                {**part, "text": framed_for_app(part["text"])} if isinstance(part, dict)
                and isinstance(part.get("text"), str) else part for part in content]}
        out.append(message)
    return out
