"""A connector call's arguments checked against the tool's input schema before anything decides
about the call (docs/connector.md, "What a call may do"): the arguments it takes, the required
ones, each value's JSON type, an ``enum``'s values, ``anyOf`` (an optional value), an array's
items. A call that does not fit is refused with one sentence naming the argument; the tool's
code never sees it. The schemas are the tools' own (Pydantic's JSON Schema of their type hints,
or core's written by hand): this reads the subset they use and lets anything else through.
"""

from typing import Any, Dict, List, Mapping, Optional

# A JSON type in words, for the sentence.
_WORDS = {"string": "text", "integer": "a whole number", "number": "a number", "boolean": "true or false",
          "array": "a list", "object": "an object", "null": "null"}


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


def _expected(schema: Mapping[str, Any]) -> str:
    """What ``schema`` wants, in words."""
    if "enum" in schema:
        return "one of " + ", ".join(str(v) for v in schema["enum"])
    options = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(options, list):
        return " or ".join(_expected(o) for o in options if isinstance(o, Mapping))
    kinds = schema.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds] if isinstance(kinds, str) else []
    return " or ".join(_WORDS.get(k, k) for k in kinds) or "something else"


def _fits(schema: Any, value: Any) -> bool:
    """``value`` fits ``schema`` (the subset above; anything it does not read fits)."""
    if not isinstance(schema, Mapping):
        return True
    options = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(options, list) and options:
        return any(_fits(o, value) for o in options)
    if "enum" in schema and value not in schema["enum"]:
        return False
    if "const" in schema and value != schema["const"]:
        return False
    kinds = schema.get("type")
    if isinstance(kinds, str) and not _is(kinds, value):
        return False
    if isinstance(kinds, list) and kinds and not any(_is(k, value) for k in kinds):
        return False
    if isinstance(value, list) and isinstance(schema.get("items"), Mapping):
        return all(_fits(schema["items"], v) for v in value)
    return True


def problem(name: str, schema: Mapping[str, Any], args: Mapping[str, Any]) -> Optional[str]:
    """Why ``args`` cannot be passed to the tool ``name`` (its connector name) whose input schema is
    ``schema``, in one sentence, or None when they fit."""
    properties: Dict[str, Any] = dict(schema.get("properties") or {})
    unknown = [k for k in args if k not in properties]
    if unknown:
        return f"{name} takes no argument {', '.join(unknown)}."
    missing: List[str] = [k for k in schema.get("required") or () if k not in args]
    if missing:
        return f"{name} needs {', '.join(missing)}."
    for key, value in args.items():
        if not _fits(properties[key], value):
            return f"{name}: {key} must be {_expected(properties[key])}."
    return None
