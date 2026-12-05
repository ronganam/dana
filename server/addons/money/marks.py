"""What the user said about a flagged charge — the money screen's "Your choices" (docs/money.md, "Choices").

A charge flagged as unusual or new (``insights.unusual``) is answered once with a choice:

- ``expected``: this charge was expected (it is not flagged again);
- ``one_off``: a one-off (the transaction's ``one_off`` mark is set too, so typical spending and the
  forecast leave it out);
- ``not_mine``: not the user's charge (not flagged again; it stays listed, to follow up);
- ``quiet``: don't flag this merchant (its later charges are not flagged either).

Each is a row of ``money_marks`` (``charge`` scope: the transaction; ``merchant``: its merchant key), listed by
:func:`choices` and removable (:func:`remove`); every change registers an Undo. The detectors read
:func:`flags_off`.
"""

import datetime
import uuid
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from core import undo, users
from core.users import User
from addons.money import periods, rules, store

CHOICES = {"expected": "Expected", "one_off": "A one-off", "not_mine": "Not mine", "quiet": "Don't flag this merchant"}


class Invalid(ValueError):
    """A choice that is not one of :data:`CHOICES` (or ``quiet`` for a charge without a merchant)."""


def _row(r: Any) -> Dict[str, Any]:
    return {"id": r["id"], "scope": r["scope"], "ref": r["ref"], "choice": r["choice"],
            "choice_label": CHOICES.get(r["choice"], r["choice"]), "label": r["label"], "created_at": r["created_at"]}


def _label(item: Dict[str, Any]) -> str:
    d = datetime.date.fromisoformat(item["purchase_date"])
    return f"{store.money_text(abs(item['amount']))} at {item['merchant'] or 'a merchant'}, {periods.short_date(d, True)}"


def _get(user: User, scope: str, ref: str) -> Optional[Dict[str, Any]]:
    with store.db() as conn:
        r = conn.execute("SELECT * FROM money_marks WHERE user_id = ? AND scope = ? AND ref = ?",
                         (user.id, scope, ref)).fetchone()
    return dict(r) if r else None


def _put(user: User, row: Optional[Dict[str, Any]], scope: str, ref: str) -> None:
    """Make ``row`` the mark of (``scope``, ``ref``) (None: no mark)."""
    with store.db() as conn:
        conn.execute("DELETE FROM money_marks WHERE user_id = ? AND scope = ? AND ref = ?", (user.id, scope, ref))
        if row is not None:
            conn.execute("INSERT INTO money_marks (id, user_id, scope, ref, choice, label, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (row["id"], user.id, scope, ref, row["choice"], row["label"], row["created_at"]))


def choose(user: User, txn_id: str, choice: str) -> Dict[str, Any]:
    """Record the user's ``choice`` about their transaction ``txn_id``, with one Undo.

    Returns:
        ``{"choice": the stored choice (as :func:`choices` lists it), "undo_id": str}``.

    Raises:
        Invalid: an unknown choice, or ``quiet`` for a charge with no merchant.
        LookupError: no such transaction of the user.
    """
    if choice not in CHOICES:
        raise Invalid(f"choice must be one of {', '.join(CHOICES)}")
    found = store.txn_rows(user, "t.id = ?", (txn_id,))
    if not found:
        raise LookupError(f"unknown transaction {txn_id!r}")
    item = store.txn_item(found[0])
    if choice == "quiet":
        if not item.get("merchant_key"):
            raise Invalid("this charge has no merchant to stop flagging")
        scope, ref, label = "merchant", item["merchant_key"], item["merchant"] or "this merchant"
    else:
        scope, ref, label = "charge", txn_id, _label(item)
    before = _get(user, scope, ref)
    restores: List[Callable[[], None]] = []
    if choice == "one_off":
        restores.append(rules.apply_mark(user, txn_id, "one_off", True)[2])
    row = {"id": uuid.uuid4().hex, "choice": choice, "label": label, "created_at": store.now_iso()}
    _put(user, row, scope, ref)

    def restore() -> None:
        _put(user, before, scope, ref)
        for r in restores:
            r()

    words = {"expected": f"Marked {item['merchant'] or 'the charge'} as expected",
             "one_off": f"Marked {item['merchant'] or 'the charge'} a one-off",
             "not_mine": f"Marked {item['merchant'] or 'the charge'} as not yours",
             "quiet": f"Dana won't flag {label} again"}[choice]
    with users.acting_as(user):
        undo_id = undo.record(words, restore, source="money.choose")
    return {"choice": _row({**row, "scope": scope, "ref": ref}), "undo_id": undo_id}


def remove(user: User, mark_id: str) -> Dict[str, Any]:
    """Take back one of the user's choices (a one-off's mark goes back to Dana's call), with Undo.

    Returns:
        ``{"removed": the choice, "undo_id": str}``.

    Raises:
        LookupError: no such choice of the user.
    """
    with store.db() as conn:
        r = conn.execute("SELECT * FROM money_marks WHERE id = ? AND user_id = ?", (mark_id, user.id)).fetchone()
    if r is None:
        raise LookupError(f"unknown choice {mark_id!r}")
    row = dict(r)
    restores: List[Callable[[], None]] = []
    if row["choice"] == "one_off" and row["scope"] == "charge":
        try:
            restores.append(rules.apply_mark(user, row["ref"], "one_off", None)[2])
        except LookupError:
            pass  # the transaction is gone; the choice still goes
    _put(user, None, row["scope"], row["ref"])

    def restore() -> None:
        _put(user, row, row["scope"], row["ref"])
        for fn in restores:
            fn()

    with users.acting_as(user):
        undo_id = undo.record(f"Took back “{CHOICES.get(row['choice'], row['choice'])}” for {row['label']}", restore,
                              source="money.remove_choice")
    return {"removed": _row(row), "undo_id": undo_id}


def choices(user: User) -> List[Dict[str, Any]]:
    """The user's choices, newest first: ``{id, scope (charge | merchant), ref (transaction id | merchant key),
    choice, choice_label, label, created_at}``."""
    with store.db() as conn:
        rows = conn.execute("SELECT * FROM money_marks WHERE user_id = ? ORDER BY created_at DESC, id",
                            (user.id,)).fetchall()
    return [_row(r) for r in rows]


def for_transaction(user: User, txn_id: str, merchant_key: Optional[str]) -> Optional[Dict[str, Any]]:
    """The choice that applies to a transaction: its own, else its merchant's (None: none)."""
    own = _get(user, "charge", txn_id)
    if own is None and merchant_key:
        own = _get(user, "merchant", merchant_key)
    return _row(own) if own else None


def flags_off(user: User) -> Tuple[Set[str], Set[str]]:
    """``(transaction ids answered, merchant keys not to flag)``: what the detectors leave out."""
    with store.db() as conn:
        rows = conn.execute("SELECT scope, ref FROM money_marks WHERE user_id = ?", (user.id,)).fetchall()
    return ({r["ref"] for r in rows if r["scope"] == "charge"}, {r["ref"] for r in rows if r["scope"] == "merchant"})
