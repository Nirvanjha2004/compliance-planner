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

## Open quality observations (to measure in Phase 4, not yet fixed)
- Scenario 1 cites the FAQ (09) for rules that the circulars state; FAQ is non-binding. Candidate fix: stricter `select` rule or a retrieval penalty for FAQ chunks.
- Scenario 2 cites doc 09 for the black-box/research-analyst rule that doc 01 page 5 states.
- Scenario 3 produced no `not_allowed` item for the shared API key although the rules forbid open APIs.
- The `verify` step is lenient: it accepted a plan step whose quote only loosely supports it. Phase 4 measures this against hand-checked samples.
