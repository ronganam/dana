"""Noisy watches: many model checks, few fires (docs/watches.md, "Noisy watches").

Every semantic check the engine asks for a watch is counted on it (``watches.checks``,
``checks_today``; migration ``m0004_noise``). A watch is **noisy** once it was checked at least
:data:`NOISY_CHECKS` times with fewer than one fire per :data:`CHECKS_PER_FIRE` checks. Then, cheapest
first, before the model is asked about an event:

- **Narrowed** (while ``auto`` is on, the default): the event goes on to the check only when its text
  has one of the watch's own words (its keywords, its question, its title and request, generic words
  left out) or it comes from a source (sender, counterparty, …) the watch already fired on. The words
  and sources are worked out once, when the watch turns noisy, and kept on it (``noise.narrowed``).
- **Backed off**: at most :data:`NOISY_DAILY_CHECKS` checks a day.

What is set aside this way is traced (``narrowed`` / ``backoff``), and the watch's payload says it
all (``checks``, ``noise``: "checked 680 times, fired 3", the words, a suggestion to narrow it in
words): nothing is deleted or paused, and the user can turn the narrowing off
(``PATCH {auto_narrow: false}``) or change the watch, which starts the count again.
"""

import datetime as dt
import json
import logging
from typing import Any, Dict, List, Mapping, Optional

from core import clock
from core.db import get_db_connection
from core.users import User
from addons.watches import offers, store
from addons.watches import spec as S

logger = logging.getLogger(__name__)

NOISY_CHECKS = 100        # checks before a watch can be called noisy
CHECKS_PER_FIRE = 50      # noisy: fewer fires than one per this many checks
NOISY_DAILY_CHECKS = 10   # a noisy watch's model checks a day
MAX_WORDS = 12
MAX_SOURCES = 20
# Words every watch request has that say nothing about what it is waiting for.
_GENERIC = frozenset("""
message messages email emails mail notification notifications whatsapp telegram sms text texts chat chats
notify alert remind reminder watch when whenever if someone anyone something anything arrives arrive comes
come new about asks ask asking says say said tells tell let know me know is there any this that
went goes going gets got get becomes became
הודעה הודעות מייל התראה התראות וואטסאפ ווטסאפ כשמישהו מישהו משהו כש תודיע תודיעי תזכיר תזכירי שולח שולחת
""".split())


def noisy(checks: int, fires: int) -> bool:
    """Checked at least :data:`NOISY_CHECKS` times, with fewer than one fire per :data:`CHECKS_PER_FIRE`."""
    return checks >= NOISY_CHECKS and checks / max(fires, 1) >= CHECKS_PER_FIRE


def _state(raw: Any) -> Dict[str, Any]:
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except (TypeError, ValueError):
        return {}


def counters(user: User, watch_id: str) -> Dict[str, Any]:
    """``{checks, today, fires, state}`` of ``user``'s watch (zeros for an unknown one)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT checks, checks_day, checks_today, fires_count, noise FROM watches "
                         "WHERE id = ? AND user_id = ?", (watch_id, user.id)).fetchone()
    if r is None:
        return {"checks": 0, "today": 0, "fires": 0, "state": {}}
    today = clock.now().date().isoformat()
    return {"checks": r["checks"] or 0, "today": (r["checks_today"] or 0) if r["checks_day"] == today else 0,
            "fires": r["fires_count"] or 0, "state": _state(r["noise"])}


def own_words(sp: Mapping[str, Any], request: str = "") -> List[str]:
    """The words of a watch's spec that say what it waits for: its event triggers' keywords, their
    semantic questions, its title and the request (generic words left out), at most :data:`MAX_WORDS`."""
    out: List[str] = []
    for t in sp.get("triggers") or []:
        out += [S.norm(k) for k in t.get("keywords") or [] if S.norm(k)]
    texts = [t.get("semantic") or "" for t in sp.get("triggers") or []] + [sp.get("title") or "", request]
    for text in texts:
        for w in sorted(offers.words(text), key=lambda w: -len(w)):
            if w not in _GENERIC and len(w) >= 3 and S.norm(w) and S.norm(w) not in out:
                out.append(S.norm(w))
    return out[:MAX_WORDS]


def fired_sources(user: User, watch_id: str) -> List[str]:
    """The sources (``spec.source_of``) of the events the watch fired on, newest first."""
    out: List[str] = []
    for f in store.fires(user, watch_id, 200):
        if not f.get("event_type") or f.get("trigger_id") == "evidence":
            continue
        src = S.source_of(S.Event(f["event_type"], f.get("event") or {}, clock.now(), ""))
        if not src.endswith("|") and src not in out:
            out.append(src)
    return out[:MAX_SOURCES]


def gate(user: User, w: Mapping[str, Any], e: S.Event) -> Optional[tuple]:
    """``(outcome, reason)`` when a noisy watch's check of ``e`` is set aside (``narrowed`` /
    ``backoff``), None when the model may be asked."""
    c = counters(user, w["id"])
    if not noisy(c["checks"], c["fires"]):
        return None
    narrowed = c["state"].get("narrowed") if c["state"].get("auto", True) else None
    if narrowed:
        blob = S.norm(S.text_blob(e.data))
        hit = next((x for x in narrowed.get("words") or [] if x and x in blob), None)
        if not hit and S.source_of(e) not in (narrowed.get("sources") or []):
            return "narrowed", (f"narrowed: none of {', '.join((narrowed.get('words') or [])[:6]) or 'its words'} "
                                f"in the text, and not from a source it fired on")
    if c["today"] >= NOISY_DAILY_CHECKS:
        return "backoff", f"backed off: {c['today']} checks today (it fired {c['fires']} times in {c['checks']})"
    return None


def count(user: User, asked: Dict[str, int]) -> None:
    """Add the model checks just asked per watch id; a watch that turns noisy is narrowed (while ``auto``)."""
    if not asked:
        return
    today = clock.now().date().isoformat()
    with get_db_connection() as conn:
        for wid, n in asked.items():
            # scoped: user_id in the WHERE
            conn.execute("UPDATE watches SET checks = COALESCE(checks, 0) + ?, "
                         "checks_today = CASE WHEN checks_day = ? THEN COALESCE(checks_today, 0) + ? ELSE ? END, "
                         "checks_day = ? WHERE id = ? AND user_id = ?", (n, today, n, n, today, wid, user.id))
        conn.commit()
    for wid in asked:
        c = counters(user, wid)
        if noisy(c["checks"], c["fires"]) and c["state"].get("auto", True) and not c["state"].get("narrowed"):
            narrow(user, wid, c)


def narrow(user: User, watch_id: str, c: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Work out and keep the narrowing of ``user``'s noisy watch (its words, the sources it fired on)."""
    row = store.get(user, watch_id)
    if row is None:
        return None
    c = c or counters(user, watch_id)
    words, sources = own_words(row["spec"], row["request"]), fired_sources(user, watch_id)
    if not words and not sources:
        return None
    narrowed = {"words": words, "sources": sources, "at": clock.now().isoformat(timespec="seconds"),
                "checks": c["checks"], "fires": c["fires"]}
    _save(user, watch_id, {**c["state"], "narrowed": narrowed})
    logger.info(f"Watch {watch_id} of user {user.id} is noisy ({c['checks']} checks, {c['fires']} fires): narrowed")
    return narrowed


def _save(user: User, watch_id: str, state: Dict[str, Any]) -> None:
    with get_db_connection() as conn:
        conn.execute("UPDATE watches SET noise = ? WHERE id = ? AND user_id = ?",
                     (json.dumps(state, ensure_ascii=False), watch_id, user.id))
        conn.commit()


def set_auto(user: User, watch_id: str, on: bool) -> None:
    """The user's choice: narrow this watch when it is noisy (on), or never (its narrowing goes)."""
    c = counters(user, watch_id)
    state = {**c["state"], "auto": bool(on)}
    if not on:
        state.pop("narrowed", None)
    _save(user, watch_id, state)
    if on and noisy(c["checks"], c["fires"]):
        narrow(user, watch_id, {**c, "state": state})


def reset(user: User, watch_id: str) -> None:
    """A changed watch starts counting again (its narrowing goes; the user's ``auto`` choice stays)."""
    c = counters(user, watch_id)
    state = {k: v for k, v in c["state"].items() if k == "auto"}
    with get_db_connection() as conn:
        conn.execute("UPDATE watches SET checks = 0, checks_today = 0, checks_day = NULL, noise = ? "
                     "WHERE id = ? AND user_id = ?", (json.dumps(state), watch_id, user.id))
        conn.commit()


def describe(row: Mapping[str, Any]) -> Dict[str, Any]:
    """The payload's ``noise``: ``{checks, fires, noisy, auto, narrowed, backed_off, suggestion}``."""
    checks, fires = int(row.get("checks") or 0), int(row.get("fires_count") or 0)
    state = _state(row.get("noise"))
    is_noisy = noisy(checks, fires)
    today = clock.now().date().isoformat()
    backed = is_noisy and row.get("checks_day") == today and int(row.get("checks_today") or 0) >= NOISY_DAILY_CHECKS
    auto = state.get("auto", True) is not False
    narrowed = state.get("narrowed") if auto else None
    suggestion = None
    if is_noisy:
        suggestion = (f"Checked {checks} times, fired {fires}. Narrow it: say who it is from, or a word the "
                      f"message must have, so Dana checks less often.")
    return {"checks": checks, "fires": fires, "noisy": is_noisy, "auto": auto,
            "narrowed": ({"words": narrowed.get("words") or [],
                          "sources": [s.split("|", 1)[-1] for s in narrowed.get("sources") or []],
                          "at": narrowed.get("at")} if narrowed else None),
            "backed_off": bool(backed), "suggestion": suggestion}
