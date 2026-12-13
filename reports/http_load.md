# HTTP load test (real service, fake LLM provider)

| case | n | ok | errors | wall s | p50 s | p95 s | response cost $ | server cost $ | tokens (responses = server = provider) | provider limit violations | books balance |
|---|---|---|---|---|---|---|---|---|---|---|---|
| normal | 30 | 30 | - | 57.1 | 30.3 | 52.8 | 0.024302 | 0.024302 | yes | 0 | yes |
| chaos | 30 | 28 | {'rate_limited': 2} | 71.1 | 29.1 | 69.8 | 0.023186 | 0.023906 | responses [167730, 15900] / server [173708, 16200] / provider [145086, 16200] | 0 | yes |
| budget | 30 | 2 | {'budget_exceeded': 28} | 25.8 | 5.1 | 4.2 | 0.001607 | 0.003483 | responses [11243, 1200] / server [21555, 3300] / provider [21555, 3300] | 0 | yes |
