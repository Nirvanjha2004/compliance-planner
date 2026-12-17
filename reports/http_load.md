# HTTP load test (real service, fake LLM provider)

| case | n | ok | errors | wall s | p50 s | p95 s | response cost $ | server cost $ | tokens (responses = server = provider) | provider limit violations | books balance |
|---|---|---|---|---|---|---|---|---|---|---|---|
| normal | 30 | 30 | - | 106.2 | 66.3 | 102.5 | 0.099227 | 0.099227 | yes | 0 | yes |
| chaos | 30 | 30 | - | 207.8 | 135.7 | 206.8 | 0.099551 | 0.099551 | responses [795990, 49500] / server [795990, 49500] / provider [792781, 49500] | 0 | yes |
| budget | 30 | 0 | {'budget_exceeded': 30} | 20.7 | None | None | 0.000000 | 0.000600 | responses [0, 0] / server [1780, 1050] / provider [1780, 1050] | 0 | yes |
