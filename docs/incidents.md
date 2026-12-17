# Incident log

Every wrong answer or failure, with symptom, cause and fix. The write-up (sections 4 and 5) is built from this file.

## I-001 (2026-12-12, Phase 2): ledger overspent a budget during parallel calls
- **Symptom:** load test with a $0.0004 total budget finished with $0.00072 spent.
- **Cause:** the prompt-size estimate was `chars/3`, but providers add chat-template tokens to every prompt (gpt-oss on Groq reported 90 input tokens for a prompt estimated at about 44). The first wave of 25 parallel calls was all under-reserved.
- **Fix:** estimate is now `chars/3 x scale + 100` with `scale` raised per model from real usage; a call that still exceeds its reservation is counted as an `overrun`. Re-run: $0.000396 spent against a $0.0004 cap.

## I-002 (2026-12-12, Phase 2): provider limit breached under parallel load
- **Symptom:** 9 of 50 parallel requests were rejected by the (fake) provider's own rate limit although the gateway believed it was within limits.
- **Cause:** a request is stamped when admitted but reaches the provider slightly later, so the two sliding windows disagree.
- **Fix:** each limiter slot is held for `window + max(50ms, 5%)`. Re-run: 0 violations at 25 and 50 parallel.

## I-003 (2026-12-12, Phase 3): concurrent searches crashed with a sqlite error
- **Symptom:** 25 parallel API requests: `sqlite3.InterfaceError: bad parameter or other API misuse`.
- **Cause:** the retriever shares one sqlite connection and one embedder across worker threads.
- **Fix:** `Retriever.search` takes a lock (searches take milliseconds).

## I-004 (2026-12-12, Phase 3): a good answer was thrown away because of how the model wrote chunk ids
- **Symptom:** scenario 3 (fintech with a shared API key) returned **no plan at all**: 9 claims dropped as "no verbatim evidence" and turned into "could not be substantiated" open questions.
- **Cause:** the model wrote ids as `01-p2-02` with non-breaking hyphens (U+2011) instead of ASCII `-`, so the lookup of the chunk failed and valid evidence was discarded. This was a false drop, not a hallucination. The safety net worked (nothing unverified was shown) but the answer was useless.
- **Detected by:** the trace printed `dropped_claims=9 dropped_evidence=12` while the quotes looked right.
- **Fix:** chunk ids are normalised (unicode dashes, brackets, case) before lookup, in `select` and `verify`; unit test added. Re-run produced a 6-step cited plan.

## I-005 (2026-12-12, Phase 3): third request in a row failed with `rate_limited`
- **Symptom:** after two answers (about 7k tokens each) the third scenario failed: every model "would wait 53-62s" (limit 30s).
- **Cause:** free-tier Groq allows 8,000 tokens/minute per model. When every model was merely busy, the gateway treated waiting too long as a failure.
- **Fix:** two-pass waiting. Pass 1 queues at most `RATE_FALLBACK_WAIT_S` (8s) per model, then tries the next. If all were only busy (no provider fault), pass 2 queues up to `RATE_WAIT_MAX_S` (90s) on the first choice. A real outage still fails fast. Re-run: all three scenarios completed (about 77s total).

## I-006 (2026-12-12, Phase 4): first baseline looked much worse than it was (answer key too narrow)
- **Symptom:** dev baseline accuracy 0.43. Answers that were judged correct scored zero (s26: judge said yes to all 3 key points, but 0/3 counted).
- **Cause:** a key point counts only if the answer cites an accepted gold (document, page). My gold listed doc 05 pages, but doc 11 (April 2026 consolidated circular) restates the same rules on other pages (e.g. confidentiality on 11 p52, 10 orders/second on 11 p42-43), so correct citations did not match.
- **Fix:** verified the equivalent doc 11 pages with `grep_pages.py` and added them to the gold of 10 key points (s01, s20, s26). Rescoring the same cached answers: accuracy 0.43 -> 0.51 with no system change. Not changed: s10, where the answer cites a DMA page (11 p33) for an API question, which is a genuine error.
- **Lesson:** gold labels need review against the evidence before trusting a score; changed on dev scenarios after seeing results, so the test split is kept for the final number.

## I-007 (2026-12-12, Phase 4): where the baseline loses points (diagnosis of 25 missed key points)
- **Method:** for every missed key point, checked whether the gold page was selected, only retrieved, or never retrieved.
- **Result:** 11 selected by `select` but unused by `draft`; 9 retrieved but not selected; 5 never retrieved. Plain-plan scenarios score lowest (0.29-0.51); not-allowed 0.48; amended 0.56; open-question 0.50.
- **Safety side is fine:** final hallucination rate 2.3%; the verify step drops about a fifth of the claims (23.9% unsupported before verification).
- **Change tried:** `select` prompt asks for the chunk with the operative rule, not a related facility (DMA/IBT); `draft` prompt must answer the question directly and cover every relevant chunk (up to 10 steps); retrieval 24 candidates, 8 selected, draft max tokens 2800.

## I-008 (2026-12-12, Phase 4): accuracy DROPPED after the prompt change (0.51 -> 0.41), but the comparison was invalid
- **Symptom:** after improving prompts, dev accuracy fell to 0.41 and currency accuracy fell from 1.0 to 0.8.
- **Cause (found by counting `models_used`):** 13 of 17 answers had steps written by `gpt-oss-20b` instead of the assigned `gpt-oss-120b` (draft 11, select 9, verify 9, analyze 6). Free-tier Groq allows 8,000 tokens/minute per model; the larger prompts used more tokens, so the model was busy more often, and the gateway's fallback chain silently moved those steps to the weaker model. The run measured a mixture of models, not the prompt change. The first baseline had the same problem in 3 of 17 answers, so it is slightly contaminated too.
- **Fix:** `Gateway.strict_chain`, used only by evaluation: a step is answered only by its assigned model (waiting if busy). Normal serving still falls back, as the assignment requires (section 4.3). Answer cache invalidated. Unit test added.
- **Decision to record:** the PDF requires fallback for serving, not for evaluation. Evaluation is strict so scores describe the model named, which is what the optimizer compares.

## I-009 (2026-12-13, Phase 4): strict evaluation run produced nothing (all 17 scenarios `rate_limited`)
- **Symptom:** every scenario failed at analyze/select with HTTP 429 from Groq; `run_eval.py` then crashed converting NaN latency to int, so no report was written.
- **Likely cause (not confirmed):** Groq's free tier also has a daily token cap per model, exhausted by three large evaluation runs in one day. A later test call succeeded (920/1000 daily requests left), so the block was transient.
- **Fix:** `run_eval.py` handles the all-failed case and still writes its report. Evaluation runs are expensive on this tier (about 30 minutes each, a large share of the daily allowance), which motivated adding a second provider.

## I-010 (2026-12-13, Phase 4): second provider (Mistral) could not be used
- **Symptom 1:** first key was rejected (401) because a key from another service had been pasted into `MISTRAL_API_KEY`. Detected from its shape (length and non-alphanumeric characters) without printing it.
- **Symptom 2:** the corrected key lists models (200) but every chat call returns 402 `billing_no_api_budget_configured` ("You need a subscription to access this API") with a rate limit of 0 requests/minute: the free plan is not activated on the account.
- **Status:** open. Needs the free Experiment plan activated in the Mistral console. No Mistral model has been added to `config/models.yaml`; nothing in the service depends on it.

## I-011 (2026-12-13, Phase 4): added Gemini as a second provider (config only) and found hidden-token undercounting
- **Why:** Groq's 8,000 tokens/minute (and probable daily cap) made each evaluation run about 30 minutes and unreliable (I-005, I-008, I-009). Mistral's free plan was not available (I-010).
- **Done by config only:** three Gemini models in `config/models.yaml` via Google's OpenAI-compatible endpoint, no gateway code change. Limits measured by probing: `gemini-3.1-flash-lite` and `gemini-3.5-flash-lite` 15 requests/min, `gemini-3.5-flash` 5 requests/min (from the 429 text; Google sends no rate-limit headers). Token and daily limits are unknown; 250,000 tokens/minute is an assumption. Prices are placeholders.
- **Bug found by smoke test:** `gemini-3.5-flash` reported 1 completion token but 82 total tokens for a one-word answer. Gemini's `completion_tokens` excludes hidden thinking tokens, which are billed. The ledger would have undercounted spend and could have breached a budget. **Fix:** `parse_openai_usage` takes output = `total_tokens - prompt_tokens` when larger; unit test added. Re-check: a 10-word answer now books 196 output tokens.
- **Other findings:** `reasoning_effort: none` is rejected (400) by `gemini-3.5-flash-lite`, so it uses `low`; `gemini-2.5-flash-lite` is retired for new users (404).
- **Judge change:** the judge is now `gemini-3.1-lite`, a different family from the drafters. Scores before and after this change are not directly comparable.
- **Flaky test noticed:** `test_parallel_load_respects_provider_limits_and_totals_are_exact` failed once and passed on the next five runs. Not yet explained; to investigate before submission.

## I-012 (2026-12-13, Phase 4): the strongest Gemini model has a 20-requests-per-DAY free cap; first clean baseline
- **Symptom:** baseline on `gemini-3.5-flash` for every step finished only 3 of 17 scenarios; the rest failed `rate_limited`.
- **Cause:** the 429 text names the metric `generate_content_free_tier_requests` with `limit: 20` and no per-minute qualifier: a daily cap, used up by probing plus this run. One answer needs 4 calls, so the model can serve about 5 answers a day. It cannot be a baseline or part of an optimizer search on the free tier.
- **Decision:** the baseline is the strongest model that can actually run the evaluation. `gemini-3.5-flash` stays configured (it is valid for serving a few requests, and a real deployment would have paid limits) but is excluded from evaluation and optimization by its `requests_per_day` cap.
- **First clean result** (dev, 17 scenarios, `gemini-3.5-lite` on all steps, strict, judge `gemini-3.1-lite`): 17/17 completed, 0 fallbacks, about 5 minutes. Accuracy 0.48, hallucination 0.0% final (2.1% before verify dropped claims), quality 0.48, citation recall 0.60, cost $0.0008 per answer, open-question flagging 100%, currency 0.8.
- **Observation:** the cheaper lite model scores about the same as `gpt-oss-120b` (0.51 on the old prompts, contaminated by fallbacks) at under half the cost. If that holds on the test split, that is evidence the optimizer has something to find.
- **Still far from the 0.8 target:** the remaining misses are in select and draft (I-007); not retrieval alone.

## I-013 (2026-12-13, Phase 4): second round of prompt/retrieval tuning gave a gain within noise
- **Diagnosis of 26 missed key points on the clean baseline:** 8 cited the gold page but the judge said the point was not stated; 7 the judge accepted but cited a page outside gold (2 were my gold being too narrow: 11 p47 fee sharing, 12 p2 static IP, added; 5 real wrong citations, e.g. 16 p8 for an API question); 7 retrieved but not selected; 3 selected but unused; 1 not retrieved.
- **Change:** the draft step now receives the analyze step's sub-questions and must answer each; select snippets 200 -> 320 characters and up to 10 chosen chunks.
- **Result (dev, `gemini-3.5-lite` on all steps, strict):** accuracy 0.48 -> 0.51, quality 0.48 -> 0.51, hallucination 0.0% -> 1.7%, cost $0.00082 -> $0.00093. The number of covered key points was unchanged (23 of 49); the gain comes from 3 key points whose gold I widened, so **this is not evidence the prompts improved anything**. With 17 scenarios, a +/-0.05 change is within run-to-run noise.
- **Conclusion:** prompt tweaks on a lite model have stalled near 0.5. Per-category: not-allowed 0.70, open-question 0.50, amended 0.44, plain plans 0.39. Next lever is model choice per step (the optimizer) and a stronger model on the draft step, not more prompt edits.

## I-014 (2026-12-13, Phase 4): the select step was discarding correct evidence; fixing it moved the bottleneck, not the score
- **Judge change first:** judge switched from `gemini-3.1-lite` to `gpt-oss-120b` (the lite judge was the same tier as the drafter). Preview change in the same run: select now sees the clauses of each chunk that best match the question (`best_snippet`) instead of its first 320 characters. Result `tuned3`: accuracy 0.54, quality 0.53 (one scenario first failed on a transient Gemini connection error and was re-run from cache). Two changes at once, so no attribution.
- **Measurement (47 key points that have gold pages):** gold page present anywhere in the 24 candidates 45; in the top 10 by plain search rank **42**; in what the select model actually chose **28**. A lite model in select was throwing away evidence that search had already found: the largest single loss in the pipeline.
- **Fix:** `always_top: 6`. The six best search results always reach the draft step; select can only add to them (up to `max_selected: 12`). Unit test: a select that picks only the last candidate still leaves the top 6 in the evidence.
- **Result `tuned4`:** "found but not selected" misses fell 12 -> 3, as intended, **but accuracy did not rise: 0.54 -> 0.51** (quality 0.51, hallucination 0%, cost $0.00104). Covered key points stayed at 23 of 49. Open-question flagging fell from 100% to 67%: with more evidence in front of it the draft model flags fewer unknowns.
- **Where the points are lost now:** 9 judge-accepted answers cite a page outside the gold; 9 cite a gold page but do not state the point; 4 selected but unused. The evidence now reaches the draft step, so the bottleneck is the **draft model** (lite tier) writing and citing the answer.
- **Caveat:** 17 scenarios; differences of +/-0.05 between runs are within noise. Next step is model choice per step (Phase 5), starting with a stronger draft model.

## I-015 (2026-12-13, Phase 4): a local reranker was the first change that clearly moved the score (0.51 -> 0.63)
- **Idea (from the user's question "can we simply use a reranker?"):** the select model sees only a preview of each candidate; a cross-encoder reads the question and the whole passage together, runs locally, and costs no tokens.
- **Offline test before wiring it in** (47 key points with gold pages, 24 stored candidates per scenario, no model calls): gold page in the top 4 / 6 / 8 / 10 / 12 passages: current search order 30 / 35 / 40 / 44 / 44; MiniLM-L6 38 / 40 / 41 / 43 / 44; **jina-reranker-v1-turbo-en 41 / 41 / 42 / 44 / 44**; bge-reranker-v2-m3-int8 39 / 41 / 43 / 43 / 44. The reranker does not find pages search missed (top 10-12 equal); it puts the right ones first. Query = scenario plus the analyze step's sub-questions, clearly better than the scenario alone (jina top 4: 35 vs 41).
- **Built:** `src/planner/rerank.py` (local, thread-safe, fastembed). Its order is fused with the search order by reciprocal rank and chunks of superseded documents keep their x0.5 demotion, because a cross-encoder does not know which document is current. `rerank: true` in `config/app.yaml`; unit tests disable it so they need no model download, plus a test of the fusion and the demotion.
- **Result `tuned5` (dev, `gemini-3.5-lite` on all steps, strict, judge `gpt-oss-120b`):** accuracy **0.63** (was 0.51), quality **0.63**, hallucination 0%, citation recall 0.77 (was 0.65), currency 100% (was 80%), open-question flagging 100% (was 67%), cost $0.0010 per answer. Covered key points 23 -> 28 of 49. Not-allowed 0.83, amended 0.61, open-question 0.67, plain plans 0.45.
- **Why it worked when prompt edits did not:** the draft model now receives the most relevant passages first instead of a noisy set (I-014), and the currency rule is intact because the demotion survives fusion.
- **Caveats:** one dev run on 17 scenarios (noise about +/-0.05); the reranker was chosen on the same dev scenarios it is scored on, so the test split is the honest check. The first request downloads the reranker (150 MB) unless it is cached.

## I-016 (2026-12-13, Phase 4): one of my gold labels was wrong, and the measuring has four other weaknesses
- **Found while hand-classifying the 15 judge-related misses of `tuned5`** (full analysis: `docs/improvement-plan.md`).
- **Wrong label (s15, test split):** claimed the documents state no minimum net worth for an algo provider. Doc 11 p64 clause 15.1.1.4 says "Minimum Networth requirement is Rs. 1 Crore". I had searched "net worth" (two words) and never searched doc 11. The system's answer was right. Not yet corrected in `eval/scenarios.jsonl`; correction is step 1a of the plan.
- **Audit of the other absence claims** (s02, s13, s14, s16) with spelling variants: they hold.
- **Other weaknesses:** gold lists miss equivalent pages in docs 11/16 (4 cases); 5 key points bundle two facts so a half-right answer scores zero; citation credit is given for any gold page cited anywhere, even by an unrelated step; run-to-run noise never measured.
- **Effect on reported numbers:** about 9 of the 21 missed dev key points are measurement problems, so the true quality of the system is probably higher than 0.63; and the test split contains at least one wrong label. Fixes must be recorded as measurement changes, not as progress.

## I-017 (2026-12-13, Phase 4): the noise measurement failed on quota; daily caps limit how many full evaluations we can run
- **Symptom:** two fresh dev runs with no system change (to measure run-to-run noise) failed: run A finished 10 of 17 scenarios, run B finished 0 (judge `gpt-oss-120b` 429s, then Gemini 429s). The harness printed an accuracy of 0.39 and 0.0 that looked like results.
- **Cause:** free-tier **daily** caps. A probe afterwards showed `gemini-3.5-flash-lite` at its limit of **500 requests per day** (metric `generate_content_free_tier_requests`, limit 500); `gemini-3.1-flash-lite` still answered. One full dev run is about 70 answer calls plus retries and judging, and the day already held several runs, two of them with the cache off. Groq's request counter was fine (948 of 1,000) so its judge failures were the per-minute token limit under 4-way concurrency, possibly a daily token cap.
- **Fix to the harness:** a run with any failed scenario now prints `INVALID RUN` and is labelled invalid in `reports/eval_runs.csv`; failed scenarios were already counted as zero, which made a quota failure look like bad quality.
- **Planning consequence:** at most about six full dev runs per Gemini model per day; spend them deliberately, use the cache for rescoring, test retrieval changes offline (no model calls) first, and keep the final test-split run in reserve.
- **Partial evidence about noise (indicative only):** run A's 10 finished scenarios against the rescored `tuned5` answers: per-scenario coverage differed in 5 of 10 scenarios, by up to 0.57 (s01 0.71 vs 0.14, s13 0.0 vs 0.5, s07 0.25 vs 0.5), while the means over those 10 were 0.67 and 0.60. One pair of runs on 10 scenarios is not a noise estimate, but it says per-scenario results are very noisy and small differences between runs mean nothing.

## I-018 (2026-12-13, Phase 4, improvement step 2): per-sub-question evidence gave no gain, so it was not built
- **Idea:** the draft step may miss facts because the top 6 passages are chosen for the whole scenario, not for each sub-question. Reserve slots for the best passage of each sub-question.
- **Offline test** (no model calls; 17 dev scenarios, 57 key points that have gold pages; candidates rebuilt from the stored analyze output of `tuned5`). Gold page in the top 4 / 6 / 8 / 10 of the ranking:

| Variant | top 4 | top 6 | top 8 | top 10 |
|---|---|---|---|---|
| search order only | 33 | 43 | 47 | 49 |
| A: current global rerank | 47 | 49 | 49 | 49 |
| B: best 1 per sub-question, then global | 46 | 49 | 49 | 49 |
| C: best 2 per sub-question, then global | 47 | 49 | 49 | 49 |
| D: 3 sub-question winners, then global | 46 | 49 | 49 | 49 |

- **Result:** no variant beats the current rerank. Retrieval is at its ceiling: 49 of 57 key points have a gold page in the top 6 and every other variant ties or loses. The remaining 8 have gold pages in the 24 candidates but ranked below 10 under every variant. The equivalent-page rule is not applied in this offline metric, so some of those 8 may already be answerable from an equivalent page.
- **Decision:** do not build step 2. The misses are in the draft step (evidence present, point not stated), so the next lever is the draft prompt (step 3).
- **Not done:** a follow-up listing of the rank of those 8 pages was stopped by the system (low memory) and was not rerun; the conclusion does not depend on it.

## I-019 (2026-12-13, Phase 4, improvement step 3): the rewritten draft prompt scored worse and was reverted
- **Change tried (one run, three edits at once):** worked example with an invented rule, "state the rule with its number or condition", quotes up to 60 words (was 40), the "cover everything / be brief" rule split in two, 12 steps allowed (was 10), draft token limit 2800 -> 3500. Full text kept in `docs/experiments/draft_prompt_step3_rejected.txt`.
- **Result (`step3_prompt`, dev, `gemini-3.5-lite`, strict):** 15 of 17 scenarios judged; s24 and s26 could not be judged because the Groq judge hit its **daily token cap (200,000 tokens per day for gpt-oss-120b; 199,4xx used)**. On the 15 judged scenarios, mean quality **0.54 versus 0.76** for the same scenarios in `measure_v2`. Worst drops: open-question scenarios s14 and s16 (1.0 -> 0.33) and s06 (1.0 -> 0.33). Hallucination rose from 0 to 0.33 and 0.20 in two plan scenarios (s18, s21).
- **Hypothesis that failed:** longer quotes being dropped by the verbatim check. Dropped claims (2 -> 1) and repairs (1 -> 0) did not rise, and plan steps were about equal (31 -> 34). What changed is which things the model chose to say: more `open_questions`, fewer concrete facts in s14 and s16.
- **Decision:** reverted prompt and token limit (the old prompt stays). The cause is not isolated because three edits went in together (my mistake #3 again), and the daily judge cap blocks further runs today. Per-scenario noise is large (I-017), but a 0.22 drop in the mean is more than the 0.07 gap seen there.
- **Lesson:** a worked example plus "answer every question explicitly" seems to push a lite model toward flagging open questions instead of stating facts. If step 3 is retried, change one thing at a time (quote length alone first), and budget the Groq judge: one full judging pass costs roughly 100,000+ tokens of a 200,000 per day cap, so about one to two full dev runs per day.

## I-020 (2026-12-13, Phase 4, improvement step 5): a second "complete" pass added items but no measurable score, so it is switched off
- **Built:** a new `complete` step after draft. It sees the scenario, the questions, the evidence and the first draft, and adds only what was left out (unanswered questions, missing dates/milestones/thresholds, what an amendment changed). Additive only, merged items go through the same verbatim-quote and entailment checks, a failed pass keeps the first draft, duplicates are ignored. Its prompt forbids turning gaps into open questions when a chunk addresses them (lesson of I-019). 5 unit tests; 92 tests pass. Code stays in the repository, off by default (`steps` in `config/app.yaml`).
- **Result (`step5_complete`, dev, `gemini-3.5-lite` on all steps, strict, judge `gpt-oss-120b`, valid run 17/17):** quality **0.689** against 0.712 for the same system without the pass (`measure_v2`); hallucination 0%; citation recall 0.88 (0.90); currency and open-flag 100%. Cost per answer **$0.00147** against $0.00101 (+45%). The pass added 13 items across 17 scenarios.
- **By category:** plain plans 0.56 (0.53), not-allowed 0.87 (0.90), amended 0.62 (0.63), open-question 0.72 (0.83). Nothing moved beyond noise.
- **Why per-scenario numbers moved even where nothing was added:** the first draft is a fresh sample each run (`s18` plan steps 1 -> 2 with 0 items added; scores 0.5 -> 1.0; `s14` 1.0 -> 0.67; `s24` plan 4 -> 1). So this pair of runs is also a **noise sample**: two runs of effectively the same drafting step differ per scenario by up to 0.5 while the means differ by 0.02. Single-scenario results mean little; differences under about 0.05 in the mean mean nothing.
- **Reading:** the added items are mostly extra plan steps the judge did not need. The missed key points are not lost because the draft was too short; the model that wrote them does not state them in the way the judge looks for, or the evidence shown does not contain them.
- **Decision:** off by default. The next lever is model capability (step 4: a stronger draft model chosen by the optimizer), which is also what the assignment's `optimize` command is for.
- **Groq note:** the judge ran out of its 200,000 tokens per day cap three times today; the cap is per organization, so a new key from the same account did not help and one from another account did. The judge's budget per full dev run is about half of one day's cap.

## I-021 (2026-12-13, Phase 4): the "gold page present" metric hid chunk-level retrieval misses; retrieval is NOT at its ceiling (corrects I-018 and the funnel table)
- **Question asked:** of the 22 key points still lost in the 71% run (`measure_v2`; 57 key points with gold pages, 35 covered), was the sentence that states the fact actually in front of the draft model?
- **Method (offline, no quota):** for each lost key point, find the chunk on the gold page(s) whose sentences best match the key point's words, and check where that chunk ranked among the 24 candidates and whether it was selected. Script: kept in the scratchpad; heuristic = share of the key point's content words found in the best sentence.
- **Finding:** earlier I counted success when *any chunk of the gold page* was shown (55 of 57). A page holds several chunks and the shown one is often not the one with the fact.

| What happened to the chunk holding the fact | Lost key points |
|---|---|
| Not among the 24 candidates at all | 8 |
| Candidate at rank 12-22, not selected | 5 |
| **Never reached the draft model** | **13 of 22** |
| Shown to the draft model, not stated | 8 (+1 stated but citation not accepted) |

  10 of the 13 are strong matches (best-sentence overlap 0.7-1.0, e.g. s01 "API key tied to a static IP", s03 "algo providers are not regulated by SEBI"); 3 are weak matches.
- **What this corrects:** I told the user retrieval was at its ceiling (I-018, step 2 test) and that points were lost in the draft step. Both claims were based on a page-level measure. At chunk level about 60% of the remaining losses are retrieval/selection and about 40% are the draft step. The failed fixes (prompt rewrite, second pass) therefore could not have worked on most of what was missing.
- **Why the reranker still helped:** it put right chunks first; but it only orders what search found, and search missed 8 fact-bearing chunks entirely (only 24 candidates).
- **Next experiment (offline first):** for the 22 lost points, test where the fact-bearing chunk lands with 40 and 60 candidates and a rerank over all of them; then raise `always_top` / `max_selected`. Chunk-level recall becomes the retrieval metric.
- **Limits:** keyword-overlap heuristic, one run, dev only; treat 13/22 as approximate (10 strong).

## I-022 (2026-12-13, Phase 4): more candidates (40, 60) barely help; the reranker does not lift the missing chunks
- **Test (offline, no quota):** for the 22 key points still lost in the 71% run, find the chunk(s) on the gold page that best match the key point (a tie counts as found if any tied chunk is found; keyword-overlap heuristic, so approximate), then see where it lands with 24, 40 and 60 search candidates, with the pipeline's fusion (search order + reranker) and with pure reranker order. Scripts in the scratchpad; raw rows in `reports/cand_test_ties.json`.
- **Result (number of the 22 whose fact chunk is ...):**

| Setting | in the pool | top 6 | top 8 | top 10 | top 12 |
|---|---|---|---|---|---|
| search order, 24 candidates | 15 | 5 | 6 | 8 | 9 |
| **current: fused, 24** | 15 | 7 | 9 | 9 | 10 |
| fused, 40 | 20 | 8 | 9 | 10 | 10 |
| fused, 60 | 21 | 8 | 9 | 10 | 10 |
| pure reranker, 24 | 15 | 7 | 8 | 13 | 13 |
| pure reranker, 40 / 60 | 20 / 21 | 6-7 | 7 | 9 | 13 |

- **Reading:** a bigger pool finds 5-6 more of the missing chunks, but they land at ranks 14-30, so the draft step never sees them. Expected, as the reranker uses the same query words as the search. 1 of the 22 (s20 k3a) is not found even with 60 candidates.
- **One signal worth testing:** with 24 candidates the pure reranker order puts 13 of the 22 in the top 10 against 9 for the fused order. But these 22 are exactly the points the fused order lost, so this is selection-biased; pure order must be compared on all 57 key points before anything changes (fusion exists so superseded documents keep their demotion; pure order would need that demotion kept).
- **Also:** raising `always_top` from 6 to 10-12 would add up to 3 of the 22.
- **Not done yet:** the 57-key-point comparison of fused vs pure rerank at chunk level; no config change made.

## I-023 (2026-12-13, Phase 4): neighbour expansion would recover 8 of the 13 key points whose fact chunk never reached the draft model
- **Idea:** the fact chunk often sits next to a chunk that was already chosen (same document, adjacent chunk). Give the draft model the neighbours of the selected chunks as well.
- **Offline test** (no quota; the 22 lost key points of the 71% run, `measure_v2`; fact chunk found by keyword overlap, ties count as found, so approximate). 9 of the 22 were already shown to the draft model (draft misses); 13 were not. Of those 13:

| Variant | Newly recovered (of 13) | Strong matches recovered (of 10) | Extra text per scenario |
|---|---|---|---|
| neighbours +-1 of the top 6 | 5 | 4 | ~2,400 tokens |
| **neighbours +-1 of all selected** | **8** | **7** | **~2,900 tokens (max ~4,500)** |
| neighbours +-2 of the top 6 | 8 | 6 | ~4,600 tokens |
| neighbours +-2 of all selected | 10 | 8 | ~5,500 tokens (max ~8,100) |

- **Reading:** unlike more candidates or reranker changes (I-022), this reaches the missing chunks because they are physically next to chunks we already trust. The draft step today states about 65% of the points it is shown (36 of 55), so a realistic gain is about 5 more key points of 60 (pooled 0.63 -> about 0.72), not 8; the real number needs a run.
- **Cost:** about +2,900 input tokens per answer on top of about 5,000 now. Fine for Gemini; with Groq's 8,000 tokens per minute limit a cap on total chunks is needed.
- **Plan:** implement as a config switch (`retrieval.expand_neighbours: 1`, total-chunk cap), unit tests, one dev run, keep only if the mean moves by more than the noise (about 0.05).

## I-024 (2026-12-13, Phase 4): neighbour expansion put the missing evidence in front of the model, but the mean did not move; switched off
- **Built (I-023):** `retrieval.expand_neighbours` (chunk before and after each selected chunk, same document) with a total cap of 30 chunks; unit tests; 95 tests pass.
- **Result (`expand1`, dev, `gemini-3.5-lite` on all steps, strict, judge `gpt-oss-120b`, valid run 17/17):** quality **0.675** against 0.712 (`measure_v2`) and 0.689 (`step5_complete`); citation recall **0.94** (0.90); hallucination 0%; currency and open-flag 100%; cost $0.0015 per answer (+48%); about 12 neighbour chunks added per answer. By category: plain plans 0.62 (0.53), not-allowed 0.93 (0.90), amended 0.52 (0.63), open-question 0.50 (0.83).
- **Key-point churn against the 71% run (60 key points):** covered 38 -> 37. **Gained 6**: s01 k2a, k2b, k3 (the very ones the offline check predicted), s03 k4b, s04 k2b, s18 k2. **Lost 7**: s01 k5a, s04 k3, s06 k2, s14 k1, s14 k2b, s16 k2b, s20 k3b.
- **Noise yardstick:** between the 71% run and `step5_complete` (two runs of nearly the same system) 2 key points were gained and 5 lost, so churn of about 7 is normal. Here the gains (6) exceed that noise level, the losses (7) do not.
- **Reading:** the retrieval fix does what it was built for (the facts reached the draft model and were stated), which also shows in citation recall. But the lite draft model is not reliable enough to keep what it had while reading roughly twice as many chunks; two open-question scenarios (s14, s16) got worse (they flag fewer gaps when given more text, as in I-019). One run cannot separate that from noise.
- **Decision:** the stop rule was "keep only if the mean moves by more than 0.05". It did not, so `expand_neighbours` is **0** in `config/app.yaml`. Code and tests stay. It is a good knob for the optimizer: with a stronger draft model the extra evidence may pay off, so the optimizer's search will include it.
- **Where this leaves the draft step:** four attempts to help a lite draft model (prompt rewrite, second pass, more evidence, even right evidence) did not move the mean. Model capability is the lever the assignment itself asks the optimizer to search.

## I-026 (2026-12-13, Phase 5): the optimizer works end to end on real models, does not reach 0.8, and cannot separate combinations that differ by less than the noise
- **Built (`src/planner/optimize.py`, 21 tests):** preflight, anchor with fallback, step cache (replays cached steps' cost), screening on 6 stratified scenarios, coordinate descent costliest-step-first, two-ledger budget guard, borderline re-run, `config/selected.yaml`, `reports/optimize.csv`.
- **Two bugs found only by running real models:** (1) the preflight ping allowed 16 output tokens; the `gpt-oss` models spend them thinking and returned an empty reply, so both were wrongly excluded (now 300); (2) the search below the bar never tried equal-priced models, and the two Gemini lite models cost the same. The fake-provider tests could not show either. A third design change came from first principles: the judge model is never a candidate, because it shares its Groq daily quota with the judge and would grade itself.
- **Run 1 (`--models gemini-3.1-lite,gemini-3.5-lite,gpt-oss-20b --skip-test`, dev 17 scenarios, 1302 s):** 11 evaluations of a grid of 81 (13.6%), real spend **$0.1006 of $5.00**. Anchor (all `gemini-3.5-lite`) quality 0.623, $0.00116 per answer. Best: draft on `gemini-3.1-lite`, the other steps on `gemini-3.5-lite`: quality 0.629, $0.00105 per answer (-9%). Flagged `below_bar`. Files: `reports/optimize_run1.csv` (the paid run) and, after a cached replay to add fallbacks, `reports/optimize.csv` and `config/selected.yaml`.
- **`gpt-oss-20b` as draft:** invalid, 3 of 6 screening scenarios failed (draft prompt of about 5,000 tokens against Groq's 8,000 tokens per minute; waits exceeded the limit). The optimizer recorded it as invalid and moved on without a wrong score. `qwen-27b` was left out by hand: its price is a placeholder, and a Groq anchor could not finish a full evaluation.
- **What the numbers mean:** the same anchor system scored 0.69-0.71 in earlier runs and 0.623 here, so a single run on 17 scenarios has noise of several hundredths. The 0.006 difference between the anchor and the winner is noise; the winner was kept because it is 9% cheaper at equal quality, which is the right tie-break but not a quality finding. `select -> gemini-3.1-lite` (0.570) is the only candidate clearly worse.
- **Not done:** validation on the test split (kept untouched; one run at the end). No assignment reached the 0.8 bar; the best honest dev quality across all runs is 0.63-0.71. The write-up must say so, with I-018 to I-025 as the evidence of what was tried.
- **Quota lessons for running it:** a real run needs Gemini calls (about 70 per full evaluation, 500 per day per lite model) and judge tokens (about 24,000 per evaluation by the ledger, 200,000 per day per Groq organization), so a search of 10 evaluations fits in a day; a second search on fresh prompts does not leave room for a test-split run.

## I-027 (2026-12-13, Phase 6): Docker builds and runs; the HTTP load test balances, and its first chaos check was wrong, not the gateway
- **Docker:** `docker compose build` succeeded and `up` reached a healthy `/healthz` with the local `data/index` mounted; one real `POST /v1/plan` returned a valid answer (it abstained to open questions on an out-of-scope question, which is right) and an empty scenario returned `{"error":{"type":"invalid_request",...}}`. **Fresh-clone check (done):** cloned the GitHub repo into an empty folder, `cp .env.example .env`, `docker compose up --build`: the index built inside the container (parse, BM25, embeddings, model download) and `/healthz` returned 200 with 1,203 chunks after about 13 minutes. The README and compose said 4 minutes, which was my guess from a faster run; the healthcheck grace period (600 s) expired first and Docker showed the container as unhealthy until the next check. Fixed: README states about 13 minutes, `start_period` is 1800 s. The 16 documents are in the repo, so no extra download step is needed.
- **HTTP load test (`tools/loadtest.py`, writes `reports/http_load.md`):** the real service (real retrieval and reranker) in a subprocess, the fake provider (scripted replies, its own rpm/tpm limits) in-process, 30 parallel requests per case, 25 in flight at the provider at peak.
  - **normal:** 30 of 30 succeeded. Sum of per-response cost, the server's `/v1/usage`, and the tokens the provider served agree exactly (cost $0.024302; 170,528 input and 18,000 output tokens). Zero provider limit violations.
  - **chaos** (the primary model returns 500, 429, hangs and bad JSON): 28-29 of 30 succeeded through the fallback model; the rest failed cleanly as `rate_limited` in the documented error shape, because the single fallback model's own 90 requests/minute limit could not absorb 120+ calls fast enough. Zero provider limit violations.
  - **budget** (total budget $0.004): 2 succeeded, 28 returned `budget_exceeded`; spend $0.003483 stayed under the ceiling, nothing left reserved.
- **My first chaos check was wrong:** it required response tokens = server tokens = provider tokens, and failed because the server counted about 20,000 more input tokens than the provider served. That is deliberate gateway behaviour (`gateway.py`, timeout branch): a call that was sent and timed out is billed for its estimated input, since the provider may have read the prompt; output tokens matched exactly. The check now asserts output equal, input never under-counted, and nothing reserved. Worth saying in the write-up: under timeouts the cost totals are a conservative upper bound, exact otherwise.
- **Tooling bug:** the second case failed to bind the fake provider's port because the first server's port stayed in use; each case now uses its own ports.

## I-028 (2026-12-13, Phase 7): the single test-split run: quality 0.567, hallucination 0%, below the 0.8 bar and below dev
- **Run:** `python tools/run_eval.py --label final_test --split test`, the 11 scenarios never used for any decision, models from `config/selected.yaml` (draft `gemini-3.1-lite`, other steps `gemini-3.5-lite`), judge `gpt-oss-120b`. No scenario failed, no fallback was used. Run once; not repeated. Files: `reports/eval_final_test_test.json`, `.log`, a row in `reports/eval_runs.csv`.
- **Numbers (11 scenarios):** quality **0.567**, hallucination rate **0.000** (raw unsupported claims before verification 2.9%), citation recall 0.764, currency correct 0.80, open-question flagging 1.00, cost **$0.00101** per answer (p95 $0.00128), latency p50 10.0 s, p95 52.1 s. By category: plan 0.42, not-allowed 0.58, amended 0.65, open-question 0.50.
- **Reading:** dev said about 0.65 (0.62-0.71 across runs); the unbiased figure is lower, 0.57. That is the gap the notes expected from tuning on dev, plus noise on only 11 scenarios (single scenarios swing by 0.5, so the true value is roughly 0.5-0.65). The assignment's bar of 0.8 is not met on either split. What does hold on both: no hallucinated citations, every unanswerable point flagged as an open question, about $0.001 per answer.
- **New finding:** currency 0.80 (dev was 1.00): in one of the five amended-document scenarios the answer did not rely on the rule currently in force. Not investigated; listed as a known limit.
- **For the write-up:** report 0.57 on test next to about 0.65 on dev, say plainly that the bar was not reached, and point to I-018 to I-026 for what was tried.

## I-029 (2026-12-13, after the test run): pushing toward 0.8: read every candidate (extract mode), then a stronger draft model
- **Goal set by the user:** the test score of 0.567 is too low; get to 0.8. Everything tried is recorded here.
- **Caveat stated up front:** the loss analysis below looked at the test split's answers, so the test split is no longer untouched. A later test number is a second look and must be reported as such (I-028's 0.567 stays the clean figure).
- **Where the 18 lost test key points went (page level, then chunk level):** 2 facts never retrieved, 1 retrieved but not selected at page level; at chunk level several "shown" pages were shown only through a neighbouring chunk (s08: the penalty sentence is in chunk 12-p2-02 at candidate rank 19, never selected; s17, s15, s28 facts not among the 24 candidates). About 7 were really shown to the draft model and left out; twice the draft turned a fact it had into an open question (s19 corrigendum, s08 penalties).
- **Change 1, extract mode (`steps: [analyze, extract, draft, verify]`):** the select step (which saw 320-character snippets and chose up to 12 chunks) is replaced by `extract`: the 32 reranked candidates are read in full, 8 per call, in parallel, and every relevant rule is returned as a fact with a verbatim quote. Each quote is checked against its page immediately, so the draft only sees citable facts; the draft cites fact ids, and the system attaches the verified quote. Code: `Pipeline._extract`, `_facts_prompt`, `_facts_to_evidence`; prompts `EXTRACT_SYSTEM`, `DRAFT_FACTS_SYSTEM`; 3 new tests (119 pass). Select mode is still there (change `steps`).
- **Smoke test (3 dev scenarios):** with the old draft model (`gemini-3.1-lite`) 0.37; extraction was right (s04: all milestones, the April 1, 2026 date and the onboarding bar were extracted as F1-F8) but the draft model ignored them and asked about the milestones as an open question. With `gemini-3.5-lite` as draft: 0.66 on the same 3 (old system 0.35).
- **Dev run `extract_d35` (draft `gemini-3.5-lite`):** 16 of 17 scored; s26 failed because the Groq judge's daily token cap was reached (198,328 of 200,000), so the run is INVALID. On the 16: 0.678 vs 0.715 for the 71% run on the same 16. Plan scenarios gained a lot (s01 0.14->0.71, s18 0.5->1.0, s04 0.4->0.6, s21 0.4->0.6), open-question and two not-allowed/plan scenarios lost (s13, s16, s24, s07, s20). Reading the answers: the lite draft writes the not-allowed item and skips the alternative's plan steps (s24, s16), and in s20 it picked one of two conflicting facts. So extraction fixed the evidence problem; the draft model is now the limit.
- **Change 2, stronger draft model:** listing the Gemini API's models showed several not in the registry. Pinged each: `gemini-3-flash-preview` and `gemini-2.5-flash` work on the free tier; `gemini-2.5-pro` is closed to new users; `gemini-3.1-pro-preview` and `gemini-pro-latest` return 429 (no free quota); `gemini-3.6-flash` and `gemma-4-26b` returned 503 (busy); `gemini-3.7-flash` and `gemini-flash-latest` timed out. Added `gemini-3-flash` and `gemini-2.5-flash` to `config/models.yaml` (prices are placeholders). Generated all 17 dev answers with draft `gemini-3-flash` (`run_eval.py --answers-only`, new flag: answers cached, judged later); cost about $0.006 per answer at placeholder prices. Waiting for judge quota to score them.

- **Dev run `extract_d3flash` (draft `gemini-3-flash`, valid, 17/17, new Groq key from a different organization for the judge):** quality **0.724**, hallucination 0, currency 1.00, open-flag 1.00, cost about $0.0058 per answer at placeholder prices. By category: plan 0.55, not-allowed 0.87, amended 0.67, open-question 0.89. Of 22 lost key points, 18 were "not stated" and 4 "stated, but the citation is not on a gold page".
- **Remaining "not stated" losses are draft omissions of facts that were extracted:** s21 (the T+30 empanelment time was fact F12, but the question "how long does it take" went unanswered), s04 (October 1 go-live and the overtaken August 1 date were extracted, not used), s20 (documents say a client under 10 OPS "will not be required to register" and, in the next point, that such orders need a generic exchange registration; the draft stated only the second).
- **Gold-citation audit (a yardstick change, recorded in `docs/gold_changes.md`):** 12 key points were judged stated but cited outside the gold pages in some run. I read every cited quote. Rule: add a page only if the quote, from an in-force document, itself states the key point. 6 additions (s01 k1 +11 p43, s01 k4 +16 p103, s03 k4b +11 p64, s21 k1/k2/k3a +11 p64): the April 2026 consolidated circular (doc 11) and the 2026 master circular (doc 16) restate rules my gold lists only located in the older documents. 6 rejected (the quote did not state the whole point). New `tools/rescore.py` replays cached judge outputs to re-score every saved run on the new gold with no model calls: old system 0.712 -> 0.724 (`measure_v2`), 0.689 -> 0.731 (`step5_complete`); extract + `gemini-3-flash` 0.724 -> **0.751**; test 0.567 unchanged (no test key point changed). **On the same yardstick the new design is +0.02 to +0.03, inside the noise band.** The large per-scenario gains of the plan scenarios are partly offset elsewhere.
- **Draft variant B (built, not measured):** the draft first writes a direct answer to every listed question (with numbers, dates, durations), then must carry each answer into the plan; plus a rule to state both a general rule and its qualification. Saved in `docs/experiments/draft_facts_prompt_B_untested.txt`; the code keeps the measured prompt.
- **Free-tier wall:** every stronger Gemini model is capped at **20 requests per day per project** (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, value 20, read from the 429 bodies of `gemini-3-flash-preview` and `gemini-3.8-flash`); the lite models and `gemini-2.5-flash` at 500, which today's runs used up. One dev run needs 17 draft calls plus repairs, so a strong draft model allows at most one measurement per day and cannot serve the test split on the same day. A noise sample of the `gemini-3-flash` system (`extract_d3flash_b`) and a `gemini-3.8-flash` run were cut short by these caps (12 of 17 failed; 7 of 15 answers fell back to the lite model) and are not counted.
- **Tooling added:** `run_eval.py --answers-only` (generate and cache answers, judge later), `--fresh-answers` (new sample, judge cache kept), `--step-cache` (replay analyze/extract when only the draft changes, so draft variants are compared on identical evidence); judge-safe parallel step costs in `Pipeline._llm_json`.
- **Status:** best dev quality on the corrected gold is 0.751 (single run), not yet 0.8. The next experiments need strong-model quota: variant B, a second sample for noise, then one test run.

## I-030 (2026-12-13): measuring extraction on its own; the remaining misses are retrieval, and neighbour expansion fixes part of it
- **Draft variant B measured** (new Gemini key; analyze/extract replayed from the step cache, so only the draft differed): dev **0.713** vs 0.751 for the kept prompt. Not adopted (`docs/experiments/draft_facts_prompt_B_untested.txt`, header updated). Between these two runs on identical evidence, 13 of 60 key points flipped: one run cannot resolve differences below about 0.05.
- **New tool `tools/fact_recall.py`:** runs analyze -> retrieve -> extract only, then asks the judge which (non-open-question) key points the extracted facts state. This is the ceiling the draft can reach, measured without spending strong-model calls. `Pipeline.facts_only()` added; `run()` now shares `_analyze_and_retrieve()` with it.
- **Extraction settings (dev, 57 key points):** batch 8 / `gemini-3.1-lite` 0.789; batch 4 / 3.1-lite 0.754; batch 8 / `gemini-3.5-lite` 0.772; batch 4 / 3.5-lite 0.789. No setting helps: all within noise.
- **Why:** the key points missed in all four settings (s03 due diligence, s20 "99999" tag, s21 T+30 and T+10) are in chunks that were **not among the 32 candidates**. For s21 the T+30 chunks were candidates in an earlier run but not in this one: the analyze step's search queries differ from run to run, so retrieval varies. Their neighbouring chunks (11-p64-01/02, 05-p4-01, 11-p45-02) usually are candidates.
- **Neighbour expansion before extraction (`_extract_inputs`, `expand_neighbours: 1`, cap 64 chunks):** fact recall **0.842** (48/57) vs 0.754-0.789. Unlike I-024 (where neighbours overloaded the lite draft model), each extract call still reads only 8 chunks, so more chunks cost calls, not attention. Raising the 40-fact cap to 70 changed nothing (48/57). Kept on in `config/app.yaml`. End-to-end effect not yet measured; ±2 neighbours could not be judged.
- **Quota again:** the new Groq organization's judge cap (200,000 tokens/day) was used up by two full dev evaluations and five fact-recall runs.

## Open quality observations
- Scenario 1 cites the FAQ (09) for rules that the circulars state; FAQ is non-binding. Candidate fix: stricter `select` rule or a retrieval penalty for FAQ chunks.
- Scenario 2 cites doc 09 for the black-box/research-analyst rule that doc 01 page 5 states.
- Scenario 3 produced no `not_allowed` item for the shared API key although the rules forbid open APIs.
- The `verify` step is lenient: it accepted a plan step whose quote only loosely supports it. Phase 4 measures this against hand-checked samples.

## I-031: end-to-end dev run with neighbour expansion before extraction (14 Dec 2026)

Run `extract_nb1_d3flash`: 17 dev scenarios, 0 failed, **quality 0.754**, hallucination 0, citation recall 0.90, currency 1.0, open-flag 1.0, $0.0016 per answer, p50 7.4 s / p95 69 s. By category: plan 0.72, not_allowed 0.87, amended 0.78, open 0.61.

**Caveat found in the report:** the draft step ran on `gemini-3-flash` for only 3 of 17 answers. The other 14 fell back to `gemini-3.5-lite` (the strong model's free-tier daily cap of 20 requests). So this number is mostly "lite draft + new extraction with neighbours". Compare 0.37-0.66 for the lite draft before neighbours and 0.751 for the earlier flash-draft run: the better evidence now lets even the lite draft reach the same level. Still one run (about +/-0.05 noise) and still below 0.80.

## I-032: "an open question never replaces the plan" rule and empty-plan retry (14 Dec 2026)

**Why:** in I-031 two open-question scenarios (s13, s16) had the needed fact in the extracted fact list, but the draft turned the answer into open questions only. Change: a new draft rule 5b (state what the facts do say before listing what is missing) and a one-time retry when the draft returns no plan and no not_allowed although facts exist (`Trace.empty_plan_retries`). 121 tests pass.

**Run `extract_nb1_plan_rule` (marked INVALID by the harness):** s13 failed because the lite draft returned invalid JSON twice, and the strong draft model had no quota left, so all 17 drafts ran on `gemini-3.5-lite`. On the 16 scenarios that completed the mean quality is **0.770 for both this run and I-031** (same 16 scenarios), i.e. no net change.

| Scenario | I-031 | now | |
|---|---|---|---|
| s16 (open) | 0.33 | 0.67 | rule worked: the plan is no longer empty |
| s20, s21 (plan) | 0.25, 0.20 | 0.50, 0.60 | improved |
| s06, s07, s04 (amended) | 1.00, 0.75, 0.60 | 0.33, 0.50, 0.53 | worse |
| s13 (open) | 0.50 | failed | invalid JSON twice from the lite draft |

The retry never fired (0 of 16): the rule alone fixed s16. Gains and losses cancel inside the +/-0.05 noise band, so this is **neutral, not a proven improvement**. Kept for now because it fixed the failure it was written for, but the amended-category drops (s06) need a look before it is called good.

## I-033: the judge is noisy, and it explains the "neutral" result of I-032 (14 Dec 2026)

**What I looked at:** the 13 key points that were in the extracted fact list but not credited in the answer (I-031 diagnosis). I started with s06, where the quality fell from 1.00 to 0.33 between I-031 and I-032 although the answer text still says "preserve all required records ... for a minimum period of five years".

**Finding:** the same wording was judged *covered* by the judge in one run and *not covered* in the other. The cached judge outputs show `k1a/k1b: covered true` (I-031) vs `covered false, items []` (I-032). It is the judge, not the pipeline.

**Measurement (`tools/judge_consistency.py`):** re-asking the judge on the I-032 answers with only the key-point *order* reversed changed **3 of 58 verdicts (5%)**: s06 k1a and k1b went false -> true (so s06 is really about 1.0 again), s09 k3 went true -> false. A 5% flip rate on individual key points moves a 17-scenario mean by roughly 0.03-0.05, the same size as the effects I was trying to measure.

**Consequence:** the I-032 comparison (0.770 vs 0.770) mixes real answer changes with judge noise. The fix for the yardstick is a majority vote of three judge asks per scenario (original, reversed, rotated key-point order). `tools/rescore_vote.py` does this on saved answers without regenerating them.

**Status:** not finished. The Groq judge key hit its 200,000 tokens/day cap (199,873 used) while the vote re-score was running, so the 3-vote numbers for I-031 and I-032 are still to be measured. Nothing was changed in the pipeline or the gold labels because of this finding.

## I-034: strong draft model + draft rule, scored with the 3-vote judge (14 Dec 2026)

Run `rule_flash` (dev, 17 scenarios, all drafts on `gemini-3-flash`, 0 fallbacks, 0 failed, hallucination 0, citation recall 0.97, $0.0046 per answer, p50 11 s). Fresh answers; analyze and extract steps from the cache.

| Run | Single judge | 3-vote judge |
|---|---|---|
| I-031 `extract_nb1_d3flash` (lite draft mostly) | 0.754 | 0.754 |
| I-032 `extract_nb1_plan_rule` (1 of 17 failed, counted 0) | 0.725 | 0.745 |
| I-034 `rule_flash` (strong draft + rule) | 0.756 | **0.776** |

3-vote by category for `rule_flash`: plan 0.74, not_allowed 0.87, amended 0.87, open_question **0.61** (unchanged). The empty-plan retry fired 0 times.

**Reading:** +0.02 over I-031 on the same yardstick, inside the +/-0.05 noise band. The strong draft model costs about three times as much per answer ($0.0046 vs $0.0016) and did not move the open-question category. Best dev quality is **0.776**, not 0.80. Still one run per setting.

## I-035: final test-split run and the combined number over all 28 scenarios (14 Dec 2026)

**Question from the owner:** the assignment asks for 20+ eval scenarios, but the test run only used 10. **Answer:** the eval file has **28** scenarios (the README said 27 and "10 test"; both were wrong, it is 17 dev + 11 test). They are split so that tuning (dev) and validation (test) do not share scenarios. The optimizer and every tuning run use dev; test is the held-out check. Over all 28 the requirement of 20+ is met.

**Run `final_rule_flash` (test, 11 scenarios, final pipeline: extract + neighbours + draft rule, draft on `gemini-3-flash`):** single judge 0.706, 3-vote judge **0.691**; hallucination 0, citation recall 0.91, 0 failed, 0 fallbacks, $0.0069 per answer, p50 79 s (free-tier waits). By category: plan 0.83, not_allowed 0.83, amended 0.65, open_question 0.50.

| Split | Scenarios | Quality (3-vote) |
|---|---|---|
| dev (tuned on) | 17 | 0.776 |
| test (first clean run, old pipeline) | 11 | 0.567 |
| test (final pipeline, second look) | 11 | 0.691 |
| **all 28 combined, final pipeline** | 28 | **0.742** |

**Honesty notes:** the test answers were read after the first run, so 0.691 is a second look, not a clean held-out number (the clean one stays 0.567). The 0.80 bar is **not met**; the best honest figure is 0.74 over 28 scenarios. Remaining losses: open-question scenarios (draft leaves out a qualifying fact; extraction misses a sentence inside a long chunk) and judge noise of about +/-0.05. An "unused facts" second pass was designed but not built or measured; it is listed as future work.

## I-036: optimizer re-run with the extract step in the search (15 Dec 2026)

**Why:** `config/selected.yaml` had been hand-edited (I-029), so the checked-in optimizer evidence (dev 0.629) described an old pipeline. I re-ran `python -m planner.optimize --min-quality 0.8 --budget-usd 5 --skip-test` with the current 4-step pipeline (analyze, extract, draft, verify). Old files are kept in `reports/old/`; the log is `reports/optimize_run3.log`.

**Bug found and fixed:** when every scenario of an evaluation failed, p50 latency was NaN and writing the CSV row crashed (`int(nan)`). Now a blank latency is written and the search moves on to the next model (`_ms` in `src/planner/optimize.py`). Tests still pass (121).

**What happened (6 evaluations of a grid of 81 = 7.4%, $0.25 of $5, 116 minutes):**
- Preflight dropped `gemini-3.5-flash` (daily cap 20 < 24 needed), `gemini-2.5-flash` (404) and `gemini-3.8-flash` (429).
- Anchor on `gemini-3-flash`: 17 of 17 failed (daily quota already used) -> invalid. Anchor on `qwen-27b`: 4 of 17 failed, quality 0.37 -> invalid.
- Anchor on all `gemini-3.5-lite`: dev quality **0.802** (single judge), $0.0034 per answer. Meets the 0.8 bar, so the search tried cheaper models (`gpt-oss-20b` for extract or draft): quality 0.31, dropped or invalid.
- Winner written to `config/selected.yaml`: every step on `gemini-3.5-lite`, `below_bar: false`.

**How much to trust 0.802:** it is one single-judge measurement (noise about +/-0.05; the 3-vote re-score moved other runs by up to 0.02). A re-run of the same assignment had 4 of 17 scenarios fail on quota and scored 0.613; the 13 that finished average about 0.80, so the figure is consistent but not proven. The test split was skipped (`--skip-test`), so this choice is **not validated on test**. It is also not comparable with the 0.776 3-vote dev figure for the earlier hand-picked setup (draft on `gemini-3-flash`, saved as `reports/old/selected_hand_edited.yaml`); that setup's numbers are the ones quoted in I-034/I-035.

## I-037: Reviewer feedback round; first full 28-scenario run on the final code (2026-12-17)
**Done without paid keys:** drop-in model/paid-model config, no silent step drops, fast hang failover, typed client (360 s timeout, timeout errors not retried), root `pyproject.toml` so `optimize` runs directly, README/Docker mounts, chunk-truncation fix and amendment propagation, harder s01-s03 key points. 129 service tests and 14 client tests pass.
**Measured:** all 28 scenarios (`reports/eval_task6_all28_all.json`): accuracy 0.774, quality 0.764, hallucination 0.010, $0.0042 per answer, **1 failure** (s04: `extract` returned invalid JSON twice) -> run marked INVALID, **below the 0.8 bar**. Weakest: s20 0.38, s08 0.33, s15/s17/s18/s24/s13 0.50.
**Fix:** JSON steps now retry 3 times (retries at temperature 0.3). A re-run (`task6_all28_b`) is INVALID: 12 scenarios hit the Gemini free-tier daily quota (`rate_limited`); kept as evidence.
**Open (need billing-enabled or paid keys):** valid 28-scenario run >= 0.8, optimizer re-run with real prices, real 25-concurrent test, example answers 1-3 regenerated and checked, write-up PDF update.

## I-038: OpenRouter run, first valid 28/28 (2026-12-17)
With about $0.44 of OpenRouter credit: `claude-haiku-5.5` returned empty text (it thinks by default and used the 2200-token extract cap; about $0.07 wasted; fixed with `extra_body: {reasoning: {enabled: false}}`, and the extract cap raised to 4000 because it is verbose). `deepseek-v4-flash` ($0.06 / $0.18 per M) on every step: **all 28 scenarios, 0 failures: accuracy 0.805, quality 0.762, hallucination 4.7%, $0.0048 per answer** (`reports/eval_ds_all28_final_all.json`). Judge was `or-gpt-oss-120b` (Groq daily cap hit); its support-judge cap was 900 tokens and truncated, now 3000. Quality is **below 0.8**; `config/selected.yaml` is set by hand (optimizer not re-run: credit). Real 25-request load test: 19 answered, 6 clean `budget_exceeded` (total capped at $0.15 on purpose), books balance (`reports/http_load_real.md`). Wrong answer kept as evidence: s13 gave NSE figures as BSE's.
