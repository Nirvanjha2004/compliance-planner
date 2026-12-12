"""Text normalisation shared by chunking, indexing and quote verification.

Quote verification uses `squash`: casefold and keep only letters and digits. That makes a
quote robust to line-break hyphenation, whitespace, smart quotes, dashes and ligatures, while
still requiring every word of the quote to appear, in order, in the cited text.
"""
from __future__ import annotations

import re
import unicodedata

_ZERO_WIDTH = dict.fromkeys(map(ord, "­​‌‍﻿"), None)
_PUNCT_MAP = {
    ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"',
    ord("‐"): "-", ord("‑"): "-", ord("‒"): "-", ord("–"): "-", ord("—"): "-", ord("−"): "-", ord(" "): " ",
}
MIN_QUOTE_ALNUM = 20


def clean(text: str) -> str:
    """Readable normalisation: NFKC (fixes ligatures such as 'fl'), unify quotes/dashes."""
    text = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH)
    return text.translate(_PUNCT_MAP)


def collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def squash(text: str) -> str:
    text = clean(text).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def quote_in_text(quote: str, text: str) -> bool:
    """True if `quote` appears verbatim (modulo whitespace/punctuation/case) in `text`."""
    q = squash(quote)
    if len(q) < MIN_QUOTE_ALNUM:
        return False
    return q in squash(text)
