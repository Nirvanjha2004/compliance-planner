"""The planning pipeline: analyze -> retrieve -> select -> draft -> verify.

The LLM never writes document names or page numbers. It names a chunk id and copies a quote; the system
looks up the document and page and checks the quote verbatim against that page's text.
"""
from __future__ import annotations

import asyncio
import os
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import prompts
from .config import ROOT, ConfigError
from .cost import RequestLedger, call_cost_micro
from .errors import BudgetExceeded, PlannerError, UpstreamError
from .gateway import Gateway
from .parsing import doc_number
from .registry import Registry
from .rerank import Reranker
from .retrieval import Retriever
from .schemas import Citation, ModelUse, NotAllowed, OpenQuestion, PlanResponse, PlanStep, Usage
from .textnorm import clean, collapse_ws, quote_in_text


# ---------------------------------------------------------------- configuration

@dataclass
class PipelineConfig:
    steps: list[str]
    step_tokens: dict[str, int]
    candidates: int
    snippet_chars: int
    max_selected: int
    chunk_chars: int
    request_timeout_s: float
    always_top: int = 0   # top-ranked chunks always passed to draft, whatever select chooses
    rerank: bool = False  # reorder the candidates with a local cross-encoder before select
    expand_neighbours: int = 0   # also give draft the n chunks before/after each selected chunk (0 = off)
    max_total_chunks: int = 30   # cap on chunks given to draft after expansion
    extract_batch: int = 8       # extract mode: candidate chunks per extract call
    max_facts: int = 40          # extract mode: facts passed to draft

    @classmethod
    def load(cls, path: Path | None = None) -> "PipelineConfig":
        raw = yaml.safe_load((path or ROOT / "config" / "app.yaml").read_text(encoding="utf-8"))
        r = raw["retrieval"]
        return cls(raw["steps"], raw["step_params"], r["candidates"], r["snippet_chars"], r["max_selected"],
                   r["chunk_chars"], float(raw.get("request_timeout_s", 300)), int(r.get("always_top", 0)),
                   bool(r.get("rerank", False)), int(r.get("expand_neighbours", 0)), int(r.get("max_total_chunks", 30)),
                   int(r.get("extract_batch", 8)), int(r.get("max_facts", 40)))


@dataclass
class StepModel:
    model: str
    fallbacks: list[str] = field(default_factory=list)


def load_step_models(gateway: Gateway, steps: list[str], path: Path | None = None) -> dict[str, StepModel]:
    """config/selected.yaml (written by `optimize`), else the baseline: the priciest model on every step.
    If `models.yaml` was replaced and `selected.yaml` still names old models not in `gateway.models`, warn and fall back
    cleanly to `BASELINE_MODEL` or the priciest configured model instead of stopping the service or `optimize`."""
    import logging
    import os
    log = logging.getLogger("planner")
    path = path or Path(os.environ.get("SELECTED_CONFIG") or (ROOT / "config" / "selected.yaml"))
    if path.exists():
        raw = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("steps", {})
        missing_steps = [s for s in steps if s not in raw or not isinstance(raw.get(s), dict) or "model" not in raw[s]]
        missing_models = [raw[s]["model"] for s in steps if s not in missing_steps and raw[s]["model"] not in gateway.models]
        if not missing_steps and not missing_models:
            out = {}
            for s in steps:
                m = raw[s]
                primary = m["model"]
                fbs = [f for f in m.get("fallbacks", []) if f in gateway.models and f != primary]
                out[s] = StepModel(primary, fbs)
            return out
        reason = (f"missing steps {missing_steps}" if missing_steps
                  else f"unconfigured model(s) {sorted(set(missing_models))}")
        log.warning("%s references %s; falling back to strongest configured model until optimize is run",
                    path.name, reason)
    strongest = os.environ.get("BASELINE_MODEL") or max(gateway.models.values(), key=lambda m: m.price_sum).id
    if strongest not in gateway.models:
        raise ConfigError(f"BASELINE_MODEL {strongest!r} is not a configured model id")
    return {s: StepModel(strongest) for s in steps}


# ---------------------------------------------------------------- helpers

def extract_json(text: str) -> dict:
    """First balanced JSON object in `text` (tolerates code fences and chatter)."""
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object found")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                obj = json.loads(text[start:i + 1])
                if not isinstance(obj, dict):
                    raise ValueError("JSON is not an object")
                return obj
    raise ValueError("unterminated JSON object")


def norm_chunk_id(x) -> str | None:
    """Models sometimes write ids with non-breaking hyphens, brackets or spaces ("[01\u2011p2\u201102]")."""
    if not isinstance(x, str):
        return None
    t = clean(x).lower().replace("chunk", "").strip().strip("[]() ").replace(" ", "")
    return t or None


_STOP = frozenset("""a an and are as at be been being but by can could do does for from had has have how if in into is it its may
must not of on or our shall should so such than that the their then there these they this to under was we were what when
where which who will with would you your""".split())


def _terms(texts: list[str]) -> set[str]:
    return {w for tx in texts for w in re.findall(r"[a-z0-9]+", tx.lower()) if (len(w) > 2 or w.isdigit()) and w not in _STOP}


def best_snippet(text: str, terms: set[str], max_chars: int) -> str:
    """The sentences/clauses of `text` that share the most words with the question, in original order, within
    `max_chars`. Shows select the part of a chunk that made search pick it, not just its opening lines."""
    text = collapse_ws(text)
    if len(text) <= max_chars or not terms:
        return text[:max_chars]
    parts = [p for p in re.split(r"(?<=[.;:])\s+(?=[A-Z0-9(])", text) if p]
    scored = sorted(range(len(parts)),
                    key=lambda i: (-len(terms & set(re.findall(r"[a-z0-9]+", parts[i].lower()))), i))
    keep, used = [], 0
    for i in scored:
        if not terms & set(re.findall(r"[a-z0-9]+", parts[i].lower())) and keep:
            break
        cost = len(parts[i]) + 3
        if used + cost > max_chars:
            if not keep:  # the best sentence alone is too long: cut it rather than show nothing
                keep.append(i); used = max_chars
            continue
        keep.append(i); used += cost
    keep.sort()
    out = " … ".join(parts[i] for i in keep)
    return ("… " if keep and keep[0] != 0 else "") + out[:max_chars]


def _str_list(v, limit: int) -> list[str]:
    return [collapse_ws(str(x)) for x in (v if isinstance(v, list) else []) if str(x).strip()][:limit]


@dataclass
class Trace:
    """Internal bookkeeping for evaluation and debugging. Not part of the API response."""
    analysis: dict = field(default_factory=dict)
    candidates: list[str] = field(default_factory=list)
    selected: list[str] = field(default_factory=list)
    dropped_evidence: int = 0
    dropped_claims: list[dict] = field(default_factory=list)
    verify_skipped: bool = False
    expanded: list[str] = field(default_factory=list)   # neighbour chunks added for the draft step
    step_cost: dict[str, float] = field(default_factory=dict)   # USD each LLM step cost (replayed on a step-cache hit)
    step_ms: dict[str, int] = field(default_factory=dict)       # time each LLM step took (replayed on a hit)
    cache_hits: int = 0      # LLM steps answered from the optimizer's step cache
    cache_misses: int = 0
    complete_added: int = 0      # items the second pass added to the draft
    complete_skipped: bool = False
    repairs: int = 0
    facts: list[dict] = field(default_factory=list)   # extract mode: verified facts given to draft
    facts_dropped: int = 0                              # extract mode: facts whose quote was not verbatim
    empty_plan_retries: int = 0                         # extract mode: draft came back with no plan/not_allowed although facts existed (I-032)
    steps_model: dict[str, str] = field(default_factory=dict)


PARALLEL_STEPS = {"extract"}

# ---------------------------------------------------------------- pipeline

class Pipeline:
    def __init__(self, gateway: Gateway, retriever: Retriever, registry: Registry, cfg: PipelineConfig,
                 step_models: dict[str, StepModel]):
        self.gw, self.retriever, self.registry, self.cfg, self.step_models = gateway, retriever, registry, cfg, step_models
        self.reranker = Reranker()  # loads its model on first use, only when cfg.rerank is on
        self.step_cache = None      # set by the optimizer: DiskCache-like (get/put); never used when serving
        # Bound concurrent in-flight multi-step pipelines so early requests finish draft/verify promptly
        # instead of all 25 requests piling 200 extract sub-calls ahead of every draft step.
        self._pipe_sem = asyncio.Semaphore(max(8, gateway.settings.max_concurrency // 2))

    # -- one LLM step with JSON output and a single repair attempt
    async def _llm_json(self, step: str, system: str, user: str, req: RequestLedger, trace: Trace) -> dict:
        sm = self.step_models[step]
        chain = self.gw.chain_for(sm.model, sm.fallbacks)
        tokens = self.cfg.step_tokens[step]
        key = f"{step}|{'>'.join(chain)}|{tokens}|{system}|{user}"
        if self.step_cache is not None and (hit := self.step_cache.get(key)) is not None:
            # same step, same model, same input: reuse the reply, and replay what it cost so cost-per-answer stays honest
            trace.steps_model[step] = hit["model"]
            trace.step_cost[step] = round(trace.step_cost.get(step, 0.0) + hit["cost"], 6)
            trace.step_ms[step] = max(trace.step_ms.get(step, 0), hit["ms"])
            trace.repairs += hit["repairs"]
            trace.cache_hits += 1
            return hit["out"]
        before, t0, repairs0 = req.cost_usd, time.monotonic(), trace.repairs
        text = user
        for attempt in (0, 1, 2):
            res = await self.gw.complete(step=step, chain=chain, system=system, user=text, max_tokens=tokens,
                                         temperature=0.0 if attempt == 0 else 0.3, request=req)
            trace.steps_model[step] = res.model_id
            try:
                out = extract_json(res.text)
                break
            except (ValueError, json.JSONDecodeError):
                if attempt == 2:
                    raise UpstreamError(f"step '{step}' returned invalid JSON 3 times")
                trace.repairs += 1
                text = user + prompts.REPAIR_SUFFIX
        cfg_m = self.gw.models[res.model_id]
        call_cost = call_cost_micro(res.input_tokens, res.output_tokens, cfg_m.price_in, cfg_m.price_out) / 1e6
        # several calls of one step can run in parallel (extract): sum their cost, keep the longest wall time
        cost_here = round(req.cost_usd - before, 6) if step not in PARALLEL_STEPS else round(call_cost, 6)
        trace.step_cost[step] = round(trace.step_cost.get(step, 0.0) + cost_here, 6)
        trace.step_ms[step] = max(trace.step_ms.get(step, 0), int((time.monotonic() - t0) * 1000))
        trace.cache_misses += 1
        if self.step_cache is not None and res.model_id == sm.model:   # never cache a fallback model's reply under another's name
            self.step_cache.put(key, {"out": out, "model": res.model_id, "cost": cost_here,
                                      "ms": int((time.monotonic() - t0) * 1000), "repairs": trace.repairs - repairs0})
        return out

    def _label(self, doc: str) -> str:
        d = self.registry.get(doc)
        return f"{doc_number(doc)} {d.issuer} {d.date}"

    async def run(self, scenario: str, req: RequestLedger) -> tuple[PlanResponse, Trace]:
        t0 = time.monotonic()
        async with self._pipe_sem:
            return await self._run_inner(scenario, req, t0)

    async def _run_inner(self, scenario: str, req: RequestLedger, t0: float) -> tuple[PlanResponse, Trace]:
        trace = Trace()
        subq, queries, hits = await self._analyze_and_retrieve(scenario, req, trace)

        if "extract" in self.cfg.steps:
            # 3+4 (extract mode): read every candidate in batches, pull out verified facts, draft from the facts
            facts = await self._extract(scenario, subq, self._extract_inputs(hits, trace, scenario), req, trace)
            chosen = list({f["chunk"]["chunk_id"]: f["chunk"] for f in facts}.values())
            trace.selected = [c["chunk_id"] for c in chosen]
            draft = await self._llm_json("draft", prompts.DRAFT_FACTS_SYSTEM, self._facts_prompt(scenario, subq, facts),
                                         req, trace)
            if facts and not self._has_content(draft):
                # the model turned everything into open questions although facts exist (I-032): ask once more
                trace.empty_plan_retries += 1
                draft = await self._llm_json("draft", prompts.DRAFT_FACTS_SYSTEM,
                                             self._facts_prompt(scenario, subq, facts) + prompts.EMPTY_PLAN_REMINDER,
                                             req, trace)
            draft = self._facts_to_evidence(draft, facts)
        else:
            # 3. select
            chosen = await self._select(scenario, subq, queries, hits, req, trace)
            trace.selected = [c["chunk_id"] for c in chosen]
            chosen = self._expand(chosen, trace)

            # 4. draft
            draft = await self._llm_json("draft", prompts.DRAFT_SYSTEM, self._draft_prompt(scenario, chosen, subq), req, trace)

        # 4b. second pass: add what the draft left out (only if the "complete" step is configured)
        if "complete" in self.cfg.steps:
            draft = await self._complete(scenario, chosen, subq, draft, req, trace)

        # 5. verify
        plan, not_allowed, open_q = await self._verify(draft, {c["chunk_id"]: c for c in chosen}, req, trace)

        usage = Usage(
            cost_usd=req.cost_usd, input_tokens=req.input_tokens, output_tokens=req.output_tokens,
            latency_ms=int((time.monotonic() - t0) * 1000),
            models=[ModelUse(step=s, model=trace.steps_model[s]) for s in self.cfg.steps if s in trace.steps_model])
        return PlanResponse(plan=plan, not_allowed=not_allowed, open_questions=open_q, usage=usage), trace

    async def _analyze_and_retrieve(self, scenario: str, req: RequestLedger, trace: Trace):
        # 1. analyze (never swallow rate-limit, timeout, or provider errors silently)
        analysis = await self._llm_json("analyze", prompts.ANALYZE_SYSTEM,
                                        f"<scenario>\n{scenario}\n</scenario>", req, trace)
        queries = _str_list(analysis.get("search_queries"), 6)
        subq = _str_list(analysis.get("sub_questions"), 5) or [scenario[:300]]
        trace.analysis = {"actors": _str_list(analysis.get("actors"), 5), "sub_questions": subq, "queries": queries}

        # 2. retrieve (CPU work: keep it off the event loop; weight the user's scenario so sub-queries cannot dilute it)
        search_inputs = [scenario[:500]] * 3 + subq + queries
        hits = await asyncio.to_thread(self.retriever.search, search_inputs, self.cfg.candidates)
        if self.cfg.rerank and len(hits) > 1:
            order = await asyncio.to_thread(self.reranker.rerank, scenario[:500] + " " + " ".join(subq[:3]),
                                            [h.chunk for h in hits])
            rank = {c["chunk_id"]: i for i, c in enumerate(order)}
            hits = sorted(hits, key=lambda h: rank[h.chunk_id])
        trace.candidates = [h.chunk_id for h in hits]
        return subq, queries, hits

    async def facts_only(self, scenario: str, req: RequestLedger) -> tuple[list[dict], Trace]:
        """Analyze, retrieve and extract, without drafting: used to measure extraction recall on its own."""
        trace = Trace()
        subq, _, hits = await self._analyze_and_retrieve(scenario, req, trace)
        return await self._extract(scenario, subq, self._extract_inputs(hits, trace, scenario), req, trace), trace

    def _extract_inputs(self, hits, trace: Trace, query_text: str = "") -> list[dict]:
        """Candidates in rank order, then declarative amendment propagation (`amended_by` / `superseded_by` from
        doc_registry.yaml), same-page footnote chunks for top hits, and +/-N neighbour chunks up to `max_total_chunks`."""
        chunks = [h.chunk for h in hits]
        have = {c["chunk_id"] for c in chunks}
        if self.cfg.expand_neighbours > 0:
            # 1. Amendment propagation: whenever a partial/superseded doc is retrieved, pull top matching chunks
            #    from its amending/superseding circulars so updated rules (e.g. Doc 12, Doc 08, Doc 02) are never missed.
            if query_text and hasattr(self.retriever, "top_in_doc"):
                newer_docs: list[str] = []
                for c in chunks[:20]:
                    meta = self.registry.get(c["document"])
                    for nd in [*(meta.amended_by or []), *(meta.superseded_by or [])]:
                        if nd not in newer_docs:
                            newer_docs.append(nd)
                for nd in newer_docs:
                    for ac in self.retriever.top_in_doc(query_text, nd, k=3):
                        if ac["chunk_id"] not in have and len(chunks) < self.cfg.max_total_chunks:
                            have.add(ac["chunk_id"])
                            chunks.append(ac)
                            trace.expanded.append(ac["chunk_id"])
            # 2. Same-page chunks for top 8 hits (captures page-bottom amendment/insertion footnotes)
            if hasattr(self.retriever, "same_page"):
                for c in list(chunks[:8]):
                    for sp in self.retriever.same_page(c["document"], c["page"]):
                        if sp["chunk_id"] not in have and len(chunks) < self.cfg.max_total_chunks:
                            have.add(sp["chunk_id"])
                            chunks.append(sp)
                            trace.expanded.append(sp["chunk_id"])
            # 3. Adjacent neighbour chunks (+/- N) in reading order
            for c in list(chunks):
                for nb in self.retriever.neighbours(c["chunk_id"], self.cfg.expand_neighbours):
                    if nb["chunk_id"] not in have and len(chunks) < self.cfg.max_total_chunks:
                        have.add(nb["chunk_id"])
                        chunks.append(nb)
                        trace.expanded.append(nb["chunk_id"])
        return chunks

    # -- select
    async def _select(self, scenario, subq, queries, hits, req, trace) -> list[dict]:
        top = [h.chunk for h in hits]
        terms = _terms(subq + queries + [scenario[:400]])
        lines = []
        for c in top:
            lines.append(f"[{c['chunk_id']}] {self._label(c['document'])} status={c['status']} p.{c['page']}: "
                         f"{best_snippet(c['text'], terms, self.cfg.snippet_chars)}")
        user = ("Sub-questions:\n" + "\n".join(f"- {q}" for q in subq) +
                f"\n\nCandidate chunks:\n" + "\n".join(lines))
        system = prompts.SELECT_SYSTEM.format(max_chunks=self.cfg.max_selected)
        ids: list[str] = []
        out = await self._llm_json("select", system, user, req, trace)
        for s in out.get("selected", []) if isinstance(out.get("selected"), list) else []:
            cid = norm_chunk_id(s.get("id") if isinstance(s, dict) else s)
            if cid and cid in {c["chunk_id"] for c in top} and cid not in ids:
                ids.append(cid)
        # Select only ADDS to the best search results: measured on dev, the gold page was in the top 10 search hits
        # for 42 of 47 key points but in only 28 after a lite model chose, so it must not be able to remove them.
        ids = list(dict.fromkeys([c["chunk_id"] for c in top[:self.cfg.always_top]] + ids))
        if not ids:  # the model gave nothing usable: take the best-ranked chunks
            ids = [c["chunk_id"] for c in top[:self.cfg.max_selected]]
        by_id = {c["chunk_id"]: c for c in top}
        return [by_id[i] for i in ids[:self.cfg.max_selected]]

    # -- extract mode
    async def _extract(self, scenario, subq, chunks: list[dict], req: RequestLedger, trace: Trace) -> list[dict]:
        """One call per batch of candidate chunks; each fact's quote is checked verbatim against its page at once,
        so the draft only ever sees facts that can be cited. Every batch MUST succeed (via gateway retries and
        fallbacks); if any batch fails across all models, raise the error rather than returning an answer with rules missing."""
        asked = "\n".join(f"- {q}" for q in subq)
        b = max(1, self.cfg.extract_batch)
        batches = [chunks[i:i + b] for i in range(0, len(chunks), b)]

        async def one(batch):
            blocks = [f"[CHUNK {c['chunk_id']}] document {self._label(c['document'])}, page {c['page']}, "
                      f"status {c['status']}\n{c['text'][:self.cfg.chunk_chars]}" for c in batch]
            user = f"<scenario>\n{scenario}\n</scenario>\n\nQuestions:\n{asked}\n\nChunks:\n\n" + "\n\n".join(blocks)
            out = await self._llm_json("extract", prompts.EXTRACT_SYSTEM, user, req, trace)
            by_id = {c["chunk_id"]: c for c in batch}
            got = []
            for f in out.get("facts", []) if isinstance(out.get("facts"), list) else []:
                if not isinstance(f, dict):
                    continue
                cid, quote, fact = norm_chunk_id(f.get("chunk_id")), f.get("quote"), f.get("fact")
                chunk = by_id.get(cid) if cid else None
                if (chunk is None or not isinstance(quote, str) or not isinstance(fact, str)
                        or not quote_in_text(quote, self.retriever.page_text[(chunk["document"], chunk["page"])])):
                    trace.facts_dropped += 1
                    continue
                got.append({"chunk": chunk, "fact": collapse_ws(fact), "quote": collapse_ws(quote)})
            return got

        results = await asyncio.gather(*[one(x) for x in batches])
        deduped, seen = [], set()
        for f in [f for r in results for f in r]:      # batches are in rank order, so better chunks come first
            key = f["quote"].lower()
            if key not in seen:
                seen.add(key)
                deduped.append(f)
        if len(deduped) > self.cfg.max_facts:
            # First pass keeps up to 3 facts per chunk so one verbose chunk never crowds out amending-doc chunks
            primary, overflow, per_chunk = [], [], {}
            for f in deduped:
                cid = f["chunk"]["chunk_id"]
                per_chunk[cid] = per_chunk.get(cid, 0) + 1
                (primary if per_chunk[cid] <= 3 else overflow).append(f)
            facts = (primary + overflow)[:self.cfg.max_facts]
        else:
            facts = deduped
        for i, f in enumerate(facts, 1):
            f["id"] = f"F{i}"
        trace.facts = [{"id": f["id"], "chunk_id": f["chunk"]["chunk_id"], "fact": f["fact"]} for f in facts]
        return facts

    def _facts_prompt(self, scenario: str, subq: list[str], facts: list[dict]) -> str:
        docs = dict.fromkeys(f["chunk"]["document"] for f in facts)
        status_lines = []
        for doc in docs:
            d = self.registry.get(doc)
            extra = []
            if d.superseded_by:
                extra.append("superseded by " + ", ".join(doc_number(x) for x in d.superseded_by))
            if d.amended_by:
                extra.append("amended by " + ", ".join(self._label(x) for x in d.amended_by))
            if d.amends:
                extra.append("amends " + ", ".join(doc_number(x) for x in d.amends))
            if not d.binding:
                extra.append("non-binding FAQ")
            status_lines.append(f"- {self._label(doc)} \"{d.title}\": {d.status}" + (f" ({'; '.join(extra)})" if extra else ""))
        lines = [f"{f['id']} [{self._label(f['chunk']['document'])}, p.{f['chunk']['page']}, {f['chunk']['status']}] "
                 f"{f['fact']}\n    source: \"{f['quote']}\"" for f in facts]
        asked = "\n".join(f"- {q}" for q in subq)
        return (f"<scenario>\n{scenario}\n</scenario>\n\nSearch sub-topics explored (for coverage context only; do NOT add open_questions for sub-topics the <scenario> itself did not ask):\n{asked}\n\nDocument status:\n"
                + "\n".join(status_lines) + "\n\nFacts:\n" + ("\n".join(lines) if lines else "(none found)"))

    @staticmethod
    def _has_content(draft: dict) -> bool:
        return any(isinstance(draft.get(k), list) and draft.get(k) for k in ("plan", "not_allowed"))

    @staticmethod
    def _facts_to_evidence(draft: dict, facts: list[dict]) -> dict:
        """Turn the draft's fact ids into evidence (chunk id + the already-verified quote); unknown ids are dropped."""
        by_id = {f["id"]: f for f in facts}
        out = dict(draft)
        for k in ("plan", "not_allowed"):
            items = []
            for it in draft.get(k, []) if isinstance(draft.get(k), list) else []:
                if not isinstance(it, dict):
                    continue
                ids = it.get("facts") if isinstance(it.get("facts"), list) else []
                ev = [{"chunk_id": by_id[str(i).strip()]["chunk"]["chunk_id"], "quote": by_id[str(i).strip()]["quote"]}
                      for i in ids if str(i).strip() in by_id][:3]
                items.append({**it, "evidence": ev})
            out[k] = items
        return out

    # -- neighbour expansion
    def _expand(self, chosen: list[dict], trace: Trace) -> list[dict]:
        """Add the chunks next to each selected chunk (same document). The fact a question needs is often in the
        neighbour of a chunk that ranked well (I-023). Selected chunks keep their place at the front."""
        n = self.cfg.expand_neighbours
        if n <= 0:
            return chosen
        out = list(chosen)
        have = {c["chunk_id"] for c in out}
        for c in chosen:
            for nb in self.retriever.neighbours(c["chunk_id"], n):
                if nb["chunk_id"] not in have and len(out) < self.cfg.max_total_chunks:
                    have.add(nb["chunk_id"])
                    out.append(nb)
                    trace.expanded.append(nb["chunk_id"])
        return out

    # -- second pass
    async def _complete(self, scenario, chosen, subq, draft: dict, req: RequestLedger, trace: Trace) -> dict:
        """Ask for items the draft missed and merge them in. Additive only; a failure keeps the first draft.
        The new items go through the same verbatim-quote and entailment checks as the draft."""
        def lst(d, k):
            return [x for x in (d.get(k) if isinstance(d.get(k), list) else []) if isinstance(x, dict)]
        summary = ["Current draft:"]
        for x in lst(draft, "plan"):
            summary.append(f"- PLAN: {x.get('step')}")
        for x in lst(draft, "not_allowed"):
            summary.append(f"- NOT ALLOWED: {x.get('what')}")
        for x in lst(draft, "open_questions"):
            summary.append(f"- OPEN: {x.get('question')}")
        user = self._draft_prompt(scenario, chosen, subq) + "\n\n" + "\n".join(summary)
        try:
            extra = await self._llm_json("complete", prompts.COMPLETE_SYSTEM, user, req, trace)
        except BudgetExceeded:
            raise
        except PlannerError:
            trace.complete_skipped = True
            return draft
        merged = {k: list(lst(draft, k)) for k in ("plan", "not_allowed", "open_questions")}
        have = {k: {collapse_ws(str(x.get("step") or x.get("what") or x.get("question") or "")).lower() for x in v}
                for k, v in merged.items()}
        for k in merged:
            for x in lst(extra, k)[:6]:
                key = collapse_ws(str(x.get("step") or x.get("what") or x.get("question") or "")).lower()
                if key and key not in have[k]:
                    have[k].add(key)
                    merged[k].append(x)
                    trace.complete_added += 1
        return merged

    # -- draft prompt
    def _draft_prompt(self, scenario: str, chosen: list[dict], subq: list[str] | None = None) -> str:
        docs = dict.fromkeys(c["document"] for c in chosen)
        status_lines = []
        for doc in docs:
            d = self.registry.get(doc)
            extra = []
            if d.superseded_by:
                extra.append("superseded by " + ", ".join(doc_number(x) for x in d.superseded_by))
            if d.amended_by:
                extra.append("amended by " + ", ".join(self._label(x) for x in d.amended_by))
            if d.amends:
                extra.append("amends " + ", ".join(doc_number(x) for x in d.amends))
            if not d.binding:
                extra.append("non-binding FAQ")
            status_lines.append(f"- {self._label(doc)} \"{d.title}\": {d.status}" + (f" ({'; '.join(extra)})" if extra else ""))
        blocks = [f"[CHUNK {c['chunk_id']}] document {self._label(c['document'])}, page {c['page']}, "
                  f"status {c['status']}\n{c['text'][:self.cfg.chunk_chars]}" for c in chosen]
        asked = ("\n\nQuestions to answer (each needs a plan step, a not_allowed item or an open question):\n"
                 + "\n".join(f"- {q}" for q in subq)) if subq else ""
        return (f"<scenario>\n{scenario}\n</scenario>{asked}\n\nDocument status:\n" + "\n".join(status_lines) +
                "\n\nEvidence chunks:\n\n" + "\n\n".join(blocks))

    # -- verify
    def _check_evidence(self, evs, allowed: dict[str, dict], trace: Trace) -> list[tuple[dict, str]]:
        """Keep only evidence whose chunk was shown to the model and whose quote is verbatim on that page."""
        kept = []
        for e in evs if isinstance(evs, list) else []:
            if not isinstance(e, dict):
                continue
            cid, quote = norm_chunk_id(e.get("chunk_id")), e.get("quote")
            chunk = allowed.get(cid) if cid else None
            if (chunk is None or not isinstance(quote, str)
                    or not quote_in_text(quote, self.retriever.page_text[(chunk["document"], chunk["page"])])):
                trace.dropped_evidence += 1
                continue
            kept.append((chunk, collapse_ws(quote)))
        return kept

    @staticmethod
    def _citations(kept) -> list[Citation]:
        seen, out = set(), []
        for chunk, quote in kept:
            key = (chunk["document"], chunk["page"], quote)
            if key not in seen:
                seen.add(key)
                out.append(Citation(document=chunk["document"], page=chunk["page"], quote=quote))
        return out

    async def _verify(self, draft: dict, allowed: dict, req: RequestLedger, trace: Trace):
        claims: list[dict] = []  # {"kind", "item", "text", "kept"}
        for item in draft.get("plan", []) if isinstance(draft.get("plan"), list) else []:
            if isinstance(item, dict) and item.get("step") and item.get("why"):
                claims.append({"kind": "plan", "item": item, "text": f"{item['step']} (because: {item['why']})"})
        for item in draft.get("not_allowed", []) if isinstance(draft.get("not_allowed"), list) else []:
            if isinstance(item, dict) and item.get("what"):
                claims.append({"kind": "not_allowed", "item": item,
                               "text": f"Not allowed: {item['what']}. Allowed alternative: {item.get('alternative', '')}"})
        for c in claims:  # deterministic check: chunk shown + quote verbatim on its page
            c["kept"] = self._check_evidence(c["item"].get("evidence"), allowed, trace)
            if not c["kept"]:
                c["drop_reason"] = "no verbatim evidence"
                trace.dropped_claims.append({"kind": c["kind"], "text": c["text"], "reason": "no verbatim evidence"})

        live = [c for c in claims if c["kept"]]
        if live:  # LLM check: does the quote actually support the claim?
            user = "\n\n".join(f"Item {i}\nClaim: {c['text']}\nQuote(s): " + " | ".join(q for _, q in c["kept"][:3])
                               for i, c in enumerate(live))
            out = await self._llm_json("verify", prompts.VERIFY_SYSTEM, user, req, trace)
            verdicts = {v.get("i"): v.get("verdict") for v in out.get("verdicts", []) if isinstance(v, dict)}
            for i, c in enumerate(live):
                if verdicts.get(i) == "unsupported":
                    c["drop_reason"] = "judged unsupported"
                    trace.dropped_claims.append({"kind": c["kind"], "text": c["text"], "reason": "judged unsupported"})
                    c["kept"] = []

        plan, not_allowed, open_q = [], [], []
        for c in claims:
            it = c["item"]
            if c["kept"]:
                cites = self._citations(c["kept"])
                if c["kind"] == "plan":
                    plan.append(PlanStep(step=collapse_ws(str(it["step"])), why=collapse_ws(str(it["why"])), citations=cites))
                else:
                    not_allowed.append(NotAllowed(what=collapse_ws(str(it["what"])),
                                                  alternative=collapse_ws(str(it.get("alternative", ""))), citations=cites))
            elif c.get("drop_reason") == "no verbatim evidence":
                open_q.append(OpenQuestion(
                    question=f"Could not be substantiated from the documents: {collapse_ws(c['text'])[:300]}",
                    why_unclear="The supporting quote could not be verified against the cited documents."))
        for q in draft.get("open_questions", []) if isinstance(draft.get("open_questions"), list) else []:
            if isinstance(q, dict) and q.get("question"):
                open_q.append(OpenQuestion(question=collapse_ws(str(q["question"])),
                                           why_unclear=collapse_ws(str(q.get("why_unclear", "")))))
        return plan, not_allowed, open_q
