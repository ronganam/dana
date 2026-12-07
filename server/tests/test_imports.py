"""Import smoke test — every module under core/, addons/ and cli/ imports and its annotations resolve; import order does not matter.

`main.py` imports modules lazily inside `main()`, so a bad name in a type
annotation (e.g. `List` missing from a `typing` import) does not surface until
the pod starts, where it kills the process with a NameError at import time.

Each check runs in a fork of this process, which has imported the heavy
third-party libraries (LiteLLM, aiogram, Telethon…) but none of the app's
modules; a preloaded library binds no name in an app module, so a missing
import fails exactly as in a fresh interpreter.

- By default one fork imports every module in turn (a module that cannot be
  imported at all, or whose annotations name something missing, fails), and each
  pair of :data:`ORDER_PAIRS` is imported in that order in its own fork.
- The full tier (``bin/test --full``, DANA_FULL_TESTS=1; CI) imports each module in
  its own fork as well, which also catches a module that imports only because
  another one was imported before it.

Without ``os.fork`` every check is its own subprocess (slower).
"""

import json
import os
import pathlib
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import testenv  # clean env (no .env, no addon values) + a temp dir removed at exit

testenv.isolate("imports_test")


def _modules() -> list[str]:
    """Every module under core/, addons/ and cli/ (packages included), found on disk."""
    root = testenv.SERVER
    names = []
    for top in ("core", "addons", "cli"):
        for path in sorted((root / top).rglob("*.py")):
            rel = path.relative_to(root).parts
            if "tests" in rel or "template" in rel:  # test scripts (addons/<name>/tests/), the scaffold's template
                continue
            if top == "addons" and len(rel) > 2 and rel[2] == "worker":  # an addon's sidecar (not Python modules)
                continue
            parts = path.relative_to(root).with_suffix("").parts
            names.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return names


CHECKS = _modules()

# Import order must not matter: each pair is imported in that order in a fresh
# interpreter (the sharing helper used to raise a circular import when it was
# imported before the addons package; it now lives in the framework).
ORDER_PAIRS = [
    ("core.addons", "core.users"),
    ("core.users", "core.addons"),
    ("core.addons.registry", "core.server"),
    ("core.addons.sharing", "addons"),
    ("addons", "core.addons.sharing"),
    ("core.addons.store", "core.addons.sharing"),
    ("core.addons.addresses", "addons"),
    ("core.sharing_api", "core.server"),
    ("core.debug_env", "core.server"),
    ("core.outbound", "addons.knowledge.media"),
    ("addons.whatsapp.accounts", "addons"),
    ("addons.shopping.lists", "addons.shopping.tools"),
    ("addons.shopping.journal", "addons.shopping.lists"),
    ("addons.shopping.api", "core.server"),
    ("addons.tasks.api", "core.server"),
    ("addons.phone.calls.api", "addons.phone.api"),
    ("addons.phone.notifications.api", "core.server"),
    ("core.assistant_api", "core.sessions_api"),
]

# Force every annotation to be resolved after import.
#
# Python 3.14 (PEP 649) evaluates annotations only when something asks for them,
# so a name missing from a `typing` import imports cleanly and then fails the
# first time a tool schema, pydantic or get_type_hints() reads that annotation —
# in the pod, at an unlucky moment. Calling get_type_hints() on everything here
# makes that failure happen in the test instead.
RESOLVE_FN = """
import importlib, inspect, typing
def resolve(module):
  mod = importlib.import_module(module)
  bad = []
  for name, obj in list(vars(mod).items()):
      targets = []
      if inspect.isfunction(obj) and obj.__module__ == mod.__name__:
          targets.append(obj)
      elif inspect.isclass(obj) and obj.__module__ == mod.__name__:
          targets.append(obj)
          targets.extend(m for m in vars(obj).values()
                         if inspect.isfunction(m))
      for t in targets:
          try:
              typing.get_type_hints(t)
          except Exception as e:
              bad.append('%s:%s -> %s: %s' % (mod.__name__,
                                             getattr(t, '__qualname__', t),
                                             type(e).__name__, e))
  return bad
"""

PRELOAD = ("litellm", "aiogram", "aiogram.types", "telethon", "aiohttp", "httpx", "pydantic",
           "googleapiclient.discovery", "google.oauth2.credentials", "cryptography.fernet")


def _workers() -> int:
    """A quarter of the CPUs (bin/test runs other scripts beside this one), fewer when memory is short."""
    try:
        available_mb = int(re.search(r"MemAvailable:\s+(\d+)", pathlib.Path("/proc/meminfo").read_text()).group(1)) // 1024
    except (OSError, AttributeError):
        available_mb = 8192
    return max(2, min((os.cpu_count() or 4) // 4, available_mb // 800))


def _error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _child(kind: str, names: list[str]) -> dict[str, str | None]:
    """In a fork: run one check; label → error (None: passed)."""
    scope: dict = {}
    exec(RESOLVE_FN, scope)
    resolve = scope["resolve"]
    if kind == "order":
        try:
            for m in names:
                __import__(m)
            return {"order: " + " then ".join(names): None}
        except BaseException as e:
            return {"order: " + " then ".join(names): _error(e)}
    out: dict[str, str | None] = {}
    for m in names:                      # kind "modules": each in turn, in this one process
        try:
            bad = resolve(m)
            out[m] = bad[-1] if bad else None
        except BaseException as e:
            out[m] = _error(e)
    return out


def _forked(jobs: list[tuple[str, list[str]]]) -> dict[str, str | None]:
    """Each job ([kind, names]) in its own fork of this process, a few at a time."""
    import importlib
    for lib in PRELOAD:
        try:
            importlib.import_module(lib)
        except Exception:
            pass  # not installed: the check that needs it fails as it would have
    found: dict[str, str | None] = {}
    running: dict[int, tuple[list[str], str]] = {}
    pending = list(enumerate(jobs))
    while pending or running:
        while pending and len(running) < _workers():
            i, (kind, names) = pending.pop(0)
            out = testenv.scratch_path(f"imports_{i}.json")
            pid = os.fork()
            if pid == 0:
                code = 0
                try:
                    os.environ["DATABASE_PATH"] = testenv.scratch_path(f"smoke_{i}.sqlite3")
                    pathlib.Path(out).write_text(json.dumps(_child(kind, names)))
                except BaseException:
                    code = 1
                os._exit(code)
            running[pid] = (names if kind == "modules" else ["order: " + " then ".join(names)], out)
        pid, status = os.wait()
        labels, out = running.pop(pid)
        try:
            found.update(json.loads(pathlib.Path(out).read_text()))
        except (OSError, ValueError):
            found.update({label: f"child died (status {status})" for label in labels})
    return found


def _check_module(module: str) -> tuple[str, str | None]:
    """Without os.fork: one module in a fresh interpreter."""
    code = RESOLVE_FN + "\nimport sys\nbad = resolve(sys.argv[1])\nprint(bad[-1] if bad else 'OK')"
    proc = subprocess.run([sys.executable, "-B", "-c", code, module], capture_output=True, text=True,
                          env={**os.environ, "DATABASE_PATH": testenv.scratch_path(f"smoke_{module}.sqlite3")})
    lines = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()]
    return module, None if proc.returncode == 0 and lines[-1:] == ["OK"] else (lines[-1] if lines else "no output")


def _check_order(pair: tuple[str, str]) -> tuple[str, str | None]:
    first, second = pair
    proc = subprocess.run([sys.executable, "-B", "-c", f"import {first}; import {second}; print('OK')"],
                          capture_output=True, text=True,
                          env={**os.environ, "DATABASE_PATH": testenv.scratch_path(f"smoke_{first}_{second}.sqlite3")})
    lines = [ln for ln in (proc.stderr or proc.stdout).splitlines() if ln.strip()]
    return f"order: {first} then {second}", None if proc.returncode == 0 and "OK" in proc.stdout else (
        lines[-1] if lines else "no output")


labels = CHECKS + [f"order: {a} then {b}" for a, b in ORDER_PAIRS]
if hasattr(os, "fork"):
    jobs = [("modules", [m]) for m in CHECKS] if testenv.FULL else [("modules", CHECKS)]
    found = _forked(jobs + [("order", [a, b]) for a, b in ORDER_PAIRS])
    results = [(label, found.get(label, "not checked")) for label in labels]
else:  # each check its own interpreter, side by side
    with ThreadPoolExecutor(max_workers=_workers()) as pool:
        results = list(pool.map(_check_module, CHECKS)) + list(pool.map(_check_order, ORDER_PAIRS))

failures = [(name, error) for name, error in results if error is not None]
for name, error in results:
    print(f"[PASS] {name}" if error is None else f"[FAIL] {name}: {error}")

print()
if failures:
    print(f"{len(failures)}/{len(results)} checks failed")
    for module, err in failures:
        print(f"  - {module}: {err}")
    sys.exit(1)

print(f"All {len(CHECKS)} modules import cleanly{' (each alone)' if testenv.FULL else ''}; "
      f"{len(ORDER_PAIRS)} import orders work")
