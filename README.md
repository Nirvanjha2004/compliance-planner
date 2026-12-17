<div align="center">

# Compliance Planner

**A cited, budget-safe RAG service & model optimizer over 16 SEBI / NSE algorithmic-trading regulations (~640 pages)**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-Service-009688?logo=fastapi&logoColor=white)](src/planner/api.py)
[![Tests](https://img.shields.io/badge/Tests-143%20Passing-22c55e?logo=pytest&logoColor=white)](tests/)
[![Hallucination](https://img.shields.io/badge/Hallucination-0.0%25%20(28%20scenarios)-2563eb)](reports/eval_final_all.json)
[![Citations](https://img.shields.io/badge/Quotes%20Verified-82%2F82%20Verbatim-16a34a)](docs/example_answers.md)
[![Docker](https://img.shields.io/badge/Docker-Compose%20Ready-2496ED?logo=docker&logoColor=white)](docker-compose.yml)

[Architecture](#-system-architecture) · [Quick Start](#-1-quick-start) · [API Contract](#-2-service-api) · [Model Config](#-3-configuration--plugging-in-any-model) · [Optimizer](#-4-model-optimizer-optimize) · [Evaluation](#-5-evaluation--results) · [Python Client](#-6-python-client-library) · [Load Tests](#-7-tests--load-testing)

</div>

---

Given a business scenario, Compliance Planner returns a cited compliance **`plan`**, a **`not_allowed`** list with the nearest compliant alternative, and **`open_questions`** for points the regulations genuinely leave unsettled. Every citation quote is verified **character-for-character** against the cited PDF/DOCX page, and when circulars conflict, the rule currently in force governs.

> **Key docs:** [Technical Write-up PDF (2 pages)](docs/writeup.pdf) · [Verified Example Answers (`s01–s03`)](docs/example_answers.md) · [Design Spec](SPEC.md) · [Precedence Rules](docs/precedence.md) · [Incident Log](docs/incidents.md)

---

## 📊 At-a-Glance Scorecard (Final Optimizer Setup)

| Metric | Final Result | Evidence |
|---|---|---|
| **Optimizer Winner** | `analyze / draft / verify`: `gemini-3.5-lite` · `extract`: `gemini-3.1-lite` | [`config/selected.yaml`](config/selected.yaml) |
| **Optimizer Dev Quality & Cost** | **`0.870`** dev quality (**+0.056** vs `0.814` anchor) · **`$0.0160`** / answer (**−11%** cost) | [`reports/optimize.csv`](reports/optimize.csv) |
| **Full 28-Scenario Eval** | **0 failures** · **0.0% hallucination** · **`98.6%`** citation recall · **`0.781`** quality (`dev 0.836`, `test 0.696`) · `$0.0113`/ans · `p50 7.1s` | [`reports/eval_final_all.json`](reports/eval_final_all.json) |
| **3 Assignment Examples (`s01–s03`)** | **`s01 = 1.00`** · **`s02 = 0.83`** · **`s03 = 0.86`** · **82/82 quotes verified verbatim** · 0% hallucination | [`docs/example_answers.md`](docs/example_answers.md) |
| **Concurrency & Chaos (Fake Provider)** | **30/30** HTTP normal · **30/30** hanging-primary chaos · **25/25** gateway normal · **0 limit violations · 0 overruns** | [`reports/http_load.md`](reports/http_load.md), [`reports/gateway_load.md`](reports/gateway_load.md) |
| **Real 25-Request Live Load Test** | 25 simultaneous `POST /v1/plan`: **6 complete HTTP 200** + **19 clean typed errors** (`504`/`502` under 30 RPM free tier) · **0 silent failures · 0 overruns** | [`reports/http_load_real.md`](reports/http_load_real.md) |
| **Automated Test Suite** | **143 passed, 0 failed** (129 service + 14 Python client tests) | [`tests/`](tests/), [`client/tests/`](client/tests/) |

---

## 🏗️ System Architecture

```mermaid
flowchart TB
    User["Caller / Python Client (360s timeout)"] -->|POST /v1/plan| API["FastAPI Service (300s request deadline)"]
    API --> Pipe

    subgraph Pipe["5-Stage Grounded RAG Pipeline (src/planner/pipeline.py)"]
        direction LR
        S1["1. Analyze\nActors, sub-questions\n& search queries"] --> S2["2. Hybrid Retrieve\nSQLite FTS5 BM25 +\nbge-small + Jina Reranker\nTop 32 + +/-1 neighbours"]
        S2 --> S3["3. Parallel Extract\n8-chunk batches\nVerbatim quote check\nagainst page text"]
        S3 --> S4["4. Draft\nCites verified Fact IDs\nPrecedence graph\n(in_force > superseded)"]
        S4 --> S5["5. Verify\nEntailment check\nDrop unsupported claims"]
    end

    S1 -.-> GW
    S3 -.-> GW
    S4 -.-> GW
    S5 -.-> GW

    subgraph GW["Single LLM Gateway (src/planner/gateway.py)"]
        direction TB
        Ledger["Integer Micro-Dollar Ledger\nReserve before -> Settle after\n(Request Cap + Global Budget)"]
        Limiter["Per-Model Sliding-Window Limiter\nRPM + TPM + RPD"]
        Breaker["Circuit Breaker & Fallbacks\nFast failover on hanging primary\nJittered exponential backoff"]
        Adapters["OpenAI & Anthropic Adapters\nAuto max_completion_tokens / temp\nMulti-key rotation on 429/402"]
        Ledger --> Limiter --> Breaker --> Adapters
    end

    S2 --> Index[("Hybrid Index\n16 SEBI / NSE Docs\n~640 Pages")]
    Adapters --> Providers["Any OpenAI-Compatible or\nAnthropic Claude Endpoint\n(config/models.yaml)"]
```

<details>
<summary><b>🔍 How the Gateway enforces exact budgets & zero silent failures (click to expand)</b></summary>

```mermaid
sequenceDiagram
    participant P as Pipeline Step
    participant L as Micro-Dollar Ledger
    participant R as Rate Limiter (RPM/TPM/RPD)
    participant B as Circuit Breaker
    participant A as Provider Adapter

    P->>L: reserve(worst_case_micro_usd)
    alt Exceeds request or global budget
        L-->>P: HTTP 402 BudgetExceeded (no retry)
    else Reserved
        P->>R: acquire(est_tokens, max_wait)
        P->>B: check cooling?
        B->>A: HTTP POST (auto param adaptation + key rotation)
        alt Hanging / Timeout with fallback ready
            A-->>B: Timeout -> trip breaker (120s) immediately
            B->>L: settle conservative input cost
            B-->>P: Fail over to backup model
        else Empty completion (reasoning exhausted cap)
            A-->>L: settle REAL input + output tokens
            A-->>P: Retry / fallback
        else Success
            A-->>L: settle exact usage (release unused reserve)
            A-->>R: settle real tokens
            A-->>P: Verified text + exact cost
        end
    end
```

- **Zero silent partial answers:** If any parallel `extract` batch fails across retries and fallbacks, the request fails with an explicit typed error rather than returning a normal-looking answer with missing rules.
- **Zero invented citations:** `draft` can only reference verified fact IDs (`F1..Fn`); deterministic code maps each ID to its `(document, page, verbatim quote)` already checked against the raw page text.

</details>

---

## 🚀 1. Quick Start

### Option A — Docker (one command)

```bash
cp .env.example .env
# Fill in GEMINI_API_KEY and GROQ_API_KEY in .env (the shipped config/selected.yaml uses
# gemini-3.5-lite + gemini-3.1-lite on Gemini, with gpt-oss-120b on Groq as evaluation judge;
# or set whichever api_key_env variables your own config/models.yaml entries use).
# Ensure the 16 documents are in data/documents/.

docker compose up --build
```

> *(First start on a clean folder without `data/index/` builds the hybrid index and downloads ~200 MB of local embedding/reranker models — ~13 min on a laptop CPU; once `/healthz` returns `200`, queries answer immediately.)*

### Option B — Local Virtual Environment

```bash
cp .env.example .env            # set GEMINI_API_KEY & GROQ_API_KEY (or your own models' keys)
python -m venv .venv

# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .\.venv\Scripts\Activate.ps1

pip install -e .
pip install ./client

uvicorn planner.api:app --host 0.0.0.0 --port 8000
```

`pip install -e .` installs the `planner` package and puts the `optimize` CLI command directly on your `PATH` (no `PYTHONPATH=src` needed).

### Try a Query

```bash
curl -s http://localhost:8000/v1/plan -H "content-type: application/json" \
  -d '{"scenario":"A stockbroker wants to let its retail clients run their own Python strategies through its trading API. What must it do?","max_cost_usd":0.50}'
```

---

## 📡 2. Service API

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/plan` | `POST` | Returns cited `plan`, `not_allowed`, `open_questions`, and exact `usage` |
| `/healthz` | `GET` | Liveness & index readiness (`{"status": "ok", "chunks": ...}`) |
| `/v1/usage` | `GET` | Process-wide spend, reserved micro-dollars, token totals, and `overruns` |

<details>
<summary><b>📄 Response Schema & Typed Error Contract (click to expand)</b></summary>

**Success (`HTTP 200`):**
```json
{
  "plan": [
    {
      "step": "Obtain a written undertaking from each tech-savvy retail client...",
      "why": "NSE Circular 12 (Nov 20, 2026) mandates...",
      "citations": [
        {"document": "12_NSE_2026-11-20_Static-IP-Undertaking.pdf", "page": 2, "quote": "..."}
      ]
    }
  ],
  "not_allowed": [
    {
      "what": "Providing static IP access to non-tech-savvy retail clients.",
      "alternative": "Host vendor/broker algos on the broker's cloud server.",
      "citations": [{"document": "12_NSE_2026-11-20_Static-IP-Undertaking.pdf", "page": 2, "quote": "..."}]
    }
  ],
  "open_questions": [
    {"question": "...", "why_unclear": "..."}
  ],
  "usage": {
    "cost_usd": 0.0113,
    "input_tokens": 0,
    "output_tokens": 0,
    "latency_ms": 7100,
    "models": [{"step": "analyze", "model": "gemini-3.5-lite"}]
  }
}
```

**Errors (`{"error": {"type": "...", "message": "..."}}`):**

| HTTP Status | Error `type` | Meaning | Retried by Client? |
|---|---|---|---|
| `422` | `invalid_request` | Empty/too-long scenario or invalid `max_cost_usd` | Never |
| `402` | `budget_exceeded` | Per-request or global USD ceiling would be crossed | Never |
| `429` | `rate_limited` | All configured models rate-limited | Yes (jittered backoff) |
| `502` | `upstream_error` | Provider 5xx / invalid response across all fallbacks | Yes (jittered backoff) |
| `504` | `timeout` | Exceeded `300s` request deadline or all models timed out | Never (avoids double pay) |

</details>

---

## ⚙️ 3. Configuration — Plugging In Any Model

Adding, swapping, or replacing the **entire** model list requires **editing `config/models.yaml` and `.env` only — zero code changes**. Only the 7 fields from Section 4.1 of the assignment are required:

```yaml
models:
  - id: small-fast                       # your name for it
    api: openai                          # openai | anthropic
    base_url: https://api.openai.com/v1  # works with OpenAI, Anthropic (https://api.anthropic.com/v1), Gemini, Groq, vLLM, LiteLLM
    api_key_env: SMALL_FAST_KEY          # API key read from this environment variable
    model: gpt-4o-mini                   # e.g. gpt-4o, o4-mini, gpt-5-mini, claude-sonnet-4-20250514
    price_per_million_tokens: {input: 0.15, output: 0.60}
    limits: {requests_per_minute: 60, tokens_per_minute: 100000}
```

### Zero-Friction Compatibility
- **Newer OpenAI / reasoning models (`o1`, `o3`, `o4-mini`, `gpt-5`)**: Automatically send `max_completion_tokens` instead of `max_tokens` and omit `temperature` (plus automatic HTTP `400` adaptation & caching if any proxy rejects either parameter).
- **Anthropic Messages API**: Accepts both `https://api.anthropic.com/v1` and `https://api.anthropic.com`, resolving cleanly to `/v1/messages`.
- **Replacing all models with your own**:
  - **Service startup**: If `config/selected.yaml` is missing or names old model IDs not in your new `config/models.yaml`, the service logs a warning and automatically falls back to `BASELINE_MODEL` or your strongest configured model until you re-run `optimize`.
  - **Judge selection**: If `eval.judge_model` in `config/app.yaml` is absent from your new `config/models.yaml` (or set to `"auto"`), the strongest configured model is auto-selected (override anytime with `JUDGE_MODEL=<id>`).

<details>
<summary><b>🔧 Optional per-model fields & runtime environment variables (click to expand)</b></summary>

**Optional fields in `config/models.yaml`** (never required):
- `supports_temperature: false` — explicitly omit `temperature`.
- `max_tokens_param: max_completion_tokens` — explicitly select `max_completion_tokens` vs `max_tokens`.
- `max_output_tokens: 8192` — optional per-model output cap.
- `timeout_s: 35` — per-call HTTP timeout before failing over.
- `limits.requests_per_day: 1000` — optional daily request cap.
- `extra_body: {...}` — optional extra JSON merged into provider payload.
- `fallback: [other-model-id]` — optional ordered fallback chain.

**Runtime environment variables (`.env.example`):**
- `MAX_COST_PER_REQUEST_USD=1.00` (default `$1.00`, comfortably supports normal paid models at `~$0.25–$0.35`/request)
- `TOTAL_BUDGET_USD=25.00` (default `$25.00`, supports 25+ concurrent paid-model requests)
- `MAX_CONCURRENCY=25`, `MAX_ATTEMPTS=3`, `BACKOFF_BASE_S=0.5`, `BACKOFF_CAP_S=8`, `RATE_FALLBACK_WAIT_S=8`, `RATE_WAIT_MAX_S=240`, `BREAKER_THRESHOLD=3`, `BREAKER_COOL_S=30`

</details>

---

## 🎯 4. Model Optimizer (`optimize`)

### Run Locally (after `pip install -e .`)

```bash
optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5
```
*(Also runnable as `python -m planner.optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5`.)*

### Run With Docker (writes both outputs directly to your host)

```bash
docker compose run --rm planner optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5
```

Both `./config` and `./reports` are bind-mounted in [`docker-compose.yml`](docker-compose.yml), so running `optimize` locally or in Docker writes directly on your host:
- [`config/selected.yaml`](config/selected.yaml) — winning model + fallbacks per step, read automatically by the service.
- [`reports/optimize.csv`](reports/optimize.csv) — every evaluated combination with `accuracy`, `hallucination_rate`, `quality`, `cost_per_answer`, `p50_ms`, `p95_ms`, `search_cost_usd`, `cache_hit_rate`, and `decision`.

### Combinations Compared (Real Published List Prices)

| Combination (`analyze / extract / draft / verify`) | Split | Quality | Halluc. | `$/answer` | Decision |
|---|---|---:|---:|---:|---|
| `gemini-3.5-lite` × 4 *(anchor)* | 17 dev | `0.814` | `0.0%` | `$0.0180` | `anchor` (passes 0.80 bar) |
| **`gemini-3.5-lite` + `extract = gemini-3.1-lite`** | **17 dev** | **`0.870`** | **`0.0%`** | **`$0.0160`** | **`best` (+0.056 quality, −11% cost)** |
| `gemini-3.5-lite` + `extract/draft = gemini-3.1-lite` | 6 screen | — | — | — | `invalid` (judge hit free RPD cap) |
| `qwen-27b` × 4 / `gpt-oss-20b` *(earlier runs)* | 17 / 6 | `0.37 / 0.31` | — | `$0.003` | dropped (too weak / 8k TPM) |

<details>
<summary><b>🧠 How the search algorithm works (click to expand)</b></summary>

1. **Preflight**: Pings each configured model and drops unreachable or daily-cap-insufficient models.
2. **Anchor**: Evaluates the strongest configured model across all 4 steps on the dev split (`17` scenarios).
3. **Step cache with honest cost replay**: Caches `(step, model, prompt)` replies so swapping a downstream step reuses upstream calls without re-paying, while replaying full step cost/latency for exact `cost_per_answer`.
4. **Coordinate descent with stratified screening**: Searches steps costliest-first, screening cheaper candidates on `6` stratified scenarios across all 4 categories before running full dev.
5. **Exact micro-dollar budget guard**: Candidate calls and judge calls share a single `--budget-usd` micro-dollar ledger; evaluations that cannot fit are skipped (`skipped_budget`).
6. **Held-out validation**: Validates the winner on the `11` held-out test scenarios and records results in `config/selected.yaml` and `reports/optimize.csv`.

Optional flags: `--models a,b,c`, `--exclude-models x`, `--allow-judge-model`, `--concurrency N`, `--max-passes N`, `--limit N`, `--skip-test`.

</details>

---

## 📈 5. Evaluation & Results

```bash
# Run all 28 scenarios (or --split dev / --split test):
python tools/run_eval.py --label final --split all

# Or inside Docker (writes reports/eval_final_all.json on your host):
docker compose run --rm planner python tools/run_eval.py --label final --split all

# Regenerate the 3 verified assignment example answers:
python tools/example_answers.py reports/eval_final_all.json

# Retrieval-only benchmark:
python tools/eval_retrieval.py
```

### Final 28-Scenario Breakdown ([`reports/eval_final_all.json`](reports/eval_final_all.json))

| Category | Scenarios | Accuracy | Hallucination | Notes |
|---|---:|---:|---:|---|
| **Plain compliance plans** | 8 | **`0.913`** | `0.0%` | `s01 = 1.00`, `s15 = 1.00`, `s18 = 1.00`, `s23 = 1.00`, `s26 = 1.00`, `s27 = 1.00` |
| **Not allowed + alternatives** | 7 | **`0.849`** | `0.0%` | `s03 = 0.86`, `s09 = 1.00`, `s10 = 1.00`, `s12 = 1.00`, `s24 = 1.00` |
| **Genuine open questions** | 5 | **`0.733`** | `0.0%` | `s02 = 0.83`, `s28 = 1.00` |
| **Amended / superseded conflicts** | 8 | **`0.619`** | `0.0%` | `s04 = 0.80`, `s05 = 1.00`, currency OK `91.7%` |
| **Overall (all 28, 0 failures)** | **28** | **`0.781`** | **`0.0%`** | **`quality = 0.781`** (`dev 0.836`, `test 0.696`), citation recall **`98.6%`**, `$0.0113`/ans, `p50 7.1s` |

<details>
<summary><b>✅ Preview of the 3 Assignment Example Scenarios (s01–s03, 82/82 quotes verified)</b></summary>

- **`s01` (Retail clients running own Python strategies via API)** — Accuracy **`1.00`**, Hallucination **`0.00`**: Covers Tech-savvy Retail Investor classification & written undertaking (with Exchange grievance waiver), primary/secondary client static IP, >10 OPS registration vs <10 OPS exemption + generic tagging (`99999` / `444444444444`), no open APIs + OAuth/2FA, pre-trade RMS, 6-month system audit, no static IPs for non-tech-savvy clients.
- **`s02` (Research Analyst selling hidden-logic black-box algo across brokers)** — Accuracy **`0.83`**, Hallucination **`0.00`**: Covers RA registration + Exchange Algo Provider empanelment, detailed research report per black-box algo, fresh registration on logic change, broker-server hosting & order origination, RMS, tagging, fee-sharing disclosure, broker due diligence, prohibition on multi-RA hosting.
- **`s03` (Unregistered fintech app using one shared API key)** — Accuracy **`0.86`**, Hallucination **`0.00`**: Refuses shared key / open API, outlines Exchange empanelment (Rs 1 Cr net worth, 2 yrs experience) + broker due diligence, unique vendor-client API key, broker cloud server hosting (never client static IPs for retail end-users), OAuth/2FA, 5-year audit trail, 10 OPS tagging/registration.

Full answers with all 82 verified verbatim quotes: [`docs/example_answers.md`](docs/example_answers.md).

</details>

<details>
<summary><b>📐 Metric Definitions (click to expand)</b></summary>

`eval/scenarios.jsonl` contains **28 scenarios** (`17` dev + `11` test) across 4 categories, each with gold key points and verified `(document, page)` citations:
- **Accuracy (key-point coverage)**: Share of required key points covered. A `plan` or `not_allowed` key point counts **only** if (a) an independent judge confirms the rule is stated without contradicting the governing circular, **and** (b) the item cites an accepted gold `(document, page)`. `open_question` key points require flagging the unsettled point explicitly.
- **Hallucination rate**: Micro-averaged across all claims (`plan` + `not_allowed`). A claim is hallucinated if uncited or if the judge marks its quote `unsupported`.
- **Quality**: Mean over scenarios of $\text{accuracy}_i \times (1 - \text{hallucination\_rate}_i)$.
- **Cost & Latency**: Exact integer micro-dollar request ledger (judge billed separately) and wall-clock `p50` / `p95` in milliseconds.

</details>

---

## 🐍 6. Python Client Library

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
- Sync (`PlannerClient`) and async (`AsyncPlannerClient`) clients with default timeout **`360s`** (> server's `300s` timeout so structured server errors arrive cleanly).
- Typed exceptions: `InvalidRequestError` (`422`), `BudgetExceededError` (`402`), `RateLimitedError` (`429`), `UpstreamError` (`502`), `UpstreamTimeoutError` (`504` / read timeout), `ServerError` (`500`), `ConnectionFailed` (TCP connect).
- Smart retries: retries `429`, `502`, and pre-request TCP connect errors with jittered exponential backoff; **never** retries `402`, `422`, or timeouts so a timed-out request never pays twice.

---

## 🧪 7. Tests & Load Testing

```bash
python -m pytest tests client/tests -q   # 143 unit, pipeline, gateway, optimizer & client tests (no API key needed)
python tools/loadtest_gateway.py         # 25 & 50 parallel requests + chaos + budget -> reports/gateway_load.md
python tools/loadtest.py                 # 30 parallel HTTP requests (normal, hanging-primary chaos, budget) -> reports/http_load.md
python tools/loadtest_real.py --n 25     # 25 concurrent live HTTP requests against configured APIs -> reports/http_load_real.md
```

| Test Suite | Concurrency | Outcome | Limit Violations | Budget Overruns | Books Balance |
|---|---:|---|---:|---:|:---:|
| Unit & Integration (`tests/` + `client/tests/`) | — | **143 / 143 passed** | 0 | 0 | ✅ |
| Gateway Load (`reports/gateway_load.md`) | 25 & 50 | **25/25** normal · **50/50** normal · **25/25** chaos | 0 | 0 | ✅ |
| HTTP Load — Normal (`reports/http_load.md`) | 30 | **30 / 30 HTTP 200** (`p50 66.3s`) | 0 | 0 | ✅ |
| HTTP Load — Hanging Primary Chaos (`reports/http_load.md`) | 30 | **30 / 30 HTTP 200** via fast failover | 0 | 0 | ✅ |
| HTTP Load — Tight `$0.004` Budget (`reports/http_load.md`) | 30 | **30 / 30** clean `budget_exceeded` (`$0.0006` spent) | 0 | 0 | ✅ |
| Live API Load (`reports/http_load_real.md`) | 25 | **6** complete HTTP 200 + **19** clean `504`/`502` (free 30 RPM cap), **0 silent failures** | 0 | 0 | ✅ |

---

## 🗂️ Repository Map

```text
├── config/
│   ├── models.yaml              # Model registry (edit this + .env only to swap providers)
│   ├── selected.yaml            # Optimizer-generated per-step model assignment
│   ├── app.yaml                 # Pipeline & retrieval parameters + judge config
│   └── doc_registry.yaml        # 16 SEBI/NSE documents + precedence/amendment graph
├── src/planner/
│   ├── api.py                   # FastAPI service (/v1/plan, /v1/usage, /healthz)
│   ├── pipeline.py              # 5-stage grounded RAG pipeline + strict verify gate
│   ├── gateway.py               # Micro-dollar ledger, rate limiters, circuit breaker, fallbacks
│   ├── adapters.py              # OpenAI & Anthropic adapters (auto param adapt + key rotation)
│   ├── retrieval.py / rerank.py # SQLite FTS5 BM25 + bge-small embeddings + Jina cross-encoder
│   ├── optimize.py              # Coordinate-descent model optimizer CLI (`optimize`)
│   └── evaluation.py            # Independent judge harness & metric aggregation
├── client/                      # Installable Python client library (sync + async + tests)
├── eval/scenarios.jsonl         # 28 benchmark scenarios (17 dev + 11 held-out test)
├── docs/
│   ├── writeup.pdf              # 2-page technical write-up
│   ├── example_answers.md       # Verified answers to assignment examples s01–s03
│   ├── precedence.md            # Document amendment & supersession hierarchy
│   └── incidents.md             # Engineering incident & debugging log
├── reports/                     # optimize.csv, eval_final_all.json, load test reports
└── tests/                       # 129 service unit & integration tests
```
