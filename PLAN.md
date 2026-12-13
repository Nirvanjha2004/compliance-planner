# Compliance Planner: Task Plan

Derived from `SPEC.md`. Tick tasks off as they land. Each phase ends with its exit gate from the spec.

**Dev models (D7):** Groq free tier. Verified on the key: `openai/gpt-oss-20b` (small), `qwen/qwen3.8-27b` (mid, different family), `openai/gpt-oss-120b` (large). Measured limit per model: 8,000 tokens/minute, 1,000 requests/day, so prompts must stay small. Prices in `config/models.yaml` are list prices; the Qwen price is a placeholder to verify.

## Phase 0: Audit and precedence registry
- [x] Project skeleton, venv (Python 3.12), documents copied to `data/documents/`
- [x] `src/planner/parsing.py`: page-accurate PDF/DOCX extraction
- [x] `tools/audit.py` → `reports/doc_audit.csv`
- [x] Read documents; write `config/doc_registry.yaml` and `docs/precedence.md`
- [x] Gate: 16/16 parse, scans known, every doc has a status

## Phase 1: Ingestion and retrieval
- [x] Header/footer stripping, text normalisation (`textnorm.py`)
- [x] Page-bounded chunker with stable chunk IDs (`chunking.py`)
- [x] Index builder: sqlite FTS5 + fastembed vectors (`ingest.py`)
- [x] Hybrid search with RRF and currency adjustment (`retrieval.py`)
- [x] Retrieval gold set `eval/retrieval_gold.jsonl` (hand-labelled from the documents)
- [x] `tools/eval_retrieval.py`: recall@k, MRR, currency accuracy, ablation table
- [x] Unit tests (`tests/test_ingest.py`)
- [x] Gate: hybrid recall@8 ≥ 0.85, currency accuracy ≥ 0.9

## Phase 2: Config and LLM gateway
- [x] `models.yaml` loader/validator, env limits (`config.py`)
- [x] OpenAI and Anthropic adapters (`adapters.py`)
- [x] Rate limiter (RPM/TPM/RPD), retries, timeouts, fallback, circuit breaker (`limiter.py`, `gateway.py`)
- [x] Micro-dollar cost ledger with reserve/settle (`cost.py`)
- [x] Fake provider with fault injection (`fake_provider.py`)
- [x] Gateway tests, 50-parallel load check (`tools/loadtest_gateway.py`, `reports/gateway_load.md`)
- [x] Gate: 0 provider-limit violations, exact totals, clean budget stop, fallback under chaos

## Phase 3: Pipeline and API
- [x] Prompts and the 5 steps; verify step (`prompts.py`, `pipeline.py`)
- [x] `POST /v1/plan`, `/healthz`, `/v1/usage`, error mapping (`api.py`)
- [x] Golden and error-path tests; the 3 sample scenarios run on real models (`tools/run_scenarios.py`)
- [x] Incident log started (`docs/incidents.md`)
- [x] Gate: 100% schema-valid, every citation verbatim on its real page, clean 402/422/502

## Phase 4: Evaluation harness
- [x] 20+ scenarios (dev/test split) with gold citations (28 scenarios, 102 key points)
- [x] Metrics, judge, runner, baseline report (see docs/journey.md, reports/eval_*.json)

## Phase 5: Optimizer
- [x] Step cache, screening, coordinate descent, budget guard
- [x] `selected.yaml`, `optimize.csv`, tests with the fake provider (first real run: I-026; test-split validation still to run once)

## Phase 6: Client, Docker, load proof
- [x] `client/` package with tests
- [x] Dockerfile, compose, `.env.example` (image builds, container healthy; empty-index first start still to prove, see I-027)
- [x] `tools/loadtest.py` with chaos and budget runs (reports/http_load.md)

## Phase 7: Write-up
- [ ] Incident log, results tables, 2-page PDF, fresh-clone check
