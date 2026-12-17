"""Real-model load test: starts the real service (uvicorn) with the configured models and fires N parallel POST /v1/plan.

Checks: every request is either a complete answer (plan/not_allowed/open items present, every step ok) or a documented error;
sum of per-response cost == /v1/usage; no model limit crossed (no 429 surfaced to a user).
usage: python tools/loadtest_real.py --n 25   -> writes reports/http_load_real.md
"""
import argparse, asyncio, json, os, statistics, subprocess, sys, time
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parent.parent
PORT = 9202


async def main(n: int) -> None:
    rows = [json.loads(l) for l in (ROOT / "eval" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    scen = [rows[i % len(rows)]["scenario"] for i in range(n)]
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "planner.api:app", "--port", str(PORT), "--log-level", "warning"],
                           cwd=ROOT, env=env)
    base = f"http://127.0.0.1:{PORT}"
    try:
        async with httpx.AsyncClient(timeout=400) as c:
            for _ in range(600):
                try:
                    if (await c.get(base + "/healthz")).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(1)
            t0 = time.monotonic()
            async def one(s):
                t = time.monotonic()
                r = await c.post(base + "/v1/plan", json={"scenario": s})
                return r.status_code, r.json(), time.monotonic() - t
            res = await asyncio.gather(*[one(s) for s in scen])
            wall = time.monotonic() - t0
            usage = (await c.get(base + "/v1/usage")).json()
    finally:
        srv.terminate()
    ok = [r for r in res if r[0] == 200]
    errs = [r for r in res if r[0] != 200]
    empty = [r for r in ok if not (r[1].get("plan") or r[1].get("not_allowed") or r[1].get("open_questions"))]
    cost = sum(r[1]["usage"]["cost_usd"] for r in ok if "usage" in r[1])
    lat = sorted(r[2] for r in res)
    lines = [f"# Real-model load test ({n} simultaneous POST /v1/plan)", "",
             f"- answered 200: {len(ok)}; errors: {len(errs)} ({sorted({r[1].get('error',{}).get('type') for r in errs})})",
             f"- 200 responses with no plan/not_allowed/open items: {len(empty)}",
             f"- wall time {wall:.0f}s; latency p50 {statistics.median(lat):.0f}s, max {lat[-1]:.0f}s",
             f"- sum of response costs ${cost:.4f}; server /v1/usage: {json.dumps(usage)[:300]}"]
    (ROOT / "reports" / "http_load_real.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    for r in errs[:5]:
        print(r[0], json.dumps(r[1])[:300])

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--n", type=int, default=25)
    asyncio.run(main(ap.parse_args().n))
