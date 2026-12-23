"""What a site asks of programs in its ``robots.txt`` (RFC 9309), for one address. Pure; fetched and kept a day by
:mod:`.fetch`."""

from typing import List, Tuple
from urllib.parse import quote, unquote, urlsplit

NAME = "dana"
MAX_BYTES = 500 * 1024

Rule = Tuple[bool, str]


def rules_for(text: str, name: str = NAME) -> List[Rule]:
    """The ``(allowed, path)`` rules of the groups for ``name``, else of those for everyone (``*``)."""
    own: List[Rule] = []
    everyone: List[Rule] = []
    named_own = heading = False
    into: List[List[Rule]] = []
    for line in text.lstrip("\ufeff").splitlines():
        key, colon, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not colon:
            continue
        if key == "user-agent":
            if not heading:
                into = []
            heading = True
            agent = value.split("/")[0].strip().lower()
            named_own = named_own or agent == name
            group = own if agent == name else everyone if agent == "*" else None
            if group is not None and not any(group is g for g in into):  # named twice, its rules are not kept twice
                into.append(group)
        elif key in ("allow", "disallow"):
            heading = False
            if value:
                for rules in into:
                    rules.append((key == "allow", value))
    return own if named_own else everyone


def _plain(path: str) -> str:
    """One spelling of a path: what is escaped and need not be is not."""
    return quote(unquote(path, errors="replace"), safe="/?&=+:;,@!'()~*$%[]")


def _matches(pattern: str, path: str) -> bool:
    end = pattern.endswith("$")
    parts = _plain(pattern[:-1] if end else pattern).split("*")
    if not path.startswith(parts[0]):
        return False
    at = len(parts[0])
    for part in parts[1:-1]:
        found = path.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    if len(parts) == 1:
        return not end or at == len(path)
    last = parts[-1]
    if end:
        return path.endswith(last) and len(path) - len(last) >= at
    return path.find(last, at) >= 0


def allowed(rules: List[Rule], url: str) -> bool:
    """Whether ``rules`` let a program open ``url``: the longest rule that matches decides, ``allow`` on a tie."""
    parts = urlsplit(url)
    path = _plain((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
    matching = [(len(pattern), allow) for allow, pattern in rules if _matches(pattern, path)]
    return max(matching)[1] if matching else True
