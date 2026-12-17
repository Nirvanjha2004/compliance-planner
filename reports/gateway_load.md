| parallel | mode | completed | errors | provider-limit violations | max in flight | fallbacks | p50 / p95 ms | cost & token totals | spent | wall |
|---|---|---|---|---|---|---|---|---|---|---|
| 25 | normal | 25/25 | - | 0 | 25 | 0 | 4266 / 4297 | exact | $0.003600 of $100.0000 | 4.3s |
| 50 | normal | 50/50 | - | 0 | 25 | 0 | 8515 / 8578 | exact | $0.007200 of $100.0000 | 8.6s |
| 25 | chaos | 25/25 | - | 0 | 25 | 25 | 10657 / 10734 | exact | $0.007400 of $100.0000 | 10.7s |
| 25 | tight budget | 0/25 | {'budget_exceeded': 25} | 0 | 10 | 0 | nan / nan | exact | $0.000396 of $0.0004 | 0.1s |
| 25 | normal | 25/25 | - | 0 | 25 | 0 | 4266 / 4297 | exact | $0.003600 of $100.0000 | 4.4s |
