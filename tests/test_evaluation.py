from pathlib import Path

from planner.evaluation import aggregate, load_scenarios, score, validate_scenarios

ROOT = Path(__file__).resolve().parent.parent
SCN = ROOT / "eval" / "scenarios.jsonl"


def test_scenario_file_meets_the_assignment_minimums_and_gold_pages_exist():
    rows = load_scenarios(SCN)
    assert len(rows) >= 20 and len({r["id"] for r in rows}) == len(rows)
    cats = [r["category"] for r in rows]
    assert cats.count("not_allowed") >= 3 and cats.count("open_question") >= 3 and cats.count("amended") >= 2
    assert {r["split"] for r in rows} == {"dev", "test"}
    assert validate_scenarios(rows, ROOT / "data" / "documents") == []


def test_every_split_contains_every_category():
    for split in ("dev", "test"):
        cats = {r["category"] for r in load_scenarios(SCN, split)}
        assert {"plan", "not_allowed", "open_question", "amended"} <= cats, split


def _answer(plan_cites=(("05_x.pdf", 12),), open_q=0):
    cites = [{"document": d, "page": p, "quote": "q"} for d, p in plan_cites]
    return {"plan": [{"step": "s", "why": "w", "citations": cites}], "not_allowed": [],
            "open_questions": [{"question": "q", "why_unclear": "u"}] * open_q, "usage": {}}


SCN1 = {"key_points": [
    {"id": "k1", "kind": "plan", "text": "t", "gold_citations": [{"doc": "05", "pages": [12]}]},
    {"id": "k2", "kind": "plan", "text": "t", "gold_citations": [{"doc": "01", "pages": [3]}]},
    {"id": "k3", "kind": "open_question", "text": "t", "gold_citations": []}],
    "stale_docs": ["10"], "governing_docs": ["11"], "must_flag_open": True}


def test_key_point_needs_judge_yes_and_a_gold_citation():
    s = score(SCN1, _answer(open_q=1), {}, {"k1": True, "k2": True, "k3": True}, ["supported"])
    assert s["key_points"]["k1"]["covered"]            # judged + cited gold 05 p12
    assert not s["key_points"]["k2"]["covered"]        # judged yes, but never cited 01 p3
    assert s["key_points"]["k3"]["covered"]            # open question: judge yes is enough
    assert abs(s["coverage"] - 2 / 3) < 1e-9 and s["open_flag_ok"] is True


def test_quality_is_coverage_times_one_minus_hallucination():
    s = score(SCN1, _answer(), {"dropped_claims": [1, 2]}, {"k1": True, "k2": False, "k3": False}, ["unsupported"])
    assert s["hallucination_rate"] == 1.0 and s["quality"] == 0.0 and s["dropped_by_pipeline"] == 2
    s = score(SCN1, _answer(), {}, {"k1": True, "k2": False, "k3": False}, ["supported"])
    assert abs(s["quality"] - 1 / 3) < 1e-9


def test_currency_flags_stale_only_answers():
    stale = score(SCN1, _answer((("10_x.pdf", 33),)), {}, {}, ["supported"])
    assert stale["currency_ok"] is False and stale["stale_cited"] == ["10"]
    good = score(SCN1, _answer((("11_x.pdf", 40),)), {}, {}, ["supported"])
    assert good["currency_ok"] is True


def test_missing_open_question_is_flagged():
    s = score(SCN1, _answer(open_q=0), {}, {}, ["supported"])
    assert s["open_flag_ok"] is False


def test_aggregate_micro_averages_hallucination_and_counts_failures():
    rows = [
        {"category": "plan", "cost_usd": 0.01, "latency_ms": 1000, "fallback_used": False,
         "score": {"coverage": 1.0, "quality": 1.0, "claims": 3, "unsupported": 0, "dropped_by_pipeline": 1,
                   "currency_ok": None, "open_flag_ok": None, "citation_recall": 1.0}},
        {"category": "plan", "cost_usd": 0.03, "latency_ms": 3000, "fallback_used": True,
         "score": {"coverage": 0.5, "quality": 0.25, "claims": 1, "unsupported": 1, "dropped_by_pipeline": 0,
                   "currency_ok": None, "open_flag_ok": None, "citation_recall": 0.5}},
        {"category": "plan", "score": None, "cost_usd": 0, "latency_ms": 0}]
    a = aggregate(rows)
    assert a["failed"] == 1 and a["scenarios"] == 3
    assert abs(a["hallucination_rate"] - 0.25) < 1e-9          # 1 of 4 final claims
    assert abs(a["raw_unsupported_rate"] - 2 / 5) < 1e-9       # (1 unsupported + 1 dropped) / (4 + 1)
    assert abs(a["accuracy"] - 0.5) < 1e-9 and a["fallback_answers"] == 1
