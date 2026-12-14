"""Learned phrases: short commands Dana has seen work run without the model.

**Learn** (after every finished model turn, :func:`learn`): a short text or voice
message (no images, no on-screen item, no shared phone screen, at most ``MAX_WORDS`` words) that led to
exactly one successful call of a tool declared with ``@addon.tool(shortcut=...)``,
optionally preceded by ``@addon.tool(shortcut_prep=True)`` lookups,
and a short final reply, counts one outcome for the pair
*normalised phrase → tool + arguments* (each phrase keeps its own count,
``streak``). The same command is rarely worded the same way twice, so what is
counted is the **outcome**: the tool and its arguments, normalised
(:func:`normalize_args`: strings trimmed, empty values dropped, keys sorted),
across every wording. Once ``LEARN_AFTER`` (3) turns of one user reached the
same outcome, its ``MAX_PHRASINGS`` (5) most recent wordings are **active**.
A different outcome for a phrase moves that phrase to the new outcome (its own
count starts again at 1); a turn that did something else clears it.

**Use** (:func:`match`, from ``core.session_runner.start_agent_task``): a new
text message whose normalised phrase is active, in a session with no pending
approval/selection, runs the tool directly, replies with the stored
confirmation and is stored as a normal tool call. If the tool fails, the
phrase is deactivated and the model answers instead.

**Run** (:func:`run`, ``POST /api/shortcuts/{id}/run``: the car's Home buttons): an active phrase's
stored call runs at once, without the model and outside any chat, with its undos; :func:`car_home`
lists the buttons (the most used active phrases).

``SHORTCUTS=0`` turns learning and use off. Routes: core/actions_api.py.
"""
import json
import logging
import os
import re
import time
import unicodedata
import uuid
from typing import Any, Dict, List, Optional, Sequence

from core import users
from core.addons import registry
from core.addons.addon import find_tool
from core.db import get_db_connection
from core.users import User

logger = logging.getLogger(__name__)

LEARN_AFTER = 3
MAX_PHRASINGS = 5
MAX_WORDS = 8
MAX_REPLY_CHARS = 120
# Both the current wording and the older one (still in stored threads).
_LLM_ERROR_PREFIX = ("Sorry, I couldn't get an answer from the AI model", "Sorry, I encountered an error communicating with the AI model")


def enabled() -> bool:
    return os.getenv("SHORTCUTS", "1").strip().lower() not in ("0", "false", "off", "no")


def _is_learnable(tool_name: str, args: Dict[str, Any]) -> bool:
    tool = find_tool(tool_name)
    if tool is None or not tool.shortcut:
        return False
    return bool(tool.shortcut(args)) if callable(tool.shortcut) else True


def _is_prep(tool_name: str) -> bool:
    tool = find_tool(tool_name)
    return bool(tool and tool.shortcut_prep)


# --- Normalisation --------------------------------------------------------------

_HEBREW_POINTS = re.compile(r"[֑-ׇ]")


def _is_edge_char(ch: str) -> bool:
    return ch.isspace() or unicodedata.category(ch).startswith("P")


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", str(text or "")).casefold()
    t = _HEBREW_POINTS.sub("", t)
    t = " ".join(t.split())
    start, end = 0, len(t)
    while start < end and _is_edge_char(t[start]):
        start += 1
    while end > start and _is_edge_char(t[end - 1]):
        end -= 1
    return t[start:end]


def is_short(text: str) -> bool:
    n = normalize(text)
    return bool(n) and len(n.split()) <= MAX_WORDS


def looks_failed(result: str) -> bool:
    r = str(result or "").lstrip()
    return r.lower().startswith(("error", "failed", "sorry"))


# --- Learning ------------------------------------------------------------------

def _tool_calls(entries: Sequence[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
    """[{name, args, result}] in order, or None if something can't be parsed."""
    results = {e.get("tool_call_id"): str(e.get("content") or "") for e in entries
               if isinstance(e, dict) and e.get("role") == "tool"}
    calls = []
    for e in entries:
        if not isinstance(e, dict) or e.get("role") != "assistant":
            continue
        for tc in e.get("tool_calls") or []:
            if not isinstance(tc, dict):
                return None
            fn = tc.get("function") or {}
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except (TypeError, ValueError):
                return None
            calls.append({"name": fn.get("name") or "", "args": args, "result": results.get(tc.get("id"))})
    return calls


def outcome_of(entries: Sequence[Dict[str, Any]], final_text: str) -> Optional[Dict[str, Any]]:
    """The learnable outcome of a finished turn ({tool, args, reply}), or None."""
    calls = _tool_calls(entries or [])
    if not calls:
        return None
    *prep, main = calls
    if any(not _is_prep(c["name"]) for c in prep):
        return None
    if main["result"] is None or looks_failed(main["result"]) or not _is_learnable(main["name"], main["args"]):
        return None
    reply = (final_text or "").strip()
    if not reply or len(reply) > MAX_REPLY_CHARS or reply.startswith(_LLM_ERROR_PREFIX):
        return None
    return {"tool": main["name"], "args": main["args"], "reply": reply}


def normalize_args(value: Any) -> Any:
    """Tool arguments as one outcome: strings trimmed, empty values (None, "", {}, [])
    dropped, recursively (keys are sorted when serialised by :func:`_args_key`)."""
    if isinstance(value, dict):
        out = {k: normalize_args(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, "", {}, [])}
    if isinstance(value, list):
        return [normalize_args(v) for v in value]
    return value.strip() if isinstance(value, str) else value


def _args_key(args: Dict[str, Any]) -> str:
    return json.dumps(normalize_args(args or {}), sort_keys=True, ensure_ascii=False)


def _activate_outcome(conn: Any, user_id: str, tool: str, args: str, now: float) -> List[str]:
    """When ``user_id``'s phrases reached ``tool`` + ``args`` ``LEARN_AFTER`` times in all, make
    the outcome's ``MAX_PHRASINGS`` most recent phrases active (each keeps its own reply, in
    the language it was asked in). Returns the ids that became active now."""
    rows = [r for r in conn.execute("SELECT id, streak, active, args FROM shortcuts WHERE user_id = ? AND tool = ? "
                                    "AND streak > 0 ORDER BY updated_at DESC", (user_id, tool)).fetchall()
            if _args_key(_loads(r["args"])) == args]
    if sum(r["streak"] for r in rows) < LEARN_AFTER:
        return []
    newly = []
    for r in rows[:MAX_PHRASINGS]:
        # scoped: the user's rows (query above)
        conn.execute("UPDATE shortcuts SET active = 1, learned_at = COALESCE(learned_at, ?) WHERE id = ?",
                     (now, r["id"]))
        if not r["active"]:
            newly.append(r["id"])
    return newly


def _loads(raw: Any) -> Dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _outcome_total(conn: Any, user_id: str, tool: str, args: Dict[str, Any]) -> int:
    """How many turns of ``user_id`` reached ``tool`` + ``args`` (normalised), over every wording."""
    key = _args_key(args)
    return sum(r["streak"] for r in conn.execute("SELECT streak, args FROM shortcuts WHERE user_id = ? AND tool = ?",
                                                  (user_id, tool)).fetchall() if _args_key(_loads(r["args"])) == key)


def learn(user: User, user_text: str, entries: Sequence[Dict[str, Any]], final_text: str) -> Optional[str]:
    """Count one finished turn of ``user``. Returns what happened (for logs/tests):
    ``counted`` / ``activated`` (this phrase became active) / ``reset`` (it moved
    to another outcome) / ``cleared`` / None (ignored; always for a turn that answered
    with UI: core/answer_ui.py)."""
    if not enabled() or not is_short(user_text):
        return None
    if any(isinstance(e, dict) and e.get("ui") for e in entries):
        return None
    if (final_text or "").startswith(_LLM_ERROR_PREFIX):
        return None
    user_id = user.id
    norm = normalize(user_text)
    outcome = outcome_of(entries, final_text)
    if outcome is not None and not registry.has_tool(user, outcome["tool"]):
        outcome = None
    now = time.time()
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM shortcuts WHERE user_id = ? AND phrase_norm = ?", (user_id, norm)).fetchone()
        if outcome is None:
            if row is None or (row["streak"] == 0 and not row["active"]):
                return None
            # scoped: the user's row (query above)
            conn.execute("UPDATE shortcuts SET streak = 0, active = 0, updated_at = ? WHERE id = ?", (now, row["id"]))
            conn.commit()
            logger.info(f"Shortcut '{row['phrase']}' cleared: the phrase did something else this time")
            return "cleared"
        args = _args_key(outcome["args"])
        stored = json.dumps(outcome["args"] or {}, sort_keys=True, ensure_ascii=False)
        if row is None:
            happened = "counted"
            phrase_id = uuid.uuid4().hex[:12]
            conn.execute(
                "INSERT INTO shortcuts (id, user_id, phrase_norm, phrase, tool, args, reply, streak, active, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?)",
                (phrase_id, user_id, norm, user_text.strip(), outcome["tool"], stored, outcome["reply"], now, now))
        elif row["tool"] == outcome["tool"] and _args_key(_loads(row["args"])) == args:
            happened, phrase_id = "counted", row["id"]
            conn.execute(
                # scoped: the user's row (query above)
                "UPDATE shortcuts SET streak = streak + 1, reply = ?, phrase = ?, args = ?, updated_at = ? WHERE id = ?",
                (outcome["reply"], user_text.strip(), stored, now, row["id"]))
        else:
            happened, phrase_id = "reset", row["id"]
            conn.execute(
                # scoped: the user's row (query above)
                "UPDATE shortcuts SET tool = ?, args = ?, reply = ?, streak = 1, active = 0, phrase = ?, updated_at = ?, "
                "learned_at = NULL WHERE id = ?",
                (outcome["tool"], stored, outcome["reply"], user_text.strip(), now, row["id"]))
            logger.info(f"Shortcut '{user_text.strip()}' reset: a different outcome this time")
        newly = _activate_outcome(conn, user_id, outcome["tool"], args, now)
        conn.commit()
    if newly:
        logger.info(f"Shortcut learned: {len(newly)} phrasing(s) → {outcome['tool']} {args}")
    return "activated" if phrase_id in newly else happened


# --- Use -------------------------------------------------------------------------

def _row_to_shortcut(row) -> Dict[str, Any]:
    try:
        args = json.loads(row["args"] or "{}")
    except (TypeError, ValueError):
        args = {}
    return {
        "id": row["id"], "phrase": row["phrase"], "phrase_norm": row["phrase_norm"],
        "tool": row["tool"], "args": args, "reply": row["reply"], "streak": row["streak"],
        "active": bool(row["active"]), "uses": row["uses"], "last_used": row["last_used"],
        "learned_at": row["learned_at"], "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def match(user: User, user_text: str) -> Optional[Dict[str, Any]]:
    """The user's active shortcut for this message, if any."""
    if not enabled() or not is_short(user_text):
        return None
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM shortcuts WHERE user_id = ? AND phrase_norm = ? AND active = 1",
                           (user.id, normalize(user_text))).fetchone()
    if row is None:
        return None
    sc = _row_to_shortcut(row)
    if not _is_learnable(sc["tool"], sc["args"]) or not sc["reply"] or not registry.has_tool(user, sc["tool"]):
        return None
    return sc


def mark_used(shortcut_id: str) -> None:
    with get_db_connection() as conn:
        # scoped: the shortcut matched for this user (session_runner)
        conn.execute("UPDATE shortcuts SET uses = uses + 1, last_used = ? WHERE id = ?", (time.time(), shortcut_id))
        conn.commit()


def deactivate(shortcut_id: str, reason: str = "") -> None:
    with get_db_connection() as conn:
        # scoped: the shortcut matched for this user (session_runner)
        conn.execute("UPDATE shortcuts SET active = 0, streak = 0, updated_at = ? WHERE id = ?",
                     (time.time(), shortcut_id))
        conn.commit()
    logger.info(f"Shortcut {shortcut_id} deactivated: {reason}")


class NotRunnable(Exception):
    """The phrase is not one of the user's active, runnable ones (the message says why)."""


def _runnable(user: User, row: Any) -> Optional[Dict[str, Any]]:
    sc = _row_to_shortcut(row)
    if not sc["active"] or not _is_learnable(sc["tool"], sc["args"]) or not registry.has_tool(user, sc["tool"]):
        return None
    return sc


async def run(user: User, shortcut_id: str) -> Dict[str, Any]:
    """Run ``user``'s active phrase ``shortcut_id``'s stored call now, without the model (``registry.execute``,
    logged in "What Dana did" as from the phrase). Returns ``{ok, reply, result, undos: [{id, label}]}``:
    ``reply`` is the phrase's stored confirmation when it worked, else the tool's error. A failure is not
    held against the phrase (nobody asked the model; the next spoken use still falls back as usual).

    Raises:
        NotRunnable: no such active phrase of the user, or its tool is gone.
    """
    from core import action_log, undo  # late: both import tool code that imports this module
    if not enabled():
        raise NotRunnable("Learned phrases are turned off.")
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM shortcuts WHERE id = ? AND user_id = ?", (shortcut_id, user.id)).fetchone()
    sc = _runnable(user, row) if row is not None else None
    if sc is None:
        raise NotRunnable("That phrase is no longer learned.")
    with undo.collect() as undos:
        try:
            registry.count_call(user, sc["tool"])
            with action_log.because("shortcut", sc["id"], sc["phrase"]):
                result = str(await registry.execute(user, sc["tool"], dict(sc["args"])))
            ok = not looks_failed(result)
        except registry.ToolNotAvailable:
            raise NotRunnable("That phrase's action is not available now.")
        except Exception as e:
            logger.warning(f"Shortcut {sc['id']} run failed: {e}")
            result, ok = f"Error: {e}", False
    if ok:
        mark_used(sc["id"])
    logger.info(f"Shortcut '{sc['phrase']}' run directly for user {user.id}: {'ok' if ok else 'failed'}")
    return {"ok": ok, "reply": sc["reply"] if ok else result[:200], "result": result[:500], "undos": list(undos)}


CAR_PHRASES = 8


def car_home(user: User) -> Dict[str, Any]:
    """The car's Home screen: ``{phrases: [{id, phrase, does, tool, reply, times_used}]}``, the user's
    ``CAR_PHRASES`` most used active phrases that can run now (empty when learning is off)."""
    if not enabled():
        return {"phrases": []}
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM shortcuts WHERE user_id = ? AND active = 1 "
                            "ORDER BY uses DESC, last_used DESC, updated_at DESC", (user.id,)).fetchall()
    phrases = []
    for r in rows:
        sc = _runnable(user, r)
        if sc is None:
            continue
        phrases.append({"id": sc["id"], "phrase": sc["phrase"], "does": describe(sc["tool"], sc["args"], user),
                        "tool": sc["tool"], "reply": sc["reply"], "times_used": sc["uses"]})
        if len(phrases) == CAR_PHRASES:
            break
    return {"phrases": phrases}


# --- Listing (API) ------------------------------------------------------------------

def describe(tool: str, args: Dict[str, Any], user: Optional[User]) -> str:
    """What the shortcut does, in words."""
    t = find_tool(tool)
    if t is not None and t.shortcut_describe is not None:
        try:
            return t.shortcut_describe(user, args)
        except Exception:
            pass
    return f"{tool} {_args_key(args)}"


def list_all(user_id: str) -> List[Dict[str, Any]]:
    """The user's learned phrases (active first); ``seen`` counts the turns that
    reached the phrase's outcome under any wording."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM shortcuts WHERE user_id = ? ORDER BY active DESC, uses DESC, updated_at DESC",
                            (user_id,)).fetchall()
    out = []
    user = users.get(user_id)
    with get_db_connection() as conn:
        totals = {r["id"]: _outcome_total(conn, user_id, r["tool"], _loads(r["args"])) if r["streak"] else 0
                  for r in rows}
    for r in rows:
        sc = _row_to_shortcut(r)
        out.append({
            "id": sc["id"], "phrase": sc["phrase"], "does": describe(sc["tool"], sc["args"], user),
            "tool": sc["tool"], "args": sc["args"], "reply": sc["reply"],
            "active": sc["active"], "times_used": sc["uses"], "last_used": sc["last_used"],
            # seen: the turns that reached this phrase's outcome, over every wording
            "seen": totals[sc["id"]], "learn_after": LEARN_AFTER, "learned_at": sc["learned_at"],
        })
    return out


def delete(user_id: str, shortcut_id: str) -> bool:
    """Forget one of the user's phrases (False when they have no such phrase)."""
    with get_db_connection() as conn:
        n = conn.execute("DELETE FROM shortcuts WHERE id = ? AND user_id = ?", (shortcut_id, user_id)).rowcount
        conn.commit()
    return n > 0
