# Real-model load test (25 simultaneous POST /v1/plan)

- answered 200: 6; errors: 19 (['timeout', 'upstream_error'])
- 200 responses with no plan/not_allowed/open items: 0
- wall time 300s; latency p50 300s, max 300s
- sum of response costs $0.0814; server /v1/usage: {"total_budget_usd": 25.0, "spent_usd": 0.236907, "reserved_usd": 0.029755, "input_tokens": 475668, "output_tokens": 66076, "overruns": 0}
