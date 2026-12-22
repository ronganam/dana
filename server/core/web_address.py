"""Web addresses in what people write: found in a text (:func:`find`), written one way (:func:`clean`), and told apart
or not (:func:`same`). Pure; whether Dana may open one is ``core/outbound.py``'s to say."""

import re
from typing import List
from urllib.parse import unquote, urlsplit, urlunsplit

MAX_CHARS = 2000
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*://", re.I)
_STOP = r"\s<>\"“”„`"
# With its scheme, or a bare host name ("example.com/tickets"; not the end of a mail address).
_ADDRESS = re.compile(rf"https?://[^{_STOP}]+|(?<![A-Za-z0-9@./:_-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{{2,24}}"
                      rf"(?![a-z0-9@-])(?::\d{{1,5}})?(?:[/?][^{_STOP}]*)?", re.I)
_CLOSING = {")": "(", "]": "[", "}": "{"}


class NotAnAddress(ValueError):
    """Not a web address Dana can open."""


def clean(value: str) -> str:
    """``value`` as Dana keeps an address: with its scheme (https when none was written), the host in lower case, no
    default port and no part after ``#``.

    Raises:
        NotAnAddress: not http or https, no host, a user name or password in it, or too long.
    """
    text = str(value or "").strip()
    if not _SCHEME.match(text):
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host, port = (parts.hostname or "").rstrip("."), parts.port
    except ValueError:
        raise NotAnAddress("That is not a web address.") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not host or re.search(r"\s", text):
        raise NotAnAddress("That is not a web address.")
    if parts.username is not None or parts.password is not None:
        raise NotAnAddress("Dana doesn't sign in to pages: give the address without a user name or password.")
    if len(text) > MAX_CHARS:
        raise NotAnAddress("That address is too long.")
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and port != (443 if scheme == "https" else 80):
        netloc += f":{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


def find(text: str) -> List[str]:
    """The addresses written in ``text``, each as :func:`clean` gives it, once, in order."""
    out: List[str] = []
    for match in _ADDRESS.finditer(str(text or "")):
        found = match.group(0)
        while found and (found[-1] in ".,;:!?'*_׳״’" or found[-1] in _CLOSING
                         and found.count(found[-1]) > found.count(_CLOSING[found[-1]])):
            found = found[:-1]
        try:
            address = clean(found)
        except NotAnAddress:
            continue
        if address not in out:
            out.append(address)
    return out


def _parts(address: str) -> tuple:
    parts = urlsplit(clean(address))
    return (parts.netloc.removeprefix("www."), unquote(parts.path).rstrip("/"), unquote(parts.query))


def same(a: str, b: str) -> bool:
    """Two addresses people take for one: only the scheme, ``www.``, a closing slash or the spelling of a letter
    (``%D7%90``) differ."""
    try:
        return _parts(a) == _parts(b)
    except NotAnAddress:
        return False


def named_in(address: str, text: str) -> bool:
    """``address`` stands in ``text``."""
    return any(same(address, found) for found in find(text))
