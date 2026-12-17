# Compliance Planner

A cited, budget-safe RAG service over 16 SEBI and NSE algorithmic-trading documents (~640 pages, PDF and Word). Given a business scenario, it returns a compliant `plan`, a `not_allowed` list with the nearest allowed alternative, and `open_questions` for points the documents genuinely do not settle. Where documents conflict, the rule currently in force wins and the answer names the governing document.

Design and decisions: `SPEC.md`. Precedence rules: `docs/precedence.md`. Incident log: `docs/incidents.md`. Write-up PDF: `docs/writeup.pdf`.

---

## 1. Quick Start

### With Docker (one command)

```bash
cp .env.example .env
# Fill in OPENROUTER_API_KEY (the shipped config/selected.yaml uses deepseek-v4-flash on OpenRouter) in .env;
# GEMINI_API_KEY / GROQ_API_KEY are only needed if you select those models in config/models.yaml
# (or set whichever api_key_env variables your own config/models.yaml entries use).
# Ensure the 16 documents are in data/documents/.

docker compose up --build
```

*(First start on a clean folder without `data/index/` builds the hybrid index and downloads ~200 MB of local embedding/reranker models — ~13 min on a laptop CPU; once `/healthz` returns 200, queries answer immediately.)*

```bash
curl -s http://localhost:8000/v1/plan -H "content-type: application/json" \
  -d '{"scenario":"A stockbroker wants to let its retail clients run their own Python strategies through its trading API. What must it do?","max_cost_usd":0.50}'
```

### Without Docker (Local Virtual Environment)

```bash
cp .env.example .env            # set OPENROUTER_API_KEY (or your own models' keys)
python -m venv .venv

# Activate on Linux / macOS:
source .venv/bin/activate
# Activate on Windows PowerShell:
# .\.venv\Scripts\Activate.ps1

pip install -e .
pip install ./client

uvicorn planner.api:app --host 0.0.0.0 --port 8000
```

`pip install -e .` installs the `planner` package and puts the `optimize` CLI command directly on your `PATH` (so no `PYTHONPATH=src` prefix is needed).

---

## 2. Service API

- **`POST /v1/plan`** — request body: `{"scenario": "...", "max_cost_usd": 0.50}` (`max_cost_usd` is optional).
  Returns HTTP `200`:
  ```json
  {
    "plan": [{"step": "...", "why": "...", "citations": [{"document": "05_...pdf", "page": 7, "quote": "..."}]}],
    "not_allowed": [{"what": "...", "alternative": "...", "citations": [{"document": "12_...pdf", "page": 2, "quote": "..."}]}],
    "open_questions": [{"question": "...", "why_unclear": "..."}],
    "usage": {"cost_usd": 0.0123, "input_tokens": 0, "output_tokens": 0, "latency_ms": 0, "models": [{"step": "...", "model": "..."}]}
  }
  ```
- **Errors**: JSON `{"error": {"type": "...", "message": "..."}}` with matching HTTP status:
  `invalid_request` (`422`), `budget_exceeded` (`402`), `rate_limited` (`429`), `upstream_error` (`502`), `timeout` (`504`).
- **`GET /healthz`** (`{"status": "ok", "chunks": ...}`) and **`GET /v1/usage`** (process-wide spend and token ledger).
- Every citation quote is deterministically verified verbatim against the cited page text, and every claim passes an entailment check. Under parallel load, no step or extraction batch is ever silently skipped: every user receives a complete answer or an explicit typed error.

---

## 3. Configuration — Plugging In Any Model (`config/models.yaml`)

Adding, swapping, or replacing the entire model list requires **editing `config/models.yaml` and `.env` only — zero code changes**. Each entry requires only the 7 fields from Section 4.1 of the assignment:

```yaml
models:
  - id: small-fast                       # your name for it
    api: openai                          # openai | anthropic
    base_url: https://api.openai.com/v1  # works with OpenAI, Anthropic (https://api.anthropic.com/v1), Gemini, Groq, vLLM, LiteLLM
    api_key_env: SMALL_FAST_KEY          # API key read from this environment variable
    model: gpt-4o-mini                   # provider model name (e.g. gpt-4o, o4-mini, gpt-5-mini, claude-sonnet-4-20250514)
    price_per_million_tokens: {input: 0.15, output: 0.60}
    limits: {requests_per_minute: 60, tokens_per_minute: 100000}
```

### Automatic Compatibility & Optional Model Fields
Any OpenAI-compatible or Anthropic Claude model works out of the box with **only the 7 fields above**:
- **Newer OpenAI / reasoning models (`o1`, `o3`, `o4-mini`, `gpt-5`, etc.)**: Automatically use `max_completion_tokens` instead of `max_tokens` and omit `temperature` when unsupported (and if any custom OpenAI/Anthropic proxy returns HTTP `400` rejecting `max_tokens` or `temperature`, the adapter automatically switches parameters and caches the capability).
- **Anthropic Messages API**: Accepts both `https://api.anthropic.com/v1` (Section 4.1 format) and `https://api.anthropic.com`, resolving cleanly to `/v1/messages`.
- **Optional per-model fields** in `config/models.yaml` (never required):
  - `supports_temperature: false` — explicitly disable sending `temperature` for models that reject it.
  - `max_tokens_param: max_completion_tokens` — explicitly select `max_completion_tokens` vs `max_tokens`.
  - `max_output_tokens: 8192` — optional per-model cap on output tokens (unset by default so step limits in `config/app.yaml` apply).
  - `timeout_s: 35` — per-call HTTP timeout before failing over to a backup model.
  - `limits.requests_per_day: 1000` — optional daily request limit.
  - `extra_body: {...}` — optional extra JSON fields merged into the provider request body.
  - `fallback: [other-model-id]` — optional ordered fallback model IDs.

### Replacing All Models with Your Own
When you replace `config/models.yaml` with your own models and keys:
1. **Service startup**: `config/selected.yaml` is checked against `config/models.yaml`. If `selected.yaml` does not exist or still names models from an earlier config, the service logs a warning and automatically uses `BASELINE_MODEL` (if set) or your strongest configured model on every step until you re-run `optimize`.
2. **Evaluation & Optimizer judge**: `config/app.yaml` sets `eval.judge_model`. If that model ID is not in your `config/models.yaml` (or is set to `"auto"`), the system automatically selects your strongest configured model as the evaluation judge (override anytime via `JUDGE_MODEL=<id>`).
3. **Money & concurrency environment variables** (see `.env.example`):
   - `MAX_COST_PER_REQUEST_USD=1.00` (default `$1.00`, comfortably allowing normal paid models at `~$0.25–$0.35`/request while enforcing per-request caps; callers can also pass a tighter `"max_cost_usd"` per request).
   - `TOTAL_BUDGET_USD=25.00` (default `$25.00`, allowing 25+ concurrent paid-model requests while enforcing a hard global ceiling).
   - `MAX_CONCURRENCY=25`, `MAX_ATTEMPTS=3`, `BACKOFF_BASE_S=0.5`, `BACKOFF_CAP_S=8`, `RATE_FALLBACK_WAIT_S=8`, `RATE_WAIT_MAX_S=240`, `BREAKER_THRESHOLD=3`, `BREAKER_COOL_S=30`.

---

## 4. Model Optimizer (`optimize`)

### Outside Docker (after `pip install -e .`)

```bash
optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5
```
*(Also runnable as `python -m planner.optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5`.)*

### With Docker

```bash
docker compose run --rm planner optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5
```

Both `./config` and `./reports` are bind-mounted in `docker-compose.yml`, so running `optimize` either locally or via Docker writes both files directly on your host machine:
- `config/selected.yaml` — chosen model (and validated fallbacks) for each pipeline step (`analyze`, `extract`, `draft`, `verify`), read automatically by the service.
- `reports/optimize.csv` — every combination evaluated: `accuracy`, `hallucination_rate`, `quality`, `cost_per_answer`, `p50_ms`, `p95_ms`, `search_cost_usd`, `cache_hit_rate`, and `decision`.

### How the Search Works
1. **Preflight**: Pings each configured model and drops unreachable ones or models whose daily request cap cannot complete a screen.
2. **Anchor**: Evaluates the strongest configured model across all steps on the dev split (`17` scenarios).
3. **Step cache with honest cost replay**: Caches `(step, model, prompt)` outputs during the search so changing a downstream step reuses upstream replies without re-paying, while replaying actual step cost/latency so `cost_per_answer` is exact.
4. **Coordinate descent with stratified screening**: Steps are searched costliest-first. Each cheaper candidate is screened on `6` stratified scenarios across all 4 categories; survivors run the full dev split.
5. **Exact micro-dollar budget guard**: Both candidate answers and judge calls draw from a single `--budget-usd` micro-dollar ledger; evaluations whose projected spend cannot fit in the remaining budget are skipped (`skipped_budget`), never overspending.
6. **Held-out validation**: Validates the winning assignment on the test split (`11` scenarios) and records both `dev_quality` and `test_quality` in `config/selected.yaml` and `reports/optimize.csv`.

Optional flags: `--models a,b,c`, `--exclude-models x`, `--allow-judge-model`, `--concurrency N`, `--max-passes N`, `--limit N`, `--skip-test`.

---

## 5. Evaluation & Metrics

```bash
# Run all 28 scenarios (or --split dev / --split test):
python tools/run_eval.py --label final --split all

# Or inside Docker (writes reports/eval_final_all.json on your host):
docker compose run --rm planner python tools/run_eval.py --label final --split all

# Generate the 3 assignment example scenario answers from the current config/selected.yaml:
python tools/run_scenarios.py --out reports/example_scenarios.json

# Retrieval-only evaluation:
python tools/eval_retrieval.py
```

### Latest result (final setup: `deepseek-v4-flash` on every step via OpenRouter)

All 28 scenarios, 0 failures: **accuracy 0.805, quality 0.762**, hallucination 4.7%, $0.0048 per answer, latency p50 37 s / p95 69 s (`reports/eval_ds_all28_final_all.json`). Quality is below the 0.8 bar; the judge was OpenRouter `gpt-oss-120b`, single vote (set `JUDGE_MODEL=or-gpt-oss-120b`). `config/selected.yaml` is set by hand for this run, not written by `optimize`.
Answers to the 3 example scenarios (s01-s03) from this setup, with all 122 citation quotes checked against the cited pages: `docs/example_answers.md` (regenerate with `python tools/example_answers.py reports/eval_ds_all28_final_all.json`). Real 25-request load test: `reports/http_load_real.md` (`python tools/loadtest_real.py --n 25`).

### Benchmark & Metric Definitions
`eval/scenarios.jsonl` contains **28 scenarios** (`17` dev + `11` test): `8` plain compliance plans, `8` amended/superseded circular conflicts, `7` `not_allowed` scenarios, and `5` genuinely unsettled `open_question` scenarios. Each scenario specifies expected key points and gold `(document, page)` citations verified against the 16 documents.

An independent judge model grades each answer:
- **Accuracy (key-point coverage)**: Share of required key points covered per scenario. A `plan` or `not_allowed` key point counts as covered **only** if (a) the judge confirms the answer states the rule in substance without contradicting the governing circular, **and** (b) the answer item stating it cites an accepted gold `(document, page)` (or a verbatim quote that appears on that gold page). `open_question` key points require the answer to explicitly flag the unsettled point as an open question rather than guessing.
- **Hallucination rate**: Micro-averaged across all claims (`plan` steps + `not_allowed` items) in the final answer. A claim is hallucinated if it has no citation or if the judge marks its cited quote as `unsupported` (does not state or entail the claim). `raw_unsupported_rate` additionally includes claims the pipeline's own verification gate caught and dropped before returning.
- **Quality**: Mean over scenarios of $\text{accuracy}_i \times (1 - \text{hallucination\_rate}_i)$.
- **Cost per answer & Latency**: Mean and p95 USD cost from the exact integer micro-dollar request ledger (judge calls are billed to a separate ledger and excluded from answer cost), and wall-clock p50 / p95 latency in milliseconds.

Full 28-scenario final evaluation report: `reports/eval_final_all.json`. Verified answers to the 3 assignment example scenarios: `reports/example_scenarios.json`.

---

## 6. Python Client Library

```bash
pip install ./client
```

```python
from compliance_planner_client import (
    PlannerClient,
    AsyncPlannerClient,
    PlanRequest,
    BudgetExceededError,
    RateLimitedError,
    UpstreamTimeoutError,
)

req = PlanRequest(
    scenario="A stockbroker wants to let its retail clients run their own Python strategies through its trading API. What must it do?",
    max_cost_usd=0.50,
)

with PlannerClient("http://localhost:8000") as client:
    resp = client.plan(req)   # also accepts client.plan("scenario text", max_cost_usd=0.50)
    for step in resp.plan:
        print(step.step, "->", [(c.document, c.page) for c in step.citations])
```

- Typed Pydantic `PlanRequest` and `PlanResponse` (`PlanStep`, `NotAllowed`, `OpenQuestion`, `Citation`, `Usage`, `ModelUse`).
- Sync (`PlannerClient`) and async (`AsyncPlannerClient`) clients with default timeout `360s` (longer than the server's `300s` request timeout so structured server errors arrive cleanly).
- Typed exceptions: `InvalidRequestError` (422), `BudgetExceededError` (402), `RateLimitedError` (429), `UpstreamError` (502), `UpstreamTimeoutError` (504 or client read timeout), `ServerError` (500), `ConnectionFailed` (TCP connect failure).
- Sensible retries: retries `429`, `502`, and pre-request TCP connect errors with jittered exponential backoff; **never** retries `402`, `422`, or timeouts (`504` / read timeout) so a timed-out request never bills twice.

---

## 7. Running Tests & Load Tests

```bash
python -m pytest tests -q                # service unit & integration tests (fake provider, no API key needed)
python -m pytest client/tests -q         # Python client library tests
python tools/loadtest_gateway.py         # 25 & 50 parallel requests + chaos + budget through gateway -> reports/gateway_load.md
python tools/loadtest.py                 # 30 parallel HTTP requests (normal, hanging-primary chaos, budget) -> reports/http_load.md
python tools/loadtest_live.py --n 25     # 25 concurrent live HTTP requests against real configured LLM APIs -> reports/live_load_25.md
```
