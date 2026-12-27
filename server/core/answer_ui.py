"""Answers with UI: the ``show`` tool, the datasets tools offer for it, and the
resolved surface the web and the Android app draw under a reply (docs/answer-ui.md).

A tool offers structured data next to its text::

    from core import answer_ui

    answer_ui.offer("Groceries by month", rows,
                    fields=[answer_ui.Field("month", "Month", "month"),
                            answer_ui.Field("spent", "Spent", "currency", currency="ILS")],
                    values={"typical": answer_ui.Value("Typical month", 2480.0, "currency", currency="ILS")})

The dataset is kept on the current run (``runs.Run.datasets``), never in the prompt;
the agent loop adds its :attr:`Dataset.note` to the tool's result as the model reads it
(after the frame of an ``untrusted_result`` tool, so the note is never inside text
others wrote). Outside a chat run :func:`offer` keeps nothing and the note is ``""``.

The model calls ``show(text, blocks)``; the agent loop (core/agent.py) hands the
call to :func:`resolve`, which checks every block against the limits and the run's
datasets and returns the reply and the **resolved surface**: every value formatted
by the server (clients never format), ids ``b1…`` for blocks and ``a1…`` for
buttons. Anything off raises :class:`ShowRefused`, whose message is the tool's
result: words the model can act on.

The server setting ``answer_ui`` (``on`` | ``off``; env ``ANSWER_UI`` wins) decides
whether ``show`` is offered at all (:func:`available`).
"""

import contextlib
import contextvars
import dataclasses
import datetime
import json
import logging
import math
import os
import re
import secrets
import threading
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Iterator, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from core import clock, same_origin, server_settings, user_locale
from core.runs import current_run

logger = logging.getLogger(__name__)

TOOL_NAME = "show"
# The server setting and its env override: whether ``show`` is offered.
SETTING = "answer_ui"
ENV = "ANSWER_UI"
MODES = ("on", "off")

# The wire schema's version (``ui.v``).
VERSION = 1
KINDS = ("text", "number", "currency", "percent", "date", "month", "time")
NUMERIC = ("number", "currency", "percent")
BLOCK_TYPES = ("bar_chart", "line_chart", "list", "table", "facts", "actions")
HIGHLIGHTS = ("none", "last", "max")
STYLES = ("filled", "tonal", "text")
NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
UI_ID = re.compile(r"^ui_[0-9a-f]{12}$")

# Datasets: per dataset, and per run.
MAX_ROWS, MAX_FIELDS, MAX_VALUES, MAX_DATASETS = 200, 12, 8, 20
MAX_DATASET_TEXT = 200
# The surface.
MAX_BLOCKS = 4
MAX_BYTES = 32 * 1024
CHART_POINTS = {"bar_chart": (2, 24), "line_chart": (2, 60)}
MAX_ITEMS, MAX_COLUMNS, MAX_TABLE_ROWS, MAX_FACTS, MAX_BUTTONS = 10, 4, 10, 8, 3
MAX_TITLE, MAX_LABEL, MAX_TEXT, MAX_CELL, MAX_PATH = 80, 40, 200, 80, 200
MAX_REPLY = 4000

# What the model reads back: a valid call ends the turn with this result; a refused one starts
# with REFUSED, and after REFUSALS_PER_TURN of them a turn's next call is refused unchecked.
SHOWN = "Shown."
REFUSED = "show() wasn't shown"
REFUSALS_PER_TURN = 2

DESCRIPTION = (
    'Show your answer with native UI under the reply. Use it whenever a tool of this turn offered a dataset (its '
    'result ends with [Dataset d1 ...]) and your answer goes through several of its rows: numbers over time or a '
    'breakdown by category or merchant (bar_chart or line_chart), events, tasks or other items (list), a comparison '
    "(table), one person's or thing's details (facts). Then call show() instead of writing a bulleted or Markdown "
    'list. Answer in plain text when the answer is one number, a yes or no, a confirmation of something you did, a '
    'question, or when no dataset fits. Call it alone as your last step, with no words before it: `text` is your '
    'whole reply and must say the answer on its own, as you would say it aloud (it is read aloud and shown where UI '
    'can\'t be): the total or count and the two or three items that matter most, never "here is" or "below". A chart '
    'draws only a dataset, never numbers you write; lists, tables and facts take a dataset or your own plain text (no'
    ' Markdown, no links). Titles in sentence case. Buttons only for a next step the user is likely to take: `ask` '
    "sends the button's label as the user's next message (word it as they would say it, and only for something you "
    'can do with your tools), `open` goes to a Dana screen (a path such as /money); at most one filled button.'
)
_FIELD_NAMES = "field names of the dataset"
PARAMETERS: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "Your whole reply, complete without the UI."},
        "blocks": {
            "type": "array", "description": f"1-{MAX_BLOCKS} blocks, drawn in order under the reply.",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": list(BLOCK_TYPES)},
                    "title": {"type": "string", "description": "A short title in sentence case (optional)."},
                    "dataset": {"type": "string", "description": "A dataset id of this turn (d1, d2...). Charts "
                                "need one; list, table and facts may use one instead of their own text."},
                    "x": {"type": "string", "description": "Charts: the field for the labels."},
                    "y": {"type": "string", "description": "Charts: the number field to draw (bar_chart 2-24 rows, "
                          "line_chart 2-60)."},
                    "highlight": {"type": "string", "enum": list(HIGHLIGHTS),
                                  "description": "bar_chart: the bar to stand out (default none)."},
                    "reference": {"type": "string", "description": "Charts: a value name of the dataset, drawn "
                                  "as a line (a typical month, a goal)."},
                    "item": {"type": "object", "description": f"list with a dataset: {_FIELD_NAMES} for each row "
                             f"(the first {MAX_ITEMS} rows).",
                             "properties": {"title": {"type": "string"}, "supporting": {"type": "string"},
                                            "value": {"type": "string"},
                                            "open_field": {"type": "string", "description": "A field holding a "
                                                           "Dana path to open."}},
                             "required": ["title"]},
                    "items": {"type": "array", "description": f"list without a dataset: 1-{MAX_ITEMS} items.",
                              "items": {"type": "object",
                                        "properties": {"title": {"type": "string"}, "supporting": {"type": "string"},
                                                       "value": {"type": "string"},
                                                       "open": {"type": "string", "description": "A Dana path "
                                                                "such as /money."}},
                                        "required": ["title"]}},
                    "columns": {"type": "array", "items": {"type": "string"},
                                "description": f"table: 1-{MAX_COLUMNS} {_FIELD_NAMES} (the first "
                                f"{MAX_TABLE_ROWS} rows), or the column labels of your own rows."},
                    "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}},
                             "description": f"table without a dataset: 1-{MAX_TABLE_ROWS} rows of cells."},
                    "fields": {"type": "array", "items": {"type": "string"},
                               "description": f"facts with a dataset: 1-{MAX_FACTS} {_FIELD_NAMES} of one row."},
                    "row": {"type": "integer", "description": "facts with a dataset: the row (default 0)."},
                    "facts": {"type": "array", "description": f"facts without a dataset: 1-{MAX_FACTS}.",
                              "items": {"type": "object",
                                        "properties": {"label": {"type": "string"}, "value": {"type": "string"}},
                                        "required": ["label", "value"]}},
                    "buttons": {"type": "array", "description": f"actions: 1-{MAX_BUTTONS} buttons, each with "
                                "ask: true or open.",
                                "items": {"type": "object",
                                          "properties": {"label": {"type": "string"},
                                                         "ask": {"type": "boolean"},
                                                         "open": {"type": "string"},
                                                         "style": {"type": "string", "enum": list(STYLES)}},
                                          "required": ["label"]}},
                },
                "required": ["type"],
            },
        },
    },
    "required": ["text", "blocks"],
}


# --- The setting ----------------------------------------------------------------------------------

def mode() -> str:
    """``on`` or ``off``: ``ANSWER_UI``, else the server setting, else ``on``."""
    value = os.getenv(ENV, "").strip().lower()
    if value in MODES:
        return value
    stored = server_settings.get(SETTING)
    return stored if stored in MODES else "on"


def set_mode(value: str, *, by: Optional[str] = None) -> None:
    """Store the server's mode (``ANSWER_UI`` in env still wins).

    Raises:
        ValueError: not one of :data:`MODES`.
    """
    if value not in MODES:
        raise ValueError(f"answer_ui must be one of {MODES}")
    server_settings.put(SETTING, value, by=by)


def available(user: Any) -> bool:
    """Whether ``show`` is offered (the tool's availability rule): the mode is ``on``."""
    return mode() == "on"


# --- Datasets ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Field:
    """One column of a dataset: ``name`` (what blocks call it: a-z, 0-9, _), ``label``
    (its name for people), ``kind`` (one of :data:`KINDS`) and, for ``currency``, the
    ISO 4217 code its amounts are in."""
    name: str
    label: str
    kind: str = "text"
    currency: str = ""


@dataclass(frozen=True)
class Value:
    """One number beside a dataset's rows that a chart can draw as a line (a typical
    month, a goal): ``kind`` is ``number``, ``currency`` (with ``currency``) or ``percent``."""
    label: str
    value: float
    kind: str = "number"
    currency: str = ""


@dataclass(frozen=True)
class Dataset:
    """What a tool offered: ``id`` (``d1``… in its run; ``""`` when not kept), its rows
    (each field's value, normalized), fields and named values."""
    id: str
    title: str
    rows: Tuple[Dict[str, Any], ...]
    fields: Tuple[Field, ...]
    values: Dict[str, Value]

    @property
    def note(self) -> str:
        """The line the model reads after the tool's result ("" when not kept)."""
        if not self.id:
            return ""
        chartable = len(self.rows) >= 2 and any(f.kind in NUMERIC for f in self.fields)
        return (f"[Dataset {self.about}. To answer with these rows, call show() ({'chart' if chartable else 'draw'} it) "
                "instead of listing them.]")

    @property
    def about(self) -> str:
        """What it holds, for a model: its id, title, number of rows, fields and values."""
        n = len(self.rows)
        fields = ", ".join(f"{f.name} ({_kind_word(f.kind, f.currency)})" for f in self.fields)
        values = ", ".join(f"{name} ({_kind_word(v.kind, v.currency)})" for name, v in self.values.items())
        return (f'{self.id} "{self.title}": {n} row{"s" if n != 1 else ""}; fields {fields}'
                + (f"; values {values}" if values else ""))

    def field(self, name: Any) -> Optional[Field]:
        return next((f for f in self.fields if f.name == name), None)


def _kind_word(kind: str, currency: str) -> str:
    if kind == "currency":
        return user_locale.currency_symbol(currency).strip()
    return "%" if kind == "percent" else kind


def _check_field(f: Any) -> Field:
    if not isinstance(f, Field):
        raise ValueError("every field is an answer_ui.Field")
    if not NAME.match(f.name or ""):
        raise ValueError(f"field name {f.name!r}: a-z, 0-9 and _, starting with a letter")
    if f.kind not in KINDS:
        raise ValueError(f"field {f.name!r}: kind {f.kind!r} is not one of {', '.join(KINDS)}")
    if not str(f.label or "").strip():
        raise ValueError(f"field {f.name!r} needs a label")
    if f.kind == "currency":
        if not user_locale.check_currency(f.currency):
            raise ValueError(f"field {f.name!r}: a currency field needs its ISO 4217 code (currency=)")
        return dataclasses.replace(f, label=_cut(f.label, MAX_LABEL), currency=user_locale.check_currency(f.currency))
    return dataclasses.replace(f, label=_cut(f.label, MAX_LABEL), currency="")


def _check_value(name: Any, v: Any) -> Value:
    if not isinstance(name, str) or not NAME.match(name):
        raise ValueError(f"value name {name!r}: a-z, 0-9 and _, starting with a letter")
    if not isinstance(v, Value) or v.kind not in NUMERIC:
        raise ValueError(f"value {name!r} is an answer_ui.Value of kind number, currency or percent")
    number = _number(v.value)
    if number is None:
        raise ValueError(f"value {name!r} needs a number")
    currency = user_locale.check_currency(v.currency) if v.kind == "currency" else ""
    if v.kind == "currency" and not currency:
        raise ValueError(f"value {name!r}: a currency value needs its ISO 4217 code (currency=)")
    return Value(_cut(v.label, MAX_LABEL), number, v.kind, currency)


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


_PATTERNS = {"date": (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d", "YYYY-MM-DD"),
             "month": (re.compile(r"^\d{4}-\d{2}$"), "%Y-%m", "YYYY-MM"),
             "time": (re.compile(r"^\d{2}:\d{2}$"), "%H:%M", "HH:MM")}


def _cell_value(f: Field, value: Any) -> Any:
    """A row's value for ``f``, normalized (None when empty).

    Raises:
        ValueError: it does not fit the field's kind.
    """
    if value is None or value == "":
        return None
    if f.kind == "text":
        return _cut(value, MAX_DATASET_TEXT)
    if f.kind in NUMERIC:
        number = _number(value)
        if number is None:
            raise ValueError(f"field {f.name!r} holds {value!r}, not a number")
        return number
    pattern, fmt, shape = _PATTERNS[f.kind]
    if isinstance(value, (datetime.date, datetime.time)):
        return value.strftime(fmt)
    try:
        if pattern.match(str(value)):
            datetime.datetime.strptime(str(value), fmt)
            return str(value)
    except ValueError:
        pass
    raise ValueError(f"field {f.name!r} holds {value!r}, not {shape}")


# The datasets offered while a block collects them (core/agent.py: one tool call).
_collector: contextvars.ContextVar[Tuple[List[Dataset], ...]] = contextvars.ContextVar(
    "answer_ui_collector", default=())
# The datasets of one tool call made outside a chat run (:func:`keep`).
_kept: contextvars.ContextVar[Optional[List[Dataset]]] = contextvars.ContextVar("answer_ui_kept", default=None)
# Sync tools run in worker threads: one id per dataset.
_lock = threading.Lock()


def offer(title: str, rows: Iterable[Mapping[str, Any]], fields: Sequence[Field],
          values: Optional[Mapping[str, Value]] = None) -> Dataset:
    """Offer ``rows`` (each a mapping of field name → value; other keys are dropped) as a
    dataset ``show`` can draw. Kept on the current run with the next id (``d1``, ``d2``…);
    outside a run, or past :data:`MAX_DATASETS` in one, nothing is kept and the dataset's
    ``note`` is ``""``. The agent loop adds the note to the tool's result.

    Raises:
        ValueError: a field, value or row that breaks the rules (kinds, names, the limits
            :data:`MAX_ROWS`, :data:`MAX_FIELDS`, :data:`MAX_VALUES`): the tool's bug.
    """
    checked = tuple(_check_field(f) for f in fields)
    if not 1 <= len(checked) <= MAX_FIELDS:
        raise ValueError(f"a dataset has 1-{MAX_FIELDS} fields")
    if len({f.name for f in checked}) != len(checked):
        raise ValueError("field names repeat")
    named = {name: _check_value(name, v) for name, v in (values or {}).items()}
    if len(named) > MAX_VALUES:
        raise ValueError(f"a dataset has at most {MAX_VALUES} values")
    kept = tuple({f.name: _cell_value(f, row.get(f.name)) for f in checked} for row in rows)
    if len(kept) > MAX_ROWS:
        raise ValueError(f"a dataset has at most {MAX_ROWS} rows")
    dataset = Dataset("", _cut(title, MAX_TITLE) or "Data", kept, checked, named)
    kept_here = _kept.get()
    if kept_here is not None:
        with _lock:
            if len(kept_here) < MAX_DATASETS:
                dataset = dataclasses.replace(dataset, id=f"d{len(kept_here) + 1}")
                kept_here.append(dataset)
        return dataset
    run = current_run()
    if run is not None:
        with _lock:
            if len(run.datasets) < MAX_DATASETS:
                dataset = dataclasses.replace(dataset, id=f"d{len(run.datasets) + 1}")
                run.datasets[dataset.id] = dataset
            else:
                logger.info(f"Run {run.run_id}: dataset {dataset.title!r} not kept ({MAX_DATASETS} already)")
    if dataset.id:
        for collected in _collector.get():
            collected.append(dataset)
    return dataset


@contextlib.contextmanager
def collect() -> Iterator[List[Dataset]]:
    """Collect the datasets offered (and kept) inside the block."""
    found: List[Dataset] = []
    token = _collector.set((*_collector.get(), found))
    try:
        yield found
    finally:
        _collector.reset(token)


@contextlib.contextmanager
def keep() -> Iterator[List[Dataset]]:
    """Keep the datasets offered inside the block in the list it gives, and on no run: for a tool call made outside a
    chat (core/kept.py)."""
    found: List[Dataset] = []
    token = _kept.set(found)
    try:
        yield found
    finally:
        _kept.reset(token)


def datasets() -> Dict[str, Dataset]:
    """The current run's datasets by id (empty outside a run)."""
    run = current_run()
    return dict(run.datasets) if run is not None else {}


def snapshot() -> List[Dict[str, Any]]:
    """The current run's datasets as JSON, for a suspended turn's pending state."""
    return [dataclasses.asdict(d) for d in datasets().values()]


def restore(saved: Iterable[Mapping[str, Any]]) -> None:
    """Put a suspended turn's datasets (:func:`snapshot`) on the run that resumes it."""
    run = current_run()
    if run is None:
        return
    for d in saved or ():
        try:
            dataset = Dataset(str(d["id"]), str(d["title"]), tuple(dict(r) for r in d["rows"]),
                              tuple(Field(**f) for f in d["fields"]),
                              {k: Value(**v) for k, v in d["values"].items()})
        except (KeyError, TypeError, AttributeError):
            logger.warning("A saved dataset could not be restored", exc_info=True)
            continue
        run.datasets[dataset.id] = dataset


# --- Formatting -------------------------------------------------------------------------------------

def _cut(value: Any, limit: int) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _number_text(value: float) -> str:
    """8120.0 → "8,120"; 3.25 → "3.25"; 3.5 → "3.5"."""
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def display(kind: str, value: Optional[float], currency: str = "", whole: bool = False) -> str:
    """A number for people: "8,120", "42%", "₪2,310" / "₪412.30" (cents only when there are any,
    none at all with ``whole``); "" for None."""
    if value is None:
        return ""
    if kind == "currency":
        cents = round(value * 100)
        return user_locale.format_money(cents, currency, cents=not whole and cents % 100 != 0)
    if kind == "percent":
        return _number_text(round(value, 1)) + "%"
    return _number_text(value)


def _month_text(value: str, one_year: bool) -> str:
    d = datetime.datetime.strptime(value, "%Y-%m")
    return d.strftime("%b") if one_year else d.strftime("%b %Y")


def _date_text(value: str) -> str:
    d = datetime.date.fromisoformat(value)
    return f"{d.day} {d.strftime('%b')}" + ("" if d.year == clock.now().year else f" {d.year}")


def _cell(ds: Dataset, f: Field, row: Mapping[str, Any], whole: bool = False) -> str:
    """Row ``row``'s value of ``f`` as the surface shows it: months as "Jul" when the
    field's months are all in one year ("Jul 2025" otherwise), dates as "3 Dec" ("3 Dec 2025"
    in another year)."""
    value = row.get(f.name)
    if value is None:
        return ""
    if f.kind in NUMERIC:
        return display(f.kind, value, f.currency, whole)
    if f.kind == "month":
        years = {str(r.get(f.name))[:4] for r in ds.rows if r.get(f.name)}
        return _month_text(value, len(years) == 1)
    if f.kind == "date":
        return _date_text(value)
    return str(value)


def _nice_top(value: float) -> float:
    """The axis top: the smallest of 1, 1.5, 2, 2.5, 3, 4, 5, 6, 8 (× a power of ten) at or above ``value``."""
    if value <= 0:
        return 1.0
    base = 10.0 ** math.floor(math.log10(value))
    for step in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        top = float(f"{step * base:.12g}")
        if top >= value * (1 - 1e-9):
            return top
    return float(f"{10 * base:.12g}")


# --- show() -----------------------------------------------------------------------------------------

class ShowRefused(Exception):
    """A ``show`` call that can't be drawn; ``str()`` is the tool's result for the model."""

    def __init__(self, problem: str):
        self.problem = problem
        super().__init__(f"{REFUSED}: {problem}. Fix it and call show() again, or answer in text.")


# The refusals the agent loop words itself.
NOT_ALONE = ("show() wasn't shown: it must be the only tool call of its message. Call the other tools first, "
             "then show() alone.")
GIVE_UP = "show() wasn't shown: it was refused twice in this turn. Answer in text."


class Shown(NamedTuple):
    """A valid call: the reply and the resolved surface."""
    text: str
    ui: Dict[str, Any]


def parse_arguments(raw: Any) -> Dict[str, Any]:
    """The call's arguments (a JSON object, or its text).

    Raises:
        ShowRefused: not a JSON object (with the parser's words).
    """
    if isinstance(raw, dict):
        return raw
    try:
        args = json.loads(raw or "{}")
    except (TypeError, ValueError) as e:
        raise ShowRefused(f"its arguments are not valid JSON ({e})")
    if not isinstance(args, dict):
        raise ShowRefused("its arguments must be a JSON object with text and blocks")
    return args


def _new_id() -> str:
    return f"ui_{secrets.token_hex(6)}"


_NOT_PLAIN = re.compile(r"\*\*|__|\]\(|https?://|`")


def _text(value: Any, where: str, limit: int, required: bool = False) -> str:
    """Text the model wrote: plain, one line, at most ``limit`` characters."""
    if value is None or value == "":
        if required:
            raise ShowRefused(f"{where} is missing")
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ShowRefused(f"{where} must be text")
    if isinstance(value, (int, float)):
        try:
            text = _number_text(value) if math.isfinite(value) else ""
        except (OverflowError, ValueError):   # a 400-digit integer
            text = ""
        if not text:
            raise ShowRefused(f"{where} is not a number Dana can write; give it as text")
    else:
        text = " ".join(value.split())
    if required and not text:
        raise ShowRefused(f"{where} is missing")
    if len(text) > limit:
        raise ShowRefused(f"{where} is {len(text)} characters; at most {limit}")
    if _NOT_PLAIN.search(text):
        raise ShowRefused(f"{where} has Markdown or a link; write plain text (a Dana path goes in open)")
    return text


def _path(value: Any, where: str) -> str:
    """A Dana path to open ("" for none): ``/money``, ``/chat/<id>``; never a web address."""
    if value is None or value == "":
        return ""
    if not same_origin.local_path(value, MAX_PATH) or "://" in value:
        raise ShowRefused(f"{where} must be a Dana path such as /money (no web addresses)")
    return value


def _list_of(value: Any, where: str, lo: int, hi: int) -> List[Any]:
    if not isinstance(value, list) or not lo <= len(value) <= hi:
        raise ShowRefused(f"{where} must be a list of {lo}-{hi}")
    return value


class _Context:
    """One resolution: the run's datasets and the button ids handed out so far."""

    def __init__(self, offered: Mapping[str, Dataset]):
        self.offered = offered
        self.buttons = 0

    def dataset(self, block: Mapping[str, Any], where: str) -> Dataset:
        wanted = block.get("dataset")
        ds = self.offered.get(wanted) if isinstance(wanted, str) else None
        if ds is None:
            offered = ", ".join(self.offered) or "none"
            if wanted in (None, ""):
                raise ShowRefused(f"{where}: a chart draws only a dataset a tool of this turn offered "
                                  f"(offered: {offered})")
            raise ShowRefused(f'{where}: dataset "{wanted}" doesn\'t exist in this turn (offered: {offered})')
        return ds


def _field(ds: Dataset, name: Any, where: str, what: str) -> Field:
    f = ds.field(name)
    if f is None:
        names = ", ".join(x.name for x in ds.fields)
        raise ShowRefused(f'{where}: {what} "{name}" is not a field of {ds.id} (fields: {names})')
    return f


def _chart(kind: str, block: Mapping[str, Any], ctx: _Context, where: str) -> Dict[str, Any]:
    ds = ctx.dataset(block, where)
    x = _field(ds, block.get("x"), where, "x")
    y = _field(ds, block.get("y"), where, "y")
    if y.kind not in NUMERIC:
        numbers = ", ".join(f.name for f in ds.fields if f.kind in NUMERIC) or "none"
        raise ShowRefused(f'{where}: y "{y.name}" is {y.kind}, not a number field (number fields: {numbers})')
    lo, hi = CHART_POINTS[kind]
    if not lo <= len(ds.rows) <= hi:
        raise ShowRefused(f"{where}: {ds.id} has {len(ds.rows)} rows; a {kind} draws {lo}-{hi} (use a table or "
                          "text)")
    values: List[float] = []
    for i, row in enumerate(ds.rows):
        v = row.get(y.name)
        if v is None:
            raise ShowRefused(f"{where}: row {i} of {ds.id} has no {y.name}")
        if v < 0:
            raise ShowRefused(f"{where}: {y.name} has negative values, which a chart doesn't draw (use a table)")
        values.append(v)
    reference = None
    ref_name = block.get("reference")
    if ref_name not in (None, ""):
        ref = ds.values.get(ref_name) if isinstance(ref_name, str) else None
        if ref is None:
            raise ShowRefused(f'{where}: reference "{ref_name}" is not a value of {ds.id} '
                              f"(values: {', '.join(ds.values) or 'none'})")
        if (ref.kind, ref.currency) != (y.kind, y.currency) or ref.value < 0:
            raise ShowRefused(f'{where}: reference "{ref_name}" is not in the units of {y.name}')
        reference = ref
    highlight = block.get("highlight") or "none"
    if not isinstance(highlight, str) or highlight not in HIGHLIGHTS:
        raise ShowRefused(f"{where}: highlight must be one of {', '.join(HIGHLIGHTS)}")
    top = _nice_top(max([*values, reference.value if reference else 0.0]))
    whole = y.kind == "currency" and top >= 10
    lit = {"last": len(values) - 1, "max": values.index(max(values))}.get(highlight, -1)
    points = []
    for i, (row, v) in enumerate(zip(ds.rows, values)):
        point: Dict[str, Any] = {"label": _cell(ds, x, row), "value": v, "display": display(y.kind, v, y.currency, whole)}
        if kind == "bar_chart":
            point["highlight"] = i == lit
        points.append(point)
    title = _text(block.get("title"), f"{where} title", MAX_TITLE)
    ref_out = ({"value": reference.value, "display": display(y.kind, reference.value, y.currency, whole),
                "label": reference.label} if reference else None)
    summary = (f"{title or ds.title}: " + ", ".join(f"{p['label']} {p['display']}" for p in points) + "."
               + (f" {ref_out['label']} {ref_out['display']}." if ref_out else ""))
    return {"type": kind, "title": title, "unit": y.kind, "points": points, "reference": ref_out, "max": top,
            # A whole-unit axis keeps its cents on a middle tick that has them (12.5 → "₪12.50", not "₪13").
            "ticks": [{"value": t, "display": display(y.kind, t, y.currency, whole and float(t).is_integer())}
                      for t in (0.0, top / 2, top)],
            "summary": summary}


def _list(block: Mapping[str, Any], ctx: _Context, where: str) -> Dict[str, Any]:
    items = []
    if block.get("dataset") not in (None, ""):
        ds = ctx.dataset(block, where)
        spec = block.get("item")
        if not isinstance(spec, dict):
            raise ShowRefused(f"{where}: with a dataset, item names its fields ({{title, supporting?, value?, "
                              "open_field?}})")
        parts = {k: _field(ds, spec.get(k), where, f"item.{k}") if spec.get(k) not in (None, "") else None
                 for k in ("title", "supporting", "value", "open_field")}
        if parts["title"] is None:
            raise ShowRefused(f"{where}: item.title is missing")
        if not ds.rows:
            raise ShowRefused(f"{where}: {ds.id} has no rows")
        for i, row in enumerate(ds.rows[:MAX_ITEMS]):
            out = {k: _cell(ds, f, row) if f else "" for k, f in parts.items() if k != "open_field"}
            opens = parts["open_field"]
            out["open"] = _path(row.get(opens.name), f"{where} row {i}'s {opens.name}") if opens else ""
            items.append(out)
    else:
        for i, item in enumerate(_list_of(block.get("items"), f"{where}: items", 1, MAX_ITEMS)):
            at = f"{where} item {i + 1}"
            if not isinstance(item, dict):
                raise ShowRefused(f"{at} must be {{title, supporting?, value?, open?}}")
            items.append({"title": _text(item.get("title"), f"{at} title", MAX_TEXT, required=True),
                          "supporting": _text(item.get("supporting"), f"{at} supporting", MAX_TEXT),
                          "value": _text(item.get("value"), f"{at} value", MAX_LABEL),
                          "open": _path(item.get("open"), f"{at} open")})
    return {"type": "list", "title": _text(block.get("title"), f"{where} title", MAX_TITLE), "items": items}


_NUMBER_LIKE = re.compile(r"^[-+−]?(?:[^\w\s]{1,3}\s?)?\d[\d,.]*(?:\s?%|/\w{1,5})?$")


def _table(block: Mapping[str, Any], ctx: _Context, where: str) -> Dict[str, Any]:
    names = _list_of(block.get("columns"), f"{where}: columns", 1, MAX_COLUMNS)
    if block.get("dataset") not in (None, ""):
        ds = ctx.dataset(block, where)
        fields = [_field(ds, n, where, "column") for n in names]
        if not ds.rows:
            raise ShowRefused(f"{where}: {ds.id} has no rows")
        columns = [{"label": f.label, "align": "end" if f.kind in NUMERIC else "start"} for f in fields]
        rows = [[_cell(ds, f, row) for f in fields] for row in ds.rows[:MAX_TABLE_ROWS]]
    else:
        labels = [_text(n, f"{where} column {i + 1}", MAX_LABEL, required=True) for i, n in enumerate(names)]
        rows = []
        for i, row in enumerate(_list_of(block.get("rows"), f"{where}: rows", 1, MAX_TABLE_ROWS)):
            if not isinstance(row, list) or len(row) != len(labels):
                raise ShowRefused(f"{where}: row {i + 1} must have {len(labels)} cells, one per column")
            rows.append([_text(c, f"{where} row {i + 1} cell {j + 1}", MAX_CELL) for j, c in enumerate(row)])
        columns = [{"label": label, "align": "end" if all(_NUMBER_LIKE.match(r[j]) for r in rows if r[j])
                    and any(r[j] for r in rows) else "start"} for j, label in enumerate(labels)]
    return {"type": "table", "title": _text(block.get("title"), f"{where} title", MAX_TITLE), "columns": columns,
            "rows": rows}


def _facts(block: Mapping[str, Any], ctx: _Context, where: str) -> Dict[str, Any]:
    if block.get("dataset") not in (None, ""):
        ds = ctx.dataset(block, where)
        fields = [_field(ds, n, where, "field") for n in _list_of(block.get("fields"), f"{where}: fields", 1,
                                                                    MAX_FACTS)]
        index = block.get("row", 0)
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(ds.rows):
            raise ShowRefused(f"{where}: row must be 0-{len(ds.rows) - 1} ({ds.id} has {len(ds.rows)} rows)")
        row = ds.rows[index]
        facts = [{"label": f.label, "value": _cell(ds, f, row)} for f in fields]
        facts = [f for f in facts if f["value"]]
        if not facts:
            raise ShowRefused(f"{where}: row {index} of {ds.id} has none of those fields")
    else:
        facts = []
        for i, fact in enumerate(_list_of(block.get("facts"), f"{where}: facts", 1, MAX_FACTS)):
            at = f"{where} fact {i + 1}"
            if not isinstance(fact, dict):
                raise ShowRefused(f"{at} must be {{label, value}}")
            facts.append({"label": _text(fact.get("label"), f"{at} label", MAX_LABEL, required=True),
                          "value": _text(fact.get("value"), f"{at} value", MAX_TEXT, required=True)})
    return {"type": "facts", "title": _text(block.get("title"), f"{where} title", MAX_TITLE), "facts": facts}


def _actions(block: Mapping[str, Any], ctx: _Context, where: str) -> Dict[str, Any]:
    buttons = []
    for i, button in enumerate(_list_of(block.get("buttons"), f"{where}: buttons", 1, MAX_BUTTONS)):
        at = f"{where} button {i + 1}"
        if not isinstance(button, dict):
            raise ShowRefused(f"{at} must be {{label, ask: true}} or {{label, open}}")
        label = _text(button.get("label"), f"{at} label", MAX_LABEL, required=True)
        opens = _path(button.get("open"), f"{at} open")
        if (button.get("ask") is True) == bool(opens):
            raise ShowRefused(f"{at} needs exactly one of ask: true or open")
        style = button.get("style") or "tonal"
        if style not in STYLES:
            raise ShowRefused(f"{at}: style must be one of {', '.join(STYLES)}")
        ctx.buttons += 1
        buttons.append({"id": f"a{ctx.buttons}", "label": label, "kind": "open" if opens else "ask", "open": opens,
                        "style": style})
    if sum(b["style"] == "filled" for b in buttons) > 1:
        raise ShowRefused(f"{where}: at most one filled button")
    return {"type": "actions", "title": _text(block.get("title"), f"{where} title", MAX_TITLE), "buttons": buttons}


def resolve(args: Mapping[str, Any], offered: Mapping[str, Dataset], tainted: bool) -> Shown:
    """Check a ``show`` call's arguments against the limits and the run's datasets
    (``offered``) and resolve them into the reply and the surface (``tainted``: the turn
    read text written by others before the call).

    Raises:
        ShowRefused: what is wrong, in words the model can act on.
    """
    text = args.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ShowRefused("text is missing: it is your whole reply, complete without the UI")
    if len(text) > MAX_REPLY:
        raise ShowRefused(f"text is {len(text)} characters; at most {MAX_REPLY}")
    blocks = args.get("blocks")
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= MAX_BLOCKS:
        raise ShowRefused(f"blocks must be a list of 1-{MAX_BLOCKS}")
    ctx = _Context(offered)
    out = []
    for n, block in enumerate(blocks, start=1):
        kind = block.get("type") if isinstance(block, dict) else None
        if kind not in BLOCK_TYPES:
            raise ShowRefused(f"block {n}: type must be one of {', '.join(BLOCK_TYPES)}")
        where = f"block {n} ({kind})"
        if kind in CHART_POINTS:
            resolved = _chart(kind, block, ctx, where)
        else:
            resolved = {"list": _list, "table": _table, "facts": _facts, "actions": _actions}[kind](block, ctx, where)
        out.append({"type": kind, "id": f"b{n}", **{k: v for k, v in resolved.items() if k != "type"}})
    ui = {"v": VERSION, "id": _new_id(), "tainted": bool(tainted), "blocks": out}
    size = len(json.dumps(ui, ensure_ascii=False).encode("utf-8"))
    if size > MAX_BYTES:
        raise ShowRefused(f"the surface is {size // 1024} KB; at most {MAX_BYTES // 1024} KB (fewer rows or blocks)")
    return Shown(text.strip(), ui)


def ask_button(ui: Mapping[str, Any], button_id: Any) -> Optional[Dict[str, Any]]:
    """The ``ask`` button ``button_id`` of a stored surface (None when it has none)."""
    for block in ui.get("blocks") or []:
        if isinstance(block, dict) and block.get("type") == "actions":
            for button in block.get("buttons") or []:
                if isinstance(button, dict) and button.get("id") == button_id and button.get("kind") == "ask":
                    return button
    return None
