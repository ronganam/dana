"""What a watch may do without asking once the user said so (docs/watches.md, "Without asking"): which calls,
counting the answers to their cards, the offer, the yes and "Ask me again". The count and the answers are
``core/standing.py``'s; every rule here is checked again each time the watch fires.

A call may stand only when all hold (:func:`may`): the watch is the user's own, in their own words
(``spec.own``); it is one of its ``tool`` actions, whose arguments are written in the watch (no ``{field}`` of
the event in them); the tool allows it by its own declaration (``registry.may_stand``: never one that always
asks). A call Dana's agent chose in an ``agent`` action never can.
"""

import json
import logging
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core import approval_text, session_runner, standing
from core.addons import registry
from core.users import User
from addons.watches import store
from addons.watches import spec as S

logger = logging.getLogger(__name__)

SOURCE = "watch"
_SESSION = re.compile(r"^watch-([0-9a-f]{12})(?:-\d+)?$")
# A value the event would fill in ("{sender}").
_FIELD = re.compile(r"\{\{?[A-Za-z_][A-Za-z0-9_.]*\}?\}")


def _args(action: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    raw = str(action.get("args_json") or "{}")
    try:
        args = json.loads(raw)
    except ValueError:
        return None
    return args if isinstance(args, dict) and not _FIELD.search(raw) else None


def _calls(watch: Mapping[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """The calls written in the watch: (tool, its fixed arguments)."""
    found = [(str(a.get("tool") or ""), _args(a)) for k in ("on_match", "on_deadline")
             for a in watch["spec"].get(k) or [] if a.get("type") == "tool"]
    return [(tool, args) for tool, args in found if args is not None]


def may(user: User, watch: Mapping[str, Any], tool: str, args: Mapping[str, Any]) -> bool:
    """Whether the user may let ``watch`` make this call without asking. In doubt, no."""
    return (S.own(watch) and any(t == tool and standing.same(a) == standing.same(args) for t, a in _calls(watch))
            and registry.may_stand(user, tool, dict(args)))


def runs(user: User, watch: Mapping[str, Any], tool: str, args: Mapping[str, Any]) -> bool:
    """Whether the user said yes to this call and every rule still holds."""
    row = standing.find(user, SOURCE, watch["id"], tool, args)
    return row is not None and row["status"] == standing.ON and may(user, watch, tool, args)


def answered(user: User, session_id: str, tool: str, args: Mapping[str, Any], answer: str) -> None:
    """The user answered a card in one of their watches' sessions (``session_runner.on_answer``)."""
    m = _SESSION.match(session_id)
    watch = store.get(user, m.group(1)) if m else None
    if watch is not None and may(user, watch, tool, args):
        standing.answered(user, SOURCE, watch["id"], tool, args, approved=answer == "approved")


session_runner.on_answer(answered)


def words(user: User, row: Mapping[str, Any]) -> str:
    """The call in words, as its card says it ("Turn on Living room light")."""
    return str(approval_text.describe(row["tool"], row["args"], user).get("title") or row["tool"])


def detail(user: User, row: Mapping[str, Any]) -> str:
    """The rest of what the call's card shows ("Service light.turn_on · Brightness 40"), so nothing of it is hidden."""
    facts = approval_text.describe(row["tool"], row["args"], user).get("facts") or []
    return " · ".join(f"{label} {value}" for label, value in facts)[:300]


def offers(user: User) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """The offers still waiting for an answer: (the row, its watch)."""
    out = []
    for row in standing.listing(user, SOURCE, status=standing.OFFERED):
        watch = store.get(user, row["source_id"])
        if watch is not None and may(user, watch, row["tool"], row["args"]):
            out.append((row, watch))
    return out


def payload(user: User, watch: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """``standing`` of a watch's payload: the calls the user was offered this for, ``{id, words, detail,
    on}``; ones that may not stand any more are left out."""
    return [{"id": r["id"], "words": words(user, r), "detail": detail(user, r), "on": r["status"] == standing.ON}
            for r in standing.listing(user, SOURCE, watch["id"])
            if r["status"] != standing.COUNTING and may(user, watch, r["tool"], r["args"])]


def choose(user: User, watch: Mapping[str, Any], standing_id: str, on: bool) -> bool:
    """Yes ("Do this without asking") or "Ask me again" for one call of ``watch``; False: no such offer, or it
    may not stand now."""
    row = standing.get(user, standing_id)
    if row is None or row["source"] != SOURCE or row["source_id"] != watch["id"]:
        return False
    return (not on or may(user, watch, row["tool"], row["args"])) and standing.choose(user, standing_id, on)
