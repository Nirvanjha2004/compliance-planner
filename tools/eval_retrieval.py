"""Phase 1 metrics: recall@k, MRR, currency accuracy, and the ablation table.

usage: python tools/eval_retrieval.py [--verbose]
Writes reports/retrieval_eval.json and reports/retrieval_eval.md.
"""
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner.ingest import ensure_index  # noqa: E402
from planner.retrieval import Retriever  # noqa: E402

KS = (5, 8, 15)
MODES = [("bm25", "bm25", False), ("dense", "dense", False),
         ("hybrid", "hybrid", False), ("hybrid + currency", "hybrid", True)]


def doc_of(hit) -> str:
    return hit.chunk["document"][:2]


def evaluate(retriever, gold, mode, currency, verbose=False):
    n = len(gold)
    recall = {k: 0.0 for k in KS}
    rr = 0.0
    cur_total = cur_ok = 0
    misses = []
    for g in gold:
        hits = retriever.search(g["query"], k=max(KS), mode=mode, currency=currency)
        pairs = [(doc_of(h), h.chunk["page"]) for h in hits]
        gold_pairs = {(d["doc"], p) for d in g["gold"] for p in d["pages"]}
        for k in KS:
            top = set(pairs[:k])
            # a gold "item" (doc entry) counts as found if any of its pages is in the top k
            found = sum(1 for d in g["gold"] if any((d["doc"], p) in top for p in d["pages"]))
            recall[k] += found / len(g["gold"])
        first = next((i for i, pr in enumerate(pairs, 1) if pr in gold_pairs), None)
        rr += 1 / first if first else 0
        if first is None or first > 8:
            misses.append((g["id"], g["query"], pairs[:5]))
        if "prefer" in g:
            cur_total += 1
            pref = next((i for i, h in enumerate(hits) if doc_of(h) == g["prefer"]), None)
            avoid = next((i for i, h in enumerate(hits) if doc_of(h) == g["avoid"]), None)
            if pref is not None and (avoid is None or pref < avoid):
                cur_ok += 1
            elif verbose:
                print(f"  currency miss {g['id']}: prefer rank={pref} avoid rank={avoid}")
    out = {f"recall@{k}": recall[k] / n for k in KS}
    out["mrr"] = rr / n
    out["currency_accuracy"] = cur_ok / cur_total if cur_total else None
    return out, misses


def main() -> None:
    verbose = "--verbose" in sys.argv
    ensure_index()
    retriever = Retriever()
    gold = [json.loads(line) for line in (ROOT / "eval" / "retrieval_gold.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    results = {}
    final_misses = []
    for label, mode, currency in MODES:
        res, misses = evaluate(retriever, gold, mode, currency, verbose and label == "hybrid + currency")
        results[label] = res
        if label == "hybrid + currency":
            final_misses = misses
    lines = ["| mode | recall@5 | recall@8 | recall@15 | MRR | currency acc. |", "|---|---|---|---|---|---|"]
    for label, r in results.items():
        cur = "n/a" if r["currency_accuracy"] is None else f"{r['currency_accuracy']:.2f}"
        lines.append(f"| {label} | {r['recall@5']:.2f} | {r['recall@8']:.2f} | {r['recall@15']:.2f} | {r['mrr']:.2f} | {cur} |")
    table = "\n".join(lines)
    print(f"{len(gold)} gold queries\n{table}")
    if final_misses:
        print("\nMisses for the final mode (first gold hit missing or beyond rank 8):")
        for i, q, pairs in final_misses:
            print(f"  {i}: {q}\n      got: {pairs}")
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "retrieval_eval.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (ROOT / "reports" / "retrieval_eval.md").write_text(table + "\n", encoding="utf-8")
    ok = results["hybrid + currency"]["recall@8"] >= 0.85 and (results["hybrid + currency"]["currency_accuracy"] or 0) >= 0.9
    print("\nPHASE 1 GATE (recall@8 >= 0.85 and currency >= 0.9):", "PASS" if ok else "FAIL")


if __name__ == "__main__":
    main()
