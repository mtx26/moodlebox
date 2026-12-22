# Follows the approach of moodle-mcp 0.1.0 (MIT License): see NOTICE.
"""Plain text out of what Moodle holds, for the MCP tools: its HTML (descriptions, pages,
messages) and its files (PDF, DOCX, PPTX, plain text)."""

import html
import io
import re
import zipfile
from html.parser import HTMLParser

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from moodlebox.language import texts

BLOCKS = frozenset(
    {"p", "div", "tr", "ul", "ol", "table", "section", "blockquote", "pre"}
    | {"h1", "h2", "h3", "h4", "h5", "h6"}
)
"""The HTML elements that start and end a line."""
HIDDEN = frozenset({"script", "style"})
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.link: str | None = None
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in HIDDEN:
            self.hidden += 1
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in BLOCKS or tag == "br":  # br only here: <br/> is one line break, not two
            self.parts.append("\n")
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            self.link = href if href.startswith(("http://", "https://")) else None

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN:
            self.hidden -= 1
        elif tag in BLOCKS:
            self.parts.append("\n")
        elif tag == "a" and self.link:
            self.parts.append(f" ({self.link})")
            self.link = None

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def html_text(value: str | None) -> str:
    """Moodle's HTML as text: a block per line, a blank line between paragraphs, ``- `` before
    a list item, a link's address after its text."""
    if not value:
        return ""
    parser = _Text()
    parser.feed(value)
    parser.close()
    text = re.sub(r"[ \t\xa0]+", " ", "".join(parser.parts))
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def file_text(data: bytes, kind: str) -> str:
    """The text of a file Moodle sent with the type ``kind``; ``ValueError`` for a type it does
    not read or a file it cannot read. A PDF's pages and a presentation's slides are numbered."""
    if kind == "application/pdf":
        try:
            pages = PdfReader(io.BytesIO(data)).pages
            return "\n\n".join(
                f"[page {n}]\n{page.extract_text()}" for n, page in enumerate(pages, 1)
            )
        except PyPdfError as exc:  # not a PDF, damaged, or locked by a password
            raise ValueError(texts().pdf_unreadable) from exc
    if kind in (DOCX, PPTX):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if kind == DOCX:
                    return _xml_text(archive.read("word/document.xml"))
                slides = {
                    int(match[1]): name
                    for name in archive.namelist()
                    if (match := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name))
                }
                return "\n\n".join(
                    f"{texts().slide.format(n=n)}\n{_xml_text(archive.read(slides[n]))}"
                    for n in sorted(slides)
                )
        except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as exc:  # not a ZIP, no text
            raise ValueError(texts().office_unreadable) from exc
    if kind.startswith("text/"):
        return data.decode("utf-8", "replace")
    raise ValueError(texts().file_unread.format(type=kind or texts().unknown))


def _xml_text(xml: bytes) -> str:
    """The text of an Office XML part: a line per paragraph or line break. ``[^<>]``, not
    ``[^>]``: the same matches in valid XML, but a ``<`` never closed costs linear time, not
    quadratic."""
    text = re.sub(r"</[wa]:p>|<[wa]:br\b[^<>]*>", "\n", xml.decode("utf-8"))
    return html.unescape(re.sub(r"<[^<>]+>", "", text)).strip()
