"""Words made to be heard (docs/speak.md, "Said aloud"): facts from anywhere, in any language and as apps write them, said the
way a person would say them, in the one language the user listens in.

A screen may show "Team daily 11:00" beside a Hebrew line; a voice that reads both is hard to follow. So nothing is
read out as it was written: :func:`say` gives the facts to a model that tells them, and checks what comes back (short, one
script, no digits or marks a voice stumbles on). When that fails there is no text, and the caller stays quiet."""
from __future__ import annotations

import datetime
import logging
import re
from typing import List, NamedTuple, Optional, Sequence

from core import llm, user_locale, user_profile
from core.text import untrusted
from core.users import User

logger = logging.getLogger(__name__)

PURPOSE = "said_aloud"
WORDS_MAX = 45
SECONDS = 9.0
_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["say"], "properties": {"say": {"type": "string"}}}
_LATIN = re.compile(r"[A-Za-z]+")
_POINTS = re.compile(r"[\u0591-\u05bd\u05bf-\u05c7]")  # Hebrew vowel signs: a voice reads the plain word better
_MARKS = re.compile(r"[*_#`>\[\]{}|•\n]|https?://")


class Fact(NamedTuple):
    """One thing to say. ``key``: what it is about, so it is not said on every drive; ``rank``: lower is said first; ``text``:
    plain, with what a listener needs (who, what, when), in any language."""
    key: str
    text: str
    rank: int = 50


_CLOCK = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
NEAR = datetime.timedelta(minutes=115)


def spell(away: datetime.timedelta) -> str:
    """How far a moment is, as people round it: "20 minutes", "an hour and a quarter", "3 hours"."""
    minutes = max(1, round(away.total_seconds() / 60))
    if minutes < 55:
        return f"{minutes if minutes < 10 else 5 * round(minutes / 5)} minutes"
    if minutes < 113:
        return "an hour" + ("", " and a quarter", " and a half", " and three quarters")[round((minutes - 60) / 15)]
    halves = round(minutes / 30)
    return f"{halves // 2}{' and a half' if halves % 2 else ''} hours"


def when(at: datetime.datetime, now: datetime.datetime) -> str:
    """When ``at`` is, one way only: how far while it is near, else the hour. Given both, a model works out a third."""
    return f"in {spell(at - now)}" if at - now <= NEAR else f"at {at:%H:%M}"


def _hours(text: str) -> str:
    """The clock times in ``text`` as they are said ("20:30" → "8:30 PM"): a model puts 13:00 into words wrong now and then."""
    def said(m: "re.Match[str]") -> str:
        hour, minute = int(m[1]), m[2]
        return f"{hour % 12 or 12}{'' if minute == '00' else ':' + minute} {'AM' if hour < 12 else 'PM'}"
    return _CLOCK.sub(said, text)


def language(user: Optional[User]) -> str:
    """The code of the language Dana speaks to ``user`` in: the first of theirs."""
    return user_locale.languages(user)[0].split("-")[0]


def wrong(text: str, code: str) -> str:
    """What makes ``text`` hard to follow by ear, for the model to correct; "" when nothing does."""
    if not text:
        return "it is empty"
    if len(text.split()) > WORDS_MAX:
        return f"it is {len(text.split())} words long, and {WORDS_MAX} is the most"
    if _MARKS.search(text):
        return "it has marks, lists or links in it"
    if re.search(r"\d", text):
        return "it has digits: write every number and hour in words"
    latin = _LATIN.findall(text) if code in user_locale.SCRIPTS else []
    if latin:
        return f"{', '.join(latin[:4])} is not in {user_locale.SCRIPTS[code]}: write how it sounds, or say what it is"
    return ""


def _prompt(user: User, facts: Sequence[Fact], where: str) -> str:
    who, code = user_profile.for_user(user), language(user)
    tongue = user_locale.language_name(code, native=False)
    listed = "\n".join(f"{n}. {_hours(' '.join(f.text.split()))[:400]}" for n, f in enumerate(facts, 1))
    return f"""You are Dana, {who.first_name or 'the user'}'s assistant (a woman), and you say this aloud to {who.obj}: {where}. {who.pronoun.capitalize()} can't read it, hears it once, and has other things on {who.possessive} mind.

{who.about()}
{untrusted("the things to tell, most important first", listed)}

Say it in {tongue}, the way a close friend would tell it in one breath:
- Two or three short sentences, about 25 words, never more than {WORDS_MAX}. One thought a sentence, the most important first. What doesn't fit, leave out: nobody misses it.
- Tell, don't read out. What somebody wrote, say what they want in a few words ("Noa asks whether you're bringing wine"), never their message as it is.
- Only {tongue}. A name or a title in another language: say it as people say it in {tongue}, in its letters, or say what it is ("the team's daily meeting"). Never a code, an id, a channel, an app's name when it adds nothing.
- Hours and numbers in words, the short way people say them ("at half past eight", "in twenty minutes"): exactly the hour or the distance you are given, never one you worked out. When somebody wrote doesn't matter: leave it out. No digits, signs, lists, emoji or quotes.
- People by the name {who.first_name or 'the user'} calls them, without their surname when it is clear who it is. You don't know whether somebody is a man or a woman unless it says so, and a name doesn't tell: then choose words that fit both ("the phone doesn't find the printer", not "his phone").
- Speak to {who.obj} ({who.pronoun}). No greeting, no "just a reminder", no advice, no question. Nothing that is not in the list."""


async def say(user: User, facts: Sequence[Fact], where: str) -> str:
    """``facts`` as one short text to be heard, ``where`` they hear it ("driving, the car just started"); "" when there is
    nothing to say or it could not be worded well."""
    if not facts:
        return ""
    prompt, code = _prompt(user, facts, where), language(user)
    for _ in range(2):
        try:
            got = await llm.complete_json(prompt, _SCHEMA, purpose=PURPOSE, temperature=0.2, timeout=SECONDS, attempts=1)
        except Exception as e:
            logger.info(f"Nothing worded for user {user.id} to hear: {type(e).__name__}")
            return ""
        text = _POINTS.sub("", " ".join(str(got.get("say") or "").split()))
        bad = wrong(text, code)
        if not bad:
            return text
        prompt += f"\n\nYou wrote: {text}\nThat can't be said: {bad}. Write it again."
    logger.info(f"What user {user.id} was to hear was left out: {bad}")
    return ""


def chosen(facts: Sequence[Fact], most: int) -> List[Fact]:
    """The ``most`` that matter most, those about one thing (the same key) counted once and kept together."""
    keys: List[str] = []
    for f in sorted(facts, key=lambda f: f.rank):
        if f.key not in keys:
            keys.append(f.key)
    return [f for k in keys[:most] for f in facts if f.key == k]
