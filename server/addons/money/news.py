"""What Dana reads of the money when she goes over everything (docs/looks.md): a charge that stands out, a price that
went up, a charge that became regular; and what is ahead: a low balance, a big card bill, a renewal, what comes off in
the next days, savings worth doing and targets passed. Never a purchase as such."""

import datetime
from typing import Any, Dict, List, Optional

from core import cards
from core.addons import News, NewsContext
from core.addons.helpers import on_day
from core.users import User
from addons.money import alerts, dashboard, insights, plan, savings, store
from addons.money.addon import addon

AHEAD = 10              # days of expected charges
LATE_TO_ARRIVE = 14     # days: a bank gives a purchase some days after it was made
EXPECTED, SAVINGS = 6, 6


@addon.news(rank=35)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    if not store.txn_rows(user, limit=1):
        return None
    today = ctx.now.date()
    book = dashboard.load(user, today)
    items = savings.overview(user, today, book)["items"]
    # Savings are said below, each with its first step; the alerts' own pick of the month would repeat one.
    known = alerts.candidates(book, today, forecast=dashboard.forecast(user, 60, book), unusual=[], saving_items=[])
    prices = {n.key: f"{n.title}: {n.text} [about {n.data['counterparty']}]" for n in known if n.kind == "price" and n.data["change"] > 0}
    day = ctx.since.date().isoformat()
    fresh = {key for key in prices if key.rsplit(":", 1)[-1] >= day}
    new = _unusual(user, ctx) + [prices[key] for key in prices if key in fresh] + [
        f"New regular charge: {c['merchant']}, {store.money_text(c['amount'])} {insights.cadence_text(c['cadence'])} [about {c['merchant']}]"
        for c in book.charges if c["last_date"] >= day and c["count"] == _first_seen(c["cadence"])]
    opened = [f"{n.title}: {n.text}" for n in known if n.kind not in ("price", "card_bill")]
    opened += [f"{n.title}: {n.text}" for n in known if n.kind == "card_bill" and n.data.get("bigger_than_usual") == "yes"]
    return News(new, opened + _expected(book, today) + _targets(items) + _savings(items) + [prices[key] for key in prices if key not in fresh])


def _first_seen(cadence: str) -> int:
    """How many charges make a regular one of this cadence: with exactly these it was just found."""
    return next(c.min_buckets for c in insights.CADENCES if c.name == cadence)


def _unusual(user: User, ctx: NewsContext) -> List[str]:
    """The charges that stand out and came since the last look (by when Dana got them, not by the day of the purchase)."""
    came = {t["id"] for t in store.txn_rows(user, "t.created_at >= ?", (ctx.since.astimezone(datetime.timezone.utc).isoformat(),))}
    first = min(ctx.since.date(), ctx.now.date() - datetime.timedelta(days=LATE_TO_ARRIVE))
    out = []
    for u in insights.unusual(user, first) if came else []:
        t = u["transaction"]
        if t["id"] in came:
            out.append(f"Unusual charge: {t['merchant']}, {store.money_text(abs(t['amount']))} on {t['purchase_date']}, {t['account_label']}: "
                       f"{u['why']} [transaction_id {t['id']}]")
    return out


def _expected(book: dashboard.Book, today: datetime.date) -> List[str]:
    """The largest regular and yearly charges of the next days, in one line."""
    everyday = {c["merchant"] for c in book.charges if c["cadence"] == "weekly"}        # the bakery is no bill
    due = [d for d in plan._due(book, today - datetime.timedelta(days=1), today + datetime.timedelta(days=AHEAD + 1))
           if d["label"] not in everyday]
    if not due:
        return []
    largest = sorted(sorted(due, key=lambda d: -d["amount"])[:EXPECTED], key=lambda d: d["date"])
    said = "; ".join(f"{d['label']} {store.money_text(d['amount'])} {on_day(datetime.date.fromisoformat(d['date']), today)}"
                     + (" (yearly)" if d["kind"] == "yearly" else "") for d in largest)
    return [f"Comes off in the next {AHEAD} days, {store.money_text(sum(d['amount'] for d in due))} in all"
            f"{', the largest' if len(due) > len(largest) else ''}: {said}"]


def _targets(items: List[Dict[str, Any]]) -> List[str]:
    out = []
    for i in items:
        t = i.get("target")
        if t and t["this_month"] > t["monthly"]:
            out.append(f"Target passed: {i['title']}: {store.money_text(t['this_month'])} this month of {store.money_text(t['monthly'])}, "
                       f"{t['days_left']} days left [key {i['key']}]")
    return out


def _savings(items: List[Dict[str, Any]]) -> List[str]:
    """Those still open that save something, the most urgent and largest first (the page's own order)."""
    out = []
    for i in items:
        s = i.get("saving")
        if i["group"] != savings.SAVE or i["status"] not in ("open", "doing") or not i["active"] or not s or not s["high"]:
            continue
        much = store.money_text(s["high"]) if s["low"] == s["high"] else f"{store.money_text(s['low'])} to {store.money_text(s['high'])}"
        step = i["steps"][0]["text"] if i.get("steps") else ""
        out.append(f"Saving{' the user is working on' if i['status'] == 'doing' else ''}: {cards.clip(i['title'], 140)}: {much} a year"
                   + (f", {(i['timing'] or {}).get('label')}" if (i.get("timing") or {}).get("label") else "")
                   + (f". First step: {cards.clip(step, 160)}" if step else "") + f" [key {i['key']}]")
    return out[:SAVINGS]
