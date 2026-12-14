"""Builds docs/writeup.pdf (2 pages) with reportlab.  usage: python tools/make_writeup.py"""
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ss = getSampleStyleSheet()
B = ParagraphStyle("b", parent=ss["BodyText"], fontSize=8.6, leading=11, spaceAfter=3)
H = ParagraphStyle("h", parent=ss["Heading2"], fontSize=11, spaceBefore=5, spaceAfter=2)
T = ParagraphStyle("t", parent=ss["Title"], fontSize=15, spaceAfter=2)
C = ParagraphStyle("c", parent=B, fontSize=7.8, leading=9.5)

def table(rows, widths):
    t = Table([[Paragraph(str(c), C) for c in r] for r in rows], colWidths=[w * mm for w in widths])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    return t

s = []
s += [Paragraph("Compliance Planner: write-up", T),
      Paragraph("A RAG service over 16 SEBI/NSE documents. <b>POST /v1/plan</b> returns plan steps with citations (document, page, verbatim quote), "
                "not-allowed items with the nearest allowed alternative, and open questions. Where documents conflict, the rule in force wins.", B)]
s += [Paragraph("1. Design", H),
      Paragraph("<b>Retrieval.</b> Documents are parsed per page and chunked. Candidates come from SQLite FTS5 BM25 plus bge-small embeddings, merged, then a local "
                "jina cross-encoder reranker keeps the top 32. The neighbouring chunks (+/-1) of each candidate are added (cap 64) because many answers sit just "
                "beside the best-matching chunk. Fact recall rose from 0.79 to 0.84.", B),
      Paragraph("<b>Pipeline (extract mode).</b> analyze (sub-questions and queries) -> retrieve -> <b>extract</b> (parallel batches of 8 chunks; each fact is "
                "{chunk, fact, quote}, and the quote must appear verbatim on the page, else it is dropped) -> <b>draft</b> (cites fact ids only; the code maps ids back to the "
                "verified quotes, so a citation can never be invented) -> <b>verify</b> (entailment check; unsupported claims are removed). The earlier select mode "
                "(a model picks chunks) lost facts permanently and is kept only for comparison.", B),
      Paragraph("<b>Precedence.</b> Amended or superseded rules are resolved by effective date (docs/precedence.md); a question the documents cannot settle becomes an "
                "open question rather than a guess. <b>Models by config only:</b> config/models.yaml (id, api, base_url, key env, price, limits, fallback); "
                "which model runs which step is config/selected.yaml.", B)]
s += [Paragraph("2. Gateway: money, concurrency, failure", H),
      Paragraph("Every LLM call goes through one gateway: an integer micro-dollar ledger (reserve before the call, settle after, so totals are exact and a request or the "
                "global budget can never be overspent), per-model rate and token-per-minute limiters, retries with jittered backoff, a circuit breaker, and fallbacks. "
                "Tests: 25 and 50 parallel requests against a fake provider, normal and chaos: all completed, 0 provider-limit violations, books balanced; a tight budget "
                "stopped cleanly with budget_exceeded; over HTTP, 30 parallel requests (28/30 under chaos, the 2 failures are explicit rate_limited errors). "
                "Cost and token totals in responses equal the server ledger (reports/http_load.md, gateway_load.md).", B)]
s += [Paragraph("3. Evaluation and results", H),
      Paragraph("28 scenarios (8 amended, 7 not-allowed, 5 open-question, 8 plain), each with key points and gold (document, page) citations; 17 dev (tuning) and 11 test (held out). "
                "<b>Quality</b> = mean over scenarios of key-point coverage x (1 - hallucination rate). A key point counts only if an independent judge model "
                "(gpt-oss-120b, never the drafting model) says it is stated and the answer cites a gold page. Judge noise is about 5% of verdicts, so final numbers use a "
                "3-vote judge (original, reversed, rotated order; majority).", B),
      table([["Run", "Quality", "Notes"],
             ["Baseline, all steps one lite model (dev)", "0.62", "select mode, optimizer anchor"],
             ["Test split, first clean run, select mode", "0.567", "hallucination 0; nothing tuned on it"],
             ["Dev, extract + neighbours + draft rule (3-vote)", "0.776", "hallucination 0, citation recall 0.97, $0.0046/answer"],
             ["Test, same final pipeline (second look)", "0.691", "answers had been read before; not a clean number"],
             ["<b>All 28 scenarios, final pipeline</b>", "<b>0.742</b>", "hallucination 0, ~$0.005-0.007 per answer"]], [78, 18, 80]),
      Spacer(1, 3),
      Paragraph("<b>The 0.80 bar was not reached.</b> I report 0.74 and do not hide the gap. Run-to-run noise is about +/-0.05.", B)]
s += [Paragraph("4. Optimizer", H),
      Paragraph("<font face='Courier'>python -m planner.optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5</font> pings models, anchors on the strongest, then does "
                "coordinate descent per step (costliest first), screening each candidate on 6 scenarios before a full dev run, with an exact budget guard. It writes "
                "config/selected.yaml and reports/optimize.csv (one row per evaluation). On free tiers it ended below the bar (flagged below_bar), spending $0.00 of $5. "
                "I then hand-edited selected.yaml (extract step added, draft on gemini-3-flash), which is recorded in docs/incidents.md I-029.", B)]
s += [Paragraph("5. What went wrong and what I learned", H),
      Paragraph("(a) Test fell to 0.567 after tuning on dev: dev scores were optimistic. (b) Reading the losses showed the old design dropped facts (the picker missed a chunk) and the "
                "lite draft model summarised away details. Extract mode fixed this (dev 0.63 to 0.75). (c) Six of my own gold key points were wrong and undercounted "
                "real answers; corrected and logged (docs/gold_changes.md). (d) The judge is noisy; I found it only after a change looked neutral, hence the 3-vote re-score. "
                "(e) Free-tier quotas (Groq 200k tokens/day, Gemini 20 requests/day on strong models) shaped every run; gateway waits were needed for eval. "
                "(f) The fresh-clone start takes about 13 minutes to index, not 4 as first written (I-027).", B)]
s += [Paragraph("6. Remaining weaknesses and next steps", H),
      Paragraph("Open-question scenarios score lowest (0.5-0.6): the draft sometimes omits a fact that qualifies a headline number, and extraction occasionally misses a sentence inside a long chunk. "
                "Next: a second pass that re-offers facts no plan item cited; chunk-level recall measurement; fresh held-out scenarios for an unbiased final number. "
                "Free-tier prices in models.yaml are placeholders; real prices are needed for an honest cost per answer.", B)]
s += [Paragraph("7. How to run", H),
      Paragraph("<font face='Courier'>docker compose up --build</font> (first start indexes the documents, about 13 min); client: <font face='Courier'>pip install ./client</font>; "
                "tests: <font face='Courier'>python -m pytest tests -q</font> (121 pass); eval: <font face='Courier'>python tools/run_eval.py --label x --split dev</font>. "
                "Full history is kept unsquashed; API keys are only in a git-ignored .env.", B)]

SimpleDocTemplate(str(Path(__file__).resolve().parent.parent / "docs" / "writeup.pdf"), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                  topMargin=12 * mm, bottomMargin=12 * mm, title="Compliance Planner write-up").build(s)
