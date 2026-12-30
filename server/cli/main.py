"""The ``bin/dana`` parser and entry point (docs/access.md, "Managing users";
docs/writing-an-addon.md).

    bin/dana users …      users, tokens, Telegram ids, shares (cli/users.py)
    bin/dana addons …     the server's addons and a user's connections (cli/addons.py)
    bin/dana backups …    make, list and restore backups (cli/backups.py)
    bin/dana connector …  connected apps: other apps' access over MCP (cli/connector.py)
    bin/dana history …    the kept model calls and deleted items (cli/history.py)
    bin/dana eval …       the agent evals on made-up scenarios (cli/evals.py)

Commands that touch the database refuse one that is not migrated (start the
server once first); ``backups restore`` replaces the database whatever its
state; ``addons new / install / remove / workers`` and the addon kit (``addons
check / test / dev / reference / publish``, cli/kit/) work on folders only, or
(``install --server``) on a running server through its API.
"""

import argparse
import logging
import sys
from typing import Optional, Sequence, TextIO

from core import db
from cli import addons as addons_cli
from cli import backups as backups_cli
from cli import connector as connector_cli
from cli import evals as evals_cli
from cli import history as history_cli
from cli import users as users_cli
from cli.users import CliError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bin/dana", description="Run a Dana server: its users and addons "
                                     "(on the server's database and folders).")
    sub = parser.add_subparsers(dest="area", required=True, metavar="area")
    users_cli.register(sub.add_parser("users", help="users, their tokens, Telegram ids and shares").add_subparsers(
        dest="command", required=True, metavar="command"))
    addons_cli.register(sub.add_parser("addons", help="the server's addons: list, new, check, test, dev, "
                                       "publish, install, workers, remove, disable, enable; a user's: show, connect, update, "
                                       "disconnect").add_subparsers(
        dest="command", required=True, metavar="command"))
    backups_cli.register(sub.add_parser("backups", help="backups of the server: create, list, restore").add_subparsers(
        dest="command", required=True, metavar="command"))
    connector_cli.register(sub.add_parser("connector", help="connected apps (other apps using Dana over MCP): list, "
                                          "add, pause, resume, remove").add_subparsers(
        dest="command", required=True, metavar="command"))
    history_cli.register(sub.add_parser("history", help="kept model calls and deleted items: stats, calls, items, "
                                        "forget").add_subparsers(
        dest="command", required=True, metavar="command"))
    evals_cli.register(sub.add_parser("eval", help="the agent evals: made-up scenarios through the real model "
                                      "(pass rate, steps, tokens, cost)"))
    return parser


def main(argv: Optional[Sequence[str]] = None, *, stdout: Optional[TextIO] = None,
         stdin: Optional[TextIO] = None, stderr: Optional[TextIO] = None) -> int:
    """Run one command; returns the exit status (0 done, 1 refused, 2 bad usage)."""
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    logging.basicConfig(level=logging.WARNING)
    args = build_parser().parse_args(argv)
    if getattr(args, "needs_db", True):
        pending = db.pending_migrations()
        if pending:
            print(f"error: the database at {db.DATABASE_PATH} is not up to date "
                  f"({len(pending)} migration(s) pending); start the server once first.", file=err)
            return 1
    try:
        status = args.func(args, out, stdin or sys.stdin)
    except CliError as e:
        print(f"error: {e}", file=err)
        return 1
    return status if isinstance(status, int) else 0
