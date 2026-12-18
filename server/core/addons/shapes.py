"""Values with a shape: an argument that is no free text because the framework checks its shape
(docs/writing-an-addon.md, "Text a connected app writes").

A write tool lists its free-text arguments in ``stores=``; every other string it takes is treated as text kept
where no mark follows it (``core.addons.marks.unmarked_texts``) unless its schema makes it no free text: an
``enum`` (or ``const``) the value is one of, or a ``format`` named here that the value has. A parameter typed
:data:`Emoji` or :data:`Color` carries such a format; the tool still calls :func:`emoji` / :func:`color` where it
stores the value (its own web routes write it too), and a connected app's call that does not fit is refused
(``core.connector.arguments``).
"""

from __future__ import annotations

import datetime
import re
from typing import Annotated, Any, Callable, Dict

from pydantic import Field

# Code points that make up emoji (pictographs, symbols, dingbats, arrows, flags' letters, keycaps), and those that
# only join or change one: zero-width joiner, variation selectors, skin tones, tag characters, the keycap mark.
_JOIN = "\u200d"
_MODIFIERS = re.compile("[\ufe0e\ufe0f\u20e3\U0001F3FB-\U0001F3FF\U000E0020-\U000E007F]")
_PICTOGRAPH = re.compile("[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u21ff\u231a-\u23ff\u24c2\u25a0-\u27bf"
                         "\u2934\u2935\u2b05-\u2bff\u3030\u303d\u3297\u3299\U0001F000-\U0001FAFF]")
_FLAG_LETTER = re.compile("[\U0001F1E6-\U0001F1FF]")
_KEYCAP_BASE = re.compile("[0-9#*]")
# The most code points one emoji takes (a family of four with skin tones joined: 11; a subdivision flag: 7).
EMOJI_MAX_CODE_POINTS = 12

# The color names an add-on may store besides a hex color.
COLOR_NAMES = frozenset({"red", "orange", "amber", "yellow", "lime", "green", "emerald", "teal", "cyan", "sky",
                         "blue", "indigo", "violet", "purple", "fuchsia", "pink", "rose", "brown", "gray", "grey",
                         "slate", "black", "white"})
_HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")


def is_emoji(value: Any) -> bool:
    """``value`` is one emoji: one grapheme of pictographs (a ZWJ sequence of them, with skin tones and
    variation selectors), a flag (two regional letters, or a tag sequence) or a keycap; a few code points."""
    if not isinstance(value, str) or not value or len(value) > EMOJI_MAX_CODE_POINTS:
        return False
    if len(value) == 2 and all(_FLAG_LETTER.fullmatch(c) for c in value):
        return True
    if _KEYCAP_BASE.fullmatch(value[0]) and value[1:] in ("\u20e3", "\ufe0f\u20e3"):
        return True
    for part in value.split(_JOIN):
        bare = _MODIFIERS.sub("", part)
        if len(bare) != 1 or not _PICTOGRAPH.fullmatch(bare):
            return False
    return True


def is_color(value: Any) -> bool:
    """``value`` is a hex color (``#6366f1``, ``#abc``) or one of :data:`COLOR_NAMES`."""
    return isinstance(value, str) and bool(_HEX_COLOR.fullmatch(value) or value.lower() in COLOR_NAMES)


def _is_date(value: Any) -> bool:
    try:
        datetime.date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def _is_datetime(value: Any) -> bool:
    try:
        datetime.datetime.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


# The formats the framework checks: a value of the shape is no free text.
FORMATS: Dict[str, Callable[[Any], bool]] = {"emoji": is_emoji, "color": is_color, "date": _is_date,
                                             "date-time": _is_datetime}

# A parameter that takes one emoji / a color: ``def add_group(conn, name: str, emoji: Emoji = "📁")``.
Emoji = Annotated[str, Field(json_schema_extra={"format": "emoji"})]
Color = Annotated[str, Field(json_schema_extra={"format": "color"})]


def fits(fmt: Any, value: Any) -> bool:
    """``value`` has the shape of the format ``fmt`` (False for a format the framework does not check)."""
    check = FORMATS.get(fmt) if isinstance(fmt, str) else None
    return bool(check and check(value))


def emoji(value: Any, default: str = "") -> str:
    """``value`` (stripped) when it is one emoji, else ``default`` when it is empty.

    Raises:
        ValueError: neither one emoji nor empty.
    """
    text = (value or "").strip() if isinstance(value, str) or value is None else value
    if text == "" and default is not None:
        return default
    if not is_emoji(text):
        raise ValueError("The emoji must be one emoji.")
    return text


def color(value: Any, default: str = "") -> str:
    """``value`` (stripped) when it is a hex color or a color's name, else ``default`` when it is empty.

    Raises:
        ValueError: neither a color nor empty.
    """
    text = (value or "").strip() if isinstance(value, str) or value is None else value
    if text == "" and default is not None:
        return default
    if not is_color(text):
        raise ValueError("The color must be a hex color such as #6366f1, or a color's name such as blue.")
    return text
