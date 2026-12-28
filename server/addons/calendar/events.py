"""Reading one user's calendars: the plain event list the composers use (Now,
the briefing, meeting cards) and the payloads of
``GET /api/calendar/calendars`` / ``GET /api/calendar/events`` (handlers in
addons/calendar/api.py). Blocking (Google's client): call from a thread.
"""

import collections
import datetime
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from core import clock
from core.addons import Connection
from core.users import User
from addons.calendar import client

logger = logging.getLogger(__name__)

# A link that joins a meeting from anywhere.
MEETING_LINK = re.compile(r"(?:zoom\.us|teams\.microsoft\.com|teams\.live\.com|meet\.google\.com|webex\.com|whereby\.com|"
                          r"meet\.jit\.si|gotomeeting\.com|goto\.com)/", re.I)


# (user, event id) → the event's title, start and end as last read, newest last: a card names an event of any day by them.
_read: "collections.OrderedDict[Tuple[str, str], Dict[str, str]]" = collections.OrderedDict()
READ_MAX = 3000


def remember(user: User, ev: Dict[str, Any]) -> None:
    """Google's event ``ev`` of ``user``'s was read."""
    key = (user.id, str(ev.get("id") or ""))
    _read.pop(key, None)
    _read[key] = {"title": ev.get("summary") or "", **{k: (ev.get(k) or {}).get("dateTime") or (ev.get(k) or {}).get("date") or "" for k in ("start", "end")}}
    while len(_read) > READ_MAX:
        _read.popitem(last=False)


def last_read(user: Optional[User], event_id: Any) -> Dict[str, str]:
    """``title``, ``start`` and ``end`` of the event when it was last read; {} when it was not since the start."""
    return _read.get((user.id, str(event_id or "")), {}) if user is not None else {}


def _online(ev: Dict[str, Any]) -> bool:
    entries = (ev.get("conferenceData") or {}).get("entryPoints") or []
    return bool(ev.get("hangoutLink") or any(p.get("entryPointType") == "video" for p in entries)
                or MEETING_LINK.search(f"{ev.get('location') or ''} {ev.get('description') or ''}"))


def list_events(conn: Connection, time_min: datetime.datetime, time_max: datetime.datetime,
                limit: int = 50, details: bool = False) -> List[Dict[str, Any]]:
    """Events from the connection's selected calendars as plain dicts (blocking — call via asyncio.to_thread).

    Each: id, title, start / end (ISO; a date for all-day), all_day, location, attendees (names or emails), calendar_id,
    free (it does not block the time), online (it has a link to join it from anywhere);
    with ``details`` also its description (Google's text, may hold HTML; "" when none) and when it was ``created`` and last ``updated``.
    Cancelled events and ones the user declined are left out.

    Raises:
        ValueError: no OAuth client / refresh token (:func:`client.credentials`).
        Exception: Google's, when none of the calendars could be read: that is not a day without events.
    """
    service = client.service(conn)
    out: List[Dict[str, Any]] = []
    chosen, failed = client.selected_calendar_ids(conn), []
    for cid in chosen:
        try:
            items = service.events().list(calendarId=cid, timeMin=time_min.isoformat(), timeMax=time_max.isoformat(),
                                          singleEvents=True, orderBy="startTime", maxResults=limit).execute().get("items", [])
        except Exception as e:
            logger.warning(f"Calendar '{cid}' couldn't be read: {e}")
            failed.append(e)
            continue
        for ev in items:
            if ev.get("status") == "cancelled":
                continue
            remember(conn.user, ev)
            me = next((a for a in ev.get("attendees", []) if a.get("self")), None)
            if me and me.get("responseStatus") == "declined":
                continue
            start, end = ev.get("start", {}), ev.get("end", {})
            item = {
                "id": ev.get("id"), "title": ev.get("summary") or "(No title)",
                "start": start.get("dateTime") or start.get("date"), "end": end.get("dateTime") or end.get("date"),
                "all_day": "dateTime" not in start, "location": ev.get("location") or "",
                "attendees": [a.get("displayName") or a.get("email", "") for a in ev.get("attendees", []) if not a.get("self")],
                "calendar_id": cid, "free": ev.get("transparency") == "transparent", "online": _online(ev),
            }
            if details:
                item.update(description=ev.get("description") or "", created=ev.get("created") or "", updated=ev.get("updated") or "")
            out.append(item)
    if failed and len(failed) == len(chosen):
        raise failed[0]
    out.sort(key=lambda e: e["start"] or "")
    return out


def calendars_payload(conn: Connection) -> List[Dict[str, Any]]:
    """``GET /api/calendar/calendars``: every calendar of the account, with
    whether it is selected (with nothing chosen: the primary one)."""
    selected = set(client.selection(conn))
    out = []
    for cal in client.calendar_list(conn):
        cal_id = cal.get("id")
        out.append({
            "id": cal_id,
            "summary": cal.get("summary", "Unnamed Calendar"),
            "description": cal.get("description"),
            "primary": cal.get("primary", False),
            "selected": cal_id in selected or (not selected and cal.get("primary", False)),
        })
    return out


def _bound(raw: Optional[str], tz: Any) -> Optional[datetime.datetime]:
    if not raw:
        return None
    value = datetime.datetime.fromisoformat(raw)
    return value if value.tzinfo is not None else value.replace(tzinfo=tz)


def events_payload(conn: Connection, start_date: Optional[str], end_date: Optional[str],
                   calendars: Optional[str]) -> List[Dict[str, Any]]:
    """``GET /api/calendar/events``: events of ``calendars`` (comma-separated
    ids; default: the selected ones, else the default calendar) between
    ``start_date`` and ``end_date`` (ISO; default: Monday of this week through
    Sunday of next week), sorted by their real start instant.

    Raises:
        ValueError: a malformed date, or no OAuth client / refresh token.
    """
    today = clock.now()
    tz = today.tzinfo
    if calendars:
        calendar_ids = [c.strip() for c in calendars.split(",") if c.strip()]
    else:
        calendar_ids = client.selected_calendar_ids(conn)
    if not calendar_ids:
        calendar_ids = [client.default_calendar_id(conn)]

    time_min = _bound(start_date, tz)
    if time_min is None:
        monday = today - datetime.timedelta(days=today.weekday())
        time_min = monday.replace(hour=0, minute=0, second=0, microsecond=0)
    time_max = _bound(end_date, tz)
    if time_max is None:
        next_sunday = time_min + datetime.timedelta(days=13)
        time_max = next_sunday.replace(hour=23, minute=59, second=59, microsecond=999999)

    service = client.service(conn)
    all_events = []
    for cal_id in calendar_ids:
        try:
            events = service.events().list(calendarId=cal_id, timeMin=time_min.isoformat(),
                                           timeMax=time_max.isoformat(), maxResults=100, singleEvents=True,
                                           orderBy="startTime").execute().get("items", [])
        except Exception as cal_err:
            logger.warning(f"Failed to fetch events from calendar '{cal_id}': {cal_err}")
            continue
        for ev in events:
            start = ev.get("start", {})
            end = ev.get("end", {})
            all_events.append({
                "id": ev.get("id"),
                "calendar_id": cal_id,
                "summary": ev.get("summary", "(No Title)"),
                "start": start.get("dateTime") or start.get("date"),
                "end": end.get("dateTime") or end.get("date"),
                "all_day": "date" in start and "dateTime" not in start,
                "location": ev.get("location"),
                "description": ev.get("description"),
                "attendees": [
                    {"email": a.get("email"), "name": a.get("displayName"), "responseStatus": a.get("responseStatus")}
                    for a in (ev.get("attendees") or [])
                ],
            })

    # Sort by the real start instant. Calendars can return mixed timezone
    # offsets (e.g. "...Z" vs "...+03:00"), so a plain string comparison puts
    # events from one calendar after another even when they start sooner.
    # All-day events (date only) parse as local midnight, so they land first
    # on their day.
    def _event_sort_key(e: Dict[str, Any]) -> float:
        raw_start = e.get("start") or ""
        try:
            start_dt = datetime.datetime.fromisoformat(raw_start.replace("Z", "+00:00"))
        except ValueError:
            return float("inf")
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=tz)
        return start_dt.timestamp()

    all_events.sort(key=_event_sort_key)
    return all_events
