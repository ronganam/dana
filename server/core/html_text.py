"""The readable text of an HTML document, with the standard library alone: what mail (addons/gmail/content.py) and
followed web pages (addons/pages/readable.py) are read with. Nothing is fetched and no script runs."""

import html
from html.parser import HTMLParser
import re
from typing import List, Optional, Tuple

LINK_MAX_CHARS = 300


class HtmlText(HTMLParser):
    """HTML as plain lines: text only, quoted blocks marked with ``>``, a
    link's address after its words (:attr:`SHOW_LINKS`). Scripts, styles and images are dropped."""

    SKIPPED = {"script", "style", "head", "title", "template", "noscript", "svg", "object", "iframe"}
    # Tags that end the line, and tags that also leave a blank line around them.
    LINES = {"div", "tr", "li", "section", "article", "header", "footer", "pre"}
    PARAGRAPHS = {"p", "table", "blockquote", "hr", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6"}
    SHOW_LINKS = True

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: List[str] = []
        self.line: List[str] = []
        self.line_depth = 0
        self.quote_depth = 0
        self.skipping = 0
        self.links: List[str] = []

    def _break(self, blank: bool = False) -> bool:
        """End the current line (``blank``: and leave an empty one after
        it). Returns whether the line had any text."""
        text = " ".join("".join(self.line).split())
        self.line = []
        if text:
            self.lines.append("> " * self.line_depth + text)
        if blank and self.lines and self.lines[-1] != "":
            self.lines.append("")
        return bool(text)

    def _block(self, tag: str) -> None:
        if tag in self.PARAGRAPHS:
            self._break(blank=True)
        elif tag in self.LINES:
            self._break()

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag in self.SKIPPED:
            self.skipping += 1
            return
        if self.skipping:
            return
        self._block(tag)
        if tag == "br" and not self._break():
            self.lines.append("")
        if tag == "blockquote":
            self.quote_depth += 1
        elif tag == "li":
            self.handle_data("- ")
        elif tag in ("td", "th"):
            self.handle_data(" ")
        elif tag == "a":
            self.links.append(next((v or "" for k, v in attrs if k == "href"), ""))

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIPPED:
            self.skipping = max(0, self.skipping - 1)
            return
        if self.skipping:
            return
        if tag == "a" and self.links:
            link = self.links.pop().strip()
            if (self.SHOW_LINKS and link.lower().startswith(("http://", "https://")) and len(link) <= LINK_MAX_CHARS
                    and link not in self._end_of_line(2 * LINK_MAX_CHARS)):
                self.handle_data(f" <{link}>")
        self._block(tag)
        if tag == "blockquote":
            self.quote_depth = max(0, self.quote_depth - 1)

    def _end_of_line(self, chars: int) -> str:
        """The last ``chars`` or so characters of the line so far (all of it at every link would take long)."""
        out: List[str] = []
        for piece in reversed(self.line):
            out.append(piece[-chars:])
            chars -= len(piece)
            if chars <= 0:
                break
        return "".join(reversed(out))

    def handle_data(self, data: str) -> None:
        if self.skipping:
            return
        if not self.line:
            self.line_depth = self.quote_depth
        self.line.append(data)

    def text(self) -> str:
        self._break()
        return "\n".join(self.lines)


def html_to_text(markup: str) -> str:
    """The readable text of an HTML body (standard library only; nothing is fetched)."""
    parser = HtmlText()
    try:
        parser.feed(markup)
        parser.close()
    except Exception:
        return html.unescape(re.sub(r"<[^>]{0,2000}>", " ", markup))
    return parser.text()
