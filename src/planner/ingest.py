"""Build the search index: chunks.jsonl + FTS5 (BM25) + embedding matrix.

    python -m planner.ingest            # build if missing or stale
    python -m planner.ingest --force    # rebuild
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
import warnings
from pathlib import Path

import numpy as np

from .chunking import CHUNKER_VERSION, Chunk, chunk_document
from .parsing import parse_document
from .registry import ROOT, Registry

EMBED_MODEL = os.environ.get("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
DOCS_DIR = Path(os.environ.get("DOCS_DIR", ROOT / "data" / "documents"))
INDEX_DIR = Path(os.environ.get("INDEX_DIR", ROOT / "data" / "index"))


def corpus_hash(docs_dir: Path) -> str:
    h = hashlib.sha256()
    h.update(f"{CHUNKER_VERSION}|{EMBED_MODEL}".encode())
    for p in sorted(docs_dir.iterdir()):
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def get_embedder():
    from fastembed import TextEmbedding
    return TextEmbedding(model_name=EMBED_MODEL)


def embed_text(chunk: dict, title: str) -> str:
    return f"{title} (page {chunk['page']}): {chunk['text']}"


def build_index(docs_dir: Path = DOCS_DIR, index_dir: Path = INDEX_DIR, registry: Registry | None = None) -> dict:
    t0 = time.time()
    registry = registry or Registry.load()
    index_dir.mkdir(parents=True, exist_ok=True)
    chunks: list[Chunk] = []
    stats = {}
    for path in sorted(docs_dir.iterdir()):
        pages = parse_document(path)
        cks, st = chunk_document(pages)
        chunks.extend(cks)
        stats[path.name] = st
    rows = []
    for c in chunks:
        d = c.to_dict()
        info = registry.get(c.document)
        d.update(status=info.status, date=info.date, issuer=info.issuer, title=info.title)
        rows.append(d)
    with (index_dir / "chunks.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    db_path = index_dir / "fts.sqlite"
    if db_path.exists():
        db_path.unlink()
    db = sqlite3.connect(db_path)
    db.execute("CREATE VIRTUAL TABLE fts USING fts5(text, tokenize='porter unicode61')")
    db.executemany("INSERT INTO fts(rowid, text) VALUES (?, ?)", [(i, r["text"]) for i, r in enumerate(rows)])
    db.commit()
    db.close()

    embedder = get_embedder()
    vecs = np.array(list(embedder.embed([embed_text(r, r["title"]) for r in rows])), dtype=np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    np.save(index_dir / "vectors.npy", vecs)

    meta = {"corpus_hash": corpus_hash(docs_dir), "chunker_version": CHUNKER_VERSION,
            "embed_model": EMBED_MODEL, "n_chunks": len(rows), "build_seconds": round(time.time() - t0, 1),
            "per_document": stats}
    (index_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def index_is_fresh(docs_dir: Path = DOCS_DIR, index_dir: Path = INDEX_DIR) -> bool:
    meta_path = index_dir / "meta.json"
    if not meta_path.exists() or not (index_dir / "vectors.npy").exists():
        return False
    return json.loads(meta_path.read_text(encoding="utf-8")).get("corpus_hash") == corpus_hash(docs_dir)


def ensure_index() -> None:
    if not index_is_fresh():
        build_index()


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    if "--force" in sys.argv or not index_is_fresh():
        m = build_index()
        print(f"built index: {m['n_chunks']} chunks in {m['build_seconds']}s")
    else:
        print("index is fresh")
