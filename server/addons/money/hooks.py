"""The money addon's background work and composer hooks (docs/money.md):

- at start: end what a previous process left mid-sync, then classify what is
  still missing;
- every minute (after 15 s): start every due source of the user;
- every 30 minutes (after 2 min): make the default money watches still missing and emit the money events
  that are due (``alerts.tick``);
- Now screen: unusual charges (``money:<id>``; answered with a choice: ``marks.choose``), ways to save
  (``money_save:<key>``; this month's move first), and monthly target warnings/results
  (``money_target:<key>:<YYYY-MM>``);
- morning briefing: bills due today and unusual charges (``money``);
- weekly review: money spending & savings summary, and the best open savings ideas as items (``saving``:
  accept / dismiss / target);
- global search: transactions by merchant, description, note or amount (``transaction``);
- context chats for ``transaction`` and ``saving``;
- self-check: ``money`` (each bank/card source syncs cleanly);
- providers: ``money_week_lines``, ``telegram_reply``, ``money_moves`` (evidence.py);
- the dashboard's Money widget (``money``: the month so far, where it is
  heading, the bank balance forecast; drawn by ``web/widget.js``).
"""

import asyncio
import datetime
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from core import cards, clock, now as now_screen, user_locale
from core.addons import (BriefingContext, Card, Check, ContextRequest, Fix, Hit, NowContext, Section, WidgetContext,
                         helpers, minutes, store)
from core.db import get_db_connection
from core.users import User
from addons.money import (alerts, classify, config, dashboard as money_dashboard, evidence, insights, marks, otp, periods,
                          providers, queries, savings, schedule, signals, store as money_store, sync)
from addons.money.addon import addon

logger = logging.getLogger(__name__)

MAX_MONEY = 6
MONEY_DAYS = 3
MAX_SAVINGS = 2
SAVINGS_DUE_DAYS = 14
SAVINGS_NEW_DAYS = 7
TARGET_WARN_SHARE = 0.8
TARGET_RESULT_DAYS = 3


@addon.job(at_start=True)
async def recover(user: User) -> None:
    sync.recover(user)
    await classify.catch_up_user(user)


@addon.job(every=minutes(schedule.INTERVAL_SECONDS / 60), delay=schedule.STARTUP_DELAY_SECONDS)
async def start_due_syncs(user: User) -> List[str]:
    return schedule.tick_user(user)


@addon.job(every=minutes(30), delay=120)
async def send_alerts(user: User) -> List[str]:
    return await alerts.tick(user, clock.now())


async def still_holds(user: User, key: str, data: Dict[str, Any]) -> bool:
    """Whether what a default watch told of is still so (``alerts.holds``)."""
    return await asyncio.to_thread(alerts.holds, user, key, data, clock.now().date())


for _kind in alerts.KINDS:
    addon.still_true(_kind)(still_holds)


@addon.on("phone.notification.ingested")
async def on_notifications(user: User, data: Dict[str, Any]) -> None:
    ids = [str(i) for i in (data.get("ids") or []) if i]
    if ids:
        await asyncio.to_thread(signals.observe, user, ids)


# --- Now screen -----------------------------------------------------------------------------

def unusual_cards(user: User, now: datetime.datetime, hidden: Dict[str, Any]) -> List[Card]:
    if not store.is_connected(user, config.ADDON):
        return []
    out: List[Card] = []
    for u in insights.unusual(user, now.date() - datetime.timedelta(days=MONEY_DAYS - 1)):
        t = u["transaction"]
        if f"money:{t['id']}" in hidden:
            continue
        facts = [f"{t['account_label']} · {helpers.fmt_date(t['purchase_date'])}", t["category_label"]]
        facts += [f"Installment {b['number']} of {b['total']}" for b in t["badges"] if b["type"] == "installment"]
        facts += [f"{b['currency']} {b['amount'] / 100:,.2f}" for b in t["badges"] if b["type"] == "foreign"]
        if t["description"] and t["description"] != t["merchant"]:
            facts.append(cards.clip(t["description"], 80))
        out.append(Card(
            id=f"money:{t['id']}", kind="money", source=f"Money · {t['account_label']}",
            title=u["title"], why=u["why"][:1].upper() + u["why"][1:],
            primary=cards.action("choose", "It's expected"),
            secondary=[cards.action("open", "Ask Dana", client=True)], schedulable=False,
            ref={"type": "transaction", "id": t["id"]}, about="money.unusual",
            blocks=[{"type": "facts", "label": "Charge", "items": facts}, choice_block(t)],
        ))
    return out[:MAX_MONEY]


def choice_block(t: Dict[str, Any]) -> Dict[str, Any]:
    """The ``choices`` block of a flagged charge's card: what the user says about it (``marks.CHOICES``)."""
    merchant = cards.clip(t["merchant"] or "this merchant", 30)
    options = [("expected", "Expected", "It's expected", "Dana won't flag this charge again"),
               ("one_off", "A one-off", "Mark one-off", "Left out of typical spending and the forecast"),
               ("not_mine", "Not mine", "Not mine", "Kept in Your choices on the Money page to follow up"),
               ("quiet", f"Don't flag {merchant}", "Don't flag again", f"Dana won't flag {merchant} again")]
    return {"type": "choices", "label": "This charge is", "key": "choice",
            "options": [{"label": label, "value": value, "selected": value == "expected", "action_label": action,
                         "message": message} for value, label, action, message in options]}


def savings_cards(user: User, now: datetime.datetime, hidden: Dict[str, Any]) -> List[Card]:
    if not store.is_connected(user, config.ADDON):
        return []
    today = now.date()
    try:
        items = savings.overview(user, today)["items"]
    except Exception as e:
        logger.warning(f"Now savings cards for user {user.id} failed: {e}")
        return []
    sh = money_store.money_text
    move = alerts.month_move(user, today)
    saves: List[Card] = []
    targets: List[Card] = []
    for i in items:
        if not i["active"]:
            continue
        if i["group"] == "save" and i["status"] in ("open", "doing"):
            until = (i.get("timing") or {}).get("until")
            left = (datetime.date.fromisoformat(until) - today).days if until else None
            fresh = (i["type"] == "bill" and i["status"] == "open"
                     and (today - datetime.date.fromisoformat(i["first_seen"])).days <= SAVINGS_NEW_DAYS)
            is_move = i["key"] == move and i["status"] == "open"
            if not ((left is not None and 0 <= left <= SAVINGS_DUE_DAYS) or fresh or is_move):
                continue
            item_id = f"money_save:{i['key']}"
            if item_id in hidden:
                continue
            s = i["saving"]
            facts = [f"Saves {sh(s['low'])}–{sh(s['high'])} a year" if s and s["low"] != s["high"]
                     else f"Saves {sh(s['high'])} a year" if s else f"{sh(i['at_stake'])} a year at stake"]
            if i["steps"]:
                facts.append(i["steps"][0]["text"])
            why = (f"{i['timing']['label']} · in {left} day{'s' if left != 1 else ''}" if left is not None
                   and (i.get("timing") or {}).get("label") else i["summary"])
            card = Card(
                id=item_id, kind="money", source="Money · This month's move" if is_move else "Money · Ways to save",
                title=i["title"], why=why,
                primary=cards.action("open", "Ask Dana", client=True),
                secondary=[cards.action("dismiss", "Dismiss")], schedulable=False, can_wait=True,
                ref={"type": "saving", "id": i["key"]},
                blocks=[{"type": "facts", "label": "Saving", "items": facts}],
            )
            if is_move:
                saves.insert(0, card)
            else:
                saves.append(card)
        t = i.get("target")
        if i["status"] != "watching" or not t:
            continue
        name = savings.short_name(user, i["key"])
        month = today.strftime("%Y-%m")
        if t["monthly"] and t["this_month"] >= TARGET_WARN_SHARE * t["monthly"] and f"money_target:{i['key']}:{month}" not in hidden:
            share = round(t["this_month"] / t["monthly"] * 100)
            targets.append(Card(
                id=f"money_target:{i['key']}:{month}", kind="money", source="Money · Spending to watch",
                title=f"{name}: {sh(t['this_month'])} of {sh(t['monthly'])} this month",
                why=f"{share}% of your target with {t['days_left']} day{'s' if t['days_left'] != 1 else ''} left",
                primary=cards.action("open", "Ask Dana", client=True),
                secondary=[cards.action("dismiss", "Dismiss")], schedulable=False, can_wait=True,
                ref={"type": "saving", "id": i["key"]},
                blocks=[{"type": "facts", "label": "Target",
                         "items": [f"Target {sh(t['monthly'])} a month", f"Spent {sh(t['this_month'])} so far"]}],
            ))
        last = t["months"][-1] if t["months"] else None
        if (today.day <= TARGET_RESULT_DAYS and last and f"money_target:{i['key']}:{last['month']}" not in hidden
                and last["month"] == (today.replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")):
            label = datetime.date.fromisoformat(last["month"] + "-01").strftime("%B")
            why = (f"Under your target by {sh(last['target'] - last['spent'])}" if last["under"]
                   else f"Over your target by {sh(last['spent'] - last['target'])}")
            targets.append(Card(
                id=f"money_target:{i['key']}:{last['month']}", kind="money", source="Money · Spending to watch",
                title=f"{name} in {label}: {sh(last['spent'])} of {sh(last['target'])}", why=why,
                primary=cards.action("open", "Ask Dana", client=True),
                secondary=[cards.action("dismiss", "Dismiss")], schedulable=False, can_wait=True,
                ref={"type": "saving", "id": i["key"]},
                blocks=[{"type": "facts", "label": "Target",
                         "items": [f"Saved {sh(t['saved'])} against your usual pace so far"]}],
            ))
    return saves[:MAX_SAVINGS] + targets[:MAX_SAVINGS]


@addon.now_cards(order=60)
def money_now_cards(user: User, ctx: NowContext) -> List[Card]:
    return unusual_cards(user, ctx.now, ctx.hidden) + savings_cards(user, ctx.now, ctx.hidden)


@addon.now_action("money")
async def act_money(user: User, txn_id: str, action: str, args: Dict[str, Any],
                    now: datetime.datetime) -> Dict[str, Any]:
    if money_store.get_transaction(user, txn_id) is None:
        raise cards.ActError("Transaction not found", 404)
    if action == "choose":
        try:
            done = await asyncio.to_thread(marks.choose, user, txn_id, str(args.get("choice") or "expected"))
        except marks.Invalid as e:
            raise cards.ActError(str(e))
        c = done["choice"]
        msg = (f"Dana won't flag {c['label']} again" if c["scope"] == "merchant"
               else f"Marked {c['choice_label'].lower()}")
        return cards.result(msg, done["undo_id"])
    if action in ("snooze", "schedule"):
        slot = str(args.get("slot") or "")
        until = now_screen.hide_until_for_slot(slot, now) if slot else cards.until_from(args, now)
        if not until:
            raise cards.ActError("snooze needs minutes, until or slot")
        msg = f"Hidden until {helpers.when_phrase(until, now)}"
        return cards.result(msg, cards.hide_with_undo(user, f"money:{txn_id}", until, msg))
    raise cards.ActError(f"'{action}' isn't an action for a charge")


async def _hide_saving_card(user: User, key: str, item_id: str, action: str, args: Dict[str, Any],
                            now: datetime.datetime) -> Dict[str, Any]:
    if await asyncio.to_thread(savings.get_item, user, key, now.date()) is None:
        raise cards.ActError("Saving not found", 404)
    if action == "dismiss":
        msg = "Dismissed"
        return cards.result(msg, cards.hide_with_undo(user, item_id, cards.FAR, msg, reason="dismiss"))
    if action in ("snooze", "schedule"):
        slot = str(args.get("slot") or "")
        until = now_screen.hide_until_for_slot(slot, now) if slot else cards.until_from(args, now)
        if not until:
            raise cards.ActError("snooze needs minutes, until or slot")
        msg = f"Hidden until {helpers.when_phrase(until, now)}"
        return cards.result(msg, cards.hide_with_undo(user, item_id, until, msg))
    raise cards.ActError(f"'{action}' isn't an action for a saving")


@addon.now_action("money_save")
async def act_money_save(user: User, key: str, action: str, args: Dict[str, Any],
                         now: datetime.datetime) -> Dict[str, Any]:
    return await _hide_saving_card(user, key, f"money_save:{key}", action, args, now)


@addon.now_action("money_target")
async def act_money_target(user: User, ref: str, action: str, args: Dict[str, Any],
                           now: datetime.datetime) -> Dict[str, Any]:
    key, _, month = ref.rpartition(":")
    if not key or not re.fullmatch(r"\d{4}-\d{2}", month):
        raise cards.ActError("id must look like 'money_target:<key>:<YYYY-MM>'")
    return await _hide_saving_card(user, key, f"money_target:{ref}", action, args, now)


# --- Briefing, weekly review & providers ----------------------------------------------------

@addon.review("money")
def review_money(user: User, ctx: BriefingContext) -> Optional[Section]:
    try:
        week = queries.week(user, ctx.now.date())
    except Exception as e:
        logger.warning(f"Review money section for user {user.id} failed: {e}")
        return None
    try:
        week["savings"] = savings.week_line(user, ctx.now.date())
    except Exception as e:
        logger.warning(f"Review savings line for user {user.id} failed: {e}")
        week["savings"] = None
    items = review_items(user, ctx.now.date())
    if not (week["spent"] or week["usual"] or week["new_recurring"] or week["price_changes"] or week["savings"]
            or items):
        return None
    return Section({"money": week}, items=items)


REVIEW_SAVINGS = 3


def review_items(user: User, today: datetime.date) -> List[Dict[str, Any]]:
    """The best open savings ideas (a way to save, or spending to watch with a suggested target) as weekly-review
    items of type ``saving``."""
    try:
        items = savings.overview(user, today)["items"]
    except Exception as e:
        logger.warning(f"Review savings items for user {user.id} failed: {e}")
        return []
    sh = money_store.money_text
    out = []
    for i in items:
        if not i["active"] or i["status"] != "open":
            continue
        s = i.get("saving")
        if i["group"] == "save" and s:
            facts = [f"saves {sh(s['low'])}–{sh(s['high'])} a year" if s["low"] != s["high"]
                     else f"saves {sh(s['high'])} a year"]
        elif i["group"] == "watch" and i.get("suggested_target"):
            facts = [f"{sh(i['at_stake'])} a year at stake" if i.get("at_stake") else "spending to watch",
                     f"a target of {sh(i['suggested_target'])} a month"]
        else:
            continue
        if i.get("steps"):
            facts.append(f"first step: {i['steps'][0]['text']}")
        out.append({"ref": i["key"], "type": "saving", "title": i["title"], "why": "saving_idea", "facts": facts,
                    "group": None})
        if len(out) >= REVIEW_SAVINGS:
            break
    return out


@addon.review_action("saving", ("accept", "dismiss", "target"), primary=False,
                     ask=("accept", "target"))
async def apply_review_saving(user: User, item: Dict[str, Any], action: str, decision: Dict[str, Any],
                              today: datetime.date) -> str:
    """accept: on it (a way to save) or worth it (spending to watch); dismiss: not for the user; target: watch it
    with the suggested monthly target."""
    found = await asyncio.to_thread(savings.get_item, user, item["ref"], today)
    if found is None:
        raise LookupError("that saving is gone")
    status = {"accept": "doing" if found["group"] == "save" else "accepted", "dismiss": "dismissed",
              "target": "watching"}[action]
    try:
        await asyncio.to_thread(savings.update, user, item["ref"], status=status, today=today)
    except savings.Invalid as e:
        raise ValueError(str(e))
    return {"doing": "on it", "accepted": "worth it", "dismissed": "dismissed", "watching": "watching with a target"}[status]


# --- Briefing & search ----------------------------------------------------------------------

@addon.briefing("money", default=None, rank=35)
def briefing_money(user: User, ctx: BriefingContext) -> Optional[Section]:
    """Bills due today (card bills, standing orders, yearly charges: the forecast's events) and the unusual
    charges since yesterday: ``{due: [{label, kind, amount, estimated}], unusual: [{transaction_id, title,
    why}], currency}`` (amounts positive, in minor units)."""
    today = ctx.now.date()
    try:
        book = money_dashboard.load(user, today)
        fc = money_dashboard.forecast(user, 7, book)
        flagged = insights.unusual(user, today - datetime.timedelta(days=1))
    except Exception as e:
        logger.warning(f"Briefing money section for user {user.id} failed: {e}")
        return None
    due = [{"label": e["label"], "kind": e["kind"], "amount": -e["amount"], "estimated": e["estimated"]}
           for e in (fc["events"] if fc else []) if e["date"] == today.isoformat() and e["amount"] < 0]
    unusual = [{"transaction_id": u["transaction"]["id"], "title": u["title"], "why": u["why"]} for u in flagged]
    if not due and not unusual:
        return None
    sh = money_store.money_text
    points = [f"{d['label']} {'about ' if d['estimated'] else ''}{sh(d['amount'])} due today" for d in due[:3]]
    points += [f"Unusual: {u['title']} ({u['why']})" for u in unusual[:2]]
    return Section({"due": due, "unusual": unusual, "currency": money_store.home_currency()}, points=points)


@addon.search
def search_money(user: User, q: str, limit: int) -> List[Hit]:
    """The user's transactions whose merchant, description, memo or note matches, or whose amount is ``q``."""
    try:
        found = queries.search(user, query=q, limit=limit)["transactions"]
    except (ValueError, queries.NotFound):
        return []
    out = []
    for t in found:
        when = periods.short_date(datetime.date.fromisoformat(t["purchase_date"]))
        text = f"{t['merchant']} {t.get('note') or ''}"
        score = helpers.match_score(t["merchant"], q) if q.casefold() in text.casefold() else 0.5
        out.append(Hit("transaction", t["id"], f"{money_store.money_text(abs(t['amount']))} · {t['merchant']}",
                       " · ".join(x for x in (t["account_label"], when, t.get("note") or "") if x), score=score,
                       extra={"amount": t["amount"], "purchase_date": t["purchase_date"]}))
    return sorted(out, key=lambda h: -h.score)[:limit]


@addon.provide("money_week_lines")
def provide_week_lines(week: Dict[str, Any]) -> List[str]:
    return queries.week_lines(week)


@addon.provide("money_moves")
def provide_money_moves(user: User, amount: int, start: datetime.date, end: datetime.date) -> Dict[str, Any]:
    return evidence.moves(user, amount, start, end)


@addon.provide("telegram_reply")
def provide_telegram_reply(user: User, text: str) -> Optional[str]:
    return otp.telegram_reply(user, text)


# --- Context chats --------------------------------------------------------------------------

@addon.context_card("transaction")
def transaction_card(user: User, ref_id: str) -> Dict[str, Any]:
    return queries.chat_context(user, ref_id)


@addon.context("transaction")
def transaction_context(user: User, ref_id: str, req: ContextRequest) -> Optional[str]:
    return queries.context_prompt(user, ref_id)


@addon.context_card("saving")
def saving_card(user: User, ref_id: str) -> Dict[str, Any]:
    return savings.chat_context(user, ref_id)


@addon.context("saving")
def saving_context(user: User, ref_id: str, req: ContextRequest) -> Optional[str]:
    return savings.context_prompt(user, ref_id)


# --- Self-check -----------------------------------------------------------------------------

@addon.selfcheck("money", "Bank and card syncs", after="briefing")
def check_money(user: User, now: datetime.datetime) -> Check:
    with get_db_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT company, label, state, state_reason, error_type, last_ok_at, created_at FROM money_sources "
            "WHERE user_id = ? "
            "ORDER BY created_at, id", (user.id,)).fetchall()]
    if not rows:
        return Check(True, "no bank or card added")
    problems: List[Tuple[str, str]] = []
    for r in rows:
        name = (r.get("label") or "").strip() or providers.name_of(r["company"])
        last_ok = helpers.parse_time(r.get("last_ok_at"))
        if r["state"] == "needs_code":
            problems.append((f"{name} is waiting for a sign-in code",
                             f"{name}: waiting for the SMS sign-in code (enter it on the Money page or in Telegram)"))
        elif r["state"] == "needs_attention" and r.get("error_type") in providers.RECONNECT_ERRORS:
            continue  # its own Reconnect check says it (core/checks.py)
        elif r["state"] == "needs_attention":
            problems.append((f"{name} needs its login fixed", f"{name}: {r.get('state_reason') or 'the login failed'}"))
        else:
            since = last_ok or helpers.parse_time(r.get("created_at"))
            if since and (now - since).total_seconds() > config.STALE_HOURS * 3600:
                quiet = helpers.span((now - since).total_seconds())
                why = f" ({r['state_reason']})" if r.get("state_reason") else ""
                problems.append((f"{name} hasn't synced for {quiet}",
                                 f"{name}: no successful sync for {quiet}{why}" if last_ok
                                 else f"{name}: never synced{why}"))
    ok_times = [t for r in rows for t in (helpers.parse_time(r.get("last_ok_at")),) if t]
    latest = max(ok_times) if ok_times else None
    if problems:
        detail = problems[0][1] + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else "")
        return Check(False, detail, latest, title=problems[0][0],
                     why="New transactions are missing from the Money page and Dana's answers.",
                     blocks=[{"type": "facts", "label": "Banks and cards", "items": [p[1] for p in problems]}],
                     fix=Fix.screen("money", "Open Money"))
    return Check(True, f"synced {helpers.ago(latest, now) if latest else 'never'}", latest)


@addon.widget("money", title="Money", script="widget.js", icon="wallet", refresh=900, sizes=("medium", "small"),
              description="This month's spending so far and where it is heading, and the bank balance ahead")
def money_widget(user: User, ctx: WidgetContext) -> Dict[str, Any]:
    """The month in progress, one-offs left out (``month`` its name, ``spent``,
    ``typical``, ``on_track`` or None before a week has passed), the bank
    balance (``balance``) and the lowest point of the coming weeks (``low``:
    ``{date, balance, days}``) when a bank balance is known; amounts in minor
    units of ``currency``."""
    book = money_dashboard.load(user)
    month = money_dashboard.trends(book)
    groups = month["groups"]
    heading = [g["on_track"] for g in groups if g.get("on_track") is not None]
    fc = money_dashboard.forecast(user, money_dashboard.SOON_DAYS, book)
    return {"month": month["label"], "currency": user_locale.currency(user),
            "spent": sum(g["total"] for g in groups), "typical": sum(g["typical"] or 0 for g in groups),
            "on_track": sum(g["on_track"] if g.get("on_track") is not None else g["total"] for g in groups)
            if heading else None,
            "balance": fc["balance"] if fc else None, "low": fc["soon_low"] if fc else None}
