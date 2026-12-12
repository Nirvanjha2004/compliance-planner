# Compliance Planner: Technical Spec (v0.1, for approval)

Source: `AI Engineer Intern Assignment (1).pdf` (section numbers below refer to it).
Status: DRAFT. Nothing is built until this is approved. After approval, a task-level plan is derived from it.

---

## 0. Goals, non-goals, principles

**Goal.** A service that takes a business scenario about algo-trading regulation and returns a cited plan, a list of what is not allowed (with the nearest allowed alternative), and open questions. It uses only the 16 supplied SEBI/NSE documents. It picks its own cheapest-sufficient model per pipeline step, and it stays correct under 25+ parallel requests and provider failures.

**Non-goals.** Legal advice, auth/multi-tenancy, a UI, streaming, multi-process horizontal scale, any document outside the 16.

**Principles.**
1. **Measure first.** No phase is "done" without its metric printed by a script. Numbers in the write-up come from `reports/`, never from memory.
2. **Config-only models.** No model name, price or provider is referenced in code. Everything comes from `config/models.yaml`.
3. **Citations are constructed, not trusted.** The LLM picks evidence by chunk ID. The system fills in document and page. Every quote is verified verbatim against the page text.
4. **Never overspend.** Every LLM call goes through one gateway that reserves budget before the call.
5. **Explainable.** Keep it simple enough that every line can be explained and changed live (Rules, section 6).

## 1. Decisions needing your approval

| ID | Decision | Proposal | Alternative |
|---|---|---|---|
| D1 | Stack | Python 3.11, FastAPI + uvicorn, httpx (async), pydantic v2, PyMuPDF (PDF), python-docx (DOCX), sqlite FTS5 (BM25), numpy (vectors), pytest | LangChain/LlamaIndex (rejected: opaque, harder to explain live) |
| D2 | Embeddings | Local ONNX model via `fastembed` (bge-small-en), outside the LLM config, so graders' model lists cannot break retrieval and retrieval cost is zero | An embedding API (rejected: spec only defines chat APIs) |
| D3 | DOCX pages | DOCX has no fixed pages. Use Word's `lastRenderedPageBreak` / explicit page breaks when present. Otherwise use synthetic pages of about 3,000 characters. The README states this and the citation records `"page_basis": "synthetic"` internally | Convert via LibreOffice (heavier image) |
| D4 | Quality score | `quality = mean over scenarios of (key_point_coverage × (1 − hallucination_rate_of_that_answer))`. One number for `--min-quality`, with components in the CSV | Accuracy only (ignores hallucination) |
| D5 | State | One uvicorn worker, in-process async ledger and limiters. Multi-worker would need Redis, documented as "next step" | Redis now (extra moving part) |
| D6 | Documents | Commit the 16 files under `data/documents/` (check total size first) so `docker compose up` works for graders | Mount from outside (graders may lack the zip) |
| D7 | Dev models | **Decided:** Groq free tier only (OpenAI-compatible, `https://api.groq.com/openai/v1`). Models available on the key (2026-12-12): `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`; measured limits 8,000 tokens/minute and 1,000 requests/day per model; gpt-oss models bill hidden reasoning tokens, so `reasoning_effort: low` is set. Use at least 3 Groq models spanning small/mid/large and, where possible, 2 model families (judge from a different family than the drafter). `price_per_million_tokens` uses public paid list prices so cost metrics are meaningful; `limits` use the actual free-tier RPM/TPM. Evidence size per prompt is sized to the lowest TPM limit. Full-provider-outage fallback is tested with the fake provider, since there is only one real provider | Add Gemini/Ollama later via config only |
| D8 | Held-out split | Eval scenarios carry `split: dev|test`. The optimizer selects on dev, then re-validates the winner on test and reports both. This shows the selection is not overfit | Single set |
| D9 | Error mapping | `budget_exceeded` → 402, `rate_limited` → 429, `timeout` → 504, `upstream_error` → 502, `invalid_request` → 422, `internal` → 500 | n/a |
| D10 | Judge | A separately configured `eval.judge_model` (strongest available), `temperature=0`. Its cost counts against the optimizer budget | Same model as the pipeline (rejected: self-grading bias) |

## 2. Architecture

```
POST /v1/plan ─► API (validate, request_id, per-request cost cap)
                  │
                  ▼
        Pipeline (4 LLM steps + 1 non-LLM step)
   analyze ─► retrieve ─► select ─► draft ─► verify ─► response
     LLM       hybrid     LLM       LLM      LLM+det
                 │          │         │        │
                 └──────────┴─────────┴────────┘
                            ▼
                      LLM Gateway
        (adapters, rate limits, retries, fallback, cost ledger)
                            ▼
                OpenAI-compatible / Anthropic providers

offline: ingest ─► data/index/ (chunks, FTS5, vectors, doc registry)
offline: optimize / eval ─► reuse the same Pipeline + Gateway
```

### Repo layout
```
config/models.yaml  config/selected.yaml  config/doc_registry.yaml  config/app.yaml
data/documents/  data/index/            (index is generated, git-ignored)
src/planner/{config,ingest,registry,retrieval,gateway,pipeline,prompts,api,cost,errors}.py
src/planner/eval/{metrics,judge,runner}.py   src/planner/optimize/{search,report}.py
eval/scenarios.jsonl  reports/  tests/  tools/fake_provider/  client/  docker-compose.yml
Dockerfile  README.md  .env.example  Makefile
```

---

## Phase 0: Document audit and precedence registry (about 0.5 day)

**Goal.** Know exactly what is in the 640 pages and which rule is currently in force before writing any retrieval code.

**Work.**
1. Extract text per page for all 16 files. Produce `reports/doc_audit.csv` with: file, type, pages, chars per page, pages with fewer than 50 characters (possible scans), tables detected.
2. Read the documents and hand-write `config/doc_registry.yaml`, one entry per file:
   `id, issuer (SEBI|NSE), title, date, kind (circular|annexure|regulation|faq|corrigendum|undertaking), status (in_force|superseded|partial), supersedes[], amends[], amended_by[], notes`.
   Known pairs to resolve (from the filenames): 13 vs 14 (RA Regulations at two dates), 10 vs 11 (trading-software circulars, 2025 vs 2026), 08 (corrigendum to 04/05), 03 vs 04/05, 12 (2026-11-20 static-IP undertaking, newest document), and 09 (FAQ: interpretive, not binding like a circular).
3. Write `docs/precedence.md`: a one-page table of "topic → governing document → what it replaced".
4. "In force" is judged as of the run date (today is 2026-12-12). The registry has an `as_of` field so the date is explicit and changeable.

**Metrics / exit gate.**
- 16/16 files parse, with a page count matching the PDF.
- Number of scanned or empty pages is known. If more than 2% of pages are scans, add an OCR step to Phase 1, otherwise note the gap in the write-up.
- Every document is `in_force`, `superseded` or `partial`, and every supersession links to a concrete source sentence you can quote.

**Risks.** Partial amendments (a later circular changes one clause only) cannot be expressed as a binary flag. Use `amends` with a note naming the clause, and let the draft step cite both.

---

## Phase 1: Ingestion and retrieval (about 1.5 days)

**Goal.** Given a question, return the right chunks with correct document and page, preferring in-force sources.

**Design.**
- **Parsing.** PyMuPDF per page, page-bounded. Layout order is preserved. Repeated headers and footers are stripped by frequency. DOCX is parsed with python-docx using D3.
- **Chunking.** Chunks never cross a page boundary, so each chunk has exactly one page and quote verification is a simple substring test. Target 200–350 tokens, split on paragraph or numbered-clause boundaries, with 15% overlap inside a page. Numbered clauses ("3.2(b)") are kept intact when possible.
- **Chunk record.** `chunk_id` (stable hash of doc+page+ordinal), `document` (exact filename, used as-is in citations), `page`, `text`, `section_hint`, plus registry fields `status, date, issuer`.
- **Index.** sqlite FTS5 for BM25 and a numpy matrix of embeddings (about 2–3k chunks, brute-force cosine is fast enough). Rebuilt by `python -m planner.ingest`, and automatically on container start if `data/index/` is missing. The index stores a hash of documents + chunker version.
- **Search.** Hybrid: BM25 top 30 + dense top 30, fused with reciprocal rank fusion, then a **currency adjustment**: chunks from `superseded` documents are kept but marked, and are demoted when an in-force chunk covers the same topic. Superseded text is never dropped, because the answer may need to say "older rule X was replaced by Y".
- **Quote normalisation** (shared utility used here and in Phase 3): Unicode NFKC, collapse whitespace, rejoin line-break hyphenation, unify quotes and dashes, case-insensitive.

**Metrics.** Measured on a retrieval gold set (a by-product of the eval scenarios: each has `gold_citations = [(document, page)]`). Early on, use at least 15 hand-labelled queries.
- **Recall@k** (k = 5, 8, 15): fraction of gold (doc, page) pairs among the top k.
- **MRR** of the first gold hit.
- **Currency accuracy:** on amended-document queries, the share where the in-force document ranks above the superseded one.
- Ablation table: BM25 only vs dense only vs hybrid vs hybrid + currency. This table goes in the write-up.

**Exit gate.** Hybrid recall@8 ≥ 0.85 and currency accuracy ≥ 0.9 on the gold queries. Otherwise tune chunking and fusion before moving on.

**Tests.** Every chunk has one valid page. Re-ingesting yields identical chunk IDs. Quote normalisation round-trips known tricky strings (ligatures such as "ﬂ", hyphenation).

---

## Phase 2: Config and LLM gateway (about 1.5 days)

**Goal.** One component through which all LLM traffic flows, making models swappable by config and concurrency, failure and cost safe.

### 2.1 Config (`config/models.yaml`)
The assignment's fields are required. Optional extras have defaults: `timeout_s` (60), `max_output_tokens` (2048), `supports_temperature` (true), `fallback` (ordered list of model IDs). Loading validates everything (unique IDs, env var present for models actually used, `api ∈ {openai, anthropic}`) and fails with a message that names the offending entry. Environment variables set the money limits: `MAX_COST_PER_REQUEST_USD` (default 0.10), `TOTAL_BUDGET_USD` (default 5.00), `MAX_CONCURRENCY` (25), and the config path.

### 2.2 Adapters
- **OpenAI-compatible:** `POST {base_url}/chat/completions`, Bearer key, reads `usage.prompt_tokens/completion_tokens`.
- **Anthropic:** `POST {base_url}/v1/messages`, `x-api-key` and `anthropic-version` headers, `system` as a separate field, `max_tokens` always sent, reads `usage.input_tokens/output_tokens`.
- Both return one normalised `LLMResult{text, input_tokens, output_tokens, model_id, latency_ms}`. If a provider omits usage, fall back to the character-based estimate and flag the call `usage_estimated` (rare, logged).
- **JSON output** is not delegated to provider features, which are non-portable. The prompt requests JSON, a tolerant parser extracts it, and one repair call is allowed on parse failure. Repair calls are charged like any other.

### 2.3 Rate limiting
Per model: a sliding-window RPM limiter and a TPM limiter. TPM works on estimated tokens (`chars/3.5 + max_output_tokens`, conservative) which are reserved before the call and reconciled to actuals after. Waiters queue FIFO with a maximum wait. A global semaphore caps in-flight provider calls. When a model's limit would be exceeded the call waits. If the wait would exceed its deadline, the call counts as `rate_limited` and falls back.

### 2.4 Retries, timeouts, fallback
- Per attempt: timeout `timeout_s`. Retry on 429, 5xx, timeouts and connection errors, with exponential backoff and full jitter, honouring `Retry-After`. Default 3 attempts. Do not retry other 4xx (bad key, bad request): fail over immediately.
- After attempts are exhausted, move to the next model in the step's fallback chain. The chain comes from `selected.yaml` (Phase 5), or the model's `fallback` list, or the remaining models ordered by cost.
- A simple circuit breaker marks a model "cooling" for 30s after 3 consecutive failures, so 25 parallel requests do not each rediscover a dead provider.
- The model actually used is recorded per step in `usage.models`.

### 2.5 Cost ledger
- Money is stored as **integer micro-dollars** (no float drift). `cost = in_tokens × price_in + out_tokens × price_out`, rounded up.
- **Reserve, then settle.** Before each call, reserve the worst-case cost (estimated input + `max_output_tokens`). Reservation is rejected if `request_spent + request_reserved + new > per-request cap` or `global_spent + global_reserved + new > total budget`. After the call, settle to the real cost and release the difference. A call that timed out after being sent is settled at the estimated **input-side** cost only (output unknown); other failed attempts cost nothing. The prompt estimate is `chars/3 x scale + 100` tokens with `scale` starting at 1.3 and raised per model whenever real usage exceeds it, so the first wave of parallel calls is covered by the 100-token template overhead. If a provider still reports more than reserved, the ledger records an `overrun` (bounded by that estimation error), and all later reservations are refused once a cap is crossed.
- Guarded by an `asyncio.Lock`, with per-request sub-ledgers rolled into the global one.
- Over-cap means a typed `BudgetExceeded` error with `{scope: request|total, cap, spent, needed}`. The API returns 402 and a clear message. Spending already done stays recorded.
- Per-request `max_cost_usd` in the body is clamped to the env cap (it can lower, never raise it).

**Metrics and tests (using `src/planner/fake_provider.py`, a local server that speaks both APIs with injectable latency, 429s, 500s, hangs and malformed bodies).**
- 50 parallel pipeline-sized workloads against limits of 60 RPM / 100k TPM: **0** limit violations as observed on the fake provider's own request log.
- Ledger: 1,000 concurrent settle calls total exactly the sum of the individual costs (property test).
- Budget: a cap set below the cost of 3 calls stops at the call that would cross it, and `spent ≤ cap` always.
- Failure injection: primary returns 429/500/hang, so the fallback answers. Total failure gives a clean 502 and no hung request.
- Swap test: adding a model to the YAML makes it usable with zero code change.

**Exit gate.** All of the above pass in CI-style `pytest`, plus `tools/loadtest.py` runs 25 concurrent mock requests with a p95 latency printed.

---

## Phase 3: Pipeline v1 and service API (about 1.5 days)

**Goal.** An end-to-end `POST /v1/plan` with verified citations, on a single fixed model per step (baseline).

### 3.1 Steps
| Step | LLM? | Input → Output |
|---|---|---|
| `analyze` | yes | Scenario → `{actors, activities, sub_questions[≤6], search_queries[≤8]}` (who: broker, RA, fintech, etc.; what: API access, order placement, etc.) |
| `retrieve` | no | Search queries → candidate chunks (hybrid + currency flag), capped at about 25 chunks |
| `select` | yes | Candidates + sub-questions → ≤12 chunk IDs judged relevant, each with a one-line reason, flags "conflicts with / superseded by" |
| `draft` | yes | Selected chunks (full text, with doc, page, status) → JSON `{plan[], not_allowed[], open_questions[]}`. Each plan or not-allowed item cites `chunk_id` + `quote` |
| `verify` | LLM + deterministic | Per claim: (a) deterministic check that the quote is a verbatim normalised substring of the cited chunk, (b) LLM judgement `supported / partial / unsupported` on whether the quote backs the claim |

Step names are listed in `config/app.yaml` so the optimizer discovers them. It never hard-codes them.

### 3.2 Behaviour rules (in the prompts and enforced in code)
- Only the supplied chunks may be used. If chunks do not settle a point, it goes in `open_questions` with `why_unclear`. Never guess.
- When chunks conflict, prefer the in-force document and say so in the `why` text, e.g. "Relied on 11_... (2026-04-30), which replaces 10_...". The assignment's response shape has no separate field for this, so it goes in `why`.
- Every plan step has at least one citation. Every `not_allowed` item has a citation for the prohibition and one for the alternative where it exists.
- The system, not the model, resolves `chunk_id` → `{document, page}`. A model cannot invent a filename or page.
- Verify outcome: a claim failing the deterministic check is **dropped**. A claim judged `unsupported` is dropped. `partial` is kept but its `why` is softened by the verify step. If a dropped claim was central, a corresponding open question is added ("could not substantiate X from the documents"). One redraft is not attempted in v1 (keeps cost predictable). Dropped-claim counts are logged for the hallucination analysis.
- Scenario text is untrusted input: it is placed in a delimited block and the prompts tell the model to ignore instructions inside it.

### 3.3 API
- `POST /v1/plan` exactly as in section 4.4. Additional: `X-Request-Id` response header, `GET /healthz`, `GET /v1/usage` (total spend vs budget, for operators).
- Validation: `scenario` non-empty and ≤ 4,000 characters, `max_cost_usd > 0`.
- Errors always `{"error": {"type", "message"}}` with the D9 status mapping. No stack traces in bodies.
- `usage` is filled from the request sub-ledger: `cost_usd`, tokens, `latency_ms`, and one `{step, model}` per LLM step (for fallbacks, the model that actually answered).

**Metrics and tests.**
- **Schema validity:** 100% of outputs on all eval runs parse into the response model.
- **Deterministic citation validity** (quote found on cited page): reported per run, the first half of the hallucination rate.
- Golden test on scenario 1 from the assignment against recorded model output (no network).
- Error-path tests for each error type.

**Exit gate.** The three sample scenarios from the assignment return well-formed answers with all citations verified, on a single model. Their cost and latency are logged as the first data point.

---

## Phase 4: Evaluation harness (about 1 day, scenario writing starts in Phase 1)

**Goal.** A trustworthy, repeatable measurement of accuracy, hallucination, cost and latency.

### 4.1 Eval set (`eval/scenarios.jsonl`, target 26, minimum 20)
```json
{"id": "s07", "split": "dev", "category": "not_allowed",
 "scenario": "...",
 "key_points": [{"id": "k1", "text": "must obtain exchange approval for each strategy", "kind": "plan|not_allowed|open_question",
                 "gold_citations": [{"document": "05_...pdf", "pages": [7, 8]}]}],
 "must_flag_open": false, "notes": "which circular governs, why"}
```
Coverage: at least 3 `not_allowed`, at least 3 `open_question` (the documents genuinely do not settle it), at least 3 `amended` (older document replaced or amended, including 13/14 and 10/11), plus plain plans across brokers, analysts, fintech apps, retail clients, API/static-IP, empanelment, 2FA, client terms. Split about 70% dev / 30% test. Each scenario is written by reading the documents and checking the gold pages, not by asking a model. The 3 assignment scenarios are included.

### 4.2 Metrics (definitions that go into the README and write-up)
- **Accuracy (key-point coverage).** For each key point, a judge call (D10) answers `covered: yes/no` given the answer's plan / not_allowed / open_questions text. A point counts as covered only if the answer also cites at least one accepted (document, page) for it. Scenario score = covered / total key points. For `open_question` kind, credit requires the answer to flag it as open and not assert a rule. Report mean score and citation precision/recall vs gold pages as separate figures.
- **Hallucination rate.** Claim = every plan step and every `not_allowed` item. A claim is unsupported if it has no citation, **or** a citation whose quote is not on the cited page (deterministic), **or** the judge says the quote does not support the claim. `rate = unsupported claims / all claims`. Reported split into the deterministic part and the judge part. Because the judge is itself a model, spot-check 20 judged claims by hand and report the agreement in the write-up.
- **Cost per answer.** Mean, p50, p95 of `usage.cost_usd` from the ledger. It excludes judge cost, which is reported separately.
- **Latency.** p50, p95 end to end (sequential runs for cleanliness, plus the concurrent run from Phase 6).
- **Quality** (for the optimizer) is defined in D4.

### 4.3 Runner
`python -m planner.eval --eval eval/scenarios.jsonl --split dev|test|all --out reports/eval_<ts>.json`. It writes per-scenario rows (answer, per-claim verdicts, scores) and a summary CSV. Judge calls are cached by input hash so a re-run is free. It uses the same Pipeline and Gateway as the service and obeys the same budget cap.

**Exit gate.** Baseline (strongest model on every step) is recorded with all four metrics. This is the "before" in the write-up. The judge is validated on at least 20 hand-checked items.

---

## Phase 5: Model-selection optimizer (about 1.5 days)

**Goal.** `optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5` finds the cheapest model-per-step assignment meeting the bar while spending at most the budget.

### 5.1 Search space and why brute force fails
With M models and S LLM steps there are M^S combinations (e.g. 5^4 = 625), each needing N scenarios. At roughly 4 LLM calls and a few cents per answer, even 20 scenarios × 625 is far over $5. So the search must be adaptive.

### 5.2 Algorithm (all parameters from config, no model names in code)
1. **Preflight.** Ping each configured model with a tiny request. Exclude failing ones, with the reason recorded. Rank models by `price_in + price_out` (a proxy for capability). Models priced at 0 rank first and are not excluded for being free.
2. **Anchor.** Run the all-strongest assignment on the dev split. This gives `Q_ref`, `cost_ref`, and fills the **step cache**. If `Q_ref < min-quality`, report infeasible clearly, write the best-effort result flagged `below_bar`, and exit non-zero.
3. **Step cache.** Each LLM step is cached on `hash(step, model, prompt input)` at temperature 0. When only the `draft` model changes, `analyze`, `retrieve` and `select` results are reused. This is the biggest saving, and the CSV records cache-hit rates.
4. **Coordinate descent, costliest step first.** For each step, try cheaper models in ascending price against the current best assignment with the other steps held fixed:
   - **Screen** on a small fixed subset (6 scenarios, stratified by category). If the screen score is below `min-quality − margin`, **drop** the candidate and stop trying even cheaper models for that step (monotonic assumption, documented).
   - **Full** evaluation on the whole dev split for survivors. Accept if `quality ≥ min-quality` and cost is lower. Passes repeat until no step improves, or the budget stops them.
5. **Budget guard.** The optimizer owns a ledger with cap `--budget-usd`. Before each evaluation, it estimates the cost from observed per-answer cost and refuses to start one it cannot finish. When the budget runs out it stops and writes the best feasible assignment found (`budget_exhausted: true`).
6. **Validate and fallback chains.** Re-run the winner on the test split and report dev vs test. Per step, also record the models that individually passed screening as ordered fallbacks for `selected.yaml`.
7. **Noise handling.** Temperature 0, one run per point. If a candidate lands within `0.02` of the bar, re-run the borderline scenarios once before deciding.

### 5.3 Outputs
- `config/selected.yaml`: per step `{model, fallbacks[]}`, plus `{min_quality, dev_quality, test_quality, cost_per_answer, models_config_hash, generated_at}`. The server refuses to start with a stale hash? **No**: it warns and continues, because graders will edit models and re-run optimize.
- `reports/optimize.csv`, one row per combination actually evaluated: `combo_id, <step>_model…, stage (screen|full), n_scenarios, accuracy, hallucination_rate, quality, cost_per_answer, p50_ms, p95_ms, search_cost_usd, cache_hit_rate, decision (kept|dropped|best|skipped_budget)`.
- Console summary: combos evaluated vs full grid size, total search spend vs budget, "before vs after" cost per answer.

**Metrics / exit gate.**
- Search evaluates at most about 15–25% of the full grid (the number is reported).
- Total search spend ≤ `--budget-usd` on every run (asserted in tests against the fake provider).
- Final quality ≥ `--min-quality` on dev and test within a reported tolerance, or is clearly flagged.
- Cost per answer after optimisation is lower than baseline, and the write-up names the step(s) whose downgrade drove it.
- Re-running with a different `models.yaml` (fake provider with 3 vs 6 models) works without a code change (test).

---

## Phase 6: Python client, Docker and concurrency proof (about 1 day)

### 6.1 Client (`client/`, installable via `pip install ./client`)
- Package `compliance_planner_client`. Depends only on httpx and pydantic. Own `pyproject.toml`.
- `PlannerClient` (sync) and `AsyncPlannerClient` with `plan(scenario, max_cost_usd=None) -> PlanResponse`, `usage()`, `health()`.
- Typed models mirror the API: `PlanRequest, PlanResponse, PlanStep, Citation, NotAllowedItem, OpenQuestion, Usage, ModelUse`.
- Exceptions: `PlannerError` (base) → `BudgetExceededError` (with scope, cap), `RateLimitedError` (with `retry_after`), `PlannerTimeoutError`, `ServerError`, `InvalidRequestError`, `PlannerConnectionError`. Mapped from the server's `error.type`, not just the status code.
- Retries: 429 (honour `Retry-After`), 502/503, connection errors. Exponential backoff with jitter, default 2 retries, configurable. No retry on `budget_exceeded` or on 4xx. Timeouts are not retried by default, because the server may already have spent money (the option exists and is documented).
- Tests using `httpx.MockTransport`: success parsing, each exception mapping, retry counts and delays, async parity.

### 6.2 Docker and README
- `docker compose up` builds one image and starts the service, with `.env` for keys and the index built on first start (or at build) and cached in a volume. Healthcheck on `/healthz`. A `fake-provider` compose profile lets anyone try the system with no keys.
- `.env.example` lists every variable. README sections: quickstart, adding or swapping a model, setting budgets, `optimize`, running eval, running tests, interpreting reports, known limits.
- Secrets: nothing committed. Add a startup check that refuses to log keys, and a pre-commit scan for key patterns.

### 6.3 Concurrency proof (`tools/loadtest.py`)
25 and 50 parallel `POST /v1/plan` against (a) the fake provider with realistic latency and tight limits, and (b) the real configured models if keys are available.

**Metrics / exit gate.**
- 25 parallel: 100% completed or cleanly errored, 0 provider-limit violations (from the fake provider log), p50/p95 latency reported.
- Sum of `usage.cost_usd` across responses equals the ledger delta exactly. Token totals likewise.
- Chaos run: kill or slow one provider mid-test. Requests fall back, and none hang.
- Budget-cap run: a low `TOTAL_BUDGET_USD` produces clean 402s and total spend never exceeds it.
- `pip install ./client` in a clean venv, then the client's own tests pass. `docker compose up` from a fresh clone works.

---

## Phase 7: Write-up and hardening (about 1 day, with 0.5 day buffer)

**Write-up (2-page PDF), assembled from `reports/` and the incident log.**
1. Pipeline steps and rationale; how documents are prepared and retrieved (include the Phase 1 ablation).
2. How the search works and the `optimize.csv` results table (trimmed).
3. Cost per answer before and after, and what drove the change.
4. One real wrong or invented answer: what the system produced, how it was caught (deterministic check, judge, or my reading), and the fix (prompt, chunking, verify rule, etc.).
5. What broke under parallel load or provider failure, and the fix.
6. What I would do next in another week (Redis ledger, cross-encoder rerank, larger eval set, OCR).

**Incident log (`docs/incidents.md`).** Started in Phase 3. Every wrong answer or failure is logged with date, symptom, cause and fix, so section 4 and 5 of the write-up are copy-paste, not memory.

**Hardening checklist.** No keys in git history; commit history is intact and never squashed; fresh-clone test; `make test` green; README commands verified literally; one demo script for the live follow-up round, plus a list of "where to change X" (add a step, change a limit, change the quality formula), since the live extension will be a new constraint.

---

## 3. Requirement traceability

| Assignment requirement | Phase | Verified by |
|---|---|---|
| Plan / not allowed / open questions with citations (3) | 3 | schema tests, eval |
| Only supplied docs; newest rule wins and is named (3) | 0, 1, 3 | currency accuracy, `amended` scenarios |
| Any model by config, both APIs (4.1) | 2 | swap test |
| `optimize` command, `selected.yaml`, `optimize.csv`, budget (4.2) | 5 | budget assertion test |
| 25 parallel, rate limits, retries, fallback (4.3) | 2, 6 | fake-provider tests, load test |
| Per-request and total caps, exact totals (4.3) | 2 | property + cap tests |
| `/v1/plan` and error format (4.4) | 3 | API tests |
| Client library with tests (4.5) | 6 | client tests |
| 20+ scenarios with category minimums, 4 metrics explained (4.6) | 4 | eval run |
| `docker compose up`, README (4.7) | 6 | fresh-clone test |
| 2-page write-up (5), no keys committed (6) | 7 | checklist |

## 4. Timeline (7 days)

| Day | Work |
|---|---|
| 1 | Phase 0, start Phase 1 (parsing, chunking); begin writing eval scenarios as you read |
| 2 | Finish Phase 1 (retrieval metrics); start Phase 2 |
| 3 | Finish Phase 2 (gateway and fake provider tests) |
| 4 | Phase 3 (pipeline and API); first end-to-end run |
| 5 | Phase 4 (eval and baseline); start Phase 5 |
| 6 | Finish Phase 5; Phase 6 (client, Docker) |
| 7 | Load tests, Phase 7 write-up, buffer for fixes and submission |

Cut line if time slips: keep Phases 0–5 and the gateway tests solid. Phase 6's client and Docker are required, so keep them thin. Drop D8 (held-out split) and the circuit breaker first.

## 5. Open risks
- **Model access (D7).** Free tiers have tight limits, so optimizer runs may need a local model plus one hosted model. Decide this at the start of Phase 2.
- **Scanned pages** (found in Phase 0) would add OCR work.
- **Judge reliability.** Mitigated by the hand-checked sample, and by treating the deterministic citation check as the primary hallucination signal.
- **Optimizer noise** at small N. Mitigated by the margin, borderline re-runs and the test split, and by being honest about it in the write-up.
