# Real-model load test (25 simultaneous POST /v1/plan)

- answered 200: 19; errors: 6 (['budget_exceeded'])
- 200 responses with no plan/not_allowed/open items: 0
- wall time 127s; latency p50 78s, max 127s
- sum of response costs $0.1272; server /v1/usage: {"total_budget_usd": 0.15, "spent_usd": 0.139278, "reserved_usd": 0.0, "input_tokens": 743806, "output_tokens": 272155, "overruns": 0}

Notes (added by hand): the total budget was deliberately capped at $0.15 for this run to protect the remaining
OpenRouter credit, so 6 of the 25 requests were stopped with the documented `budget_exceeded` (HTTP 402) error instead
of an answer. The cap held: spent $0.1393 of $0.15, 0 overruns. The 19 answered responses sum to $0.1272; the other
$0.0121 is the partial spend of the 6 stopped requests, which the ledger bills correctly. No 429 reached a user.
Models: deepseek-v4-flash on every step (OpenRouter), 25 simultaneous requests, real network. Not a "25 of 25 answered" proof.
