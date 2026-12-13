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
