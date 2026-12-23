"""Bytes as text, by the encoding their sender names: only encodings pages and mail are really written in. The name is
the sender's, and some of what Python can decode (punycode, idna) takes minutes for a few hundred kilobytes."""
from __future__ import annotations

import re
from typing import Dict

# How a name is written once only its letters and digits are left → Python's name.
_KNOWN: Dict[str, str] = {
    "utf8": "utf-8", "ascii": "utf-8", "usascii": "utf-8", "utf16": "utf-16", "utf16le": "utf-16-le", "utf16be": "utf-16-be", "unicode": "utf-16",
    **{f"iso8859{n}": f"iso8859-{n}" for n in (*range(1, 12), *range(13, 17))}, "iso88598i": "iso8859-8", "iso88598e": "iso8859-8",
    "latin1": "iso8859-1", "visual": "iso8859-8", "logical": "iso8859-8",
    **{f"{name}125{n}": f"cp125{n}" for n in range(9) for name in ("windows", "cp", "xcp")}, "windows874": "cp874", "tis620": "cp874",
    "koi8r": "koi8-r", "koi8u": "koi8-u", "macintosh": "mac-roman",
    "gb2312": "gb18030", "gbk": "gb18030", "gb18030": "gb18030", "big5": "big5hkscs", "big5hkscs": "big5hkscs",
    "shiftjis": "cp932", "sjis": "cp932", "xsjis": "cp932", "windows31j": "cp932", "eucjp": "euc-jp", "iso2022jp": "iso2022-jp",
    "euckr": "cp949", "ksc56011987": "cp949", "cp949": "cp949",
}


def name(charset: str) -> str:
    """Python's name of the encoding a page or a mail names; UTF-8 for a name that is not one of these."""
    return _KNOWN.get(re.sub(r"[^a-z0-9]", "", str(charset or "")[:40].lower()), "utf-8")


def decode(body: bytes, charset: str) -> str:
    """``body`` as text, in the encoding named ``charset`` (:func:`name`); what does not fit becomes "�"."""
    if body.startswith(b"\xef\xbb\xbf"):
        return body[3:].decode("utf-8", "replace")
    if body.startswith((b"\xff\xfe", b"\xfe\xff")):
        return body.decode("utf-16", "replace")
    return body.decode(name(charset), "replace")
