"""Re-score saved eval reports against the current eval/scenarios.jsonl without calling any model.

The judge's outputs are replayed from data/cache/judge (same key as tools/run_eval.py builds), so after a change to
the gold citations every earlier run can be compared on the same yardstick.
usage: python tools/rescore.py reports/eval_<label>_<split>.json [...]
"""
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import yaml  # noqa: E402

from planner.evaluation import (JUDGE_COVERAGE_SYSTEM, DiskCache, aggregate, load_scenarios,  # noqa: E402
                                render_answer, score)
from planner.parsing import doc_number  # noqa: E402
from planner.retrieval import Retriever  # noqa: E402


def main() -> None:
    scns = {s["id"]: s for s in load_scenarios(ROOT / "eval" / "scenarios.jsonl")}
    cfg_judge = (yaml.safe_load((ROOT / "config" / "app.yaml").read_text(encoding="utf-8")).get("eval") or {}).get("judge_model")
    cache = DiskCache("judge")
    ret = Retriever()
    files = {doc_number(fn): fn for fn, _ in ret.page_text}
    page_text = lambda gp: ret.page_text.get((files.get(gp[0]), gp[1]))  # noqa: E731
    for path in sys.argv[1:]:
        rep = json.loads(Path(path).read_text(encoding="utf-8"))
        judge = rep.get("judge") or cfg_judge
        rows, missing = [], 0
        for r in rep["results"]:
            if not r.get("score"):
                rows.append(r)
                continue
            scn, a = scns[r["id"]], r["answer"]
            kps = "\n".join(f"- {k['id']}: {k['text']}" for k in scn["key_points"])
            user = f"Question: {scn['scenario']}\n\nAnswer:\n{render_answer(a)}\n\nKey points:\n{kps}"
            cov = cache.get(f"judge_coverage|{judge}|{JUDGE_COVERAGE_SYSTEM}|{user}")
            if cov is None:
                missing += 1
                rows.append(r)
                continue
            coverage = {x.get("id"): (bool(x.get("covered")), x.get("items") if isinstance(x.get("items"), list) else None)
                        for x in cov.get("results", []) if isinstance(x, dict)}
            rows.append({**r, "score": score(scn, a, r["trace"], coverage, r["claim_verdicts"], page_text)})
        agg = aggregate(rows)
        old = rep["aggregate"]
        print(f"{rep['label']:22} {rep['split']:4} quality {old['quality']:.3f} -> {agg['quality']:.3f}  "
              f"failed={agg['failed']} judge-cache-misses={missing}")


if __name__ == "__main__":
    main()
