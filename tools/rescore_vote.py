"""Re-score saved eval reports with a 3-vote judge: the original verdict (from the judge cache) plus two re-asks with
the key points in reversed and rotated order. A key point counts as covered if at least 2 of the 3 say so.
This only removes judge noise; answers are untouched.  usage: python tools/rescore_vote.py reports/eval_<label>_dev.json ...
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
from planner.cost import Ledger  # noqa: E402
from planner.evaluation import (JUDGE_COVERAGE_SYSTEM, DiskCache, Evaluator, aggregate, load_scenarios,  # noqa: E402
                                render_answer, resolve_judge, score)


def cov_map(out: dict) -> dict:
    return {x.get("id"): (bool(x.get("covered")),
                          x.get("items") if isinstance(x.get("items"), list) else None,
                          bool(x.get("contradicted", False)))
            for x in out.get("results", []) if isinstance(x, dict)}


async def main() -> None:
    scns = {s["id"]: s for s in load_scenarios(ROOT / "eval" / "scenarios.jsonl")}
    st = build_state()
    st.gateway.strict_chain = True
    st.gateway.settings.rate_fallback_wait_s = st.gateway.settings.rate_wait_max_s = 150  # wait out the per-minute cap
    cfg = yaml.safe_load((ROOT / "config" / "app.yaml").read_text(encoding="utf-8")).get("eval", {}) or {}
    _, chain, _ = resolve_judge(st.gateway, cfg)
    ev = Evaluator(st.pipeline, chain, Ledger(float(cfg.get("judge_budget_usd", 5.0)), 2.0), use_cache=True)
    for path in sys.argv[1:]:
        rep = json.loads(Path(path).read_text(encoding="utf-8"))
        rows = []
        for r in rep["results"]:
            if not r.get("score"):
                rows.append(r)
                continue
            s = scns[r["id"]]
            kps = s["key_points"]
            orders = [kps, list(reversed(kps)), kps[1:] + kps[:1]]
            maps = []
            for o in orders:
                text = "\n".join(f"- {k['id']}: {k['text']}" for k in o)
                out = await ev._judge("judge_coverage", JUDGE_COVERAGE_SYSTEM,
                                      f"Question: {s['scenario']}\n\nAnswer:\n{render_answer(r['answer'])}\n\nKey points:\n{text}", 900)
                maps.append(cov_map(out))
            vote = {}
            for k in kps:
                yes = [m[k["id"]] for m in maps if k["id"] in m and m[k["id"]][0]]
                contra = sum(1 for m in maps if k["id"] in m and len(m[k["id"]]) > 2 and m[k["id"]][2]) >= 2
                covered = len(yes) >= 2 and not contra
                items = next((r[1] for r in yes if r[1]), None) if covered else None
                vote[k["id"]] = (covered, items, contra)
            rows.append({**r, "score": score(s, r["answer"], r["trace"], vote, r["claim_verdicts"], ev._page_text)})
        agg = aggregate(rows)
        print(f"{rep['label']:24} single-judge {rep['aggregate']['quality']:.3f} -> 3-vote {agg['quality']:.3f}  "
              f"(failed {agg['failed']})  by category { {k: round(v, 2) for k, v in agg['accuracy_by_category'].items()} }")
    print("judge spend", ev.judge_ledger.snapshot())


asyncio.run(main())
