"""Which saved addresses belong to a page (docs/bitwarden.md, "Which logins a page gets"): Bitwarden's own
match rules, on the address the browser really has open. A login is only ever offered to a page it matches."""

import functools
from pathlib import Path
from typing import Collection, FrozenSet, Optional, Sequence
from urllib.parse import SplitResult, urlsplit

DOMAIN, HOST, STARTS_WITH, EXACT, REGEX, NEVER = range(6)


@functools.lru_cache(maxsize=1)
def _suffixes() -> FrozenSet[str]:
    lines = (Path(__file__).parent / "public_suffixes.txt").read_text(encoding="utf-8").splitlines()
    return frozenset(x for x in lines if x and not x.startswith("#"))


def base_domain(host: str) -> str:
    """The part of ``host`` one owner registered (``accounts.google.com`` → ``google.com``, ``a.shop.co.il`` →
    ``shop.co.il``), by the Public Suffix List; "" for a public suffix itself (``github.io``)."""
    labels = host.lower().rstrip(".").split(".")
    rules = _suffixes()
    size = 1  # the default rule: the last label
    for i in range(len(labels)):
        name = ".".join(labels[i:])
        if f"!{name}" in rules:
            size = len(labels) - i - 1
            break
        if name in rules or ".".join(["*", *labels[i + 1:]]) in rules and i + 1 < len(labels):
            size = len(labels) - i
            break
    return ".".join(labels[-size - 1:]) if len(labels) > size else ""


def _is_ip(host: str) -> bool:
    return ":" in host or host.replace(".", "").isdigit()


def _parts(url: str) -> Optional[SplitResult]:
    try:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        parts.port  # raises when it is not a number
        return parts if parts.hostname else None
    except ValueError:
        return None


def matches(saved: str, how: Optional[int], origin: str, groups: Sequence[Collection[str]] = ()) -> bool:
    """Whether the address ``saved`` in a login (``how``: its match rule, None the default) covers the page's
    ``origin`` (``https://accounts.example.com``). ``groups``: the domains the user's server counts as one site
    (google.com with youtube.com). A page without https gets only a login saved for http. Addresses
    with a pattern, and rules that need the page's path, match on what they say about the host only."""
    here, there = _parts(origin), _parts((saved or "").strip())
    if here is None or there is None or how in (NEVER, REGEX) or there.scheme not in ("http", "https"):
        return False
    if here.scheme != "https" and not (here.scheme == "http" and there.scheme == "http" and "://" in saved):
        return False
    a, b = here.hostname.lower(), there.hostname.lower()

    def port(p: SplitResult) -> int:
        return p.port or (443 if p.scheme == "https" else 80)
    if how in (HOST, STARTS_WITH, EXACT):
        return a == b and (port(here) == port(there) or there.port is None and here.port is None)
    if _is_ip(a) or _is_ip(b) or "." not in a:
        return a == b and port(here) == port(there)
    base, other = base_domain(a), base_domain(b)
    if not base or not other:
        return a == b
    return base == other or any(base in group and other in group for group in groups)
