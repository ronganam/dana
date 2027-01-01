"""The headers of a file a user or a third party gave Dana, served back from Dana's own address.

A file the browser renders as a document (HTML, SVG, any XML) would run as a page of Dana, with the
sign-in of whoever opens it. So only kinds that carry no scripts are shown in the browser, the rest are
downloads, and every one but a PDF (whose viewer does not open in a sandbox) is sandboxed: a document of
no origin, with no scripts. A page still shows a picture of any kind with ``<img>`` (docs/access.md, "Enforcement").
"""

import re
import urllib.parse
from typing import Dict

_PDF = "application/pdf"
_SHOWN = {_PDF, "text/plain", "text/csv", "text/markdown", "image/jpeg", "image/jpg", "image/pjpeg", "image/png", "image/gif", "image/webp",
          "image/avif", "image/bmp", "image/heic", "image/heif"}
# No "+": a browser reads every "…+xml" type as a document.
_PLAYED = re.compile(r"(audio|video)/[a-z0-9.-]+")


def headers(mime: str, name: str = "", *, download: bool = False) -> Dict[str, str]:
    """The headers to serve a file of type ``mime`` with, shown in the browser when that is safe and not ``download``."""
    kind = mime.split(";")[0].strip().lower()
    shown = not download and (kind in _SHOWN or _PLAYED.fullmatch(kind) is not None)
    out = {
        "Content-Type": mime or "application/octet-stream",
        "Content-Disposition": "inline" if shown else "attachment",
        "X-Content-Type-Options": "nosniff",
    }
    if name:
        out["Content-Disposition"] += f"; filename*=UTF-8''{urllib.parse.quote(name)}"
    if kind != _PDF:
        out["Content-Security-Policy"] = "sandbox"
    return out
