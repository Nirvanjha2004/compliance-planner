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


# ---- step 1 of the improvement plan: stricter, fairer citation credit

def _ans(items):
    """items: list of (kind, [(doc_file, page, quote)]) -> answer dict; kind 'P' plan or 'N' not_allowed."""
    plan, na = [], []
    for kind, cites in items:
        cs = [{"document": d, "page": p, "quote": q} for d, p, q in cites]
        (plan if kind == "P" else na).append({"step": "s", "what": "w", "alternative": "a", "why": "y", "citations": cs})
    return {"plan": plan, "not_allowed": na, "open_questions": []}


KP = {"key_points": [{"id": "k1", "kind": "plan", "text": "t", "gold_citations": [{"doc": "03", "pages": [6]}]}],
      "stale_docs": [], "governing_docs": [], "must_flag_open": False}
SENT = "It shall be the responsibility of the broker to ensure that only clients who fulfil the eligibility criteria are permitted"


def test_credit_requires_the_item_the_judge_names_to_carry_the_gold_citation():
    a = _ans([("P", [("03_x.pdf", 6, "something unrelated about eligibility of tags")]), ("P", [("11_y.pdf", 2, "other")])])
    # judge says item P2 states the point, but only P1 cites the gold page -> not credited
    assert not score(KP, a, {}, {"k1": (True, ["P2"])}, [])["key_points"]["k1"]["covered"]
    assert score(KP, a, {}, {"k1": (True, ["P1"])}, [])["key_points"]["k1"]["covered"]


def test_lenient_fallback_when_the_judge_names_no_item_is_counted():
    a = _ans([("P", [("03_x.pdf", 6, "q")])])
    s = score(KP, a, {}, {"k1": (True, None)}, [])
    assert s["key_points"]["k1"]["covered"] and s["lenient"] == 1
    assert score(KP, a, {}, {"k1": (True, ["P9"])}, [])["lenient"] == 1      # invalid item id behaves the same


def test_equivalent_page_rule_accepts_the_same_sentence_on_another_document():
    pages = {("03", 6): "Para I.c ... " + SENT + " to use the IBT / STWT / Client API facility. More text."}
    pt = lambda gp: pages.get(gp)
    a = _ans([("P", [("11_y.pdf", 46, SENT)])])               # doc 11 page 46, not a gold page
    assert score(KP, a, {}, {"k1": (True, ["P1"])}, [], pt)["key_points"]["k1"]["covered"]
    b = _ans([("P", [("11_y.pdf", 46, "Completely different sentence about orders and tags in the market place today")])])
    assert not score(KP, b, {}, {"k1": (True, ["P1"])}, [], pt)["key_points"]["k1"]["covered"]


def test_split_key_points_give_partial_credit():
    scn = {"key_points": [{"id": "k1a", "kind": "plan", "text": "a", "gold_citations": [{"doc": "03", "pages": [2]}]},
                          {"id": "k1b", "kind": "plan", "text": "b", "gold_citations": [{"doc": "03", "pages": [2]}]}],
           "stale_docs": [], "governing_docs": [], "must_flag_open": False}
    a = _ans([("P", [("03_x.pdf", 2, "q")])])
    s = score(scn, a, {}, {"k1a": (True, ["P1"]), "k1b": (False, [])}, [])
    assert s["coverage"] == 0.5


def test_key_point_ids_are_unique_inside_each_scenario_and_open_flag_matches():
    for r in load_scenarios(SCN):
        ids = [k["id"] for k in r["key_points"]]
        assert len(ids) == len(set(ids)), r["id"]
        assert r["must_flag_open"] == any(k["kind"] == "open_question" for k in r["key_points"]), r["id"]


def test_open_question_key_point_needs_only_the_judge_even_if_context_pages_are_listed():
    scn = {"key_points": [{"id": "k1", "kind": "open_question", "text": "t",
                           "gold_citations": [{"doc": "05", "pages": [4]}]}],
           "stale_docs": [], "governing_docs": [], "must_flag_open": True}
    a = {"plan": [], "not_allowed": [], "open_questions": [{"question": "q", "why_unclear": "u"}]}
    assert score(scn, a, {}, {"k1": (True, None)}, [])["coverage"] == 1.0


def test_wrong_rule_contradiction_loses_marks_on_s01():
    """SHOULD 10: If an answer to Example 1 falsely claims client Python strategies must run on broker servers,
    s01's Doc 12 key points + contradiction penalty pull its score well below 0.80 (down from 0.86 to ~0.61)."""
    s01 = next(r for r in load_scenarios(SCN) if r["id"] == "s01")
    kp_ids = [k["id"] for k in s01["key_points"]]
    assert "k6a" in kp_ids and "k6b" in kp_ids and "12" in s01["governing_docs"]
    # Simulate the old flawed answer: covers 6 of the first 7 points, misses k4 and k6b, and CONTRADICTS k6a
    cites = [("01_x.pdf", 3, "q"), ("03_x.pdf", 6, "q"), ("11_x.pdf", 43, "q")]
    ans = _ans([("P", cites)])
    cov = {k: (True, ["P1"], False) for k in ("k1", "k2a", "k2b", "k3", "k5a", "k5b")}
    cov["k4"] = (False, [], False)
    cov["k6a"] = (False, [], True)   # contradicted!
    cov["k6b"] = (False, [], False)
    res = score(s01, ans, {}, cov, ["supported"])
    assert res["key_points"]["k6a"]["contradicted"] is True
    assert not res["key_points"]["k6a"]["covered"]
    assert res["currency_ok"] is False   # Doc 12 not cited!
    assert res["quality"] < 0.65         # 5.5 / 9 = 0.611 (was 0.857 before hardening!)
