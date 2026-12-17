"""The optimizer's search, with synthetic quality and cost so no model is called."""
import csv

import pytest
import yaml

from planner.optimize import (OptimizerError, Outcome, Searcher, better, Candidate, preflight, stratified_subset,
                              write_csv, write_selected)
from conftest import make_cfg

STEPS = ["analyze", "select", "draft", "verify"]
WEIGHT = {"analyze": 1, "select": 1, "draft": 4, "verify": 1}      # the draft step is the costly one
DRAFT_BONUS = {"A": 0.0, "B": 0.15, "C": 0.30}                      # only the draft model matters, unless overridden


def rows(n=12):
    cats = ["plan", "not_allowed", "amended", "open_question"]
    return [{"id": f"s{i:02d}", "category": cats[i % 4], "split": "dev"} for i in range(n)]


class Synthetic:
    """quality(assignment) = 0.5 + draft bonus - penalties; cost = sum(price * weight); spend is counted per scenario."""

    def __init__(self, prices, penalty=None, fail=None, per_scenario_spend=0.01):
        self.prices, self.penalty, self.fail, self.per = prices, penalty or {}, fail or set(), per_scenario_spend
        self.spent_usd, self.calls = 0.0, []

    def spent(self):
        return self.spent_usd

    async def __call__(self, a, scenarios, stage, fresh=False):
        self.calls.append((dict(a), stage, len(scenarios)))
        self.spent_usd += self.per * len(scenarios)
        failed = len(scenarios) if any((s, a[s]) in self.fail for s in STEPS) else 0
        q = 0.5 + DRAFT_BONUS.get(a["draft"], 0.0) - sum(self.penalty.get((s, a[s]), 0.0) for s in STEPS)
        step_cost = {s: self.prices[a[s]] * WEIGHT[s] * 0.001 for s in STEPS}
        return Outcome(quality=q, accuracy=q, hallucination_rate=0.0, cost_per_answer=sum(step_cost.values()),
                       p50_ms=100, p95_ms=200, n=len(scenarios), failed=failed, step_cost=step_cost,
                       per_scenario={r["id"]: q for r in scenarios}, cache_hit_rate=0.5)


def searcher(syn, bar=0.78, budget=50.0, test=None, validate_test=True, prices=None, **kw):
    prices = prices or syn.prices
    return Searcher(steps=STEPS, prices=prices, evaluate=syn, dev=rows(), test=test if test is not None else rows(4),
                    min_quality=bar, budget_usd=budget, spent=syn.spent, validate_test=validate_test, log=lambda *_: None, **kw)


PRICES = {"A": 1.0, "B": 2.0, "C": 4.0}


async def test_finds_the_cheapest_assignment_that_meets_the_bar_with_far_fewer_evaluations_than_the_grid():
    syn = Synthetic(PRICES)
    res = await searcher(syn).search()
    assert res.best.assignment == {"analyze": "A", "select": "A", "draft": "C", "verify": "A"}   # only draft needs the strong model
    assert not res.below_bar and res.best.dev.quality >= 0.78
    assert res.best.dev.cost_per_answer < res.anchor.dev.cost_per_answer
    assert res.grid_size == 81 and res.evaluations <= 0.3 * res.grid_size
    assert res.test is not None


async def test_when_nothing_meets_the_bar_it_says_so_and_returns_the_best_quality_found():
    res = await searcher(Synthetic(PRICES), bar=0.99).search()
    assert res.below_bar
    assert res.best.assignment["draft"] == "C" and res.best.dev.quality == pytest.approx(0.8)


async def test_the_search_never_spends_more_than_the_budget_and_reports_exhaustion():
    syn = Synthetic(PRICES)
    res = await searcher(syn, budget=0.40).search()
    assert syn.spent_usd <= 0.40
    assert res.budget_exhausted and res.best is not None
    assert any(r["decision"] == "skipped_budget" for r in res.rows)


async def test_a_budget_too_small_for_one_evaluation_is_an_error_not_a_silent_run():
    syn = Synthetic(PRICES)
    with pytest.raises(OptimizerError):
        await searcher(syn, budget=0.05).search()
    assert syn.spent_usd == 0


async def test_a_model_that_fails_the_screen_is_dropped_and_cheaper_ones_are_not_tried():
    syn = Synthetic(PRICES, penalty={("analyze", "B"): 0.4, ("analyze", "A"): 0.4})
    res = await searcher(syn).search()
    assert res.best.assignment["analyze"] == "C"
    analyze_rows = [r for r in res.rows if r["analyze_model"] == "B" and r["select_model"] == "C" and r["verify_model"] == "C"]
    assert [r["decision"] for r in analyze_rows] == ["dropped"] and analyze_rows[0]["stage"] == "screen"
    assert not any(c[0]["analyze"] == "A" and c[0]["select"] == "C" and c[0]["verify"] == "C" for c in syn.calls)  # A never tried after B failed


async def test_the_anchor_with_failed_scenarios_stops_the_search():
    syn = Synthetic(PRICES, fail={("draft", "A"), ("draft", "B"), ("draft", "C")})
    with pytest.raises(OptimizerError, match="no model could complete the anchor"):
        await searcher(syn).search()


async def test_a_candidate_that_fails_with_quota_errors_is_marked_invalid_and_not_retried():
    syn = Synthetic(PRICES, fail={("select", "A"), ("select", "B")})
    res = await searcher(syn).search()
    assert res.best.assignment["select"] == "C"
    invalid = [r for r in res.rows if r["decision"] == "invalid"]
    assert invalid and len({(r["select_model"]) for r in invalid}) == len(invalid)    # each failing model once
    assert not res.below_bar


async def test_no_assignment_is_evaluated_twice_at_the_same_stage():
    syn = Synthetic(PRICES)
    await searcher(syn).search()
    keys = [(tuple(sorted(a.items())), stage) for a, stage, _ in syn.calls]
    assert len(keys) == len(set(keys))


async def test_borderline_winner_is_rerun_once_and_averaged():
    syn = Synthetic(PRICES)
    res = await searcher(syn, bar=0.795).search()       # best quality 0.80 is within 0.02 of the bar
    assert any(stage == "rerun" for _, stage, _ in syn.calls) and any("borderline" in n for n in res.notes)


async def test_works_with_any_set_of_models_without_code_changes():
    six = {f"M{i}": float(i + 1) for i in range(6)}
    DRAFT_BONUS.update({m: 0.05 * i for i, m in enumerate(six)})
    try:
        res = await searcher(Synthetic(six), bar=0.7, prices=six).search()
        assert res.grid_size == 6 ** 4 and res.evaluations < 0.1 * res.grid_size
        assert res.best.dev.quality >= 0.7 and res.best.assignment["analyze"] == "M0"
    finally:
        for m in six:
            DRAFT_BONUS.pop(m, None)


def test_stratified_subset_spreads_over_categories_and_is_repeatable():
    sub = stratified_subset(rows(12), 6)
    assert len(sub) == 6 and {r["category"] for r in sub} == {"plan", "not_allowed", "amended", "open_question"}
    assert [r["id"] for r in sub] == [r["id"] for r in stratified_subset(list(reversed(rows(12))), 6)]


def test_better_prefers_meeting_the_bar_then_price_and_below_the_bar_quality():
    def c(q, cost):
        return Candidate({}, Outcome(q, q, 0, cost, 1, 1, 10))
    assert better(c(0.8, 5), c(0.7, 1), 0.78)                 # feasible beats cheaper-but-below
    assert better(c(0.8, 1), c(0.9, 5), 0.78)                 # both feasible: cheaper wins
    assert not better(c(0.9, 1.0), c(0.8, 1.0), 0.78)         # same price: no change
    assert better(c(0.6, 5), c(0.5, 1), 0.78)                 # below the bar: higher quality wins
    assert not better(c(0.51, 5), c(0.5, 1), 0.78)            # a gain under the noise margin does not win


async def test_outputs_are_loadable_by_the_service_and_the_csv_has_one_row_per_evaluation(tmp_path, build):
    syn = Synthetic(PRICES)
    res = await searcher(syn).search()
    sel, out = tmp_path / "selected.yaml", tmp_path / "optimize.csv"
    write_selected(sel, STEPS, res, 0.78, "abc123")
    write_csv(out, STEPS, res.rows)
    doc = yaml.safe_load(sel.read_text())
    assert doc["steps"]["draft"]["model"] == "C" and doc["min_quality"] == 0.78 and doc["models_config_hash"] == "abc123"
    assert doc["baseline_cost_per_answer"] > doc["cost_per_answer"] and doc["below_bar"] is False and doc["test_quality"] is not None
    got = list(csv.DictReader(out.open()))
    assert len(got) >= res.evaluations - 1 and {"combo_id", "analyze_model", "draft_model", "stage", "decision", "cache_hit_rate"} <= set(got[0])
    assert any(r["decision"] == "best" for r in got)
    # the service's own loader accepts the file
    from planner.pipeline import load_step_models
    gw, _ = build([make_cfg(m) for m in "ABC"])
    sm = load_step_models(gw, STEPS, sel)
    assert sm["draft"].model == "C" and sm["analyze"].model == "A"


async def test_preflight_excludes_dead_models_and_ones_with_a_daily_cap_too_small(build, fake):
    models = [make_cfg("good"), make_cfg("dead"), make_cfg("tiny", rpd=5)]
    gw, _ = build(models)
    fake.set("good", reply='{"ok": true}')
    fake.set("dead", always="401")
    ok, excluded = await preflight(gw, ["good", "dead", "tiny"], min_daily_calls=24, log=lambda *_: None)
    assert ok == ["good"] and set(excluded) == {"dead", "tiny"} and "daily cap" in excluded["tiny"]


async def test_below_the_bar_a_cheaper_model_that_scores_higher_is_found():
    """Price is only a proxy for capability. If the strongest-by-price model is not the best, the climb must still find the better one."""
    saved = dict(DRAFT_BONUS)
    DRAFT_BONUS.update({"A": 0.30, "B": 0.10, "C": 0.0})      # the cheapest model drafts best
    try:
        res = await searcher(Synthetic(PRICES), bar=0.99).search()
    finally:
        DRAFT_BONUS.update(saved)
    assert res.below_bar and res.best.assignment["draft"] == "A" and res.best.dev.quality == pytest.approx(0.8)


async def test_below_the_bar_an_equal_priced_model_is_tried_too():
    prices = {"P": 1.0, "Q": 1.0}            # same price: strictly-cheaper-only would never try the other one
    saved = dict(DRAFT_BONUS)
    DRAFT_BONUS.update({"P": 0.0, "Q": 0.3})
    try:
        res = await searcher(Synthetic(prices), bar=0.99, prices=prices).search()
    finally:
        DRAFT_BONUS.update(saved)
    assert res.best.assignment["draft"] == "Q" and res.below_bar


async def test_the_anchor_falls_back_to_the_next_strongest_model_when_one_cannot_finish():
    syn = Synthetic(PRICES, fail={("analyze", "C")})         # C hits a quota wall; B can finish
    res = await searcher(syn, bar=0.5).search()
    assert res.anchor.assignment == {s: "B" for s in STEPS}
    assert any("could not finish the anchor" in n for n in res.notes)
    assert all(a[s] != "C" for a, _, _ in syn.calls[1:] for s in STEPS)      # the dead model is never retried


async def test_fallbacks_are_the_models_close_to_the_best_even_when_the_bar_is_unreachable():
    res = await searcher(Synthetic(PRICES), bar=0.99).search()       # unreachable bar
    # models other than the chosen one that scored within the margin of the best on that step
    assert res.fallbacks["analyze"] and set(res.fallbacks["analyze"]) <= {"A", "B", "C"} - {res.best.assignment["analyze"]}


async def test_pass_two_does_not_repeat_evaluations_already_done_against_the_same_best():
    syn = Synthetic(PRICES)
    await searcher(syn, max_passes=3).search()
    screens = [(tuple(sorted(a.items())), stage) for a, stage, _ in syn.calls if stage == "screen"]
    assert len(screens) == len(set(screens))


def test_replacing_models_yaml_falls_back_cleanly_for_both_service_and_judge(tmp_path, build):
    """MUST 1: When models.yaml is replaced with brand-new models, neither stale selected.yaml nor app.yaml judge_model stops startup."""
    from planner.evaluation import resolve_judge
    from planner.pipeline import load_step_models

    stale_sel = tmp_path / "selected.yaml"
    stale_sel.write_text(yaml.safe_dump({
        "steps": {s: {"model": "gemini-3.5-lite", "fallbacks": ["gemini-3.1-lite"]} for s in STEPS}
    }))
    gw, _ = build([make_cfg("nubra-small", price=(0.15, 0.60)), make_cfg("nubra-strong", price=(3.0, 15.0))])
    step_models = load_step_models(gw, STEPS, stale_sel)
    assert all(sm.model == "nubra-strong" for sm in step_models.values())

    judge_id, chain, auto = resolve_judge(gw, {"judge_model": "gpt-oss-120b", "judge_fallbacks": ["gemini-3.5-lite"]})
    assert judge_id == "nubra-strong" and auto is True and chain[0] == "nubra-strong"


async def test_amain_runs_end_to_end_when_models_yaml_is_replaced_with_section_4_1_models(tmp_path, monkeypatch):
    """MUST 1 + MUST 2: Replacing models.yaml with Section 4.1 OpenAI + Anthropic models lets optimize finish cleanly."""
    import argparse
    import json
    import re
    from pathlib import Path
    import httpx as hx
    import planner.api as api_mod
    import planner.evaluation as eval_mod
    import planner.optimize as opt_mod
    from planner.fake_provider import FakeProvider

    new_models = tmp_path / "nubra_models.yaml"
    new_models.write_text("""
models:
  - id: small-fast
    api: openai
    base_url: http://fake/v1
    api_key_env: SMALL_FAST_KEY
    model: o4-mini
    price_per_million_tokens: {input: 0.15, output: 0.60}
    limits: {requests_per_minute: 600, tokens_per_minute: 2000000}
  - id: claude-strong
    api: anthropic
    base_url: http://fake/v1
    api_key_env: CLAUDE_KEY
    model: claude-sonnet-4-20250514
    price_per_million_tokens: {input: 3.00, output: 15.00}
    limits: {requests_per_minute: 600, tokens_per_minute: 2000000}
""")
    monkeypatch.setenv("MODELS_CONFIG", str(new_models))
    monkeypatch.setenv("SMALL_FAST_KEY", "k1")
    monkeypatch.setenv("CLAUDE_KEY", "k2")

    fp = FakeProvider()

    def reply_fn(body):
        if "system" in body:
            sys_txt, usr_txt = body["system"], body["messages"][0]["content"]
        else:
            sys_txt, usr_txt = body["messages"][0]["content"], body["messages"][1]["content"]
        if "[step: analyze]" in sys_txt:
            return json.dumps({"actors": ["broker"], "activities": ["api"], "sub_questions": ["q"], "search_queries": ["API"]})
        if "[step: extract]" in sys_txt:
            chunks = re.findall(r"\[CHUNK (\S+?)\][^\n]*\n(.*?)(?=\n\n\[CHUNK|\Z)", usr_txt, re.S)
            return json.dumps({"facts": [{"chunk_id": cid, "fact": "Rule", "quote": " ".join(t.split()[:14])} for cid, t in chunks[:2]]})
        if "[step: draft]" in sys_txt:
            fids = re.findall(r"^(F\d+) ", usr_txt, re.M)[:2]
            return json.dumps({"plan": [{"step": "Do X", "why": "Doc rule", "facts": fids}],
                               "not_allowed": [], "open_questions": [{"question": "Open?", "why_unclear": "Not settled"}]})
        if "[step: verify]" in sys_txt or "[step: judge_support]" in sys_txt:
            n = len(re.findall(r"^Item \d+", usr_txt, re.M))
            return json.dumps({"verdicts": [{"i": i, "verdict": "supported"} for i in range(n)]})
        if "[step: judge_coverage]" in sys_txt:
            kids = re.findall(r"^- (\S+?):", usr_txt, re.M)
            return json.dumps({"results": [{"id": k, "covered": True, "items": ["P1"]} for k in kids]})
        return "ok"

    for mid in ("o4-mini", "claude-sonnet-4-20250514"):
        fp.set(mid, reply_fn=reply_fn, in_tokens=120, out_tokens=60)

    real_build = api_mod.build_state

    def patched_build():
        st = real_build()
        st.gateway.http = hx.AsyncClient(transport=hx.ASGITransport(app=fp.app))
        st.pipeline.cfg.rerank = False
        return st

    monkeypatch.setattr(api_mod, "build_state", patched_build)
    monkeypatch.setattr(opt_mod, "ROOT", tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "reports").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "config" / "app.yaml").write_text((opt_mod.__file__ and Path(__file__).resolve().parent.parent / "config" / "app.yaml").read_text(encoding="utf-8"))
    # Symlink/copy minimal scenarios & documents ref via real ROOT
    real_root = Path(__file__).resolve().parent.parent
    scn_lines = (real_root / "eval" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines()
    # Pick 4 dev (1 per category) + 2 test scenarios for a fast end-to-end check
    seen_cats, sub = set(), []
    for line in scn_lines:
        r = json.loads(line)
        if r["split"] == "dev" and r["category"] not in seen_cats:
            seen_cats.add(r["category"])
            sub.append(line)
    for line in scn_lines:
        r = json.loads(line)
        if r["split"] == "test" and len(sub) < 6:
            sub.append(line)
    scn_file = tmp_path / "scenarios.jsonl"
    scn_file.write_text("\n".join(sub), encoding="utf-8")
    monkeypatch.setattr("planner.evaluation.CACHE_DIR", tmp_path / "cache")
    real_validate = eval_mod.validate_scenarios
    monkeypatch.setattr(eval_mod, "validate_scenarios", lambda rows, _: real_validate(rows, real_root / "data" / "documents"))

    args = argparse.Namespace(eval=str(scn_file), min_quality=0.0, budget_usd=5.0, max_passes=1, concurrency=2,
                              limit=0, models=[], exclude_models=[], allow_judge_model=False, skip_test=False)
    code = await opt_mod.amain(args)
    assert code == 0
    sel = yaml.safe_load((tmp_path / "config" / "selected.yaml").read_text(encoding="utf-8"))
    assert set(sel["steps"]) == {"analyze", "extract", "draft", "verify"}
    assert all(sel["steps"][s]["model"] in ("small-fast", "claude-strong") for s in sel["steps"])
    csv_rows = list(csv.DictReader((tmp_path / "reports" / "optimize.csv").open(encoding="utf-8")))
    assert len(csv_rows) >= 2 and any(r["decision"] == "best" for r in csv_rows)
