# Improvement plan: why the score is 0.63 and how to raise it

Written 2026-12-13 after run `tuned5` (dev split, 17 scenarios, `gemini-3.5-lite` on every step, strict, judge `gpt-oss-120b`):
accuracy 0.63, quality 0.63, hallucination 0%, cost $0.0010 per answer. Target from the assignment: 0.8.

## 1. How an answer is made and where the judge sits

```
scenario
  -> analyze   (model)   what to look up: actors, sub-questions, search phrases
  -> retrieve  (code)    keyword + meaning search over the 16 documents, 24 candidates, superseded docs demoted
  -> rerank    (local)   cross-encoder reads question + whole passage, reorders candidates
  -> select    (model)   may ADD passages to the top 6; cannot remove them
  -> draft     (model)   writes plan / not_allowed / open_questions, each claim with a verbatim quote
  -> verify    (code+model)  quote must be on the cited page; a model checks the quote supports the claim; failures dropped
  -> ANSWER  (what a user receives)
                 |
                 v   (evaluation only, never in the live service)
  -> eval judge (gpt-oss-120b)  grades the final answer:
        coverage judge: which expected key points does the answer state?
        support judge:  does each claim's quote support the claim?   (hallucination rate)
  -> score: accuracy, hallucination, quality
```

There are **two different "judges"**:
- **`verify` is part of the product.** It runs on every request and removes claims whose quote is missing or does not support them. That is why final hallucination is about 0%.
- **The eval judge is part of the test harness.** It runs only when we measure. It never changes an answer; it only grades it. It is a different model and provider from the drafter so it does not grade its own work.

A key point counts as covered only if (1) the eval judge says the answer states it and (2) the answer cites an accepted gold (document, page).

## 2. Where the points are lost (run `tuned5`, 49 key points, 28 covered, 21 missed)

The automatic breakdown (`diag.py`) and my reading of each case:

| Automatic bucket | Count | What it means |
|---|---|---|
| Right page cited, judge says the point is not stated | 10 | see section 3 |
| Judge says stated, but cited page is not in the gold list | 5 | see section 3 |
| Right page given to draft, but not used | 4 | draft model ignored it |
| Right page found by search but not selected | 2 | select/rerank order |
| Never retrieved | 0 | |

## 3. What the 15 judge-related misses really are (hand-classified)

| Real cause | Count | Cases |
|---|---|---|
| **Draft did not state the point** (real failure) | 5 | s01/k3 (OAuth+2FA), s01/k4 (tagging), s18/k2, s20/k3 (algo ID 99999), s26/k3 |
| **Half credit lost: key point bundles two facts, answer gave one** | 5 | s01/k2, s03/k3, s03/k4, s04/k2, s07/k1 |
| **Gold list too narrow: answer correct, cites an equivalent page** | 4 | s12/k3 (16 p54), s16/k2 (11 p46), s21/k1 (11 p64), s21/k2 (11 p64 has T+30) |
| Unclear (judge accepted, gold page differs) | 1 | s07/k3 |

So of the 21 misses, about **11 are real** (5 draft + 4 unused + 2 not selected) and about **9 are measurement problems** (4 narrow gold + 5 bundled key points). The reading is mine and can be wrong; it is a hypothesis to test, not a result.

## 4. Problems found in the measuring itself

1. **A wrong gold label (s15, test split).** s15 says the documents state no minimum net worth for an algo provider. Doc 11 p64 clause 15.1.1.4 says "Minimum Networth requirement is Rs. 1 Crore". I searched "net worth" as two words and missed the document's "Networth". The system found the right answer; my label would have scored it wrong. The other four "documents do not say" labels (s02 research-analyst algo rules, s13 BSE, s14 fee cap, s16 client categories) were re-checked with spelling variants and held. **Rule going forward: every absence claim is verified with several spellings before it is used.**
2. **Gold lists are narrow.** Doc 11 (April 2026) restates doc 05 on other pages; doc 16 restates some of them again. Adding pages by hand after seeing a result is not a good method.
3. **Citation credit is lenient.** A key point gets citation credit if the answer cites any gold page anywhere, even in an unrelated step (s01/k4: the cited step was about unregistered algos, not tagging). This can over-credit.
4. **Bundled key points** punish partial answers with zero.
5. **Noise.** One key point is worth about 2 points of score on 17 scenarios; I have never measured run-to-run noise.

## 5. Fixes, in order

### Step 1: fix the measuring (about an hour, no model calls except two reruns)
Do this first so later changes are judged on a trustworthy yardstick. It will change the number without changing the system, so the before/after must be recorded and not reported as progress.
- 1a. Correct s15 to the verified fact (Rs 1 Crore, 11 p64 section 15.1.1.4) and replace it in the test split with a verified open-question scenario.
- 1b. One fact per key point: split the 5 bundled ones.
- 1c. Equivalent pages by rule: treat two pages as equivalent when their text overlaps strongly; apply to every scenario in both splits; document the threshold.
- 1d. Credit a gold citation only when the cited item is one the judge says supports that key point.
- 1e. Run the dev set twice with no change and report the difference as the noise level.

### Step 2: better evidence per sub-question (free, local)
Plain plans are the weakest category (0.45): they need 4-5 rules from different documents but the top 6 can all be about one topic. Rerank per sub-question and take the best 2 for each; include the neighbouring chunk on the same page when a rule runs across a boundary.

### Step 3: rewrite the draft prompt (cheap)
Aimed at "cited but not stated". Add one short worked example; require each step to state the rule itself with its number or condition; allow longer quotes or two quotes per step; split the overloaded rule 5 ("cover everything" vs "be brief").

### Step 4: stronger draft model (Phase 5 optimizer)
Whatever is left after steps 2-3 is model capability. Test `gpt-oss-120b` on draft only, cheap models elsewhere. This is the Phase 5 optimizer's job.

### Step 5: two-pass drafting (only if still short)
First pass: what does each passage require for this scenario? Second: build the plan from those findings. Or a coverage check that revises when a sub-question was not answered. Adds a call, cost and latency.

## 6. Rules to avoid fooling ourselves
- The 10 test scenarios stay untouched until the end; the reported number is the single test run.
- Dev results guided every change so far, including the reranker choice; dev is no longer an unbiased estimate.
- Gold changes follow a written rule applied to all scenarios, not case-by-case rescue.
- 0.8 may not be reachable with free-tier models. If not, report the best honest number, the model combination that gives it, and what limits it.
