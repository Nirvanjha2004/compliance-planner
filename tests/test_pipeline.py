"""Pipeline and API tests with a scripted fake provider (no network). Uses the real index and documents."""
import json
import re
from pathlib import Path

import httpx
import pytest

from conftest import make_cfg
from planner.api import AppState, create_app
from planner.config import Settings
from planner.cost import Ledger
from planner.fake_provider import FakeProvider
from planner.gateway import Gateway
from planner.parsing import parse_document
from planner.pipeline import Pipeline, PipelineConfig, extract_json, load_step_models
from planner.registry import Registry
from planner.retrieval import Retriever
from planner.textnorm import quote_in_text

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "data" / "index" / "vectors.npy").exists():
    pytest.skip("search index not built (python -m planner.ingest)", allow_module_level=True)

SCENARIO = "A stockbroker wants to let its retail clients run their own Python strategies through its trading API. What must it do?"


@pytest.fixture(scope="module")
def retriever():
    return Retriever()


def script(draft="good", verify="supported", analyze_ok=True, complete="empty", extract="good"):
    """Scripted replies keyed on the `[step: x]` tag in the system prompt."""
    def fn(body):
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        if "[step: analyze]" in system:
            if not analyze_ok:
                return "sorry, no json here"
            return json.dumps({"actors": ["stock broker"], "activities": ["client algos via API"],
                               "sub_questions": ["What must a broker do to offer API algo trading to retail clients?"],
                               "search_queries": ["retail client API algo broker responsibilities", "static IP whitelisted API key"]})
        if "[step: select]" in system:
            ids = re.findall(r"^\[([^\]]+)\]", user, re.M)[:3]
            return json.dumps({"selected": [{"id": i, "reason": "relevant"} for i in ids]})
        if "[step: extract]" in system:
            if extract == "garbage":
                return "no json"
            chunks = re.findall(r"\[CHUNK (\S+?)\][^\n]*\n(.*?)(?=\n\n\[CHUNK|\Z)", user, re.S)
            facts = [{"chunk_id": cid, "fact": "A rule.", "quote": " ".join(text.split()[:14])} for cid, text in chunks[:2]]
            if extract == "with_invented":
                facts.append({"chunk_id": chunks[0][0], "fact": "Invented.",
                              "quote": "Brokers shall pay a fee of one crore rupees to the Exchange for every algo"})
            return json.dumps({"facts": facts})
        if "[step: draft]" in system and "\nFacts:\n" in user:
            ids = re.findall(r"^(F\d+) ", user, re.M)
            use = ["F999"] if draft == "unknown_chunk" else ids[:2]
            if draft == "empty_always" or (draft == "empty_first" and "Reminder: your previous reply" not in user):
                return json.dumps({"plan": [], "not_allowed": [],
                                   "open_questions": [{"question": "Is a fee payable?", "why_unclear": "Silent."}]})
            return json.dumps({
                "plan": [{"step": "Register the algo with the exchange", "why": "Required.", "facts": use}],
                "not_allowed": [{"what": "Open APIs", "alternative": "Client-specific API key", "facts": use[:1]}],
                "open_questions": [{"question": "Is a fee payable?", "why_unclear": "Documents are silent."}]})
        if "[step: draft]" in system:
            chunks = re.findall(r"\[CHUNK (\S+?)\][^\n]*\n(.*?)(?=\n\n\[CHUNK|\Z)", user, re.S)
            cid, text = chunks[-1] if draft == "last_chunk" else chunks[0]
            words = text.split()
            quote = " ".join(words[:14])
            if draft in ("good", "last_chunk"):
                ev = [{"chunk_id": cid, "quote": quote}]
            elif draft == "invented_quote":
                ev = [{"chunk_id": cid, "quote": "Brokers shall pay a fee of one crore rupees to the Exchange for every algo"}]
            elif draft == "unknown_chunk":
                ev = [{"chunk_id": "99-p9-09", "quote": quote}]
            return json.dumps({
                "plan": [{"step": "Register the algo with the exchange", "why": "Required by the operational modalities.", "evidence": ev}],
                "not_allowed": [{"what": "Open APIs", "alternative": "Client-specific API key with whitelisted IP", "evidence": ev}],
                "open_questions": [{"question": "Is a fee payable?", "why_unclear": "Documents are silent."}]})
        if "[step: complete]" in system:
            if complete == "garbage":
                return "no json at all"
            if complete == "empty":
                return json.dumps({"plan": [], "not_allowed": [], "open_questions": []})
            chunks = re.findall(r"\[CHUNK (\S+?)\][^\n]*\n(.*?)(?=\n\n\[CHUNK|\Z)", user, re.S)
            cid, text = chunks[1] if len(chunks) > 1 else chunks[0]
            quote = " ".join(text.split()[:14])
            if complete == "invented":
                quote = "Brokers shall pay a fee of one crore rupees to the Exchange for every algo"
            step = "Register the algo with the exchange" if complete == "duplicate" else "Keep the second requirement"
            return json.dumps({"plan": [{"step": step, "why": "Stated in the chunk.", "evidence": [{"chunk_id": cid, "quote": quote}]}],
                               "not_allowed": [], "open_questions": []})
        if "[step: verify]" in system:
            n = len(re.findall(r"^Item \d+", user, re.M))
            return json.dumps({"verdicts": [{"i": i, "verdict": verify} for i in range(n)]})
        return "{}"
    return fn


@pytest.fixture
def make_app(retriever):
    def _make(fake: FakeProvider, models=None, mode="select", **settings_kw):
        import httpx as hx
        models = models or [make_cfg("small", price=(0.075, 0.3)), make_cfg("big", price=(0.15, 0.6))]
        s = Settings(max_cost_per_request_usd=settings_kw.pop("per_request", 1.0),
                     total_budget_usd=settings_kw.pop("total", 50.0), backoff_base_s=0.001, backoff_cap_s=0.005, **settings_kw)
        led = Ledger(s.total_budget_usd, s.max_cost_per_request_usd)
        gw = Gateway({m.id: m for m in models}, s, led, hx.AsyncClient(transport=hx.ASGITransport(app=fake.app)))
        cfg = PipelineConfig.load()
        cfg.rerank = False   # unit tests must not need the reranker model
        # select mode is tested with the second pass on; extract mode is the configured default
        cfg.steps = (["analyze", "select", "draft", "complete", "verify"] if mode == "select"
                     else ["analyze", "extract", "draft", "verify"])
        pipe = Pipeline(gw, retriever, Registry.load(), cfg, load_step_models(gw, cfg.steps, ROOT / "nope.yaml"))
        return pipe, gw, led, AppState(s, led, gw, pipe, 60.0)
    return _make


def scripted_fake(**kw):
    fp = FakeProvider()
    for m in ("small", "big"):
        fp.set(m, reply_fn=script(**kw), overhead_tokens=40, out_tokens=150)
    return fp


async def test_happy_path_every_citation_is_verbatim_on_the_real_page(make_app):
    pipe, gw, led, _ = make_app(scripted_fake())
    req = led.open_request()
    out, trace = await pipe.run(SCENARIO, req)
    assert out.plan and out.not_allowed and out.open_questions
    assert trace.dropped_claims == [] and trace.dropped_evidence == 0
    for c in [c for p in out.plan for c in p.citations] + [c for n in out.not_allowed for c in n.citations]:
        pages = {p.page: p.text for p in parse_document(ROOT / "data" / "documents" / c.document)}
        assert c.page in pages and quote_in_text(c.quote, pages[c.page])   # checked against the raw PDF text
    assert out.usage.cost_usd == req.cost_usd == led.spent / 1_000_000 and led.reserved == 0
    assert [m.step for m in out.usage.models] == ["analyze", "select", "draft", "complete", "verify"]
    assert out.usage.input_tokens > 0 and out.usage.latency_ms >= 0


async def test_invented_quote_is_dropped_and_reported_as_unsubstantiated(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(draft="invented_quote"))
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert out.plan == [] and out.not_allowed == []
    assert len(trace.dropped_claims) == 2 and trace.dropped_evidence == 2
    texts = [q.question for q in out.open_questions]
    assert any("Could not be substantiated" in t for t in texts) and any("fee payable" in t for t in texts)


async def test_unknown_chunk_id_is_dropped(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(draft="unknown_chunk"))
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert out.plan == [] and trace.dropped_evidence == 2


async def test_claims_judged_unsupported_are_dropped(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(verify="unsupported"))
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert out.plan == [] and out.not_allowed == [] and len(trace.dropped_claims) == 2
    assert not any("Could not be substantiated" in q.question for q in out.open_questions)


async def test_partial_verdict_is_kept(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(verify="partial"))
    out, _ = await pipe.run(SCENARIO, led.open_request())
    assert len(out.plan) == 1


async def test_analyze_failure_raises_clean_error_never_silent_drop(make_app):
    from planner.errors import UpstreamError
    pipe, gw, led, _ = make_app(scripted_fake(analyze_ok=False))
    with pytest.raises(UpstreamError):
        await pipe.run(SCENARIO, led.open_request())


async def test_invalid_json_is_repaired_once(make_app):
    fp = scripted_fake()
    good = fp.behaviors["big"].reply_fn
    calls = {"n": 0}

    def flaky(body):
        if "[step: draft]" in body["messages"][0]["content"] and calls["n"] == 0:
            calls["n"] += 1
            return "Here is the plan: not json"
        return good(body)
    for m in ("small", "big"):
        fp.set(m, reply_fn=flaky)
    pipe, gw, led, _ = make_app(fp)
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert out.plan and trace.repairs == 1


def test_extract_json_handles_fences_and_chatter():
    assert extract_json('Sure!\n```json\n{"a": {"b": "}"}, "c": [1]}\n```\nbye') == {"a": {"b": "}"}, "c": [1]}
    with pytest.raises(ValueError):
        extract_json("no json")


# ------------------------------------------------------------------ HTTP API

async def client(app_state):
    app = create_app(app_state)
    await app.router.startup() if False else None
    app.state.s = app_state
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t")


async def test_api_200_shape_and_headers(make_app):
    _, _, led, st = make_app(scripted_fake())
    async with await client(st) as c:
        r = await c.post("/v1/plan", json={"scenario": SCENARIO, "max_cost_usd": 0.05})
        assert r.status_code == 200 and r.headers["x-request-id"]
        body = r.json()
        assert set(body) == {"plan", "not_allowed", "open_questions", "usage"}
        assert set(body["plan"][0]) == {"step", "why", "citations"}
        assert set(body["plan"][0]["citations"][0]) == {"document", "page", "quote"}
        assert set(body["usage"]) == {"cost_usd", "input_tokens", "output_tokens", "latency_ms", "models"}
        assert (await c.get("/healthz")).json()["status"] == "ok"
        assert (await c.get("/v1/usage")).json()["spent_usd"] > 0


@pytest.mark.parametrize("payload", [{"scenario": ""}, {"scenario": "   "}, {}, {"scenario": "x", "max_cost_usd": -1},
                                      {"scenario": "x" * 4001}])
async def test_api_rejects_bad_requests_with_error_body(make_app, payload):
    _, _, _, st = make_app(scripted_fake())
    async with await client(st) as c:
        r = await c.post("/v1/plan", json=payload)
        assert r.status_code == 422 and r.json()["error"]["type"] == "invalid_request" and r.json()["error"]["message"]


async def test_api_budget_cap_returns_402_and_spends_nothing_beyond_it(make_app):
    pipe, gw, led, st = make_app(scripted_fake(), models=[make_cfg("small", price=(500, 500)), make_cfg("big", price=(900, 900))])
    async with await client(st) as c:
        r = await c.post("/v1/plan", json={"scenario": SCENARIO, "max_cost_usd": 0.01})
        assert r.status_code == 402 and r.json()["error"]["type"] == "budget_exceeded"
        assert led.spent <= 10_000 and led.reserved == 0


async def test_api_total_budget_env_cap_returns_402(make_app):
    _, _, led, st = make_app(scripted_fake(), total=0.0005)
    async with await client(st) as c:
        codes = [(await c.post("/v1/plan", json={"scenario": SCENARIO})).status_code for _ in range(3)]
        assert 402 in codes and led.spent <= led.total_budget and led.reserved == 0


async def test_api_provider_outage_returns_502_with_clean_body(make_app):
    fp = scripted_fake()
    fp.set("small", always="500")
    fp.set("big", always="500")
    _, _, led, st = make_app(fp, max_attempts=1)
    async with await client(st) as c:
        r = await c.post("/v1/plan", json={"scenario": SCENARIO})
        assert r.status_code == 502 and r.json()["error"]["type"] == "upstream_error"
        assert "Traceback" not in r.text and led.reserved == 0


async def test_api_25_parallel_requests_all_succeed_with_exact_totals(make_app):
    import asyncio
    _, _, led, st = make_app(scripted_fake())
    async with await client(st) as c:
        rs = await asyncio.gather(*(c.post("/v1/plan", json={"scenario": SCENARIO}) for _ in range(25)))
    assert all(r.status_code == 200 for r in rs)
    assert abs(sum(r.json()["usage"]["cost_usd"] for r in rs) - led.spent / 1e6) < 1e-9
    assert led.input_tokens == sum(r.json()["usage"]["input_tokens"] for r in rs) and led.reserved == 0


def test_chunk_ids_with_unicode_hyphens_and_brackets_are_normalised():
    from planner.pipeline import norm_chunk_id
    assert norm_chunk_id("01‑p2‑02") == "01-p2-02"
    assert norm_chunk_id("[CHUNK 05-p11-03]") == "05-p11-03"
    assert norm_chunk_id(" 11-P48-01 ") == "11-p48-01"
    assert norm_chunk_id(None) is None and norm_chunk_id(7) is None


def test_best_snippet_shows_the_sentence_that_matches_the_question():
    from planner.pipeline import _terms, best_snippet
    text = ("8.4.5. Allotment of Algo ID to Trading Member - Upon processing of the application a unique Algo Id "
            "will be allotted for the registered strategy as per TAT defined above. " + "Filler sentence about forms. " * 12 +
            "8.4.6. For orders being sent beyond 10 OPS, members are required to register the algos developed by clients.")
    terms = _terms(["Is registration needed above the 10 OPS threshold?"])
    snip = best_snippet(text, terms, 200)
    assert "10 OPS" in snip and len(snip) <= 200 + 2
    assert best_snippet("short text", terms, 200) == "short text"
    assert best_snippet(text, set(), 50) == text[:50]          # no terms: falls back to the opening


async def test_select_cannot_remove_the_top_ranked_chunks(make_app):
    """A select step that picks only the LAST candidate must still leave the top-ranked chunks in the evidence."""
    def pick_last(body):
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        if "[step: select]" in system:
            ids = re.findall(r"^\[([^\]]+)\]", user, re.M)
            return json.dumps({"selected": [{"id": ids[-1], "reason": "x"}]})
        return script()(body)
    fp = FakeProvider()
    for m in ("small", "big"):
        fp.set(m, reply_fn=pick_last, overhead_tokens=40, out_tokens=150)
    pipe, gw, led, _ = make_app(fp)
    out, trace = await pipe.run(SCENARIO, led.open_request())
    n = pipe.cfg.always_top
    assert n > 0 and trace.selected[:n] == trace.candidates[:n]
    assert trace.candidates[-1] in trace.selected and len(trace.selected) <= pipe.cfg.max_selected


def test_fuse_blends_search_and_reranker_orders_and_keeps_the_superseded_demotion():
    from planner.rerank import fuse
    chunks = [{"chunk_id": f"c{i}", "status": "in_force"} for i in range(4)]
    # the reranker loves c3 (last by search): fused order must lift it above c1 and c2 but keep c0 competitive
    out = [c["chunk_id"] for c in fuse(chunks, [0.1, 0.0, 0.0, 9.0])]
    assert out.index("c3") < out.index("c1") and out.index("c3") < out.index("c2")
    # a superseded chunk the reranker likes still drops below an equally ranked in-force one
    chunks = [{"chunk_id": "old", "status": "superseded"}, {"chunk_id": "new", "status": "in_force"}]
    assert [c["chunk_id"] for c in fuse(chunks, [5.0, 5.0])][0] == "new"
    assert fuse(chunks[:1], [1.0]) == chunks[:1]


async def test_second_pass_adds_a_missing_item_that_is_verified_like_the_rest(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(complete="add"))
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.complete_added == 1
    assert [p.step for p in out.plan] == ["Register the algo with the exchange", "Keep the second requirement"]
    assert all(p.citations for p in out.plan)


async def test_second_pass_cannot_smuggle_in_an_invented_quote(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(complete="invented"))
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.complete_added == 1                      # it was merged, then the quote check dropped it
    assert [p.step for p in out.plan] == ["Register the algo with the exchange"]
    assert any(c["reason"] == "no verbatim evidence" for c in trace.dropped_claims)
    assert any("Keep the second requirement" in q.question for q in out.open_questions)  # never silently lost


async def test_second_pass_failure_keeps_the_first_draft(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(complete="garbage"))
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.complete_skipped and trace.complete_added == 0
    assert [p.step for p in out.plan] == ["Register the algo with the exchange"]


async def test_second_pass_does_not_repeat_an_item_already_in_the_draft(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(complete="duplicate"))
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.complete_added == 0 and len(out.plan) == 1


async def test_second_pass_is_off_when_the_step_is_not_configured(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(complete="add"))
    pipe.cfg.steps = [x for x in pipe.cfg.steps if x != "complete"]
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.complete_added == 0 and "complete" not in [m.step for m in out.usage.models]


def test_retriever_neighbours_are_adjacent_same_document_chunks(retriever):
    c = retriever.chunks[10]
    nb = retriever.neighbours(c["chunk_id"], 1)
    assert 1 <= len(nb) <= 2 and all(n["document"] == c["document"] for n in nb)
    assert {n["chunk_id"] for n in nb} <= {retriever.chunks[9]["chunk_id"], retriever.chunks[11]["chunk_id"]}
    assert retriever.neighbours("no-such-chunk") == []
    first = retriever.chunks[0]
    assert all(n["document"] == first["document"] for n in retriever.neighbours(first["chunk_id"], 3))  # never crosses documents


async def test_expansion_gives_draft_the_neighbours_and_their_quotes_verify(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(draft="last_chunk"))
    pipe.cfg.expand_neighbours = 1
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.expanded and not set(trace.expanded) & set(trace.selected)
    assert out.plan and trace.dropped_claims == []        # the quote came from the LAST (a neighbour) chunk and verified


async def test_expansion_off_adds_nothing_and_cap_is_respected(make_app):
    pipe, gw, led, _ = make_app(scripted_fake())
    pipe.cfg.expand_neighbours = 0
    _, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.expanded == []
    pipe2, gw2, led2, _ = make_app(scripted_fake())
    pipe2.cfg.expand_neighbours, pipe2.cfg.max_total_chunks = 2, len(trace.selected) + 3
    _, trace2 = await pipe2.run(SCENARIO, led2.open_request())
    assert len(trace2.expanded) == 3


class DictCache(dict):
    def put(self, k, v):
        self[k] = v


async def test_step_cache_reuses_unchanged_steps_and_replays_their_cost(make_app):
    from planner.pipeline import StepModel
    pipe, gw, led, _ = make_app(scripted_fake())
    pipe.step_cache = DictCache()
    r1 = led.open_request()
    _, t1 = await pipe.run(SCENARIO, r1)
    n_steps = len(pipe.cfg.steps)
    assert t1.cache_hits == 0 and t1.cache_misses == n_steps and set(t1.step_cost) == set(pipe.cfg.steps)
    # the same run again: every LLM step is a hit, nothing is spent, and the replayed per-step costs add up the same
    r2 = led.open_request()
    _, t2 = await pipe.run(SCENARIO, r2)
    assert t2.cache_hits == n_steps and r2.cost_usd == 0
    assert sum(t2.step_cost.values()) == pytest.approx(sum(t1.step_cost.values()))
    assert sum(t1.step_cost.values()) == pytest.approx(r1.cost_usd, abs=1e-5)
    # only the draft model changes: analyze and select are re-used, draft is paid for again
    pipe.step_models["draft"] = StepModel("small")
    r3 = led.open_request()
    _, t3 = await pipe.run(SCENARIO, r3)
    assert t3.cache_hits >= 2 and t3.cache_misses >= 1 and r3.cost_usd > 0
    assert "draft" in t3.step_cost and r3.cost_usd < r1.cost_usd


async def test_no_step_cache_means_nothing_is_cached(make_app):
    pipe, gw, led, _ = make_app(scripted_fake())
    _, t = await pipe.run(SCENARIO, led.open_request())
    assert pipe.step_cache is None and t.cache_hits == 0


# ---------------------------------------------------------------- extract mode (I-029)

async def test_extract_mode_cites_only_verified_facts(make_app):
    fp = FakeProvider()
    for m in ("small", "big"):
        fp.set(m, reply_fn=script(extract="with_invented"), overhead_tokens=40, out_tokens=150)
    pipe, gw, led, _ = make_app(fp, mode="extract")
    req = led.open_request()
    out, trace = await pipe.run(SCENARIO, req)
    assert out.plan and out.not_allowed and trace.facts
    assert trace.facts_dropped >= 1                     # the invented quotes never reach draft
    assert all(f["fact"] != "Invented." for f in trace.facts)
    for c in [c for p in out.plan for c in p.citations]:
        pages = {p.page: p.text for p in parse_document(ROOT / "data" / "documents" / c.document)}
        assert quote_in_text(c.quote, pages[c.page])
    assert [m.step for m in out.usage.models] == ["analyze", "extract", "draft", "verify"]
    assert out.usage.cost_usd == req.cost_usd and led.reserved == 0
    assert abs(sum(trace.step_cost.values()) - req.cost_usd) < 1e-5   # parallel extract calls are not double counted


async def test_extract_mode_unknown_fact_id_is_dropped(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(draft="unknown_chunk"), mode="extract")
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert out.plan == [] and out.not_allowed == [] and len(trace.dropped_claims) == 2


async def test_extract_mode_failed_extraction_raises_error_never_returns_answer_with_missing_rules(make_app):
    """MUST 5: If an extract batch fails across all models, fail cleanly with a typed error instead of returning missing rules."""
    from planner.errors import UpstreamError
    pipe, gw, led, _ = make_app(scripted_fake(extract="garbage"), mode="extract")
    with pytest.raises(UpstreamError):
        await pipe.run(SCENARIO, led.open_request())


async def test_extract_mode_25_parallel_requests_never_drop_a_batch_even_when_primary_hangs(make_app):
    """MUST 5 + SHOULD 8: 25 parallel requests in extract mode when primary hangs all finish with complete rules via backup."""
    import asyncio
    fp = scripted_fake()
    fp.set("big", always="hang")  # primary model hangs forever!
    models = [make_cfg("big", price=(0.3, 1.2), timeout_s=0.05), make_cfg("small", price=(0.1, 0.4), timeout_s=1.0)]
    _, _, led, st = make_app(fp, models=models, mode="extract")
    async with await client(st) as c:
        rs = await asyncio.gather(*(c.post("/v1/plan", json={"scenario": SCENARIO}) for _ in range(25)))
    assert all(r.status_code == 200 for r in rs)
    assert all(len(r.json()["plan"]) >= 1 for r in rs)
    assert led.reserved == 0


async def test_empty_plan_with_facts_is_retried_once(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(draft="empty_first"), mode="extract")
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.empty_plan_retries == 1 and out.plan and out.plan[0].citations


async def test_empty_plan_retry_happens_only_once(make_app):
    pipe, gw, led, _ = make_app(scripted_fake(draft="empty_always"), mode="extract")
    out, trace = await pipe.run(SCENARIO, led.open_request())
    assert trace.empty_plan_retries == 1 and out.plan == [] and out.open_questions
