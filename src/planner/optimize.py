"""Model-selection optimizer: the cheapest model-per-step assignment that meets a quality bar, within a budget.

    python -m planner.optimize --eval eval/scenarios.jsonl --min-quality 0.8 --budget-usd 5

How it searches (SPEC 5.2). The full grid is (models ** steps) combinations, far too many to evaluate, so:
  1. Preflight: ping each configured model; drop the dead ones and those whose daily request cap is too small.
  2. Anchor: evaluate the all-strongest assignment on the dev split. If even that is below the bar, say so.
  3. Step cache: an LLM step's reply is cached on (step, model, input), so changing only the draft model re-uses the
     analyze and select replies; the cached steps' cost is replayed so cost-per-answer stays honest.
  4. Coordinate descent, costliest step first: for one step at a time, try the next-cheaper models. A candidate is first
     screened on a small stratified subset; only survivors get a full dev evaluation. If a model fails the screen, the
     cheaper ones for that step are skipped (assumption: quality does not rise as price falls). If the bar is not met,
     the search climbs instead: it also tries pricier models for a step and keeps the one that raises quality.
  5. Budget guard: answers and judge calls are billed to two ledgers whose caps sum to --budget-usd; an evaluation that
     the observed per-scenario spend says cannot finish is not started.
  6. The winner is re-run on the test split (unless --skip-test) and reported next to its dev score.
Outputs: config/selected.yaml (read by the service at start-up) and reports/optimize.csv (one row per evaluation).
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import csv
import hashlib
import itertools
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable

import yaml

from .config import ROOT

SCREEN_N = 6          # scenarios in the screening subset
MARGIN = 0.05         # a cheaper candidate may score this far below the current best on the screen and still be tried in full
CLIMB_EPS = 0.02      # below the bar, a candidate must beat the best by this much to replace it
NOISE_BAND = 0.02     # a winner this close to the bar is re-run once before the decision
DEFAULT_EST_PER_ANSWER = 0.02   # USD per answer assumed before anything has been measured (override: OPTIMIZE_EST_PER_ANSWER_USD)
BUDGET_SAFETY = 1.3   # an evaluation must fit in the remaining budget with this much headroom


# ------------------------------------------------------------------ data

def _ms(x: float):
    """Latency for the CSV; an evaluation where every scenario failed has no latency (NaN), shown as blank."""
    return int(x) if x == x and x not in (float('inf'), float('-inf')) else ""


@dataclass
class Outcome:
    """What one evaluation of one assignment measured."""
    quality: float
    accuracy: float
    hallucination_rate: float
    cost_per_answer: float          # full cost of an answer, cached steps included
    p50_ms: float
    p95_ms: float
    n: int
    failed: int = 0                 # scenarios that errored (quota, provider): the evaluation is then not comparable
    spend_usd: float = 0.0          # money actually spent by this evaluation (answers + judge); cache hits cost nothing
    cache_hit_rate: float = 0.0
    step_cost: dict[str, float] = field(default_factory=dict)   # mean cost per step per answer
    per_scenario: dict[str, float] = field(default_factory=dict)  # scenario id -> quality


Evaluate = Callable[[dict, list, str, bool], Awaitable[Outcome]]   # (assignment, scenarios, stage, fresh) -> Outcome


@dataclass
class Candidate:
    assignment: dict[str, str]
    dev: Outcome

    def feasible(self, bar: float) -> bool:
        return self.dev.quality >= bar


@dataclass
class SearchResult:
    best: Candidate
    anchor: Candidate
    test: Outcome | None
    rows: list[dict]
    below_bar: bool
    budget_exhausted: bool
    grid_size: int
    evaluations: int
    spend_usd: float
    fallbacks: dict[str, list[str]]
    notes: list[str] = field(default_factory=list)


class OptimizerError(Exception):
    pass


def better(a: Candidate, b: Candidate, bar: float) -> bool:
    """Is `a` a better assignment than `b`? Meeting the bar comes first, then price; below the bar, quality."""
    fa, fb = a.feasible(bar), b.feasible(bar)
    if fa != fb:
        return fa
    if fa:
        return a.dev.cost_per_answer < b.dev.cost_per_answer * 0.99   # at least 1% cheaper, so noise in cost cannot flip it
    if abs(a.dev.quality - b.dev.quality) >= CLIMB_EPS:
        return a.dev.quality > b.dev.quality
    return a.dev.cost_per_answer < b.dev.cost_per_answer * 0.99


def stratified_subset(rows: list[dict], n: int) -> list[dict]:
    """n scenarios spread over the categories, in a fixed order (so a screen is repeatable)."""
    by_cat: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: r["id"]):
        by_cat.setdefault(r["category"], []).append(r)
    out: list[dict] = []
    for group in itertools.zip_longest(*by_cat.values()):
        out += [r for r in group if r is not None]
    return out[:n]


# ------------------------------------------------------------------ the search

class Searcher:
    def __init__(self, *, steps: list[str], prices: dict[str, float], evaluate: Evaluate, dev: list[dict],
                 test: list[dict], min_quality: float, budget_usd: float, spent: Callable[[], float],
                 screen_n: int = SCREEN_N, max_passes: int = 2, validate_test: bool = True, log=print):
        if not prices:
            raise OptimizerError("no usable models")
        self.steps, self.prices, self.evaluate = steps, prices, evaluate
        self.dev, self.test, self.bar = dev, test, min_quality
        self.budget, self.spent = budget_usd, spent
        self.screen = stratified_subset(dev, screen_n)
        self.max_passes, self.validate_test, self.log = max_passes, validate_test, log
        self.models = sorted(prices, key=lambda m: (prices[m], m))     # cheapest first; price is the capability proxy
        self.rows: list[dict] = []
        self.evaluations = 0
        self.scenarios_run = 0
        self.exhausted = False
        self.seen: dict[tuple, Outcome] = {}                  # (assignment, stage) -> outcome, never evaluate twice
        self.quality_of: dict[str, dict[str, float]] = {s: {} for s in steps}   # step -> model -> best quality seen with it
        self.dead: set[str] = set()                           # models that failed with quota/provider errors during the run
        self.notes: list[str] = []
        self.last_row: dict | None = None     # the CSV row of the evaluation just run (None if it was a repeat)

    def _decide(self, decision: str) -> None:
        if self.last_row is not None:
            self.last_row["decision"] = decision

    # -- helpers
    def _combo_id(self, a: dict) -> str:
        return hashlib.sha1(json.dumps([a[s] for s in self.steps]).encode()).hexdigest()[:8]

    def _affordable(self, n_scenarios: int, a: dict | None = None) -> bool:
        per = self.spent() / self.scenarios_run if self.scenarios_run else float(os.environ.get("OPTIMIZE_EST_PER_ANSWER_USD", DEFAULT_EST_PER_ANSWER))
        if a is not None:
            screen_key = (tuple(a[s] for s in self.steps), "screen", False)
            if (so := self.seen.get(screen_key)) is not None and so.n > 0 and so.spend_usd > 0:
                per = so.spend_usd / so.n
        need = max(per, 0.0005) * n_scenarios * BUDGET_SAFETY
        return self.spent() + need <= self.budget

    async def _run(self, a: dict, rows: list[dict], stage: str, fresh: bool = False) -> Outcome | None:
        key = (tuple(a[s] for s in self.steps), stage, fresh)
        self.last_row = None
        if key in self.seen:
            return self.seen[key]
        if not self._affordable(len(rows), a):
            self.exhausted = True
            self.rows.append(self._row(a, stage, len(rows), None, "skipped_budget"))
            self.log(f"  [budget] not starting {stage} evaluation of {self._combo_id(a)}: {self.spent():.4f} of {self.budget} spent")
            return None
        before = self.spent()
        out = await self.evaluate(a, rows, stage, fresh)
        out.spend_usd = out.spend_usd or max(0.0, self.spent() - before)
        self.evaluations += 1
        self.scenarios_run += len(rows)
        self.seen[key] = out
        self.rows.append(self._row(a, stage, len(rows), out, "invalid" if out.failed else "evaluated"))
        self.last_row = self.rows[-1]
        if out.failed:
            self.log(f"  [invalid] {stage} {a}: {out.failed} of {out.n} scenarios failed (quota or provider error)")
            return out
        for s in self.steps:
            self.quality_of[s][a[s]] = max(self.quality_of[s].get(a[s], 0.0), out.quality)
        return out

    def _row(self, a: dict, stage: str, n: int, o: Outcome | None, decision: str) -> dict:
        row = {"combo_id": self._combo_id(a), **{f"{s}_model": a[s] for s in self.steps}, "stage": stage, "n_scenarios": n}
        if o is not None:
            row.update(accuracy=round(o.accuracy, 4), hallucination_rate=round(o.hallucination_rate, 4),
                       quality=round(o.quality, 4), cost_per_answer=round(o.cost_per_answer, 6), p50_ms=_ms(o.p50_ms),
                       p95_ms=_ms(o.p95_ms), search_cost_usd=round(o.spend_usd, 6), cache_hit_rate=round(o.cache_hit_rate, 3))
        else:
            row.update(accuracy="", hallucination_rate="", quality="", cost_per_answer="", p50_ms="", p95_ms="",
                       search_cost_usd=0, cache_hit_rate="")
        row["decision"] = decision
        return row

    def _screen_reference(self, best: Candidate) -> float:
        ids = [r["id"] for r in self.screen]
        vals = [best.dev.per_scenario[i] for i in ids if i in best.dev.per_scenario]
        return sum(vals) / len(vals) if vals else best.dev.quality

    # -- the search
    async def search(self) -> SearchResult:
        anchor = None
        for strongest in reversed(self.models[-3:]):          # the strongest model that can finish the evaluation
            anchor_a = {s: strongest for s in self.steps}
            self.log(f"anchor: every step on {strongest}")
            out = await self._run(anchor_a, self.dev, "full")
            if out is None:
                raise OptimizerError("the budget is too small for even one full evaluation")
            if out.failed:
                self.dead.add(strongest)
                self.notes.append(f"{strongest} could not finish the anchor evaluation ({out.failed} of {out.n} scenarios failed: quota or provider errors); trying the next strongest")
                continue
            anchor = best = Candidate(anchor_a, out)
            self._decide("anchor")
            break
        if anchor is None:
            raise OptimizerError("no model could complete the anchor evaluation (quota or provider errors): "
                                 "results would not be comparable; fix the quota problem and rerun")
        self.models = [m for m in self.models if m not in self.dead] or self.models
        self.log(f"  anchor quality {out.quality:.3f}, cost/answer {out.cost_per_answer:.5f}, bar {self.bar}")

        order = sorted(self.steps, key=lambda s: -out.step_cost.get(s, 0.0))   # costliest step first
        for _ in range(self.max_passes):
            improved = False
            for step in order:
                if self.exhausted:
                    break
                cur = best.assignment[step]
                feasible_now = best.feasible(self.bar)
                # nearest-below first. Below the bar, equal-priced models are tried too: price is only a proxy for quality
                cheaper = [m for m in reversed(self.models) if m != cur and
                           (self.prices[m] < self.prices[cur] or (not feasible_now and self.prices[m] == self.prices[cur]))]
                pricier = [m for m in self.models if self.prices[m] > self.prices[cur]]
                cands = cheaper + ([] if feasible_now else pricier)
                skip_cheaper = False
                for m in cands:
                    if self.exhausted:
                        break
                    if m in self.dead or (m in cheaper and skip_cheaper):
                        continue
                    is_cheaper = m in cheaper
                    a = {**best.assignment, step: m}
                    if (tuple(a[x] for x in self.steps), "screen", False) in self.seen:
                        continue      # already tried against this same best: nothing new to learn
                    so = await self._run(a, self.screen, "screen")
                    if so is None:
                        break
                    if so.failed:
                        self.dead.add(m)
                        continue
                    ref = self._screen_reference(best)
                    promote = so.quality >= ref - MARGIN if is_cheaper else so.quality > ref
                    if not promote:
                        self._decide("dropped")
                        if is_cheaper and best.feasible(self.bar):
                            skip_cheaper = True      # cheaper models for this step are not tried (monotonic assumption);
                                                     # only while the bar is met: below it price is no guide to quality
                        continue
                    self._decide("screened")
                    fo = await self._run(a, self.dev, "full")
                    if fo is None:
                        break
                    if fo.failed:
                        self.dead.add(m)
                        continue
                    cand = Candidate(a, fo)
                    if better(cand, best, self.bar):
                        best, improved = cand, True
                        self._decide("kept")
                        self.log(f"  {step} -> {m}: quality {fo.quality:.3f}, cost {fo.cost_per_answer:.5f}  (kept)")
                    else:
                        self._decide("dropped")
                        self.log(f"  {step} -> {m}: quality {fo.quality:.3f}, cost {fo.cost_per_answer:.5f}  (dropped)")
                        if is_cheaper and fo.quality < self.bar and best.feasible(self.bar):
                            skip_cheaper = True
            if not improved or self.exhausted:
                break

        # a winner close to the bar is re-run once with the caches bypassed: single runs are noisy
        if abs(best.dev.quality - self.bar) <= NOISE_BAND and not self.exhausted:
            again = await self._run(best.assignment, self.dev, "rerun", fresh=True)
            if again is not None and not again.failed:
                avg = (best.dev.quality + again.quality) / 2
                self.notes.append(f"borderline: quality {best.dev.quality:.3f} then {again.quality:.3f} on a fresh run; using {avg:.3f}")
                best = Candidate(best.assignment, _with_quality(best.dev, avg))
                self._decide("rerun")

        test = None
        if self.validate_test and self.test and not self.exhausted:
            test = await self._run(best.assignment, self.test, "test")
            if test is not None:
                self._decide("validation")
                if test.failed:
                    self.notes.append(f"test validation had {test.failed} failed scenarios; test_quality not reported")
                    test = None
        for r in self.rows:
            if r["combo_id"] == self._combo_id(best.assignment) and r["stage"] == "full" and r["decision"] in ("kept", "anchor", "evaluated"):
                r["decision"] = "best"

        fallbacks = {s: sorted((m for m, q in self.quality_of[s].items()
                                if m != best.assignment[s] and q >= min(self.bar, best.dev.quality) - MARGIN
                                and m not in self.dead),
                               key=lambda m: (self.prices[m], m)) for s in self.steps}
        return SearchResult(best, anchor, test, self.rows, not best.feasible(self.bar), self.exhausted,
                            len(self.models) ** len(self.steps), self.evaluations, self.spent(), fallbacks, self.notes)


def _with_quality(o: Outcome, q: float) -> Outcome:
    n = copy.copy(o)
    n.quality = q
    return n


# ------------------------------------------------------------------ preflight

async def preflight(gateway, model_ids: list[str], min_daily_calls: int, log=print) -> tuple[list[str], dict[str, str]]:
    """Ping each model with a tiny request. Returns (usable ids, {excluded id: reason})."""
    ok: list[str] = []
    excluded: dict[str, str] = {}
    for mid in model_ids:
        cfg = gateway.models[mid]
        if cfg.rpd is not None and cfg.rpd < min_daily_calls:
            excluded[mid] = f"daily cap {cfg.rpd} requests is below the {min_daily_calls} the search needs"
            continue
        try:
            req = gateway.ledger.open_request()
            await gateway.complete(step="preflight", chain=[mid], system="Reply with the single word: ok",
                                   user="ok", max_tokens=300, temperature=0.0, request=req)   # reasoning models spend tokens thinking first
            ok.append(mid)
        except Exception as e:  # noqa: BLE001 - any failure (auth, quota, timeout) means the model is unusable now
            excluded[mid] = f"{type(e).__name__}: {str(e)[:120]}"
    for mid, why in excluded.items():
        log(f"  excluded {mid}: {why}")
    return ok, excluded


# ------------------------------------------------------------------ outputs

CSV_FIXED_TAIL = ["stage", "n_scenarios", "accuracy", "hallucination_rate", "quality", "cost_per_answer", "p50_ms",
                  "p95_ms", "search_cost_usd", "cache_hit_rate", "decision"]


def write_csv(path: Path, steps: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["combo_id"] + [f"{s}_model" for s in steps] + CSV_FIXED_TAIL
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def models_config_hash(path: Path | None = None) -> str:
    p = Path(path or os.environ.get("MODELS_CONFIG") or ROOT / "config" / "models.yaml")
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else ""


def write_selected(path: Path, steps: list[str], res: SearchResult, bar: float, cfg_hash: str) -> None:
    doc = {
        "steps": {s: {"model": res.best.assignment[s], "fallbacks": res.fallbacks.get(s, [])} for s in steps},
        "min_quality": bar,
        "dev_quality": round(res.best.dev.quality, 4),
        "test_quality": round(res.test.quality, 4) if res.test else None,
        "cost_per_answer": round(res.best.dev.cost_per_answer, 6),
        "baseline_cost_per_answer": round(res.anchor.dev.cost_per_answer, 6),
        "below_bar": res.below_bar,
        "budget_exhausted": res.budget_exhausted,
        "search_spend_usd": round(res.spend_usd, 4),
        "evaluations": res.evaluations,
        "grid_size": res.grid_size,
        "models_config_hash": cfg_hash,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Written by `python -m planner.optimize`. The service reads `steps`; the rest is the evidence.\n"
                    + yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


# ------------------------------------------------------------------ real evaluation

class RealEvaluate:
    """Runs the pipeline and the judge for an assignment. Shares the gateway, retriever and reranker between runs."""

    def __init__(self, base_pipeline, judge_chain: list[str], answer_ledger, judge_ledger, step_cache, concurrency: int = 3):
        self.base, self.judge_chain = base_pipeline, judge_chain
        self.answer_ledger, self.judge_ledger = answer_ledger, judge_ledger
        self.step_cache, self.concurrency = step_cache, concurrency

    def spent(self) -> float:
        if self.answer_ledger is self.judge_ledger:
            return self.answer_ledger.spent / 1_000_000
        return (self.answer_ledger.spent + self.judge_ledger.spent) / 1_000_000

    async def __call__(self, assignment: dict, rows: list[dict], stage: str, fresh: bool = False) -> Outcome:
        import numpy as np

        from .evaluation import Evaluator, aggregate
        from .pipeline import StepModel
        pipe = copy.copy(self.base)
        pipe.step_models = {s: StepModel(m) for s, m in assignment.items()}
        pipe.step_cache = None if fresh else self.step_cache
        ev = Evaluator(pipe, self.judge_chain, self.judge_ledger, use_cache=not fresh)
        before = self.spent()
        results = await ev.run(rows, self.concurrency, progress=lambda *_: None)
        agg = aggregate(results)
        ok = [r for r in results if r["score"]]
        costs = [sum(r["trace"].get("step_cost", {}).values()) or r["cost_usd"] for r in ok]
        lat = [sum(r["trace"].get("step_ms", {}).values()) or r["latency_ms"] for r in ok]
        hits = sum(r["trace"].get("cache_hits", 0) for r in ok)
        miss = sum(r["trace"].get("cache_misses", 0) for r in ok)
        steps = {}
        for r in ok:
            for s, c in r["trace"].get("step_cost", {}).items():
                steps[s] = steps.get(s, 0.0) + c / len(ok)
        nan = float("nan")
        return Outcome(
            quality=agg["quality"] if ok else 0.0, accuracy=agg["accuracy"], hallucination_rate=agg["hallucination_rate"],
            cost_per_answer=float(np.mean(costs)) if costs else nan,
            p50_ms=float(np.percentile(lat, 50)) if lat else nan, p95_ms=float(np.percentile(lat, 95)) if lat else nan,
            n=len(rows), failed=agg["failed"], spend_usd=self.spent() - before,
            cache_hit_rate=hits / (hits + miss) if hits + miss else 0.0, step_cost=steps,
            per_scenario={r["id"]: r["score"]["quality"] for r in ok})


# ------------------------------------------------------------------ command line

async def amain(a: argparse.Namespace) -> int:
    from .api import build_state
    from .cost import Ledger
    from .evaluation import DiskCache, load_scenarios, resolve_judge, validate_scenarios

    scen_path = Path(a.eval)
    if not scen_path.exists() and (ROOT / a.eval).exists():
        scen_path = ROOT / a.eval
    all_rows = load_scenarios(scen_path)
    problems = validate_scenarios(all_rows, ROOT / "data" / "documents")
    if problems:
        print("scenario file problems:\n  " + "\n  ".join(problems))
        return 1
    dev, test = load_scenarios(scen_path, "dev"), load_scenarios(scen_path, "test")
    if a.limit:
        dev = dev[:a.limit]

    st = build_state()
    gw = st.gateway
    gw.settings.rate_fallback_wait_s = gw.settings.rate_wait_max_s = 150
    gw.strict_chain = True      # measure the assigned model, never a stand-in
    per_req_cap = max(st.settings.max_cost_per_request_usd, a.budget_usd)
    search_ledger = Ledger(a.budget_usd, per_req_cap)
    gw.ledger = search_ledger
    cfg = st.pipeline.cfg
    ev_cfg = yaml.safe_load((ROOT / "config" / "app.yaml").read_text(encoding="utf-8")).get("eval", {}) or {}

    print(f"optimize: {len(cfg.steps)} steps {cfg.steps}; bar {a.min_quality}; budget ${a.budget_usd}; "
          f"dev {len(dev)} scenarios, test {len(test)}")
    print("preflight:")
    min_calls = len(cfg.steps) * SCREEN_N
    unknown = [m for m in [*a.models, *a.exclude_models] if m not in gw.models]
    if unknown:
        print(f"unknown model ids: {unknown}")
        return 1
    pool = [m for m in gw.models if (not a.models or m in a.models) and m not in a.exclude_models]
    cfg_judge = (os.environ.get("JUDGE_MODEL") or ev_cfg.get("judge_model") or "").strip()
    # Exclude a dedicated daily-capped judge from candidates only when >2 models exist and the user didn't replace models.yaml
    separate_judge = (cfg_judge and cfg_judge != "auto" and cfg_judge in pool
                      and gw.models[cfg_judge].rpd is not None and len(pool) > 2 and not a.allow_judge_model)
    if separate_judge:
        pool.remove(cfg_judge)
        print(f"  not a candidate: {cfg_judge} (daily-capped judge; --allow-judge-model to override)")
    usable, _ = await preflight(gw, pool, min_calls)
    if not usable:
        print("no usable model")
        await gw.aclose()
        return 1
    # Verify configured judge if it wasn't already checked in pool; fall back to strongest usable model if unreachable
    judge_pool = list(usable)
    if cfg_judge and cfg_judge != "auto" and cfg_judge in gw.models and cfg_judge not in usable:
        j_ok, _ = await preflight(gw, [cfg_judge], min_calls)
        judge_pool = j_ok + usable
    judge_id, judge_chain, auto_j = resolve_judge(gw, ev_cfg, judge_pool)
    print(f"  usable: {usable}; judge: {judge_id}" + (" (auto-selected)" if auto_j else ""))

    real = RealEvaluate(st.pipeline, judge_chain, search_ledger, search_ledger, DiskCache("steps"), a.concurrency)
    prices = {m: float(gw.models[m].price_sum) for m in usable}
    s = Searcher(steps=cfg.steps, prices=prices, evaluate=real, dev=dev, test=test, min_quality=a.min_quality,
                 budget_usd=a.budget_usd, spent=real.spent, max_passes=a.max_passes, validate_test=not a.skip_test)
    t0 = time.monotonic()
    try:
        res = await s.search()
    except OptimizerError as e:
        print(f"optimize failed: {e}")
        write_csv(ROOT / "reports" / "optimize.csv", cfg.steps, s.rows)
        return 3
    finally:
        await gw.aclose()

    write_csv(ROOT / "reports" / "optimize.csv", cfg.steps, res.rows)
    write_selected(ROOT / "config" / "selected.yaml", cfg.steps, res, a.min_quality, models_config_hash())
    b = res.best
    print(f"\nsearched {res.evaluations} evaluations of a grid of {res.grid_size} combinations "
          f"({100 * res.evaluations / res.grid_size:.1f}%), spent ${res.spend_usd:.4f} of ${a.budget_usd} in {time.monotonic() - t0:.0f}s")
    print(f"best: {b.assignment}")
    print(f"dev quality {b.dev.quality:.3f}" + (f", test quality {res.test.quality:.3f}" if res.test else "")
          + f"; cost per answer ${b.dev.cost_per_answer:.5f} (anchor ${res.anchor.dev.cost_per_answer:.5f})")
    for n in res.notes:
        print("note:", n)
    if res.budget_exhausted:
        print("budget exhausted: the best assignment found so far was written")
    if res.below_bar:
        print(f"BELOW THE BAR: no assignment reached {a.min_quality}; wrote the best one found (below_bar: true)")
        return 2
    return 0


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="optimize", description=__doc__.split("\n\n")[0])
    ap.add_argument("--eval", default=str(ROOT / "eval" / "scenarios.jsonl"))
    ap.add_argument("--min-quality", type=float, default=0.8)
    ap.add_argument("--budget-usd", type=float, default=5.0)
    ap.add_argument("--max-passes", type=int, default=2)
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0, help="use only the first N dev scenarios (for trials)")
    ap.add_argument("--models", type=lambda x: [m for m in x.split(",") if m], default=[],
                    help="comma-separated model ids to search over (default: every configured model)")
    ap.add_argument("--exclude-models", type=lambda x: [m for m in x.split(",") if m], default=[])
    ap.add_argument("--allow-judge-model", action="store_true", help="let the judge model also be a candidate")
    ap.add_argument("--skip-test", action="store_true", help="do not validate on the test split (keeps it untouched)")
    a = ap.parse_args(argv)
    sys.exit(asyncio.run(amain(a)))


if __name__ == "__main__":
    main()
