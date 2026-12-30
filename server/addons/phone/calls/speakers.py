"""Who said what in a call: from voices (``spk:0``, ``spk:1``) to names.

The speech model tells the voices of a recording apart but not whose they are
(``core.llm.transcribe_turns``), and numbers them anew in every part of a long
call. :func:`name_voices` asks a small model (purpose ``call_speakers``) who
each voice is, from what is said and what Dana knows of the user: who is called
by name, what each voice says about itself, who called whom. When it cannot
tell, who normally speaks first in a call decides (:func:`by_direction`).

The transcript is one "Name: words" line per turn; the web page and the app
show it as a conversation, and the call analysis goes by the names.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from core import budget, llm, user_profile
from core.text import untrusted
from core.users import User
from addons.phone.calls.context import known_people
from addons.phone.calls.values import text

logger = logging.getLogger(__name__)

Turn = Tuple[str, str]  # (voice, words); voice "" when unknown
Part = Union[List[Turn], str]  # a stretch of the call: its turns, or plain words when the voices were not told apart

# What the model reads of each part: enough to know the voices.
PROMPT_CHARS = 6000
# The app reads a name of up to 28 characters, with a letter in it, before the colon.
MAX_NAME = 28
NAMELESS = ("", "someone else", "unknown")
_NAMED = re.compile(r"^[^:\n]{1,32}: \S")


def is_named(transcript: Optional[str]) -> bool:
    """Whether a stored transcript says who said what (two lines or more, most of them "Name: words")."""
    lines = [line for line in (transcript or "").splitlines() if line.strip()]
    return len(lines) > 1 and 2 * sum(bool(_NAMED.match(line)) for line in lines) > len(lines)


def split_line(line: str) -> Tuple[str, str]:
    """A transcript line as (name, words); the name "" when it has none."""
    return tuple(line.split(": ", 1)) if _NAMED.match(line) else ("", line)  # type: ignore[return-value]


def shown_names(user: Optional[User], call: Dict[str, Any]) -> Tuple[str, str]:
    """What the user and the contact are called in this call's transcript."""
    me = _clean_name(user_profile.for_user(user).first_name) or "Me"
    contact = _clean_name(call.get("contact"))
    return me, contact if contact and contact.casefold() not in ("unknown", me.casefold()) else "The other side"


def _clean_name(name: Any) -> str:
    """``name`` as the start of a line; "" for one without a letter (a phone number)."""
    short = " ".join(re.sub(r"[:\[\]]", " ", str(name or "")).split())[:MAX_NAME].strip()
    return short if any(c.isalpha() for c in short) else ""


def _join(turns: List[Turn]) -> List[Turn]:
    """Turns of the same voice in a row as one."""
    out: List[Turn] = []
    for who, words in turns:
        words = " ".join(words.split())
        if out and out[-1][0] == who:
            out[-1] = (who, f"{out[-1][1]} {words}")
        else:
            out.append((who, words))
    return out


def names_said(user: Optional[User], call: Dict[str, Any]) -> Tuple[str, ...]:
    """The names a call turns on, for the speech model to hear right: the user's (in every script) and the contact's."""
    mine = [user.name.split()[0] if user.name.split() else "", *re.split(r"[,;]", user.other_names or "")] if user else []
    contact = str(call.get("contact") or "")
    return tuple(n.strip() for n in [*mine, "" if contact == "Unknown" else contact] if n.strip())


def by_direction(voices: List[str], direction: Optional[str]) -> Dict[str, str]:
    """voice → ``user`` / ``contact`` for the voices of the call's first part, in the order they speak: whoever
    is called answers first. {} when the direction is unknown or there are not two voices."""
    first = {"incoming": "user", "outgoing": "contact"}.get((direction or "").lower())
    if not first or len(voices) != 2:
        return {}
    return {voices[0]: first, voices[1]: "contact" if first == "user" else "user"}


def _schema() -> Dict[str, Any]:
    s = {"type": "string"}
    return {"type": "object", "properties": {"voices": {"type": "array", "items": {"type": "object", "properties": {
        "voice": s,
        "evidence": s,  # before the answer: it is what the answer rests on
        "who": {"type": "string", "enum": ["user", "contact", "other", "unknown"]},
        "name": s,
    }, "required": ["voice", "evidence", "who", "name"]}}}, "required": ["voices"]}


def build_prompt(user: Optional[User], parts: List[List[Turn]], call: Dict[str, Any]) -> str:
    """The question who each voice of ``parts`` (voices named "V1", "V2"… across the call) is."""
    who = user_profile.for_user(user)
    me, contact = who.first_name or "the user", call.get("contact") or "unknown"
    direction = {"incoming": f"{contact} called {me}, so {me} normally speaks first (answering)",
                 "outgoing": f"{me} called {contact}, so {contact} normally speaks first (answering)",
                 }.get((call.get("direction") or "").lower(), "who called is unknown")
    people = "\n".join(f"- {p}" for p in known_people(user))
    shown = []
    for i, turns in enumerate(parts):
        lines = "\n".join(f"{voice or '?'}: {words}" for voice, words in turns)[:PROMPT_CHARS]
        shown.append(f"[Part {i + 1} of {len(parts)}]\n{lines}" if len(parts) > 1 else lines)
    several = ("\nThe call was transcribed in parts, one after the other, and the voices are numbered anew in each: "
               "the same person has another number in every part." if len(parts) > 1 else "")
    about = f"\nAbout {me}:\n{who.context}\n" if who.context else ""
    return f"""A phone call recorded on {who.name or me}'s phone was transcribed, and its voices were told apart by sound. Say who each voice is.

The user: {who.called or me} ("{who.pronoun}").
{about}The other side, as saved on the phone: "{contact}".
The call: {direction}.
{("People they know:" + chr(10) + people + chr(10)) if people else ""}{several}
For every voice (V1, V2…): evidence (one short sentence), who, and name.
- who: "user" ({me}), "contact" (the other side), "other" (a third person near one of the phones, or a recorded message or menu), "unknown" (nothing tells).
  With two voices, one is {me} and the other the contact, unless it is plain that another person answered for the contact or that a recording speaks. That the contact's name is mentioned does not make a voice someone else: people say their own names, too.
- name: for "other", the name said in the call, or a short description in English ("Recorded message", "Someone else"); else "".

What tells, strongest first:
- Someone called by name is not the one speaking: a voice that says "{me}" to the other is not {me}. A voice that introduces itself ("it's …", "… speaking") is that person.
- What a voice says about its own life, work, home, family or plans, against what is known above.
- The words for a mother, brother, love or a customer: who would say them to whom.
- In a language with grammatical gender, the forms a voice uses for itself and the forms the other uses to address it.
- Who called: a call's reason normally comes from the caller, and whoever was called normally speaks first. The recording can start late, so this alone gives way to the rest.
Names are often misheard: one that sounds like {me}'s or the contact's is most likely theirs, and one odd name does not outweigh the rest of what a voice says.
The sound was split by a machine: one person can have two numbers, when that is what the words say.

{untrusted("the recorded call", chr(10).join(shown))}"""


def _read(answer: Dict[str, Any], voices: List[str]) -> Dict[str, Tuple[str, str]]:
    """voice → (who, name) from the model's answer, for the voices there are."""
    out: Dict[str, Tuple[str, str]] = {}
    for v in answer.get("voices") or []:
        ids = re.findall(r"V\d+", text(v.get("voice")).upper()) if isinstance(v, dict) else []
        voice = ids[-1] if ids else ""
        if voice in voices and v.get("who") in ("user", "contact", "other"):
            out[voice] = (v["who"], text(v.get("name")))
    return out


async def _who(user: Optional[User], parts: List[List[Turn]], call: Dict[str, Any],
               ref: str, from_start: bool) -> Dict[str, Tuple[str, str]]:
    """voice → (who, name). A voice nobody could name is missing. ``from_start``: ``parts`` begin where the call does."""
    of_part = [list(dict.fromkeys(v for v, _ in turns if v)) for turns in parts]
    first = of_part[0] if from_start else None
    known: Dict[str, Tuple[str, str]] = {}
    try:
        answer = await llm.complete_json(build_prompt(user, parts, call), _schema(), job="calls", timeout=60.0,
                                         purpose="call_speakers", source="phone", ref=ref)
        known = _read(answer, [v for voices in of_part for v in voices])
    except budget.Paused:
        raise
    except Exception as e:
        logger.warning(f"Naming the voices of a call failed: {e}")
    for voices in of_part:
        sides = [known[v][0] for v in voices if v in known]
        if len(voices) > 1 and len(sides) == len(voices) and set(sides) in ({"user"}, {"contact"}):
            for v in voices:  # two voices that are both one side: not an answer
                del known[v]
        if len(voices) == 2 and sorted(sides) == ["contact", "other"]:
            # The call is on the user's own phone: with the contact, the other of two voices is theirs.
            known[next(v for v in voices if known[v][0] == "other")] = ("user", "")
        elif len(voices) == 2 and sorted(sides) == ["other", "user"]:
            stranger = next(v for v in voices if known[v][0] == "other")
            if known[stranger][1].casefold() in NAMELESS:  # nobody in particular: whoever the call is with
                known[stranger] = ("contact", "")
        missing = [v for v in voices if v not in known]
        if len(voices) == 2 and len(missing) == 1:  # one of two sides is known: so is the other
            side = known[next(v for v in voices if v in known)][0]
            if side in ("user", "contact"):
                known[missing[0]] = ("contact" if side == "user" else "user", "")
        elif voices is first and len(missing) == len(voices):
            known.update({v: (side, "") for v, side in by_direction(voices, call.get("direction")).items()})
    return known


async def name_voices(user: Optional[User], parts: List[Part], call: Dict[str, Any], ref: str = "") -> str:
    """The transcript of a call from its ``parts`` in order: "Name: words" lines where the voices were told
    apart, the plain words elsewhere. ``call``: ``calls.store.call_dict`` (contact, direction).
    Raises ``budget.Paused``; anything else that fails leaves "Speaker 1", "Speaker 2"."""
    numbers: Dict[Tuple[int, str], str] = {}
    marked: List[Part] = []
    for i, part in enumerate(parts):
        if isinstance(part, str):
            marked.append(part.strip())
            continue
        marked.append([(numbers.setdefault((i, v), f"V{len(numbers) + 1}") if v else "", words)
                       for v, words in _join(part)])
    heard = [p for p in marked if isinstance(p, list) and p]
    known = await _who(user, heard, call, ref, isinstance(parts[0], list)) if numbers else {}

    me, contact = shown_names(user, call)

    def name(voice: str) -> str:
        who, said = known.get(voice, ("", ""))
        if who == "other":
            return _clean_name(said) or "Someone else"
        return {"user": me, "contact": contact}.get(who) or f"Speaker {voice[1:]}"

    out: List[str] = []
    for part in marked:
        if isinstance(part, str):
            out.append(part)
        else:
            named = _join([(name(v) if v else "", words) for v, words in part])
            out.append("\n".join(f"{who}: {words}" if who else words for who, words in named))
    return "\n\n".join(p for p in out if p)
