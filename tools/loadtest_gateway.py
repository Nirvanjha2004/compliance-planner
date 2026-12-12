"""Phase 2 gate: parallel load through the gateway against the in-process fake provider.

Each simulated request makes 4 LLM calls (one per pipeline step), like the real pipeline.

usage: python tools/loadtest_gateway.py [--n 25] [--chaos] [--tight-budget]
Writes the result row to reports/gateway_load.md
"""
import argparse
import asyncio
import statistics
import sys
import time
import warnings
from decimal import Decimal
from pathlib import Path

import httpx

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner.config import ModelCfg, Settings  # noqa: E402
from planner.cost import Ledger  # noqa: E402
from planner.errors import PlannerError  # noqa: E402
from planner.fake_provider import FakeProvider  # noqa: E402
from planner.gateway import Gateway  # noqa: E402

STEPS = ["analyze", "select", "draft", "verify"]


def cfg(mid, price, rpm, tpm):
    return ModelCfg(id=mid, api="openai", base_url="http://fake/v1", api_key_env="LOADTEST_KEY", model=mid,
                    price_in=Decimal(str(price[0])), price_out=Decimal(str(price[1])), rpm=rpm, tpm=tpm, timeout_s=2.0)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=25)
    ap.add_argument("--chaos", action="store_true", help="primary model fails 60%% of calls and hangs sometimes")
    ap.add_argument("--tight-budget", action="store_true")
    a = ap.parse_args()
    import os
    os.environ["LOADTEST_KEY"] = "x"

    window = 2.0  # scaled-down "minute" so the test is quick; provider and gateway use the same window
    fp = FakeProvider()
    for mid, rpm, tpm in [("small", 40, 20000), ("big", 20, 12000)]:
        fp.set(mid, rpm=rpm, tpm=tpm, window_s=window, latency_s=0.05, overhead_tokens=60, out_tokens=100)
    if a.chaos:
        fp.set("small", faults=["500", "429", "hang"] * 60, latency_s=0.05, overhead_tokens=60, out_tokens=100,
               rpm=40, tpm=20000, window_s=window)
    models = {"small": cfg("small", (0.075, 0.3), 40, 20000), "big": cfg("big", (0.15, 0.6), 20, 12000)}
    total = 0.0004 if a.tight_budget else 100.0
    s = Settings(total_budget_usd=total, max_cost_per_request_usd=1.0, rate_window_s=window, rate_wait_max_s=120,
                 max_concurrency=25, backoff_base_s=0.01, backoff_cap_s=0.1, max_attempts=3)
    for m in models.values():
        m.timeout_s = 0.5 if a.chaos else 2.0
    led = Ledger(total, 1.0)
    gw = Gateway(models, s, led, httpx.AsyncClient(transport=httpx.ASGITransport(app=fp.app)))

    lat, errors, reqs, fallbacks = [], {}, [], 0

    async def one(i):
        nonlocal fallbacks
        req = led.open_request()
        reqs.append(req)
        t0 = time.monotonic()
        try:
            for step in STEPS:
                r = await gw.complete(step=step, chain=gw.chain_for("small"), system="sys", user=f"{step} {i}",
                                      max_tokens=100, temperature=0, request=req)
                fallbacks += r.fell_back
            lat.append(time.monotonic() - t0)
        except PlannerError as e:
            errors[e.type] = errors.get(e.type, 0) + 1

    t0 = time.monotonic()
    await asyncio.gather(*(one(i) for i in range(a.n)))
    wall = time.monotonic() - t0
    snap = led.snapshot()
    sum_req = sum(r.spent for r in reqs)
    ok_cost = led.spent == sum_req
    ok_tok = led.input_tokens == sum(r.input_tokens for r in reqs) and led.output_tokens == sum(r.output_tokens for r in reqs)
    viol = sum(fp.violations.values())
    lat.sort()
    p = lambda q: lat[min(len(lat) - 1, int(q * len(lat)))] * 1000 if lat else float("nan")
    mode = "chaos" if a.chaos else ("tight budget" if a.tight_budget else "normal")
    row = (f"| {a.n} | {mode} | {len(lat)}/{a.n} | {errors or '-'} | {viol} | {fp.max_in_flight} | {fallbacks} | "
           f"{p(0.5):.0f} / {p(0.95):.0f} | {'exact' if ok_cost and ok_tok else 'MISMATCH'} | "
           f"${snap['spent_usd']:.6f} of ${snap['total_budget_usd']:.4f} | {wall:.1f}s |")
    print(row)
    out = ROOT / "reports" / "gateway_load.md"
    if not out.exists():
        out.write_text("| parallel | mode | completed | errors | provider-limit violations | max in flight | fallbacks | "
                       "p50 / p95 ms | cost & token totals | spent | wall |\n|---|---|---|---|---|---|---|---|---|---|---|\n", encoding="utf-8")
    with out.open("a", encoding="utf-8") as f:
        f.write(row + "\n")
    assert ok_cost and ok_tok, "ledger totals do not match the sum of per-request totals"
    assert snap["spent_usd"] <= snap["total_budget_usd"] + 1e-9 or snap["overruns"], "overspent"
    assert led.reserved == 0, "reservation leak"
    await gw.aclose()


if __name__ == "__main__":
    asyncio.run(main())
