# Compliance Planner: Task Plan

Derived from `SPEC.md`. Tick tasks off as they land. Each phase ends with its exit gate from the spec.

**Dev models (D7):** Groq free tier only. Candidates to confirm against your key's `GET https://api.groq.com/openai/v1/models`: `llama-3.1-8b-instant` (small), `llama-3.3-70b-versatile` (mid), `openai/gpt-oss-20b`, `openai/gpt-oss-120b` (large, different family, good judge). Prices and free-tier limits differ across Groq pages, so read them from your console's limits page before filling `config/models.yaml`.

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
- [ ] `models.yaml` loader/validator, env limits
- [ ] OpenAI and Anthropic adapters
- [ ] Rate limiter (RPM/TPM), retries, timeouts, fallback, circuit breaker
- [ ] Micro-dollar cost ledger with reserve/settle
- [ ] `tools/fake_provider` (both APIs, injectable faults)
- [ ] Gateway tests and 50-parallel load check

## Phase 3: Pipeline and API
- [ ] Prompts and the 5 steps; verify step
- [ ] `POST /v1/plan`, `/healthz`, `/v1/usage`, error mapping
- [ ] Golden and error-path tests; run the 3 sample scenarios

## Phase 4: Evaluation harness
- [ ] 20+ scenarios (dev/test split) with gold citations
- [ ] Metrics, judge, runner, baseline report

## Phase 5: Optimizer
- [ ] Step cache, screening, coordinate descent, budget guard
- [ ] `selected.yaml`, `optimize.csv`, tests with the fake provider

## Phase 6: Client, Docker, load proof
- [ ] `client/` package with tests
- [ ] Dockerfile, compose, `.env.example`, README
- [ ] `tools/loadtest.py` with chaos and budget runs

## Phase 7: Write-up
- [ ] Incident log, results tables, 2-page PDF, fresh-clone check
