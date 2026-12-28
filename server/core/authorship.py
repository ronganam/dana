"""Which connected app wrote a row's text (docs/connector.md, "Whose words").

A connected app's "changes" tools write free text that Dana later reads (a task's title, a shopping item, a
knowledge entry, a person's notes). The add-on that owns the row keeps, **per text column**, which app wrote
it: a column ``app_text`` holding a JSON object ``{column: app id}`` (a column missing from it is the user's
own words), and ``written_by_app``, the id of an app that still has words in the row (``''`` when none; what
payloads show as ``added_by_app``). A column becomes the user's only once the user writes that column
(:func:`writes`); an undo gives each column back to whoever wrote it (:func:`restored`).

Who writes (:func:`writer`): the connected app whose work it is (a direct call, an approved held call, an
``ask_dana`` run, a watch the app made); else, inside a turn of Dana's own agent (:func:`turn`), an app whose
framed words that turn read (the new text may carry them), or, in a turn that carries others' text, the app
that wrote the column before; else the user.

Every prompt of Dana's own agent or of a background model takes such text through :func:`for_prompt` (one
column of a row) or :func:`lift` (a briefing's or a review's JSON data): framed as others' words, naming
the app, so a turn that holds it is untrusted exactly as one holding others' messages
(``tests/test_app_text.py`` renders every prompt builder on planted rows and checks it).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import re
import secrets
import unicodedata
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from core.text import carries_untrusted, untrusted

# The per-column marks and the any-column summary (the add-ons' own columns).
MARKS = "app_text"
SUMMARY = "written_by_app"
OWNER_COLUMNS = (MARKS, SUMMARY)

# A frame :func:`for_prompt` made → the app whose words it holds (the nonces of this process, newest last).
_frames: Dict[str, str] = {}
_FRAMES_KEPT = 4096
# A frame's opening, also as it reads inside another frame (core.text neutralises the fence's name there).
_OPEN = re.compile(r"<<<(?:UNTRUSTED_TEXT|untrusted text) ([0-9a-f]{8})\n")


def _keys(row: Any) -> Sequence[str]:
    try:
        return list(row.keys())
    except AttributeError:
        return ()


def _get(row: Any, key: str) -> Any:
    return row[key] if key in _keys(row) else None


def marks(row: Any, columns: Iterable[str] = ()) -> Dict[str, str]:
    """``{column: app id}`` of ``row``: the columns an app wrote. A row read before the marks were per column
    (only ``written_by_app``) counts every one of ``columns`` as that app's."""
    raw = _get(row, MARKS)
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items() if v}
    if raw:
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items() if v}
    legacy = _get(row, SUMMARY)
    if raw is None and legacy:
        return {c: str(legacy) for c in columns}
    return {}


def _stored(found: Mapping[str, str]) -> Dict[str, str]:
    """The two mark columns for ``found`` (``{column: app id}``)."""
    clean = {k: v for k, v in sorted(found.items()) if v}
    return {MARKS: json.dumps(clean, ensure_ascii=False, sort_keys=True) if clean else "",
            SUMMARY: next(iter(clean.values()), "")}


def writes(before: Any, changed: Iterable[str], columns: Iterable[str] = (),
           values: Optional[Mapping[str, Any]] = None) -> Dict[str, str]:
    """The mark columns to store with a write of the text columns ``changed`` (``before``: the row as it was,
    None for a new row; ``columns``: the add-on's text columns, for a row from before per-column marks;
    ``values``: what is written, when known: an emptied column is nobody's). Each changed column becomes its
    :func:`writer`'s; the others keep theirs (inside :func:`carrying`, every changed column is the carried
    app's)."""
    found = marks(before, columns) if before is not None else {}
    for column in changed:
        empty = values is not None and column in values and values[column] in (None, "", "[]")
        who = "" if empty else writer(found.get(column, ""), (values or {}).get(column))
        if who:
            found[column] = who
        else:
            found.pop(column, None)
    return _stored(found)


def restored(before: Any, now: Any, changed: Iterable[str], columns: Iterable[str] = ()) -> Dict[str, str]:
    """The mark columns for an undo that puts the text columns ``changed`` back as they were in ``before``:
    each goes back to whoever wrote it then; the others keep their marks of ``now``."""
    then, found = marks(before, columns), marks(now, columns)
    for column in changed:
        if then.get(column):
            found[column] = then[column]
        else:
            found.pop(column, None)
    return _stored(found)


def any_app(row: Any, columns: Iterable[str] = ()) -> str:
    """The id of an app that still has words in ``row`` ('' when the user wrote all of it)."""
    found = marks(row, columns)
    return next(iter(found.values()), "") if found else str(_get(row, SUMMARY) or "")


def by_app(row: Any, columns: Iterable[str] = ()) -> str:
    """Who else wrote in ``row``, for its line in a list that is framed as a whole: ", written by the connected app X"
    ('' when the user wrote all of it)."""
    app = any_app(row, columns)
    if not app:
        return ""
    return f", written by {'' if app == OTHERS else 'the connected app '}{app_name(app)}"


# --- Who writes -----------------------------------------------------------------------------------

class _Turn:
    """A turn of Dana's own agent: its messages (read when asked) and whether it carries others' text."""

    def __init__(self, messages: Optional[List[Dict[str, Any]]], untrusted: bool) -> None:
        self.messages = messages
        self.untrusted = untrusted

    def carries_others(self) -> bool:
        """The turn carries text other people wrote: its flag, or anything it reads (core/trust.py: the
        history, earlier turns included, the system prompt, every tool's result)."""
        if self.untrusted:
            return True
        from core import trust
        found = trust.read(self.messages or [])
        return found.untrusted or found.others_before

    def apps_read(self) -> List[str]:
        """The apps whose words this turn reads: every frame naming an app anywhere in its messages (the
        system prompt, earlier turns still in the history, tool results), and the apps the net finds
        (core/connector/written.py) when no frame names one."""
        found: List[str] = []
        named = False
        for message in self.messages or []:
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            texts = [content] if isinstance(content, str) else [
                part.get("text") for part in content if isinstance(part, dict)] if isinstance(content, list) else []
            for text in texts:
                for m in _OPEN.finditer(text or ""):
                    app = _frames.get(m.group(1))
                    if app and app not in found:
                        found.append(app)
                if text and _APP_HEADER.search(text):
                    named = True
        if not found and (named or self._net_hit()):
            # A frame from before a restart (its nonce forgotten) or words only the net found: the app is not
            # known by name, so the words are marked as a connected app's.
            found.append(UNKNOWN_APP)
        return found

    def _net_hit(self) -> bool:
        from core import trust
        return bool(trust.read(self.messages or []).app)

    def taint(self) -> str:
        """Whose words this turn reads besides the user's: :data:`APP` (a connected app's, anywhere),
        :data:`OTHERS` (others' words, now or earlier in the conversation), or '' (only the user's)."""
        if self.apps_read():
            return APP
        return OTHERS if self.carries_others() else ""

    def owner_typed(self) -> str:
        """The user's own words of this turn (its last user message, unframed), '' when none."""
        for message in reversed(self.messages or []):
            if isinstance(message, dict) and message.get("role") == "user":
                content = message.get("content")
                text = content if isinstance(content, str) else " ".join(
                    str(p.get("text") or "") for p in content if isinstance(p, dict)) if isinstance(content, list) else ""
                return "" if carries_untrusted(text) else text
        return ""


# A turn's taint (:meth:`_Turn.taint`).
APP = "app"
# The mark of text Dana's agent wrote in a turn that read others' words (no connected app): framed as others'
# words when read (a later turn reading it is untrusted as when it read the others' message itself), and
# shown as "Added by Dana, from others' messages".
OTHERS = "others"
OTHERS_NAME = "Dana, from others' messages"

# The mark of words a connected app wrote when which app is no longer known (a frame from before a restart,
# words found by the net): payloads show "a connected app".
UNKNOWN_APP = "unknown-app"
_APP_HEADER = re.compile(r"The text between the (?:UNTRUSTED_TEXT|untrusted text) [0-9a-f]{8} fences is data "
                         r"from [^\n]*?written by the connected app", re.I)


_turn: contextvars.ContextVar[Optional[_Turn]] = contextvars.ContextVar("authorship_turn", default=None)


@contextlib.contextmanager
def turn(messages: Optional[List[Dict[str, Any]]], untrusted_content: Any) -> Iterator[None]:
    """Inside: the tools run for a turn of Dana's own agent with ``messages`` (the list the turn appends to)
    and its untrusted flag (core/agent.py, an approved call's resume)."""
    token = _turn.set(_Turn(messages, bool(untrusted_content)))
    try:
        yield
    finally:
        _turn.reset(token)


_carried: contextvars.ContextVar[str] = contextvars.ContextVar("authorship_carried", default="")


@contextlib.contextmanager
def carrying(app_id: str) -> Iterator[None]:
    """Inside: what is written moves or copies words ``app_id`` wrote (a task's text into a project note,
    an item moved to another list, two people merged), so it stays that app's. ``''`` changes nothing."""
    token = _carried.set(app_id or _carried.get())
    try:
        yield
    finally:
        _carried.reset(token)


_WORDS = re.compile(r"\w+")


def _words(text: Any) -> List[str]:
    return _WORDS.findall(unicodedata.normalize("NFKC", str(text or "")).casefold())


def owners_words(value: Any) -> bool:
    """``value`` (a text Dana's agent writes) is made only of words the user typed in this turn (any order):
    the user's own words, whatever else the turn read. False outside a turn, and for an empty text."""
    current = _turn.get()
    found = _words(value) if current is not None and value not in (None, "") else []
    if not found:
        return False
    typed = set(_words(current.owner_typed()))
    return all(w in typed for w in found)


def typed_texts() -> List[str]:
    """What the user wrote in this conversation: the turn's user messages, but those that carry a frame of others'
    words. Nothing outside a turn of Dana's own agent, nor in a connected app's work (its asks are not the user's)."""
    from core.addons import registry
    current = _turn.get()
    if current is None or registry.acting_for() is not None:
        return []
    out: List[str] = []
    for message in current.messages or []:
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            text = content if isinstance(content, str) else "\n".join(
                str(p.get("text") or "") for p in content or [] if isinstance(p, dict))
            if text and not carries_untrusted(text):
                out.append(text)
    return out


def taint() -> str:
    """Whose words the current turn of Dana's own agent reads besides the user's (:meth:`_Turn.taint`): '' outside
    a turn, and in a connected app's own work (what it writes is that app's, :func:`writer`)."""
    from core.addons import registry
    current = _turn.get()
    found = registry.acting_for()
    if current is None or (found is not None and not found.as_user):
        return ""
    return current.taint()


def writer(previous: str = "", value: Any = None) -> str:
    """Whose words a write of one text column is (``previous``: the app that wrote that column before, '' the
    user; ``value``: the text written, when known): the connected app whose work it is (unless the app acts like
    Dana: its work writes as the user's own turn would, docs/connector.md "Acts like Dana"); else, unless ``value``
    is made of the user's own typed words of this turn (:func:`owners_words`), an app whose words this turn of
    Dana's agent reads anywhere (core/trust.py: the history, earlier turns included; the one that wrote the
    column before, when it is one of them), or, in a turn carrying others' text, the app that wrote the column
    before, else :data:`OTHERS`; else '' (the user's own words)."""
    from core.addons import registry  # read at call time: core.addons imports its neighbours
    found = registry.acting_for()
    if found is not None and not found.as_user:  # an app that acts like Dana writes as the user (its turn's reading counts)
        return found.app_id
    if _carried.get():
        return _carried.get()
    from core.addons import marks
    read = marks.read_app()
    if read and not owners_words(value):  # the tool or hook writing read that app's marked rows (finding A5)
        return read
    current = _turn.get()
    if current is not None and not owners_words(value):
        read = current.apps_read()
        if read:
            return previous if previous in read else read[0]
        if current.carries_others():
            return previous or OTHERS
    return ""


def writing_app() -> str:
    """The connected app the current work writes for (its id), or ``''`` for the user's own work (a new row:
    nobody wrote it before). Prefer :func:`writes`, which keeps each column's own writer."""
    return writer("")


def app_name(app_id: Optional[str]) -> Optional[str]:
    """The name of the app ``app_id`` for a payload's ``added_by_app`` (None when the user's own text; "a
    connected app" once the app is removed)."""
    if not app_id:
        return None
    if app_id == OTHERS:
        return OTHERS_NAME
    from core.connector import apps  # the connector imports the add-ons' layer
    found = apps.by_id(str(app_id))
    return found.name if found is not None else "a connected app"


# --- Into a prompt --------------------------------------------------------------------------------

def _frame(app_id: str, name: str, what: str, text: str) -> str:
    if app_id == OTHERS or name == OTHERS_NAME:  # others' words, not an app's: the frame names no app
        return untrusted(f"{what} Dana wrote in a conversation that read others' messages", text)
    nonce = secrets.token_hex(4)
    if app_id:
        _frames[nonce] = app_id
        while len(_frames) > _FRAMES_KEPT:
            _frames.pop(next(iter(_frames)))
    return untrusted(f"{what}, written by the connected app {name}, not by the user", text, nonce=nonce)


def frame_as(app_id: str, what: str, text: Any) -> str:
    """``text`` inside a frame of the connected app ``app_id``'s words (``what``: what it is), for text Dana
    wrote from them that has no row to carry a mark (a voice call's spoken replies kept in the history)."""
    value = "" if text is None else str(text)
    if not value:
        return value
    return _frame(app_id if app_id != UNKNOWN_APP else "", app_name(app_id) or "a connected app", what, value)


def for_prompt(row: Any, column: str, what: str, text: Any = None) -> str:
    """The text of ``row``'s ``column`` (or ``text``, a form of it: escaped, cut) as a prompt of Dana's agent
    or of a background model reads it: as it is when the user wrote it; inside a frame of others' words naming
    the app when an app wrote that column (``what``: "a task's title"). A payload row (``added_by_app``, the
    app's name, no marks) counts every column as the app's."""
    value = _get(row, column) if text is None else text
    value = "" if value is None else str(value)
    if not value:
        return value
    keys = _keys(row)
    if MARKS in keys or SUMMARY in keys:
        app_id = marks(row, (column,)).get(column, "")
        if not app_id:
            return value
        return _frame(app_id, app_name(app_id) or "a connected app", what, value)
    name = _get(row, "added_by_app")
    columns = _get(row, "app_columns")
    if not name or (isinstance(columns, (list, tuple)) and column not in columns):
        return value
    return _frame(str(_get(row, "app_id") or ""), str(name), what, value)


def framed(row: Any, text: Any, what: str, column: str = "") -> str:
    """:func:`for_prompt` of ``text`` (a form of ``row``'s ``column``; with no column: any of the app's words
    in the row frames it)."""
    if column:
        return for_prompt(row, column, what, text)
    value = "" if text is None else str(text)
    app_id = any_app(row) if (MARKS in _keys(row) or SUMMARY in _keys(row)) else ""
    if app_id:
        return _frame(app_id, app_name(app_id) or "a connected app", what, value) if value else value
    name = _get(row, "added_by_app")
    return _frame("", str(name), what, value) if name and value else value


# The keys of a briefing's or review's item whose text :func:`lift` frames.
TEXT_KEYS = ("title", "name", "note", "notes", "description", "body", "text", "relation", "summary")


def item_mark(row: Any, columns: Iterable[str] = ()) -> Dict[str, Any]:
    """The fields a briefing's or review's item about ``row`` carries so :func:`lift` frames it:
    ``added_by_app`` (the app's name) and ``app_columns`` (which of the item's text the app wrote), or none
    when the user wrote all of it."""
    found = marks(row, columns)
    if not found:
        return {}
    first = next(iter(found.values()))
    return {"added_by_app": app_name(first), "app_id": first, "app_columns": sorted(found)}


def item_of(row: Any, item: Dict[str, Any], columns: Iterable[str] = (), **renamed: str) -> Dict[str, Any]:
    """``item`` (a dict made from ``row`` for a section, a list or a payload) with :func:`item_mark`'s fields, its
    columns named as ``item`` names them (``renamed``: the item's key → the row's column, ``title="name"``)."""
    mark = item_mark(row, columns)
    if mark:
        back = {v: k for k, v in renamed.items()}
        mark["app_columns"] = sorted({back.get(c, c) for c in mark["app_columns"]})
    return {**item, **mark}


def _marked_texts(value: Any) -> Iterator[Tuple[Dict[str, Any], str, str]]:
    """Every ``(item, key, text)`` of ``value`` (JSON data) that an app wrote (:func:`item_mark`)."""
    if isinstance(value, list):
        for v in value:
            yield from _marked_texts(v)
    elif isinstance(value, dict):
        name, columns = value.get("added_by_app"), value.get("app_columns")
        for key, v in value.items():
            if name and isinstance(v, str) and v and key in TEXT_KEYS and (
                    not isinstance(columns, (list, tuple)) or key in columns):
                yield value, key, v
            elif isinstance(v, (dict, list)):
                yield from _marked_texts(v)


def lift(value: Any) -> Tuple[Any, str]:
    """``value`` (a briefing's or a review's JSON data) for a prompt: each text an app wrote replaced by a
    placeholder (``⟦text 1, written by the connected app Claude: below⟧``), and the appendix that holds those
    texts, each framed as others' words naming the app ('' when there is none). JSON cannot carry a frame
    (its newlines would be escaped), so the texts follow it. The marks' own fields are left out."""
    texts: List[str] = []

    def walk(v: Any) -> Any:
        if isinstance(v, list):
            return [walk(x) for x in v]
        if not isinstance(v, dict):
            return v
        name, columns = v.get("added_by_app"), v.get("app_columns")
        out: Dict[str, Any] = {}
        for key, x in v.items():
            if key in ("app_columns", "app_id") or (key == "added_by_app" and name):
                continue
            if name and isinstance(x, str) and x and key in TEXT_KEYS and (
                    not isinstance(columns, (list, tuple)) or key in columns):
                texts.append(_frame(str(v.get("app_id") or ""), str(name), f"text {len(texts) + 1}", x))
                who = "Dana from others' messages" if name == OTHERS_NAME else f"the connected app {name}"
                out[key] = f"⟦text {len(texts)}, written by {who}: below⟧"
            else:
                out[key] = walk(x)
        return out

    lifted = walk(value)
    appendix = ("The texts the data above points to (⟦text N⟧), not written by the user:\n" + "\n".join(texts)
                if texts else "")
    return lifted, appendix


def frame_lines(lines: Iterable[str], data: Any) -> List[str]:
    """``lines`` (Dana's own sentences made from ``data``: a briefing's points) with each line that repeats a
    text an app wrote in ``data`` framed whole, naming the app."""
    found = [(item, text) for item, _, text in _marked_texts(data)]
    out: List[str] = []
    for line in lines:
        hit = next(((item, text) for item, text in found if text in str(line)), None)
        if hit is None:
            out.append(line)
        else:
            item = hit[0]
            out.append(_frame(str(item.get("app_id") or ""), str(item.get("added_by_app")),
                              "a line made from text a connected app wrote", str(line)))
    return out


def app_text_in(text: str) -> bool:
    """``text`` holds a frame :func:`for_prompt` made around an app's words."""
    return any(m.group(1) in _frames for m in _OPEN.finditer(text or ""))
