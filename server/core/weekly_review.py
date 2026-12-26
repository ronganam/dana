"""Weekly review: every Saturday evening, each user tidies their lists in one go.

1. Plain queries find what needs a decision among the user's own data via each
   active addon's ``@addon.review`` hook (tasks: overdue / snoozed / stale;
   phone: old pending suggestions; people: drifting contacts; money: week
   spending & savings summary; any installed addon's section): at most the
   section's ``max_items`` each, in section order, each item tagged with its
   ``section``; items the user snoozed are left out until their date
   (``review_snoozes``).
2. The model proposes one action per item from each type's ``@addon.review_action``
   plus a few lines about the week, written for them (``core/user_profile.for_user``).
3. They review the list (phone, web: grouped by section, each item with its
   type's actions, ``snooze`` and ``keep``), untick what they disagree with and
   apply it with one call: ``POST /api/review/{id}/apply``; ``snooze`` is core's
   (the item comes back in a later review after ``due_date``, default
   :data:`SNOOZE_DAYS`).

An item may narrow its type's actions (``allowed``, with its ``default`` when no
model answers): the tasks addon offers only drop it / someday / break it down
for a task snoozed again and again or untouched for months.

Not offered again (:func:`passed_over`): an item the user passed over in each of
their last :data:`IGNORED_REVIEWS` reviews — left unticked or on keep in an
applied one, in one never answered (superseded, dismissed), or already left out
— is left out while it is as it was then (its ``state``, else its title, date,
why, list and priority); it comes back once it changes. Left-out items are
listed in the review (``left_out``), never dropped silently.

For every user with a primary review addon (``tasks``); reviews belong to their
user (``weekly_reviews.user_id``). Schedule: ``WEEKLY_REVIEW_AT`` ("sat 20:00");
a review missed by a restart is still made until noon the next day; only for a
user something reaches (:func:`reachable`), and not when there is nothing to
decide and nothing happened. One review per user and ISO week; a new review
supersedes every pending one of theirs (of any week), and so does the next
scheduled one that finds nothing to make: an unanswered review never piles up
or lingers past its week.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import re
import uuid
from typing import Any, Dict, List, Optional

from core import authorship, briefing, budget, clock, composers, llm, notify as notify_mod, undo, user_locale, user_profile, users
from core.addons import BriefingContext, registry, store
from core.addons.helpers import next_weekday, valid_future_date
from core.db import get_db_connection
from core.notify import notify
from core.users import User

logger = logging.getLogger(__name__)

REVIEW_AT = os.getenv(clock.REVIEW_AT_ENV, clock.DEFAULT_REVIEW_AT)
MAX_ITEMS = int(os.getenv("REVIEW_MAX_ITEMS", "25"))
REVIEW_TELEGRAM = os.getenv("REVIEW_TELEGRAM", "1") != "0"
# How long a snoozed item stays out of the reviews when no date is given.
SNOOZE_DAYS = 14
SNOOZE = "snooze"
# Proposed but never ticked for the user, whatever the type (an addon names more: ``review_action(ask=…)``).
ASK_FIRST = ("delete",)
# An item passed over in this many reviews in a row is left out until it changes.
IGNORED_REVIEWS = 2
DEFAULT_SECTION_ITEMS = 8
# user id → the lock that keeps one generation of their review at a time.
_locks: Dict[str, asyncio.Lock] = {}


def _review_addons() -> List[str]:
    """The primary addons a review is about (``@addon.review_action(..., primary=True)``), in addon order."""
    return list(dict.fromkeys(h.addon for h in registry.hooks("review_action", None) if h.option("primary", True)))


def actions_for(item_type: str) -> tuple:
    """What may be proposed for an item of ``item_type`` (() for an unknown type)."""
    hook = registry.hook_for("review_action", item_type, None)
    return tuple(hook.option("actions", ())) if hook else ()


def allowed_for(item: Dict[str, Any]) -> tuple:
    """What may be proposed for ``item``: its type's actions, narrowed by the item's own ``allowed``."""
    actions = actions_for(item.get("type", ""))
    own = item.get("allowed")
    if isinstance(own, (list, tuple)) and own:
        narrowed = tuple(a for a in own if a in actions)
        return narrowed or actions
    return actions


def available(user: Optional[User]) -> bool:
    """Whether ``user`` gets a weekly review (a primary review addon connected: ``tasks``)."""
    return user is not None and any(store.is_connected(user, a) for a in _review_addons())


def reachable(user: User) -> bool:
    """Whether a made review reaches ``user`` on its own: a device a channel delivers to, or (``REVIEW_TELEGRAM``)
    their Telegram chat."""
    return notify_mod.has_device_channel(user) or (REVIEW_TELEGRAM and user.telegram_chat_id is not None)


def require(user: User) -> None:
    """Raise ``NotConnected`` (403 ``not_connected``, ``tasks``) when ``user`` gets no review."""
    if not available(user):
        raise store.NotConnected(user, (_review_addons() or ["tasks"])[0])


def _now_iso() -> str:
    return clock.now().isoformat(timespec="seconds")


def week_id(day: Optional[datetime.date] = None) -> str:
    y, w, _ = (day or clock.now().date()).isocalendar()
    return f"{y}-W{w:02d}"


def _parse_at(spec: str):
    m = re.match(r"\s*([a-z]{3})\w*\s+(\d{1,2}):(\d{2})", (spec or "").lower())
    day = clock.weekday_of(m.group(1)) if m else None
    if m is None or day is None:
        return 5, 20, 0
    return day, int(m.group(2)), int(m.group(3))


def is_due(now: datetime.datetime) -> bool:
    wd, hh, mm = _parse_at(REVIEW_AT)
    if now.weekday() == wd and (now.hour, now.minute) >= (hh, mm):
        return True
    return now.weekday() == (wd + 1) % 7 and now.hour < 12


def _loads(raw, default):
    try:
        v = json.loads(raw) if raw else default
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


def money_lines(week: Optional[Dict[str, Any]]) -> List[str]:
    """Short lines describing the money section of a review (empty when none or provider absent)."""
    if not week:
        return []
    hook = registry.provider("money_week_lines", None)
    if hook is None:
        return []
    try:
        return list(hook.func(week) or [])
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Finding what needs a decision
# ---------------------------------------------------------------------------

def snoozed(user: User, today: datetime.date) -> set:
    """The (item type, ref) pairs ``user`` snoozed until after ``today`` (forgetting the ones that are due)."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM review_snoozes WHERE user_id = ? AND until <= ?", (user.id, today.isoformat()))
        conn.commit()
        rows = conn.execute("SELECT item_type, ref FROM review_snoozes WHERE user_id = ?", (user.id,)).fetchall()
    return {(r["item_type"], r["ref"]) for r in rows}


def snooze(user: User, item: Dict[str, Any], until: datetime.date) -> str:
    """Keep ``user``'s review item out of their reviews until ``until``."""
    with get_db_connection() as conn:
        conn.execute("INSERT INTO review_snoozes (user_id, item_type, ref, until, title) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(user_id, item_type, ref) DO UPDATE SET until = excluded.until, title = excluded.title",
                     (user.id, item["type"], str(item["ref"]), until.isoformat(), str(item.get("title") or "")[:200]))
        conn.commit()
    return f"Snoozed until {until.isoformat()}"


def candidates(user: User, now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
    """What needs a decision among ``user``'s own items: each active addon's
    ``@addon.review`` section (at most its ``max_items``, snoozed items left out),
    and the sections as listed (``{key, title, count, more}``)."""
    now = now or clock.now()
    parts = briefing.collect("review", user, now)
    hooks = {h.key: h for h in registry.hooks("review", user)}
    hidden = snoozed(user, now.date())
    passed = passed_over(user, [i for p in parts.values() for i in p.items])
    left_out: List[Dict[str, Any]] = []
    order = {"overdue": 0, "worn_out": 1, "snoozed_often": 2, "stale": 3, "old_suggestion": 4, "drifting": 5}
    items: List[Dict[str, Any]] = []
    sections: List[Dict[str, Any]] = []
    data: Dict[str, Any] = {}
    lines: List[str] = []
    for key, p in parts.items():
        data.update(p.data or {})
        lines += p.points
        hook = hooks.get(key)
        cap = int(hook.option("max_items", DEFAULT_SECTION_ITEMS)) if hook else DEFAULT_SECTION_ITEMS
        own = sorted((i for i in p.items if (i.get("type"), str(i.get("ref"))) not in hidden),
                     key=lambda i: order.get(i.get("why"), 9))
        out = [i for i in own if (i.get("type"), str(i.get("ref"))) in passed]
        left_out += [{**i, "section": key} for i in out]
        own = [i for i in own if (i.get("type"), str(i.get("ref"))) not in passed]
        room = max(0, MAX_ITEMS - len(items))
        shown = [{**i, "section": key} for i in own[:min(cap, room)]]
        items += shown
        if own or out:
            title = (hook.option("title", "") if hook else "") or key.replace("_", " ").capitalize()
            sections.append({"key": key, "title": title, "count": len(shown), "more": len(own) - len(shown),
                             "left_out": len(out)})
    groups = list(data.get("groups") or [])
    stats = {"done": 0, "done_titles": [], "created": 0, "open": 0, **(data.get("stats") or {}),
             "overdue": sum(1 for i in items if i["why"] == "overdue")}
    return {"items": items, "sections": sections, "stats": stats, "groups": groups, "money": data.get("money"),
            "left_out": left_out, "lines": lines}


def _fingerprint(item: Dict[str, Any], with_state: bool) -> tuple:
    base = tuple(str(item.get(k) or "") for k in ("title", "due_date", "why", "group", "priority"))
    return base + ((str(item.get("state") or ""),) if with_state else ())


def _unchanged(now_item: Dict[str, Any], then: Dict[str, Any]) -> bool:
    """``now_item`` is as it was in an earlier review (its ``state`` when both have one)."""
    with_state = bool(now_item.get("state")) and bool(then.get("state"))
    return _fingerprint(now_item, with_state) == _fingerprint(then, with_state)


def passed_over(user: User, items: List[Dict[str, Any]]) -> set:
    """The (type, ref) of ``items`` the user passed over in each of their last :data:`IGNORED_REVIEWS`
    reviews (unticked or kept in an applied one, any item of one never answered, or left out of it)
    and that are as they were in the latest of them."""
    # A pending review of these last days is still waiting for an answer (made again by hand): not passed over.
    fresh = (clock.now() - datetime.timedelta(days=3)).isoformat(timespec="seconds")
    with get_db_connection() as conn:
        rows = conn.execute("SELECT status, data, result FROM weekly_reviews WHERE user_id = ? "
                            "AND NOT (status = 'pending' AND created_at >= ?) "
                            "ORDER BY created_at DESC LIMIT ?", (user.id, fresh, IGNORED_REVIEWS)).fetchall()
    if len(rows) < IGNORED_REVIEWS:
        return set()
    seen: List[Dict[tuple, Dict[str, Any]]] = []
    for r in rows:
        d = _loads(r["data"], {})
        acted = set()
        if r["status"] == "applied":
            acted = {str(x.get("ref")) for x in (_loads(r["result"], {}).get("items") or []) if isinstance(x, dict)}
        passed: Dict[tuple, Dict[str, Any]] = {}
        for i in (d.get("items") or []) + (d.get("left_out") or []):
            if isinstance(i, dict) and str(i.get("ref")) not in acted:
                passed[(i.get("type"), str(i.get("ref")))] = i
        seen.append(passed)
    out = set()
    for i in items:
        key = (i.get("type"), str(i.get("ref")))
        if all(key in s for s in seen) and _unchanged(i, seen[0][key]):
            out.add(key)
    return out


def worth_making(c: Dict[str, Any]) -> bool:
    """A review has something in it: an item to decide, a task done or made this week, or another section's
    facts (money)."""
    return bool(c["items"] or c["stats"].get("done") or c["stats"].get("created") or c.get("money"))


def money_week(user: User, now: datetime.datetime) -> Optional[Dict[str, Any]]:
    """``user``'s money section for the weekly review (None when unavailable or empty)."""
    try:
        hook = registry.hook_for("review", "money", user)
    except store.NotConnected:
        return None
    if hook is None:
        return None
    section = hook.func(user, BriefingContext(now=now))
    return (section.data or {}).get("money") if section is not None else None


async def next_week(user: User, now: Optional[datetime.datetime] = None) -> Optional[Dict[str, Any]]:
    """Events per day of ``user``'s calendar for the coming 7 days (from tomorrow), the free ones included;
    None without it."""
    now = now or clock.now()
    hook = registry.provider("events_between", user)
    if hook is None:
        return None
    try:
        start = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        evs = await hook.func(user, start, start + datetime.timedelta(days=7), 100)
        if evs is None:
            return None
    except Exception as e:
        logger.info(f"Review: calendar unavailable ({e})")
        return None
    days: Dict[str, List[str]] = {(start + datetime.timedelta(days=i)).date().isoformat(): [] for i in range(7)}
    for e in evs:
        days.setdefault(str(e["start"])[:10], []).append(e["title"])
    per_day = [{"date": d, "weekday": datetime.date.fromisoformat(d).strftime("%a"), "count": len(t), "titles": t[:6]}
               for d, t in sorted(days.items())]
    busiest = max(per_day, key=lambda d: d["count"]) if evs else None
    return {"events": len(evs), "days": per_day, "busiest": busiest}


# ---------------------------------------------------------------------------
# Proposals
# ---------------------------------------------------------------------------

def default_action(item: Dict[str, Any], today: datetime.date) -> Dict[str, Any]:
    """The no-model proposal: the item's own ``default``; reschedule overdue to the next week's first
    day; keep the rest unticked."""
    if item.get("default") in allowed_for(item):
        return {"action": item["default"], "reason": str(item.get("default_reason") or "")}
    if item["why"] == "overdue" and "reschedule" in allowed_for(item):
        return {"action": "reschedule", "due_date": next_weekday(today, clock.week_start_day()).isoformat(),
                "reason": "Overdue — give it a fresh date"}
    if item["type"] == "suggestion":
        return {"action": "dismiss", "reason": "Pending for over a week"}
    if item["type"] == "person":
        return {"action": "reach_out", "due_date": next_weekday(today, clock.week_start_day()).isoformat(),
                "reason": "It's been longer than usual"}
    return {"action": "keep", "reason": ""}


def review_prompt(c: Dict[str, Any], nw: Optional[Dict[str, Any]], today: datetime.date,
                  user: Optional[User]) -> str:
    """The model prompt for ``user``'s review, written for them (their name, pronoun and context)."""
    who = user_profile.for_user(user)
    his = who.possessive
    listing = [{"ref": i["ref"], "type": i["type"], "title": i["title"], "why": i["why"], "facts": i["facts"],
                "group": i.get("group"), "allowed": list(allowed_for(i)),
                **{k: i[k] for k in ("added_by_app", "app_id", "app_columns") if i.get(k)}} for i in c["items"]]
    # Text a connected app wrote (a task's title) follows the list, framed, naming the app (core/authorship.py).
    listing, apps_wrote = authorship.lift(listing)
    done_items, done_wrote = authorship.lift(c["stats"].get("done_items") or [])
    done = ", ".join(str(d.get("title")) for d in done_items) if done_items else ', '.join(c['stats']['done_titles'])
    apps_wrote = "\n".join(x for x in (apps_wrote, done_wrote) if x)
    apps_wrote = f"{apps_wrote}\n" if apps_wrote else ""
    mlines = money_lines(c.get("money"))
    money = f"Money this week: {'; '.join(mlines)}\n" if mlines else ""
    worn = ("- An item allowed only delete / someday / break_down is worn out (put off again and again, or untouched "
            "for months): delete when it no longer matters, someday to park it without a date, break_down when it is "
            "too big to start.\n") if any(i.get("why") == "worn_out" for i in c["items"]) else ""
    return f"""You're helping {who.name} with {his} weekly review (Saturday evening, before the week ahead).

{who.about()}Today: {clock.describe_now()}
This week: {c['stats']['done']} tasks done ({done or 'none'}), {c['stats']['created']} created, {c['stats']['open']} open.
Next week's calendar: {json.dumps(nw, ensure_ascii=False) if nw else 'unknown'}
{money}Task groups: {', '.join(c['groups'])}

Items that need a decision:
{json.dumps(listing, ensure_ascii=False, indent=1)}
{apps_wrote}
For every item return one entry in `items` with its `ref`, an `action` from its `allowed` list, and a short `reason` (≤ 10 words).
- reschedule → `due_date` (YYYY-MM-DD, after {today.isoformat()}); spread work away from next week's busiest day.
- move_group → `group` (one of the task groups).
- reach_out → `due_date` for a "call / message them" task.
- complete only when the title or facts suggest it's already done or no longer relevant; delete for clearly dead items; keep when unsure.
{worn}- Dismiss suggestions that are old and vague; accept ones still clearly useful.
Also return `headline` (3–8 words on the week) and `summary`: 1–3 short fragments about the week and the one coming (no advice-speak, no emoji).
Write in {user_locale.language_name(user_locale.languages(user)[0], native=False)}; keep titles and names as written."""


_SCHEMA = {"type": "object", "properties": {
    "headline": {"type": "string"},
    "summary": {"type": "array", "items": {"type": "string"}},
    "items": {"type": "array", "items": {"type": "object", "properties": {
        "ref": {"type": "string"}, "action": {"type": "string"}, "due_date": {"type": "string"},
        "group": {"type": "string"}, "reason": {"type": "string"}}, "required": ["ref", "action"]}}},
    "required": ["headline", "summary", "items"]}


def asks_first(item_type: str, action: str) -> bool:
    """Whether ``action`` waits for the user's own yes instead of being ticked for them."""
    return action in ASK_FIRST or any(action in h.option("ask", ()) for h in registry.hooks("review_action", None)
                                      if h.key == item_type)


def merge_proposals(c: Dict[str, Any], raw: Optional[Dict[str, Any]], today: datetime.date) -> List[Dict[str, Any]]:
    by_ref = {str(p.get("ref")): p for p in ((raw or {}).get("items") or []) if isinstance(p, dict)}
    groups_lower = {g.lower(): g for g in c["groups"]}
    out = []
    for item in c["items"]:
        p = by_ref.get(item["ref"]) or {}
        action = str(p.get("action") or "").strip().lower()
        proposal = default_action(item, today) if action not in allowed_for(item) else {
            "action": action, "reason": re.sub(r"\s+", " ", str(p.get("reason") or "")).strip()[:120]}
        if proposal["action"] in ("reschedule", "reach_out"):
            proposal["due_date"] = valid_future_date(p.get("due_date") or proposal.get("due_date"), today) \
                or next_weekday(today, clock.week_start_day()).isoformat()
        if proposal["action"] == "move_group":
            g = groups_lower.get(str(p.get("group") or "").strip().lower())
            if not g or g == item.get("group"):
                proposal = {"action": "keep", "reason": proposal.get("reason", "")}
            else:
                proposal["group"] = g
        ask = asks_first(item["type"], proposal["action"])
        out.append({**item, **proposal, "ask": ask, "enabled": proposal["action"] != "keep" and not ask})
    return out


async def generate(user: User, now: Optional[datetime.datetime] = None,
                   week: Optional[str] = None) -> Dict[str, Any]:
    """Make ``user``'s review (superseding every pending one of theirs, of any week)."""
    async with _locks.setdefault(user.id, asyncio.Lock()):
        now = now or clock.now()
        today = now.date()
        c = await asyncio.to_thread(candidates, user, now)
        nw = await next_week(user, now)
        raw = None
        # The monthly budget holding background work leaves the defaults, like a failed model.
        if c["items"] and llm.configured("briefs") and not budget.holds("weekly_review"):
            try:
                with users.acting_as(user):  # usage is theirs
                    raw = await llm.complete_json(review_prompt(c, nw, today, user), _SCHEMA, job="briefs",
                                                  timeout=90, purpose="weekly_review")
            except Exception as e:
                logger.warning(f"Weekly review: the model failed, using defaults ({e})")
        items = merge_proposals(c, raw, today)
        headline = re.sub(r"\s+", " ", str((raw or {}).get("headline") or "")).strip().rstrip(".")[:80]
        if not headline:
            headline = f"{c['stats']['done']} done this week, {len(items)} to decide" if items else "All tidy this week"
        summary = llm.clean_points((raw or {}).get("summary"), 3) if raw else []
        if not summary:
            summary = [f"{c['stats']['done']} tasks done, {c['stats']['created']} new"]
            if nw and nw.get("busiest") and nw["busiest"]["count"] >= 3:
                summary.append(f"Busiest day ahead: {nw['busiest']['weekday']} ({nw['busiest']['count']} events)")
            mlines = money_lines(c.get("money"))
            if mlines:
                summary.append(mlines[0])
        rid = str(uuid.uuid4())
        summary = [*summary, *c["lines"]]  # the sections' own lines, word for word: the model did not see them
        data = {"week": week or week_id(today), "stats": c["stats"], "next_week": nw, "summary": summary,
                "groups": c["groups"], "sections": c["sections"], "items": items, "model": bool(raw),
                "money": c.get("money"),
                "left_out": [{k: i.get(k) for k in ("ref", "type", "title", "why", "section", "due_date", "group",
                                                     "priority", "state")} for i in c.get("left_out") or []]}
        with get_db_connection() as conn:
            conn.execute("UPDATE weekly_reviews SET status = 'superseded', resolved_at = ? "
                         "WHERE user_id = ? AND status = 'pending'", (_now_iso(), user.id))
            conn.execute("INSERT INTO weekly_reviews (id, user_id, week, status, headline, data, created_at) "
                         "VALUES (?, ?, ?, 'pending', ?, ?, ?)",
                         (rid, user.id, data["week"], headline, json.dumps(data, ensure_ascii=False), _now_iso()))
            conn.commit()
        logger.info(f"Weekly review {data['week']} of user {user.id}: {len(items)} items "
                    f"({'model' if raw else 'defaults'})")
        return get_review(user, rid) or {}


# ---------------------------------------------------------------------------
# Reading / delivering / applying
# ---------------------------------------------------------------------------

def _has_money_review(user: User) -> bool:
    try:
        return registry.hook_for("review", "money", user) is not None
    except store.NotConnected:
        return False


def item_actions(item: Any) -> List[str]:
    """What the user may choose for ``item`` (or an item type): its actions (:func:`allowed_for`),
    then ``snooze`` and ``keep``."""
    actions = allowed_for(item) if isinstance(item, dict) else actions_for(item)
    return [a for a in actions if a != "keep"] + [SNOOZE, "keep"]


def _to_api(user: User, r) -> Dict[str, Any]:
    d = _loads(r["data"], {})
    money = d.get("money") if d.get("money") and _has_money_review(user) else None
    items = [{**i, "actions": item_actions(i)} for i in d.get("items") or []]
    return {"id": r["id"], "week": r["week"], "status": r["status"], "headline": r["headline"],
            "summary": d.get("summary") or [], "stats": d.get("stats") or {}, "next_week": d.get("next_week"),
            "groups": d.get("groups") or [], "sections": d.get("sections") or [], "items": items, "money": money,
            "left_out": [{"ref": i.get("ref"), "type": i.get("type"), "title": i.get("title"), "section": i.get("section")}
                         for i in d.get("left_out") or [] if isinstance(i, dict)],
            "result": _loads(r["result"], {}) or None,
            "created_at": r["created_at"], "resolved_at": r["resolved_at"]}


def get_review(user: User, rid: str) -> Optional[Dict[str, Any]]:
    """``user``'s review ``rid`` (None: no such review, or someone else's)."""
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM weekly_reviews WHERE id = ? AND user_id = ?", (rid, user.id)).fetchone()
    return _to_api(user, r) if r else None


def latest(user: User) -> Optional[Dict[str, Any]]:
    """``user``'s newest review that was not superseded (None without ``tasks``)."""
    if not available(user):
        return None
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM weekly_reviews WHERE user_id = ? AND status != 'superseded' "
                         "ORDER BY created_at DESC LIMIT 1", (user.id,)).fetchone()
    return _to_api(user, r) if r else None


def dismiss(user: User, rid: str) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("UPDATE weekly_reviews SET status = 'dismissed', resolved_at = ? "
                           "WHERE id = ? AND user_id = ? AND status = 'pending'", (_now_iso(), rid, user.id))
        conn.commit()
        return cur.rowcount > 0


def restore_pending(user: User, rid: str) -> bool:
    """Undo of :func:`dismiss`: ``user``'s dismissed review back to pending (False when it changed since)."""
    with get_db_connection() as conn:
        cur = conn.execute("UPDATE weekly_reviews SET status = 'pending', resolved_at = NULL "
                           "WHERE id = ? AND user_id = ? AND status = 'dismissed'", (rid, user.id))
        conn.commit()
        return cur.rowcount > 0


async def deliver(r: Dict[str, Any], user: User) -> bool:
    """Push the review to ``user``'s channels and, unless ``REVIEW_TELEGRAM=0``, to them on Telegram."""
    n = sum(1 for i in r["items"] if i.get("enabled"))
    res = await notify_mod.send(user, notify_mod.Message(
        kind="weekly_review", about="weekly_review", label="The weekly review", hours=72,
        data={"id": r["id"], "headline": r["headline"], "items": len(r["items"]), "proposed": n,
              "summary": r["summary"]},
    ))
    ok = any(res.values())
    if REVIEW_TELEGRAM:
        lines = [f"🗓️ Weekly review — {r['headline']}", ""] + [f"• {s}" for s in r["summary"]]
        if r["items"]:
            lines += ["", f"{len(r['items'])} items to decide ({n} with a proposed change). Review in the app or the web."]
        await notify(user, "\n".join(lines))
    return ok


async def apply(user: User, rid: str, decisions: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Apply the enabled items of ``user``'s review. ``decisions`` (from the
    client) override the stored proposals per ref: {ref, action?, due_date?,
    group?, enabled?}; ``snooze`` (any item) keeps it out of the reviews until
    ``due_date`` (default :data:`SNOOZE_DAYS`). Without it, the stored proposals
    are applied as they are. Each change that can be taken back answers with its
    ``undo_id`` (``POST /api/undo/{id}``)."""
    r = get_review(user, rid)
    if not r:
        raise LookupError("Review not found")
    if r["status"] != "pending":
        raise ValueError(f"This review is already {r['status']}")
    today = clock.now().date()
    over = {str(d.get("ref")): d for d in (decisions or []) if isinstance(d, dict) and d.get("ref")}
    results = []
    undo_ids: Dict[str, str] = {}
    for item in r["items"]:
        d = {**item, **{k: v for k, v in over.get(item["ref"], {}).items() if k in ("action", "due_date", "group", "enabled")}}
        if not d.get("enabled") or d.get("action") == "keep":
            continue
        action = str(d.get("action") or "")
        if action == SNOOZE:  # until the client's date (not the proposal's reschedule date), else two weeks
            asked = over.get(item["ref"], {}).get("due_date")
            until = valid_future_date(asked, today) or (today + datetime.timedelta(days=SNOOZE_DAYS)).isoformat()
            results.append({"ref": item["ref"], "action": action, "ok": True,
                            "result": snooze(user, item, datetime.date.fromisoformat(until))})
            continue
        if action not in allowed_for(item):
            results.append({"ref": item["ref"], "ok": False, "error": f"'{action}' isn't allowed here"})
            continue
        try:
            with undo.collect() as undos:
                msg = await _apply_one(item, action, d, today, user)
            results.append({"ref": item["ref"], "action": action, "ok": True, "result": msg})
            if len(undos) == 1:
                undo_ids[str(item["ref"])] = undos[0]["id"]
        except Exception as e:
            results.append({"ref": item["ref"], "action": action, "ok": False, "error": str(e)})
    summary = {"applied": sum(1 for x in results if x["ok"]), "failed": sum(1 for x in results if not x["ok"]),
               "items": results}
    with get_db_connection() as conn:
        conn.execute("UPDATE weekly_reviews SET status = 'applied', result = ?, resolved_at = ? WHERE id = ? AND user_id = ?",
                     (json.dumps(summary, ensure_ascii=False), _now_iso(), rid, user.id))
        conn.commit()
    logger.info(f"Weekly review {r['week']} applied: {summary['applied']} ok, {summary['failed']} failed")
    # An undo lives minutes, the stored result for good: only this answer carries the ids.
    return {**summary, "items": [{**x, "undo_id": undo_ids[x["ref"]]} if x["ok"] and x["ref"] in undo_ids else x
                                 for x in results]}


async def _apply_one(item, action, d, today, user: User) -> str:
    hook = registry.hook_for("review_action", item["type"], user)  # NotConnected: no longer theirs
    if hook is None:
        raise LookupError(f"no addon acts on '{item['type']}' items")
    return str(await hook.func(user, item, action, d, today))


# ---------------------------------------------------------------------------
# Chat context + schedule
# ---------------------------------------------------------------------------

def chat_context(user: User, rid: str) -> Dict[str, Any]:
    r = get_review(user, rid)
    if not r:
        raise LookupError("Review not found")
    return {"kind": "review", "ref_id": rid, "call_id": None, "emoji": "🗓️", "title": f"Weekly review · {r['week']}",
            "subtitle": f"{r['headline']} · {len(r['items'])} items",
            "quick_prompts": ["Go through it with me", "Reschedule everything overdue to next week",
                              "Which of these can I drop?", "Apply it as proposed"]}


def context_prompt(user: User, rid: str) -> Optional[str]:
    r = get_review(user, rid)
    if not r:
        return None
    who = user_profile.for_user(user)
    # A connected app's words framed, naming the app: the chat's turns then carry others' text (core/authorship.py).
    lines = [f"- [{i['type']} {i['ref']}] {authorship.for_prompt(i, 'title', 'an item title')} — {i['why']} "
             f"({authorship.for_prompt(i, 'facts', 'facts about the item', '; '.join(i.get('facts') or []))}) → proposed "
             f"{i.get('action')}{' ' + str(i.get('due_date')) if i.get('due_date') and i.get('action') in ('reschedule', 'reach_out') else ''}"
             f"{' ' + str(i.get('group')) if i.get('action') == 'move_group' else ''}" for i in r["items"]]
    mlines = money_lines(r.get("money"))
    money = f"Money this week: {'; '.join(mlines)}.\n" if mlines else ""
    return (f"## Opened from the weekly review {r['week']} (status {r['status']})\n"
            f"{r['headline']}. {' '.join(r['summary'])}\n{money}"
            "Items and the proposed actions:\n" + ("\n".join(lines) or "- none") +
            f"\nHelp {who.first_name} decide. Make changes with the normal tools (update_task, complete_task, delete_task, "
            "accept_call_suggestion, dismiss_call_suggestion, add_task + link_task_to_person). Keep replies short.")


def review_day(now: datetime.datetime) -> datetime.date:
    """The scheduled review day this moment belongs to (yesterday during the next-morning catch-up)."""
    wd = _parse_at(REVIEW_AT)[0]
    return now.date() if now.weekday() == wd else now.date() - datetime.timedelta(days=1)


async def _scheduled_for(user: User, now: datetime.datetime, week: str) -> bool:
    with get_db_connection() as conn:
        has = conn.execute("SELECT 1 FROM weekly_reviews WHERE user_id = ? AND week = ? AND status != 'superseded'",
                           (user.id, week)).fetchone()
    if has or not worth_making(await asyncio.to_thread(candidates, user, now)):
        if not has:
            # Nothing to make this week: last week's unanswered review does not linger either.
            with get_db_connection() as conn:
                conn.execute("UPDATE weekly_reviews SET status = 'superseded', resolved_at = ? "
                             "WHERE user_id = ? AND status = 'pending' AND week != ?", (_now_iso(), user.id, week))
                conn.commit()
        return False
    await deliver(await generate(user, now, week=week), user)
    return True


async def schedule_once(now: Optional[datetime.datetime] = None) -> Dict[str, bool]:
    """When the review is due: make and deliver this week's review of every
    user with a primary review addon whom it reaches, who has none yet and has
    something in it."""
    now = now or clock.now()
    if not is_due(now):
        return {}
    week = week_id(review_day(now))
    return await composers.for_each("Weekly review", lambda u: available(u) and reachable(u),
                                    lambda user: _scheduled_for(user, now, week))


async def schedule_loop(interval_seconds: int = 60) -> None:
    """Make and deliver each user's review of the week when it is due."""
    await asyncio.sleep(20)
    while True:
        await schedule_once()
        await asyncio.sleep(interval_seconds)
