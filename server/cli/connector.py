"""``bin/dana connector …``: connected apps, other apps' access to Dana over MCP
(server/docs/connector.md).

Works on the database directly, as ``bin/dana users`` does; the running server sees a
change on its next lookup. Commands (``bin/dana connector <command> --help`` for each)::

    connector list                                    every user's apps: add-ons, level, state, last use
    connector add USER NAME --addons a,b [--level read]   prints the app's token once
    connector pause APP_ID                            its calls are refused (401) until resumed
    connector resume APP_ID
    connector remove APP_ID                           deletes it and revokes its token

``USER`` is a user id or name (as for ``bin/dana users``). An app's add-ons are those of
its user's add-ons that have tools for connected apps (``bin/dana connector list`` names
them); ``allowed`` tools and the expiry are set on the Connected apps page or with
``PATCH /api/connector/apps/{id}``.
"""

from __future__ import annotations

import argparse
from typing import Any, TextIO

import addons  # noqa: F401 — first: registers every addon (and their connector tools)
from core import users
from core.auth import MCP_PATH
from core.connector import apps, catalog, held
from core.connector.catalog import Invalid
from cli.users import CliError, find_user


def _app(app_id: str) -> apps.App:
    found = apps.by_id(app_id)
    if found is None:
        raise CliError(f"No connected app {app_id!r}. See: bin/dana connector list")
    return found


def _owner(app: apps.App) -> users.User:
    owner = users.get(app.user_id)
    if owner is None:
        raise CliError(f"The connected app {app.id} belongs to no user.")
    return owner


def cmd_list(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    found = apps.list_all()
    for app in found:
        owner = users.get(app.user_id)
        state = "expired" if app.expired() else app.state
        print(f"{app.id}  {owner.name if owner else app.user_id}  {app.name!r}  {app.level}  {state}  "
              f"add-ons: {', '.join(app.addons) or 'none'}  allowed: {', '.join(app.allowed) or 'none'}  "
              f"last used {(app.last_used_at or 'never')[:19]}{f' from {app.last_client}' if app.last_client else ''}",
              file=out)
    if not found:
        print("No connected apps.", file=out)
    for u in users.list_users():
        offered = [c["addon"] for c in catalog.choices(u)]
        print(f"{u.name}: add-ons an app may see: {', '.join(offered) or 'none'}", file=out)


def cmd_add(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    user = find_user(args.user)
    picked = [a.strip() for a in (args.addons or "").split(",") if a.strip()]
    try:
        token, app = apps.create(user, args.name, picked, level=args.level)
    except Invalid as e:
        raise CliError(f"{e.field}: {e.detail}") from e
    print(f"Connected app {app.id} ({app.name!r}, {app.level}) for {user.name}, add-ons: "
          f"{', '.join(app.addons) or 'none'}. Its token:", file=out)
    print(token, file=out)
    print(f"It is shown only now; it is stored hashed. Send it as 'Authorization: Bearer <token>' to {MCP_PATH}. "
          f"Remove the app with: bin/dana connector remove {app.id}", file=out)


def _set_state(args: argparse.Namespace, out: TextIO, state: str) -> None:
    app = _app(args.app_id)
    apps.update(_owner(app), app, state=state)
    print(f"Connected app {app.id} ({app.name!r}) is {'paused' if state == 'paused' else 'on'}.", file=out)


def cmd_pause(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    _set_state(args, out, "paused")


def cmd_resume(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    _set_state(args, out, "on")


def cmd_remove(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    app = _app(args.app_id)
    owner = _owner(app)
    held.close_app(owner, app)
    apps.remove(owner, app)
    print(f"Removed connected app {app.id} ({app.name!r}); its token no longer works.", file=out)


def register(sub: Any) -> None:
    """Add the ``connector`` commands to ``sub`` (the ``bin/dana connector`` sub-parsers)."""
    p = sub.add_parser("list", help="every user's connected apps, and the add-ons each user may give one")
    p.set_defaults(func=cmd_list)
    p = sub.add_parser("add", help="make a connected app (its token is printed once)")
    p.add_argument("user")
    p.add_argument("name", help="what the app is, e.g. 'Claude Code on the laptop'")
    p.add_argument("--addons", required=True, help="comma-separated add-ons it may see, e.g. tasks,money")
    p.add_argument("--level", choices=list(catalog.LEVELS), default="act",
                   help="read: read tools only; act (default): changes too, under the approval rules")
    p.set_defaults(func=cmd_add)
    for name, func, words in (("pause", cmd_pause, "refuse its calls until resumed"),
                              ("resume", cmd_resume, "let a paused app call again"),
                              ("remove", cmd_remove, "delete it and revoke its token")):
        p = sub.add_parser(name, help=words)
        p.add_argument("app_id")
        p.set_defaults(func=func)
