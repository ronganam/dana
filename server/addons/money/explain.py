"""Where a charge came from: the same amount said elsewhere in Dana (docs/money.md, "Explaining a charge").

Before a charge is flagged as unusual or new, and on a transaction's detail, Dana looks for its amount in what
other add-ons hold: each add-on answering the provider key :data:`PROVIDER` (``@addon.provide("money_evidence")``)
is asked ``f(user, amount, start, end) -> list[dict]`` — ``amount`` a positive number in major units (1200.0),
``start`` / ``end`` aware datetimes — and returns what names that amount in that window:

    {"source": "call" | "email" | "notification" | "entry" | …, "title": "the call with Gal",
     "detail": "the words that name it (≤ 200 characters)", "at": "<ISO time>", "ref": {"type": "call", "id": "…"}}

(``core.text.mentions_amount`` finds an amount in text the ways people write it.) The phone add-on answers from
its calls' key facts and its notifications, Gmail from the emails it announced, knowledge from the fields of
entries (an option's price). The window is :data:`BEFORE_DAYS` before the charge to :data:`AFTER_DAYS` after; a
notification money read as the payment itself (``money_signals``) is not evidence. Only charges of at least
:data:`MIN_AGOROT` are looked up: smaller amounts are named everywhere. An installment plan is looked up by its
total and by its payment, a foreign charge also by its amount in its own currency.

:func:`explain` is a transaction's explanation (``{text, matches}``, None without one); :func:`screen` drops the
flagged charges the user answered (``marks.flags_off``) or that are explained.
"""

import datetime
import logging
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from core import clock
from core.addons import registry
from core.users import User
from addons.money import marks, periods, store

logger = logging.getLogger(__name__)

PROVIDER = "money_evidence"
MIN_AGOROT = 10_000
BEFORE_DAYS = 30
AFTER_DAYS = 7
MAX_MATCHES = 5
# Which evidence explains best (a quote said on a call first), then the closest in time.
_RANK = {"call": 0, "entry": 1, "email": 2, "notification": 3}
_WORDS = {"call": "Possibly matches the quote from", "entry": "Possibly matches the price in",
          "email": "Possibly matches", "notification": "Possibly matches"}


def _signal_notifications(user: User) -> set:
    with store.db() as conn:
        return {r["notification_id"] for r in conn.execute(
            "SELECT notification_id FROM money_signals WHERE user_id = ? AND notification_id IS NOT NULL", (user.id,))}


def _clean(found: Any) -> List[Dict[str, Any]]:
    out = []
    for f in found or []:
        if not isinstance(f, Mapping) or not f.get("title") or not isinstance(f.get("ref"), Mapping):
            continue
        ref = f["ref"]
        if not ref.get("type") or not ref.get("id"):
            continue
        out.append({"source": str(f.get("source") or ref["type"]), "title": str(f["title"])[:120],
                    "detail": " ".join(str(f.get("detail") or "").split())[:200], "at": str(f.get("at") or ""),
                    "ref": {"type": str(ref["type"]), "id": str(ref["id"])}})
    return out


def evidence(user: User, amounts: Sequence[float], day: datetime.date) -> List[Dict[str, Any]]:
    """What names any of ``amounts`` around ``day`` across the user's add-ons, best first (at most
    :data:`MAX_MATCHES`)."""
    tz = clock.get_timezone()
    start = datetime.datetime.combine(day - datetime.timedelta(days=BEFORE_DAYS), datetime.time.min, tz)
    end = datetime.datetime.combine(day + datetime.timedelta(days=AFTER_DAYS + 1), datetime.time.min, tz)
    found: List[Dict[str, Any]] = []
    for hook in registry.providers(PROVIDER, user):
        for amount in dict.fromkeys(a for a in amounts if a > 0):
            try:
                found += _clean(hook.func(user, amount, start, end))
            except Exception:
                logger.warning(f"{PROVIDER} of {hook.addon} failed for user {user.id}", exc_info=True)
    skip = _signal_notifications(user) if any(f["ref"]["type"] == "notification" for f in found) else set()
    seen, out = set(), []

    def when(f: Dict[str, Any]) -> float:
        dt = store.parse(f["at"])
        return abs((dt.astimezone(tz).date() - day).days) if dt else BEFORE_DAYS

    for f in sorted(found, key=lambda f: (_RANK.get(f["source"], 4), when(f))):
        key = (f["ref"]["type"], f["ref"]["id"])
        if key in seen or (f["ref"]["type"] == "notification" and f["ref"]["id"] in skip):
            continue
        seen.add(key)
        out.append(f)
    return out[:MAX_MATCHES]


def _amounts(item: Mapping[str, Any], row: Mapping[str, Any]) -> List[float]:
    out = [abs(item["amount"]) / 100]
    total = row.get("installment_total") or 0
    if total > 1 and row.get("orig_amount"):
        out.insert(0, abs(row["orig_amount"]) / 100)
    if store.is_foreign(row):
        out.append(abs(row["orig_amount"]) / 100)
    return out


def explain_row(user: User, row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The explanation of one of the user's money-out rows (of ``store.TXN_SELECT``): ``{text, matches}``,
    None when it is too small, money in, or nothing names its amount."""
    item = store.txn_item(row)
    if item["amount"] >= 0 or abs(item["amount"]) < MIN_AGOROT and not (row.get("installment_total") or 0) > 1:
        return None
    day = datetime.date.fromisoformat(item["purchase_date"])
    matches = evidence(user, _amounts(item, row), day)
    if not matches:
        return None
    best = matches[0]
    when = store.parse(best["at"])
    on = f" on {periods.short_date(when.astimezone(clock.get_timezone()).date(), when.year != day.year)}" if when else ""
    return {"text": f"{_WORDS.get(best['source'], 'Possibly matches')} {best['title']}{on}", "matches": matches}


def explain(user: User, txn_id: str) -> Optional[Dict[str, Any]]:
    """:func:`explain_row` of the user's transaction ``txn_id`` (None when it is not theirs)."""
    rows = store.txn_rows(user, "t.id = ?", (txn_id,))
    return explain_row(user, rows[0]) if rows else None


def screen(user: User, flagged: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The flagged charges (``insights.find_unusual``'s entries) still worth flagging: not answered by the user
    (the charge, or its merchant: :func:`marks.flags_off`) and not explained."""
    answered, quiet = marks.flags_off(user)
    keep = [u for u in flagged if u["transaction"]["id"] not in answered
            and u["transaction"].get("merchant_key") not in quiet]
    if not keep:
        return []
    ids = [u["transaction"]["id"] for u in keep]
    rows = {r["id"]: r for r in store.txn_rows(user, f"t.id IN ({','.join('?' * len(ids))})", ids)}
    return [u for u in keep if u["transaction"]["id"] not in rows or explain_row(user, rows[u["transaction"]["id"]]) is None]
