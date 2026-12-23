"""The evals of proactive Dana with a real model: what is found in messages (addons/matters) and writing as the user
(addons/style). docs/development.md, "Evals of proactive Dana". Not a test: bin/test never runs it; it costs money.

    cd server
    .venv/bin/python tests/proactive_eval/run.py matters [--only 'hotel*'] [--runs 2] --out before.json
    .venv/bin/python tests/proactive_eval/run.py stories --out stories.json
    .venv/bin/python tests/proactive_eval/run.py style --cards cards.json --out style.json
    .venv/bin/python tests/proactive_eval/run.py lookups --out lookups.json

A process of its own on a temporary database with a clean environment (tests/testenv.py). Only the model providers' keys
are taken, from the environment or from ``--env-file`` (default: the ``server/.env`` of the main checkout), and only the
chosen provider's address can be reached. ``--limit`` (USD, default 1.50) counts over every run that names the same
``--spent`` file; at the limit no further call is made.
"""
import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent.parent
sys.path[:0] = [str(SERVER), str(SERVER / "tests"), str(HERE)]
os.chdir(SERVER)

import testenv  # noqa: E402  (first: clean env, temp DB removed at exit)
testenv.isolate("proactive_eval")
from dotenv import dotenv_values  # noqa: E402

KEYS = {"claude": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}


def main_env_file() -> Path:
    """``server/.env`` of the checkout this worktree belongs to."""
    done = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=SERVER, capture_output=True, text=True)
    return Path(done.stdout.strip() or SERVER).parent / "server" / ".env"


def arguments() -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="tests/proactive_eval/run.py")
    p.add_argument("part", choices=("matters", "stories", "style", "lookups"))
    p.add_argument("--only", default="*", help="a glob over ids")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--set", choices=("all", "tuning", "aside"), default="all", help="which samples run")
    p.add_argument("--show-aside", action="store_true", help="show the samples kept aside too, not only their totals")
    p.add_argument("--cards", default="", help="style: keep what was learned in this file, and use it when it is there")
    p.add_argument("--provider", choices=tuple(KEYS), default="", help="default: the first that has a key")
    p.add_argument("--fast", default="", help="another model for the fast profile")
    p.add_argument("--balanced", default="", help="another model for the balanced profile")
    p.add_argument("--limit", type=float, default=1.50)
    p.add_argument("--spent", default=str(Path.home() / ".cache" / "dana-proactive-eval" / "spent.json"))
    p.add_argument("--env-file", default="")
    p.add_argument("--out", default="")
    return p.parse_args()


def choose_provider(args: argparse.Namespace) -> str:
    """Take the model keys, and nothing else, from the environment or the env file; the provider to use ("": none)."""
    path = Path(args.env_file) if args.env_file else main_env_file()
    values = dotenv_values(path) if path.is_file() else {}
    found = {p: (os.environ.get(k) or values.get(k) or "").strip() for p, k in KEYS.items()}
    chosen = args.provider or next((p for p, v in found.items() if v), "")
    for p, k in KEYS.items():
        os.environ.pop(k, None)
        if p == chosen and found[p]:
            os.environ[k] = found[p]
    return chosen if found.get(chosen) else ""


if __name__ == "__main__":
    ARGS = arguments()
    CHOSEN = choose_provider(ARGS)
    if not CHOSEN:
        sys.exit("skipped: no model key in the environment or the env file")
    for name in [n for n in os.environ if n == "MODEL" or n.endswith("_MODEL") or n.startswith(("MODEL_", "EFFORT_"))]:
        del os.environ[name]
    os.environ["TIMEZONE"] = "Asia/Jerusalem"
    import runner  # noqa: E402  (after the environment: it loads the app)
    sys.exit(asyncio.run(runner.main(ARGS, CHOSEN)))
