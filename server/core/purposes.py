"""LLM purposes: what each non-chat model call is for (docs/usage.md, docs/configuration.md).

Every ``core.llm`` call names its ``purpose``; usage is filed under it and the
Usage screen shows its label. Core's own purposes are :data:`CORE`; an addon
adds its own with ``Addon(llm_jobs={"task_emoji": "fast"})`` (registered by
the loader, :func:`register`). A purpose has a default model profile
(``fast`` / ``balanced`` / ``deep``, core/models.py); ``MODEL_<PURPOSE>`` in env
overrides the model for that purpose alone (core/llm.py). An unknown purpose
is refused (:class:`UnknownPurpose`), so a typo never files usage under a
name nobody reads.

A purpose is either **background** (work Dana does on its own: notification
triage, briefs and briefings, the About learner, money categories,
summaries…) or **user-started** (chat, voice, anything a person asked for).
The monthly budget (core/budget.py) pauses only background purposes;
an addon marks one with ``LlmJob("fast", "Label", background=True)``.

A purpose may set how hard the model thinks (``effort``: ``low`` /
``medium`` / ``high``; ``LlmJob("fast", effort="medium")``). Left unset, a
background purpose thinks at ``low`` and a user-started one at its job's or
model's default (core/llm.py :func:`~core.llm.effort_for`; ``EFFORT_<PURPOSE>``
in env overrides it).
"""

from dataclasses import dataclass
from typing import Dict, Optional

PROFILES = ("fast", "balanced", "deep")
EFFORTS = ("low", "medium", "high")


class UnknownPurpose(ValueError):
    """A purpose neither core nor any loaded addon declares."""


@dataclass(frozen=True)
class Purpose:
    name: str
    profile: str
    label: str
    addon: str = "core"
    background: bool = False
    effort: str = ""


# Core's own purposes: name → (default profile, label, background).
CORE: Dict[str, tuple] = {
    "chat": ("balanced", "Chat with Dana", False),
    "chat_escalated": ("balanced", "Chat, handed to the stronger model (Auto)", False),
    "voice_reply": ("balanced", "Voice chat replies", False),
    "realtime_voice": ("balanced", "Live voice conversation", False),
    "voice_transcript": ("fast", "Voice note transcripts", False),
    "speech_check": ("fast", "Is this speech meant for Dana", False),
    "wake_briefing": ("fast", "Wake briefing", True),
    "web_search": ("fast", "Web search", False),
    "find_out": ("fast", "Looking things up for an answer", True),
    "said_aloud": ("balanced", "Wording what you hear in the car", False),
    "kept_answer": ("fast", "Answers kept on the home screen", True),
    "setup_check": ("fast", "Testing a new LLM key", False),
    "other": ("fast", "Other (untagged)", False),
}

_purposes: Dict[str, Purpose] = {name: Purpose(name, profile, label, background=background)
                                 for name, (profile, label, background) in CORE.items()}


def register(name: str, profile: str, label: str = "", *, addon: str, background: bool = False,
             effort: str = "") -> Purpose:
    """Declare ``addon``'s purpose ``name`` with its default ``profile``
    (``background``: the monthly budget may pause it; ``effort``: how hard
    the model thinks, "" for the default).

    Raises:
        ValueError: an unknown profile or effort, or ``name`` already belongs to core or another addon.
    """
    if profile not in PROFILES:
        raise ValueError(f"{addon}: LLM purpose {name!r} has unknown profile {profile!r} (one of {PROFILES})")
    if effort and effort not in EFFORTS:
        raise ValueError(f"{addon}: LLM purpose {name!r} has unknown effort {effort!r} (one of {EFFORTS})")
    existing = _purposes.get(name)
    if existing is not None and existing.addon != addon:
        raise ValueError(f"{addon}: LLM purpose {name!r} already belongs to {existing.addon}")
    p = _purposes[name] = Purpose(name, profile, label or name.replace("_", " ").capitalize(), addon, background,
                                  effort)
    return p


def forget_addon(addon: str) -> None:
    """Remove every purpose of ``addon`` (the loader, for an addon that did not load after all)."""
    for name in [n for n, p in _purposes.items() if p.addon == addon]:
        del _purposes[name]


def get(name: str) -> Purpose:
    """The purpose called ``name``.

    Raises:
        UnknownPurpose: no such purpose.
    """
    try:
        return _purposes[name]
    except KeyError:
        raise UnknownPurpose(f"Unknown LLM purpose {name!r}: declare it in the addon's llm_jobs") from None


def label(name: str) -> Optional[str]:
    """How the Usage screen names ``name`` (None for an unknown one)."""
    p = _purposes.get(name)
    return p.label if p else None


def known(name: str) -> bool:
    return name in _purposes


def is_background(name: str) -> bool:
    """Whether ``name`` is background work (False for a user-started or unknown purpose)."""
    p = _purposes.get(name)
    return bool(p and p.background)
