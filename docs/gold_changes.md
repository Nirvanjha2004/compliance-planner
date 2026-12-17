# Changes to the gold citations in eval/scenarios.jsonl

Every change to the yardstick is listed here. After a change, `python tools/rescore.py reports/eval_*.json` re-scores
earlier runs from the cached judge outputs, so runs are always compared on the same gold.

## 2026-12-13 (I-029): pages that restate a rule in an in-force document
Method: list every key point the judge called stated whose citation was not on a gold page, in any valid run (12).
Read each cited quote. Add the page only when the quote, from an in-force document, itself states the key point.

| scenario | key point | added page | quote that states it |
|---|---|---|---|
| s01 | k1 exchange registration of algos | 11 p43 | "members will need to register each algo with the Exchange with the only exception of ..." |
| s01 | k4 tag with the exchange identifier | 16 p103 | "all algorithmic orders be tagged with a unique identifier provided by the stock exchange" |
| s03 | k4b providers must be empanelled | 11 p64 | "The Algo Provider shall make an application to the Exchange for empanelment ..." |
| s21 | k1 application with an undertaking | 11 p64 | "... shall make an application ... and shall execute an undertaking in favour of the Exchange" |
| s21 | k2 T+30 working days | 11 p64 | "The proposed TAT for empanelment of Algo providers with the Exchange is T + 30 working days ..." |
| s21 | k3a unique vendor code | 11 p64 | "... shall be empanelled ... and a unique Vendor code shall be allotted." |

Rejected (quote did not state the whole key point): s03 k3a, s07 k1a, s24 k2 (11 p45 says the server is in India but
not the "no interlink" half). No usable non-gold quote: s07 k3, s11 k3, s16 k2a, s28 k2. Test-split key points: none changed.

Effect (re-scored): measure_v2 0.712 -> 0.724, step5_complete 0.689 -> 0.731, expand1 0.675 -> 0.684,
extract_d3flash 0.724 -> 0.751, final_test 0.567 -> 0.567.

## 2026-12-17: Hardening example scenarios (s01, s02, s03) so wrong rules lose marks (SHOULD 10 / MUST 4)
- **s01**: Added `k6a` (tech-savvy retail clients writing their own Python algos host/run the algo at their own end using a whitelisted static IP instead of the broker's cloud server, and static IP is prohibited for non-tech-savvy clients — Doc 12 p.1–2, Doc 09 p.2–3), `k6b` (mandatory tech-savvy static-IP undertaking including waiver of Exchange investor grievance recourse for algo-logic losses — Doc 12 p.2), and `governing_docs: ["12"]`; added equivalent in-force tagging pages `03 p.4`, `05 p.10`, `11 p.43, 45` to `k4`. Previously an answer falsely claiming client Python strategies must run on the broker's server still scored `0.86`; now it loses `k6a`, `k6b`, `currency_ok`, and incurs a `-0.5` contradiction penalty (`0.61`).
- **s02**: Added equivalent in-force consolidated-circular pages `11 p.52` (`k1a`, `k1b`, `k3`, `k4`), `11 p.47, 64` (`k2`), and `12 p.1` (`k3`).
- **s03**: Clarified `k4b` (empanelled directly by the Stock Exchanges, not by the broker, with unique vendor code — `01 p.3`, `03 p.4`, `05 p.4–5`, `11 p.64`) and added `k5` (fintech's strategies run on the broker's server using broker/vendor whitelisted IP, while non-tech-savvy retail end-users must not be given client static IPs — `03 p.6`, `05 p.15`, `09 p.2–3`, `12 p.1–2`) and `governing_docs: ["12"]`.
- **Contradiction penalty (`src/planner/evaluation.py`)**: `JUDGE_COVERAGE_SYSTEM` and `score()` now mark `contradicted: true` whenever an answer states the opposite of an expected key point, deducting `0.5` key points in addition to zeroing that key point.
