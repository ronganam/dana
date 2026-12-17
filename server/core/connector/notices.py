"""What Dana tells the user about their connected apps (server/docs/connector.md, "Notices"), in the
words of the Connected apps page, each opening that page (``open``: :data:`PAGE`):

- an app's first call ever (:func:`first_use`);
- a cloud app calling from a range (its /24) it never called from before (:func:`new_range`);
- a limit reached, once per limit per day (:func:`limit_reached`);
- an app's end date a week away, once per end date (:func:`expiry_soon`, from :func:`run_loop`);
- a burst of wrong keys on the connector listener, to the admins, at most once an hour
  (:func:`token_burst`).

(A held call that expired unanswered is told by its outcome push: core/followup.py.) What must
go only once is a row of ``connector_notices`` (:func:`once`), so a restart does not repeat it.
:func:`run_loop` also writes the refused-request counts (core/connector/state.py) every minute.
"""

import asyncio
import datetime
import logging
import time
from typing import Any, Optional, Set

from core import clock, notify, users
from core.connector import apps, limits, network, record, state
from core.db import get_db_connection
from core.users import User

logger = logging.getLogger(__name__)

PAGE = "/#connector"
LOOP_SECONDS = 60.0
EXPIRY_CHECK_SECONDS = 3600.0
BURST_EVERY_SECONDS = 3600.0
_tasks: Set["asyncio.Task[Any]"] = set()
_last_burst = 0.0
_last_expiry_check = 0.0


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def once(app: apps.App, key: str) -> bool:
    """Mark notice ``key`` of ``app`` as sent; True the first time only (also across restarts)."""
    try:
        with get_db_connection() as conn:
            done = conn.execute("INSERT OR IGNORE INTO connector_notices (app_id, user_id, key, at) VALUES (?, ?, ?, ?)",
                                (app.id, app.user_id, key, _now_iso())).rowcount == 1
            conn.commit()
        return done
    except Exception as e:
        logger.warning(f"Connector notice {key} of app {app.id} not marked: {e}")
        return False


def message(text: str, tag: str) -> notify.Message:
    """A notice as every channel takes it: Telegram's text, the phone's ``notify`` event, opening the page."""
    return notify.Message(text=text, kind="notify", data={"title": "Dana", "text": text, "tag": tag,
                                                          "channel": "messages", "open": PAGE})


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


def burst_text(count: int) -> str:
    return (f"Dana refused {count:,} requests with a wrong key on the connector's public address in the last ten "
            "minutes. Nothing got in. Connected apps can pause every app at once.")


def token_burst(count: int) -> bool:
    """A burst of wrong keys on the connector listener (``count`` in the failure window): tell the admins,
    at most once an hour. Returns whether they were told."""
    global _last_burst
    now = time.monotonic()
    if _last_burst and now - _last_burst < BURST_EVERY_SECONDS:
        return False
    _last_burst = now
    for admin in users.list_users():
        if admin.level.allows("manage_server") and not admin.demo:
            send(admin, burst_text(count), "connector-burst")
    logger.warning(f"Connector listener: {count} wrong keys in the failure window")
    return True


def tick() -> None:
    """One pass: write the refused counts, and (hourly) tell about end dates and prune old counts."""
    global _last_expiry_check
    state.flush()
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
    with get_db_connection() as conn:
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
    global _last_burst, _last_expiry_check
    _last_burst = _last_expiry_check = 0.0


def last_burst() -> Optional[float]:
    return _last_burst or None
