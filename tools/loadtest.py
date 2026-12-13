"""Phase 6 gate: HTTP load test of the real service (real retrieval and reranker, fake LLM provider).

Starts the fake provider in this process and `uvicorn planner.api:app` as a subprocess, pointed at the
fake through a temporary models.yaml (same model ids and prices as config/selected.yaml uses), then fires
N parallel POST /v1/plan requests and checks the books:

  * sum of per-response usage (cost, input, output tokens) == the server's /v1/usage == what the fake provider served
  * the fake provider's own rpm/tpm limits were never exceeded
  * every failure is the documented {"error":{"type","message"}} shape

usage: python tools/loadtest.py [--n 30] [--scenario normal|chaos|budget|all]
Writes reports/http_load.md
"""
import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
from planner.fake_provider import FakeProvider  # noqa: E402
from test_pipeline import script  # noqa: E402

FAKE_PORT, API_PORT = 9101, 9102   # shifted by 10 per case: a stopped server's port can stay bound for a while
MODELS = {"gemini-3.5-lite": (0.10, 0.40), "gemini-3.1-lite": (0.10, 0.40)}
RPM, TPM = 90, 400_000


def write_models(path: Path) -> None:
    ms = []
    for mid, (pi, po) in MODELS.items():
        ms.append({"id": mid, "api": "openai", "base_url": f"http://127.0.0.1:{FAKE_PORT}/v1", "api_key_env": "LOADTEST_KEY",
                   "model": mid, "price_per_million_tokens": {"input": pi, "output": po},
                   "limits": {"requests_per_minute": RPM, "tokens_per_minute": TPM}, "timeout_s": 5,
                   "fallback": [m for m in MODELS if m != mid]})
    path.write_text(yaml.safe_dump({"models": ms}), encoding="utf-8")


def start_fake(chaos: bool) -> tuple[FakeProvider, uvicorn.Server]:
    fp = FakeProvider()
    for mid in MODELS:
        fp.set(mid, reply_fn=script(), overhead_tokens=40, out_tokens=150, latency_s=0.15, rpm=RPM, tpm=TPM)
    if chaos:   # the primary model is broken: 500s, rate-limit errors and hangs
        fp.set("gemini-3.5-lite", faults=["500", "429", "hang", "500", "bad_json"] * 30)
    server = uvicorn.Server(uvicorn.Config(fp.app, host="127.0.0.1", port=FAKE_PORT, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return fp, server


def start_api(models_path: Path, total_budget: float, per_request: float) -> subprocess.Popen:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), MODELS_CONFIG=str(models_path), LOADTEST_KEY="x",
               TOTAL_BUDGET_USD=str(total_budget), MAX_COST_PER_REQUEST_USD=str(per_request), PYTHONIOENCODING="utf-8")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "planner.api:app", "--port", str(API_PORT), "--log-level", "warning"],
                         env=env, cwd=ROOT)
    for _ in range(240):
        try:
            if httpx.get(f"http://127.0.0.1:{API_PORT}/healthz", timeout=2).status_code == 200:
                return p
        except httpx.HTTPError:
            pass
        time.sleep(1)
    p.kill()
    raise SystemExit("API did not start")


async def fire(n: int, scenarios: list[str], max_cost: float | None) -> list[dict]:
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{API_PORT}", timeout=300,
                                 limits=httpx.Limits(max_connections=n)) as c:
        async def one(i: int) -> dict:
            body = {"scenario": scenarios[i % len(scenarios)]}
            if max_cost is not None:
                body["max_cost_usd"] = max_cost
            t = time.perf_counter()
            try:
                r = await c.post("/v1/plan", json=body)
                return {"status": r.status_code, "json": r.json(), "s": time.perf_counter() - t}
            except Exception as e:  # noqa: BLE001
                return {"status": 0, "json": {"error": {"type": "client", "message": repr(e)}}, "s": time.perf_counter() - t}
        return await asyncio.gather(*[one(i) for i in range(n)])


def run_case(name: str, n: int, chaos: bool, total_budget: float, per_request: float, max_cost: float | None) -> dict:
    global FAKE_PORT, API_PORT
    FAKE_PORT, API_PORT = FAKE_PORT + 10, API_PORT + 10
    scenarios = [json.loads(l)["scenario"] for l in (ROOT / "eval" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    mp = Path(tempfile.mkdtemp()) / "models.yaml"
    write_models(mp)
    fp, fserver = start_fake(chaos)
    api = start_api(mp, total_budget, per_request)
    try:
        t0 = time.perf_counter()
        res = asyncio.run(fire(n, scenarios, max_cost))
        wall = time.perf_counter() - t0
        snap = httpx.get(f"http://127.0.0.1:{API_PORT}/v1/usage").json()
    finally:
        api.terminate()
        api.wait(15)
        fserver.should_exit = True
    ok = [r for r in res if r["status"] == 200]
    bad = [r for r in res if r["status"] != 200]
    shape_ok = all(set(r["json"].keys()) == {"error"} and set(r["json"]["error"]) >= {"type", "message"} for r in bad)
    cost = round(sum(round(r["json"]["usage"]["cost_usd"] * 1e6) for r in ok))
    tin = sum(r["json"]["usage"]["input_tokens"] for r in ok)
    tout = sum(r["json"]["usage"]["output_tokens"] for r in ok)
    served = [sum(v[0] for v in fp.served_tokens.values()), sum(v[1] for v in fp.served_tokens.values())]
    lat = sorted(r["s"] for r in ok)
    types: dict[str, int] = {}
    for r in bad:
        types[r["json"]["error"]["type"]] = types.get(r["json"]["error"]["type"], 0) + 1
    out = {
        "case": name, "n": n, "ok": len(ok), "errors": types, "error_shape_ok": shape_ok, "wall_s": round(wall, 1),
        "p50_s": round(statistics.median(lat), 1) if lat else None, "p95_s": round(lat[int(len(lat) * .95) - 1], 1) if lat else None,
        "sum_response_cost_usd": cost / 1e6, "server_spent_usd": snap["spent_usd"],
        "sum_response_tokens": [tin, tout], "server_tokens": [snap["input_tokens"], snap["output_tokens"]],
        "fake_served_tokens": served, "fake_limit_violations": dict(fp.violations), "max_in_flight_at_provider": fp.max_in_flight,
        "provider_calls": len(fp.log), "reserved_usd_after": snap["reserved_usd"], "overruns": snap["overruns"],
        "total_budget_usd": total_budget,
    }
    out["books_balance"] = (abs(out["sum_response_cost_usd"] - snap["spent_usd"]) < 1e-9 and [tin, tout] == out["server_tokens"]
                            and out["server_tokens"] == served and not fp.violations and snap["reserved_usd"] == 0)
    if name == "chaos":   # timed-out calls are billed for their estimated input (the provider may have read the prompt)
        out["books_balance"] = (out["server_tokens"][1] == served[1] and out["server_tokens"][0] >= served[0]
                                and snap["reserved_usd"] == 0 and not fp.violations and shape_ok and snap["spent_usd"] >= out["sum_response_cost_usd"])
    if name == "budget":   # failed requests still spend what their completed calls cost, so only the ceiling is checked
        out["books_balance"] = snap["spent_usd"] <= total_budget and snap["reserved_usd"] == 0 and not fp.violations and shape_ok
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--scenario", default="all", choices=["normal", "chaos", "budget", "all"])
    a = ap.parse_args()
    cases = {"normal": dict(chaos=False, total_budget=5.0, per_request=0.10, max_cost=None),
             "chaos": dict(chaos=True, total_budget=5.0, per_request=0.10, max_cost=None),
             "budget": dict(chaos=False, total_budget=0.004, per_request=0.10, max_cost=0.002)}
    rows = []
    for name, kw in cases.items():
        if a.scenario in ("all", name):
            r = run_case(name, a.n, **kw)
            print(json.dumps(r, indent=1))
            rows.append(r)
    lines = ["# HTTP load test (real service, fake LLM provider)", "",
             "| case | n | ok | errors | wall s | p50 s | p95 s | response cost $ | server cost $ | tokens (responses = server = provider) | provider limit violations | books balance |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        tok = "yes" if r["sum_response_tokens"] == r["server_tokens"] == r["fake_served_tokens"] else f"responses {r['sum_response_tokens']} / server {r['server_tokens']} / provider {r['fake_served_tokens']}"
        lines.append(f"| {r['case']} | {r['n']} | {r['ok']} | {r['errors'] or '-'} | {r['wall_s']} | {r['p50_s']} | {r['p95_s']} | {r['sum_response_cost_usd']:.6f} | {r['server_spent_usd']:.6f} | {tok} | {r['fake_limit_violations'] or 0} | {'yes' if r['books_balance'] else 'NO'} |")
    (ROOT / "reports" / "http_load.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    sys.exit(0 if all(r["books_balance"] for r in rows) else 1)


if __name__ == "__main__":
    main()
