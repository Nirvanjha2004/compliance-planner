"""Measure extraction on its own: run analyze -> retrieve -> extract (no draft), then ask the judge which key points
the extracted facts state. This is the ceiling the draft step can reach.

usage: python tools/fact_recall.py --label X [--split dev] [--batch 8] [--extract-model gemini-3.1-lite] [--candidates 32]
Writes reports/facts_<label>_<split>.json
"""
import argparse
import asyncio
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import yaml  # noqa: E402

from planner.api import build_state  # noqa: E402
from planner.cost import Ledger  # noqa: E402
from planner.evaluation import JUDGE_COVERAGE_SYSTEM, DiskCache, Evaluator, load_scenarios, resolve_judge  # noqa: E402
from planner.pipeline import StepModel  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--split", default="dev")
    ap.add_argument("--batch", type=int)
    ap.add_argument("--candidates", type=int)
    ap.add_argument("--extract-model")
    ap.add_argument("--expand", type=int, help="neighbour chunks added around each candidate before extraction")
    ap.add_argument("--max-facts", type=int, help="cap on verified facts passed on")
    ap.add_argument("--max-chunks", type=int, help="cap on chunks read by extract after expansion")
    ap.add_argument("--concurrency", type=int, default=2)
    a = ap.parse_args()
    st = build_state()
    st.gateway.strict_chain = True
    st.gateway.settings.rate_fallback_wait_s = st.gateway.settings.rate_wait_max_s = 150
    p = st.pipeline
    p.step_cache = DiskCache("steps")
    if a.batch:
        p.cfg.extract_batch = a.batch
    if a.candidates:
        p.cfg.candidates = a.candidates
    if a.expand is not None:
        p.cfg.expand_neighbours = a.expand
    if a.max_facts:
        p.cfg.max_facts = a.max_facts
    if a.max_chunks:
        p.cfg.max_total_chunks = a.max_chunks
    if a.extract_model:
        p.step_models["extract"] = StepModel(a.extract_model)
    ev_cfg = yaml.safe_load((ROOT / "config" / "app.yaml").read_text(encoding="utf-8")).get("eval", {}) or {}
    _, chain, _ = resolve_judge(st.gateway, ev_cfg)
    ev = Evaluator(p, chain, Ledger(float(ev_cfg.get("judge_budget_usd", 5.0)), 2.0))
    rows = load_scenarios(ROOT / "eval" / "scenarios.jsonl", a.split)
    sem = asyncio.Semaphore(a.concurrency)
    out = []

    async def one(s):
        async with sem:
            facts, trace = await p.facts_only(s["scenario"], st.ledger.open_request())
            kps = [k for k in s["key_points"] if k["kind"] != "open_question"]
            listing = "PLAN:\n" + "\n".join(f"P{i}. {f['fact']}" for i, f in enumerate(facts, 1)) + "\nNOT ALLOWED:\nOPEN QUESTIONS:"
            kp_text = "\n".join(f"- {k['id']}: {k['text']}" for k in kps)
            cov = await ev._judge("judge_coverage", JUDGE_COVERAGE_SYSTEM,
                                  f"Question: {s['scenario']}\n\nAnswer:\n{listing}\n\nKey points:\n{kp_text}", 900)
            got = {r.get("id"): bool(r.get("covered")) for r in cov.get("results", []) if isinstance(r, dict)}
            stated = [k["id"] for k in kps if got.get(k["id"])]
            print(f"  {s['id']} facts={len(facts):2} dropped={trace.facts_dropped} stated {len(stated)}/{len(kps)} "
                  f"missing={[k['id'] for k in kps if not got.get(k['id'])]}")
            out.append({"id": s["id"], "facts": len(facts), "stated": stated, "kps": [k["id"] for k in kps],
                        "dropped": trace.facts_dropped})

    await asyncio.gather(*(one(s) for s in rows))
    n = sum(len(r["kps"]) for r in out)
    k = sum(len(r["stated"]) for r in out)
    print(f"fact recall {k}/{n} = {k / n:.3f}; mean facts {sum(r['facts'] for r in out) / len(out):.1f}; "
          f"answer spend ${st.ledger.snapshot()['spent_usd']:.4f}")
    (ROOT / "reports" / f"facts_{a.label}_{a.split}.json").write_text(json.dumps(
        {"label": a.label, "batch": p.cfg.extract_batch, "candidates": p.cfg.candidates,
         "extract_model": p.step_models["extract"].model, "expand": p.cfg.expand_neighbours,
         "max_chunks": p.cfg.max_total_chunks, "max_facts": p.cfg.max_facts, "recall": k / n, "results": out}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
