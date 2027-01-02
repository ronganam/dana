"""The browser addon's rows: profiles and tasks, always scoped to the acting user
(docs/browser.md). Profile folders live under ``<data dir>/browser/profiles/<user id>/<id>``."""

import json
import secrets
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from core import clock, paths
from core.addons.data import UserTable
from core.db import connection
from core.users import User

MAX_PROFILES = 10
MAX_NAME = 40
KEEP_TASKS = 50
MAX_ACCOUNTS = 40
# The profile that carries the user's own sign-ins (docs/browser.md, "Staying signed in").
DEFAULT_PROFILE = "Personal"

profiles = UserTable("browser_profiles")
tasks = UserTable("browser_tasks")
accounts = UserTable("browser_accounts")


class StoreError(ValueError):
    """A change the user asked for that cannot be made: ``code`` for the API, the message for people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def stamp() -> str:
    """Now, as the wire's ISO 8601 with the server zone's offset, to the second."""
    return clock.now().isoformat(timespec="seconds")


def new_id(prefix: str, nbytes: int = 6) -> str:
    return prefix + secrets.token_hex(nbytes)


# --- Profiles ---------------------------------------------------------------------------------

def user_dir(user: User) -> Path:
    """The folder of all the user's profiles."""
    return paths.BROWSER_DIR / "profiles" / user.id


def profile_rel(user: User, profile_id: str) -> str:
    """The profile's folder relative to the browser folder (what the worker is given)."""
    return f"profiles/{user.id}/{profile_id}"


def profile_dir(user: User, profile_id: str) -> Path:
    return paths.BROWSER_DIR / profile_rel(user, profile_id)


def list_profiles(user: User) -> List[Dict[str, Any]]:
    return profiles.list(user, order="created_at, name")


def get_profile(user: User, profile_id: str) -> Optional[Dict[str, Any]]:
    return profiles.get(user, profile_id) if profile_id else None


def find_profile(user: User, name: str) -> Optional[Dict[str, Any]]:
    """The user's profile called ``name`` (any case), or whose id it is."""
    wanted = (name or "").strip().casefold()
    return next((p for p in list_profiles(user) if p["name"].casefold() == wanted or p["id"] == name.strip()), None)


def _clean_name(name: Any) -> str:
    text = " ".join(str(name or "").split())
    if not text:
        raise StoreError("invalid", "Give the profile a name.")
    if len(text) > MAX_NAME:
        raise StoreError("invalid", f"Keep the name to {MAX_NAME} characters.")
    return text


def add_profile(user: User, name: Any) -> Dict[str, Any]:
    text = _clean_name(name)
    existing = list_profiles(user)
    if any(p["name"].casefold() == text.casefold() for p in existing):
        raise StoreError("exists", f"You already have a profile called {text}.")
    if len(existing) >= MAX_PROFILES:
        raise StoreError("too_many", f"You can keep up to {MAX_PROFILES} profiles.")
    row = {"id": new_id("p"), "name": text, "created_at": stamp(), "last_used_at": None}
    profiles.insert(user, row)
    return profiles.get(user, row["id"])


def rename_profile(user: User, profile_id: str, name: Any) -> Dict[str, Any]:
    text = _clean_name(name)
    if get_profile(user, profile_id) is None:
        raise StoreError("not_found", "No such profile.")
    if any(p["name"].casefold() == text.casefold() and p["id"] != profile_id for p in list_profiles(user)):
        raise StoreError("exists", f"You already have a profile called {text}.")
    profiles.update(user, profile_id, {"name": text})
    return profiles.get(user, profile_id)


def delete_profile(user: User, profile_id: str) -> bool:
    """Forget the profile and remove its folder (its session must be closed first)."""
    if not profiles.delete(user, profile_id):
        return False
    accounts.delete_where(user, "profile_id = ?", (profile_id,))
    shutil.rmtree(profile_dir(user, profile_id), ignore_errors=True)
    return True


def touch_profile(user: User, profile_id: str) -> None:
    profiles.update(user, profile_id, {"last_used_at": stamp()})


def ensure_default_profile(user: User) -> Dict[str, Any]:
    """The user's first profile, made (:data:`DEFAULT_PROFILE`) when they have none."""
    found = list_profiles(user)
    return found[0] if found else add_profile(user, DEFAULT_PROFILE)


def signed_in(user: User, profile_id: str) -> List[Dict[str, str]]:
    """Where the profile is signed in, as far as Dana saw: ``[{site, account, at}]``, newest first."""
    return [{"site": r["site"], "account": r["account"], "at": r["at"]}
            for r in accounts.list(user, where="profile_id = ?", params=(profile_id,), order="at DESC, site")]


def known_accounts(user: User, site: str) -> List[str]:
    """The accounts the user's profiles are signed in with: those of ``site`` first, then the newest."""
    rows = accounts.list(user, where="account != ''", order="at DESC")
    return list(dict.fromkeys(r["account"] for r in sorted(rows, key=lambda r: r["site"] != site)))


def set_signed_in(user: User, profile_id: str, site: str, account: str, on: bool = True) -> None:
    """Remember that the profile is signed in to ``site`` (as ``account``, "" = not known), or no longer is."""
    known = {a["site"]: a["account"] for a in signed_in(user, profile_id)}
    accounts.delete_where(user, "profile_id = ? AND site = ?", (profile_id, site))
    if not on:
        return
    accounts.insert(user, {"id": new_id("i"), "profile_id": profile_id, "site": site,
                           "account": account or known.get(site, ""), "at": stamp()})
    accounts.delete_where(user, "profile_id = ? AND id NOT IN (SELECT id FROM browser_accounts WHERE user_id = ? AND "
                          "profile_id = ? ORDER BY at DESC LIMIT ?)", (profile_id, user.id, profile_id, MAX_ACCOUNTS))


def forget_user(user: User) -> None:
    """Everything of the user's browser: rows and profile folders (the addon was turned off)."""
    accounts.delete_where(user)
    profiles.delete_where(user)
    tasks.delete_where(user)
    shutil.rmtree(user_dir(user), ignore_errors=True)


# --- Tasks ------------------------------------------------------------------------------------

def _task(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return {**row, "steps": json.loads(row["steps"] or "[]"),
            "pending": json.loads(row["pending"]) if row["pending"] else None}


def save_task(user: User, task: Dict[str, Any]) -> None:
    """Insert or update one task's row from its wire-like dict."""
    row = {"session_id": task["session_id"], "profile_id": task.get("profile_id"), "text": task["text"],
           "status": task["status"], "ask": task["ask"], "steps": json.dumps(task["steps"], ensure_ascii=False),
           "pending": json.dumps(task["pending"], ensure_ascii=False) if task.get("pending") else None,
           "result": task.get("result") or "", "updated_at": task["updated_at"]}
    if tasks.get(user, task["id"]) is None:
        tasks.insert(user, {"id": task["id"], "created_at": task["created_at"], **row})
        _prune(user)
    else:
        tasks.update(user, task["id"], row)


def _prune(user: User) -> None:
    """Keep the user's newest :data:`KEEP_TASKS` finished tasks."""
    tasks.delete_where(user, "status IN ('done', 'failed', 'stopped') AND id NOT IN "
                       "(SELECT id FROM browser_tasks WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?)",
                       (user.id, KEEP_TASKS))


def get_task(user: User, task_id: str) -> Optional[Dict[str, Any]]:
    return _task(tasks.get(user, task_id)) if task_id else None


def recent_tasks(user: User, limit: int = 20) -> List[Dict[str, Any]]:
    return [_task(r) for r in tasks.list(user, order="updated_at DESC", limit=limit)]


def fail_unfinished() -> int:
    """At start: tasks left running or waiting by a stopped Dana end as failed (their model loop is gone)."""
    with connection() as db:
        # scoped: server-wide at startup, no user is acting; every user's unfinished tasks end the same way
        cur = db.execute("UPDATE browser_tasks SET status = 'failed', pending = NULL, result = ?, updated_at = ? "
                         "WHERE status IN ('running', 'needs_approval', 'needs_user')",
                         ("Dana restarted while this ran.", stamp()))
        db.commit()
        return cur.rowcount
