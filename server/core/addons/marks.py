"""A connected app's words in an add-on's own tables (docs/writing-an-addon.md, "Text a connected app writes";
docs/connector.md, "Whose words").

Every tool that writes (a change or more) says in ``@addon.tool(stores=...)`` (or its ``Connector(stores=...)``) which
of its arguments are free text and where that text is stored (``{"name": "showcase_plants.name"}``; ``""`` kept
nowhere; ``"untrusted"`` read back as others' words), or that it stores none (``stores={}``). An argument it does
not list counts as text kept where no mark follows it, unless its schema makes it no free text (an enum, a format
``core.addons.shapes`` checks) or its key names an id, a kind or a time (:func:`unlisted`). In a turn holding
others' or an app's words, a call keeping text where no mark follows (:func:`unmarked_texts`) asks first
(``registry.needs_confirmation``). The framework then does the rest wherever it can:

- **Marking**: a :class:`~core.addons.data.UserTable` over a declared table records, per row and text column,
  which connected app wrote it (:func:`write`, table ``addon_text_marks``, core migration ``m0022``): the same
  rule as the official add-ons' own marks (``core.authorship.writes``: the app whose work it is, or an app whose
  words Dana's agent read in that turn). Its rows come back with ``app_text`` / ``written_by_app`` when an app
  wrote any of their text, so ``core.addons.framed(row, column, what)`` frames them.
- **Framing**: the add-on's prompt section, its context hooks and its tools' results pass through
  :func:`frame_unmarked`: text holding a value an app wrote, outside any frame, is framed whole as that app's
  words (so the turn that reads it is untrusted).
- **Not offered**: a marked write tool that declares nothing is not offered to connected apps (one log line at
  load, a problem on the Addons page and in ``bin/dana addons check``). It still loads, and Dana's own agent
  uses it as before.
"""

from __future__ import annotations

import contextlib
import contextvars
import datetime
import logging
import re
import sqlite3
import threading
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Set, Tuple

logger = logging.getLogger(__name__)

TABLE = "addon_text_marks"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_logged: Set[str] = set()
_lock = threading.Lock()
_version: Dict[str, int] = {}
_cache: Dict[Tuple[str, str], Tuple[int, List[Tuple[str, str]]]] = {}


# A place outside Dana's tables that every tool reading it back returns as others' words (``untrusted_result``:
# an email draft, a file in a chat): ``stores={"body": "untrusted"}``.
UNTRUSTED = "untrusted"


def parse_stores(tool_name: str, stores: Any) -> Dict[str, List[Tuple[str, str]]]:
    """``stores=`` (of ``@addon.tool`` or ``Connector``) as ``{argument: [(table, column), ...]}`` (``untrusted``:
    ``(UNTRUSTED, "")``).

    Raises:
        ValueError: not a mapping of argument names to ``"table.column"`` places (several separated by commas;
            ``""``: the argument is free text kept nowhere; ``"untrusted"``: kept where it is read back as
            others' words).
    """
    if not isinstance(stores, Mapping):
        raise ValueError(f"Tool {tool_name!r}: stores maps each free-text argument to where it is stored "
                         "(\"table.column\"), or is {} when the tool stores no free text")
    out: Dict[str, List[Tuple[str, str]]] = {}
    for arg, where in stores.items():
        if not isinstance(arg, str) or not isinstance(where, str):
            raise ValueError(f"Tool {tool_name!r}: stores maps argument names to \"table.column\" strings")
        places = []
        for place in (p.strip() for p in where.split(",") if p.strip()):
            if place == UNTRUSTED:
                places.append((UNTRUSTED, ""))
                continue
            table, _, column = place.partition(".")
            if not _IDENT.match(table) or not _IDENT.match(column):
                raise ValueError(f"Tool {tool_name!r}: stores[{arg!r}] must be \"table.column\" or \"untrusted\", "
                                 f"not {place!r}")
            places.append((table, column))
        out[arg] = places
    return out


def writes(tool: Any) -> bool:
    """``tool`` changes something (a change or more): it must declare what free text it stores."""
    return bool(tool.is_write or tool.confirm or tool.acts_outside)


def stores_of(tool: Any) -> Optional[Mapping[str, str]]:
    """What ``tool`` declares it stores: ``@addon.tool(stores=)``, else its ``Connector(stores=)``; None when
    neither says."""
    own = getattr(tool, "stores", None)
    if own is not None:
        return own
    return getattr(tool.connector, "stores", None) if getattr(tool, "connector", None) is not None else None


def undeclared(tool: Any) -> bool:
    """``tool`` is marked for the connector and writes, but does not say what free text it stores."""
    return tool.connector is not None and writes(tool) and stores_of(tool) is None


def problem(tool: Any) -> Optional[str]:
    """Why ``tool`` is not offered to connected apps (None: it is, or it is not marked)."""
    if not undeclared(tool):
        return None
    return (f"Tool {tool.name} is marked for connected apps and changes something, but it does not say which "
            "arguments are free text and where they are stored (stores={\"arg\": \"table.column\"}, or "
            "stores={} when it stores none): connected apps are not offered it")


def undeclared_write(tool: Any) -> Optional[str]:
    """Why a write tool that does not say where its free text goes asks first in a turn that read others' or a
    connected app's words (None: it says, or it changes nothing): ``bin/dana addons check`` warns."""
    if not writes(tool):
        return None
    if stores_of(tool) is not None:
        missing = unlisted(tool)
        if not missing:
            return None
        return (f"Tool {tool.name}: stores= does not list {', '.join(missing)}, which can hold free text: list "
                "where each is kept (\"\" when nowhere), or give it a shape the framework checks (a Literal, "
                "core.addons.Emoji / Color); until then it counts as text kept with no mark, and in a conversation "
                "that read others' or a connected app's words a call passing it asks first")
    return (f"Tool {tool.name} changes something but does not say which arguments are free text and where they "
            "are kept (@addon.tool(stores={\"arg\": \"table.column\"}), or stores={} when it keeps none): in a "
            "conversation that read others' or a connected app's words it always asks first")


# --- Where free text is kept with its mark (docs/writing-an-addon.md, "Text a connected app writes") -------

# Tables whose add-on keeps the marks of these columns itself (core.authorship.writes: the official add-ons).
_own: Dict[str, Set[str]] = {}
# Tables read and written through a core.addons.UserTable (it marks every declared text column).
_user_tables: Set[str] = set()


def own(table: str, columns: Iterable[str]) -> None:
    """``table``'s add-on marks whose words ``columns`` are itself (``core.authorship.writes`` with each write)."""
    _own.setdefault(table, set()).update(columns)


def user_table(table: str) -> None:
    """``table`` is a UserTable's (core/addons/data.py): its declared text columns carry marks."""
    _user_tables.add(table)


def marked(table: str, column: str) -> bool:
    """Text kept at ``table.column`` keeps whose words it is (framed when read), or is read back as others'
    words (:data:`UNTRUSTED`)."""
    return table == UNTRUSTED or column in _own.get(table, ()) or table in _user_tables


def live_texts(app_id: str) -> List[str]:
    """Every text ``app_id`` (an app, or ``core.authorship.OTHERS``) wrote that is still stored in a marked row:
    a UserTable's (``addon_text_marks``) and the tables whose add-on marks its own (:func:`own`). The net never
    drops their windows (core/connector/written.py)."""
    import json
    from core.db import connection
    out: List[str] = []
    try:
        with connection() as conn:
            out += [str(r[0]) for r in conn.execute(f"SELECT value FROM {TABLE} WHERE app_id = ?", (app_id,))]
            for table, columns in sorted(_own.items()):
                cols = sorted(columns)
                try:
                    rows = conn.execute(f"SELECT app_text, {', '.join(cols)} FROM {table} WHERE app_text LIKE ?",
                                        (f'%"{app_id}"%',)).fetchall()
                except sqlite3.Error:
                    continue
                for r in rows:
                    try:
                        found = json.loads(r[0] or "{}")
                    except ValueError:
                        found = {}
                    out += [str(r[i + 1]) for i, c in enumerate(cols)
                            if isinstance(found, dict) and found.get(c) == app_id and r[i + 1]]
    except Exception:
        logger.exception("Could not read the texts an app still has in marked rows")
    return out


def _free_texts(value: Any, key: str = "") -> List[str]:
    from core.connector import written
    return [t for t in written.texts(value, key) if t.strip()]


def _properties(tool: Any) -> Tuple[Dict[str, Any], Mapping[str, Any]]:
    """``tool``'s parameters' schemas, and the whole schema (for a ``$ref``)."""
    root = ((getattr(tool, "schema", None) or {}).get("function") or {}).get("parameters") or {}
    return dict(root.get("properties") or {}), root


def _shaped(schema: Any, value: Any, root: Mapping[str, Any]) -> bool:
    """``value`` (a string) is no free text by ``schema``: one of its ``enum`` / ``const``, or of a ``format``
    the framework checks (``core.addons.shapes``)."""
    from core.addons import shapes
    from core.connector.arguments import _resolve
    schema, _ = _resolve(schema, root)
    if not isinstance(schema, Mapping):
        return False
    options = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(options, list) and any(_shaped(o, value, root) for o in options if isinstance(o, Mapping)):
        return True
    if "enum" in schema and value in schema["enum"] or "const" in schema and value == schema["const"]:
        return True
    return shapes.fits(schema.get("format"), value)


def _unlisted_texts(schema: Any, value: Any, key: str, root: Mapping[str, Any], depth: int = 0) -> List[str]:
    """The free texts in ``value`` (an argument ``stores=`` does not list, its schema ``schema``): every string
    but those under keys that name ids, kinds and times (``written._NOT_TEXT``) and those its schema makes no
    free text (:func:`_shaped`); a list's items and an object's fields alike."""
    from core.connector import written
    from core.connector.arguments import _resolve
    if depth > 32:
        return _free_texts(value, key)
    schema, _ = _resolve(schema, root)
    schema = schema if isinstance(schema, Mapping) else {}
    if isinstance(value, str):
        if not value.strip() or written._NOT_TEXT.search(key) or _shaped(schema, value, root):
            return []
        return [value]
    # The parts of the schema a list's items or an object's fields follow: its own and its options'.
    parts = [schema] + [_resolve(o, root)[0] for o in (schema.get("anyOf") or schema.get("oneOf") or [])
                        if isinstance(o, Mapping)]
    parts = [p for p in parts if isinstance(p, Mapping)]
    if isinstance(value, list):
        items = next((p["items"] for p in parts if isinstance(p.get("items"), Mapping)), {})
        return [t for v in value for t in _unlisted_texts(items, v, key, root, depth + 1)]
    if isinstance(value, dict):
        props: Dict[str, Any] = {}
        extra: Any = {}
        for p in parts:
            props.update(p.get("properties") or {})
            if isinstance(p.get("additionalProperties"), Mapping):
                extra = p["additionalProperties"]
        return [t for k, v in value.items()
                for t in _unlisted_texts(props.get(k, extra), v, str(k), root, depth + 1)]
    return []


def _free_schema(schema: Any, key: str, root: Mapping[str, Any], depth: int = 0) -> bool:
    """A parameter of schema ``schema`` (named ``key``) can hold free text: a string with no ``enum``, ``const``
    or checked ``format``, anywhere in it (a list's items, an object's fields), but under keys that name ids,
    kinds and times."""
    from core.addons import shapes
    from core.connector import written
    from core.connector.arguments import _resolve
    schema, _ = _resolve(schema, root)
    if depth > 8 or not isinstance(schema, Mapping):
        return False
    options = [o for o in (schema.get("anyOf") or schema.get("oneOf") or []) if isinstance(o, Mapping)]
    if options:
        return any(_free_schema(o, key, root, depth + 1) for o in options)
    if "enum" in schema or "const" in schema or schema.get("format") in shapes.FORMATS:
        return False
    kinds = schema.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds] if isinstance(kinds, str) else []
    if not kinds or "string" in kinds:  # a string, or anything (no type said)
        return not written._NOT_TEXT.search(key)
    if "array" in kinds and _free_schema(schema.get("items") or {}, key, root, depth + 1):
        return True
    if "object" in kinds:
        extra = schema.get("additionalProperties")
        if isinstance(extra, Mapping) and _free_schema(extra, key, root, depth + 1) \
                or extra is True or "properties" not in schema and extra is None:
            return not written._NOT_TEXT.search(key)
        return any(_free_schema(v, str(k), root, depth + 1) for k, v in (schema.get("properties") or {}).items())
    return False


def unlisted(tool: Any) -> List[str]:
    """The parameters of a write ``tool`` that declares ``stores=`` which can hold free text yet ``stores=``
    does not list (``bin/dana addons check`` warns; each is treated as text kept where no mark follows it)."""
    declared = stores_of(tool) if writes(tool) else None
    if declared is None:
        return []
    props, root = _properties(tool)
    return [k for k, v in props.items() if k not in declared and _free_schema(v, k, root)]


def unmarked_texts(tool: Any, arguments: Optional[Mapping[str, Any]]) -> List[str]:
    """The free texts of a call of ``tool`` that would be kept where no mark follows them (an undeclared write
    tool: every free text of its arguments), leaving out what the user typed in this turn
    (``core.authorship.owners_words``). ``arguments`` None: whether any call could have one (``["…"]``)."""
    if not writes(tool):
        return []
    declared = stores_of(tool)
    parsed: Optional[Dict[str, List[Tuple[str, str]]]] = None
    if declared is not None:
        try:
            parsed = parse_stores(tool.name, declared)
        except ValueError:
            parsed = None
    if arguments is None:
        if parsed is None:
            return ["…"]
        return ["…"] if any(places and not all(marked(t, c) for t, c in places) for places in parsed.values()) \
            or unlisted(tool) else []
    if parsed is None:
        found = _free_texts(dict(arguments))
    else:
        found = []
        for arg, places in parsed.items():
            if places and not all(marked(t, c) for t, c in places) and arg in arguments:
                found.extend(_free_texts(arguments[arg], arg))
        # An argument stores= does not list is text kept where no mark follows it, unless its schema makes it
        # no free text (an enum, a checked format) or its key names an id, a kind or a time.
        # An argument the tool does not take is kept nowhere (the call fails).
        props, root = _properties(tool)
        for arg, value in arguments.items():
            if arg not in parsed and arg in props:
                found.extend(_unlisted_texts(props[arg], value, str(arg), root))
    from core import authorship
    return [t for t in found if not authorship.owners_words(t)]


def offered(tool: Any) -> bool:
    """``tool`` may be offered to connected apps (marked, and a write tool declares what it stores). Logs once
    for a tool that is not, naming the fix."""
    if tool.connector is None:
        return False
    why = problem(tool)
    if why is None:
        return True
    if tool.name not in _logged:
        _logged.add(tool.name)
        logger.warning(f"Add-on {tool.addon}: {why} (docs/writing-an-addon.md, \"Text a connected app writes\")")
    return False


def problems(addon_name: str) -> List[str]:
    """The add-on's tools that are not offered to connected apps, and why (the Addons page, the check)."""
    from core.addons.addon import get_addon
    try:
        addon = get_addon(addon_name)
    except KeyError:
        return []
    return [p for p in (problem(t) for t in addon.tools) if p]


_declared: Tuple[int, Dict[str, Set[str]]] = (-1, {})


def declared_columns(table: str) -> Set[str]:
    """The columns of ``table`` that tools declared as holding free text an app writes."""
    global _declared
    from core.addons.addon import all_tools, version
    if _declared[0] != version():
        found: Dict[str, Set[str]] = {}
        for t in all_tools():
            stores = stores_of(t)
            try:
                parsed = parse_stores(t.name, stores) if stores else {}
            except ValueError:
                parsed = {}
            for places in parsed.values():
                for tb, c in places:
                    if tb != UNTRUSTED:
                        found.setdefault(tb, set()).add(c)
        _declared = (version(), found)
    return set(_declared[1].get(table, set()))


def tables_of(addon_name: str) -> Set[str]:
    """The tables ``addon_name``'s tools declared as holding an app's free text."""
    from core.addons.addon import all_tools
    found: Set[str] = set()
    for t in all_tools():
        stores = stores_of(t) if t.addon == addon_name else None
        if not stores:
            continue
        try:
            parsed = parse_stores(t.name, stores)
        except ValueError:
            continue
        for places in parsed.values():
            found.update(tb for tb, _ in places if tb != UNTRUSTED)
    return found


# --- The marks of a UserTable's rows ------------------------------------------------------------------------

def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def row_marks(conn: sqlite3.Connection, user_id: str, table: str, row_ids: Iterable[Any]) -> Dict[str, Dict[str, str]]:
    """``{row id: {column: app id}}`` of ``user_id``'s rows of ``table`` an app wrote text in."""
    ids = [str(i) for i in row_ids]
    out: Dict[str, Dict[str, str]] = {}
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        marks = ",".join("?" * len(part))
        for r in conn.execute(f"SELECT row_id, col, app_id FROM {TABLE} WHERE user_id = ? AND tbl = ? "
                              f"AND row_id IN ({marks})", (user_id, table, *part)).fetchall():
            out.setdefault(str(r[0]), {})[str(r[1])] = str(r[2])
    return out


def attach(conn: sqlite3.Connection, user_id: str, table: str, id_col: str, rows: List[Dict[str, Any]]) -> None:
    """Give each of ``rows`` (of ``user_id``'s ``table``) an app wrote text in its ``app_text`` /
    ``written_by_app`` (``core.authorship``'s mark columns), so ``core.addons.framed`` frames that text; and note,
    for the scope reading them (:func:`watching`), whose words it read."""
    from core import authorship
    found = row_marks(conn, user_id, table, (r.get(id_col) for r in rows))
    for r in rows:
        marked = found.get(str(r.get(id_col)))
        if marked:
            r.update(authorship._stored(marked))
            _noted(marked.values())


# --- What a tool, a section or a hook read (finding A5) ---------------------------------------------------
# Inside :func:`watching` (a tool's run, a prompt section, a context, a briefing section): the apps (or others'
# words) whose marked rows it read. Whatever it then produces is theirs: its result is framed whole
# (:func:`frame_read`), what it writes is marked as theirs (``core.authorship.writer``), and a background model it
# asks is told so (``core.llm``), its answer then part of the same result.

_reads: contextvars.ContextVar[Optional[List[str]]] = contextvars.ContextVar("marks_reads", default=None)


@contextlib.contextmanager
def watching() -> Iterator[List[str]]:
    """A scope noting whose marked rows the code inside reads (the list it yields)."""
    found: List[str] = []
    token = _reads.set(found)
    try:
        yield found
    finally:
        _reads.reset(token)


def _noted(apps: Iterable[str]) -> None:
    found = _reads.get()
    if found is not None:
        for app in apps:
            if app and app not in found:
                found.append(app)


def read_app() -> str:
    """The first app (or ``core.authorship.OTHERS``) whose marked row the current scope read ('' none)."""
    found = _reads.get()
    return found[0] if found else ""


def frame_read(read: List[str], text: Any, what: str) -> Any:
    """``text`` (what a scope that read ``read``'s marked rows produced) framed whole as the first one's words,
    unless it is one frame already; data (a list, a dict) as the model reads it. ``text`` itself when ``read``
    is empty."""
    if not read or text is None:
        return text
    from core import authorship
    from core.text import wholly_framed_here
    shown = text if isinstance(text, str) else str(text)
    if not shown.strip() or wholly_framed_here(shown):
        return text
    return authorship._frame(read[0], authorship.app_name(read[0]) or "a connected app", what, shown)


def write(conn: sqlite3.Connection, user_id: str, table: str, row_id: Any, columns: Iterable[str],
          values: Mapping[str, Any]) -> None:
    """Record whose words the text columns ``columns`` of ``values`` written to ``user_id``'s row ``row_id`` of
    ``table`` are (``core.authorship.writes``: the connected app whose work it is, or an app whose words this
    turn of Dana's agent read; else the user's: the mark goes)."""
    from core import authorship
    changed = [c for c in columns if c in values]
    if not changed:
        return
    before_marks = row_marks(conn, user_id, table, [row_id]).get(str(row_id), {})
    before = authorship._stored(before_marks) if before_marks else {authorship.MARKS: "", authorship.SUMMARY: ""}
    stored = authorship.writes(before, changed, (), values)
    now_marks = authorship.marks(stored)
    for column in changed:
        app = now_marks.get(column)
        if app:
            conn.execute(f"INSERT INTO {TABLE} (user_id, tbl, row_id, col, app_id, value, at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                         "ON CONFLICT (user_id, tbl, row_id, col) DO UPDATE SET app_id = excluded.app_id, "
                         "value = excluded.value, at = excluded.at",
                         (user_id, table, str(row_id), column, app, str(values.get(column) or "")[:4000], _now()))
        else:
            conn.execute(f"DELETE FROM {TABLE} WHERE user_id = ? AND tbl = ? AND row_id = ? AND col = ?",
                         (user_id, table, str(row_id), column))
    _bump(user_id)


def forget(conn: sqlite3.Connection, user_id: str, table: str, row_ids: Optional[Iterable[Any]] = None) -> None:
    """Drop the marks of ``user_id``'s deleted rows of ``table`` (all of them when ``row_ids`` is None)."""
    if row_ids is None:
        conn.execute(f"DELETE FROM {TABLE} WHERE user_id = ? AND tbl = ?", (user_id, table))
    else:
        for rid in row_ids:
            conn.execute(f"DELETE FROM {TABLE} WHERE user_id = ? AND tbl = ? AND row_id = ?", (user_id, table, str(rid)))
    _bump(user_id)


def _bump(user_id: str) -> None:
    with _lock:
        _version[user_id] = _version.get(user_id, 0) + 1


# --- Framing what an add-on puts into a prompt --------------------------------------------------------------

def _values(user_id: str, addon_name: str) -> List[Tuple[str, str]]:
    """``(app id, text)`` of every value an app wrote in ``addon_name``'s declared tables for ``user_id``."""
    tables = sorted(tables_of(addon_name))
    if not tables:
        return []
    key = (user_id, addon_name)
    with _lock:
        version = _version.setdefault(user_id, 0)
        hit = _cache.get(key)
        if hit is not None and hit[0] == version:
            return hit[1]
    from core.db import connection
    marks = ",".join("?" * len(tables))
    try:
        with connection() as conn:
            rows = conn.execute(f"SELECT app_id, value FROM {TABLE} WHERE user_id = ? AND tbl IN ({marks})",
                                (user_id, *tables)).fetchall()
    except sqlite3.Error:
        rows = []
    found = [(str(r[0]), str(r[1])) for r in rows if str(r[1] or "").strip()]
    with _lock:
        _cache[key] = (version, found)
    return found


def _normal(text: Any) -> str:
    """``text`` as its words, compared as the net compares them (core/connector/written.py ``words``: NFKC, case,
    format characters, punctuation, markdown escapes and spacing ignored), padded with spaces."""
    from core.connector import written
    return " " + " ".join(written.words(text)) + " "


def _holds(normal: str, value: str) -> bool:
    """``normal`` (:func:`_normal` of a text) holds the words of ``value`` in a row."""
    found = _normal(value)
    return bool(found.strip()) and found in normal


def frame_unmarked(addon_name: str, user: Any, text: Any, what: str) -> Any:
    """``text`` (what ``addon_name`` put into a prompt: its prompt section, a context, a tool's result) framed
    whole as a connected app's words when it holds, outside any frame, a value an app wrote in the add-on's
    declared tables (``what``: "the Plant care add-on's section"); anything else as it is. A frame the add-on
    made itself (``core.addons.framed``) is left alone."""
    if text is None or user is None:
        return text
    values = _values(str(getattr(user, "id", user)), addon_name)
    if not values:
        return text
    if not isinstance(text, str):  # data (a list, a dict): as the model reads it, framed only when it must be
        shown = str(text)
        framed = frame_unmarked(addon_name, user, shown, what) if shown.strip() else shown
        return text if framed == shown else framed
    from core import authorship, trust
    outside = _normal(trust.outside_frames(text))
    hit = next((app for app, value in values if _holds(outside, value)), None)
    if hit is None:
        return text
    logger.info(f"Add-on {addon_name}: {what} held a connected app's words outside a frame; framed whole")
    return authorship._frame(hit, authorship.app_name(hit) or "a connected app", what, text)


def mark_section(addon_name: str, user: Any, section: Any, read: Optional[List[str]] = None) -> Any:
    """An add-on's briefing or review ``section`` (``core.addons.Section``) with every text that holds a value
    a connected app wrote in its declared tables (every text, when the hook ``read`` an app's marked rows) marked as
    that app's, so the briefing's and the review's
    prompts lift it into a frame (``core.authorship.lift``): a string in its data becomes ``{"text": ...,
    "added_by_app": ...}``, an item gets ``added_by_app`` / ``app_columns``, a point is framed whole."""
    if section is None or user is None:
        return section
    values = _values(str(getattr(user, "id", user)), addon_name)
    if not values and not read:
        return section
    from core import authorship

    def app_in(text: Any) -> str:
        low = _normal(text)
        if not low.strip():
            return ""
        if read:  # the hook read an app's marked rows: all its text is that app's (finding A5)
            return read[0]
        return next((app for app, value in values if _holds(low, value)), "")

    def walk(v: Any, key: str = "") -> Any:
        if isinstance(v, str):
            app = app_in(v)
            return {"text": v, "added_by_app": authorship.app_name(app), "app_id": app} if app else v
        if isinstance(v, list):
            return [walk(x, key) for x in v]
        if isinstance(v, dict):
            hits = {k: app_in(x) for k, x in v.items() if isinstance(x, str) and k in authorship.TEXT_KEYS}
            hits = {k: a for k, a in hits.items() if a}
            out = {k: (x if k in authorship.TEXT_KEYS else walk(x, k)) for k, x in v.items()}
            if hits:
                first = next(iter(hits.values()))
                out.update({"added_by_app": authorship.app_name(first), "app_id": first, "app_columns": sorted(hits)})
            return out
        return v

    section.data = walk(section.data)
    section.items = [walk(i) for i in section.items or []]

    def framed(line: str) -> str:
        app = app_in(line)
        return authorship._frame(app, authorship.app_name(app) or "a connected app", "a line holding text a connected app wrote",
                                 line) if app else line

    section.points = [framed(p) for p in section.points or []]
    for soon in section.soon or []:
        soon.title = framed(soon.title)
    if section.headline and app_in(section.headline):
        section.headline = ""
    return section
