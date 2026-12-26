"""What Dana tells the user about their connected apps (server/docs/connector.md, "Notices"), in the
words of the Connected apps page, each opening that page (``open``: :data:`PAGE`):

- an app's first call ever (:func:`first_use`);
- a cloud app calling from a range (its /24) it never called from before (:func:`new_range`);
- a limit reached, once per limit per day (:func:`limit_reached`);
- an app's end date a week away, once per end date (:func:`expiry_soon`, from :func:`run_loop`);
- a burst of wrong keys on the connector listener, to the admins: when it starts
  (:func:`token_burst`, no count: it would be stale when read), and an hour later the number
  refused in that hour (:func:`burst_over`, from :func:`tick`); a burst that goes on starts again.

(A held call that expired unanswered is told by its outcome push: core/followup.py.) What must
go only once is a row of ``connector_notices`` (:func:`once`), so a restart does not repeat it.
:func:`run_loop` also writes the refused-request counts (core/connector/state.py) every minute.
"""

import asyncio
import datetime
import logging
import time
from typing import Any, List, Optional, Set, Tuple

from core import clock, notify, users
from core.connector import apps, limits, network, record, state
from core.db import connection
from core.users import User

logger = logging.getLogger(__name__)

PAGE = "/#connector"
LOOP_SECONDS = 60.0
EXPIRY_CHECK_SECONDS = 3600.0
BURST_EVERY_SECONDS = 3600.0
_tasks: Set["asyncio.Task[Any]"] = set()
_burst: Optional[Tuple[float, int, datetime.datetime]] = None  # (monotonic start, wrong keys before it, when)
_wrong = 0  # unknown keys refused on the connector listener since start
_last_expiry_check = 0.0
# Notices known to be marked in connector_notices (app id, key): at most MARKED_MAX remembered.
_marked: Set[Tuple[str, str]] = set()
MARKED_MAX = 10_000


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def once(app: apps.App, key: str) -> bool:
    """Mark notice ``key`` of ``app`` as sent; True the first time only (also across restarts). A mark this
    process wrote or found is remembered, so a notice already sent costs no database write the next time (an
    app past a limit, refused again and again)."""
    if (app.id, key) in _marked:
        return False
    try:
        with connection() as conn:
            done = conn.execute("INSERT OR IGNORE INTO connector_notices (app_id, user_id, key, at) VALUES (?, ?, ?, ?)",
                                (app.id, app.user_id, key, _now_iso())).rowcount == 1
    except Exception as e:
        logger.warning(f"Connector notice {key} of app {app.id} not marked: {e}")
        return False
    if len(_marked) >= MARKED_MAX:
        _marked.clear()
    _marked.add((app.id, key))
    return done


def message(text: str, tag: str) -> notify.Message:
    """A notice as every channel takes it: Telegram's text, the phone's ``notify`` event, opening the page."""
    return notify.Message(text=text, kind="notify", data={"title": "Dana", "text": text, "tag": tag,
                                                          "channel": "messages", "open": PAGE},
                          about="connected_apps", label="What a connected app did", lane="need")


def send(user: User, text: str, tag: str) -> None:
    """Send a notice in the background (never waits, never raises)."""
    try:
        task = asyncio.get_running_loop().create_task(notify.send(user, message(text, tag)))
    except RuntimeError:  # no loop (the CLI): nothing to send it with
        return
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def first_use_text(app: apps.App) -> str:
    """What Dana says when ``app`` calls for the first time."""
    return (f"{app.name} just used Dana for the first time. Every call it makes is listed under Connected apps, "
            "where you can pause or remove it.")


def first_use(user: User, app: apps.App, client: str) -> None:
    """``app``'s first call ever (from ``client``): tell the user; a cloud app's range is now known."""
    if app.kind == apps.CLOUD:
        found = network.address(client)
        if found is not None:
            once(app, f"range:{network.range_of(found)}")
    send(user, first_use_text(app), f"connector-{app.id}")


def new_range_text(app: apps.App, where: str) -> str:
    return (f"{app.name} used Dana from an address it never used before ({where}). If that wasn't you, pause it "
            "under Connected apps.")


def new_range(user: User, app: apps.App, client: str) -> bool:
    """A cloud app's call from ``client``: tell the user when its range (/24) is new for the app.
    Returns whether they were told."""
    if app.kind != apps.CLOUD:
        return False
    found = network.address(client)
    if found is None:
        return False
    where = network.range_of(found)
    if not once(app, f"range:{where}"):
        return False
    send(user, new_range_text(app, where), f"connector-{app.id}-range")
    return True


def limit_text(app: apps.App, reached: limits.Reached) -> str:
    when = reached.resets_at.strftime("%H:%M") if reached.limit == limits.CALLS else "midnight"
    return (f"{app.name} reached its limit of {reached.most:,} {limits.WORDS[reached.limit]}, so Dana refuses those "
            f"calls until {when}. Connected apps shows what it did.")


def limit_reached(user: User, app: apps.App, reached: limits.Reached) -> bool:
    """Tell the user ``app`` reached a limit, once per limit per day. Returns whether they were told."""
    day = clock.now().date().isoformat()
    if not once(app, f"limit:{reached.limit}:{day}"):
        return False
    send(user, limit_text(app, reached), f"connector-{app.id}-limit")
    return True


def expiry_text(app: apps.App) -> str:
    assert app.expires_at
    ends = record.wire_time(app.expires_at) or ""
    at = datetime.datetime.fromisoformat(ends) if ends else None
    day = f"{at:%A} {at.day} {at:%B}" if at else "soon"
    return (f"{app.name} stops working on {day}. To keep it, set a later end date under Connected apps; the key "
            "stays the same.")


def expiry_soon() -> int:
    """Tell each user whose app ends within a week (once per end date); returns how many were told."""
    told = 0
    for app in apps.list_all():
        if app.state != "on" or not app.ends_soon():
            continue
        user = users.get(app.user_id)
        if user is None or not once(app, f"expiry:{app.expires_at}"):
            continue
        send(user, expiry_text(app), f"connector-{app.id}-expiry")
        told += 1
    return told


def burst_text(since: datetime.datetime, total_at: datetime.datetime) -> str:
    return (f"Dana is refusing a burst of requests with a wrong key on the connector's public address (since "
            f"{since:%H:%M}). Nothing got in. You'll get the number refused in that hour at {total_at:%H:%M}. "
            "Connected apps can pause every app at once.")


def burst_total_text(count: int, since: datetime.datetime, until: datetime.datetime) -> str:
    return (f"From {since:%H:%M} to {until:%H:%M} Dana refused {count:,} request{'s' if count != 1 else ''} with a "
            "wrong key on the connector's public address. Nothing got in. If it goes on you'll be told again.")


def _admins() -> List[User]:
    return [u for u in users.list_users() if u.level.allows("manage_server") and not u.demo]


def wrong_key() -> None:
    """Count one unknown key refused on the connector listener (for a burst's total)."""
    global _wrong
    _wrong += 1


def token_burst() -> bool:
    """A burst of wrong keys on the connector listener (one address or all past the failure limit): tell the
    admins it started, unless a burst is already being counted. Returns whether they were told."""
    global _burst
    if _burst is not None:
        return False
    now = clock.now()
    _burst = (time.monotonic(), _wrong - 1, now)
    total_at = now + datetime.timedelta(seconds=BURST_EVERY_SECONDS)
    for admin in _admins():
        send(admin, burst_text(now, total_at), "connector-burst")
    logger.warning("Connector listener: a burst of wrong keys started")
    return True


def burst_over(force: bool = False) -> bool:
    """An hour after a burst started (``force``: now): tell the admins how many wrong keys were refused in it,
    and close it. Returns whether they were told."""
    global _burst
    if _burst is None or (not force and time.monotonic() - _burst[0] < BURST_EVERY_SECONDS):
        return False
    _, before, since = _burst
    _burst = None
    count = _wrong - before
    for admin in _admins():
        send(admin, burst_total_text(count, since, clock.now()), "connector-burst")
    logger.warning(f"Connector listener: {count} wrong keys in the burst that started at {since:%H:%M}")
    return True


def tick() -> None:
    """One pass: write the refused counts, and (hourly) tell about end dates and prune old counts."""
    global _last_expiry_check
    state.flush()
    burst_over()
    now = time.monotonic()
    if not _last_expiry_check or now - _last_expiry_check >= EXPIRY_CHECK_SECONDS:
        _last_expiry_check = now
        expiry_soon()
        state.prune(record.retention_days())
        prune(record.retention_days())


def prune(days: int) -> int:
    """Forget the day-bound marks (a limit reached on a day) older than ``days`` days; a range or an end
    date stays marked as long as its app exists. Returns how many."""
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat(
        timespec="microseconds")
    with connection() as conn:
        # scoped: server-wide retention of every user's day-bound notice marks
        gone = conn.execute("DELETE FROM connector_notices WHERE key LIKE 'limit:%' AND at < ?", (cutoff,)).rowcount
        conn.commit()
    return gone


async def run_loop() -> None:
    """:func:`tick` every :data:`LOOP_SECONDS` for as long as the server runs (core/server.py)."""
    while True:
        try:
            tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Connector notices: a pass failed; the loop goes on")
        await asyncio.sleep(LOOP_SECONDS)


def reset() -> None:
    """Forget the in-memory marks (tests)."""
    global _burst, _wrong, _last_expiry_check
    _burst, _wrong, _last_expiry_check = None, 0, 0.0
    _marked.clear()
