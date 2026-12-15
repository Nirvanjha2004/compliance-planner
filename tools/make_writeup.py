"""Builds docs/writeup.pdf (2 pages) with reportlab (pip install reportlab).  usage: python tools/make_writeup.py"""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (Preformatted, BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table, TableStyle)
from reportlab.platypus.flowables import HRFlowable

NAVY, BLUE, GREY, LIGHT, AMBER = (colors.HexColor(c) for c in ("#14213d", "#2563eb", "#475569", "#f1f5f9", "#fef3c7"))
W, Hh = A4
M = 15 * mm
FW = W - 2 * M

body = ParagraphStyle("body", fontName="Helvetica", fontSize=8.5, leading=11.2, textColor=colors.HexColor("#1e293b"), spaceAfter=3)
small = ParagraphStyle("small", parent=body, fontSize=7.8, leading=9.8, spaceAfter=0)
bullet = ParagraphStyle("bullet", parent=body, leftIndent=9, bulletIndent=0, spaceAfter=1.5)
h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=11.5, leading=14, textColor=NAVY, spaceBefore=7, spaceAfter=2)
code = ParagraphStyle("code", parent=body, fontName="Courier", fontSize=7.6, leading=9.6, backColor=LIGHT, borderPadding=3, spaceAfter=4)


def P(t, st=body):
    return Paragraph(t, st)


def section(num, title):
    return [P(f"<font color='#2563eb'>{num}</font>&nbsp; {title}", h1),
            HRFlowable(width="100%", thickness=0.8, color=BLUE, spaceAfter=3)]


def bullets(items):
    return [Paragraph(t, bullet, bulletText="•") for t in items]


def grid(rows, widths, head=True, zebra=True, bold_last=False):
    data = [[P(str(c), small) for c in r] for r in rows]
    if head:
        data[0] = [P(f"<font color='white'><b>{c}</b></font>", small) for c in rows[0]]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1 if head else 0)
    st = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
          ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
          ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")), ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8"))]
    if head:
        st += [("BACKGROUND", (0, 0), (-1, 0), NAVY)]
    if zebra:
        st += [("BACKGROUND", (0, i), (-1, i), LIGHT) for i in range(2 if head else 1, len(rows), 2)]
    if bold_last:
        st += [("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), colors.HexColor("#dbeafe"))]
    t.setStyle(TableStyle(st))
    return t


def callout(text, fill=AMBER, edge=colors.HexColor("#d97706")):
    t = Table([[P(text, small)]], colWidths=[FW])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), fill), ("LINEBEFORE", (0, 0), (0, -1), 3, edge),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return t


def tiles(items):
    cells = []
    for big, label in items:
        cells.append([Paragraph(f"<font size=16 color='#2563eb'><b>{big}</b></font>", ParagraphStyle("c", alignment=TA_CENTER, leading=19)),
                      Paragraph(f"<font size=7 color='#475569'>{label}</font>", ParagraphStyle("d", alignment=TA_CENTER, leading=8.5))])
    t = Table([[c[0] for c in cells], [c[1] for c in cells]], colWidths=[FW / len(items)] * len(items))
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), LIGHT), ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
                           ("LINEAFTER", (0, 0), (-2, -1), 0.5, colors.HexColor("#cbd5e1")), ("TOPPADDING", (0, 0), (-1, 0), 5),
                           ("BOTTOMPADDING", (0, 1), (-1, 1), 5), ("TOPPADDING", (0, 1), (-1, 1), 0), ("BOTTOMPADDING", (0, 0), (-1, 0), 0)]))
    return t


def flow():
    labels = [("Analyze", "sub-questions<br/>and queries"), ("Retrieve", "BM25 + embeddings<br/>rerank top 32, +/-1 neighbours"),
              ("Extract", "facts + verbatim<br/>quotes, verified"), ("Draft", "plan, not-allowed,<br/>open questions"), ("Verify", "entailment check,<br/>drop unsupported")]
    cells, widths = [], []
    for i, (a, b) in enumerate(labels):
        cells.append(P(f"<font color='white'><b>{a}</b></font><br/><font size=6.8 color='#dbeafe'>{b}</font>",
                       ParagraphStyle("f", parent=small, alignment=TA_CENTER, leading=9)))
        widths.append((FW - 4 * 5 * mm) / 5)
        if i < 4:
            cells.append(P("<font color='#2563eb' size=11><b>&rarr;</b></font>", ParagraphStyle("a", alignment=TA_CENTER)))
            widths.append(5 * mm)
    t = Table([cells], colWidths=widths)
    st = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
          ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2)]
    st += [("BACKGROUND", (c, 0), (c, 0), NAVY) for c in range(0, 9, 2)]
    t.setStyle(TableStyle(st))
    return t


def page(canvas, doc):
    canvas.saveState()
    if doc.page == 1:
        canvas.setFillColor(NAVY)
        canvas.rect(0, Hh - 34 * mm, W, 34 * mm, stroke=0, fill=1)
        canvas.setFillColor(BLUE)
        canvas.rect(0, Hh - 35.2 * mm, W, 1.2 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 22)
        canvas.drawString(M, Hh - 17 * mm, "Compliance Planner")
        canvas.setFont("Helvetica", 10)
        canvas.setFillColor(colors.HexColor("#bfdbfe"))
        canvas.drawString(M, Hh - 24 * mm, "A cited, budget-safe RAG service over 16 SEBI / NSE documents  |  Technical write-up")
        canvas.setFont("Helvetica", 8)
        canvas.drawString(M, Hh - 30 * mm, "POST /v1/plan  →  plan steps  |  not-allowed items  |  open questions   (every claim cites document, page, quote)")
    canvas.setStrokeColor(colors.HexColor("#cbd5e1"))
    canvas.line(M, 10 * mm, W - M, 10 * mm)
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(GREY)
    canvas.drawString(M, 6.5 * mm, "Compliance Planner  -  write-up")
    canvas.drawRightString(W - M, 6.5 * mm, f"Page {doc.page} of 2")
    canvas.restoreState()


s = [Spacer(1, 30 * mm)]
s += [tiles([("0.742", "quality, all 28 scenarios"), ("0", "hallucination rate"), ("~$0.006", "cost per answer"), ("25 / 50", "parallel requests, exact books"), ("121", "tests passing")]),
      Spacer(1, 4)]
s += section("1", "What it does and how it is built")
s += [P("<b>Retrieval.</b> Pages are parsed and chunked. Candidates come from SQLite FTS5 BM25 plus bge-small embeddings, are merged, and a local jina cross-encoder "
        "keeps the top 32. The neighbouring chunks (+/-1) of each are added (cap 64), because the answer often sits next to the best match; this lifted fact recall from 0.79 to 0.84."),
      flow(), Spacer(1, 4)]
s += bullets(["<b>Extract</b> reads all candidates in parallel batches of 8. Each fact is {chunk, fact, quote}; a fact whose quote is not verbatim on the page is discarded.",
              "<b>Draft</b> cites fact ids only. Code maps each id to its verified quote, so a citation cannot be invented. An empty plan while facts exist is retried once.",
              "<b>Verify</b> is an entailment check; unsupported claims are removed. Where documents conflict, the rule currently in force wins (docs/precedence.md); what the "
              "documents cannot settle becomes an <i>open question</i>, never a guess.",
              "<b>Models are config only</b>: config/models.yaml (id, api, base_url, key env, price, limits, fallback); config/selected.yaml assigns a model to each step."])
s += section("2", "Gateway: money, concurrency and failure")
s += [P("Every LLM call passes one gateway: an integer micro-dollar ledger (reserve before the call, settle after, so a request or the global budget cannot be overspent), "
        "per-model request and token limiters, retries with jittered backoff, a circuit breaker and fallbacks.")]
s += [grid([["Test", "Result"],
            ["25 / 50 parallel requests, fake provider", "all completed, 0 provider-limit violations, cost and tokens exact"],
            ["Chaos (injected 429 / 5xx)", "25 / 25 completed through fallbacks; 28 / 30 over HTTP, the 2 failures are explicit rate_limited errors"],
            ["Tight budget", "stops cleanly with budget_exceeded; ledger balances to the last micro-dollar"]], [55, FW / mm - 55])]
s += section("3", "Evaluation method")
s += [P("28 scenarios (8 plain, 8 amended/superseded, 7 not-allowed, 5 open-question), each with key points and gold (document, page) citations. "
        "<b>Quality</b> = mean over scenarios of key-point coverage &times; (1 &minus; hallucination rate). A key point counts only if an independent judge model "
        "(gpt-oss-120b, never the drafting model) says it is stated <i>and</i> the answer cites a gold page. The judge flips about 5% of verdicts when the order changes, so final "
        "numbers use a 3-vote judge (original, reversed, rotated; majority). Dev (17) is used for tuning; test (11) is held out.")]
s += section("4", "Results")
s += [grid([["Run", "Quality", "Notes"],
            ["Baseline, one lite model for every step (dev)", "0.62", "select mode; the optimizer's anchor"],
            ["Test split, first clean run (select mode)", "0.567", "nothing tuned on it; hallucination 0"],
            ["Dev, extract + neighbours + draft rule", "0.776", "citation recall 0.97, $0.0046 per answer"],
            ["Test, same final pipeline", "0.691", "second look: answers were read before"],
            ["<b>All 28 scenarios, final pipeline</b>", "<b>0.742</b>", "hallucination 0"]], [78, 18, FW / mm - 96], bold_last=True),
      Spacer(1, 4),
      grid([["Dev, 3-vote, by category", "Plan", "Not-allowed", "Amended", "Open-question"], ["Quality / accuracy", "0.74", "0.87", "0.87", "0.61"],
            ["Test (single judge), same pipeline", "0.83", "0.83", "0.65", "0.58"]], [60, 28, 30, 28, FW / mm - 146]),
      Spacer(1, 4),
      callout("<b>The 0.80 target was not reached.</b> The honest figure is 0.74 (run-to-run noise about &plusmn;0.05).")]
_opt = section("5", "Optimizer")
_opt += [P("python -m planner.optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5", code),
      P("It pings models, anchors on the strongest that can finish, then runs coordinate descent per step (costliest first). Each candidate is screened on 6 scenarios before a full run, and an "
        "exact budget guard refuses a run that cannot finish. It writes config/selected.yaml and reports/optimize.csv (one row per evaluation). <b>Latest run (I-036):</b> the stronger models hit "
        "free-tier quota and were marked invalid; all steps on gemini-3.5-lite scored 0.80 on dev (single judge, $0.0034 per answer), and cheaper substitutes scored about 0.31, so it stayed. "
        "6 evaluations of 81 combinations, $0.25 of $5. Not yet validated on the test split; the earlier hand-picked setup (draft on gemini-3-flash) is kept in reports/old/.")]
s += [KeepTogether(_opt)]
s += section("6", "What went wrong, and what I learned")
s += bullets(["<b>Dev flattered the system.</b> Test fell to 0.567 after tuning on dev, so I report test separately.",
              "<b>Facts were lost, not wrong.</b> The old design let a model pick chunks and lost facts for good; the lite draft model summarised details away. Extract mode fixed this (dev 0.63 to 0.75).",
              "<b>My own gold was wrong in 6 places</b>; corrected and logged (docs/gold_changes.md).",
              "<b>The judge is noisy.</b> A change looked neutral until I measured it, hence the 3-vote re-score.",
              "<b>Free-tier quotas</b> (Groq 200k tokens/day, Gemini 20 requests/day on strong models) shaped every run. A fresh clone indexes for about 13 minutes, not 4 (I-027)."])
s += section("7", "Remaining weaknesses and next steps")
s += bullets(["Open-question scenarios: the draft sometimes omits a fact that qualifies a headline number, and extraction occasionally misses a sentence inside a long chunk.",
              "Next: a second pass re-offering facts no plan item cited; chunk-level recall; fresh held-out scenarios for an unbiased final number; real prices in models.yaml (current ones are placeholders)."])
s += section("8", "How to run")
s += [Preformatted("docker compose up --build        # first start indexes the documents (~13 min)\npip install ./client               # the Python client\npython -m pytest tests -q          # 121 tests, fake provider, no API key\npython tools/run_eval.py --label x --split dev   # evaluation", ParagraphStyle("pre", parent=code, spaceAfter=4)),
      P("Full commit history is kept unsquashed; API keys live only in a git-ignored .env. Details: README.md, docs/journey.md, docs/incidents.md.", small)]
s += section("9", "Repository map")
s += [grid([["Path", "Contents"],
            ["src/planner/", "api (FastAPI), pipeline (steps), retrieval, gateway + cost ledger + limiter, optimize, evaluation"],
            ["config/", "models.yaml (providers, prices, limits), app.yaml (steps, retrieval sizes, judge), selected.yaml (optimizer output)"],
            ["eval/", "scenarios.jsonl (28 scenarios with gold key points), retrieval_gold.jsonl"],
            ["tools/", "run_eval, rescore_vote (3-vote judge), judge_consistency, fact_recall, loadtest, make_writeup"],
            ["client/", "pip-installable Python client with its own tests"],
            ["reports/", "every eval run (json + log), optimize.csv, http_load.md, gateway_load.md"],
            ["docs/", "journey.md (the story), incidents.md (I-001 to I-035), gold_changes.md, precedence.md, this write-up"]], [28, FW / mm - 28])]

doc = BaseDocTemplate(str(Path(__file__).resolve().parent.parent / "docs" / "writeup.pdf"), pagesize=A4, leftMargin=M, rightMargin=M,
                      topMargin=12 * mm, bottomMargin=13 * mm, title="Compliance Planner - write-up", author="")
doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(M, 13 * mm, FW, Hh - 25 * mm, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=page)])
doc.build(s)
