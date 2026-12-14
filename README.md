# Compliance Planner

A RAG service over 16 SEBI/NSE documents. Given a business scenario it returns a cited `plan`, a `not_allowed` list with the nearest allowed alternative, and `open_questions` for anything the documents do not settle. Where documents conflict, the rule currently in force wins and the answer says which document it relied on.

Design and decisions: `SPEC.md`. Task status: `PLAN.md`. Problems met and fixed: `docs/incidents.md`.

## Quick start

```bash
cp .env.example .env            # set GROQ_API_KEY (never commit .env)
# put the 16 documents in data/documents/
docker compose up --build       # first start builds the index and downloads ~200 MB of local models: about 13 min on a laptop CPU, the service answers once it is done
curl -s localhost:8000/v1/plan -H 'content-type: application/json' \
  -d '{"scenario":"A broker wants to let retail clients run their own Python strategies through its API.","max_cost_usd":0.05}'
```

Without Docker: `python -m venv .venv && .venv/Scripts/pip install -r requirements.txt` then
`PYTHONPATH=src python -m uvicorn planner.api:app --port 8000`.

## API

`POST /v1/plan` body `{"scenario": str, "max_cost_usd": float?}` returns
`{plan[{step, why, citations[{document, page, quote}]}], not_allowed[{what, alternative, citations}], open_questions[{question, why_unclear}], usage{cost_usd, input_tokens, output_tokens, latency_ms, models[{step, model}]}}`.

Errors are `{"error": {"type", "message"}}`: `invalid_request` 422, `budget_exceeded` 402, `rate_limited` 429, `timeout` 504, `upstream_error` 502. Also `GET /healthz` and `GET /v1/usage` (spend so far).
Every citation quote is verified to appear verbatim on the cited page; claims that fail are dropped and reported as open questions.

## Configuration (models are plugged in by config only)

`config/models.yaml` lists models: `id, api (openai|anthropic), base_url, api_key_env, model, price_per_million_tokens, limits, fallback`. Adding a model needs no code change. Pipeline settings are in `config/app.yaml` (steps, token limits, retrieval sizes, the eval judge). Money and concurrency limits are environment variables (see `.env.example`): `MAX_COST_PER_REQUEST_USD`, `TOTAL_BUDGET_USD`, `MAX_CONCURRENCY`, retry/backoff and circuit-breaker settings.

Which model runs which step is read from `config/selected.yaml` (written by `optimize`); if it does not exist, `BASELINE_MODEL` (or the priciest configured model) is used for every step.

## Evaluation

```bash
python tools/run_eval.py --label mine --split dev      # or test / all; writes reports/eval_mine_dev.json
python tools/eval_retrieval.py                         # retrieval-only metrics
```

`eval/scenarios.jsonl`: 28 scenarios, split into dev (17, used for tuning) and test (11, held out). The assignment asks for 20+ scenarios; the whole file is 28, and results are reported per split and combined. Each has key points with gold (document, page) citations.

How each number is measured (an independent judge model, configured in `config/app.yaml`, never the drafting model):
- **Accuracy**: share of key points covered. A key point counts only if the judge says the answer states it and the answer cites at least one accepted gold page. Open-question points need only the judge's yes.
- **Hallucination rate**: claims are plan steps and not-allowed items in the final answer. A claim is hallucinated if it has no citation or the judge says its quote does not support it. We also report the rate before the pipeline's own verification dropped claims.
- **Quality** = mean over scenarios of accuracy × (1 − hallucination rate).
- **Cost per answer / latency**: from the request ledger and wall clock (judge cost is tracked separately). On the free tier latency includes waiting for rate limits.

## Optimize

```
python -m planner.optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5
```

Picks the cheapest model per step that meets the quality bar and writes `config/selected.yaml` (read by the service at start-up) and `reports/optimize.csv` (one row per evaluation). Quality is the eval's quality (key-point coverage x (1 - hallucination rate), see "Evaluation").

How it searches (the full grid is `models ** steps`, so it does not try them all):
1. **Preflight**: pings each configured model; drops dead ones and ones whose daily request cap is too small; the judge model is never a candidate (it would grade its own work and shares its quota).
2. **Anchor**: all steps on the strongest model (by price; falls back to the next one if a quota error stops it). If it is below the bar the search still runs, trying every other model per step, and the result is flagged `below_bar: true`.
3. **Step cache**: an LLM step is cached on (step, model, input), so changing only the draft model re-uses analyze and select replies; cached steps' cost is replayed so cost per answer stays honest.
4. **Coordinate descent, costliest step first**: each candidate is screened on 6 scenarios (spread over the categories) and only survivors get a full dev evaluation. Unless the bar is missed, a model that fails the screen stops the search for cheaper ones on that step.
5. **Budget guard**: answers and judge calls are billed to two ledgers whose caps add up to `--budget-usd`; an evaluation that the observed spend says cannot finish is not started (`budget_exhausted: true`).
6. **Validation**: the winner is re-run on the test split and reported next to its dev score. `--skip-test` keeps the test split untouched while you experiment.

Useful flags: `--models a,b,c` / `--exclude-models x` (restrict the search; free-tier Groq models cannot sustain the draft step), `--limit N` (fewer dev scenarios for a trial), `--max-passes`, `--concurrency`.

Exit code: 0 = bar met, 2 = best found is below the bar (the file is still written), 3 = no model could finish an evaluation (quota).

Quotas decide what is feasible on free tiers: see `docs/incidents.md` (I-017, I-026) before a long run. The step cache and the eval caches live in `data/cache/` (git-ignored); delete the folder to force fresh calls.

## Python client

```bash
pip install ./client
```
```python
from compliance_planner_client import PlannerClient, AsyncPlannerClient, BudgetExceededError
with PlannerClient("http://localhost:8000") as c:
    r = c.plan("A broker wants ...", max_cost_usd=0.05)
```
Typed exceptions per error type; 429/502/504 and connection errors are retried with backoff, 402/422 never.

## Tests

```bash
python -m pytest tests -q          # service: parsing, retrieval, cost ledger, limiter, gateway, pipeline, eval scoring
python -m pytest client/tests -q   # client library
python tools/loadtest.py            # HTTP load: 30 parallel requests, normal / chaos / budget cases; writes reports/http_load.md
python tools/loadtest_gateway.py   # 25+ parallel requests against a fake provider; writes reports/gateway_load.md
```
Tests use a fake provider, so they need no API key and cost nothing.
