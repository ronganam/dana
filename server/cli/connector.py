"""``bin/dana connector …``: connected apps, other apps' access to Dana over MCP
(server/docs/connector.md).

Works on the database directly, as ``bin/dana users`` does; the running server sees a
change on its next lookup. Commands (``bin/dana connector <command> --help`` for each)::

    connector list                                    every user's apps: kind, add-ons, level, state, end date,
                                                      last use; whether all are paused, and whether
                                                      cloud apps can be made (else why)
    connector add USER NAME --addons a,b [--level read|act] [--allowed t1,t2] [--cloud] [--expires DATE]
                                                      prints the app's token once (and, for a cloud app, the
                                                      address Claude is given)
    connector pause APP_ID | --all                    its calls are refused (401) until resumed; --all: every
                                                      connected app (the switch; the public door answers 404)
    connector resume APP_ID | --all
    connector remove APP_ID                           deletes it and revokes its token

``USER`` is a user id or name (as for ``bin/dana users``). An app's add-ons are those of
its user's add-ons that have tools for connected apps (``bin/dana connector list`` names
them). A ``--cloud`` app is served only on the connector listener (it can be made only when
that is configured), reads only unless ``--level act`` (refused while ``CONNECTOR_CLOUD_ACTS`` is off, the
default: apps over the internet only read), ends after 90 days unless
``--expires`` says otherwise (at most 180), and may have ``--allowed`` tools (run without asking)
only while ``CONNECTOR_CLOUD_ACTS`` is on, under a local app's rules. ``--allowed`` names connector
tools (e.g. ``control_home_device``); later changes and end dates are set on the Connected apps
page or with ``PATCH /api/connector/apps/{id}``.
"""

from __future__ import annotations

import argparse
from typing import Any, TextIO

import addons  # noqa: F401 — first: registers every addon (and their connector tools)
from core import users
from core.auth import MCP_PATH
from core.connector import apps, catalog, held, limits, network, state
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
    if state.paused():
        print("All connected apps are paused (bin/dana connector resume --all).", file=out)
    found = apps.list_all()
    for app in found:
        owner = users.get(app.user_id)
        shown = "expired" if app.expired() else app.state
        ends = f"ends {app.expires_at[:10]}" if app.expires_at else "no end date"
        level = app.level if app.level == app.own_level else f"{app.level} (chosen: {app.own_level})"
        allowed = ", ".join(app.allowed) or "none"
        if app.own_allowed != app.allowed:
            allowed += f" (chosen: {', '.join(app.own_allowed)})"
        print(f"{app.id}  {owner.name if owner else app.user_id}  {app.name!r}  {app.kind}  {level}  {shown}  "
              f"{ends}  add-ons: {', '.join(app.addons) or 'none'}  allowed: {allowed}  "
              f"last used {(app.last_used_at or 'never')[:19]}{f' from {app.last_client}' if app.last_client else ''}",
              file=out)
    if not found:
        print("No connected apps.", file=out)
    why = network.unavailable()
    print(f"Cloud apps: {why}" if why else f"Cloud apps: served at {network.public_url()}", file=out)
    print("Cloud apps may act (CONNECTOR_CLOUD_ACTS is on)." if apps.cloud_acts()
          else "Cloud apps only read (CONNECTOR_CLOUD_ACTS is off).", file=out)
    for u in users.list_users():
        offered = [c["addon"] for c in catalog.choices(u)]
        print(f"{u.name}: add-ons an app may see: {', '.join(offered) or 'none'}", file=out)


def cmd_add(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    user = find_user(args.user)
    picked = [a.strip() for a in (args.addons or "").split(",") if a.strip()]
    allowed = [a.strip() for a in (args.allowed or "").split(",") if a.strip()]
    kind = apps.CLOUD if args.cloud else apps.LOCAL
    try:
        token, app = apps.create(user, args.name, picked, level=args.level, allowed=allowed, kind=kind,
                                 expires_at=args.expires)
    except Invalid as e:
        raise CliError(f"{e.field}: {e.detail}") from e
    ends = f", ends {app.expires_at[:10]}" if app.expires_at else ""
    without = f", runs without asking: {', '.join(app.allowed)}" if app.allowed else ""
    print(f"Connected app {app.id} ({app.name!r}, {app.kind}, {app.level}{ends}) for {user.name}, add-ons: "
          f"{', '.join(app.addons) or 'none'}{without}. Its token:", file=out)
    print(token, file=out)
    where = network.public_url() if app.kind == apps.CLOUD else MCP_PATH
    print(f"It is shown only now; it is stored hashed. Send it as 'Authorization: Bearer <token>' to {where}. "
          f"Remove the app with: bin/dana connector remove {app.id}", file=out)


def _set_state(args: argparse.Namespace, out: TextIO, wanted: str) -> None:
    if args.all == bool(args.app_id):
        raise CliError("Name one app (its id from bin/dana connector list) or --all.")
    if args.all:
        state.set_paused(wanted == "paused")
        print("Every connected app is paused (a running server sees it within a second): the public door answers "
              "404 and /mcp refuses them, until "
              "bin/dana connector resume --all." if wanted == "paused" else
              "Connected apps are on again (each one paused on its own stays paused).", file=out)
        return
    app = _app(args.app_id)
    apps.update(_owner(app), app, state=wanted)
    print(f"Connected app {app.id} ({app.name!r}) is {'paused' if wanted == 'paused' else 'on'}.", file=out)


def cmd_pause(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    _set_state(args, out, "paused")


def cmd_resume(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    _set_state(args, out, "on")


def cmd_remove(args: argparse.Namespace, out: TextIO, stdin: TextIO) -> None:
    app = _app(args.app_id)
    owner = _owner(app)
    held.close_app(owner, app)
    apps.remove(owner, app)
    limits.forget(app.id)
    print(f"Removed connected app {app.id} ({app.name!r}); its token no longer works.", file=out)


def register(sub: Any) -> None:
    """Add the ``connector`` commands to ``sub`` (the ``bin/dana connector`` sub-parsers)."""
    p = sub.add_parser("list", help="every user's connected apps, and the add-ons each user may give one")
    p.set_defaults(func=cmd_list)
    p = sub.add_parser("add", help="make a connected app (its token is printed once)")
    p.add_argument("user")
    p.add_argument("name", help="what the app is, e.g. 'Claude Code on the laptop'")
    p.add_argument("--addons", required=True, help="comma-separated add-ons it may see, e.g. tasks,money")
    p.add_argument("--level", choices=list(catalog.LEVELS), default=None,
                   help="read: read tools only; act: changes too, under the approval rules; full: acts like Dana, "
                        "only what Dana would ask you about asks first (default: act for a local app, read for a "
                        "cloud one)")
    p.add_argument("--allowed", default=None,
                   help="comma-separated connector tools it may run without asking (level act; a cloud app only "
                        "while CONNECTOR_CLOUD_ACTS is on)")
    p.add_argument("--cloud", action="store_true",
                   help="served only on the connector listener, for Claude's apps (needs CONNECTOR_SOCKET or "
                        "CONNECTOR_PORT)")
    p.add_argument("--expires", default=None, help="its end date (YYYY-MM-DD); a cloud app's default is 90 days, "
                                                   "at most 180")
    p.set_defaults(func=cmd_add)
    for name, func, words in (("pause", cmd_pause, "refuse its calls until resumed (--all: every app)"),
                              ("resume", cmd_resume, "let a paused app call again (--all: undo pause --all)")):
        p = sub.add_parser(name, help=words)
        p.add_argument("app_id", nargs="?", default="")
        p.add_argument("--all", action="store_true", help="every connected app, server-wide")
        p.set_defaults(func=func)
    p = sub.add_parser("remove", help="delete it and revoke its token")
    p.add_argument("app_id")
    p.set_defaults(func=cmd_remove)
