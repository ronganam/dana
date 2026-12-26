"""The user's coding-agent sessions (Claude Code, Codex), live on their phone.

The agents' hooks (``bin/dana-agent-hook``) post every hook event as it is to
``POST /api/agent-sessions/hook?agent=claude|codex&host=``; :func:`record`
turns it into one state per session (row in ``agent_sessions``):

    running   a prompt was submitted; ``activity`` says what it does now
              ("Editing push.py", "Running bin/test"), ``steps_done`` /
              ``steps_total`` come from its plan (Claude's TodoWrite, Codex's
              update_plan) when it has one
    waiting   it needs the user: a permission prompt, a question, a plan to review
    done      it stopped (``summary``: the start of its last message)
    failed    the turn ended on an API error

and keeps one live activity per listed session on the user's phone
(:func:`sync`, core/live.py: owner the phone add-on, key the session id, or a
hash of it when it doesn't fit the key charset): :func:`activity_of` says
what it shows (the title, "Needs you · " while waiting, what it does now, plan
steps or subagents as a segmented bar, a timer since the prompt, a Hide
button, the session's ``open_url``), :func:`final_of` what a finished one
leaves (its summary and the subagents' results). ``rev`` rises with every
status change and the waiting activity's ``alert`` is ``waiting:<rev>``, so
each new wait alerts once. Live batches and replaces the pushes; a running
one silent for ``STALE_AFTER`` seconds (the laptop slept, the agent was
killed) expires by its ``ends_at``. Hide is live's stop: the phone add-on's
``live_action`` (hooks.py) calls :func:`forget`.

Finished sessions stay in the list ``DONE_KEEP`` seconds (a subagent's
late event still finds its group); silent running ones and ended ones
(``SessionEnd``) are left out, and their activities end without a final.
Everything is the user's own: a session id is only looked up under the
caller's user id.

Subagents are rows of their own with a ``parent`` and show inside their
parent's entry (``subagents``), never as sessions of their own: one of Claude
Code's subagents (its events carry ``agent_id``; row ``<parent id>/<agent
id>``) or a T3 Code delegated child (the hook sends its root thread as
``parent_thread``; the parent is the top-level session running in that
thread). The parent's ``status`` is the group's: waiting when any of them
waits, running while any runs, and running for ``GRACE`` seconds after a
subagent finished when the parent had already stopped (the agent reads the
result and goes on, so that is not "done" yet). A subagent turning to waiting
raises the parent's ``rev`` (the phone alerts); a finished group is kept and
pruned as one. A subagent whose parent isn't listed shows on its own.
"""

import asyncio
import datetime
import hashlib
import logging
import os
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from core import live
from core.db import get_db_connection
from core.users import User
from addons.phone import agent_permissions
from addons.phone.addon import addon

logger = logging.getLogger(__name__)

AGENTS = ("claude", "codex")
AGENT_NAMES = {"claude": "Claude Code", "codex": "Codex"}
STATUSES = ("running", "waiting", "done", "failed")
FINISHED = ("done", "failed")
DONE_KEEP = 15 * 60
STALE_AFTER = 60 * 60
GRACE = 90
TEXT_MAX = 120
SUMMARY_MAX = 300
# More plan steps / subagents than this are not drawn one segment each.
MAX_SEGMENTS = 40
_SUB_TONES = {"done": "good", "running": "neutral", "waiting": "warn", "failed": "bad"}

# Tools that mean the agent is waiting for the user.
_ASKING = {"AskUserQuestion": "Asking you a question", "ExitPlanMode": "Plan ready for review",
           "request_user_input": "Asking you a question"}
_PATH_VERBS = {"Edit": "Editing", "MultiEdit": "Editing", "Write": "Writing", "NotebookEdit": "Editing",
               "Read": "Reading"}

# Per user: one sync at a time, and the sync that runs when a finished subagent's grace ends.
_locks: Dict[str, asyncio.Lock] = {}
_grace: Dict[str, asyncio.Task] = {}
# The syncs due when a permission request passes its deadline.
_timers: Set[asyncio.Task] = set()
# The activity the running sessions roll up into while two or more sessions are live,
# and per user the sessions it held at the last sync (one finishing there still leaves its final).
SUMMARY_KEY = "agents"
_rolled: Dict[str, Set[str]] = {}
LIVE = ("running", "waiting")
_FIELDS = ("id", "agent", "host", "project", "title", "status", "activity", "summary", "steps_done", "steps_total",
           "tools", "rev", "started_at", "updated_at", "open_url")
_SUB_FIELDS = ("id", "title", "status", "activity", "summary", "steps_done", "steps_total", "started_at",
               "updated_at")


def _utc(dt: Optional[datetime.datetime] = None) -> str:
    return (dt or datetime.datetime.now(datetime.timezone.utc)).isoformat(timespec="seconds")


def _line(text: Any, limit: int = TEXT_MAX) -> str:
    """The first non-empty line of ``text``, cut to ``limit`` characters."""
    for line in str(text or "").splitlines():
        line = " ".join(line.split())
        if line:
            return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"
    return ""


def _base(path: Any) -> str:
    return os.path.basename(str(path or "").rstrip("/")) or ""


def _plan(tool: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Steps done / total and the current step of a plan tool's input, or None."""
    if tool == "TodoWrite":
        items = [(t.get("status"), t.get("activeForm") or t.get("content")) for t in args.get("todos") or []
                 if isinstance(t, dict)]
    elif tool == "update_plan":
        items = [(t.get("status"), t.get("step")) for t in args.get("plan") or [] if isinstance(t, dict)]
    else:
        return None
    current = next((label for status, label in items if status == "in_progress"), "")
    return {"steps_done": sum(1 for status, _ in items if status == "completed"), "steps_total": len(items),
            "activity": _line(current)}


def activity(tool: str, args: Dict[str, Any]) -> str:
    """What a tool call does, in a few words for the notification."""
    if tool in _ASKING:
        return _ASKING[tool]
    if tool in _PATH_VERBS:
        name = _base(args.get("file_path") or args.get("notebook_path") or args.get("path"))
        return f"{_PATH_VERBS[tool]} {name}".strip()
    if tool in ("Bash", "shell", "exec_command", "local_shell"):
        command = args.get("command")
        if isinstance(command, list):
            command = " ".join(str(c) for c in command)
        return _line(args.get("description") or f"Running {_line(command, 80)}")
    if tool == "apply_patch":
        return "Editing files"
    if tool in ("Grep", "Glob", "LS"):
        return "Searching the code"
    if tool in ("WebSearch", "WebFetch", "web_search"):
        return "Searching the web"
    if tool in ("Agent", "Task"):
        return _line(f"Subagent: {args.get('description') or args.get('subagent_type') or 'working'}")
    if tool.startswith("mcp__"):
        return _line(f"Using {tool.split('__')[-1]}")
    return _line(f"Using {tool}") if tool else ""


def _get(conn, user: User, sid: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM agent_sessions WHERE user_id = ? AND id = ?", (user.id, sid)).fetchone()
    return dict(row) if row else None


def _open_url(url: str) -> str:
    """``url`` when it is an https link of sane length, else empty."""
    url = (url or "").strip()
    return url if url.startswith("https://") and len(url) <= 300 and not any(c.isspace() for c in url) else ""


def _ident(value: Any, limit: int = 300) -> str:
    value = str(value or "").strip()
    return value if len(value) <= limit and value.isprintable() and " " not in value else ""


def session_of(agent: str, event: Dict[str, Any]) -> str:
    """The row id a hook event belongs to: ``<agent>:<session id>``, a Claude
    Code subagent's ``…/<agent id>`` (empty when the event names no session)."""
    session_id = str(event.get("session_id") or "").strip()[:100]
    if not session_id:
        return ""
    agent_id = _ident(event.get("agent_id"), 100)
    return f"{agent}:{session_id}/{agent_id}" if agent_id else f"{agent}:{session_id}"


def record(user: User, agent: str, host: str, event: Dict[str, Any], open_url: str = "", thread: str = "",
           parent_thread: str = "", title: str = "") -> Optional[str]:
    """Apply one hook event to the session's row. ``open_url``: where tapping
    its notification goes (the T3 Code thread; https only, kept when a later
    event has none). ``thread``: the T3 Code thread it runs in;
    ``parent_thread``: its root thread when it is a delegated child;
    ``title``: the thread's title (used over the prompt). Returns ``"status"``
    when the status changed, ``"activity"`` when only what it shows changed,
    None when nothing the phone shows changed (no :func:`sync` needed)."""
    if agent not in AGENTS:
        raise ValueError(f"agent must be one of {', '.join(AGENTS)}")
    session_id = str(event.get("session_id") or "").strip()[:100]
    name = str(event.get("hook_event_name") or "")
    if not session_id or not name:
        raise ValueError("session_id and hook_event_name are required")
    sid = f"{agent}:{session_id}"
    agent_id = _ident(event.get("agent_id"), 100)
    thread, parent_thread = _ident(thread), _ident(parent_thread)
    if agent_id:
        parent, sid = sid, f"{sid}/{agent_id}"
    elif parent_thread and parent_thread != thread:
        parent = f"t3:{parent_thread}"
    else:
        parent = ""
    now = _utc()
    tool = str(event.get("tool_name") or "")
    args = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    # Any later event of the session means it moved on: an open permission request is moot.
    cleared = agent_permissions.clear_session(user, [sid]) if name != "PermissionRequest" else []

    with get_db_connection() as conn:
        row = _get(conn, user, sid)
        if name == "SessionEnd":
            gone = conn.execute("DELETE FROM agent_sessions WHERE user_id = ? AND (id = ? OR id LIKE ?)",
                                (user.id, sid, sid + "/%")).rowcount
            conn.commit()
            return "status" if gone else None
        change: Dict[str, Any] = {}
        if name == "SubagentStart" and agent_id:
            change = {"status": "running", "title": _line(event.get("agent_type")) or "Subagent",
                      "activity": "Starting", "summary": "", "steps_done": 0, "steps_total": 0, "tools": 0,
                      "started_at": now}
        elif name == "SubagentStop" and agent_id:
            change = {"status": "done", "summary": _line(event.get("last_assistant_message"), SUMMARY_MAX),
                      "activity": "Done"}
        elif name == "UserPromptSubmit":
            change = {"status": "running", "title": _line(event.get("prompt")), "activity": "Thinking",
                      "summary": "", "steps_done": 0, "steps_total": 0, "tools": 0, "started_at": now}
        elif name in ("PreToolUse", "PostToolUse"):
            plan = _plan(tool, args)
            if plan:
                change = {k: v for k, v in plan.items() if v or k != "activity"}
            elif name == "PreToolUse":
                change = {"activity": activity(tool, args)}
            asking = name == "PreToolUse" and tool in _ASKING
            change["status"] = "waiting" if asking else "running"
            if name == "PreToolUse":
                change["tools"] = (row["tools"] if row else 0) + 1
        elif name == "PermissionRequest":
            change = {"status": "waiting", "activity": _line(f"Needs permission: {activity(tool, args) or tool}")}
        elif name == "Notification":
            if event.get("notification_type") in ("permission_prompt", "elicitation_dialog") \
                    or "permission" in str(event.get("message") or "").lower():
                change = {"status": "waiting", "activity": _line(event.get("message") or "Needs you")}
        elif name in ("Stop", "StopFailure"):
            failed = name == "StopFailure"
            text = event.get("error") or event.get("error_message") if failed else event.get("last_assistant_message")
            change = {"status": "failed" if failed else "done", "summary": _line(text, SUMMARY_MAX),
                      "activity": "Failed" if failed else "Done"}
        if not change:
            return "activity" if cleared else None
        if row is None:
            if change.get("status") not in ("running", "waiting", "done", "failed"):
                return None
            row = {"user_id": user.id, "id": sid, "agent": agent, "host": "", "project": "", "open_url": "",
                   "title": _line(event.get("agent_type")) if agent_id else "", "thread": "", "parent": "",
                   "status": change["status"], "activity": "", "summary": "", "steps_done": 0, "steps_total": 0,
                   "tools": 0, "rev": 0, "started_at": now, "updated_at": now}
            new = True
        else:
            new = False
        before = {k: row[k] for k in ("status", "activity", "title", "steps_done", "steps_total", "summary", "open_url")}
        status_changed = new or change.get("status", row["status"]) != row["status"]
        row.update(change)
        row["updated_at"] = now
        row["host"] = _line(host, 60) or row["host"]
        row["project"] = _base(event.get("cwd")) or row["project"]
        row["open_url"] = _open_url(open_url) or row["open_url"]
        row["thread"] = thread or row["thread"]
        row["parent"] = parent or row["parent"]
        if title and not agent_id:
            row["title"] = _line(title)
        if status_changed:
            row["rev"] = int(row["rev"]) + 1
        conn.execute(
            "INSERT INTO agent_sessions (user_id, id, agent, host, project, title, status, activity, summary, "
            "steps_done, steps_total, tools, rev, started_at, updated_at, open_url, thread, parent) "
            "VALUES (:user_id, :id, :agent, :host, :project, :title, :status, :activity, :summary, :steps_done, "
            ":steps_total, :tools, :rev, :started_at, :updated_at, :open_url, :thread, :parent) "
            "ON CONFLICT(user_id, id) DO UPDATE SET "
            "host = excluded.host, project = excluded.project, title = excluded.title, status = excluded.status, "
            "activity = excluded.activity, summary = excluded.summary, steps_done = excluded.steps_done, "
            "steps_total = excluded.steps_total, tools = excluded.tools, rev = excluded.rev, "
            "started_at = excluded.started_at, updated_at = excluded.updated_at, open_url = excluded.open_url, "
            "thread = excluded.thread, parent = excluded.parent", row)
        if status_changed and row["parent"] and row["status"] == "waiting":
            _bump(conn, user, row["parent"])
        conn.commit()
    if status_changed and row["parent"] and row["status"] in ("done", "failed"):
        _grace_sync(user)
    if status_changed:
        return "status"
    after = {k: row[k] for k in before}
    return "activity" if after != before or cleared else None


def _bump(conn, user: User, parent: str) -> None:
    """Raise the parent's ``rev`` (one of its subagents needs the user)."""
    if parent.startswith("t3:"):
        conn.execute("UPDATE agent_sessions SET rev = rev + 1 WHERE user_id = ? AND parent = '' AND thread = ?",
                     (user.id, parent[3:]))
    else:
        conn.execute("UPDATE agent_sessions SET rev = rev + 1 WHERE user_id = ? AND id = ?", (user.id, parent))


def _groups(rows: List[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]:
    """``rows`` (newest first) as (top-level session, its subagents, oldest first)."""
    by_id = {r["id"]: r for r in rows}
    by_thread: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if not r["parent"] and r["thread"]:
            by_thread.setdefault(r["thread"], r)  # the newest session in that thread

    def owner(r: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        p = r["parent"]
        return by_thread.get(p[3:]) if p.startswith("t3:") else by_id.get(p) if p else None

    def top(r: Dict[str, Any]) -> Dict[str, Any]:
        for _ in range(5):
            o = owner(r)
            if o is None or o is r:
                break
            r = o
        return r

    kids: Dict[str, List[Dict[str, Any]]] = {}
    tops = []
    for r in rows:
        t = top(r)
        if t is r:
            tops.append(r)
        else:
            kids.setdefault(t["id"], []).append(r)
    return [(t, kids.get(t["id"], [])[::-1]) for t in tops]


def _group_state(top: Dict[str, Any], subs: List[Dict[str, Any]], now: datetime.datetime) -> Tuple[str, str]:
    """The group's status and activity (see the module docstring)."""
    if top["status"] == "waiting":
        return "waiting", top["activity"]
    waiting = next((s for s in subs if s["status"] == "waiting"), None)
    if waiting:
        return "waiting", _line(f"{waiting['title']}: {waiting['activity']}")
    if top["status"] == "running":
        return "running", top["activity"]
    running = [s for s in subs if s["status"] == "running"]
    if running:
        names = ", ".join(s["title"] for s in running)
        return "running", _line(f"Waiting for {names}" if len(running) <= 2 else f"Waiting for {len(running)} subagents")
    grace = _utc(now - datetime.timedelta(seconds=GRACE))
    if any(s["updated_at"] > top["updated_at"] and s["updated_at"] >= grace for s in subs):
        return "running", "Reading the subagents' results"
    return top["status"], top["activity"]


def snapshot(user: User) -> List[Dict[str, Any]]:
    """The sessions the phone shows, newest first, each with its
    ``subagents``: groups with someone running / waiting heard from in the last
    ``STALE_AFTER`` seconds and finished groups of the last ``DONE_KEEP``
    seconds. Older rows are deleted."""
    now = datetime.datetime.now(datetime.timezone.utc)
    stale, done = _utc(now - datetime.timedelta(seconds=STALE_AFTER)), _utc(now - datetime.timedelta(seconds=DONE_KEEP))
    with get_db_connection() as conn:
        conn.execute("DELETE FROM agent_sessions WHERE user_id = ? AND (updated_at < ? AND status IN ('running', "
                     "'waiting') OR updated_at < ?)", (user.id, stale, _utc(now - datetime.timedelta(days=1))))
        rows = [dict(r) for r in conn.execute("SELECT * FROM agent_sessions WHERE user_id = ? "
                                              "ORDER BY started_at DESC, rowid DESC", (user.id,)).fetchall()]
        out, old = [], []
        for top, subs in _groups(rows):
            status, act = _group_state(top, subs, now)
            if status not in LIVE and max(r["updated_at"] for r in [top, *subs]) < done:
                old += [top["id"], *(s["id"] for s in subs)]
                continue
            entry = {k: top[k] for k in _FIELDS}
            entry.update(status=status, activity=act, subagents=[{k: s[k] for k in _SUB_FIELDS} for s in subs])
            out.append(entry)
        if old:
            conn.execute(f"DELETE FROM agent_sessions WHERE user_id = ? AND id IN ({','.join('?' * len(old))})",
                         (user.id, *old))
        conn.commit()
    return out


def _key(sid: str) -> str:
    """The live activity key of a listed session: its id when it fits the key
    charset, else a stable hash of it (a subagent shown on its own has a ``/``)."""
    if live.KEY.match(sid):
        return sid
    return "s-" + hashlib.sha256(sid.encode("utf-8")).hexdigest()[:40]


def _when(iso: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(iso)


def _title(entry: Dict[str, Any]) -> str:
    return entry["title"] or entry["project"] or AGENT_NAMES[entry["agent"]]


def _progress(entry: Dict[str, Any], waiting: bool) -> Optional[live.Progress]:
    """Plan steps (one segment each), else subagents (one each, finished
    first, coloured by status), else indeterminate while it runs."""
    done, total = int(entry["steps_done"]), int(entry["steps_total"])
    subs = entry["subagents"]
    if total:
        tone = "warn" if waiting else "neutral"
        if total > MAX_SEGMENTS:  # too many to draw one each: a plain bar
            return live.Progress(segments=(live.Seg(100, tone),), value=min(100, done * 100 // total))
        return live.Progress(segments=(live.Seg(1, tone),) * total, value=min(done, total))
    if subs:
        ordered = sorted(subs, key=lambda s: s["status"] not in FINISHED)[:MAX_SEGMENTS]
        return live.Progress(segments=tuple(live.Seg(1, _SUB_TONES.get(s["status"], "neutral")) for s in ordered),
                             value=sum(1 for s in ordered if s["status"] in FINISHED))
    return None if waiting else live.Progress(indeterminate=True)


def _ids(entry: Dict[str, Any]) -> List[str]:
    """The row ids of a listed group: the session and its subagents."""
    return [entry["id"], *(s["id"] for s in entry["subagents"])]


def _cut_left(text: str, limit: int) -> str:
    return text if len(text) <= limit else "…" + text[-(limit - 1):]


def permission_activity(entry: Dict[str, Any], req: agent_permissions.Request) -> live.Activity:
    """A session waiting on a permission request: exactly what is asked, where,
    and the answers it takes, each bound to the request's id (``allow.<id>``,
    ``always.<id>``, ``deny.<id>``). A request too long to show in full offers
    only Deny (answer it at the computer to see all of it)."""
    labels = {"allow": "Allow", "always": "Allow for session", "deny": "Deny"}
    answers = agent_permissions.allowed(req)
    text = req.asked if req.fits else req.asked[:live.MAX_TEXT - 40].rstrip() + "… (cut: allow it at the computer)"
    where = " · ".join(p for p in (AGENT_NAMES[req.agent], entry["host"]) if p)
    context = _cut_left(f"{where} · {req.cwd}" if req.cwd else where, live.MAX_CONTEXT)
    return live.Activity(
        title=_line(f"Needs you · {_title(entry)}", live.MAX_TITLE), text=text, context=context, icon="bot",
        tone="warn", needs=True, chip="Allow?", countdown=live.Countdown(req.deadline_at, "Time to answer"),
        actions=tuple(live.Action(f"{a}.{req.id}", labels[a]) for a in answers), open=entry["open_url"],
        alert=f"permission:{req.id}", ends_at=req.deadline_at + datetime.timedelta(seconds=30))


def summary_activity(entries: List[Dict[str, Any]], waiting: int) -> live.Activity:
    """The one activity the running sessions roll up into while two or more sessions are live:
    "6 running · 1 needs you", each one's title and what it does now, a segment per session."""
    count = f"{len(entries)} running" + (f" · {waiting} need{'s' if waiting == 1 else ''} you" if waiting else "")
    text = " · ".join(f"{_title(e)}: {e['activity']}" if e["activity"] else _title(e) for e in entries)
    heard = max(_when(r["updated_at"]) for e in entries for r in [e, *e["subagents"]]).replace(second=0, microsecond=0)
    return live.Activity(
        title=_line(count, live.MAX_TITLE), text=_line(text, live.MAX_TEXT), context="Coding agents", icon="bot",
        tone="warn" if waiting else "neutral", since=min(_when(e["started_at"]) for e in entries),
        chip=str(len(entries)) if len(str(len(entries))) <= live.MAX_CHIP else "",
        progress=live.Progress(segments=tuple(live.Seg(1, "neutral") for _ in entries[:MAX_SEGMENTS]),
                               indeterminate=True),
        actions=(live.Action("stop", "Hide", kind="stop"),),
        ends_at=heard + datetime.timedelta(seconds=STALE_AFTER))


def activity_of(entry: Dict[str, Any]) -> live.Activity:
    """The live activity of a listed running / waiting session (an entry of :func:`snapshot`)."""
    waiting = entry["status"] == "waiting"
    done, total = int(entry["steps_done"]), int(entry["steps_total"])
    subs = entry["subagents"]
    finished = sum(1 for s in subs if s["status"] in FINISHED)
    parts = [entry["activity"]]
    if total:
        parts.append(f"step {done}/{total}")
    if subs:
        parts.append(f"{finished}/{len(subs)} subagent{'' if len(subs) == 1 else 's'} done")
    chip = "Waiting" if waiting else f"{done}/{total}" if total else f"{finished}/{len(subs)}" if subs else ""
    heard = max(_when(r["updated_at"]) for r in [entry, *subs]).replace(second=0, microsecond=0)
    return live.Activity(
        title=_line(f"Needs you · {_title(entry)}" if waiting else _title(entry), live.MAX_TITLE),
        text=_line(" · ".join(p for p in parts if p), live.MAX_TEXT),
        context=_line(" · ".join(p for p in (AGENT_NAMES[entry["agent"]], entry["project"]) if p), live.MAX_CONTEXT),
        icon="bot", tone="warn" if waiting else "neutral", needs=waiting, since=_when(entry["started_at"]),
        chip=chip if len(chip) <= live.MAX_CHIP else "", progress=_progress(entry, waiting),
        actions=(live.Action("stop", "Hide", kind="stop"),), open=entry["open_url"],
        alert=f"waiting:{entry['rev']}" if waiting else "",
        ends_at=heard + datetime.timedelta(seconds=STALE_AFTER))


def final_of(entry: Dict[str, Any]) -> live.Final:
    """What a finished session leaves on the phone: its summary and its subagents' results."""
    failed = entry["status"] == "failed"
    lines = [entry["summary"]] + [f"{'✗' if s['status'] == 'failed' else '✓'} {s['title']}: {s['summary'] or s['status']}"
                                  for s in entry["subagents"]]
    text = "\n".join(_line(x, live.MAX_TEXT) for x in lines if x)
    return live.Final(title=_line(f"{'Failed' if failed else 'Done'} · {_title(entry)}", live.MAX_TITLE),
                      text=text if len(text) <= live.MAX_TEXT else text[:live.MAX_TEXT - 1].rstrip() + "…",
                      tone="bad" if failed else "good", open=entry["open_url"])


def _forget_row(conn, user: User, row: Any) -> List[str]:
    """Delete a session row with its subagents; returns the deleted row ids."""
    sid = row["id"]
    ids = [r["id"] for r in conn.execute("SELECT id FROM agent_sessions WHERE user_id = ? AND (id = ? OR id LIKE ?)",
                                         (user.id, sid, sid + "/%")).fetchall()]
    conn.execute("DELETE FROM agent_sessions WHERE user_id = ? AND (id = ? OR id LIKE ?)", (user.id, sid, sid + "/%"))
    if row["thread"] and not row["parent"]:
        t3 = f"t3:{row['thread']}"
        ids += [r["id"] for r in conn.execute("SELECT id FROM agent_sessions WHERE user_id = ? AND parent = ?",
                                              (user.id, t3)).fetchall()]
        conn.execute("DELETE FROM agent_sessions WHERE user_id = ? AND parent = ?", (user.id, t3))
    return ids


def forget(user: User, key: str) -> bool:
    """Forget the user's session whose live activity is ``key``, with its
    subagents (the phone's Hide); :data:`SUMMARY_KEY` forgets every session
    rolled up in it. An open permission request of a forgotten session closes
    without an answer (the agent asks in its terminal). False: no such session
    of theirs."""
    rolled = {e["id"] for e in snapshot(user) if e["status"] == "running"} if key == SUMMARY_KEY else set()
    with get_db_connection() as conn:
        rows = conn.execute("SELECT id, thread, parent FROM agent_sessions WHERE user_id = ?", (user.id,)).fetchall()
        hit = [r for r in rows if (r["id"] in rolled if key == SUMMARY_KEY else _key(r["id"]) == key)]
        if not hit:
            return False
        gone: List[str] = []
        for row in hit:
            gone += _forget_row(conn, user, row)
        conn.commit()
    agent_permissions.clear_session(user, gone)
    return True


async def sync(user: User) -> None:
    """Make the user's live activities match :func:`snapshot`. With one live
    (running / waiting) session it has its own activity, as each waiting one
    always does (a permission request shows what is asked and its answers:
    :func:`permission_activity`); with two or more, the running ones roll up
    into one summary (:data:`SUMMARY_KEY`, :func:`summary_activity`). A
    session's own activity is started or updated, one that finished is ended
    with its final (only while its activity runs, so once; one that finished
    inside the summary shows its final on its own), and the phone add-on's
    activities no longer wanted end without one. Live batches the
    pushes (a start, an end and each new wait go at once)."""
    async with _locks.setdefault(user.id, asyncio.Lock()):
        entries = snapshot(user)
        live_entries = [e for e in entries if e["status"] in LIVE]
        rollup = len(live_entries) >= 2
        rolled = [e for e in live_entries if rollup and e["status"] == "running"]
        keys = set()

        async def show(key: str, activity: live.Activity) -> None:
            keys.add(key)
            if live.get(user, addon, key) is not None:
                await live.update(user, addon, key, activity)
            else:
                await live.start(user, addon, key, activity)

        was_rolled = _rolled.get(user.id, set())
        _rolled[user.id] = {e["id"] for e in rolled}
        for entry in entries:
            key = _key(entry["id"])
            if entry["id"] in _rolled[user.id]:
                continue
            if entry["status"] in LIVE:
                req = agent_permissions.pending(user, _ids(entry)) if entry["status"] == "waiting" else None
                await show(key, permission_activity(entry, req) if req else activity_of(entry))
                continue
            keys.add(key)
            if live.get(user, addon, key) is not None:
                await live.end(user, addon, key, final_of(entry))
            elif entry["id"] in was_rolled:  # it finished inside the summary: its final shows on its own
                final = final_of(entry)
                await live.start(user, addon, key, live.Activity(title=final.title, icon="bot"))
                await live.end(user, addon, key, final)
        if rolled:
            await show(SUMMARY_KEY, summary_activity(rolled, len(live_entries) - len(rolled)))
        for c in live.active(user):
            if c.addon == addon.name and c.key not in keys:
                await live.end(user, addon, c.key)


def ask(user: User, agent: str, host: str, event: Dict[str, Any], wait: int, remember: bool, **where: str
        ) -> agent_permissions.Request:
    """A PermissionRequest the hook waits on: recorded like any hook event
    (:func:`record`; ``where``: its ``open_url``, ``thread``, ``parent_thread``,
    ``title``), then opened as a request the phone can answer for ``wait``
    seconds (``remember``: the agent takes "allow for this session"). A sync
    runs when it is past its deadline.

    Raises:
        ValueError: an invalid event, or too many open requests.
    """
    if str(event.get("hook_event_name") or "") != "PermissionRequest":
        raise ValueError("only a PermissionRequest event waits for an answer")
    record(user, agent, host, event, **where)
    req = agent_permissions.open_request(user, session_of(agent, event), agent, AGENT_NAMES[agent], event, wait,
                                         remember and agent == "claude")
    _later(user, max(1.0, req.deadline - time.monotonic()) + 1)
    return req


async def answer(user: User, key: str, action: str) -> bool:
    """A button of a permission activity (``<answer>.<request id>``): the
    first answer to that request goes to the waiting hook, the session shows
    as running again and the activities follow. False: not such a button,
    or the request is closed (answered, given up, past its deadline) or another user's."""
    decision, _, rid = action.partition(".")
    req = agent_permissions.get(user, rid)
    if req is None or _key(req.session) != key and _key(_top_of(user, req.session)) != key:
        return False
    if not agent_permissions.decide(user, rid, decision):
        return False
    words = {"allow": "Allowed", "always": "Allowed for this session", "deny": "Denied"}[decision]
    with get_db_connection() as conn:
        conn.execute("UPDATE agent_sessions SET status = 'running', activity = ?, rev = rev + 1, updated_at = ? "
                     "WHERE user_id = ? AND id = ?", (_line(f"{words}: {req.asked}"), _utc(), user.id, req.session))
        conn.commit()
    await sync(user)
    return True


def _top_of(user: User, sid: str) -> str:
    """The id of the listed group ``sid`` shows in (its own when it is a top-level session)."""
    for entry in snapshot(user):
        if sid in _ids(entry):
            return entry["id"]
    return sid


def _later(user: User, delay: float) -> None:
    """Close what is past its deadline and sync, ``delay`` seconds from now."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_expire_later(user, delay))
    _timers.add(task)
    task.add_done_callback(_timers.discard)


async def _expire_later(user: User, delay: float) -> None:
    try:
        await asyncio.sleep(delay)
        agent_permissions.expire()
        await sync(user)
    except asyncio.CancelledError:
        pass
    except Exception:
        logger.exception(f"Agent sessions: sync for user {user.id} failed")


async def _sync_later(user: User, delay: float) -> None:
    try:
        await asyncio.sleep(delay)
        _grace.pop(user.id, None)
        await sync(user)
    except asyncio.CancelledError:
        pass
    except Exception:
        logger.exception(f"Agent sessions: sync for user {user.id} failed")


def _grace_sync(user: User) -> None:
    """Sync again when a finished subagent's grace ends (the group may be done by then)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = _grace.pop(user.id, None)
    if task:
        task.cancel()
    _grace[user.id] = loop.create_task(_sync_later(user, GRACE + 1))
