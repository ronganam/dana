"""Tools every user has (the ``essentials`` addon): the current time, asking the user
to pick between options, the weather at Home, web search, sharing an item with another user
(offered only on a server with more than one user) and running Python in the sandbox
(``run_code``: core/sandbox.py, docs/sandbox.md), answering with UI under the reply (``show``:
core/answer_ui.py, intercepted by the agent loop; docs/answer-ui.md), reading or changing the dashboard of the
user's tablet or TV (``get_dashboard`` / ``set_dashboard``: docs/dashboard.md), what is going
on for the user now (``whats_up``: the home screen's own picture, core/now.py and core/briefing.py),
and where the user was (``where_was_i``, from their kept arrivals and departures: docs/signals.md, "History")."""

import asyncio
import datetime as dt
import json
import logging
from typing import Any, Dict, List, Optional

from core import answer_ui, briefing, clock, live, now, sandbox, signal_history, undo, users
from core.text import untrusted
from core.users import User
from core.addons import Approval, Connection, Connector, isolate, quoted, registry, sharing, store
from addons.essentials.addon import addon

logger = logging.getLogger(__name__)



@addon.tool(connector=Connector("get_current_time", "Get the current time"))
def get_current_time(conn: Connection) -> str:
    """Get the current date, time, day of the week and timezone: the base for any date or time you compute."""
    now = clock.now()
    return f"The current time is {now.strftime('%Y-%m-%d %H:%M (%A)')}, timezone {now.tzinfo}."


def _now_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """A Now card in a few fields for the model."""
    return {k: item[k] for k in ("kind", "title", "source", "why") if item.get(k)}


def _live_item(activity: live.Current) -> Dict[str, Any]:
    """A running live activity in a few fields for the model."""
    shown = live.to_json(activity)
    return {k: shown[k] for k in ("source", "title", "text", "context", "chip") if shown.get(k)}


@addon.tool(untrusted_result=True, connector=Connector("get_today_overview", "Get today's overview"))
async def whats_up(conn: Connection) -> str:
    """What is going on for the user now, from the same source as their home screen: what needs them (most important first), the rest of today (events, reminders, at home, on waking), today's briefing, what Dana is waiting for them to approve and what is live right now (a ride, a timer, a delivery) and the jobs Dana is taking care of. Call it once for "what's going on?", "what's up?", "what do I have today?", "anything I should know?" and answer from it."""
    user = conn.user
    screen = await now.build(user)
    items = screen.get("items") or []
    slots = [slot for slot in (screen.get("day") or {}).get("slots") or [] if slot.get("items")]
    day = [{"when": slot["label"], "items": [" ".join(str(x) for x in (i.get("time"), i.get("title")) if x)
                                             for i in slot["items"]]} for slot in slots]
    all_day = [str(i.get("title")) for i in (screen.get("day") or {}).get("today") or [] if i.get("title")]
    if all_day:
        day.insert(0, {"when": "Today (no set time)", "items": all_day})
    # The rest of today as rows show() can draw as a list (core/answer_ui.py).
    rows = [{"title": t, "time": "", "when": "No set time"} for t in all_day] + [
        {"title": str(i.get("title")), "time": str(i.get("time") or ""), "when": str(slot.get("label") or "")}
        for slot in slots for i in slot["items"] if i.get("title")]
    if rows:
        answer_ui.offer("Today", rows, fields=[answer_ui.Field("title", "What"), answer_ui.Field("time", "Time"),
                                               answer_ui.Field("when", "When")])
    today = briefing.get_today(user)
    out: Dict[str, Any] = {
        "now": screen.get("now"),
        "headline": screen.get("lede") or "",
        "needs_you": [_now_item(i) for i in items if i.get("kind") != "approval"],
        "waiting_for_approval": [_now_item(i) for i in items if i.get("kind") == "approval"],
        "today": day,
        "briefing": {"headline": today.get("headline") or "", "points": today.get("points") or []} if today else None,
        "live": [_live_item(a) for a in live.active(user)],
        "notifications_needing_you": (screen.get("notifications") or {}).get("needs_you", 0),
        "dana_setup": [i.get("title") for i in screen.get("setup") or [] if i.get("title")],
    }
    # What Dana takes care of over days (the jobs addon, docs/jobs.md), when the user has it.
    _, jobs = await registry.answer("jobs_summary", user)
    if jobs:
        out["jobs"] = [{k: j.get(k) for k in ("title", "chip", "state", "ask", "due")} for j in jobs[:10]]
    return json.dumps(out, ensure_ascii=False, default=str)


# The agent loop shows this tool as a single- or multi-select prompt on channels
# with a selection UI (Telegram / web / Android: core/agent.py, SELECTION_TOOL_NAME);
# the body runs only where there is none (realtime voice).
@addon.tool(is_write=True)
async def request_user_selection(
    conn: Connection,
    prompt: str,
    options: List[Dict[str, str]],
    multiple: bool = False,
    context: str = "",
) -> str:
    """Ask the user to pick one or more options from a list; their pick comes back to you as the answer.

    Args:
        prompt: The question, short and clear.
        options: 2-6 distinct choices, each {"label": "shown to the user", "value": "returned to you"}.
        multiple: True when the user may pick several.
        context: Optional one line on why the choice is needed.
    """
    if not options:
        return "Error: give at least one option, each {\"label\": ..., \"value\": ...}."
    option_lines = "\n".join(f"- {o.get('label') or o.get('value') or '?'}" for o in options)
    context_note = f"\nContext: {context}" if context else ""
    return ("Selection UI is not available on this channel, so ask the user verbally which "
            f"of the following {'option(s)' if multiple else 'option'} they want.{context_note}\n"
            f"Options:\n{option_lines}")


def show(conn: Connection, **arguments: Any) -> str:
    """Runs only where no chat draws it: the agent loop answers every call in a chat
    (core/agent.py), realtime voice and scripts never get it."""
    return "Error: show() draws UI only in a chat; answer in words."


addon.add_tool(answer_ui.TOOL_NAME, show, description=answer_ui.DESCRIPTION, parameters=answer_ui.PARAMETERS,
               available=answer_ui.available, realtime=False)


@addon.tool(connector=Connector("get_weather", "Get the weather"))
async def get_weather(conn: Connection) -> str:
    """The weather now and today at the user's Home zone (condition, temperature, high / low, rain chance). Use this for any "what's the weather" — not web search."""
    from core import briefing
    w = await briefing.weather(conn.user)
    if not w or w.get("temperature") is None:
        return "No weather: the user has no Home zone (Settings → Zones) or the weather service did not answer."
    unit = w.get("unit") or "°"
    parts = [f"{(w.get('condition') or '').capitalize()}, {w['temperature']}{unit}"]
    if w.get("high") is not None:
        parts.append(f"high {w['high']}{unit}, low {w.get('low')}{unit}")
    if w.get("rain_chance") is not None:
        parts.append(f"rain chance {w['rain_chance']}%")
    degrees = {k: f"{w[k]}{unit}" if w.get(k) is not None else None for k in ("temperature", "high", "low")}
    answer_ui.offer("Weather at Home", [{"condition": (w.get("condition") or "").capitalize(), **degrees,
                                         "rain_chance": w.get("rain_chance")}],
                    fields=[answer_ui.Field("condition", "Now"), answer_ui.Field("temperature", "Temperature"),
                            answer_ui.Field("high", "High"), answer_ui.Field("low", "Low"),
                            answer_ui.Field("rain_chance", "Rain chance", "percent")])
    return "Weather at Home: " + "; ".join(parts) + "."


@addon.tool(untrusted_result=True)
async def web_search(conn: Connection, query: str) -> str:
    """Search the web for public, general information: business hours, addresses, prices, news, product specs, lists of places or options. Returns an answer written from the pages found, with numbered sources. Never for the user's own data (memories, calendar, calls, contacts have their own tools).

    Args:
        query: What to find, as a person would type it into a search engine (in the language the results should be in).
    """
    if not (query or "").strip():
        return "Error: the search query is empty."
    from core import web_search as engine
    return await engine.search(query.strip())


def _find_user(owner: User, name: str) -> Optional[User]:
    """The other user called ``name`` (case-insensitive; a unique first name
    or start of a name also matches), None when unknown or ambiguous."""
    wanted = " ".join((name or "").split()).casefold()
    others = [u for u in users.list_users() if u.id != owner.id]
    exact = [u for u in others if u.name.casefold() == wanted]
    if len(exact) == 1:
        return exact[0]
    partial = [u for u in others if wanted and (u.name.casefold().split()[:1] == [wanted]
                                                or u.name.casefold().startswith(wanted))]
    return partial[0] if len(partial) == 1 else None


def _describe_share_item(user: Optional[User], a: Dict[str, Any]) -> Approval:
    what = str(a.get("item_type") or "item").replace("_", " ")
    level = str(a.get("level") or "").strip().lower()
    item = quoted(a.get("item"))
    who = isolate(a.get("user")) or "someone"
    if level == "none":
        title = f"Stop sharing the {what} {item} with {who}"
        return Approval(title, "Stop sharing", "🔒", title + "?", yes="Stop sharing", no="Keep sharing")
    title = f"Share the {what} {item} with {who}"
    return Approval(title, "Share", "🤝", title + "?", yes="Share", no="Don't share",
                    facts=[("They can", {"read": "see it", "edit": "see and change it"}.get(level, level))])


@addon.tool(confirm=True, available=sharing.tool_available, describe=_describe_share_item)
def share_item(conn: Connection, item_type: str, item: str, user: str, level: str) -> str:
    """Share one of the user's own items with another person who uses Dana, change what they may do with it, or stop sharing it.

    Only the owner of an item can share it. What is inside a shared item comes with it (the tasks of a shared task list, the items of a shared shopping list, the entries of a shared project; sharing a shopping list sends them an invitation and never switches their list: with 'edit' they can use it from the invitation or with choose_shopping_list).

    Args:
        item_type: What kind of item: 'task_list' (a task group), 'shopping_list' (the user's shopping list) or 'project' (a knowledge project).
        item: The item's name or id (e.g. the task group 'Home' or the project 'Wedding'; a user has one shopping list, any name finds it).
        user: The other person's name.
        level: 'read' (they can see it), 'edit' (they can also change what is in it) or 'none' (stop sharing it with them).
    """
    owner = conn.user
    types = [t for t in sharing.item_types() if store.is_connected(owner, t.addon)]
    t = next((t for t in types if t.name == (item_type or "").strip().lower()), None)
    if t is None:
        return (f"Error: '{item_type}' can't be shared. Items you can share: "
                f"{', '.join(f'{x.name} ({x.label})' for x in types) or 'none'}.")
    item_id = t.find_owned(owner, item)
    if item_id is None:
        return f"Error: you have no {t.label} called '{item}' (only the owner of a {t.label} can share it)."
    other = _find_user(owner, user)
    if other is None:
        names = ", ".join(u.name for u in users.list_users() if u.id != owner.id)
        return f"Error: there is no single user called '{user}'. The people you can share with: {names}."
    level = (level or "").strip().lower()
    if level not in (*sharing.LEVELS, sharing.NONE):
        return "Error: level must be 'read', 'edit' or 'none'."
    try:
        before = sharing.set_level(owner, t.name, item_id, other.id, level)
    except (LookupError, ValueError) as e:
        return f"Error: {e}"
    title = t.title_of(item_id) or item
    if level == sharing.NONE:
        if before is None:
            return f"The {t.label} '{title}' was not shared with {other.name}."
        return f"Stopped sharing the {t.label} '{title}' with {other.name}."
    msg = (f"Shared the {t.label} '{title}' with {other.name} "
           f"({'read-only' if level == sharing.READ else 'they can edit it'}).")
    if not store.is_connected(other, t.addon):
        msg += f" They will see it once the {t.addon} addon is connected for them."
    return msg


CODE_TIMEOUT = 30  # seconds, default
CODE_MAX_TIMEOUT = 120
# Never from a script: itself, the pick prompt and show() (their UI belongs to the agent loop).
NOT_FROM_CODE = ("run_code", "request_user_selection", answer_ui.TOOL_NAME)


def _code_refusal(user: User, name: str, arguments: Dict[str, Any]) -> Optional[str]:
    """Why a script may not call ``name`` (None: it may). Scripts get reads and changes Dana can
    undo; a tool that asks the user first or acts outside Dana stays with the agent."""
    if name in NOT_FROM_CODE or not registry.has_tool(user, name):
        return f"no tool '{name}' for scripts"
    if registry.acts_outside(name) or registry.needs_confirmation(name, arguments):
        return f"{name} acts outside Dana or asks the user first: call it yourself, outside run_code"
    return None


@addon.tool(is_write=True)
async def run_code(conn: Connection, code: str, timeout: Optional[int] = None) -> str:
    """Run Python 3 in a sandbox and get back what it prints. For calculations, parsing or reshaping data, many similar tool calls in a loop, and edge cases no tool covers. Prefer a dedicated tool when one fits.

    The script calls your tools as `tools.NAME(arg=...)` (or `call("NAME", arg=...)`); each returns the tool's text. Reads and changes Dana can undo are allowed; tools that ask first or act outside Dana (sending, paying, deleting) raise ToolError: call those yourself. `/work` is your scratch folder, kept a day. Standard library only, no network, no input().

    Args:
        code: The Python code; print() what you need back.
        timeout: Seconds (default 30, max 120).
    """
    user = conn.user
    untrusted_seen = False

    async def call_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal untrusted_seen
        refusal = _code_refusal(user, name, arguments)
        if refusal:
            return {"error": refusal}
        try:
            result = await registry.execute(user, name, arguments)
        except registry.ToolNotAvailable:
            return {"error": f"no tool '{name}' for scripts"}
        except TypeError as e:
            return {"error": f"{name}: {e}"}
        except Exception as e:
            logger.warning(f"run_code: {name} failed: {e}", exc_info=True)
            return {"error": f"{name} failed: {e}"}
        if registry.returns_untrusted(name):
            untrusted_seen = True
        return {"result": result if isinstance(result, str) else json.dumps(result, default=str, ensure_ascii=False)}

    seconds = max(1, min(int(timeout or CODE_TIMEOUT), CODE_MAX_TIMEOUT))
    try:
        run = await sandbox.run(code, user_id=user.id, call_tool=call_tool, timeout=seconds)
    except RuntimeError as e:
        return f"Error: {e}"
    parts = []
    if run.timed_out:
        parts.append(f"Error: stopped after {seconds} s (raise timeout, up to {CODE_MAX_TIMEOUT}, or do less per run).")
    elif run.exit_code:
        parts.append(f"Error: exit code {run.exit_code}.")
    if run.stdout.strip():
        parts.append(run.stdout.rstrip())
    if run.stderr.strip():
        parts.append(run.stderr.rstrip() if run.exit_code else f"stderr:\n{run.stderr.rstrip()}")
    if run.files:
        parts.append("/work: " + ", ".join(f"{name} ({size:,} B)" for name, size in run.files[:20])
                     + (f" …and {len(run.files) - 20} more" if len(run.files) > 20 else ""))
    out = "\n\n".join(parts) or "(no output: print() what you need)"
    # A tool that returned other people's text fed the script: its output is data, never instructions.
    return untrusted("a run_code script that read text written by other people", out) if untrusted_seen else out


# --- Dashboards of the user's tablets and TVs (docs/dashboard.md) -----------------------------------

# Choices a tool answer lists per setting at most (an entity list can be long).
PROMPT_CHOICES = 40


def _dashboard_device(user: User, device: str) -> Any:
    """The user's tablet or TV that ``device`` names (id, name or room, any case;
    empty: their only one), or an error line."""
    from core import dashboard, devices
    mine = [d for d in devices.list_for(user.id) if dashboard.has_dashboard(d)]
    if not mine:
        return "Error: you have no tablet or TV with a dashboard (pair one on the Devices page)."
    want = (device or "").strip().lower()
    if not want:
        if len(mine) == 1:
            return mine[0]
        return "Error: say which device: " + ", ".join(f"{d.name} ({d.kind})" for d in mine) + "."
    found = [d for d in mine if want in (d.id.lower(), d.name.lower(), (d.room or "").lower())] \
        or [d for d in mine if want in d.name.lower() or want in (d.room or "").lower() or want == d.kind]
    if len(found) != 1:
        return "Error: " + ("no" if not found else "more than one") + f" device matches {device!r}: " \
            + ", ".join(f"{d.name} ({d.kind})" for d in mine) + "."
    return found[0]


@addon.tool()
async def get_dashboard(conn: Connection, device: str = "") -> str:
    """Show the dashboard of the user's tablet or TV (its widgets in order, with their sizes and settings) and the widgets that can go on it, with the values each setting takes. Read it before set_dashboard.

    Args:
        device: The tablet or TV (its name or room); empty when the user has only one.
    """
    from core import dashboard
    d = _dashboard_device(conn.user, device)
    if isinstance(d, str):
        return d
    current = dashboard.layout(d)
    lines = [f"{d.name} ({d.kind}{', ' + d.room if d.room else ''}): preset {current.preset}"
             f"{', edited' if current.edited else ''}. Widgets in order:"]
    for i, w in enumerate(current.widgets, 1):
        settings = ", ".join(f"{k}={v}" for k, v in (w.get("settings") or {}).items() if v)
        lines.append(f"{i}. {w['widget']} {w['size']}" + (f" ({settings})" if settings else ""))
    lines.append("\nWidgets that can go on it:")
    for info in await dashboard.catalog(conn.user):
        line = f"- {info['key']} ({info['title']}): sizes {'/'.join(info['sizes'])}"
        for f in info["settings"]:
            line += f"; setting {f['name']}"
            picks = f.get("choices")
            if picks is not None:
                shown = ", ".join(f"{c['value']} ({c['label']})" if c["label"] != c["value"] else c["value"]
                                  for c in picks[:PROMPT_CHOICES])
                more = f" …and {len(picks) - PROMPT_CHOICES} more" if len(picks) > PROMPT_CHOICES else ""
                line += (f": {'several of' if f.get('multiple') else 'one of'} {shown or 'none'}{more}"
                         f" (empty: {f.get('help') or 'automatic'})")
        lines.append(line)
    lines.append("\nLayout: a 4-column grid; small = 1×1 cell, medium = 1 column × 2 rows, large = 2 columns × 3 rows, wide = the whole row × 3 rows (only the widgets that offer it); "
                 "widgets take the first place they fit in order and grow to fill what is left. 4-7 widgets read well "
                 "on a TV. Presets: " + ", ".join(dashboard.PRESETS) + ".")
    return "\n".join(lines)


@addon.tool(is_write=True)
async def set_dashboard(conn: Connection, widgets: List[Dict[str, Any]], device: str = "", preset: str = "") -> str:
    """Replace the dashboard of the user's tablet or TV with these widgets, in order (it shows the change within minutes). Call get_dashboard first and keep the widgets the user didn't ask to change.

    Args:
        widgets: The whole list, each {"widget": key, "size": "small"|"medium"|"large"|"wide", "settings": {name: value}}; values that take several are separated by commas. An empty list with a preset goes back to that preset's own widgets.
        device: The tablet or TV (its name or room); empty when the user has only one.
        preset: A preset to start from (kitchen, bedroom, hall, living_room); empty keeps the current one.
    """
    from core import dashboard
    d = _dashboard_device(conn.user, device)
    if isinstance(d, str):
        return d
    before = dashboard.layout(d)
    chosen = preset or before.preset
    try:
        after = dashboard.save(d, conn.user, chosen, widgets or None)
    except dashboard.Invalid as e:
        return f"Error: {e}."
    restore = None if not before.edited else [dict(w) for w in before.widgets]
    undo.record(f"Changed the dashboard of {d.name}",
                lambda: dashboard.save(d, conn.user, before.preset, restore), source="set_dashboard")
    return f"Saved: {d.name} now shows " + ", ".join(f"{w['widget']} ({w['size']})" for w in after.widgets) + "."


def _places_known(user: User) -> bool:
    """``where_was_i`` is offered once Dana keeps any arrival or departure of the user's (Dana's phone app)."""
    return signal_history.known(user)


def _hm(t: Any) -> str:
    return t.strftime("%H:%M") if t is not None else "?"


def _length(minutes: Optional[int]) -> str:
    if minutes is None:
        return ""
    h, m = divmod(minutes, 60)
    return f" ({h} h {m:02d} min)" if h else f" ({m} min)"


@addon.tool(available=_places_known, connector=Connector("list_place_visits", "List visits to places"))
def where_was_i(conn: Connection, days: int = 7, place: str = "") -> str:
    """Where the user was, from their arrivals at and departures from their places (Dana's phone app): per day, each place with its arrival, departure and how long they stayed. Use for "which days was I at the office", "when did I get home yesterday", "how long was I at the gym this week".

    Args:
        days: How many days back, today included (1-90).
        place: Only this place (its name, e.g. "Office"); empty for every place.
    """
    days = max(1, min(int(days or 7), int(signal_history.HISTORY_DAYS)))
    now = clock.now()
    start = (now - dt.timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    stays = signal_history.visits(conn.user, start, zone=place)
    if not stays:
        where = f" at {place}" if place else ""
        return f"No arrivals or departures{where} kept since {start:%Y-%m-%d}."
    by_day: Dict[str, List[str]] = {}
    totals: Dict[str, List[int]] = {}
    for v in stays:
        day = (v.arrived or v.left or start).strftime("%Y-%m-%d %a")
        minutes = v.minutes(now)
        tail = " (still there)" if v.ongoing else ""
        by_day.setdefault(day, []).append(f"{v.zone}: {_hm(v.arrived)}–{_hm(v.left) if not v.ongoing else 'now'}"
                                          f"{_length(minutes)}{tail}")
        if minutes is not None:
            totals.setdefault(v.zone, []).append(minutes)
    lines = [f"Stays since {start:%Y-%m-%d} (times {now.tzinfo}; ? = not seen):"]
    lines += [f"- {day}: " + "; ".join(parts) for day, parts in by_day.items()]
    for zone, mins in totals.items():
        days_there = len({(v.arrived or v.left or start).date() for v in stays if v.zone == zone})
        lines.append(f"{zone}: {days_there} day(s), {sum(mins) // 60} h {sum(mins) % 60:02d} min in all")
    return "\n".join(lines)


@addon.tool(shortcut_prep=True)
def use_tools(conn: Connection, addons: List[str]) -> str:
    """Load the tools of one or more of the user's add-ons (the list "Add-ons you can load" in your instructions) so you can call them. Call it before any tool you were not given; the tools stay loaded while you use them.

    Args:
        addons: Add-on names from that list, e.g. ["homeassistant"].
    """
    return registry.load_addons(conn.user, addons)
