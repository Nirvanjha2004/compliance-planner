"""Run the evaluation: pipeline + independent judge over eval/scenarios.jsonl.

usage: python tools/run_eval.py --label baseline [--split dev|test|all] [--limit N] [--concurrency 3] [--no-cache]
Env:   BASELINE_MODEL=<model id>   model used on every step when config/selected.yaml does not exist
Writes reports/eval_<label>_<split>.json and appends a row to reports/eval_runs.csv
"""
import argparse
import asyncio
import csv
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
from planner.evaluation import Evaluator, aggregate, load_scenarios, resolve_judge, validate_scenarios  # noqa: E402


def _i(x):
    return "" if x != x else int(x)  # NaN when every scenario failed


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--split", default="dev")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--fresh-answers", action="store_true",
                    help="regenerate answers (a new sample of the same system) but keep cached judgements")
    ap.add_argument("--step-cache", action="store_true",
                    help="replay LLM steps whose exact input was seen before (e.g. analyze/extract when only the draft prompt changed)")
    ap.add_argument("--answers-only", action="store_true",
                    help="generate and cache the answers, skip the judge (score later with the same command without it)")
    ap.add_argument("--eval", default=str(ROOT / "eval" / "scenarios.jsonl"))
    a = ap.parse_args()

    rows = load_scenarios(Path(a.eval), a.split)
    if a.limit:
        rows = rows[:a.limit]
    problems = validate_scenarios(load_scenarios(Path(a.eval)), ROOT / "data" / "documents")
    if problems:
        sys.exit("scenario file problems:\n  " + "\n  ".join(problems))

    st = build_state()
    # Evaluation must measure the assigned models, so a busy model is waited for rather than swapped out.
    st.gateway.settings.rate_fallback_wait_s = st.gateway.settings.rate_wait_max_s = 150
    st.gateway.strict_chain = True  # measure the assigned models, not whichever one was free
    ev_cfg = yaml.safe_load((ROOT / "config" / "app.yaml").read_text(encoding="utf-8")).get("eval", {}) or {}
    judge, chain, _ = resolve_judge(st.gateway, ev_cfg)
    j_budget = float(ev_cfg.get("judge_budget_usd", 5.0))
    judge_ledger = Ledger(j_budget, max(2.0, st.settings.max_cost_per_request_usd))
    if a.step_cache:
        from planner.evaluation import DiskCache
        st.pipeline.step_cache = DiskCache("steps")
    ev = Evaluator(st.pipeline, chain, judge_ledger, use_cache=not a.no_cache)
    if a.fresh_answers:
        ev.answers = None

    models = {s: sm.model for s, sm in st.pipeline.step_models.items()}
    print(f"run '{a.label}' split={a.split} scenarios={len(rows)} models={models} judge={judge}")
    if a.answers_only:
        from planner.evaluation import signature
        sig, sem = signature(st.pipeline.step_models), asyncio.Semaphore(a.concurrency)

        async def gen(s):
            async with sem:
                rec = await ev.answer(s, sig)
                print(f"  {s['id']:4} " + (f"ok ${rec['cost_usd']:.4f} {rec['latency_ms']}ms" if not rec["error"]
                                          else f"ERROR {rec['error']['type']}: {rec['error']['message'][:100]}"))
        await asyncio.gather(*(gen(s) for s in rows))
        return
    results = await ev.run(rows, a.concurrency)
    agg = aggregate(results)
    if agg["failed"]:
        print(f"\n*** INVALID RUN: {agg['failed']} of {agg['scenarios']} scenarios failed (quota or provider errors). "
              "Accuracy below counts them as 0 and must NOT be compared with other runs. ***")
    print("\n" + json.dumps(agg, indent=2))
    print("judge spend:", judge_ledger.snapshot())

    out = ROOT / "reports" / f"eval_{a.label}_{a.split}.json"
    out.write_text(json.dumps({"label": a.label, "split": a.split, "models": models, "judge": judge,
                               "aggregate": agg, "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    csv_path = ROOT / "reports" / "eval_runs.csv"
    new = not csv_path.exists()
    with csv_path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["label", "split", "scenarios", "failed", "accuracy", "hallucination_rate", "raw_unsupported_rate",
                        "quality", "cost_per_answer_usd", "latency_p50_ms", "latency_p95_ms", "currency_ok_rate",
                        "open_flag_rate", "models"])
        w.writerow([a.label + (" (INVALID: failures)" if agg["failed"] else ""), a.split, agg["scenarios"], agg["failed"], f"{agg['accuracy']:.3f}",
                    f"{agg['hallucination_rate']:.3f}", f"{agg['raw_unsupported_rate']:.3f}", f"{agg['quality']:.3f}",
                    f"{agg['cost_per_answer_usd']:.5f}", _i(agg["latency_p50_ms"]), _i(agg["latency_p95_ms"]),
                    agg["currency_ok_rate"], agg["open_flag_rate"], json.dumps(models)])
    await st.gateway.aclose()


if __name__ == "__main__":
    asyncio.run(main())
