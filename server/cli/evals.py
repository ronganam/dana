"""``bin/dana eval``: the agent evals (docs/development.md, "Evals";
tests/evals/runner.py).

    bin/dana eval --profile balanced              every case of tests/evals/*.yaml
    bin/dana eval --profile fast --cases 'home*'  the cases whose file or name matches
    bin/dana eval --examples                      also the household addons' examples=
    bin/dana eval --list                          the cases, nothing run

The cases run in their own process on a temporary database with made-up
people and fake services (tests/evals/run.py), against the real model of the
profile: the key comes from the environment (or server/.env), or from the
provider chosen in the app (read from this server's database, with that
provider's models as the catalog). Without a key the run is skipped (exit 0).
It costs what the turns cost; the report says how much.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, TextIO

from core import db, llm_provider

RUNNER = Path(__file__).resolve().parent.parent / "tests" / "evals" / "run.py"
PROFILES = ("fast", "balanced", "deep", "auto")


def _child_env() -> Dict[str, str]:
    """This environment, with the key and catalog of the provider chosen in the app when there is one."""
    chosen = None
    if Path(db.DATABASE_PATH).is_file():  # never create a database just to look
        try:
            llm_provider.apply()
            chosen = llm_provider.catalog()
        except Exception:  # an empty database, or no credentials key: env keys only
            chosen = None
    env = dict(os.environ)
    if chosen and not env.get("ASSISTANT_MODELS"):
        env["ASSISTANT_MODELS"] = json.dumps(chosen)
    return env


def run(args: argparse.Namespace, out: TextIO, _stdin: TextIO) -> int:
    argv = [sys.executable, str(RUNNER), "--profile", args.profile, "--cases", args.cases]
    if args.examples:
        argv.append("--examples")
    if args.list:
        argv.append("--list")
    if args.json:
        argv += ["--json", str(Path(args.json).resolve())]
    done = subprocess.run(argv, env=_child_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out.write(done.stdout)
    return done.returncode


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--profile", choices=PROFILES, default="balanced",
                        help="the model profile the turns use (default balanced)")
    parser.add_argument("--cases", default="*", help="a glob over case files and names (default every case)")
    parser.add_argument("--examples", action="store_true", help="also run the household addons' examples= as cases")
    parser.add_argument("--list", action="store_true", help="list the cases without running them")
    parser.add_argument("--json", default="", help="also write the results to this JSON file")
    parser.set_defaults(func=run, needs_db=False)
