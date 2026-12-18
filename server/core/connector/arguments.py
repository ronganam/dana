"""A connector call's arguments checked against the tool's input schema before anything decides
about the call (docs/connector.md, "What a call may do"): the arguments it takes, the required
ones, each value's JSON type, an ``enum``'s values, a ``format`` the framework checks (one emoji, a
color, a date: ``core.addons.shapes``), ``anyOf`` (an optional value), an array's items, an object's own
properties; a local ``$ref`` (``#/$defs/…``) is resolved wherever it stands.
A call that does not fit is refused with one sentence naming the argument; the tool's code never
sees it. The schemas are the tools' own (Pydantic's JSON Schema of their type hints,
or core's written by hand): this reads the subset they use and lets anything else through, except
a value nested deeper than it follows (:data:`_DEPTH`) and a ``$ref`` that comes back to itself
without reading the value, which are refused.
"""

from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple

# A JSON type in words, for the sentence.
_WORDS = {"string": "text", "integer": "a whole number", "number": "a number", "boolean": "true or false",
          "array": "a list", "object": "an object", "null": "null"}
# The formats checked (core.addons.shapes.FORMATS), in words.
_FORMAT_WORDS = {"emoji": "one emoji", "color": "a hex color (#6366f1) or a color's name",
                 "date": "a date, YYYY-MM-DD", "date-time": "a date and time, YYYY-MM-DDTHH:MM"}


def _is(kind: str, value: Any) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "array":
        return isinstance(value, list)
    if kind == "object":
        return isinstance(value, dict)
    if kind == "null":
        return value is None
    return True


# How deep values are followed: a value nested deeper is refused, never let through unchecked.
_DEPTH = 32
# A ``$ref`` that comes back to itself without reading anything of the value.
_CYCLE: Mapping[str, Any] = {"$cycle": True}


def _resolve(schema: Any, root: Mapping[str, Any], seen: FrozenSet[str] = frozenset()) -> Tuple[Any, FrozenSet[str]]:
    """``schema`` with a local ``$ref`` (``#/…`` inside ``root``) replaced by what it names (an unknown or
    remote one: an empty schema, which anything fits), and the refs followed so far for the same value
    (``seen``, with these). A ref already in ``seen`` is a cycle: :data:`_CYCLE`."""
    while isinstance(schema, Mapping) and isinstance(schema.get("$ref"), str):
        ref = schema["$ref"]
        if not ref.startswith("#"):
            return {}, seen
        if ref in seen:
            return _CYCLE, seen
        seen = seen | {ref}
        found: Any = root
        for part in [p for p in ref[1:].split("/") if p]:
            part = part.replace("~1", "/").replace("~0", "~")
            found = found.get(part) if isinstance(found, Mapping) else None
        schema = found if isinstance(found, Mapping) else {}
    return schema, seen


def _expected(schema: Mapping[str, Any], root: Mapping[str, Any] = {}, seen: FrozenSet[str] = frozenset()) -> str:
    """What ``schema`` wants, in words (a ``$ref`` cycle: "something else")."""
    schema, seen = _resolve(schema, root, seen)
    if not isinstance(schema, Mapping) or schema is _CYCLE:
        return "something else"
    if "enum" in schema:
        return "one of " + ", ".join(str(v) for v in schema["enum"])
    if schema.get("format") in _FORMAT_WORDS:
        return _FORMAT_WORDS[schema["format"]]
    options = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(options, list):
        return " or ".join(_expected(o, root, seen) for o in options if isinstance(o, Mapping))
    kinds = schema.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds] if isinstance(kinds, str) else []
    return " or ".join(_WORDS.get(k, k) for k in kinds) or "something else"


def _fits(schema: Any, value: Any, root: Mapping[str, Any] = {}, depth: int = 0,
          seen: FrozenSet[str] = frozenset()) -> bool:
    """``value`` fits ``schema`` (the subset above; anything it does not read fits). A value nested past
    :data:`_DEPTH` does not fit, nor does a ``$ref`` cycle that reads nothing of it (``seen``: the refs
    followed for this value)."""
    if depth > _DEPTH:
        return False
    schema, seen = _resolve(schema, root, seen)
    if schema is _CYCLE:
        return False
    if not isinstance(schema, Mapping):
        return True
    options = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(options, list) and options:
        return any(_fits(o, value, root, depth, seen) for o in options)
    if "enum" in schema and value not in schema["enum"]:
        return False
    if "const" in schema and value != schema["const"]:
        return False
    if isinstance(value, str) and value.strip() and schema.get("format") in _FORMAT_WORDS:
        from core.addons import shapes
        if not shapes.fits(schema["format"], value):
            return False
    kinds = schema.get("type")
    if isinstance(kinds, str) and not _is(kinds, value):
        return False
    if isinstance(kinds, list) and kinds and not any(_is(k, value) for k in kinds):
        return False
    if isinstance(value, list) and isinstance(schema.get("items"), Mapping):
        return all(_fits(schema["items"], v, root, depth + 1) for v in value)
    if isinstance(value, dict) and isinstance(schema.get("properties"), Mapping):
        properties = schema["properties"]
        if any(k not in value for k in schema.get("required") or ()):
            return False
        if schema.get("additionalProperties") is False and any(k not in properties for k in value):
            return False
        return all(_fits(properties[k], v, root, depth + 1) for k, v in value.items() if k in properties)
    return True


def problem(name: str, schema: Mapping[str, Any], args: Mapping[str, Any]) -> Optional[str]:
    """Why ``args`` cannot be passed to the tool ``name`` (its connector name) whose input schema is
    ``schema``, in one sentence, or None when they fit."""
    root = schema
    schema, _ = _resolve(schema, root)
    if not isinstance(schema, Mapping) or schema is _CYCLE:
        return f"{name} cannot be checked."
    properties: Dict[str, Any] = dict(schema.get("properties") or {})
    unknown = [k for k in args if k not in properties]
    if unknown:
        return f"{name} takes no argument {', '.join(unknown)}."
    missing: List[str] = [k for k in schema.get("required") or () if k not in args]
    if missing:
        return f"{name} needs {', '.join(missing)}."
    for key, value in args.items():
        if not _fits(properties[key], value, root):
            return f"{name}: {key} must be {_expected(properties[key], root)}."
    return None
