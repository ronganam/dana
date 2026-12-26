"""The SQLite database: connections and schema migrations.

Every module opens its connections with :func:`get_db_connection`. The schema
is owned by the migrations of core (``core/db/migrations/``) and of each addon
(``addons/<name>/migrations/``), numbered per addon; one explicit
:func:`migrate` call at startup (``main.py``) and in test setup brings a
database up to date. Importing a module never creates tables.

``schema_migrations (addon, version, name, applied_at)`` records what was
applied. A database made by Dana 9.0 (one sequence of migrations, at 33 or
34) is converted in place first (core/db/convert.py); an older one is refused
with :class:`SchemaError` (start Dana 9.0.0 on it once). Before migrations are
applied to an existing database, a consistent copy is written to
``snapshots/db-before-<addon>-<version>.sqlite3`` (core/db_snapshot.py).

Order and failures: core's migrations first, then each addon's after the
addons it ``needs`` (core/db/migrations, :func:`~core.db.migrations.plan`).
Each addon's pending migrations run in one transaction of their own. When one
of core's or an official addon's fails, everything of that addon is rolled
back and the error stops the start (it is a bug). When a site / installed
addon's fails, only that addon is rolled back; it is recorded in the result's
``failed`` (and so is every addon that needs it), the others go on, and the
loader does not load it (:func:`core.addons.loader.migrate`).
"""

import contextlib
import datetime
import logging
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Collection, Dict, Iterable, Iterator, List, Optional, Set, Tuple, Union

from core import addon_dirs, db_snapshot
from core.db import convert
from core.db.migrations import CORE, Migration, all_migrations, official_with_migrations, plan
from core.paths import DATABASE_PATH

logger = logging.getLogger(__name__)

# SQLite defaults to raising "database is locked" after 5s. A streaming agent run
# holds the write lock while the web UI and apps poll session state on the same
# file, so the default is too tight and shows up as spurious tool errors.
DB_BUSY_TIMEOUT_MS = int(os.getenv("DB_BUSY_TIMEOUT_MS", "30000"))

PathLike = Union[str, Path]


class SchemaError(RuntimeError):
    """The database cannot be migrated (older than Dana 9.0, or newer than this code)."""


class Migrated(List[str]):
    """What :func:`migrate` applied: the labels (``"core:0001_baseline"``), in
    order, and ``failed``: the site / installed addons whose migrations were
    not applied this time, name → why (rolled back, or they need one that was)."""

    def __init__(self, labels: Iterable[str] = (), failed: Optional[Dict[str, str]] = None) -> None:
        super().__init__(labels)
        self.failed: Dict[str, str] = dict(failed or {})


def get_db_connection(path: Optional[PathLike] = None) -> sqlite3.Connection:
    """A connection to the database (``DATABASE_PATH`` unless ``path`` is
    given): rows as :class:`sqlite3.Row`, foreign keys on, a generous busy
    timeout. Use it as a context manager to commit / roll back."""
    conn = sqlite3.connect(str(path or DATABASE_PATH), timeout=DB_BUSY_TIMEOUT_MS / 1000.0)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {DB_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


class _Idle(threading.local):
    """The connection a thread keeps open between two :func:`connection` blocks. Opening one is cheap, but the first
    statement on a new one reads and parses the whole schema (about 2 ms with every addon's tables), and a request
    makes dozens of small reads."""
    conn: Optional[sqlite3.Connection] = None
    key: Optional[Tuple[Any, ...]] = None

    def take(self, key: Optional[Tuple[Any, ...]]) -> Optional[sqlite3.Connection]:
        conn, mine, self.conn, self.key = self.conn, self.key, None, None
        if conn is not None and (key is None or mine != key):
            if mine is not None and mine[0] == os.getpid():  # (never close a parent process's connection in a fork)
                conn.close()
            return None
        return conn

    def __del__(self) -> None:  # the thread ended
        with contextlib.suppress(Exception):
            self.take(None)


_idle = _Idle()


def _file_key(path: str) -> Optional[Tuple[Any, ...]]:
    """Which file ``path`` is now: a kept connection is not used on a file that replaced it (a restore), in a fork,
    or with another busy timeout."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return os.getpid(), path, st.st_dev, st.st_ino, DB_BUSY_TIMEOUT_MS


@contextlib.contextmanager
def connection(path: Optional[PathLike] = None) -> Iterator[sqlite3.Connection]:
    """:func:`get_db_connection` for one block: committed (or rolled back on an error) like ``with conn:``, and
    given back when the block ends: do not use it, or a cursor of it, after the block.

    Each thread keeps one idle connection for its next block (:class:`_Idle`); a block inside another one gets its
    own. A block that failed, or changed how the connection works (``isolation_level``, ``row_factory``), has it
    closed instead.

    ``with get_db_connection() as conn:`` does not close the connection, and dropping the last reference does not
    either: every ``sqlite3.Connection`` is in a reference cycle (CPython keeps its statement cache as a
    ``functools.lru_cache`` wrapped around the connection itself), so it, its file descriptors and its memory wait
    for the cyclic garbage collector. A burst of requests that each open a few piles up descriptors, so every
    reader on a request's path uses this (tests/test_connector_door.py counts the descriptors)."""
    name = str(path or DATABASE_PATH)
    key = _file_key(name)
    conn = _idle.take(key) or get_db_connection(path)
    usual, fine = conn.isolation_level, False
    try:
        with conn:
            yield conn
        fine = not conn.in_transaction and conn.isolation_level == usual and conn.row_factory is sqlite3.Row
    finally:
        if fine and key is not None and _idle.conn is None and key == _file_key(name):
            _idle.conn, _idle.key = conn, key
        else:
            conn.close()


class ChangeWatch:
    """Tells whether anything was committed to the database since the last
    look, by this process or another one (``bin/dana`` in the same
    container): the in-memory copies of small tables read on every request
    (users and tokens, devices, connections, disabled addons) check it before
    each lookup and read their table again only then.

    A look reads the file change counter of the database header (bytes
    24-27, raised by every commit in SQLite's rollback-journal mode, the one
    Dana uses); in WAL mode, which does not raise it on commit, it asks
    ``PRAGMA data_version`` of a read-only connection of its own instead. The
    file being replaced (a restore, another path) counts as a change. A look
    costs a ``stat`` and a 28-byte read."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fd: Optional[int] = None
        self._conn: Optional[sqlite3.Connection] = None
        self._file: Optional[Tuple[str, int, int]] = None
        self._mark: Optional[Tuple[Any, ...]] = None

    def changed(self) -> bool:
        """True on the first look and whenever the database changed since the previous one."""
        path = str(DATABASE_PATH)
        with self._lock:
            try:
                st = os.stat(path)
                file = (path, st.st_dev, st.st_ino)
                if self._fd is None or self._file != file:
                    self._close_locked()
                    self._fd, self._file = os.open(path, os.O_RDONLY), file
                header = os.pread(self._fd, 28, 0)
            except OSError:
                self._close_locked()
                return True  # no database (yet): nothing to watch
            if len(header) < 28:
                mark: Tuple[Any, ...] = ("empty", st.st_size, st.st_mtime_ns)
            elif header[18] == 2:  # WAL: commits go to the -wal file, the header counter stays
                if self._conn is None:
                    self._conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False,
                                                 timeout=DB_BUSY_TIMEOUT_MS / 1000.0)
                mark = ("wal", self._conn.execute("PRAGMA data_version").fetchone()[0])
            else:
                mark = ("counter", header[24:28])
            changed = mark != self._mark
            self._mark = mark
            return changed

    def close(self) -> None:
        """Forget the database; the next look counts as a change."""
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
        if self._conn is not None:
            self._conn.close()
        self._fd, self._conn, self._file, self._mark = None, None, None, None


def _user_tables(conn: sqlite3.Connection) -> Set[str]:
    return {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}


def applied_migrations(path: Optional[PathLike] = None) -> List[Tuple[str, int]]:
    """(addon, version) of every migration recorded in ``schema_migrations``
    (empty when there is none, or it is still the old 9.0 table)."""
    conn = get_db_connection(path)
    try:
        if "schema_migrations" not in _user_tables(conn) or convert.is_old(conn):
            return []
        return [(r[0], r[1]) for r in conn.execute("SELECT addon, version FROM schema_migrations ORDER BY addon, version")]
    finally:
        conn.close()


def pending_migrations(path: Optional[PathLike] = None) -> List[Migration]:
    """The migrations :func:`migrate` would apply (every one on an unconverted 9.0 database but the baselines it marks)."""
    done = set(applied_migrations(path))
    if not done:
        conn = get_db_connection(path)
        try:
            old = "schema_migrations" in _user_tables(conn) and convert.is_old(conn)
        finally:
            conn.close()
        if old:
            done = {(a, 1) for a in [CORE, *official_with_migrations()]}
    return [m for _, ms in all_migrations() for m in ms if (m.addon, m.version) not in done]


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _snapshot(db_path: Path, what: str) -> None:
    target = db_snapshot.snapshot(db_path, f"{db_path.stem}-before-{what}{db_path.suffix}")
    logger.info(f"Database snapshot before migrating: {target}")


def _convert_old(conn: sqlite3.Connection, db_path: Path) -> None:
    """Convert a Dana 9.0 database (old single-numbered migrations) in place, after a snapshot.

    Raises:
        SchemaError: it is older than 9.0 (before migration 33), newer than 34,
            or one of the old migrations 1..33 is not recorded.
    """
    versions = convert.old_versions(conn)
    top = max(versions, default=0)
    if top > convert.LAST:
        raise SchemaError(f"The database at {db_path} has migrations this code does not know (up to {top}); "
                          "it was made by a newer version.")
    if top not in convert.CONVERTIBLE:
        raise SchemaError(f"The database at {db_path} is older than Dana 9.0 (migration {top}): upgrade with "
                          "Dana 9.0.0 first (start it once on this database), then this version.")
    gaps = convert.missing(conn)
    if gaps:
        raise SchemaError(f"The database at {db_path} is at migration {top} but has not recorded migration(s) "
                          f"{', '.join(map(str, gaps))} of Dana 9.0, so its schema is not the one this version "
                          "converts. Restore it from a backup made by Dana 9.0, or start Dana 9.0.0 on it once "
                          "so it applies them, then this version.")
    _snapshot(db_path, f"addons-from-{top:04d}")
    conn.execute("BEGIN IMMEDIATE")
    try:
        convert.convert(conn, official_with_migrations())
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    logger.info(f"Database converted to per-addon migrations (from version {top})")


def _apply(conn: sqlite3.Connection, ms: List[Migration]) -> None:
    """Apply ``ms`` (one addon's pending migrations) in one transaction; rolled back as a whole when one raises.

    A migration that rebuilds a table other tables reference (SQLite cannot
    change a constraint in place) sets ``FOREIGN_KEYS_OFF``: the whole
    transaction then runs with foreign keys off, as SQLite's table-rebuild
    procedure requires (the pragma only takes effect outside a transaction).
    """
    fk_off = any(getattr(m.module, "FOREIGN_KEYS_OFF", False) for m in ms)
    if fk_off:
        conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(convert.CREATE_TABLE.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1))
        for m in ms:
            m.module.up(conn)
            conn.execute("INSERT INTO schema_migrations (addon, version, name, applied_at) VALUES (?, ?, ?, ?)",
                         (m.addon, m.version, m.name, _now()))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        if fk_off:
            conn.execute("PRAGMA foreign_keys = ON")


def _error(e: BaseException) -> str:
    return f"{type(e).__name__}: {e}"


def migrate(path: Optional[PathLike] = None, *, skip: Collection[str] = ()) -> Migrated:
    """Bring the database up to date. Returns the labels of the migrations
    applied (``"core:0001_baseline"``, ``"tasks:0002_…"``), empty when it
    already was, with the site / installed addons that failed (``.failed``;
    see the module docstring). ``skip``: addons whose migrations are not run
    this time (the loader's failed addons: they do not load).

    Raises:
        SchemaError: the database predates Dana 9.0, or it has migrations of
            core or of an official addon that this code does not know.
        Exception: a migration of core or of an official addon failed (rolled back).
    """
    db_path = Path(path or DATABASE_PATH)
    the_plan = plan()
    failed: Dict[str, str] = dict(the_plan.failed)
    trusted = {CORE, *the_plan.official}
    conn = get_db_connection(db_path)
    conn.isolation_level = None  # explicit transactions below
    try:
        tables = _user_tables(conn)
        if tables and "schema_migrations" not in tables:
            raise SchemaError(f"The database at {db_path} is older than Dana 9.0 (it has no migrations): upgrade "
                              "with Dana 9.0.0 first (start it once on this database), then this version.")
        if "schema_migrations" in tables and convert.is_old(conn):
            _convert_old(conn, db_path)
        done: Set[Tuple[str, int]] = set()
        if "schema_migrations" in _user_tables(conn):
            done = {(r[0], r[1]) for r in conn.execute("SELECT addon, version FROM schema_migrations")}
        for addon, ms in the_plan.order:
            unknown = sorted(v for a, v in done if a == addon and v not in {m.version for m in ms})
            if not unknown:
                continue
            why = f"the database has migrations of {addon} this code does not know ({unknown})"
            if addon in trusted:
                raise SchemaError(f"The database at {db_path}: {why}; it was made by a newer version.")
            failed[addon] = f"{why}: the addon's folder is older than the database"
        pending = [(addon, [m for m in ms if (m.addon, m.version) not in done])
                   for addon, ms in the_plan.order]
        pending = [(addon, ms) for addon, ms in pending if ms]
        if not pending:
            return Migrated((), failed)
        if tables:
            first = pending[0][1][0]
            _snapshot(db_path, f"{first.addon}-{first.version:04d}")
        needs = {f.name: f.depends for f in addon_dirs.addon_folders()}
        applied: List[str] = []
        for addon, ms in pending:
            lost = [d for d in needs.get(addon, ()) if d in failed or d in skip]
            if addon in skip or addon in failed or lost:
                if lost and addon not in failed and addon not in skip:
                    failed[addon] = f"needs {', '.join(lost)}, which failed to load"
                continue
            try:
                _apply(conn, ms)
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as e:
                if addon in trusted:
                    raise
                logger.error(f"Database migrations of the addon {addon} failed and were rolled back; "
                             f"it will not load: {_error(e)}")
                failed[addon] = f"its database migration failed and was rolled back: {_error(e)}"
                continue
            for m in ms:
                logger.info(f"Applied database migration {m.label}")
                applied.append(m.label)
        return Migrated(applied, failed)
    finally:
        conn.close()
