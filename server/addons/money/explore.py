"""Spending explorer: one slice of a month's spending and its parts (docs/money.md, "Explore").

The Spending view drills down All spending → a group → a category → a merchant → its
charges. :func:`explore` answers one step: the slice's total against typical, its 12
months, its parts one level down (each with its own total, typical and 12 months) and
the slice's biggest charges of the month (every charge, at a merchant).

``mode``: ``everyday`` leaves one-offs out (what trends and the forecast count),
``everything`` counts every charge. A group with one category (Health, Other,
Uncategorized) goes straight to its merchants. Computed from a ``dashboard.Book``.
"""

from collections import defaultdict
from typing import Any, Dict, List, Optional

from addons.money import categories, dashboard, periods, store

MODES = ("everyday", "everything")
UNCATEGORIZED = "uncategorized"
# Merchant parts past this many fold into one "N more" part (it does not drill).
MAX_MERCHANTS = 11
# Charges listed for a slice above a merchant (the biggest), and at a merchant (all, newest first).
TOP_CHARGES = 8
MERCHANT_CHARGES = 100


def _group_of(cat: str) -> str:
    return (categories.group_of(cat) if cat else "") or UNCATEGORIZED


def _group_label(key: str) -> str:
    g = categories.GROUP_KEYS.get(key)
    return g.label if g else "Uncategorized"


def _category_label(key: str) -> str:
    c = categories.CATEGORIES.get(key)
    return c.label if c else "Uncategorized"


def _merchant_of(r: Dict[str, Any]) -> str:
    """A row's merchant key: its ``merchant_key``, else its name (``~`` first)."""
    return r.get("merchant_key") or "~" + (r.get("merchant") or r.get("description") or "").strip().casefold()


def explore(book: dashboard.Book, month: Optional[str] = None, *, mode: str = "everyday",
            group: Optional[str] = None, category: Optional[str] = None,
            merchant: Optional[str] = None) -> Dict[str, Any]:
    """One slice of the month's spending.

    ``group`` / ``category`` / ``merchant`` narrow it (a category alone names its group too;
    ``uncategorized`` is a group and its category). Raises ``ValueError`` for an unknown
    group or category, or a category outside the group.

    Returns ``{month, label, in_progress, elapsed, days, mode, months: [{month, label}] (12,
    oldest first, ending this month or the asked month when older), level ("all" | "group" |
    "category" | "merchant"), path: [{level, key, label}] (below All spending), parts_level
    ("group" | "category" | "merchant" | None), total, typical, count, series: [12 totals],
    parts: [{key (None for the folded rest), label, group, total, typical, count, share (of
    the slice's total, 0–1), months: [12], drill}], charges: [transactions with ``kind``]}``.
    ``typical``: the median of the whole months before (``dashboard.TYPICAL_MONTHS``).
    """
    if mode not in MODES:
        raise ValueError("mode must be everyday or everything")
    if category:
        if category == UNCATEGORIZED:
            group = group or UNCATEGORIZED
        elif category not in categories.CATEGORIES:
            raise ValueError(f"unknown category {category}")
        if group and _group_of("" if category == UNCATEGORIZED else category) != group:
            raise ValueError(f"{category} is not in {group}")
        group = group or _group_of(category)
    if group and group != UNCATEGORIZED and (group not in categories.GROUP_KEYS or categories.GROUP_KEYS[group].income):
        raise ValueError(f"unknown group {group}")
    # A group of one category: straight to its merchants.
    if group and not category:
        cats = sorted(categories.in_group(group)) if group != UNCATEGORIZED else [UNCATEGORIZED]
        if len(cats) == 1:
            category = cats[0]

    first = periods.month_start(dashboard._date(month + "-01") if month else book.today)
    this = dashboard._month_key(first)
    now = periods.month_start(book.today)
    last = now if periods.add_months(now, -11) <= first <= now else first
    span = [periods.add_months(last, -k) for k in range(11, -1, -1)]
    keys = [dashboard._month_key(m) for m in span]
    typical_keys = [dashboard._month_key(m) for m in dashboard.whole_months(book, first)]
    elapsed, days, current = dashboard._elapsed(first, book.today)

    if merchant:
        level, parts_level = "merchant", None
    elif category:
        level, parts_level = "category", "merchant"
    elif group:
        level, parts_level = "group", "category"
    else:
        level, parts_level = "all", "group"

    def in_slice(r: Dict[str, Any]) -> bool:
        cat = r.get("category") or ""
        if group and _group_of(cat) != group:
            return False
        if category and (cat or UNCATEGORIZED) != category:
            return False
        return not merchant or _merchant_of(r) == merchant

    def part_of(r: Dict[str, Any]) -> str:
        cat = r.get("category") or ""
        if parts_level == "group":
            return _group_of(cat)
        if parts_level == "category":
            return cat or UNCATEGORIZED
        return _merchant_of(r)

    series: Dict[str, int] = defaultdict(int)
    count = 0
    per: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))   # part → month → agorot
    counts: Dict[str, int] = defaultdict(int)
    latest: Dict[str, Dict[str, Any]] = {}
    rows: List[Dict[str, Any]] = []
    for r in book.rows:
        kind = book.kinds.get(r["id"])
        if kind is None or (mode == "everyday" and kind == "one_off") or not in_slice(r):
            continue
        mk = r["purchase_date"][:7]
        series[mk] -= r["amount"]
        if parts_level:
            p = part_of(r)
            per[p][mk] -= r["amount"]
            latest[p] = r
        if mk == this:
            rows.append({**store.txn_item(r), "kind": kind})
            if r["amount"] < 0:
                count += 1
                if parts_level:
                    counts[part_of(r)] += 1

    def typical_of(values: Dict[str, int]) -> Optional[int]:
        return dashboard._median([values.get(k, 0) for k in typical_keys]) if typical_keys else None

    total = series.get(this, 0)
    parts: List[Dict[str, Any]] = []
    for key, values in per.items():
        typical = typical_of(values)
        months = [values.get(k, 0) for k in keys]
        if not values.get(this) and not typical:
            continue
        if parts_level == "group":
            label, grp = _group_label(key), key
        elif parts_level == "category":
            label, grp = _category_label(key), group
        else:
            label, grp = store.txn_item(latest[key])["merchant"] or "—", _group_of(latest[key].get("category") or "")
        parts.append({"key": key, "label": label, "group": grp, "total": values.get(this, 0), "typical": typical,
                      "count": counts.get(key, 0), "months": months, "drill": True})
    parts.sort(key=lambda p: (-p["total"], -(p["typical"] or 0), -sum(p["months"]), p["label"]))
    if parts_level == "merchant" and len(parts) > MAX_MERCHANTS + 1:
        rest = parts[MAX_MERCHANTS:]
        parts = parts[:MAX_MERCHANTS] + [{
            "key": None, "label": f"{len(rest)} more merchants", "group": None,
            "total": sum(p["total"] for p in rest), "typical": None, "count": sum(p["count"] for p in rest),
            "months": [sum(p["months"][i] for p in rest) for i in range(len(keys))], "drill": False}]
    for p in parts:
        p["share"] = round(p["total"] / total, 4) if total > 0 and p["total"] > 0 else 0

    path: List[Dict[str, Any]] = []
    if group:
        path.append({"level": "group", "key": group, "label": _group_label(group)})
    if category and not (category == UNCATEGORIZED or len(categories.in_group(group)) == 1):
        path.append({"level": "category", "key": category, "label": _category_label(category)})
    if merchant:
        name = next((x["merchant"] for x in reversed(rows)), None)
        if name is None:
            hit = next((r for r in reversed(book.rows) if in_slice(r)), None)
            name = store.txn_item(hit)["merchant"] if hit else merchant.lstrip("~")
        path.append({"level": "merchant", "key": merchant, "label": name or "—"})

    if merchant:
        charges = sorted(rows, key=lambda t: (t["purchase_date"], t["id"]), reverse=True)[:MERCHANT_CHARGES]
    else:
        charges = sorted(rows, key=lambda t: (t["amount"], t["purchase_date"]))[:TOP_CHARGES]
    return {"month": this, "label": periods.month_label(first), "in_progress": current, "elapsed": elapsed,
            "days": days, "mode": mode,
            "months": [{"month": k, "label": dashboard._month_label(m)} for k, m in zip(keys, span)],
            "level": level, "path": path, "parts_level": parts_level,
            "total": total, "typical": typical_of(series), "count": count,
            "series": [series.get(k, 0) for k in keys], "parts": parts, "charges": charges}
