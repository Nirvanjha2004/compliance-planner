"""Page-bounded chunking. A chunk never crosses a page, so it has exactly one page number."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, asdict

from .parsing import Page, doc_number
from .textnorm import clean, collapse_ws

CHUNKER_VERSION = "1"
MAX_CHARS = 1400
MIN_CHARS = 250
OVERLAP_MAX = 300

_MARKER_ONLY = re.compile(r"^\s*(\d+(?:\.\d+)*\.?|\(?[a-zA-Z0-9]{1,4}\)|[ivxIVX]+\.)\s*$")
_MARKER_START = re.compile(r"^\s*(\d+(?:\.\d+){1,}\.?|\d+\.|\([a-zA-Z0-9]{1,4}\)|[ivxIVX]+\.)\s+\S")
_PAGE_NO = re.compile(r"^\s*(page\s+\d+\s*(of\s*\d+)?|\d{1,3})\s*$", re.I)
_DOT_LEADER = re.compile(r"\.{5,}|…{3,}")


@dataclass
class Chunk:
    chunk_id: str
    document: str
    page: int
    ordinal: int
    text: str
    heading: str

    def to_dict(self) -> dict:
        return asdict(self)


def is_toc_page(text: str) -> bool:
    """Table-of-contents pages are mostly dot leaders; they pollute search, so skip them."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 8:
        return False
    return sum(1 for ln in lines if _DOT_LEADER.search(ln)) / len(lines) > 0.3


def repeated_lines(pages: list[Page]) -> set[str]:
    """Header/footer lines: short lines that repeat on at least half of the pages."""
    if len(pages) < 4:
        return set()
    counts: Counter[str] = Counter()
    for p in pages:
        counts.update({collapse_ws(ln) for ln in p.text.splitlines() if 0 < len(ln.strip()) < 100})
    return {ln for ln, c in counts.items() if c >= max(3, len(pages) * 0.5)}


def _units(text: str, boilerplate: set[str]) -> list[str]:
    """Split page text into clause-like units (a numbered clause with its continuation lines)."""
    units: list[list[str]] = []
    pending_marker = ""
    for raw in clean(text).splitlines():
        line = collapse_ws(raw)
        if not line or line in boilerplate or _PAGE_NO.match(line):
            continue
        if _MARKER_ONLY.match(line):
            pending_marker = line
            continue
        if pending_marker:
            units.append([pending_marker, line])
            pending_marker = ""
        elif _MARKER_START.match(line) or not units:
            units.append([line])
        else:
            units[-1].append(line)
    if pending_marker:
        units.append([pending_marker])
    return [" ".join(u) for u in units]


def _split_long(unit: str) -> list[str]:
    if len(unit) <= MAX_CHARS:
        return [unit]
    pieces, cur = [], ""
    for sent in re.split(r"(?<=[.;:])\s+", unit):
        if cur and len(cur) + len(sent) + 1 > MAX_CHARS:
            pieces.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        pieces.append(cur)
    out = []
    for piece in pieces:  # hard split if a single sentence is still too long
        while len(piece) > MAX_CHARS * 1.5:
            out.append(piece[:MAX_CHARS])
            piece = piece[MAX_CHARS:]
        out.append(piece)
    return out


def chunk_page(page: Page, boilerplate: set[str]) -> list[Chunk]:
    units = [u for raw in _units(page.text, boilerplate) for u in _split_long(raw)]
    groups: list[list[str]] = []
    cur: list[str] = []
    size = 0
    for u in units:
        if cur and size + len(u) > MAX_CHARS:
            groups.append(cur)
            tail = cur[-1]
            cur, size = ([tail], len(tail)) if len(tail) <= OVERLAP_MAX else ([], 0)
        cur.append(u)
        size += len(u) + 1
    if cur:
        groups.append(cur)
    if len(groups) > 1 and sum(len(u) for u in groups[-1]) < MIN_CHARS:  # fold a tiny tail
        tail = groups.pop()
        groups[-1].extend(u for u in tail if u not in groups[-1])
    num = doc_number(page.document)
    chunks = []
    for i, g in enumerate(groups, start=1):
        text = "\n".join(g)
        m = re.match(r"\s*(\d+(?:\.\d+)*\.?|\([a-zA-Z0-9]{1,4}\))", g[0])
        chunks.append(Chunk(f"{num}-p{page.page}-{i:02d}", page.document, page.page, i, text,
                            m.group(1) if m else ""))
    return chunks


def chunk_document(pages: list[Page]) -> tuple[list[Chunk], dict]:
    boilerplate = repeated_lines(pages)
    chunks: list[Chunk] = []
    skipped_toc = 0
    for p in pages:
        if is_toc_page(p.text):
            skipped_toc += 1
            continue
        chunks.extend(chunk_page(p, boilerplate))
    return chunks, {"pages": len(pages), "toc_pages_skipped": skipped_toc, "chunks": len(chunks),
                    "boilerplate_lines": len(boilerplate)}
