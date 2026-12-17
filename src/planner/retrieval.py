"""Hybrid retrieval: BM25 (FTS5) + dense vectors, fused with reciprocal rank fusion (RRF),
then a currency adjustment that demotes chunks from superseded documents."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .ingest import INDEX_DIR, get_embedder

RRF_K = 60
CANDIDATES = 40
SUPERSEDED_FACTOR = 0.5

_STOP = set("""a an the of to in on for and or is are be by with as at it its this that these those from
what which who whom how when where why can may must shall should would could do does did not no any
all if than then there their they them i we you your our""".split())


@dataclass
class Hit:
    chunk: dict
    score: float
    bm25_rank: int | None = None
    dense_rank: int | None = None

    @property
    def chunk_id(self) -> str:
        return self.chunk["chunk_id"]


def _fts_query(q: str) -> str:
    toks = [t for t in re.findall(r"[A-Za-z0-9]+", q.lower()) if t not in _STOP and len(t) > 1]
    return " OR ".join(f'"{t}"' for t in dict.fromkeys(toks))


class Retriever:
    def __init__(self, index_dir: Path = INDEX_DIR):
        self.chunks = [json.loads(line) for line in (index_dir / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
        self.by_id = {c["chunk_id"]: c for c in self.chunks}
        pages: dict[tuple[str, int], list[str]] = {}
        for c in self.chunks:
            pages.setdefault((c["document"], c["page"]), []).append(c["text"])
        self.page_text = {k: "\n".join(v) for k, v in pages.items()}  # quote verification target
        self._pos = {c["chunk_id"]: i for i, c in enumerate(self.chunks)}  # chunks.jsonl is in reading order
        self._doc_indices: dict[str, list[int]] = {}
        self._page_chunks: dict[tuple[str, int], list[dict]] = {}
        for idx, c in enumerate(self.chunks):
            self._doc_indices.setdefault(c["document"], []).append(idx)
            self._page_chunks.setdefault((c["document"], c["page"]), []).append(c)
        self.vectors = np.load(index_dir / "vectors.npy")
        self.db = sqlite3.connect(index_dir / "fts.sqlite", check_same_thread=False)
        self._embedder = None
        self._lock = threading.Lock()

    def neighbours(self, chunk_id: str, n: int = 1) -> list[dict]:
        """The `n` chunks before and after `chunk_id` in reading order, same document only (page breaks allowed)."""
        i = self._pos.get(chunk_id)
        if i is None:
            return []
        doc = self.chunks[i]["document"]
        return [self.chunks[j] for j in range(max(0, i - n), min(len(self.chunks), i + n + 1))
                if j != i and self.chunks[j]["document"] == doc]

    def same_page(self, document: str, page: int) -> list[dict]:
        """All chunks on `(document, page)` in reading order (captures page-bottom amendment footnotes)."""
        return list(self._page_chunks.get((document, page), []))

    def top_in_doc(self, query: str, document: str, k: int = 3) -> list[dict]:
        """Top `k` chunks inside a specific amending/superseding document matching `query`."""
        idxs = self._doc_indices.get(document)
        if not idxs:
            return []
        with self._lock:
            v = self._embed_query(query)
        sims = self.vectors[idxs] @ v
        q_toks = {t for t in re.findall(r"[a-z0-9]+", query.lower()) if t not in _STOP and len(t) > 2}
        scored = []
        for pos, idx in enumerate(idxs):
            lex = 0.0
            if q_toks:
                c_toks = set(re.findall(r"[a-z0-9]+", self.chunks[idx]["text"].lower()))
                lex = 0.15 * (len(q_toks & c_toks) / len(q_toks))
            scored.append((float(sims[pos]) + lex, idx))
        scored.sort(key=lambda x: -x[0])
        return [self.chunks[idx] for _, idx in scored[:k]]

    def _embed_query(self, q: str) -> np.ndarray:
        if self._embedder is None:
            self._embedder = get_embedder()
        v = np.array(list(self._embedder.query_embed(q))[0], dtype=np.float32)
        return v / np.linalg.norm(v)

    def bm25(self, q: str, n: int = CANDIDATES) -> list[int]:
        fq = _fts_query(q)
        if not fq:
            return []
        cur = self.db.execute("SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT ?", (fq, n))
        return [r[0] for r in cur.fetchall()]

    def dense(self, q: str, n: int = CANDIDATES) -> list[int]:
        sims = self.vectors @ self._embed_query(q)
        return list(np.argsort(-sims)[:n])

    def search(self, query: str | list[str], k: int = 8, mode: str = "hybrid", currency: bool = True) -> list[Hit]:
        """mode: bm25 | dense | hybrid. `query` may be a list (e.g. sub-questions): rankings are fused.
        Thread-safe: the sqlite connection and the embedder are shared, so searches take turns (milliseconds each)."""
        with self._lock:
            return self._search(query, k, mode, currency)

    def _search(self, query: str | list[str], k: int, mode: str, currency: bool) -> list[Hit]:
        queries = [query] if isinstance(query, str) else list(query)
        scores: dict[int, float] = {}
        ranks_b: dict[int, int] = {}
        ranks_d: dict[int, int] = {}
        for q in queries:
            if mode in ("bm25", "hybrid"):
                for r, i in enumerate(self.bm25(q)):
                    scores[i] = scores.get(i, 0.0) + 1.0 / (RRF_K + r + 1)
                    ranks_b[i] = min(ranks_b.get(i, 10**9), r + 1)
            if mode in ("dense", "hybrid"):
                for r, i in enumerate(self.dense(q)):
                    scores[int(i)] = scores.get(int(i), 0.0) + 1.0 / (RRF_K + r + 1)
                    ranks_d[int(i)] = min(ranks_d.get(int(i), 10**9), r + 1)
        if currency:
            for i in scores:
                if self.chunks[i]["status"] == "superseded":
                    scores[i] *= SUPERSEDED_FACTOR
        top = sorted(scores.items(), key=lambda kv: -kv[1])[:k]
        return [Hit(self.chunks[i], s, ranks_b.get(i), ranks_d.get(i)) for i, s in top]
