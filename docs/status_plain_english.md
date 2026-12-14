# Where we are, in plain English (14 Dec 2026)

## The one-paragraph version

The service is built and works: it answers `POST /v1/plan`, cites real quotes, never invented a fact in any eval run (hallucination 0), handles 25+ parallel requests, respects budgets, and runs under `docker compose up`. **The quality score is not yet 0.80.** The clean, honest number on the held-out test split is **0.567**. The best number on the dev split is **0.751**, from a single run. I have not reached 0.80, and I have not yet been able to measure the latest improvement end to end, because the free-tier daily quotas ran out.

## What "quality" means

Each scenario has a list of "key points" a good answer must contain (for example, "T+30 settlement is not allowed for this case" or "ask which category the client is"). A judge model checks each key point. A point counts only if the answer states it **and** cites the right document page (or quotes enough of it). Quality is the average over scenarios of (share of key points covered) × (1 − hallucination rate). So 0.567 means that about 57% of what a good answer should say was found and properly cited.

## The scores

| What | Score | How much to trust it |
|---|---|---|
| Test split, first and only clean run | **0.567** | Highest. Nobody tuned anything on these scenarios before this run. |
| Dev split, before this push | 0.69–0.71 | Tuned on, so optimistic. |
| Dev split, new "extract" design, best run | **0.751** | One run. About ±0.05 of noise. |
| Dev split with a different draft prompt (variant B) | 0.713 | Worse, so dropped. |
| Share of needed facts the extraction step finds (dev) | 0.79, then **0.84** after the latest change | This is measured separately from the answer. It is an upper bound for the answer score. |

Other measures on the test run: hallucination 0, citation recall 0.76, "is this rule still in force" correct 0.80, open-question flagging 1.0, cost about $0.001 per answer, median 10 s per answer.

## Why it was only 0.567

I read the test answers one by one. The losses were mostly not wrong answers. They were **missing** answers:

1. The old design asked a model to pick the best chunks, then wrote the plan from them. If the pick missed a chunk, the fact was gone for good.
2. The lite draft model, given a lot of text, tended to summarise and skip details. Whole key points never appeared.
3. Some "gold" key points in my own eval file were wrong or pointed to the wrong page, which undercounted real answers. I fixed 6 of them and documented each in `docs/gold_changes.md`.

## What I did differently when you asked for 80+

1. **Looked at the failures first, not the settings.** I went through every lost key point and sorted it as "never retrieved", "retrieved but not picked", "picked but not written" or "bad gold".
2. **Changed the design from "select chunks" to "extract facts".** Every candidate chunk is read, in batches of 8 and in parallel. The model pulls out each fact with a quote. Code checks that each quote appears word for word on that page, and drops it if it doesn't. The draft step then writes only from those verified facts, and each citation points to a checked quote. This is why hallucination stays at 0.
3. **Gave the final answer to a stronger model.** The extraction runs on the cheap lite model. The draft uses `gemini-3-flash`, and its output cap went from 2,048 to 4,000–8,192 tokens, because answers were being cut off and coming back as invalid JSON.
4. **Fixed the gold before claiming a gain.** I re-scored the old runs on the corrected gold. My first "big gain" shrank from about +0.10 to about +0.04. I wrote this lesson into the journey.
5. **Measured extraction on its own (`tools/fact_recall.py`).** This is cheap and does not use the scarce strong-model quota. With it I tried batch size 4 vs 8, two extraction models, and a higher fact cap. All were within noise, so I changed nothing.
6. **Added neighbour chunks.** Before extraction I also read the chunks just before and after each candidate. Fact recall went from 0.79 to **0.84**. I kept this.
7. **Tried a different draft prompt (variant B) and threw it away.** It scored 0.713 against 0.751. I kept the text in `docs/experiments/` with a note that it was measured and not adopted.
8. **Measured the noise.** On identical evidence, 13 of 60 key points flipped between two runs. A single run can't prove a difference smaller than about 0.05.

Everything above is logged in `docs/incidents.md` (I-028 to I-030) and `docs/journey.md` (sections 4.10 to 4.12). All 119 tests pass, and everything is pushed (latest commit f41a105).

## What is still wrong, and why

- **Retrieval still misses some chunks.** The query-writing step produces slightly different queries on each run, so some needed chunks never reach the candidate list. Still missed with ±1 expansion: about 9 of 57 key points. Examples: T+30 settlement, a due-diligence rule, and one about "99999".
- **The ceiling is about 0.85** on dev with the current retrieval. Reaching 0.80 therefore needs the draft to use almost everything the extraction finds, and I haven't shown that yet.
- **I have not run the new design end to end** (neighbours plus `gemini-3-flash`) because:
  - the Groq judge hit its 200k tokens/day cap on both keys,
  - `gemini-3-flash` on a free key is capped at 20 requests per day, and a dev run needs 17.

## What I would do next

1. Run the end-to-end dev measurement once quota resets, twice, to see the noise.
2. Fix retrieval misses: run the analyze step at temperature 0, or always include the queries from the scenario text itself.
3. Try ±2 neighbours.
4. Run the test split once more and report it as a "second look" next to the clean 0.567. I will not present that as an unbiased number, because I have read those answers.
5. Write a few fresh scenarios nobody has tuned on, for an honest final figure.
6. Finish the README (the prices in `models.yaml` are placeholders) and the 2-page PDF.

If a billing-enabled key were available, steps 1 to 4 would take about an hour and cost well under $1 of the $5 budget.

## Final update (14 Dec 2026)

The eval has 28 scenarios in total (17 dev, 11 test). The test split is kept separate so tuning on dev cannot flatter the result. Final numbers with the 3-vote judge: dev **0.776**, test **0.691** (second look; the first clean test run was 0.567), all 28 combined **0.742**. Hallucination is 0 everywhere. The 0.80 target was not reached. See I-035.
