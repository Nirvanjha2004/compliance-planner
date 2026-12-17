"""Evaluation harness: run scenarios through the pipeline and score them.

Metrics (definitions are also in the README):
  accuracy       per scenario: covered key points / key points. A key point is covered when an independent
                 judge says the answer states it AND (if it has gold citations) the answer cites at least one
                 gold (document, page). Open-question key points only need the judge's yes.
  hallucination  claims = plan steps + not-allowed items in the FINAL answer. A claim is hallucinated when it has
                 no citation, or the independent judge says its quotes do not support it. Reported micro-averaged.
                 `raw_unsupported_rate` additionally counts the claims the pipeline itself dropped before showing the
                 answer (what the model would have said without the safeguards).
  quality        per scenario: accuracy x (1 - hallucination rate of that answer); mean over scenarios (SPEC D4).
  cost, latency  from the request ledger / wall clock; judge calls are billed to a separate ledger.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import statistics
import time
from dataclasses import asdict
from pathlib import Path

from . import prompts as _prompts  # noqa: F401  (imported so its file is part of the signature)
from .config import ROOT, ConfigError
from .cost import Ledger
from .errors import PlannerError
from .gateway import Gateway
from .pipeline import Pipeline, extract_json
from .parsing import doc_number
from .schemas import PlanResponse

log = logging.getLogger("planner")


def resolve_judge(gateway: Gateway, ev_cfg: dict | None = None,
                  usable: list[str] | None = None) -> tuple[str, list[str], bool]:
    """Return `(judge_model_id, judge_chain, auto_selected)`.
    Priority: `JUDGE_MODEL` env var -> `config/app.yaml` `eval.judge_model` (if present in `gateway.models` and not
    'auto') -> strongest configured (or usable) model by price. Never crashes when `models.yaml` is replaced."""
    ev_cfg = ev_cfg or {}
    env_judge = (os.environ.get("JUDGE_MODEL") or "").strip()
    if env_judge:
        if env_judge not in gateway.models:
            raise ConfigError(f"JUDGE_MODEL {env_judge!r} is not a configured model id")
        judge, auto = env_judge, False
    else:
        cfg_judge = (ev_cfg.get("judge_model") or "").strip()
        allowed = set(usable) if usable is not None else set(gateway.models)
        if cfg_judge and cfg_judge != "auto" and cfg_judge in gateway.models and (cfg_judge in allowed or not allowed):
            judge, auto = cfg_judge, False
        else:
            candidates = [gateway.models[m] for m in (usable if usable else list(gateway.models)) if m in gateway.models]
            if not candidates:
                candidates = list(gateway.models.values())
            judge = max(candidates, key=lambda m: m.price_sum).id
            auto = True
            if cfg_judge and cfg_judge != "auto" and cfg_judge not in gateway.models:
                log.warning("eval.judge_model %r is not in models config; auto-selected %r as judge", cfg_judge, judge)
    fbs = [f for f in ev_cfg.get("judge_fallbacks", []) if f in gateway.models and f != judge]
    return judge, gateway.chain_for(judge, fbs), auto

CACHE_DIR = ROOT / "data" / "cache"

JUDGE_COVERAGE_SYSTEM = """[step: judge_coverage]
You grade an answer to a regulatory question against required key points.
For each key point decide:
1. `covered`: true ONLY if the answer states the key point in substance (same facts, not merely related text, and never contradicting it). Partial or vague = false. For a key point about something the documents do NOT settle, `covered` is true only if the answer explicitly says the documents do not settle it / lists it under OPEN QUESTIONS.
2. `contradicted`: true if the answer explicitly asserts the OPPOSITE of the key point or applies an outdated rule that contradicts it (for example, saying client-developed Python strategies cannot run on the client's machine / must run on broker servers when the key point states tech-savvy clients host their own algo on their static IP, or saying the broker empanels the algo provider when the exchange does). Merely omitting a key point is `contradicted: false`.
3. `items`: for every `covered: true` key point, list the ids of the answer items (`P1..` plan steps, `N1..` not-allowed items) whose own text states it (at least one when covered).
Reply with JSON only: {"results": [{"id": "<key point id>", "covered": true|false, "contradicted": true|false, "items": ["P2", "N1"]}]}"""

JUDGE_SUPPORT_SYSTEM = """[step: judge_support]
You are a strict fact-checker. For each numbered item decide whether the quoted text, read literally, supports \
the claim. supported = the quote states the claim or clearly entails it; partial = supports only part or the claim \
goes beyond the quote; unsupported = the quote does not say this.
Reply with JSON only: {"verdicts": [{"i": <number>, "verdict": "supported|partial|unsupported"}]}"""


# ------------------------------------------------------------------ scenarios

def load_scenarios(path: Path, split: str = "all") -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if split == "all" or r.get("split") == split]


def validate_scenarios(rows: list[dict], documents_dir: Path) -> list[str]:
    """Structural checks used by tests and before every run. Returns a list of problems."""
    from .parsing import parse_document
    problems, ids = [], set()
    numbers = {doc_number(p.name): p for p in documents_dir.iterdir()}
    page_counts: dict[str, int] = {}
    for r in rows:
        if r["id"] in ids:
            problems.append(f"duplicate id {r['id']}")
        ids.add(r["id"])
        for kp in r["key_points"]:
            if kp["kind"] != "open_question" and not kp["gold_citations"]:
                problems.append(f"{r['id']}/{kp['id']}: no gold citation")
            for g in kp["gold_citations"]:
                if g["doc"] not in numbers:
                    problems.append(f"{r['id']}/{kp['id']}: unknown doc {g['doc']}")
                    continue
                if g["doc"] not in page_counts:
                    page_counts[g["doc"]] = len(parse_document(numbers[g["doc"]]))
                for pg in g["pages"]:
                    if not 1 <= pg <= page_counts[g["doc"]]:
                        problems.append(f"{r['id']}/{kp['id']}: page {pg} outside doc {g['doc']}")
    return problems


# ------------------------------------------------------------------ rendering and scoring

def render_answer(a: dict) -> str:
    out = ["PLAN:"]
    for i, p in enumerate(a["plan"], 1):
        cites = "; ".join(f"{doc_number(c['document'])} p{c['page']}" for c in p["citations"])
        out.append(f"P{i}. {p['step']} -- {p['why']} [cites: {cites}]")
    out.append("NOT ALLOWED:")
    for i, n in enumerate(a["not_allowed"], 1):
        cites = "; ".join(f"{doc_number(c['document'])} p{c['page']}" for c in n["citations"])
        out.append(f"N{i}. {n['what']} -> alternative: {n['alternative']} [cites: {cites}]")
    out.append("OPEN QUESTIONS:")
    for q in a["open_questions"]:
        out.append(f"- {q['question']} ({q['why_unclear']})")
    return "\n".join(out)


def cited_pairs(a: dict) -> set[tuple[str, int]]:
    return {(doc_number(c["document"]), c["page"]) for x in a["plan"] + a["not_allowed"] for c in x["citations"]}


def claims_of(a: dict) -> list[dict]:
    out = []
    for p in a["plan"]:
        out.append({"text": f"{p['step']} (because: {p['why']})", "quotes": [c["quote"] for c in p["citations"]]})
    for n in a["not_allowed"]:
        out.append({"text": f"Not allowed: {n['what']}. Alternative: {n['alternative']}",
                    "quotes": [c["quote"] for c in n["citations"]]})
    return out


EQUIV_THRESHOLD = 0.6   # share of a quote's word 5-grams that must also occur on a gold page


def _ngrams(text: str, n: int = 5) -> set:
    w = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def quote_on_gold_page(quote: str, gold_pages, page_text) -> bool:
    """Equivalent-page rule: a citation counts as the gold evidence when its quote also appears (at least
    EQUIV_THRESHOLD of its word 5-grams) on a gold page, e.g. doc 11 repeating a rule that doc 05 states.
    Applied identically to every scenario in both splits."""
    q = _ngrams(quote)
    if not q or page_text is None:
        return False
    for gp in gold_pages:
        txt = page_text(gp)
        if txt and len(q & _ngrams(txt)) / len(q) >= EQUIV_THRESHOLD:
            return True
    return False


def item_citations(a: dict) -> dict[str, list[dict]]:
    out = {f"P{i}": p["citations"] for i, p in enumerate(a["plan"], 1)}
    out.update({f"N{i}": n["citations"] for i, n in enumerate(a["not_allowed"], 1)})
    return out


def score(scn: dict, answer: dict, trace: dict, coverage: dict, verdicts: list[str], page_text=None) -> dict:
    """Pure scoring from judge outputs (unit-tested).
    coverage: key point id -> bool, or (bool, list of item ids the judge says state it).
    A key point with gold citations is covered when the judge says yes AND an item the judge names as stating it
    carries an accepted citation (gold page, or a quote that also appears on a gold page). If the judge names no
    valid item, any citation in the answer may satisfy it (lenient fallback, counted in `lenient`)."""
    pairs = cited_pairs(answer)
    by_item = item_citations(answer)
    all_cites = [c for cs in by_item.values() for c in cs]
    covered, contradictions, cite_hits, cite_total, lenient = 0, 0, 0, 0, 0
    kp_results = {}
    for kp in scn["key_points"]:
        raw = coverage.get(kp["id"], False)
        if isinstance(raw, (tuple, list)):
            judged = bool(raw[0])
            items = raw[1] if len(raw) > 1 else None
            contradicted = bool(raw[2]) if len(raw) > 2 else False
        else:
            judged, items, contradicted = bool(raw), None, False
        if contradicted:
            judged = False
        # an open-question key point is "the documents do not settle this": the judge's yes is enough, and any
        # context pages listed in gold_citations are not required to be cited
        gold = (set() if kp["kind"] == "open_question"
                else {(g["doc"], p) for g in kp["gold_citations"] for p in g["pages"]})

        def accepted(c) -> bool:
            return (doc_number(c["document"]), c["page"]) in gold or quote_on_gold_page(c["quote"], gold, page_text)

        used_lenient = False
        if gold:
            cite_total += 1
            any_accepted = any(accepted(c) for c in all_cites)
            cite_hits += any_accepted
            named = [i for i in (items or []) if i in by_item]
            if named:
                hit = any(accepted(c) for i in named for c in by_item[i])
            else:
                hit, used_lenient = any_accepted, judged
        else:
            hit = True
        lenient += used_lenient
        ok = judged and hit and not contradicted
        covered += ok
        contradictions += contradicted
        kp_results[kp["id"]] = {"judged": judged, "cited_gold": hit, "covered": ok, "contradicted": contradicted,
                                "lenient": used_lenient}
    n_claims = len(verdicts)
    unsupported = sum(v == "unsupported" for v in verdicts)
    partial = sum(v == "partial" for v in verdicts)
    dropped = len(trace.get("dropped_claims", []))
    cov = max(0.0, covered - 0.5 * contradictions) / len(scn["key_points"])
    halluc = unsupported / n_claims if n_claims else 0.0
    cited_docs = {d for d, _ in pairs}
    stale_cited = sorted(cited_docs & set(scn.get("stale_docs", [])))
    gov = set(scn.get("governing_docs", []))
    currency_ok = None
    if gov or scn.get("stale_docs"):
        currency_ok = (not gov or bool(cited_docs & gov)) and not (stale_cited and not (cited_docs & gov))
    flagged_open = len(answer["open_questions"]) > 0
    return {"coverage": cov, "key_points": kp_results, "claims": n_claims, "unsupported": unsupported,
            "partial": partial, "hallucination_rate": halluc, "lenient": lenient, "dropped_by_pipeline": dropped,
            "quality": cov * (1 - halluc), "citation_recall": (cite_hits / cite_total) if cite_total else None,
            "stale_cited": stale_cited, "currency_ok": currency_ok,
            "open_flag_ok": (flagged_open if scn.get("must_flag_open") else None)}


def aggregate(rows: list[dict]) -> dict:
    ok = [r for r in rows if r.get("score")]
    n = len(rows)
    claims = sum(r["score"]["claims"] for r in ok)
    uns = sum(r["score"]["unsupported"] for r in ok)
    dropped = sum(r["score"]["dropped_by_pipeline"] for r in ok)
    costs = sorted(r["cost_usd"] for r in ok)
    lats = sorted(r["latency_ms"] for r in ok)
    pct = lambda xs, q: xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float("nan")
    by_cat: dict[str, list[float]] = {}
    for r in rows:
        by_cat.setdefault(r["category"], []).append(r["score"]["coverage"] if r.get("score") else 0.0)
    cur = [r["score"]["currency_ok"] for r in ok if r["score"]["currency_ok"] is not None]
    opn = [r["score"]["open_flag_ok"] for r in ok if r["score"]["open_flag_ok"] is not None]
    rec = [r["score"]["citation_recall"] for r in ok if r["score"]["citation_recall"] is not None]
    return {
        "scenarios": n, "failed": n - len(ok),
        "accuracy": statistics.mean(r["score"]["coverage"] if r.get("score") else 0.0 for r in rows) if rows else 0.0,
        "hallucination_rate": uns / claims if claims else 0.0,
        "raw_unsupported_rate": (uns + dropped) / (claims + dropped) if (claims + dropped) else 0.0,
        "quality": statistics.mean(r["score"]["quality"] if r.get("score") else 0.0 for r in rows) if rows else 0.0,
        "citation_recall": statistics.mean(rec) if rec else None,
        "currency_ok_rate": (sum(cur) / len(cur)) if cur else None,
        "open_flag_rate": (sum(opn) / len(opn)) if opn else None,
        "cost_per_answer_usd": statistics.mean(costs) if costs else float("nan"),
        "cost_p95_usd": pct(costs, 0.95), "latency_p50_ms": pct(lats, 0.5), "latency_p95_ms": pct(lats, 0.95),
        "fallback_answers": sum(1 for r in ok if r.get("fallback_used")),
        "accuracy_by_category": {k: statistics.mean(v) for k, v in by_cat.items()},
    }


# ------------------------------------------------------------------ cache and running

def signature(step_models: dict) -> str:
    """Changes whenever prompts, pipeline code, retrieval, app.yaml, the registry, the index or the models change."""
    h = hashlib.sha256(b"strict-chain-v3")
    for f in ["src/planner/prompts.py", "src/planner/pipeline.py", "src/planner/retrieval.py",
              "config/app.yaml", "config/doc_registry.yaml"]:
        h.update((ROOT / f).read_bytes())
    meta = ROOT / "data" / "index" / "meta.json"
    h.update(meta.read_bytes() if meta.exists() else b"")
    h.update(json.dumps({k: [v.model, v.fallbacks] for k, v in step_models.items()}, sort_keys=True).encode())
    return h.hexdigest()[:16]


class DiskCache:
    def __init__(self, kind: str):
        self.dir = CACHE_DIR / kind
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.dir / (hashlib.sha256(key.encode()).hexdigest()[:40] + ".json")

    def get(self, key: str):
        p = self._path(key)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def put(self, key: str, value) -> None:
        self._path(key).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


class Evaluator:
    def __init__(self, pipeline: Pipeline, judge_chain: list[str], judge_ledger: Ledger, use_cache: bool = True):
        self.pipe = pipeline
        self.judge_chain = judge_chain
        self.judge_ledger = judge_ledger
        files = {doc_number(fn): fn for fn, _ in pipeline.retriever.page_text}
        self._page_text = lambda gp: pipeline.retriever.page_text.get((files.get(gp[0]), gp[1]))
        self.answers = DiskCache("answers") if use_cache else None
        self.judgements = DiskCache("judge") if use_cache else None

    async def _judge(self, name: str, system: str, user: str, max_tokens: int) -> dict:
        key = f"{name}|{self.judge_chain[0]}|{system}|{user}"
        if self.judgements and (hit := self.judgements.get(key)) is not None:
            return hit
        req = self.judge_ledger.open_request()
        for attempt in (0, 1):
            res = await self.pipe.gw.complete(step=name, chain=self.judge_chain, system=system,
                                              user=user if attempt == 0 else user + _prompts.REPAIR_SUFFIX,
                                              max_tokens=max_tokens, temperature=0.0, request=req)
            try:
                out = extract_json(res.text)
                if self.judgements:
                    self.judgements.put(key, out)
                return out
            except (ValueError, json.JSONDecodeError):
                continue
        raise PlannerError(f"judge {name} returned invalid JSON twice")

    async def answer(self, scn: dict, sig: str) -> dict:
        key = f"{sig}|{scn['scenario']}"
        if self.answers and (hit := self.answers.get(key)) is not None:
            return hit
        req = self.pipe.gw.ledger.open_request()
        t0 = time.monotonic()
        try:
            out, trace = await self.pipe.run(scn["scenario"], req)
            rec = {"answer": out.model_dump(), "trace": asdict(trace), "cost_usd": out.usage.cost_usd,
                   "latency_ms": int((time.monotonic() - t0) * 1000),
                   "models_used": {m.step: m.model for m in out.usage.models}, "error": None}
        except PlannerError as e:
            rec = {"answer": None, "trace": {}, "cost_usd": req.cost_usd, "latency_ms": int((time.monotonic() - t0) * 1000),
                   "models_used": {}, "error": e.to_body()["error"]}
        if self.answers and rec["error"] is None:
            self.answers.put(key, rec)
        return rec

    async def evaluate_one(self, scn: dict, sig: str) -> dict:
        rec = await self.answer(scn, sig)
        return await self._score_record(scn, rec)

    async def _score_record(self, scn: dict, rec: dict) -> dict:
        base = {"id": scn["id"], "category": scn["category"], "split": scn["split"], "scenario": scn["scenario"], **rec}
        if rec["error"]:
            return {**base, "score": None, "fallback_used": False}
        a = rec["answer"]
        kps = "\n".join(f"- {k['id']}: {k['text']}" for k in scn["key_points"])
        cov = await self._judge("judge_coverage", JUDGE_COVERAGE_SYSTEM,
                                f"Question: {scn['scenario']}\n\nAnswer:\n{render_answer(a)}\n\nKey points:\n{kps}", 1100)
        coverage = {r.get("id"): (bool(r.get("covered")),
                                  r.get("items") if isinstance(r.get("items"), list) else None,
                                  bool(r.get("contradicted", False)))
                    for r in cov.get("results", []) if isinstance(r, dict)}
        claims = claims_of(a)
        verdicts: list[str] = []
        if claims:
            items = "\n\n".join(f"Item {i}\nClaim: {c['text']}\nQuote(s): " + " | ".join(c["quotes"][:3])
                                for i, c in enumerate(claims))
            sup = await self._judge("judge_support", JUDGE_SUPPORT_SYSTEM, items, 3000)
            vd = {v.get("i"): v.get("verdict") for v in sup.get("verdicts", []) if isinstance(v, dict)}
            verdicts = [vd.get(i, "unsupported") if vd.get(i) in ("supported", "partial", "unsupported") else "unsupported"
                        for i in range(len(claims))]
        assigned = {s: self.pipe.step_models[s].model for s in self.pipe.step_models}
        fb = any(rec["models_used"].get(s) not in (None, assigned[s]) for s in assigned)
        return {**base, "score": score(scn, a, rec["trace"], coverage, verdicts, self._page_text), "claim_verdicts": verdicts,
                "fallback_used": fb}

    async def run(self, scenarios: list[dict], concurrency: int = 3, progress=print) -> list[dict]:
        sig = signature(self.pipe.step_models)
        sem = asyncio.Semaphore(concurrency)
        results: dict[str, dict] = {}

        async def one(s):
            async with sem:
                sig_here = sig
                rec_cost = 0.0
                try:
                    rec = await self.answer(s, sig_here)
                    rec_cost = rec.get("cost_usd", 0.0)
                    r = await self._score_record(s, rec)
                except PlannerError as e:  # judge failure etc.: record real spend, keep going
                    r = {"id": s["id"], "category": s["category"], "split": s["split"], "scenario": s["scenario"],
                         "answer": None, "trace": {}, "cost_usd": rec_cost, "latency_ms": 0, "models_used": {},
                         "error": {"type": e.type, "message": e.message}, "score": None, "fallback_used": False}
                results[s["id"]] = r
                sc = r["score"]
                progress(f"  {s['id']:4} {s['category']:13} "
                         + (f"cov={sc['coverage']:.2f} hall={sc['hallucination_rate']:.2f} ${r['cost_usd']:.4f} {r['latency_ms']}ms"
                            if sc else f"ERROR {r['error']['type']}: {r['error']['message'][:80]}"))
        await asyncio.gather(*(one(s) for s in scenarios))
        return [results[s["id"]] for s in scenarios]
