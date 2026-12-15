"""One slice of the Flow chart and its parts (docs/money.md, "Flow chart").

Clicking a node of the Flow chart opens it: :func:`flow_slice` answers one step of that dive, for the
same period and split as ``plan.flow_chart``: a kind or account → its groups → their categories → the
merchants → the charges; Income → its sources → who paid; Set aside → where it went. Each part carries
its own largest parts, so the page draws slice → parts → their parts. Computed from a ``dashboard.Book``.
"""

from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional, Sequence

from addons.money import categories, dashboard, explore, periods, plan, store

INCOME, SET_ASIDE = "income", "set_aside"
# Merchant parts past this many fold into one "N more merchants" (it does not drill).
MAX_PARTS = 11
# A part's own parts: at most this many, each at least this share of the slice; the rest fold into "N more".
MAX_SUB_PARTS = 5
MIN_SUB_SHARE = 0.02


def _category_key(r: Dict[str, Any]) -> str:
    return r.get("category") or explore.UNCATEGORIZED


def _source_key(r: Dict[str, Any]) -> str:
    return r.get("category") or "other_income"


def _one_category(group: str) -> bool:
    return group == explore.UNCATEGORIZED or len(categories.in_group(group)) == 1


def flow_slice(book: dashboard.Book, period: periods.Period, by: str, part: str, *, group: Optional[str] = None,
               category: Optional[str] = None, merchant: Optional[str] = None,
               accounts: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    """``{period, by, path: [{level, key, label}], level, total, taken_off, income, count, parts_level, parts:
    [{key (None for the folded rest), label, group, amount, count, drill, parts_level, parts: [{key, label,
    group, amount, drill}]}], charges}``.

    ``part``: ``income``, ``set_aside``, or a middle node's key (a kind, or an account with ``by="account"``);
    ``group`` / ``category`` (an income category under ``income``) / ``merchant`` narrow it. ``total`` is what
    the chart above shows for the slice; ``taken_off`` is how much the parts add up to beyond it (a part that
    came out at zero or below, refunds mostly, is dropped). ``income``: the period's, for shares. ``charges``:
    the slice's biggest, or all of them, newest first, at a merchant. Raises ``ValueError`` for a part,
    group or category that isn't one."""
    if by not in ("kind", "account"):
        raise ValueError("by must be kind or account")
    labels = plan._account_labels(accounts)
    spending = part not in (INCOME, SET_ASIDE)
    # An account no longer listed still has its rows (the chart's "Other account").
    if spending and part not in (dashboard.KINDS if by == "kind" else {*labels, *(r.get("account_id") or "" for r in book.rows)}):
        raise ValueError(f"unknown part {part}")
    if group and (not spending or (group != explore.UNCATEGORIZED
                                   and (group not in categories.GROUP_KEYS or categories.GROUP_KEYS[group].income))):
        raise ValueError(f"unknown group {group}")
    if category:
        if part == SET_ASIDE or (category not in categories.CATEGORIES and category != explore.UNCATEGORIZED
                                 and not (part == INCOME and category == "other_income")):
            raise ValueError(f"unknown category {category}")
        if spending:
            own = explore._group_of("" if category == explore.UNCATEGORIZED else category)
            if group and own != group:
                raise ValueError(f"{category} is not in {group}")
            group = own

    lo, hi = period.start.isoformat(), period.end_exclusive.isoformat()
    cat_of = _source_key if part == INCOME else _category_key

    def in_part(r: Dict[str, Any]) -> bool:
        if part == INCOME:
            return dashboard.flow(r) in categories.INCOME_FLOWS
        if part == SET_ASIDE:
            return dashboard.flow(r) == "investment"
        kind = book.kinds.get(r["id"])
        return bool(kind) and (kind if by == "kind" else r.get("account_id") or "") == part

    def in_slice(r: Dict[str, Any]) -> bool:
        return (in_part(r) and (not group or explore._group_of(r.get("category") or "") == group)
                and (not category or cat_of(r) == category) and (not merchant or explore._merchant_of(r) == merchant))

    key_of: Dict[str, Callable[[Dict[str, Any]], str]] = {
        "group": lambda r: explore._group_of(r.get("category") or ""), "category": cat_of, "merchant": explore._merchant_of}
    sign = 1 if part == INCOME else -1

    def category_label(key: str) -> str:
        return "Other income" if key == "other_income" else explore._category_label(key)

    def label_of(level: str, key: str, rows: List[Dict[str, Any]]) -> str:
        if level == "group":
            return explore._group_label(key)
        return category_label(key) if level == "category" else store.txn_item(rows[-1])["merchant"] or "—"

    def below(level: str, key: str) -> Optional[str]:
        """What a part of ``level`` splits into (a group of one category goes straight to its merchants)."""
        if level == "group":
            return "merchant" if _one_category(key) else "category"
        return "merchant" if level == "category" else None

    def split(rows: List[Dict[str, Any]], level: str) -> List[Dict[str, Any]]:
        held: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in rows:
            held[key_of[level](r)].append(r)
        out = [{"key": k, "label": label_of(level, k, rs), "group": explore._group_of(rs[-1].get("category") or "") if spending else None,
                "amount": sign * sum(r["amount"] for r in rs), "count": len(rs), "drill": True, "rows": rs}
               for k, rs in held.items()]
        return sorted((p for p in out if p["amount"] > 0), key=lambda p: (-p["amount"], p["label"]))

    def fold(parts: List[Dict[str, Any]], keep: int, word: str) -> List[Dict[str, Any]]:
        """``parts`` with everything past the first ``keep`` as one part (never a fold of one)."""
        rest = parts[keep:]
        if len(rest) < 2:
            return parts
        return parts[:keep] + [{"key": None, "label": f"{len(rest)} more{word}", "group": None, "drill": False,
                                "amount": sum(p["amount"] for p in rest), "count": sum(p["count"] for p in rest), "rows": []}]

    in_period = [r for r in book.rows if lo <= r["purchase_date"] < hi]
    rows = [r for r in in_period if in_slice(r)]
    if merchant:
        level, parts_level = "merchant", None
    elif category:
        level, parts_level = "category", "merchant"
    elif group:
        level, parts_level = "group", below("group", group)
    else:
        level, parts_level = "part", "category" if part == INCOME else "merchant" if part == SET_ASIDE else "group"

    parts = split(rows, parts_level) if parts_level else []
    whole = sum(p["amount"] for p in parts)
    # The chart drops a source or a group that came out at zero or below, so a kind is the sum of its groups.
    total = whole if level == "part" and part != SET_ASIDE else max(0, sign * sum(r["amount"] for r in rows))
    if parts_level == "merchant":
        parts = fold(parts, MAX_PARTS, " merchants")
    for p in parts:
        sub = below(parts_level, p["key"]) if p["key"] is not None else None
        subs = split(p["rows"], sub) if sub else []
        keep = max(1, sum(1 for s in subs[:MAX_SUB_PARTS] if s["amount"] >= whole * MIN_SUB_SHARE))
        p["parts_level"] = sub
        p["parts"] = [{k: s[k] for k in ("key", "label", "group", "amount", "drill")} for s in fold(subs, keep, "")]
        del p["rows"]

    path = [{"level": "part", "key": part, "label": "Income" if part == INCOME else "Set aside" if part == SET_ASIDE
             else plan.KIND_LABELS[part] if by == "kind" else labels.get(part, "Other account")}]
    if group:
        path.append({"level": "group", "key": group, "label": explore._group_label(group)})
    if category and not (spending and _one_category(group or "")):
        path.append({"level": "category", "key": category, "label": category_label(category)})
    if merchant:
        named = rows or [r for r in book.rows if explore._merchant_of(r) == merchant]
        path.append({"level": "merchant", "key": merchant,
                     "label": (store.txn_item(named[-1])["merchant"] if named else merchant.lstrip("~")) or "—"})

    items = [{**store.txn_item(r), "kind": book.kinds.get(r["id"])} for r in rows]
    if merchant:
        items.sort(key=lambda t: (t["purchase_date"], t["id"]), reverse=True)
    else:
        items.sort(key=lambda t: (-sign * t["amount"], t["purchase_date"], t["id"]))
    return {"period": period.payload(), "by": by, "path": path, "level": level, "total": total,
            "taken_off": max(0, whole - total) if parts_level else 0,
            "income": plan.flow_chart(book, period)["income"], "count": len(rows),
            "parts_level": parts_level, "parts": parts,
            "charges": items[:explore.MERCHANT_CHARGES if merchant else explore.TOP_CHARGES]}
