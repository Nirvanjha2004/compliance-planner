"""Page-accurate text extraction for PDF and DOCX.

Every extractor returns a list of Page(document, page, text, basis).
`basis` records how the page number was derived:
  pdf        - real PDF page index (1-based)
  docx_break - DOCX split on Word page-break markers
  synthetic  - DOCX had no markers, split by size (see SPEC D3)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from docx import Document
from docx.oxml.ns import qn

SYNTHETIC_PAGE_CHARS = 3000


@dataclass
class Page:
    document: str
    page: int
    text: str
    basis: str


def parse_pdf(path: Path) -> list[Page]:
    pages: list[Page] = []
    with pymupdf.open(path) as doc:
        for i, p in enumerate(doc, start=1):
            pages.append(Page(path.name, i, p.get_text("text"), "pdf"))
    return pages


def _iter_block_texts(doc: Document):
    """Yield (text, has_page_break_before) for paragraphs and table rows, in order."""
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            text = "".join(t.text or "" for t in child.iter(qn("w:t")))
            brk = any(True for _ in child.iter(qn("w:lastRenderedPageBreak")))
            for br in child.iter(qn("w:br")):
                if br.get(qn("w:type")) == "page":
                    brk = True
            yield text, brk
        elif child.tag == qn("w:tbl"):
            for tr in child.iter(qn("w:tr")):
                cells = []
                for tc in tr.iter(qn("w:tc")):
                    cells.append(" ".join(t.text or "" for t in tc.iter(qn("w:t"))))
                yield " | ".join(cells), False


def parse_docx(path: Path) -> list[Page]:
    doc = Document(path)
    blocks = list(_iter_block_texts(doc))
    has_markers = any(b for _, b in blocks)
    pages: list[Page] = []
    if has_markers:
        cur: list[str] = []
        for text, brk in blocks:
            if brk and cur:
                pages.append("\n".join(cur))
                cur = []
            cur.append(text)
        if cur:
            pages.append("\n".join(cur))
        return [Page(path.name, i, t, "docx_break") for i, t in enumerate(pages, 1)]
    cur, size = [], 0
    out: list[str] = []
    for text, _ in blocks:
        if size + len(text) > SYNTHETIC_PAGE_CHARS and cur:
            out.append("\n".join(cur))
            cur, size = [], 0
        cur.append(text)
        size += len(text) + 1
    if cur:
        out.append("\n".join(cur))
    return [Page(path.name, i, t, "synthetic") for i, t in enumerate(out, 1)]


def parse_document(path: Path) -> list[Page]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return parse_pdf(path)
    if suffix == ".docx":
        return parse_docx(path)
    raise ValueError(f"unsupported file type: {path}")


def doc_number(name: str) -> str:
    m = re.match(r"(\d+)_", name)
    return m.group(1) if m else name
