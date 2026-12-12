# Precedence: what governs, what replaced what

As of 2026-12-12. Built from the documents themselves; the quoted sentences are the evidence. Machine-readable version: `config/doc_registry.yaml`.

| Topic | Governing document(s) | Older / overtaken | Evidence |
|---|---|---|---|
| Retail algo framework (base rules) | 01 SEBI 2025-02-04 | none | Base circular |
| Retail algo timeline / effective date | **02 SEBI 2025-09-30** | 01 and 04 (Aug 1, 2025) | 02 p2 para 8: "W.e.f. April 01, 2026, algo framework specified in circular dated February 04, 2025 along with implementation standards and detailed operational modalities ... will be applicable for all stock brokers." |
| Operational modalities | 05 as revised by **08** | 05's original paras 2.1, 2.4.1, 6.2.1-6.2.3, Annexure 4 declaration | 08 p1: "the following sections of the NSE circular NSE/INVG/69255 dated July 22, 2025 shall stand revised" |
| Empanelment criteria (ISO, VAPT) | 06 as revised by **08 para 4** | 06 points 6 and 13 | 08 p3 paras 4.1 and 4.2 |
| Static IP / tech-savvy clients | **12 NSE 2026-11-20** on top of 05 para 14 | 05 para 14 read alone ("all the strategies shall be run on the brokers servers") | 12 p1-2: Static IP only for tech-savvy retail investors; undertaking required |
| Trading software (NNF) consolidated circular | **11 NSE 2026-04-30** | 10 NSE 2025-04-29 | 11 p1: "This consolidated circular replaces earlier consolidated circular NSE/MSD/67753 dated April 29, 2025" |
| Research Analyst Regulations | **14** (amended up to 2026-10-10) | 13 (amended up to 2025-11-25) | Same regulations, later consolidation |
| RA circulars | 15 RA master circular 2026-02-06 | circulars in its appendix (not supplied) | 15 p1 para 3: "shall stand rescinded to the extent they relate to Research Analysts" |
| FAQ | 09 (interpretive only) | n/a | 09 p1 disclaimer: "the Information in the circulars shall be construed as final and binding" |
| SEBI trading software chapter | 16 | n/a | Master circular chapter; has tracked-change residue |

## Rules the system applies
1. A superseded document (10, 13) is still indexed, but ranked below its replacement, and may only be cited as history ("older rule X was replaced by Y").
2. A `partial` document (01, 04, 05, 06) is still authoritative except for the clauses its `amended_by` documents change. Answers on those clauses must cite the amending document and name it in `why`.
3. The FAQ (09) can explain but never override a circular.
4. Where the documents are silent (for example RA-specific algo rules: docs 14 and 15 do not contain the word "algo"), the answer is an open question, not a guess.

## Open points about the registry (to verify when writing eval scenarios)
- 04 states Aug 1, 2025 as the implementation date, 12 says the framework started Apr 1, 2026, and 02 gives the Oct 1, 2025 / Apr 1, 2026 sequence. 02 and 12 govern.
- Doc 16 appears to be a master-circular chapter, and its relation to docs 01-05 (for example its section 7.1 and 11.2 on algo trading) has not been traced yet.
- Doc 08 revises Annexures 1, 3 and 4, which are not among the 16 documents.
