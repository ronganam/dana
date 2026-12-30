"""``bin/dana history``: the kept model calls and deleted items (core/model_history.py, docs/history.md).

    bin/dana history stats                                         size, calls and items per month
    bin/dana history calls --purpose notification_triage --since 2026-12-01 > calls.jsonl
    bin/dana history calls --ref notification:abc                  everything asked about one item
    bin/dana history items notification > notifications.jsonl      notifications past their retention
    bin/dana history forget USER --session ID | --ref REF | --everything

``calls`` and ``items`` print one JSON object per line.
"""

import argparse
import datetime
import json
from typing import Any, Iterable, Optional, TextIO

from core import clock, model_history, users
from cli.users import CliError


def _day(text: str) -> float:
    try:
        return datetime.datetime.combine(datetime.date.fromisoformat(text), datetime.time(), clock.now().tzinfo).timestamp()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a day (YYYY-MM-DD)") from None


def _user(name: str) -> Optional[str]:
    if not name:
        return None
    found = [u for u in users.list_users() if name in (u.id, u.name)]
    if len(found) != 1:
        raise CliError(f"{'No' if not found else 'More than one'} user {name!r}")
    return found[0].id


def _print(rows: Iterable[Any], out: TextIO) -> None:
    for row in rows:
        # a lone surrogate cannot be printed: escaped like the rest of such a line
        line = json.dumps(row, ensure_ascii=False)
        out.write((line if line.isascii() or _printable(line) else json.dumps(row)) + "\n")


def _printable(line: str) -> bool:
    try:
        line.encode()
    except UnicodeEncodeError:
        return False
    return True


def _stats(_args: argparse.Namespace, out: TextIO, _stdin: TextIO) -> int:
    months = model_history.stats()
    print(f"On, months older than {model_history.DAYS} days are deleted." if model_history.enabled()
          else "Off (HISTORY_DAYS is not set): nothing new is kept.", file=out)
    for m in months:
        print(f"\n{m['month']}  {m['bytes'] / 1e6:.1f} MB", file=out)
        for name, n in [*m["calls"].items(), *((f"{k} (items)", n) for k, n in m["items"].items())]:
            print(f"  {n:7}  {name}", file=out)
    return 0


def _calls(args: argparse.Namespace, out: TextIO, _stdin: TextIO) -> int:
    _print(model_history.calls(user_id=_user(args.user), purpose=args.purpose, ref=args.ref, session=args.session,
                         since=args.since, until=args.until), out)
    return 0


def _items(args: argparse.Namespace, out: TextIO, _stdin: TextIO) -> int:
    _print(model_history.items(args.kind, user_id=_user(args.user)), out)
    return 0


def _forget(args: argparse.Namespace, out: TextIO, _stdin: TextIO) -> int:
    if args.everything == bool(args.ref or args.session):
        raise CliError("Say what to forget: --ref, --session, or --everything")
    # The id of a user who was removed is taken as it is.
    user_id = args.user if not any(args.user in (u.id, u.name) for u in users.list_users()) else _user(args.user)
    n = model_history.forget(user_id or "") if args.everything else model_history.forget(
        user_id or "", refs=[args.ref] if args.ref else None, session=args.session)
    print(f"Forgot {n} row(s).", file=out)
    return 0


def register(commands: Any) -> None:
    commands.add_parser("stats", help="size, calls and items per month").set_defaults(func=_stats)
    p = commands.add_parser("calls", help="the kept model calls, as JSON lines")
    p.add_argument("--purpose")
    p.add_argument("--ref", help="what the call was for, e.g. notification:<id>")
    p.add_argument("--session", help="the conversation it was made for")
    p.add_argument("--since", type=_day, help="from this day (YYYY-MM-DD)")
    p.add_argument("--until", type=_day, help="before this day (YYYY-MM-DD)")
    p.add_argument("--user", default="", help="one user's (id or name)")
    p.set_defaults(func=_calls)
    p = commands.add_parser("items", help="deleted items as they last were, as JSON lines")
    p.add_argument("kind", help="e.g. notification")
    p.add_argument("--user", default="", help="one user's (id or name)")
    p.set_defaults(func=_items)
    p = commands.add_parser("forget", help="delete what is kept of a user")
    p.add_argument("user", help="id or name")
    p.add_argument("--ref")
    p.add_argument("--session")
    p.add_argument("--everything", action="store_true")
    p.set_defaults(func=_forget)
