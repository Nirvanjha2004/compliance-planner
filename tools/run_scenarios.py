"""Run scenarios through the real pipeline (real models) and print the answers.

usage: python tools/run_scenarios.py [--out reports/phase3_samples.json] [text of one scenario ...]
Without text it runs the three scenarios from the assignment.
"""
import asyncio
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner.api import build_state  # noqa: E402
from planner.errors import PlannerError  # noqa: E402

SAMPLES = [
    "A stockbroker wants to let its retail clients run their own Python strategies through its trading API. What must it do?",
    "A research analyst wants to sell a strategy whose logic is hidden from subscribers and that places orders for them automatically, through several brokers. How can this be done compliantly?",
    "A fintech app with no SEBI registration wants to place orders for its users through a broker's API using one shared API key. Is this possible, and if not, what is the nearest compliant setup?",
]


async def main() -> None:
    args = sys.argv[1:]
    out_path = ROOT / "reports" / "phase3_samples.json"
    if "--out" in args:
        i = args.index("--out")
        out_path = Path(args[i + 1])
        del args[i:i + 2]
    scenarios = args or SAMPLES
    st = build_state()
    results = []
    for sc in scenarios:
        req = st.ledger.open_request()
        print("=" * 100, "\nSCENARIO:", sc[:150])
        try:
            out, trace = await st.pipeline.run(sc, req)
        except PlannerError as e:
            print("ERROR", e.type, e.message)
            results.append({"scenario": sc, "error": e.to_body()})
            continue
        for p in out.plan:
            print(f"  PLAN  {p.step}\n        why: {p.why}")
            for c in p.citations:
                print(f"        [{c.document[:2]} p{c.page}] {c.quote[:110]}")
        for n in out.not_allowed:
            print(f"  NOT ALLOWED  {n.what}\n        instead: {n.alternative}")
            for c in n.citations:
                print(f"        [{c.document[:2]} p{c.page}] {c.quote[:110]}")
        for q in out.open_questions:
            print(f"  OPEN  {q.question}\n        why: {q.why_unclear}")
        u = out.usage
        print(f"  USAGE ${u.cost_usd:.5f} in={u.input_tokens} out={u.output_tokens} {u.latency_ms}ms "
              f"models={[(m.step, m.model) for m in u.models]}")
        print(f"  TRACE selected={trace.selected} dropped_claims={len(trace.dropped_claims)} "
              f"dropped_evidence={trace.dropped_evidence} repairs={trace.repairs} verify_skipped={trace.verify_skipped}")
        for d in trace.dropped_claims:
            print("     dropped:", d["reason"], "|", d["text"][:120])
        results.append({"scenario": sc, "response": out.model_dump(), "trace": trace.__dict__})
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nledger:", st.ledger.snapshot())
    await st.gateway.aclose()


if __name__ == "__main__":
    asyncio.run(main())
