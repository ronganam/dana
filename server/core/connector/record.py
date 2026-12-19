"""The record of every connector call (docs/connector.md, "Records"; table ``connector_calls``).

One row per call of a connected app, reads included (with a read connector, what
leaves is the risk): when, the app, the tool, its class, the arguments (clipped, values
of secret-looking keys left out), the outcome (:data:`OUTCOMES`), the result's size and
the client's address (``ratelimit.client_key``). A call that was held is settled when
its held call is answered or expires (:func:`settle`). Rows are the user's own: every
read is scoped to the user. Old rows go after :func:`retention_days` (env
``CONNECTOR_LOG_DAYS``, default 90), pruned at most hourly as rows are written.
"""

import datetime
import json
import logging
import os
import re
import time
import uuid
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from core import clock
from core.text import HIDDEN, secret_key
from core.db import connection
from core.users import User

logger = logging.getLogger(__name__)

OUTCOMES = ("ran", "held", "approved", "denied", "expired", "refused", "failed")
DEFAULT_DAYS = 90
MIN_DAYS, MAX_DAYS = 1, 3650
ARGS_MAX = 1000
VALUE_MAX = 200
PAGE_MAX = 200
PRUNE_EVERY = 3600
_last_prune = 0.0


def _utc(dt: Optional[datetime.datetime] = None) -> str:
    return (dt or datetime.datetime.now(datetime.timezone.utc)).astimezone(datetime.timezone.utc).isoformat(
        timespec="microseconds")


def wire_time(raw: Optional[str]) -> Optional[str]:
    """A stored UTC time as the API sends it: in the server's zone, to the second."""
    if not raw:
        return None
    return datetime.datetime.fromisoformat(raw).astimezone(clock.get_timezone()).isoformat(timespec="seconds")


def _clip(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= VALUE_MAX else value[:VALUE_MAX - 1] + "…"
    if isinstance(value, Mapping):
        return {str(k): (HIDDEN if secret_key(k) else _clip(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clip(v) for v in list(value)[:20]]
    return value


def clipped(args: Mapping[str, Any]) -> str:
    """The arguments as the record keeps them: JSON, each text cut short, secret-looking keys'
    values left out, at most :data:`ARGS_MAX` characters."""
    text = json.dumps(_clip(dict(args)), ensure_ascii=False, default=str)
    return text if len(text) <= ARGS_MAX else text[:ARGS_MAX - 1] + "…"


def storable(text: str, what: str = "text") -> str:
    """``text`` as the database can keep it: a lone surrogate (which no UTF-8 holds, so SQLite refuses the whole
    row) becomes U+FFFD, and the log says so loudly. The connector's parser refuses such text before a call runs
    (core/connector/api.py), so this is the last line: a call that ran is never left out of the record."""
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        logger.error(f"Connector record: {what} held characters that are not Unicode text; kept with them replaced")
        return re.sub("[\ud800-\udfff]", "\ufffd", text)


def _as_user(user: User, app_id: str) -> bool:
    """``user``'s app ``app_id`` acts like Dana now (``App.as_user``)."""
    from core.connector import apps
    app = apps.get(user, app_id)
    return app is not None and app.as_user


def add(user: User, app_id: str, tool: str, cls: str, args: Mapping[str, Any], outcome: str, *,
        result_chars: int = 0, client: str = "", held_id: Optional[str] = None, via: str = "") -> str:
    """Record one call of ``user``'s app ``app_id``; returns the row's id. ``via``: ``run`` for a tool call Dana's
    agent made in work done for the app (``limits.VIA_RUN``), ``''`` for the app's own call."""
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
    call_id = uuid.uuid4().hex
    with connection() as conn:
        conn.execute("INSERT INTO connector_calls (id, user_id, app_id, at, tool, class, arguments, outcome, "
                     "result_chars, client, held_id, via) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (call_id, user.id, app_id, _utc(), storable(str(tool)[:80], "a tool name"), cls,
                      storable(clipped(args), "the arguments"), outcome, int(result_chars),
                      storable((client or "")[:64], "the client"), held_id, via))
        conn.commit()
    from core.connector import catalog
    if outcome in ("ran", "held", "approved") and cls and cls != catalog.READ and not _as_user(user, app_id):
        # The net under "Whose words": the free text a call that changes something may have written
        # (core/connector/written.py); a read keeps nothing, so an app that only reads cannot fill it. An app that
        # acts like Dana writes the user's own words: nothing of it is kept (what its run wrote after reading
        # others' words is kept by registry.execute, as in Dana's own chat).
        from core.connector import written
        written.remember(user.id, app_id, args)
    _maybe_prune()
    return call_id


def settle(user: User, held_id: str, outcome: str, result_chars: int = 0) -> int:
    """Set the outcome of ``user``'s calls that are waiting on held call ``held_id``; returns how many."""
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
    with connection() as conn:
        changed = conn.execute("UPDATE connector_calls SET outcome = ?, result_chars = ? "
                               "WHERE user_id = ? AND held_id = ? AND outcome = 'held'",
                               (outcome, int(result_chars), user.id, held_id)).rowcount
        conn.commit()
    return changed


def to_wire(row: Mapping[str, Any]) -> Dict[str, Any]:
    """One row as the API sends it."""
    try:
        arguments: Any = json.loads(row["arguments"])
    except ValueError:  # clipped
        arguments = row["arguments"]
    out: Dict[str, Any] = {"id": row["id"], "at": wire_time(row["at"]), "tool": row["tool"], "class": row["class"],
                           "arguments": arguments, "outcome": row["outcome"], "result_chars": row["result_chars"],
                           "client": row["client"]}
    if row["held_id"]:
        out["held_id"] = row["held_id"]
    if row["via"]:
        out["via"] = row["via"]  # "run": Dana's agent called it in work done for the app (ask_dana, its watch)
    return out


def settle_run(user: User, app_id: str, tool: str, outcome: str, result_chars: int = 0) -> int:
    """Settle the latest prompt that ``user``'s app's run asked for ``tool`` (``via`` ``run``, outcome ``held``)
    with the user's answer; returns how many rows changed (0 or 1)."""
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
    with connection() as conn:
        row = conn.execute("SELECT id FROM connector_calls WHERE user_id = ? AND app_id = ? AND tool = ? AND via = 'run' "
                           "AND outcome = 'held' ORDER BY at DESC LIMIT 1", (user.id, app_id, str(tool)[:80])).fetchone()
        if row is None:
            return 0
        conn.execute("UPDATE connector_calls SET outcome = ?, result_chars = ? WHERE id = ? AND user_id = ?",
                     (outcome, int(result_chars), row["id"], user.id))
        conn.commit()
    return 1


def calls(user: User, app_id: str, *, before: str = "", limit: int = 50) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """``user``'s app's calls, newest first: ``limit`` rows (at most :data:`PAGE_MAX`) older than
    the cursor ``before``. Returns the rows (wire form) and the next page's cursor (None: no more).

    Raises:
        ValueError: a cursor this function did not give.
    """
    where, params = ["user_id = ?", "app_id = ?"], [user.id, app_id]
    if before:
        at, _, call_id = before.partition("|")
        if not at or not call_id:
            raise ValueError("before is not a cursor this API gave")
        where.append("(at < ? OR (at = ? AND id < ?))")
        params += [at, at, call_id]
    limit = max(1, min(PAGE_MAX, int(limit)))
    with connection() as conn:
        # scoped: where starts with user_id = ?
        rows = conn.execute(f"SELECT * FROM connector_calls WHERE {' AND '.join(where)} ORDER BY at DESC, id DESC "
                            "LIMIT ?", (*params, limit + 1)).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return [to_wire(r) for r in rows], (f"{rows[-1]['at']}|{rows[-1]['id']}" if more and rows else None)


def counts(user: User, app_ids: Iterable[str]) -> Dict[str, Tuple[int, int]]:
    """Calls today (in the server's zone) and in the last 7 days of each of ``user``'s apps."""
    ids = list(app_ids)
    if not ids:
        return {}
    local = clock.now()
    today = _utc(local.replace(hour=0, minute=0, second=0, microsecond=0))
    week = _utc(local - datetime.timedelta(days=7))
    marks = ",".join("?" * len(ids))
    with connection() as conn:
        rows = conn.execute(f"SELECT app_id, SUM(at >= ?) AS today, SUM(at >= ?) AS week FROM connector_calls "
                            f"WHERE user_id = ? AND app_id IN ({marks}) AND at >= ? GROUP BY app_id",
                            (today, week, user.id, *ids, min(today, week))).fetchall()
    found = {r["app_id"]: (int(r["today"] or 0), int(r["week"] or 0)) for r in rows}
    return {i: found.get(i, (0, 0)) for i in ids}


# --- Retention ---------------------------------------------------------------------------

def retention_days() -> int:
    """How many days rows are kept: env ``CONNECTOR_LOG_DAYS`` (1–3650), else 90."""
    try:
        return max(MIN_DAYS, min(MAX_DAYS, int(os.getenv("CONNECTOR_LOG_DAYS") or DEFAULT_DAYS)))
    except ValueError:
        return DEFAULT_DAYS


def prune() -> int:
    """Delete every user's rows older than the retention; returns how many."""
    global _last_prune
    _last_prune = time.monotonic()
    cutoff = _utc(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=retention_days()))
    with connection() as conn:
        # scoped: server-wide retention of everyone's old rows
        gone = conn.execute("DELETE FROM connector_calls WHERE at < ?", (cutoff,)).rowcount
        conn.commit()
    return gone


def _maybe_prune() -> None:
    if not _last_prune or time.monotonic() - _last_prune >= PRUNE_EVERY:
        try:
            prune()
        except Exception:
            logger.exception("Connector record: pruning failed")
