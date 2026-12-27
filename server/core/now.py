"""The Now screen: one short queue of things that need a decision.

``build()`` composes ``GET /api/now`` from plain DB reads, cached outside data
(calendar + weather via addon providers, never awaited for long) and each
active addon's ``@addon.now_cards`` / ``@addon.day_items`` hooks, so it is fast
and makes no model call. ``act()`` carries out ``POST /api/now/act`` — core's
own cards (``approval``, ``check``, ``review``, ``budget``) here, and every addon's card
through its ``@addon.now_action(<prefix>)`` — registering an undo
(``core/undo.py``) for every reversible action.

A connected app's calls waiting for the user's OK (core/connector/held.py) are approval
cards of their own key, ``held`` (:func:`held_items`): old clients, which answer an
approval through its session, never see them.

Cards without a snooze of their own (checks, review, suggestions) are hidden
until a time in ``now_hidden`` (per user: core/now_hidden.py). The contract is
in docs/now.md.
"""
from __future__ import annotations

import asyncio
import copy
import datetime
import logging
import os
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from core import (approval_text, briefing, budget, cards, checks, clock, day, followup, live, now_hidden, shade, undo, users,
                  wake, weekly_review, zones)
from core.runs import SessionBusyError
from core.addons import DayItem, NowContext, registry
from core.addons.helpers import ago, fmt_date, parse_time, when_phrase
from core.connector import (apps as connector_apps, asks as connector_asks, held as held_calls,
                            record as connector_record, scope as connector_scope)
from core.db import connection
from core.users import User

logger = logging.getLogger(__name__)

APPROVAL_MAX_HOURS = 48
WEATHER_TTL = 1800
CALENDAR_WAIT_SECONDS = float(os.getenv("NOW_CALENDAR_WAIT_SECONDS", "1.5"))
# Day strip: hour slots from the next full hour through DAY_LAST_HOUR (the
# 23:00 slot covers 23:00–23:59); between midnight and DAY_FIRST_HOUR it starts
# at DAY_FIRST_HOUR (no slots for the sleeping hours).
DAY_FIRST_HOUR = 6
DAY_LAST_HOUR = 23
# The morning briefing's headline is the lede only this long after it was made.
LEDE_BRIEFING_HOURS = 3
# Now's briefing row shows the morning edition (made or not) until this hour; the evening's once made.
BRIEFING_ROW_UNTIL_HOUR = 14

# Per user: weather cache.
_weather: Dict[str, Dict[str, Any]] = {}
# Per user: the build in flight; callers arriving while it runs share its result.
_building: Dict[str, "asyncio.Task[Dict[str, Any]]"] = {}


# ---------------------------------------------------------------------------
# Formatting & home/wake availability
# ---------------------------------------------------------------------------

def home_zone() -> str:
    """The current user's Home zone name in lower case ("home" without one; core/zones.py)."""
    return zones.home_name(users.current())


def has_home(user: Optional[User]) -> bool:
    """Whether "at home" means something for ``user`` (they have a Home zone)."""
    return zones.home(user) is not None


def has_wake(user: Optional[User]) -> bool:
    """Whether "on waking" means something for ``user`` (the wake flow runs for them)."""
    return wake.available(user)


def is_home(loc: Any) -> bool:
    return isinstance(loc, dict) and str(loc.get("location") or "").lower() in (home_zone(), "home") \
        and (loc.get("event") or "arrive") == "arrive"


def trigger_phrase(triggers: Dict[str, Any], now: Optional[datetime.datetime] = None) -> str:
    """How a reminder fires, as a phrase: 'tomorrow 09:00', 'when you get home'…"""
    triggers = triggers or {}
    if triggers.get("time"):
        dt = cards.parse_local(triggers["time"])
        return when_phrase(dt, now) if dt else str(triggers["time"])
    loc = triggers.get("location")
    if isinstance(loc, dict) and loc.get("location"):
        if is_home(loc):
            return "when you get home"
        zone = str(loc["location"]).title()
        return f"when you leave {zone}" if loc.get("event") == "leave" else f"when you arrive at {zone}"
    if triggers.get("car"):
        return "when you get out of the car" if triggers["car"] == "leave" else "when you get in the car"
    if triggers.get("train"):
        return "when you get off the train" if triggers["train"] == "leave" else "when you're on the train"
    if triggers.get("wake"):
        return "when you wake"
    return ""


def remind_label(triggers: Dict[str, Any], now: Optional[datetime.datetime] = None) -> str:
    triggers = triggers or {}
    if triggers.get("time"):
        return f"Remind me {trigger_phrase(triggers, now)}"
    loc = triggers.get("location")
    if isinstance(loc, dict) and loc.get("location"):
        return "Remind me at home" if is_home(loc) else \
            f"Remind me {trigger_phrase(triggers, now).replace('you ', 'I ')}"
    if triggers.get("car"):
        return "Remind me in the car"
    if triggers.get("train"):
        return "Remind me when I get off the train" if triggers["train"] == "leave" else "Remind me on the train"
    if triggers.get("wake"):
        return "Remind me when I wake"
    return "Add to reminders"


def set_message(triggers: Dict[str, Any], now: Optional[datetime.datetime] = None) -> str:
    phrase = trigger_phrase(triggers, now)
    return f"Reminder set · {phrase}" if phrase else "Added to reminders"


# ---------------------------------------------------------------------------
# Cached outside data: calendar + weather (never block the request for long)
# ---------------------------------------------------------------------------

def _refresh(cache: Dict[str, Any], fn) -> Optional[asyncio.Task]:
    t = cache.get("task")
    if t and not t.done():
        return t
    try:
        cache["task"] = asyncio.get_running_loop().create_task(fn())
    except RuntimeError:
        return None
    return cache["task"]


async def calendar_today(user: User, wait: float = CALENDAR_WAIT_SECONDS) -> Optional[List[Dict[str, Any]]]:
    """``user``'s events today via the ``events_today`` provider (None when unavailable)."""
    hook = registry.provider("events_today", user)
    if hook is None:
        return None
    return await hook.func(user, wait)


async def _fetch_weather(user: User, cache: Dict[str, Any]) -> None:
    try:
        cache["value"] = await briefing.weather(user)
    except Exception as e:
        logger.debug(f"Now: weather failed ({e})")
    finally:
        cache["at"] = time.monotonic()


def weather_cached(user: User) -> Optional[Dict[str, Any]]:
    """``user``'s cached weather (None without a ``weather`` provider)."""
    if registry.provider("weather", user) is None:
        return None
    cache = _weather.setdefault(user.id, {"value": None, "at": 0.0, "task": None})
    if time.monotonic() - cache["at"] > WEATHER_TTL:
        _refresh(cache, lambda: _fetch_weather(user, cache))
    return cache["value"]


async def calendar_near(user: User, wait: float = CALENDAR_WAIT_SECONDS) -> Optional[List[Dict[str, Any]]]:
    """``user``'s events from yesterday to the day after tomorrow, for the day line (None when they could not be read;
    none without a calendar)."""
    hook = registry.provider("events_near", user)
    return await hook.func(user, wait) if hook is not None else []


def _event_start(e: Dict[str, Any]) -> Optional[datetime.datetime]:
    if e.get("all_day") or not e.get("start"):
        return None
    return cards.parse_local(e["start"])


# ---------------------------------------------------------------------------
# Core items: approvals, checks, weekly review
# ---------------------------------------------------------------------------

def _approval_items(now: datetime.datetime, user: User, failed: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """The chat of ``user`` waiting for an answer (approvals are in the conversation core). ``failed`` as in
    :func:`_hook_cards`.

    An approval's ``title`` is its card's title (core/approval_text.py: names what it acts on),
    ``card`` the whole card (question, body, facts, the buttons' ``yes`` / ``no`` words) and
    ``asked`` the user's own request that led to it (raw, for clients that show it apart)."""
    user_id = user.id
    try:
        with connection() as conn:
            rows = conn.execute(
                "SELECT session_id, pending_approval, title, updated_at FROM sessions "
                "WHERE user_id = ? AND pending_approval IS NOT NULL "
                "ORDER BY (session_id = 'main') DESC, updated_at DESC LIMIT 20", (user_id,)).fetchall()
    except Exception as e:
        logger.warning(f"The approvals of user {user_id} could not be read: {e}")
        if failed is not None:
            failed.append("approvals")
        return []
    out: List[Dict[str, Any]] = []
    for r in rows:
        at = parse_time(r["updated_at"])
        if at and (now - at).total_seconds() > APPROVAL_MAX_HOURS * 3600:
            continue
        owner = registry.session_owner(user, r["session_id"])
        if owner is not None and not owner[1].now:
            continue  # an addon's session that shows its decisions itself (a job's: SessionOwner.now)
        p = cards.loads(r["pending_approval"], {})
        if not isinstance(p, dict) or connector_asks.prompt_expired(p, r["session_id"]):
            continue  # a connected app's session's prompt expires like a held call
        status = p.get("status") or "pending_approval"
        if status not in ("pending_approval", "tool_call", "awaiting_selection"):
            continue
        sid = r["session_id"]
        card: Optional[Dict[str, Any]] = None
        if status == "awaiting_selection":
            title = cards.clip(p.get("prompt") or "Dana asked you to pick", 120)
            label, blocks = "Pick", []
            opts = [o.get("label") if isinstance(o, dict) else str(o) for o in (p.get("options") or [])][:6]
            if opts:
                blocks.append({"type": "facts", "label": "Options", "items": [cards.clip(o, 80) for o in opts if o]})
        else:
            card = connector_scope.pending_card(user, sid, p)  # says which connected app asks, for one's work
            title = cards.clip(card["title"], 160)
            label = "Review"
            blocks = _card_blocks(card)
        out.append({
            "id": f"approval:{sid}", "kind": "approval",
            "source": f"Chat · {r['title'] or 'Dana'}" + (f" · {ago(at, now)}" if at else ""),
            "title": title,
            **({"asked": cards.clip(p["user_text"], 300)} if p.get("user_text") else {}),
            **({"card": card} if card else {}),
            "primary": cards.action("open", label, client=True),
            "secondary": [] if card is None else [
                cards.action("approve", card.get("yes") or "Approve", {"call_id": str(p.get("tool_call_id") or "")}),
                cards.action("deny", card.get("no") or "Deny", {"call_id": str(p.get("tool_call_id") or "")})],
            "schedulable": False,
            "ref": {"type": "thread", "id": sid},
            "blocks": blocks,
        })
    return out


def _card_blocks(card: Dict[str, Any]) -> List[Dict[str, Any]]:
    """An approval card's exact words and details as Now's blocks, whole: a person approves only
    what they could read in full (the card holds at most ``CARD_MAX`` characters a part)."""
    blocks: List[Dict[str, Any]] = []
    if card.get("body"):
        blocks.append({"type": "text", "label": card.get("body_label") or "Content", "text": str(card["body"])})
    if card.get("facts"):
        blocks.append({"type": "facts", "label": "Details", "items": [f"{k}: {v}" for k, v in card["facts"]]})
    return blocks


def held_items(now: datetime.datetime, user: User) -> List[Dict[str, Any]]:
    """``user``'s held calls (a connected app's call waiting for their OK, core/connector/held.py),
    oldest first, as approval cards beside the chat's (docs/now.md, "Held calls"): ``card`` says which
    app asks, ``ref`` ``{type: "held", id}``, and Approve / Deny are answered with
    ``POST /api/connector/held/{id} {action}`` (``answer``), never ``/api/now/act``."""
    out: List[Dict[str, Any]] = []
    for h in held_calls.open_for(user):
        app = connector_apps.get(user, h.app_id)
        name = app.name if app else str(h.card.get("asker") or "")
        at = parse_time(h.created_at)
        out.append({
            "id": f"held:{h.id}", "kind": "approval",
            "source": name + (f" · {ago(at, now)}" if at else ""),
            "title": str(h.card.get("title") or h.tool),
            "card": h.card,
            "secondary": [cards.action("approve", h.card.get("yes") or "Approve"),
                          cards.action("deny", h.card.get("no") or "Deny")],
            "schedulable": False,
            "ref": {"type": "held", "id": h.id},
            "app": {"id": h.app_id, "name": name},
            "answer": f"/api/connector/held/{h.id}",
            "expires_at": connector_record.wire_time(h.expires_at),
            "blocks": _card_blocks(h.card),
        })
    return out


def snooze_options(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    opts = [cards.action("snooze", "1 h", {"minutes": 60})]
    if now.hour < 19:
        opts.append(cards.action("snooze", "Tonight", {"until": now.replace(hour=20, minute=0, second=0, microsecond=0)
                                                 .isoformat(timespec="minutes")}))
    if has_home(user):
        opts.append(cards.action("snooze", "When I get home", {"slot": "home"}))
    opts.append(cards.action("snooze", "Tomorrow morning", {"until": (now + datetime.timedelta(days=1)).replace(
        hour=8, minute=0, second=0, microsecond=0).isoformat(timespec="minutes")}))
    return opts


def _hook_cards(user: User, ctx: NowContext, addons: Optional[Set[str]] = None,
                failed: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """The cards of every ``@addon.now_cards`` of an addon ``user`` has (of ``addons`` only, when
    given), ordered by ``order=``. ``failed`` gets the names of those that could not be read."""
    out: List[Dict[str, Any]] = []
    for hook in sorted(registry.hooks("now_cards", user), key=lambda h: h.option("order", 50)):
        if addons is not None and hook.addon not in addons:
            continue
        try:
            out += [c.to_json() for c in hook.func(user, ctx) or []]
        except Exception as e:
            logger.warning(f"Now cards of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
            if failed is not None:
                failed.append(hook.addon)
    return out


def _hook_day_items(user: User, ctx: NowContext, addons: Optional[Set[str]] = None) -> List[DayItem]:
    """The day-strip items of every ``@addon.day_items`` of an addon ``user`` has (of ``addons``
    only, when given)."""
    out: List[DayItem] = []
    for hook in registry.hooks("day_items", user):
        if addons is not None and hook.addon not in addons:
            continue
        try:
            out += list(hook.func(user, ctx) or [])
        except Exception as e:
            logger.warning(f"Now day items of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
    return out


# At most this many glances of one addon.
GLANCES_MAX = 12


def _glances(user: User, ctx: NowContext) -> List[Dict[str, Any]]:
    """The short lines of every ``@addon.glance`` of an addon ``user`` has, those still ahead, soonest first
    (docs/day.md, "Glances")."""
    out: List[Dict[str, Any]] = []
    for hook in registry.hooks("glance", user):
        try:
            ahead = sorted((g for g in hook.func(user, ctx) or [] if g.at > ctx.now), key=lambda g: g.at)
            title = registry.get_addon(hook.addon).title
            out += [g.to_json(title) for g in ahead[:GLANCES_MAX]]
        except Exception as e:
            logger.warning(f"Glances of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
    return sorted(out, key=lambda g: g["at"])


# The fix kinds a client carries out itself, and the arg naming their target.
_CLIENT_FIXES = {"connect": "addon", "screen": "screen", "url": "url"}


def fix_action(fix: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A check's fix (``Fix.to_json()``) as a card's action: a server fix posts
    ``fix`` with ``args.fix`` = its action; the others are client actions
    (``connect`` {addon}, ``screen`` {screen}, ``url`` {url})."""
    if not fix:
        return None
    if fix.get("kind") == "server":
        return cards.action("fix", fix["label"], {"fix": fix["action"]})
    arg = _CLIENT_FIXES.get(str(fix.get("kind")))
    return cards.action(fix["kind"], fix["label"], {arg: fix[arg]}, client=True) if arg else None


def _check_items(user: User, now: datetime.datetime, hidden: Dict[str, Any]) -> List[Dict[str, Any]]:
    """``user``'s failing checks (only theirs: core/checks.py ``for_user``):
    a Reconnect card for each connection that needs it (dismissible for a day,
    at most 3), then the other failing checks (``kind`` "check": Dana's own
    setup, every one), leaving out those of an addon that already has a
    Reconnect card (Settings → Needs attention lists them). :func:`build`
    keeps the reconnects in the queue and moves the checks to ``setup``."""
    reconnects: List[Dict[str, Any]] = []
    out: List[Dict[str, Any]] = []
    failing = [c for c in checks.for_user(user, now) if not c["ok"]]
    broken = {c["addon"] for c in failing if checks.is_reconnect(c["key"])}
    for c in failing:
        if f"check:{c['key']}" in hidden:
            continue
        fix = fix_action(c.get("fix"))
        if checks.is_reconnect(c["key"]):
            reconnects.append({
                "id": f"check:{c['key']}", "kind": "reconnect", "source": f"Reconnect · {c['label']}",
                "title": c["title"], "why": c["why"],
                "primary": fix,
                "secondary": [cards.action("ignore", "Not today", {"days": 1})],
                "schedulable": False,
                "ref": {"type": "check", "id": c["key"]},
                "blocks": [],
            })
            continue
        if c["addon"] in broken:
            continue
        out.append({
            "id": f"check:{c['key']}", "kind": "check", "source": "Dana check",
            "title": c.get("title") or f"{c['label']}: {c['detail']}",
            "why": c.get("why") or c["detail"],
            "primary": fix or cards.action("open", "Details", client=True),
            "secondary": ([cards.action("open", "Details", client=True)] if fix else [])
                         + [cards.action("ignore", "Ignore for a week", {"days": 7})],
            "schedulable": True,
            "ref": {"type": "check", "id": c["key"]},
            "blocks": c.get("blocks") or [{"type": "text", "label": c["label"], "text": c["detail"]}],
        })
    return reconnects[:3] + out


def _budget_items(user: User, now: datetime.datetime, hidden: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The monthly budget's card, for whoever may manage the server, from 80 %
    of the limit until it is spent (then the ``budget`` check takes over);
    dismissed, it stays away for the rest of the month (``budget:<YYYY-MM>``)."""
    if not user.level.allows("manage_server"):
        return []
    st = budget.state(now.date())
    item_id = f"budget:{st['month']}"
    if st["state"] != budget.WARN or item_id in hidden:
        return []
    share = round(st["spent"] / st["limit"] * 100)
    return [{
        "id": item_id, "kind": "budget", "source": "Usage",
        "title": f"{share}% of this month's model budget used",
        "can_wait": True,
        "why": (f"${st['spent']:,.2f} of ${st['limit']:,.2f}, on course for ${st['forecast']:,.2f}. At 100% "
                "background work (triage, briefs, learning, summaries) pauses until the month ends; chat and "
                "voice keep working."),
        "primary": cards.action("open", "Details", client=True),
        "secondary": [cards.action("dismiss", "Dismiss for this month")],
        "ref": {"type": "usage", "id": st["month"]},
        "blocks": [{"type": "facts", "label": "This month",
                    "items": [f"Spent ${st['spent']:,.2f}", f"Budget ${st['limit']:,.2f}",
                              f"Forecast ${st['forecast']:,.2f}"]}],
    }]


_REVIEW_PHRASE = {"complete": "mark done", "delete": "delete", "keep": "keep", "accept": "add it",
                  "dismiss": "dismiss"}


def _review_label(i: Dict[str, Any]) -> str:
    a = i.get("action")
    if a == "reschedule":
        what = f"move to {fmt_date(i.get('due_date'))}"
    elif a == "move_group":
        what = f"move to {i.get('group')}"
    elif a == "reach_out":
        what = f"remind me to reach out {fmt_date(i.get('due_date'))}"
    else:
        what = _REVIEW_PHRASE.get(a, a or "keep")
    return f"{i.get('title')} → {what}"


def _review_items(user: User, hidden: Dict[str, Any]) -> List[Dict[str, Any]]:
    r = weekly_review.latest(user)
    if not r or r["status"] != "pending" or f"review:{r['id']}" in hidden:
        return []
    items = r["items"]
    proposed = [i for i in items if i.get("action") != "keep"]
    st = r.get("stats") or {}
    title = f"{len(items)} items, {len(proposed)} worth changing" if proposed else f"{len(items)} items to look at"
    blocks: List[Dict[str, Any]] = []
    if st:
        blocks.append({"type": "facts", "label": "This week",
                       "items": [f"{st.get('done', 0)} reminders done · {st.get('created', 0)} added · "
                                 f"{st.get('open', 0)} open"] + list(r.get("summary") or [])[:2]})
    mlines = weekly_review.money_lines(r.get("money"))
    if mlines:
        blocks.append({"type": "facts", "label": "Money", "items": mlines})
    if proposed:
        blocks.append({"type": "checks", "label": "Proposed", "key": "items",
                       "options": [{"label": cards.clip(_review_label(i), 140), "value": i["ref"],
                                    "checked": bool(i.get("enabled"))} for i in proposed]})
    return [{
        "id": f"review:{r['id']}", "kind": "review", "source": "Weekly review",
        "title": title, "why": r.get("headline") or "", "can_wait": True,
        # Opened, never applied from a list: applying changes many things at once and has no undo.
        "primary": cards.action("open", "Review", client=True),
        "secondary": [cards.action("skip", "Skip this week")],
        "schedulable": True,
        "ref": {"type": "review", "id": r["id"]},
        "blocks": blocks,
    }]


# --- Day strip -----------------------------------------------------------------

def day_hours(now: datetime.datetime) -> List[int]:
    """The hour slots left today: every full hour from the next one through
    ``DAY_LAST_HOUR`` (23:00)."""
    first = max(now.hour + 1, DAY_FIRST_HOUR)
    return list(range(first, DAY_LAST_HOUR + 1))


def day_slots(user: User, now: datetime.datetime, events: Optional[List[Dict[str, Any]]],
              ctx: Optional[NowContext] = None,
              today_out: Optional[List[Dict[str, Any]]] = None,
              addons: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    """The day strip of ``user``: hour slots, then "At home" and "On waking".
    ``today_out`` (when given) receives today's items without a time: all-day
    events, then reminders due today with no time (``DayItem(slot="today")``).
    ``addons``: only those add-ons' day items."""
    hours = day_hours(now)
    first = hours[0] if hours else 24
    slots = {str(h): {"key": str(h), "label": f"{h:02d}:00", "items": []} for h in hours}
    home = {"key": "home", "label": "At home", "items": []}
    waking = {"key": "wake", "label": "On waking", "items": []}
    today: List[Dict[str, Any]] = []

    def slot_for(dt: datetime.datetime) -> Optional[Dict[str, Any]]:
        if dt.date() != now.date() or dt < now or not hours:
            return None
        return slots.get(str(max(dt.hour, first))) if dt.hour <= hours[-1] else None

    for e in events or []:
        st = _event_start(e)
        s = slot_for(st) if st else None
        if s is not None:
            s["items"].append({"title": e.get("title") or "(No title)", "kind": "event",
                               "time": st.strftime("%H:%M"), "event_id": e.get("id")})
    by_slot = {"home": home, "wake": waking}
    for item in _hook_day_items(user, ctx or NowContext(now=now, hidden={}, events=events), addons):
        if item.fields.get("by") == "dana":
            continue  # what Dana will do by herself is on the day line only
        if item.slot == "today":
            today.append(item.to_json())
            continue
        target = by_slot.get(item.slot) if item.slot else (slot_for(item.at) if item.at else None)
        if target is not None:
            target["items"].append(item.to_json())
    for s in slots.values():
        s["items"].sort(key=lambda x: x.get("time") or "")
    if today_out is not None:
        today_out += [{"title": e.get("title") or "(No title)", "kind": "event", "all_day": True, "event_id": e.get("id")}
                      for e in events or [] if e.get("all_day")]
        today_out += sorted(today, key=lambda x: str(x.get("title") or "").lower())
    return [slots[str(h)] for h in hours] + ([home] if has_home(user) else []) + ([waking] if has_wake(user) else [])


# --- Lede ------------------------------------------------------------------------

def _fresh_briefing(user: User, now: datetime.datetime) -> Optional[str]:
    b = briefing.get_today(user)
    if not b or not b.get("headline"):
        return None
    made = cards.parse_local(b.get("created_at"))
    if not made or made.date() != now.date() or not _within(now - made, LEDE_BRIEFING_HOURS):
        return None
    return b["headline"].strip().rstrip(".")


def briefing_row(user: User, now: datetime.datetime) -> Optional[Dict[str, Any]]:
    """Now's briefing row (the web opens the full-screen briefing from it): today's evening edition once it is
    made, else the morning's until :data:`BRIEFING_ROW_UNTIL_HOUR` (``headline`` null while it is not made yet:
    the row offers to make it); None after that, or for a user who gets no briefing."""
    if not briefing.available(user):
        return None
    day = now.date().isoformat()
    evening = briefing.get_day(user, day, briefing.EVENING)
    if evening:
        return {"edition": briefing.EVENING, "date": day, "for_date": (evening.get("data") or {}).get("for_date"),
                "headline": evening.get("headline") or None}
    if now.hour >= BRIEFING_ROW_UNTIL_HOUR:
        return None
    morning = briefing.get_day(user, day, briefing.MORNING)
    return {"edition": briefing.MORNING, "date": day, "for_date": day,
            "headline": (morning.get("headline") or None) if morning else None}


def _within(delta: datetime.timedelta, hours: float) -> bool:
    return datetime.timedelta(0) <= delta <= datetime.timedelta(hours=hours)


def _lede(user: User, now: datetime.datetime, events: Optional[List[Dict[str, Any]]],
          weather: Optional[Dict[str, Any]] = None, items: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    n = len(items or [])
    head = _fresh_briefing(user, now) if n else None
    if head:
        return head + "."
    parts = []
    upcoming = [(st, e) for e in events or [] for st in [_event_start(e)] if st and st >= now and st.date() == now.date()]
    if upcoming:
        st, e = min(upcoming, key=lambda x: x[0])
        parts.append(f"{cards.clip(e.get('title'), 60)} at {st.strftime('%H:%M')}")
    rain = (weather or {}).get("rain_chance")
    if isinstance(rain, (int, float)) and rain >= 50:
        parts.append(f"rain likely ({int(rain)}%)")
    if not parts:
        return None
    s = ", ".join(parts)
    return s[0].upper() + s[1:] + "."


# --- The whole screen ------------------------------------------------------------

def fewer(items: List[Dict[str, Any]], kinds: set) -> List[Dict[str, Any]]:
    """``items`` with one card at most of each kind the user sees fewer of (the first, in queue order)."""
    seen: set = set()
    out = []
    for i in items:
        k = i.get("kind")
        if k in kinds and k not in now_hidden.ALWAYS:
            if k in seen:
                continue
            seen.add(k)
        out.append(i)
    return out


async def _home(user: User) -> Optional[Dict[str, Any]]:
    """The ``home`` section (pinned home controls) from the ``now_home`` provider of an addon
    ``user`` has (Home Assistant), None without one; it bounds its own wait."""
    hook = registry.provider("now_home", user)
    if hook is None:
        return None
    try:
        res = hook.func(user)
        if asyncio.iscoroutine(res):
            res = await res
        return res if isinstance(res, dict) else None
    except Exception as e:
        logger.warning(f"Now home controls of {hook.addon} failed for user {user.id}: {e}", exc_info=True)
        return None


async def build(user: User, fresh: bool = False) -> Dict[str, Any]:
    """The Now screen for ``user``: only their items, from the addons they have connected.

    Concurrent calls for the same user share one computation (a client opening
    several screens at once asks several times in the same second); each caller
    gets its own copy. The shared build runs as its own task, so a caller that
    goes away does not cancel it for the others. ``fresh``: a build of the
    caller's own, begun now and shared with nobody (the state sent to the
    devices after a change: never of the moment before it, and never handed to a
    client that asks right after its own action)."""
    if fresh:
        return await _build(user)
    task = _building.get(user.id)
    if task is None or task.done():
        task = asyncio.get_running_loop().create_task(_build(user))
        _building[user.id] = task
        task.add_done_callback(lambda t, uid=user.id: _building.pop(uid, None) if _building.get(uid) is t else None)
    return copy.deepcopy(await asyncio.shield(task))


async def _build(user: User) -> Dict[str, Any]:
    with users.acting_as(user):
        now = clock.now()
        # Independent waits side by side: the calendar (at most NOW_CALENDAR_WAIT_SECONDS when
        # nothing is cached for today), Home Assistant (bounded by its provider), the hidden cards.
        events, near, home, hidden = await asyncio.gather(
            calendar_today(user), calendar_near(user), _home(user), asyncio.to_thread(now_hidden.active, user))
        weather = weather_cached(user)
        ctx = NowContext(now=now, hidden=hidden, events=events, since=day.bounds(now)[0])

        def compose() -> Dict[str, Any]:
            today: List[Dict[str, Any]] = []
            failed: List[str] = []
            items = [i for i in _approval_items(now, user, failed) if i["id"] not in hidden]
            items += shade.note_cards(user, now)
            items += _hook_cards(user, ctx, failed=failed)
            items += _budget_items(user, now, hidden)
            checked = _check_items(user, now, hidden)
            items += [c for c in checked if c["kind"] != "check"]
            items += _review_items(user, hidden)
            fewer_kinds = now_hidden.fewer_kinds(user, hidden)
            items = fewer(items, fewer_kinds)
            setup = fewer([c for c in checked if c["kind"] == "check"], fewer_kinds)
            quiet_hook = registry.provider("now_quiet", user)
            quiet, quiet_total = quiet_hook.func(user, now, hidden) if quiet_hook is not None else ([], 0)
            now_hidden.remember(user, items + setup + list(quiet))
            counts_hook = registry.provider("notification_counts", user)
            counts = counts_hook.func(user) if counts_hook is not None else {"total": 0, "noise": 0, "needs_you": 0}
            held = held_items(now, user)
            glances = _glances(user, ctx)
            return {
                "now": now.isoformat(timespec="seconds"),
                "line": day.line(user, now, items=items, held=held, events=near, ctx=ctx, partial=bool(failed),
                                 glances=glances, weather=weather),
                **({"home": home} if home is not None else {}),
                "lede": _lede(user, now, events, weather, items),
                "briefing": briefing_row(user, now),
                "glances": glances,
                "items": items,
                "held": held,
                "setup": setup,
                "quiet": quiet,
                "quiet_total": quiet_total,
                "notifications": {"total": counts["total"], "noise": counts["noise"], "needs_you": counts["needs_you"],
                                  "people": counts.get("people", 0)},
                "day": {"slots": day_slots(user, now, events, ctx, today), "today": today,
                        "calendar": events is not None},
            }

        return await asyncio.to_thread(compose)


def _overview_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """A Now card in a few fields for a model."""
    return {k: item[k] for k in ("kind", "title", "source", "why") if item.get(k)}


def _overview_day(slots: List[Dict[str, Any]], today: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The rest of today for a model: "09:30 Dentist" lines by part of the day, those with no set time first."""
    day = [{"when": slot["label"], "items": [" ".join(str(x) for x in (i.get("time"), i.get("title")) if x)
                                             for i in slot["items"]]} for slot in slots if slot.get("items")]
    all_day = [str(i.get("title")) for i in today if i.get("title")]
    if all_day:
        day.insert(0, {"when": "Today (no set time)", "items": all_day})
    return day


def _overview_live(activity: live.Current) -> Dict[str, Any]:
    """A running live activity in a few fields for a model."""
    shown = live.to_json(activity)
    return {k: shown[k] for k in ("source", "title", "text", "context", "chip") if shown.get(k)}


async def overview(user: User, screen: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What is going on for ``user`` now, for a model to answer from (the essentials tool
    ``whats_up``; a connected app gets :func:`overview_for`, its add-ons' part): the Now screen (``screen``, else
    built) as what needs them, what waits for their approval, the rest of today by part of the
    day, today's briefing, what is live, the notifications needing them, Dana's setup cards and
    the jobs Dana takes care of. Others' text can be in it (notifications, messages)."""
    if screen is None:
        screen = await build(user)
    items = screen.get("items") or []
    today = briefing.get_today(user)
    out: Dict[str, Any] = {
        "now": screen.get("now"),
        "headline": screen.get("lede") or "",
        "needs_you": [_overview_item(i) for i in items if i.get("kind") != "approval"],
        "waiting_for_approval": [_overview_item(i) for i in items if i.get("kind") == "approval"],
        "today": day.overview(screen["line"]),
        "briefing": {"headline": today.get("headline") or "", "points": today.get("points") or []} if today else None,
        "live": [_overview_live(a) for a in live.active(user)],
        "notifications_needing_you": (screen.get("notifications") or {}).get("needs_you", 0),
        "dana_setup": [i.get("title") for i in screen.get("setup") or [] if i.get("title")],
    }
    # What Dana takes care of over days (the jobs addon, docs/jobs.md), when the user has it.
    _, jobs = await registry.answer("jobs_summary", user)
    if jobs:
        out["jobs"] = [{k: j.get(k) for k in ("title", "chip", "state", "ask", "due")} for j in jobs[:10]]
    return out


async def overview_for(user: User, addons: Iterable[str]) -> Dict[str, Any]:
    """What is going on for ``user`` now from ``addons`` only (a connected app's
    ``get_today_overview``; docs/connector.md): the date and time, the Now cards those add-ons made,
    the rest of today from their day items, their running live activities and the weather when
    one of them provides it. Nothing that cannot be told to be one of theirs: the chat's
    approvals, the briefing and the lede (made from every add-on), the calendar, the setup and
    budget cards, the weekly review, the jobs."""
    wanted = set(addons)
    with users.acting_as(user):
        now = clock.now()
        hidden = await asyncio.to_thread(now_hidden.active, user)
        ctx = NowContext(now=now, hidden=hidden, events=None)

        def compose() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
            today: List[Dict[str, Any]] = []
            cards_ = [c for c in _hook_cards(user, ctx, wanted) if c.get("id") not in hidden]
            return cards_, day_slots(user, now, None, ctx, today, wanted), today

        items, slots, today = await asyncio.to_thread(compose)
        weather_hook = registry.provider("weather", user)
        weather = weather_cached(user) if weather_hook is not None and weather_hook.addon in wanted else None
    out: Dict[str, Any] = {
        "now": now.isoformat(timespec="seconds"),
        "needs_you": [_overview_item(i) for i in items],
        "today": _overview_day(slots, today),
        "live": [_overview_live(a) for a in live.active(user) if a.addon in wanted],
    }
    if weather:
        out["weather"] = weather
    return out


# ---------------------------------------------------------------------------
# Acting
# ---------------------------------------------------------------------------

async def fix_home(user: User, triggers: Dict[str, Any]) -> Dict[str, Any]:
    """A "home" location from a client (the choices offer it) → the name of the user's Home zone."""
    loc = triggers.get("location")
    if isinstance(loc, dict) and str(loc.get("location") or "").lower() in ("home", home_zone()):
        triggers["location"] = {"location": zones.home_name(user), "event": loc.get("event") or "arrive"}
    return triggers


async def slot_trigger(user: User, slot: str, now: datetime.datetime) -> Dict[str, Any]:
    if slot == "home":
        return {"location": {"location": zones.home_name(user), "event": "arrive"}}
    if slot == "wake":
        return {"wake": True}
    return {"time": cards.slot_time(slot, now).strftime("%Y-%m-%d %H:%M")}


def hide_until_for_slot(slot: str, now: datetime.datetime) -> datetime.datetime:
    """Cards dropped on home or wake: no exact time, so hide until a sensible one."""
    if slot == "wake":
        return (now + datetime.timedelta(days=1)).replace(hour=6, minute=0, second=0, microsecond=0)
    if slot == "home":
        return now + datetime.timedelta(hours=4)
    return cards.slot_time(slot, now)


async def act(user: User, item_id: str, action: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Carry out one action on ``user``'s Now card. Raises ActError (message +
    HTTP status) and ``NotConnected`` (403) when the card's addon is not theirs."""
    args = args if isinstance(args, dict) else {}
    action = (action or "").strip().lower()
    kind, _, ref = (item_id or "").partition(":")
    if not ref:
        raise cards.ActError("id must look like '<kind>:<id>'")
    try:
        with users.acting_as(user):
            handler = {"check": _act_check, "review": _act_review, "approval": _act_approval,
                       "budget": _act_budget, shade.CARD: _act_note}.get(kind)
            if handler:
                return await handler(user, ref, action, args, clock.now())
            hook = registry.hook_for("now_action", kind, user)  # NotConnected → 403 not_connected
            if hook is None:
                raise cards.ActError(f"unknown kind '{kind}'")
            return await hook.func(user, ref, action, args, clock.now())
    finally:
        shade.touch(user)  # what it settled goes from the devices too


async def _act_note(user, ref, action, args, now):
    """"Got it" on something Dana told them that asks for nothing else (core/shade.py)."""
    if action != "done":
        raise cards.ActError(f"'{action}' isn't an action here")
    ref, _, told = ref.partition("@")
    told = told or str(args.get("rev") or "")
    if not shade.done(user, ref, rev=int(told) if told.isdigit() else 0):
        raise cards.ActError("This is already done, or there is something newer.", 409)
    return cards.result("Got it", undo.record("Got it", lambda: shade.done(user, ref, back=True), source="now.note"))


async def _act_approval(user, ref, action, args, now):
    """Approve / Deny on the approval card (a room screen's Now widget, the phone's card): resumes the waiting
    call ``args.call_id`` names; the outcome reaches the user like any answer (core/followup.py). The card is
    where a connected app's request is approved, but not when the watch or the car sends it (``args.device``:
    they show only the start of a card): then its approve is refused (403); and only when the card says it showed
    the whole text (``args.read``), else 409 ``read_first`` and it still waits."""
    if action not in ("approve", "deny"):
        raise cards.ActError("Pick in the conversation; open the thread.")
    device = str(args.get("device") or "")
    try:
        run = followup.answer(user, ref, action, str(args.get("call_id") or ""), device=device,
                              on_card=device not in followup.NOT_THE_CARD, read=args.get("read") is True)
    except followup.Gone as e:
        raise cards.ActError(str(e), 409)
    except followup.CardOnly as e:
        raise cards.ActError(str(e), 403)
    except followup.ReadFirst as e:
        raise cards.ActError(str(e), 409, code="read_first")
    except ValueError as e:
        raise cards.ActError(str(e))
    except SessionBusyError:
        raise cards.ActError("Dana is still working on the previous request.", 409)
    return cards.result("Approved · Dana is on it" if action == "approve" else "Denied", run_id=run.run_id)


def restore_hidden(user: User, item_id: str) -> Dict[str, Any]:
    """Bring ``user``'s hidden card back to Now (with Undo). Raises ActError 404 when it is not hidden."""
    before = now_hidden.row(user, item_id)
    if before is None or item_id.startswith(now_hidden.FEWER_PREFIX):
        raise cards.ActError("That card is not hidden.", 404)
    now_hidden.unhide(user, item_id)
    title = before.get("title") or "the card"
    undo_id = undo.record(f"Brought back {title}", lambda: now_hidden.restore(user, item_id, before),
                          source="now.restore")
    return cards.result("Back on Now", undo_id)


def set_fewer(user: User, kind: str, on: bool) -> Dict[str, Any]:
    """Show one ``kind`` card at a time on ``user``'s Now (``on``), or all of them again (with Undo)."""
    kind = (kind or "").strip().lower()
    if not kind or len(kind) > 40 or not kind.replace("_", "").isalnum():
        raise cards.ActError("kind is required")
    if kind in now_hidden.ALWAYS:
        raise cards.ActError("Dana always shows what waits for your answer.")
    rid = now_hidden.fewer_row(kind)
    label = now_hidden.kind_label(kind).lower()
    if on:
        undo_id = cards.hide_with_undo(user, rid, cards.FAR, f"Fewer {label}", reason=now_hidden.FEWER)
        return cards.result(f"Fewer {label} from now on", undo_id)
    before = now_hidden.row(user, rid)
    now_hidden.unhide(user, rid)
    undo_id = undo.record(f"All {label} again", lambda: now_hidden.restore(user, rid, before), source="now.fewer")
    return cards.result(f"All {label} again", undo_id)


async def _act_check(user, key, action, args, now):
    if key not in checks.keys_for(user):
        raise cards.ActError(f"unknown check '{key}'", 404)
    if action == "fix":
        try:
            res = await checks.run_fix(user, key, str(args.get("fix") or ""))
        except LookupError as e:
            raise cards.ActError(str(e), 404)
        except ValueError as e:
            raise cards.ActError(str(e), 409)
        return cards.result(res["message"])
    if action in ("ignore", "dismiss"):
        days = args.get("days", 7)
        try:
            days = float(days)
        except (TypeError, ValueError):
            raise cards.ActError("days must be a number")
        res = checks.ignore(user, key, days)
        return cards.result(res["message"], res["undo_id"], until=res["until"])
    if action in ("snooze", "schedule"):
        slot = str(args.get("slot") or "")
        until = hide_until_for_slot(slot, now) if slot else cards.until_from(args, now)
        if not until:
            raise cards.ActError("snooze needs minutes, until or slot")
        if checks.is_reconnect(key):
            until = min(until, now + datetime.timedelta(days=checks.RECONNECT_IGNORE_DAYS))
        msg = f"Hidden until {when_phrase(until, now)}"
        return cards.result(msg, cards.hide_with_undo(user, f"check:{key}", until, msg))
    raise cards.ActError(f"'{action}' isn't an action for a check")


async def _act_budget(user, month, action, args, now):
    if not user.level.allows("manage_server"):
        raise cards.ActError("unknown kind 'budget'")
    if action != "dismiss":
        raise cards.ActError(f"'{action}' isn't an action for the budget card")
    first = now.date().replace(day=1)
    if month != first.strftime("%Y-%m"):
        raise cards.ActError("That month is over", 409)
    nxt = (first + datetime.timedelta(days=32)).replace(day=1)
    until = datetime.datetime.combine(nxt, datetime.time(0, 0), clock.get_timezone())
    msg = "Budget card dismissed for this month"
    return cards.result(msg, cards.hide_with_undo(user, f"budget:{month}", until, msg, reason="dismiss"))


async def _act_review(user, rid, action, args, now):
    weekly_review.require(user)
    r = weekly_review.get_review(user, rid)
    if not r:
        raise cards.ActError("Review not found", 404)
    if action == "apply":
        if r["status"] != "pending":
            raise cards.ActError(f"This review is already {r['status']}.", 409)
        decisions = None
        chosen = args.get("items")
        if isinstance(chosen, list):
            picked = {str(x) for x in chosen}
            decisions = [{"ref": i["ref"], "enabled": i["ref"] in picked} for i in r["items"]]
        try:
            res = await weekly_review.apply(user, rid, decisions)
        except (LookupError, ValueError) as e:
            raise cards.ActError(str(e))
        n = res["applied"]
        msg = f"Review applied · {n} change{'s' if n != 1 else ''}" + (f", {res['failed']} failed" if res["failed"] else "")
        return cards.result(msg, None, applied=n, failed=res["failed"])
    if action in ("skip", "dismiss"):
        if not weekly_review.dismiss(user, rid):
            raise cards.ActError(f"This review is already {r['status']}.", 409)

        def _undo():
            if not weekly_review.restore_pending(user, rid):
                raise RuntimeError("The review changed since, so it was left as it is.")
        return cards.result("Skipped this week", undo.record("Skipped the weekly review", _undo, source="now.skip"))
    if action in ("snooze", "schedule"):
        slot = str(args.get("slot") or "")
        until = hide_until_for_slot(slot, now) if slot else cards.until_from(args, now)
        if not until:
            raise cards.ActError("snooze needs minutes, until or slot")
        msg = f"Hidden until {when_phrase(until, now)}"
        return cards.result(msg, cards.hide_with_undo(user, f"review:{rid}", until, msg))
    raise cards.ActError(f"'{action}' isn't an action for the weekly review")
