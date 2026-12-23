"""What code counts about how the user writes, per register and language (docs/style.md, "Learning"): length,
messages in a row, emoji, closing punctuation, greetings, sign-offs, laughter, usual short answers. No model."""
from __future__ import annotations

import datetime
import re
import statistics
from collections import Counter
from typing import Any, Dict, List, Sequence

from addons.style import words

BURST_SECONDS = 120
PASTED = "sample:"        # the chat of a pasted sample starts with this
_GREETINGS = ("good morning", "good evening", "hello", "morning", "dear", "hey", "hi", "yo", "בוקר טוב", "ערב טוב",
              "מה נשמע", "מה קורה", "אהלן", "שלום", "היי", "הי", "добрый день", "здравствуйте", "привет", "السلام عليكم",
              "مرحبا")
_SIGN_OFFS = ("kind regards", "best regards", "many thanks", "thank you", "regards", "thanks", "cheers", "best", "xoxo",
              "bye", "תודה רבה", "המון תודה", "תודה", "בברכה", "נשיקות", "להתראות", "ביי", "спасибо", "شكرا")
_LAUGHS = re.compile(r"ח{2,}|\b(?:ha){2,}h?\b|\b(?:he){2,}\b|\bl(?:ol|mao)\b|[😂🤣]|\b(?:ха){2,}\b|ه{3,}", re.I)


def _top(counter: Counter, least: int, limit: int) -> List[str]:
    return [k for k, n in counter.most_common(limit) if n >= least]


def _seconds(at: str) -> float:
    try:
        return datetime.datetime.fromisoformat(at).timestamp()
    except ValueError:
        return 0.0


def _in_a_row(items: Sequence[Any]) -> float:
    """How many messages the user sends one after another, on average (0: not known; pasted ones have no time of their own)."""
    items = [i for i in items if not i.to_key.startswith(PASTED)]
    by_chat: Dict[str, List[Any]] = {}
    for i in items:
        by_chat.setdefault(i.to_key, []).append(i)
    runs = 0
    for chat in by_chat.values():
        chat.sort(key=lambda i: i.at)
        before = None
        for i in chat:
            at = _seconds(i.at)
            if before is None or i.answers != before[1] or at - before[0] > BURST_SECONDS:
                runs += 1
            before = (at, i.answers)
    return round(len(items) / runs, 1) if runs else 0.0


def _said(text: str) -> str:
    """``text`` without the closing lines of a mail ("Best," and the name): where its last sentence ends."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    while len(lines) > 1 and len(lines[-1].split()) <= 3 and lines[-1][-1] not in ".!?":
        lines.pop()
    return "\n".join(lines)


def measure(items: Sequence[Any], masker: words.Masker) -> Dict[str, Any]:
    """The measures of ``items`` (``.text``, ``.at``, ``.to_key``, ``.answers``), all of one register and
    language. Every text kept in them (short answers) is masked and used at least twice."""
    texts = [i.text for i in items]
    # A message of a word or two is an answer, not prose: the usual length is that of the others.
    prose = [t for t in texts if len(t.split()) >= 3]
    lengths = [len(t) for t in (prose or texts)]
    ends: Counter = Counter()
    greetings: Counter = Counter()
    sign_offs: Counter = Counter()
    laughs: Counter = Counter()
    short: Counter = Counter()
    emoji: Counter = Counter()
    with_emoji = 0
    for t in texts:
        found = words.EMOJI.findall(t)
        with_emoji += bool(found)
        emoji.update(found)
        bare = words.EMOJI.sub("", _said(t)).replace("\ufe0f", "").strip()
        if bare:
            ends[bare[-1] if bare[-1] in ".!?" else ""] += 1
        low = t.casefold()
        hit = next((g for g in _GREETINGS if re.match(re.escape(g) + r"(?!\w)", low)), None)
        if hit:
            greetings[hit] += 1
        if len(t.split()) >= 3:
            tail = "\n".join(low.splitlines()[-3:])
            hit = next((s for s in _SIGN_OFFS if re.search(r"(?<!\w)" + re.escape(s) + r"[\s,.!]*(?:\n[^\n]{1,40})?$", tail)),
                       None)
            if hit:
                sign_offs[hit] += 1
        for laugh in _LAUGHS.findall(t):
            laughs["חחח" if laugh[0] == "ח" else laugh.casefold()] += 1
        if len(t.split()) <= 3:
            short[words.normal(t)] += 1
    kept = Counter({k: n for k, n in short.items() if k and masker.example(k) == k})
    n = max(1, len(texts))
    latin = [t for t in texts if re.match(r"[A-Za-z]", t)]
    out: Dict[str, Any] = {
        "count": len(texts), "chars": int(statistics.median(lengths)) if lengths else 0,
        "words": int(statistics.median(len(t.split()) for t in (prose or texts))) if texts else 0,
        "in_a_row": _in_a_row(items), "emoji_share": round(with_emoji / n, 2), "emoji": _top(emoji, 2, 5),
        "ends": {("none" if k == "" else k): round(v / n, 2) for k, v in ends.most_common()},
        "greeting_share": round(sum(greetings.values()) / n, 2), "greetings": _top(greetings, 2, 4),
        "sign_off_share": round(sum(sign_offs.values()) / n, 2), "sign_offs": _top(sign_offs, 2, 4),
        "laughs": _top(laughs, 2, 3), "short": _top(kept, 2, 10),
        "mixed_share": round(sum(words.mixes(t) for t in texts) / n, 2),
    }
    if latin:
        out["lower_case_share"] = round(sum(t[0].islower() for t in latin) / len(latin), 2)
    return out


def in_words(m: Dict[str, Any]) -> List[str]:
    """The measures as short plain phrases, for the page and the prompts."""
    if not m:
        return []
    ends = m.get("ends") or {}
    out = [f"about {m['words']} words a message" if m.get("words", 0) != 1 else "one word a message"]
    if m.get("in_a_row", 0) >= 1.5:
        out.append(f"{m['in_a_row']:g} messages in a row")
    if ends.get("none", 0) >= 0.6:
        out.append("mostly no full stop at the end")
    elif ends.get(".", 0) >= 0.5:
        out.append("ends with a full stop")
    if ends.get("!", 0) >= 0.25:
        out.append("often ends with !")
    share = m.get("emoji_share", 0)
    out.append("no emoji" if share < 0.03 else f"{'many' if share > 0.4 else 'some'} emoji"
               + (f" ({' '.join(m['emoji'])})" if m.get("emoji") else ""))
    if m.get("greetings") and m.get("greeting_share", 0) >= 0.1:
        out.append(f"opens with {', '.join(m['greetings'])}")
    elif m.get("greeting_share", 0) < 0.05:
        out.append("no greeting")
    if m.get("sign_offs") and m.get("sign_off_share", 0) >= 0.1:
        out.append(f"closes with {', '.join(m['sign_offs'])}")
    if m.get("laughs"):
        out.append(f"laughs {', '.join(m['laughs'])}")
    if m.get("lower_case_share", 0) >= 0.6:
        out.append("starts in lower case")
    if m.get("mixed_share", 0) >= 0.15:
        out.append("mixes two languages")
    if m.get("short"):
        out.append(f"short answers: {', '.join(m['short'][:6])}")
    return out
