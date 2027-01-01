"""SQL scoping lint: every statement on a table with a ``user_id`` column is scoped to a user, or says why not; core.addons.data.UserTable's per-user CRUD.

A user's rows are reached only through their ``user_id`` (docs/access.md,
"Security rules"; AGENTS.md "User context"). This test reads every SQL string
literal in ``server/`` (not migrations, not tests: core/db/convert.py is a
migration too) and finds the tables it names (``FROM`` / ``JOIN`` / ``INTO`` /
``UPDATE``). A statement naming a table that has a ``user_id`` column passes when:

- its text mentions ``user_id``; or
- it interpolates a scope clause: an f-string placeholder (or a ``.format``
  argument) that is a call of a scope helper, or a name assigned from one in the
  same function. A scope helper is a function named ``*_sql`` / ``*_where`` in
  ``server/`` whose own source mentions ``user_id`` (``visible_sql``,
  ``owned_sql``, ``calls_sql``…); or
- its line, a line it spans, or the line before it carries ``# scoped: <reason>``
  (by id after an access check, a server-wide retention job, an owner join…).

A failure lists ``file:line`` and the tables: scope the statement, or add the
comment with the real reason.
Run: bin/test test_sql_scoping
"""

import ast
import re
import sqlite3
from pathlib import Path
from typing import Dict, Iterator, List, Set, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
DB_PATH = testenv.isolate("sql_scoping_test")

from core import db, users  # noqa: E402
from core.addons.data import UserTable  # noqa: E402

SERVER = testenv.SERVER
SKIP_DIRS = {"tests", "migrations", ".venv", ".cache", "node_modules", "__pycache__", "scratch", "static"}
SKIP_FILES = {"core/db/convert.py"}
TABLE_REF = re.compile(r'\b(?:FROM|JOIN|INTO|UPDATE)\s+"?([A-Za-z_]\w*)')
COMMENT = re.compile(r"#\s*scoped:\s*\S")
HELPER = re.compile(r"\w*_(?:sql|where)$")

failures = 0


def check(name: str, cond: bool, detail: object = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"\n{detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


def scoped_tables() -> Set[str]:
    """Tables (core's and every addon's) that have a ``user_id`` column."""
    db.migrate()
    conn = sqlite3.connect(DB_PATH)
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {t for t in names if any(c[1] == "user_id" for c in conn.execute(f'PRAGMA table_info("{t}")'))}
    finally:
        conn.close()


def sources() -> Iterator[Tuple[str, str]]:
    """(path relative to server/, text) of every Python file the lint reads."""
    for path in sorted(SERVER.rglob("*.py")):
        rel = path.relative_to(SERVER)
        if set(rel.parts[:-1]) & SKIP_DIRS or rel.name.startswith("test_") or rel.as_posix() in SKIP_FILES:
            continue
        yield rel.as_posix(), path.read_text()


def scope_helpers(trees: Dict[str, Tuple[ast.Module, str]]) -> Set[str]:
    """Names of the functions that build a user scope clause: with ``user_id`` in it, or out of another one's."""
    builders = [(node, ast.get_source_segment(text, node) or "") for tree, text in trees.values() for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and HELPER.fullmatch(node.name)]
    found = {node.name for node, text in builders if "user_id" in text}
    while more := {node.name for node, _ in builders if node.name not in found
                   and any(isinstance(r, ast.Return) and r.value is not None
                           and _uses_scope([r.value], _scope_names(node, found), found) for r in ast.walk(node))}:
        found |= more
    return found


def _called(node: ast.AST) -> str:
    """The function name a call node calls ("" for anything else)."""
    if isinstance(node, ast.Call):
        f = node.func
        return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
    return ""


def _scope_names(func: ast.AST, helpers: Set[str]) -> Set[str]:
    """Names a function assigns from a scope helper call (``where, args = visible_sql(user)``)."""
    out: Set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Assign) and _called(node.value) in helpers:
            for target in node.targets:
                for n in ast.walk(target):
                    if isinstance(n, ast.Name):
                        out.add(n.id)
    return out


def _uses_scope(exprs: List[ast.AST], names: Set[str], helpers: Set[str]) -> bool:
    for expr in exprs:
        for n in ast.walk(expr):
            if (isinstance(n, ast.Name) and n.id in names) or _called(n) in helpers:
                return True
    return False


def violations(rel: str, tree: ast.Module, text: str, tables: Set[str], helpers: Set[str]) -> List[str]:
    lines = text.splitlines()
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    formatted: Dict[int, List[ast.AST]] = {}  # literal node id -> .format() arguments
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "format":
            formatted[id(n.func.value)] = [*n.args, *(k.value for k in n.keywords)]
    inner = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            sql = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
            exprs = [v.value for v in node.values if isinstance(v, ast.FormattedValue)]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inner:
            sql, exprs = node.value, []
        else:
            continue
        named = sorted({t for t in TABLE_REF.findall(sql) if t in tables})
        if not named or "user_id" in sql:
            continue
        exprs = exprs + formatted.get(id(node), [])
        enclosing = [f for f in funcs if f.lineno <= node.lineno <= (f.end_lineno or f.lineno)]
        names = _scope_names(min(enclosing, key=lambda f: (f.end_lineno or 0) - f.lineno), helpers) if enclosing else set()
        if _uses_scope(exprs, names, helpers):
            continue
        span = lines[max(0, node.lineno - 2):node.end_lineno or node.lineno]
        if any(COMMENT.search(line) for line in span):
            continue
        out.append(f"  {rel}:{node.lineno}  {', '.join(named)}: {' '.join(sql.split())[:90]}")
    return out


tables = scoped_tables()
check("the schema has user-scoped tables to check", {"tasks", "notifications", "connections"} <= tables, tables)
trees = {rel: (ast.parse(text), text) for rel, text in sources()}
helpers = scope_helpers(trees)
check("scope helpers found (visible_sql, owned_sql…)", {"visible_sql", "owned_sql"} <= helpers, helpers)
PROBE = (
    "def bad(conn):\n"
    "    conn.execute('SELECT * FROM tasks WHERE id = ?', ('1',))\n"
    "def ok_uid(conn):\n"
    "    conn.execute('SELECT * FROM tasks WHERE id = ? AND user_id = ?', ('1', 'u1'))\n"
    "def ok_helper(conn, user):\n"
    "    where, args = visible_sql(user, 'tasks')\n"
    "    conn.execute(f'SELECT * FROM tasks WHERE {where}', args)\n"
    "def ok_comment(conn):\n"
    "    # scoped: verified above\n"
    "    conn.execute('DELETE FROM tasks WHERE id = ?', ('1',))\n")
hits = violations("probe.py", ast.parse(PROBE), PROBE, tables, helpers)
check("the lint flags an unscoped statement and passes user_id, a scope helper or '# scoped:'",
      len(hits) == 1 and "probe.py:2 " in hits[0], hits)
found = [v for rel, (tree, text) in trees.items() for v in violations(rel, tree, text, tables, helpers)]
check(f"every SQL statement on a user-scoped table is scoped or says why (# scoped: <reason>): "
      f"{len(found)} not", not found, "\n".join(found))



def test_user_table() -> None:
    users.bootstrap()
    u1 = users.first_admin()
    u2 = users.create("Maya")
    assert u1 is not None

    with db.get_db_connection() as conn:
        conn.execute("CREATE TABLE _ut_demo (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, title TEXT NOT NULL, done INTEGER DEFAULT 0)")
        conn.commit()

    tbl = UserTable("_ut_demo")
    check("UserTable: insert returns id", tbl.insert(u1, {"id": "a1", "title": "First"}) == "a1")
    tbl.insert(u1, {"id": "a2", "title": "Second", "done": 1})
    tbl.insert(u2, {"id": "b1", "title": "Maya item"})

    check("UserTable: get returns own row and hides other user's row",
          (tbl.get(u1, "a1") or {}).get("title") == "First"
          and tbl.get(u1, "b1") is None
          and tbl.get(u2, "a1") is None)
    check("UserTable: exists scoped per user",
          tbl.exists(u1, "a1") and not tbl.exists(u1, "b1") and tbl.exists(u2, "b1"))
    check("UserTable: list with where/order/limit scoped per user",
          [r["id"] for r in tbl.list(u1, order="id")] == ["a1", "a2"]
          and [r["id"] for r in tbl.list(u1, where="done = ?", params=(0,))] == ["a1"]
          and len(tbl.list(u1, limit=1)) == 1
          and [r["id"] for r in tbl.list(u2)] == ["b1"])
    check("UserTable: count scoped per user",
          tbl.count(u1) == 2 and tbl.count(u1, where="done = 1") == 1 and tbl.count(u2) == 1)
    check("UserTable: update modifies own row only",
          tbl.update(u1, "a1", {"done": 1}) is True
          and tbl.update(u1, "b1", {"done": 1}) is False
          and (tbl.get(u2, "b1") or {}).get("done") == 0)
    check("UserTable: delete removes own row only",
          tbl.delete(u1, "b1") is False
          and tbl.exists(u2, "b1") is True
          and tbl.delete(u1, "a2") is True
          and tbl.exists(u1, "a2") is False)
    check("UserTable: delete_where removes only user's matching rows",
          tbl.delete_where(u1) == 1 and tbl.count(u1) == 0 and tbl.count(u2) == 1)

    bad_ident = False
    try:
        UserTable("bad; DROP TABLE users")
    except ValueError:
        bad_ident = True
    check("UserTable: rejects non-identifier table name", bad_ident)

    bad_user_update = False
    try:
        tbl.update(u2, "b1", {"user_id": u1.id})
    except ValueError:
        bad_user_update = True
    check("UserTable: refuses changing user_id in update", bad_user_update)

    with db.get_db_connection() as conn:
        conn.execute("DROP TABLE _ut_demo")
        conn.commit()



test_user_table()
print(f"\n{'All checks passed' if not failures else f'{failures} check(s) failed'}")
raise SystemExit(1 if failures else 0)
