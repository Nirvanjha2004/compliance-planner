# The journey: how the Compliance Planner was built

A chronological account of what was done, what was measured, what went wrong and why. Companion files:
`docs/incidents.md` (every problem: symptom, cause, fix), `docs/improvement-plan.md` (the accuracy plan),
`SPEC.md` (decisions), `PLAN.md` (task status). This file is **updated at every milestone**; the newest entry is at the bottom of each section.

## 0. The task and the working method
Build a RAG service over 16 SEBI/NSE documents (about 600 pages). Given a business scenario it must return a cited plan, a not-allowed list with the nearest allowed alternative, and open questions where the documents do not settle something; when documents conflict, the rule in force wins. Models must be swappable by config only, an optimizer must pick the cheapest model per step that meets a quality bar, the service must handle 25 parallel requests with exact cost totals, and everything must be measured honestly.

Working method chosen on day one: **phase by phase, each phase gated by a printed metric**, written decisions first (`SPEC.md`), then a task plan (`PLAN.md`), commits and pushes at every phase with the full history kept.

Provider decision: free tiers only. Started Groq-only; Gemini added later by config (section 5).

## 1. Phase 0 and 1: understand the documents, build retrieval (2026-12-12)
- **Audit:** 16 of 16 files parse, 599 pages, only 2 near-empty pages (0.3%), so no OCR needed.
- **Precedence registry** (`config/doc_registry.yaml`): which document supersedes or amends which (10 -> 11, 13 -> 14, 08 amends 05/06, 02 overtakes the timelines in 01 and 04, 12 restricts static IP, 09 FAQ is non-binding, 15 rescinds listed circulars). Reading the documents by hand to build this is what later made the "amended" scenarios possible to label.
- **Index:** page-bounded chunks (1,203), BM25 plus local embeddings (bge-small) fused by reciprocal rank, chunks of superseded documents demoted x0.5.
- **Gate, 25 hand-labelled queries:**

| mode | recall@5 | recall@8 | recall@15 | MRR | currency acc. |
|---|---|---|---|---|---|
| bm25 | 0.83 | 0.90 | 0.98 | 0.77 | 1.00 |
| dense | 0.71 | 0.79 | 0.91 | 0.69 | 1.00 |
| hybrid | 0.85 | 0.91 | 0.92 | 0.82 | 0.67 |
| hybrid + currency demotion | 0.85 | 0.91 | 0.92 | 0.85 | 1.00 |

Hybrid alone picked superseded documents (currency 0.67); the demotion fixed it. Gate (recall@8 >= 0.85, currency >= 0.9) passed.

## 2. Phase 2: the gateway (2026-12-12)
Every model call goes through one place that owns money and rate limits: an integer micro-dollar ledger (reserve, then settle), a sliding-window limiter (requests, tokens, per day), retries with jittered backoff, timeouts, a fallback chain and a circuit breaker.
- **Gate on a fake provider** that counts its own limit violations: 25 and 50 parallel requests all completed with **0 violations** and exact totals; a failing primary was covered by fallback; a tight budget was refused with 402 and not overspent.
- **Problems found by the tests, not by luck:** the ledger overspent a budget because the token estimate ignored chat-template overhead (I-001); the limiter let the provider's own limit be breached because two windows disagreed by milliseconds (I-002).

## 3. Phase 3: the pipeline and API (2026-12-12)
Steps: analyze (model) -> retrieve (code) -> select (model) -> draft (model) -> verify (code plus model). The model names a chunk id and a quote; the system resolves the document and page and **drops any claim whose quote is not verbatim on the cited page**, turning it into an open question.
- First real runs on the three assignment scenarios: 6-step cited plans, about $0.0015-0.002 and 5-7 s per answer, every quote verbatim.
- **Problems:** concurrent searches crashed sqlite (I-003); a good answer was thrown away because the model wrote chunk ids with non-breaking hyphens (I-004); the third request in a row hit the free-tier token limit (I-005).

## 4. Phase 4: measuring honestly (2026-12-12 to now)
27 scenarios (later 28) written by reading the documents, each with key points and gold (document, page) citations, split dev/test; an independent judge model scores coverage and support. Definitions: accuracy = share of key points covered; hallucination = claims whose quote does not support them; quality = accuracy x (1 - hallucination).

### 4.1 Every dev run, in order (17 dev scenarios)
| # | label | what changed | accuracy | quality | notes |
|---|---|---|---|---|---|
| 1 | baseline | gpt-oss-120b on all steps (Groq) | 0.43 | 0.40 | hallucination 2.3%; 3 of 17 answers had a step silently swapped to a weaker model |
| 2 | baseline_v2gold | same answers, gold widened to equivalent doc-11 pages | 0.51 | 0.48 | a measurement fix, not progress (I-006) |
| 3 | tuned1 | new select/draft prompts, 24 candidates | 0.41 | 0.41 | **a drop, but invalid**: 13 of 17 answers had steps swapped to gpt-oss-20b (I-008) |
| 4 | tuned1_strict | strict mode, no fallback | - | - | all 17 failed: Groq 429 (daily cap, I-009) |
| 5 | gemini_baseline | gemini-3.5-flash on all steps | 0.11 | 0.11 | only 3 of 17 finished: that model allows 20 requests per day (I-012) |
| 6 | gem35lite | gemini-3.5-lite on all steps, strict | 0.48 | 0.48 | **first clean baseline**; 0% hallucination; $0.0008 per answer |
| 7 | tuned2 | draft sees sub-questions; select snippets 320, up to 10 | 0.51 | 0.51 | within noise; covered key points unchanged at 23 (I-013) |
| 8 | tuned3 | query-aware previews for select; judge changed to gpt-oss-120b | 0.54 | 0.53 | two changes at once, no attribution (I-014) |
| 9 | tuned4 | select can only add to the top 6 search hits | 0.51 | 0.51 | evidence loss fixed (found-not-selected 12 -> 3) but score did not rise (I-014) |
| 10 | tuned5 | local reranker (jina turbo) fused with search order | **0.63** | **0.63** | first clear gain; citation recall 0.77, currency 100%, open-question flagging 100% (I-015) |
| 11 | measure_v2 | **same answers as #10**, corrected yardstick (I-016) | **0.71** | **0.71** | a measurement change only; see 4.3 |
| 12 | noise_a, noise_b | no change, fresh answers, to measure run-to-run noise | - | - | **both invalid**: quota (Gemini 500 requests/day, Groq judge limits); run A finished 10 of 17 and its per-scenario results differed from the same system's earlier run by up to 0.57 (I-017) |

### 4.2 What each lesson cost us
- **Silent fallback made a comparison meaningless (#3).** The gateway is built to swap to another model when one is busy, which the assignment requires for serving. Under free-tier limits it quietly rewrote 13 of 17 answers with a weaker model, so a prompt change looked like a regression. Fix: a strict mode for evaluation.
- **The free tiers shaped everything.** Groq: 8,000 tokens per minute per model and a probable daily token cap, so a 17-scenario run took about 30 minutes and sometimes returned nothing. Mistral: key valid but the free plan was not active on the account (402). Gemini: three models added by config only; limits found by probing (15 requests per minute for the lite models; 5 per minute and **20 per day** for the strongest one, which made it unusable for evaluation).
- **A hidden-cost bug.** Gemini bills hidden "thinking" tokens in `total_tokens` but not in `completion_tokens`; the ledger would have undercounted spend and could have broken the budget cap. Fixed and unit-tested (I-011).
- **Prompt edits stalled near 0.5.** Three rounds of prompt and retrieval tuning moved nothing outside noise.
- **The measurement found the real problem.** Counting how often the gold page survives each stage showed the select model (a lite model reading 320-character previews) was discarding evidence that search had already ranked in the top 10: 42 of 47 key points had their page in the top 10 by search rank, only 28 after select. Making select additive fixed the loss; a local reranker (tested offline on 47 key points first) then put the right pages at the top (gold page in the top 4: 30 of 47 -> 41), and the score moved.
- **Daily quotas are a resource to plan.** A full dev run costs about 70 Gemini calls against a 500-per-day cap, so about six runs a day per model; failed runs now announce themselves as INVALID instead of printing a low score.
- **Dev scores are no longer unbiased.** Every change was chosen by looking at dev results. The test split stays untouched until one final run.

### 4.3 The yardstick itself was wrong in places (I-016)
Reading the 15 judge-related misses by hand showed about 9 of the 21 missed key points were measurement problems: bundled key points scoring zero for a half-right answer (5), correct citations to an equivalent page in another document (4). Worse, **one gold label was wrong**: scenario s15 claimed the documents state no minimum net worth for an algo provider, but doc 11 p64 clause 15.1.1.4 says "Minimum Networth requirement is Rs. 1 Crore"; I had searched "net worth" as two words and missed the document's spelling. All other "the documents do not say" labels were re-checked with spelling variants and held.
Fixes (step 1 of `docs/improvement-plan.md`): s15 corrected and a verified replacement open-question scenario (s28, appeal route, absent from all 16 documents); 16 bundled key points split into single facts (83 -> 102 key points); a written equivalent-page rule (a citation counts if its page is gold or its quote also appears on a gold page, 60% word 5-gram overlap) applied to every scenario; citation credit now requires the answer item the judge names as stating the point; open-question key points need only the judge's yes (a scoring bug that had demanded citations for "the documents do not say").
Rescoring the same answers as run #10 with the corrected yardstick gives 0.71 versus 0.63. That is a better reading of the same system, not an improvement of it.

### 4.4 Step 2 tested offline and rejected (I-018)
Reserving evidence slots per sub-question gave no gain over the current global rerank (gold page in the top 6: 49 of 57 for every variant). Retrieval is at its ceiling, so the remaining misses are the draft step's. Cost of the experiment: no model calls, one offline script. Lesson: test a retrieval idea offline before wiring it in; this one saved a run of scarce quota.

### 4.5 Step 3 (draft prompt rewrite) tried and reverted (I-019)
One run with three edits at once scored 0.54 against 0.76 on the 15 scenarios the judge could finish (the Groq judge ran out of its 200,000-tokens-per-day cap before s24 and s26). The suspected cause (longer quotes dropped by the check) was disproved from the trace. Reverted; the prompt is kept in `docs/experiments/` as evidence. Learned: judge tokens, not only answer calls, are a daily budget.

### 4.6 Second "complete" pass built, measured, switched off (I-020)
It added 13 items over 17 scenarios and moved quality 0.712 -> 0.689 (noise), at +45% cost. The pair of runs also gave a first honest noise reading: means differ by 0.02 but single scenarios by up to 0.5. Conclusion so far: prompts and extra passes with the cheap model do not move the score; the remaining lever is a stronger draft model, which the optimizer has to find.

### 4.7 The diagnosis that corrected me (I-021)
Before trying a stronger draft model I classified the 22 lost key points. For 13 of them the chunk that holds the fact never reached the draft model (8 not among the 24 candidates, 5 ranked 12-22 and not selected). I had measured retrieval by page, not by chunk, and so told the user retrieval was at its ceiling and the problem was the draft step. That was wrong for about 60% of the losses; the prompt and second-pass experiments were aimed at the smaller part.

### 4.8 Neighbour expansion built, measured, switched off (I-023, I-024)
Offline check: 8 of the 13 unseen fact chunks sit next to chunks the draft already gets. Built it; one dev run: 6 key points gained (the predicted ones), 7 lost elsewhere, mean 0.675 against 0.712. The right evidence now reaches the lite draft model but it does not use more evidence reliably. Switched off; the optimizer will try it together with a stronger draft model.

### 4.9 The optimizer (Phase 5, I-026)
Built with a pure search class (tested with synthetic scores) and a real evaluator. Real run: 11 of 81 combinations, $0.10 of $5, best draft on `gemini-3.1-lite` at -9% cost and equal quality, below the 0.8 bar. Real models exposed two bugs the fake provider could not. The honest finding is again noise: one run on 17 scenarios cannot rank combinations that differ by under about 0.05.

## 5. Mistakes I made along the way (kept on purpose)
1. Wrote a gold label without searching all spelling variants (s15).
2. Gold lists listed one document's pages when later documents repeat the rule (cost points in 4 cases).
3. Changed two things in one run (#8) so the effect cannot be attributed.
4. Used the word "retrieved" for three different stages, which confused a real question about why the score improved; the stages are: in the 24 candidates (45 of 47), in the top 10 by rank (44), in the top 6 given to the draft model (35 before the reranker, 41 after).
5. Changed three things in the step 3 prompt run again, so a bad result could not be attributed (I-019).
6. Told the user the Groq daily window had reset after seeing only the request counter, not the token counter (the daily token cap is a separate limit).
7. Measured retrieval by gold *page* instead of by the *chunk* that holds the fact, and concluded retrieval was at its ceiling (I-021).
8. Wrote a preflight ping with 16 output tokens; reasoning models spend those thinking, so two valid models were excluded (I-026).
9. Reported one-run differences of 0.03 as if they meant something before measuring noise.

## 6. Where things stand (2026-12-13)
- Pipeline, gateway, API, client library and Docker files exist; 97 tests pass; everything is pushed to the private repository.
- Dev quality 0.71 on the corrected yardstick (0.63 on the old one); hallucination 0%; about $0.001 per answer. Assignment target for the optimizer: 0.8.
- Remaining misses: about 11 of 21 were real (5 draft not stating the point, 4 evidence given but unused, 2 not selected); plain-plan scenarios are the weakest category.
- Next: measure noise when quotas reset, then steps 3-5 of the improvement plan (step 2, per-sub-question evidence, was rejected offline: I-018; draft prompt rewrite, a stronger draft model chosen by the optimizer, optional two-pass drafting), the Phase 5 optimizer, the README load test, the 2-page write-up, and one final run on the untouched test split.

## 7. How this file is kept up to date
After every milestone: add the run to the table in 4.1, add the lesson to 4.2 or 5, add the problem to `docs/incidents.md`, then commit and push.

### 4.10 Docker and the HTTP load test (2026-12-13)
Built the image and started the container: healthy, one real request answered, an empty scenario rejected with the documented error shape. Wrote `tools/loadtest.py`, which drives the real service over HTTP against the fake provider (so no free-tier quota is used) in three cases: normal, chaos, tight budget. The books balanced in all three. My first chaos assertion was wrong (it ignored the deliberate conservative billing of timed-out calls), which I fixed in the test, not the gateway (I-027). Still open: the first start with an empty index inside the container.

Fresh-clone check: a clean clone with an empty index starts under `docker compose up --build` and becomes healthy after about 13 minutes (not the 4 I had written); README and healthcheck corrected (I-027).

### 4.11 The test-split run (2026-12-13)
Ran the 11 untouched scenarios once: quality 0.567, hallucination 0, cost $0.001 per answer (I-028). Lower than dev as expected after tuning on dev. Reported as it came out; the 0.8 bar is not met.

### 4.12 Pushing toward 0.8 (2026-12-13, I-029)
Read the test losses: most were facts never shown to the draft or shown and dropped. Built extract mode (read all 32 candidates in full, verified facts, draft cites fact ids). With the lite draft model the evidence improved but the draft could not use it; with gemini-3-flash the dev score was 0.724 (0.751 after a documented gold-citation fix that also lifts the old system to 0.72-0.73). So the real gain is small. Strong Gemini models allow only 20 requests a day on the free tier, which stopped further measurement. Lesson: a big-looking per-scenario gain can shrink to noise once old runs are scored on the same yardstick, so re-score before claiming.

I-030: built a tool that measures extraction alone (no draft). It showed the remaining misses are mostly chunks never retrieved; adding each candidate's neighbours before extraction lifted fact recall from 0.79 to 0.84. A prompt variant that looked sensible (B) scored lower and was dropped.

### 4.13 Dev to 0.776, the final test run, and wrap-up (2026-12-14, I-030 to I-035)
Neighbour expansion lifted fact recall to 0.84 (I-030); dev 0.754 (I-031). A draft rule ("an open question never replaces the plan") plus an empty-plan retry (I-032) looked neutral until I found the judge itself flips about 5% of verdicts (I-033), so I built a 3-vote judge re-score. With the strong draft model every time, dev reached **0.776** (I-034). Final run on the 11 test scenarios: **0.691** (second look; the clean first run was 0.567). Combined over all 28 scenarios: **0.742** (I-035). The 0.80 bar was not reached; the two known remaining causes (draft ignoring a qualifying fact, extraction missing a sentence in a long chunk) are documented as future work. Also corrected: the eval has 28 scenarios (17 dev + 11 test), not 27.
