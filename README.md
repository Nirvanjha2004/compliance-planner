# Compliance Planner

A RAG service over 16 SEBI/NSE documents. Given a business scenario it returns a cited `plan`, a `not_allowed` list with the nearest allowed alternative, and `open_questions` for anything the documents do not settle. Where documents conflict, the rule currently in force wins and the answer says which document it relied on.

Design and decisions: `SPEC.md`. Task status: `PLAN.md`. Problems met and fixed: `docs/incidents.md`.

## Quick start

```bash
cp .env.example .env            # set GROQ_API_KEY (never commit .env)
# put the 16 documents in data/documents/
docker compose up --build       # first start builds the index (~4 min on CPU)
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

`eval/scenarios.jsonl`: 27 scenarios (8 amended/superseded, 7 not-allowed, 5 open-question, 7 plain), split into dev (17) and test (10). Each has key points with gold (document, page) citations.

How each number is measured (an independent judge model, configured in `config/app.yaml`, never the drafting model):
- **Accuracy**: share of key points covered. A key point counts only if the judge says the answer states it and the answer cites at least one accepted gold page. Open-question points need only the judge's yes.
- **Hallucination rate**: claims are plan steps and not-allowed items in the final answer. A claim is hallucinated if it has no citation or the judge says its quote does not support it. We also report the rate before the pipeline's own verification dropped claims.
- **Quality** = mean over scenarios of accuracy × (1 − hallucination rate).
- **Cost per answer / latency**: from the request ledger and wall clock (judge cost is tracked separately). On the free tier latency includes waiting for rate limits.

## Optimize

`python -m planner.optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5` picks the cheapest model per step meeting the quality bar and writes `config/selected.yaml` and `reports/optimize.csv` (status: see `PLAN.md`).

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
python tools/loadtest_gateway.py   # 25+ parallel requests against a fake provider; writes reports/gateway_load.md
```
Tests use a fake provider, so they need no API key and cost nothing.
