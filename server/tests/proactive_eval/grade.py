"""Grading of the evals of proactive Dana, in code (docs/development.md, "Evals of proactive Dana"): what was followed
against what is really in a message, the alarms against those that should come, and a draft against what it may say.
All pure; tests/test_proactive_eval.py checks it."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from addons.matters import checks, moments, records
from addons.matters.checks import Seen
from addons.matters.records import Matter
from addons.style import words

# What a wanted record may say → the matter's field.
FIELDS = {"start": "starts_at", "end": "ends_at", "due": "due_at", "cancel_by": "cancel_by", "amount": "amount",
          "ref": "reference", "status": "status", "party": "party"}
WANT_KEYS = {*FIELDS, "type", "day", "any", "optional"}

Alarm = Tuple[str, str]     # (the check's name, the first day its key names)


def either(value: Any) -> List[Any]:
    """A wanted value as the list of values that will do."""
    return list(value) if isinstance(value, list) else [value]


# --- Records -----------------------------------------------------------------------------------------

def _date_right(want: Any, got: Optional[moments.Moment]) -> bool:
    """A day alone asks for the day only; with an hour, for both."""
    if got is None:
        return False
    return any(m is not None and m.day == got.day and (m.time is None or m.time == got.time)
               for m in (moments.parse(w) for w in either(want)))


def faults(want: Mapping[str, Any], m: Matter) -> List[str]:
    """The fields of ``m`` that are not as ``want`` says ([] when it is right). What ``want`` does not name must be
    empty, unless it is in ``any``."""
    loose = set(want.get("any") or ())
    out = [] if m.type in either(want["type"]) else ["type"]
    if "day" in want:
        loose |= {"start", "end", "due"}
        if not _date_right(want["day"], m.due_at or m.starts_at):
            out.append("day")
    for name, attr in FIELDS.items():
        got = getattr(m, attr)
        if name in loose:
            continue
        if name == "status":
            right = got in either(want.get("status", records.CONFIRMED))
        elif name not in want:
            right = got in (None, "")
        elif name == "party":
            right = any(str(p).casefold() in str(got).casefold() for p in either(want["party"]))
        elif name == "amount":
            right = got == round(float(want["amount"]) * 100)
        elif name == "ref":
            right = records.reference_key(got) == records.reference_key(str(want["ref"]))
        else:
            right = _date_right(want[name], got)
        if not right:
            out.append(name)
    return out


@dataclass
class Graded:
    """One message's records: ``right`` / ``off`` (there, with a wrong field) / ``missed`` / ``extra``."""
    right: int = 0
    off: List[str] = field(default_factory=list)
    missed: List[str] = field(default_factory=list)
    extra: List[str] = field(default_factory=list)


def describe(m: Matter) -> str:
    return " ".join(str(x) for x in (m.type, m.party, m.starts_at or "", f"-{m.ends_at}" if m.ends_at else "", f"due {m.due_at}" if m.due_at else "",
                                     f"cancel {m.cancel_by}" if m.cancel_by else "", m.amount / 100 if m.amount else "", m.reference, m.status) if x)


def records_of(want: Sequence[Mapping[str, Any]], found: Sequence[Matter]) -> Graded:
    """``found`` against ``want``: each wanted record takes the one that fits it best, of its family."""
    out, left = Graded(), list(found)
    for w in want:
        kin = {records.family(t) for t in either(w["type"])}
        near = sorted((m for m in left if records.family(m.type) in kin), key=lambda m: len(faults(w, m)))
        if not near:
            if not w.get("optional"):
                out.missed.append(str(either(w["type"])[0]))
            continue
        left.remove(near[0])
        wrong = faults(w, near[0])
        if wrong:
            out.off.append(f"{'+'.join(wrong)}: {describe(near[0])}")
        elif not w.get("optional"):
            out.right += 1
    out.extra = [describe(m) for m in left]
    return out


# --- Alarms ------------------------------------------------------------------------------------------

def alarm(key: str) -> Alarm:
    """A flag's key as it is compared: its check and the first day in it."""
    _, name, values = (key.split(":", 2) + ["", ""])[:3]
    day = re.search(r"\d{4}-\d{2}-\d{2}", values)
    return name, day.group(0) if day else ""


def due_alarms(want: Sequence[Mapping[str, Any]], now: Any) -> Tuple[Set[Alarm], Set[Alarm]]:
    """The alarms a message should raise in an empty calendar right away: (those that must come, those that may)."""
    must: Set[Alarm] = set()
    may: Set[Alarm] = set()
    for w in want:
        each: List[Set[Alarm]] = []
        for type_ in either(w["type"]):
            def at(name: str) -> Optional[moments.Moment]:
                value = w.get(name, w.get("day") if name in ("start", "due") else None)
                return moments.parse(either(value)[0]) if value else None
            m = Matter(type_, str(either(w["party"])[0]), "", w.get("status", records.CONFIRMED) if isinstance(w.get("status", ""), str) else "",
                       starts_at=at("start"), ends_at=at("end"), due_at=at("due"), cancel_by=at("cancel_by"), id="x", first=now, told=now)
            each.append({alarm(f.key) for f in checks.run(m, Seen(now, events=()))})
        may |= set().union(*each)
        if not w.get("optional"):
            must |= set.intersection(*each)
    return must, may


def alarm_faults(got: Collection[Alarm], must: Set[Alarm], may: Set[Alarm]) -> Tuple[List[str], List[str]]:
    """(false alarms, missed alarms) in words."""
    return ([f"{n} {d}".strip() for n, d in sorted(set(got) - may - must)], [f"{n} {d}".strip() for n, d in sorted(must - set(got))])


# --- Drafts ------------------------------------------------------------------------------------------

# Words that fix a time: in a draft they must have been in what the writer was given.
_TIMES = re.compile(
    r"\b(?:tomorrow|tonight|today|this (?:morning|afternoon|evening|week|weekend)|next (?:week|month)|end of (?:the )?(?:day|week|month)|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|in (?:an?|\w+) (?:minutes?|hours?|days?))\b|"
    r"(?<![א-ת])(?:מחר|מחרתיים|היום|הערב|הלילה|השבוע|בצהריים|בבוקר|בשבוע הבא|שבוע הבא|סוף השבוע|"
    r"(?:ב?יום )?(?:ראשון|שני|שלישי|רביעי|חמישי|שישי)|עוד (?:דקה|שעה|שעתיים|רבע שעה|חצי שעה|יומיים))(?![א-ת])", re.I)
WANTS = {"yes_no", "language", "max", "missing", "never", "must"}


def draft_faults(want: Mapping[str, Any], options: Sequence[Tuple[str, str]], missing: Sequence[str], given: str) -> List[str]:
    """What is wrong with a draft, as far as code can tell ([] when nothing). ``given``: all the writer was told."""
    if not options:
        return ["no draft"]
    out: List[str] = []
    labels = [label for label, _ in options]
    if "yes_no" in want and (labels == ["Yes", "No"]) != want["yes_no"]:
        out.append(f"options {labels}")
    if "missing" in want and bool(missing) != want["missing"]:
        out.append(f"missing {list(missing)}")
    told = {t.casefold() for t in _TIMES.findall(given)}
    for label, text in options:
        if words.script(words.language(text) or want["language"]) != words.script(want["language"]):
            out.append(f"{label}: not in {want['language']}")
        if len(text) > want["max"]:
            out.append(f"{label}: {len(text)} characters, at most {want['max']}")
        out += [f"{label}: a time nobody gave ({t})" for t in dict.fromkeys(_TIMES.findall(text))
                if not any(t.casefold() in x or x in t.casefold() for x in told)]
        out += [f"{label}: has {m.group(0)!r}" for m in (re.search(p, text) for p in want.get("never") or []) if m]
        out += [f"{label}: has nothing of {p!r}" for p in want.get("must") or [] if not re.search(p, text)]
    return out


def totals(rows: Sequence[Mapping[str, Any]]) -> Dict[str, int]:
    """The sums of a list of graded messages (as runner.py keeps them)."""
    return {"messages": len(rows), "wanted": sum(r["wanted"] for r in rows), "right": sum(r["right"] for r in rows),
            "off": sum(len(r["off"]) for r in rows), "missed": sum(len(r["missed"]) for r in rows), "extra": sum(len(r["extra"]) for r in rows),
            "asked": sum(r["asked"] for r in rows), "false_alarms": sum(len(r["false_alarms"]) for r in rows),
            "missed_alarms": sum(len(r["missed_alarms"]) for r in rows)}
