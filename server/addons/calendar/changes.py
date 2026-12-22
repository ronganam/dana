"""The calendar for another add-on that compares it with something and offers a fix (docs/matters.md): every event of
a range, read whole or not at all, and one change at a time, each with its Undo and logged in "What Dana did".

:func:`in_range` differs from ``events.list_events``: it reads **every** calendar of the account (an appointment in the
family calendar is in the calendar), keeps what the user declined, and raises when any of them cannot be read, so
"not in your calendar" is never said from half a calendar. Holidays, birthdays and week numbers are left out.
"""
from __future__ import annotations

import asyncio
import datetime
import re
import zoneinfo
from typing import Any, Callable, Dict, List, NamedTuple, Optional

from core import action_log, undo
from core.addons import Connection, store
from core.undoable import UndoConflict
from core.users import User
from addons.calendar import client, tools
from addons.calendar.config import ADDON
from addons.google_account import oauth

MAX_PAGES = 5
FIELDS = ("nextPageToken,items(id,status,summary,location,description,start,end,recurringEventId,eventType,transparency,"
          "organizer(self),attendees(self,responseStatus))")
# Calendars Google makes: nothing in them is the user's plan.
MADE_BY_GOOGLE = re.compile(r"#(?:holiday|contacts|weeknum)@|@group\.v\.calendar\.google\.com$")


class Changed(NamedTuple):
    """What a change did: its Undo and the event's id."""
    undo_id: Optional[str]
    event_id: str


def _own_time(moment: Dict[str, Any]) -> str:
    """A timed start as the clock shows it where the event is ("2027-01-04T10:00"; "" when it has no zone of its own)."""
    try:
        zone = zoneinfo.ZoneInfo(str(moment["timeZone"]))
        at = datetime.datetime.fromisoformat(str(moment["dateTime"]).replace("Z", "+00:00"))
        return (at if at.tzinfo else at.replace(tzinfo=zone)).astimezone(zone).strftime("%Y-%m-%dT%H:%M")
    except (KeyError, ValueError, OSError):
        return ""


def in_range(conn: Connection, start: datetime.datetime, end: datetime.datetime) -> List[Dict[str, Any]]:
    """The events of all the user's calendars between two aware times (blocking), soonest first. Each: ``id``,
    ``calendar_id``, ``title``, ``start`` / ``end`` (ISO; a date for all-day), ``all_day``, ``there`` (its start on the
    clock of its own time zone), ``words`` (its place and notes), ``repeats``, ``shown`` (in a calendar the user chose
    to see), ``declined``, ``free`` (it does not block the time), ``editable`` (the user's own event with nobody else
    invited).

    Raises:
        Exception: any of the calendars could not be read, or holds more than :data:`MAX_PAGES` pages.
    """
    svc = client.service(conn)
    shown = set(client.selected_calendar_ids(conn))
    out: List[Dict[str, Any]] = []
    for cal in client.calendar_list(conn, svc):
        cid = str(cal.get("id") or "")
        if not cid or MADE_BY_GOOGLE.search(cid) or cal.get("deleted"):
            continue
        page: Optional[str] = None
        for n in range(MAX_PAGES + 1):
            if n == MAX_PAGES:
                raise RuntimeError("the calendar has too many events in this range")
            asked: Dict[str, Any] = {"calendarId": cid, "timeMin": start.isoformat(), "timeMax": end.isoformat(),
                                     "singleEvents": True, "orderBy": "startTime", "maxResults": 250, "fields": FIELDS}
            if page:
                asked["pageToken"] = page
            got = svc.events().list(**asked).execute()
            out += [_event(e, cid, cid in shown or bool(cal.get("primary")) and "primary" in shown,
                           str(cal.get("accessRole") or "owner") in ("owner", "writer"))
                    for e in got.get("items") or [] if e.get("status") != "cancelled"
                    and e.get("eventType") not in ("birthday", "workingLocation")]
            page = got.get("nextPageToken")
            if not page:
                break
    return sorted(out, key=lambda e: e["start"])


def _event(e: Dict[str, Any], calendar_id: str, shown: bool, writable: bool) -> Dict[str, Any]:
    start, end = e.get("start") or {}, e.get("end") or {}
    guests = e.get("attendees") or []
    mine = next((a for a in guests if a.get("self")), {})
    others = [a for a in guests if not a.get("self")]
    return {"id": str(e.get("id") or ""), "calendar_id": calendar_id, "title": str(e.get("summary") or ""),
            "start": str(start.get("dateTime") or start.get("date") or ""),
            "end": str(end.get("dateTime") or end.get("date") or ""), "all_day": "dateTime" not in start,
            "there": _own_time(start), "words": f"{e.get('location') or ''}\n{e.get('description') or ''}"[:2000],
            "repeats": bool(e.get("recurringEventId")), "shown": shown,
            "declined": mine.get("responseStatus") == "declined", "free": e.get("transparency") == "transparent",
            "editable": writable and not others and (e.get("organizer") or {}).get("self", True) is not False}


# --- One change -------------------------------------------------------------------------------------

async def _done(user: User, tool: str, args: Dict[str, Any], call: Callable[[], str]) -> Changed:
    """Run one of the calendar's tools as the user's own tap: its Undo id and the event's id.

    Raises:
        ValueError: it could not be done (plain words).
    """
    async def run() -> str:
        return await asyncio.to_thread(call)

    with undo.collect() as made:
        said = await action_log.logged(user, tool, args, run)
    if said.lstrip().lower().startswith("error"):
        raise ValueError("The calendar could not be changed. Try again in a minute.")
    found = re.search(r"Event ID: (\S+?)\.$", said)
    return Changed(made[-1]["id"] if made else None, found.group(1) if found else "")


async def add(user: User, title: str, start: str, end: str = "", notes: str = "") -> Changed:
    """Add an event to the calendar new events go to; ``start`` / ``end`` local, a date alone for all day.

    Raises:
        NotConnected: the user has no calendar.
        ValueError: it could not be added.
    """
    conn = store.require(user, ADDON)
    args = {"summary": title, "start_time": start, **({"end_time": end} if end else {}),
            **({"description": notes} if notes else {})}
    return await _done(user, "add_event", args, lambda: tools.add_event(conn, **args))


async def move(user: User, event: Dict[str, Any], start: str) -> Changed:
    """Move ``event`` (of :func:`in_range`) to ``start``, its length kept. Raises like :func:`add`."""
    conn = store.require(user, ADDON)
    args = {"event_id": event["id"], "start_time": start, "calendar_id": event["calendar_id"]}
    return await _done(user, "update_event", args, lambda: tools.update_event(conn, **args))


async def remove(user: User, event: Dict[str, Any]) -> Changed:
    """Remove ``event`` (of :func:`in_range`) from its calendar; Undo brings the same event back. Raises like
    :func:`add`."""
    conn = store.require(user, ADDON)
    cid, eid = event["calendar_id"], event["id"]

    def back() -> None:
        svc = client.service(store.require(user, ADDON))
        if svc.events().get(calendarId=cid, eventId=eid).execute().get("status") != "cancelled":
            raise UndoConflict("The event is in the calendar already.")
        svc.events().patch(calendarId=cid, eventId=eid, body={"status": "confirmed"}).execute()

    def delete() -> str:
        try:
            client.service(conn).events().delete(calendarId=cid, eventId=eid).execute()
        except Exception as e:
            return f"Error deleting the event: {oauth.failed(conn, e, 'Google Calendar')}"
        undo.record(f"Removed “{event.get('title') or 'the event'}” from the calendar", back, source="delete_event")
        return f"Deleted the event. Event ID: {eid}."

    return await _done(user, "delete_event", {"event_id": eid, "calendar_id": cid}, delete)
