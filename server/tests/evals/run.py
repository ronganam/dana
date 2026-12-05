"""The process ``bin/dana eval`` starts (cli/evals.py): a temporary database
and a clean environment (tests/testenv.py: no real Home Assistant, WAHA,
Google or Telegram values), the model keys it was given, then
:func:`runner.main` (docs/development.md, "Evals"). Not a test: bin/test
never runs it."""

import asyncio
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent), str(HERE.parent), str(HERE)]

import testenv  # noqa: E402  (first: clean env, temp DB removed at exit)
testenv.isolate("evals")
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fakes' credentials

from core import db, users  # noqa: E402

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

import runner  # noqa: E402  (after the addons: it declares the eval's own mailbox addon)

if __name__ == "__main__":
    sys.exit(asyncio.run(runner.main(sys.argv[1:])))
