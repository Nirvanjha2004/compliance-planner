"""How steady is the judge? Re-ask the coverage question on saved answers with the key points in reverse order
and count how many verdicts change. Writes nothing to the judge cache.
usage: python tools/judge_consistency.py reports/eval_<label>_dev.json
"""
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
from planner.evaluation import JUDGE_COVERAGE_SYSTEM, Evaluator, load_scenarios, render_answer, resolve_judge  # noqa: E402
from planner.cost import Ledger  # noqa: E402


async def main() -> None:
    rep = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    scns = {s["id"]: s for s in load_scenarios(ROOT / "eval" / "scenarios.jsonl")}
    st = build_state()
    st.gateway.strict_chain = True
    st.gateway.settings.rate_fallback_wait_s = st.gateway.settings.rate_wait_max_s = 150  # wait out the per-minute cap
    cfg = yaml.safe_load((ROOT / "config" / "app.yaml").read_text(encoding="utf-8")).get("eval", {}) or {}
    _, chain, _ = resolve_judge(st.gateway, cfg)
    ev = Evaluator(st.pipeline, chain, Ledger(float(cfg.get("judge_budget_usd", 5.0)), 2.0), use_cache=False)
    flips, total, rows = 0, 0, []
    for r in rep["results"]:
        if not r.get("score"):
            continue
        s = scns[r["id"]]
        kps = "\n".join(f"- {k['id']}: {k['text']}" for k in reversed(s["key_points"]))
        out = await ev._judge("judge_coverage", JUDGE_COVERAGE_SYSTEM,
                              f"Question: {s['scenario']}\n\nAnswer:\n{render_answer(r['answer'])}\n\nKey points:\n{kps}", 900)
        again = {x.get("id"): bool(x.get("covered")) for x in out.get("results", []) if isinstance(x, dict)}
        for k, v in r["score"]["key_points"].items():
            kind = [kp["kind"] for kp in s["key_points"] if kp["id"] == k][0]
            total += 1
            if k in again and again[k] != v["judged"]:
                flips += 1
                rows.append((r["id"], k, kind, v["judged"], again[k]))
    print(f"{flips} of {total} key-point verdicts changed when only the key-point order changed")
    for x in rows:
        print("  ", x, "(id, key point, kind, first verdict, second verdict)")
    print("spend", ev.judge_ledger.snapshot())


asyncio.run(main())
