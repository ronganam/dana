"""A card for the user's watch (docs/wrist.md): what happened, the one or two answers it takes as big buttons, and a chat
about it by voice.

A message that can be answered with one press carries one in its ``data`` as ``wrist`` (:func:`card`), beside what the phone
shows. The phone passes it to a watch in reach, whose app buzzes once and shows it; the phone's own notification then
stays on the phone. Every button is a Now action (``POST /api/now/act``), a place to drive to or a page to open on the
phone, so the watch knows nothing of what a card is about, and any add-on can send one::

    data={..., "wrist": wrist.card("left:12", "The bedroom AC is still on", kicker="Nobody is home",
                                   options=[wrist.act("Turn off", "left_on:12", "off")],
                                   no=wrist.act("Leave it on", "left_on:12", "keep"), talk=("left_on", "12"))}

A message that tells several such things has a list of cards there, the one that matters most first: that one buzzes, and
the others wait behind it (:func:`each` changes them all alike).
"""
from __future__ import annotations

import datetime
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

KEY = "wrist"
OPTIONS_MAX = 3
LABEL_MAX, TITLE_MAX, TEXT_MAX = 26, 160, 240
# The words a button sends or does stand whole under its label; longer ones are read and answered on the phone.
WORDS_MAX = 400


def each(data: Mapping[str, Any], how: Callable[[Dict[str, Any]], Dict[str, Any]]) -> Dict[str, Any]:
    """A message's ``data`` with ``how`` done to its card, or to each of its cards."""
    got = data.get(KEY)
    if isinstance(got, list):
        return {**data, KEY: [how(c) for c in got]}
    return {**data, KEY: how(got)} if isinstance(got, dict) else dict(data)


def fits(words: str) -> bool:
    """Whether ``words`` can stand whole on a button of the watch."""
    return len(words) <= WORDS_MAX


def _label(label: str) -> str:
    if not label.strip() or len(label) > LABEL_MAX:
        raise ValueError(f"A button's label is 1 to {LABEL_MAX} characters: {label!r}")
    return label


def act(label: str, item: str, action: str, args: Optional[Mapping[str, Any]] = None, *, words: str = "") -> Dict[str, Any]:
    """A button that does the Now action ``action`` of ``item``. ``words``: everything it sends or does, shown whole."""
    if not fits(words):
        raise ValueError("The words of a button must stand whole on the watch (wrist.fits)")
    return {"label": _label(label), **({"text": words} if words else {}),
            "act": {"id": item, "action": action, **({"args": dict(args)} if args else {})}}


def navigate(label: str, place: str) -> Dict[str, Any]:
    """A button that starts the way to ``place`` (an address or a name) in the phone's own map app."""
    if not place.strip():
        raise ValueError("Where to?")
    return {"label": _label(label), "navigate": place.strip()}


def show(label: str, path: str) -> Dict[str, Any]:
    """A button that opens ``path`` of Dana on the phone."""
    return {"label": _label(label), "open": path}


def card(card_id: str, title: str, text: str = "", *, kicker: str = "", options: Sequence[Mapping[str, Any]] = (),
         no: Optional[Mapping[str, Any]] = None, talk: Optional[Tuple[str, str]] = None,
         until: Optional[datetime.datetime] = None, full: bool = False) -> Dict[str, Any]:
    """The card ``card_id`` (the same id again takes its place). ``kicker``: one short line over the title. ``no``: the
    quiet button (:func:`act`); without one the card only closes. ``talk``: the kind and id of a chat about it
    (``@addon.context``). ``until``: when it goes by itself. ``full``: it lights the watch's screen at once, for what
    cannot wait a minute; else the watch buzzes softly and shows it when the wrist is raised."""
    if not card_id or not title.strip():
        raise ValueError("A card has an id and a title")
    if len(options) > OPTIONS_MAX:
        raise ValueError(f"A card has at most {OPTIONS_MAX} buttons")
    if until is not None and until.tzinfo is None:
        raise ValueError("until= must be an aware time")

    def cut(words: str, most: int) -> str:
        words = words.strip()
        return words if len(words) <= most else words[:most - 1].rstrip() + "…"
    out: Dict[str, Any] = {"id": card_id, "title": cut(title, TITLE_MAX), "options": [dict(o) for o in options]}
    if text.strip():
        out["text"] = cut(text, TEXT_MAX)
    if kicker.strip():
        out["kicker"] = cut(kicker, 60)
    if no:
        out["no"] = dict(no)
    if talk:
        out["talk"] = {"kind": talk[0], "id": talk[1]}
    if until is not None:
        out["until"] = until.isoformat(timespec="seconds")
    if full:
        out["full"] = True
    return out
