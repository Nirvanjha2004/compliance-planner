"""Local cross-encoder reranker (no API calls, no tokens, no rate limits).

A cross-encoder reads the question and the WHOLE passage together, so it orders candidates better than the
short previews the select model sees. It does not know which document is current, so its order is fused with
the search order and chunks from superseded documents keep their demotion.
"""
from __future__ import annotations

import threading

RERANK_MODEL = "jinaai/jina-reranker-v1-turbo-en"
RRF_K = 60
SUPERSEDED_FACTOR = 0.5   # same demotion as retrieval.py


def fuse(search_order: list[dict], rerank_scores: list[float]) -> list[dict]:
    """Reciprocal-rank fusion of the search order and the reranker order; superseded chunks are demoted."""
    by_score = sorted(range(len(search_order)), key=lambda i: -rerank_scores[i])
    rr_rank = {i: r for r, i in enumerate(by_score)}
    fused = []
    for i, chunk in enumerate(search_order):
        s = 1.0 / (RRF_K + i) + 1.0 / (RRF_K + rr_rank[i])
        if chunk.get("status") == "superseded":
            s *= SUPERSEDED_FACTOR
        fused.append((s, i, chunk))
    return [c for _, _, c in sorted(fused, key=lambda x: (-x[0], x[1]))]


class Reranker:
    def __init__(self, model: str = RERANK_MODEL, max_chars: int = 1400):
        self.model_name, self.max_chars = model, max_chars
        self._enc = None
        self._lock = threading.Lock()

    def _encoder(self):
        if self._enc is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
            self._enc = TextCrossEncoder(model_name=self.model_name)
        return self._enc

    def rerank(self, query: str, chunks: list[dict]) -> list[dict]:
        if len(chunks) < 2:
            return list(chunks)
        with self._lock:  # onnx session is shared across request threads
            scores = list(self._encoder().rerank(query, [c["text"][:self.max_chars] for c in chunks]))
        return fuse(chunks, scores)
