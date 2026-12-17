import asyncio
from decimal import Decimal

import pytest

from conftest import make_cfg
from planner.config import ConfigError, load_models
from planner.cost import call_cost_micro
from planner.errors import BudgetExceeded, RateLimited, UpstreamError, UpstreamTimeout

SYS, USER = "You are a test.", "Say ok."


async def run(gw, ledger, chain, *, max_tokens=50, cap=None, step="draft"):
    req = ledger.open_request(cap)
    res = await gw.complete(step=step, chain=chain, system=SYS, user=USER, max_tokens=max_tokens,
                            temperature=0.0, request=req)
    return res, req


async def test_openai_call_returns_text_usage_and_exact_cost(fake, build):
    fake.set("a", reply="hello", in_tokens=100, out_tokens=40)
    gw, led = build([make_cfg("a", price=(0.15, 0.60))])
    res, req = await run(gw, led, ["a"])
    assert res.text == "hello" and (res.input_tokens, res.output_tokens) == (100, 40)
    assert req.spent == led.spent == call_cost_micro(100, 40, Decimal("0.15"), Decimal("0.60")) == 39
    assert led.reserved == 0


async def test_anthropic_adapter_works_the_same_way(fake, build):
    fake.set("c", reply="hi", in_tokens=10, out_tokens=5)
    gw, led = build([make_cfg("c", api="anthropic", price=(3, 15))])
    res, req = await run(gw, led, ["c"])
    assert res.text == "hi" and req.spent == 10 * 3 + 5 * 15


async def test_429_is_retried_with_backoff_then_succeeds(fake, build):
    fake.set("a", faults=["429", "429"])
    gw, led = build([make_cfg("a")])
    res, req = await run(gw, led, ["a"])
    assert res.attempts == 3 and not res.fell_back and len(req.calls) == 1
    assert led.reserved == 0


async def test_500s_exhaust_retries_then_fall_back_to_second_model(fake, build):
    fake.set("a", always="500")
    fake.set("b", reply="from b")
    gw, led = build([make_cfg("a"), make_cfg("b")])
    res, req = await run(gw, led, ["a", "b"])
    assert res.model_id == "b" and res.fell_back and res.text == "from b"
    assert [c.model for c in req.calls] == ["b"]  # failed attempts cost nothing
    assert led.reserved == 0


async def test_timeout_falls_back_and_bills_only_input_side(fake, build):
    fake.set("a", faults=["hang", "hang", "hang"])
    fake.set("b", reply="ok b")
    gw, led = build([make_cfg("a", timeout_s=0.05), make_cfg("b")], max_attempts=3)
    res, req = await run(gw, led, ["a", "b"])
    assert res.model_id == "b"
    timed_out = [c for c in req.calls if c.model == "a"]
    assert timed_out and all(c.output_tokens == 0 and c.estimated for c in timed_out)
    assert led.reserved == 0


async def test_bad_key_is_not_retried_and_falls_back(fake, build):
    fake.set("a", always="401")
    gw, led = build([make_cfg("a"), make_cfg("b")])
    res, _ = await run(gw, led, ["a", "b"])
    assert res.model_id == "b"
    assert sum(1 for _ in fake.log) == 1  # model a never produced an accepted request, b answered once


async def test_non_json_body_and_empty_completion_are_retried_and_empty_cost_is_counted(fake, build):
    fake.set("a", faults=["bad_json", "empty"], reply="finally", in_tokens=50, out_tokens=20)
    gw, led = build([make_cfg("a", price=(1.0, 2.0))])
    res, req = await run(gw, led, ["a"])
    assert res.text == "finally" and res.attempts == 3
    # Attempt 1 ("bad_json") had no usage; Attempt 2 ("empty") AND Attempt 3 ("finally") both consumed tokens and MUST be billed
    assert len(req.calls) == 2
    assert req.spent == led.spent == 2 * (50 * 1 + 20 * 2)
    assert led.input_tokens == 100 and led.output_tokens == 40
    assert led.reserved == 0


async def test_hanging_primary_fails_over_on_first_timeout_and_cools_for_later_steps(fake, build):
    """SHOULD 8: When primary hangs and a backup exists, fail over after 1 timeout and skip primary on later steps."""
    fake.set("a", always="hang")
    fake.set("b", reply="from backup", in_tokens=20, out_tokens=10)
    gw, led = build([make_cfg("a", timeout_s=0.08), make_cfg("b")], max_attempts=3, breaker_threshold=3)
    req = led.open_request()
    import time as _t
    t0 = _t.monotonic()
    for step in ("analyze", "extract", "draft", "verify"):
        res = await gw.complete(step=step, chain=["a", "b"], system=SYS, user=USER, max_tokens=30,
                                temperature=0.0, request=req)
        assert res.model_id == "b"
    elapsed = _t.monotonic() - t0
    # Only step 1 waited 0.08s on 'a' once; steps 2..4 skipped 'a' via tripped breaker (< 0.25s total, not 12 x 0.08s = 0.96s)
    assert elapsed < 0.25
    assert [c.model for c in req.calls] == ["a", "b", "b", "b", "b"]
    assert gw.breakers["a"].cooling()
    assert led.reserved == 0


async def test_all_models_failing_gives_a_clean_typed_error(fake, build):
    fake.set("a", always="500")
    fake.set("b", always="500")
    gw, led = build([make_cfg("a"), make_cfg("b")])
    with pytest.raises(UpstreamError) as ei:
        await run(gw, led, ["a", "b"])
    assert "a:" in ei.value.message and "b:" in ei.value.message and ei.value.status == 502
    assert led.reserved == 0 and led.spent == 0


async def test_all_models_rate_limited_gives_429_error(fake, build):
    fake.set("a", always="429")
    gw, led = build([make_cfg("a")])
    with pytest.raises(RateLimited):
        await run(gw, led, ["a"])


async def test_all_models_timing_out_gives_504_error(fake, build):
    fake.set("a", always="hang")
    gw, led = build([make_cfg("a", timeout_s=0.03)], max_attempts=1)
    with pytest.raises(UpstreamTimeout):
        await run(gw, led, ["a"])


async def test_per_request_cap_fails_cleanly_before_any_call(fake, build):
    gw, led = build([make_cfg("a", price=(1000, 1000))])  # expensive: reservation of one call is large
    with pytest.raises(BudgetExceeded) as ei:
        await run(gw, led, ["a"], cap=0.001)
    assert ei.value.scope == "request" and ei.value.status == 402
    assert fake.log == [] and led.spent == 0 and led.reserved == 0


async def test_a_lying_provider_overshoots_by_at_most_one_call_then_is_calibrated(fake, build):
    fake.set("a", in_tokens=500, out_tokens=10)  # reports 20x more prompt tokens than we estimate
    gw, led = build([make_cfg("a", price=(10, 10))], total_budget=0.02)
    spent_per_call = []
    for _ in range(40):
        before = led.spent
        try:
            await run(gw, led, ["a"], max_tokens=10)
        except BudgetExceeded:
            break
        spent_per_call.append(led.spent - before)
    assert led.overruns <= 1                      # only the first call was under-reserved
    assert led.spent <= led.total_budget + max(spent_per_call)
    assert gw.input_scale["a"] > 5                # and the gateway learned the real ratio


async def test_total_budget_is_never_exceeded_across_many_calls(fake, build):
    fake.set("a", out_tokens=100)  # input usage derived from the prompt, as a real provider would
    gw, led = build([make_cfg("a", price=(10, 10))], total_budget=0.02)  # 20_000 micro-dollars
    done = refused = 0
    for _ in range(40):
        try:
            await run(gw, led, ["a"], max_tokens=100)
            done += 1
        except BudgetExceeded as e:
            assert e.scope == "total"
            refused += 1
    assert done > 0 and refused > 0
    assert led.spent <= led.total_budget and led.reserved == 0


async def test_failures_do_not_leak_reservations(fake, build):
    fake.set("a", always="500")
    gw, led = build([make_cfg("a")])
    for _ in range(5):
        with pytest.raises(UpstreamError):
            await run(gw, led, ["a"])
    assert led.reserved == 0


async def test_circuit_breaker_skips_a_dead_model_after_repeated_failures(fake, build):
    fake.set("a", always="500")
    fake.set("b", reply="b ok")
    gw, led = build([make_cfg("a"), make_cfg("b")], max_attempts=1, breaker_threshold=3, breaker_cool_s=60)
    for _ in range(3):
        res, _ = await run(gw, led, ["a", "b"])
        assert res.model_id == "b"
    assert gw.breakers["a"].cooling()
    res, _ = await run(gw, led, ["a", "b"])
    assert res.model_id == "b" and not res.fell_back  # a was skipped, b treated as first choice


async def test_parallel_load_respects_provider_limits_and_totals_are_exact(fake, build):
    """50 requests at once against a provider that allows 10 requests per (1s) window."""
    fake.set("a", rpm=10, window_s=1.0, in_tokens=50, out_tokens=10, latency_s=0.01)
    gw, led = build([make_cfg("a", price=(1, 2), rpm=10)], rate_window_s=1.0, rate_wait_max_s=60, max_concurrency=25)

    async def one(i):
        req = led.open_request()
        res = await gw.complete(step="draft", chain=["a"], system=SYS, user=f"{USER} {i}", max_tokens=20,
                                temperature=0.0, request=req)
        return res, req

    results = await asyncio.gather(*(one(i) for i in range(50)))
    assert fake.violations.get("a", 0) == 0  # the provider's own limit was never breached
    assert len(fake.log) == 50
    assert fake.max_in_flight <= 25
    assert led.spent == sum(r.spent for _, r in results) == 50 * (50 * 1 + 10 * 2)
    assert led.input_tokens == 50 * 50 and led.output_tokens == 50 * 10
    assert led.reserved == 0


async def test_parallel_load_with_a_flaky_primary_still_completes_everything(fake, build):
    fake.set("a", faults=["500"] * 20, reply="a")
    fake.set("b", reply="b")
    gw, led = build([make_cfg("a"), make_cfg("b")], max_attempts=2)
    reqs = [led.open_request() for _ in range(30)]
    out = await asyncio.gather(*(gw.complete(step="s", chain=["a", "b"], system=SYS, user=USER, max_tokens=20,
                                             temperature=0, request=r) for r in reqs))
    assert len(out) == 30 and all(o.text in ("a", "b") for o in out)
    assert led.spent == sum(r.spent for r in reqs) and led.reserved == 0


def test_chain_puts_primary_first_then_fallbacks_then_cheapest_rest(build):
    models = [make_cfg("big", price=(5, 5)), make_cfg("mid", price=(2, 2)), make_cfg("tiny", price=(1, 1)),
              make_cfg("x", price=(3, 3))]
    gw, _ = build(models)
    assert gw.chain_for("big") == ["big", "tiny", "mid", "x"]
    assert gw.chain_for("big", ["x"]) == ["big", "x", "tiny", "mid"]


def test_config_loads_and_swapping_a_model_needs_only_yaml(tmp_path):
    base = """
models:
  - id: one
    api: openai
    base_url: http://h/v1
    api_key_env: K
    model: m1
    price_per_million_tokens: {input: 0.1, output: 0.2}
    limits: {requests_per_minute: 5, tokens_per_minute: 1000}
"""
    p = tmp_path / "models.yaml"
    p.write_text(base)
    assert list(load_models(p)) == ["one"]
    p.write_text(base + base.replace("one", "two").replace("models:", "").replace("m1", "m2").replace("openai", "anthropic"))
    models = load_models(p)
    assert list(models) == ["one", "two"] and models["two"].api == "anthropic"


@pytest.mark.parametrize("patch,msg", [
    ("api: openai", "api: grpc"), ("id: one", "id: one\n  - id: one"),
])
def test_config_errors_name_the_problem(tmp_path, patch, msg):
    text = """
models:
  - id: one
    api: openai
    base_url: http://h/v1
    api_key_env: K
    model: m1
    price_per_million_tokens: {input: 0.1, output: 0.2}
    limits: {requests_per_minute: 5, tokens_per_minute: 1000}
"""
    p = tmp_path / "m.yaml"
    p.write_text(text.replace(patch, msg))
    with pytest.raises(ConfigError):
        load_models(p)


def test_real_models_yaml_is_valid():
    models = load_models()
    assert {"gpt-oss-20b", "qwen-27b", "gpt-oss-120b"} <= set(models)
    assert all(m.tpm == 8000 for m in models.values() if m.id.startswith("gpt-oss") or m.id == "qwen-27b")
    assert {"gemini-3.1-lite", "gemini-3.5-lite", "gemini-3.5-flash"} <= set(models)
    assert models["gemini-3.5-flash"].rpm == 5


async def test_when_every_model_is_merely_busy_the_request_queues_instead_of_failing(fake, build):
    """Both models allow 1 request per 0.3s window. A burst of 4 must all succeed (queued), not raise rate_limited."""
    for m in ("a", "b"):
        fake.set(m, rpm=1, window_s=0.3)
    gw, led = build([make_cfg("a", rpm=1), make_cfg("b", rpm=1)], rate_window_s=0.3,
                    rate_fallback_wait_s=0.05, rate_wait_max_s=20)
    reqs = [led.open_request() for _ in range(4)]
    out = await asyncio.gather(*(gw.complete(step="s", chain=["a", "b"], system=SYS, user=USER, max_tokens=10,
                                             temperature=0, request=r) for r in reqs))
    assert len(out) == 4 and fake.violations == {} and led.reserved == 0


async def test_busy_for_longer_than_the_queue_limit_raises_rate_limited(fake, build):
    gw, led = build([make_cfg("a", rpm=1)], rate_window_s=30, rate_fallback_wait_s=0.01, rate_wait_max_s=0.05)
    await run(gw, led, ["a"])
    with pytest.raises(RateLimited):
        await run(gw, led, ["a"])
    assert led.reserved == 0


def test_strict_chain_has_no_implicit_fallbacks(build):
    models = [make_cfg("big", price=(5, 5)), make_cfg("mid", price=(2, 2)), make_cfg("tiny", price=(1, 1))]
    gw, _ = build(models)
    gw.strict_chain = True
    assert gw.chain_for("big") == ["big"]
    assert gw.chain_for("big", ["mid"]) == ["big", "mid"]


def test_hidden_thinking_tokens_are_billed_as_output():
    from planner.adapters import parse_openai_usage
    assert parse_openai_usage({"prompt_tokens": 8, "completion_tokens": 1, "total_tokens": 82}) == (8, 74)
    assert parse_openai_usage({"prompt_tokens": 8, "completion_tokens": 5, "total_tokens": 13}) == (8, 5)
    assert parse_openai_usage({}) == (None, None)


async def test_anthropic_section_4_1_v1_base_url_resolves_to_v1_messages(fake, build, tmp_path):
    """Section 4.1 specifies `base_url: https://.../v1` for all models; Anthropic must NOT hit /v1/v1/messages."""
    p = tmp_path / "models.yaml"
    p.write_text("""
models:
  - id: claude-paid
    api: anthropic
    base_url: http://fake/v1
    api_key_env: FAKE_KEY
    model: claude-sonnet-4-20250514
    price_per_million_tokens: {input: 3.0, output: 15.0}
    limits: {requests_per_minute: 60, tokens_per_minute: 100000}
""")
    cfg = load_models(p)["claude-paid"]
    assert cfg.max_output_tokens is None
    fake.set("claude-sonnet-4-20250514", reply="claude ok", in_tokens=100, out_tokens=50)
    gw, led = build([cfg])
    res, _ = await run(gw, led, ["claude-paid"], max_tokens=4500)
    assert res.text == "claude ok"


async def test_openai_reasoning_and_400_param_adaptation_with_section_4_1_fields_only(tmp_path):
    """New OpenAI models added with only section 4.1 fields work even when rejecting max_tokens and temperature."""
    import httpx as hx
    from planner.config import Settings
    from planner.cost import Ledger
    from planner.gateway import Gateway

    p = tmp_path / "models.yaml"
    p.write_text("""
models:
  - id: o4
    api: openai
    base_url: http://custom-proxy/v1
    api_key_env: FAKE_KEY
    model: o4-mini
    price_per_million_tokens: {input: 1.10, output: 4.40}
    limits: {requests_per_minute: 60, tokens_per_minute: 100000}
  - id: custom-new
    api: openai
    base_url: http://custom-proxy/v1
    api_key_env: FAKE_KEY
    model: nubra-proprietary-reasoner
    price_per_million_tokens: {input: 2.00, output: 8.00}
    limits: {requests_per_minute: 60, tokens_per_minute: 100000}
""")
    models = load_models(p)
    assert models["o4"].max_tokens_param == "max_completion_tokens" and models["o4"].supports_temperature is False

    seen_bodies = []

    def handler(request: hx.Request) -> hx.Response:
        import json as _json
        body = _json.loads(request.content)
        seen_bodies.append(body)
        if "max_tokens" in body:
            return hx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead."}})
        if "temperature" in body:
            return hx.Response(400, json={"error": {"message": "Unsupported value: 'temperature' does not support 0.0 with this model. Only the default (1) value is supported."}})
        assert body["max_completion_tokens"] == 4500  # not silently clamped to 2048
        return hx.Response(200, json={"choices": [{"message": {"content": "adapted ok"}}],
                                      "usage": {"prompt_tokens": 50, "completion_tokens": 25}})

    s = Settings.from_env()
    assert s.max_cost_per_request_usd >= 0.50  # default allows normal paid models (~$0.30/answer)
    led = Ledger(s.total_budget_usd, s.max_cost_per_request_usd)
    gw = Gateway(models, s, led, hx.AsyncClient(transport=hx.MockTransport(handler)))
    res1, _ = await run(gw, led, ["o4"], max_tokens=4500)
    assert res1.text == "adapted ok" and len(seen_bodies) == 1  # proactive for o4-mini: 0 wasted 400s
    res2, _ = await run(gw, led, ["custom-new"], max_tokens=4500)
    assert res2.text == "adapted ok"
    assert models["custom-new"].max_tokens_param == "max_completion_tokens"
    assert models["custom-new"].supports_temperature is False
    before = len(seen_bodies)
    await run(gw, led, ["custom-new"], max_tokens=4500)
    assert len(seen_bodies) == before + 1  # cached adaptation: next call succeeds in 1 request


async def test_default_budget_allows_normal_paid_model_request(fake):
    """A ~$0.30 paid-model pipeline request (8 parallel extract calls + draft + verify) fits in default Settings."""
    import httpx as hx
    from planner.config import Settings
    from planner.cost import Ledger
    from planner.gateway import Gateway

    paid = make_cfg("sonnet", api="anthropic", price=(3.0, 15.0), rpm=60, tpm=200_000)
    paid.base_url = "http://fake/v1"
    paid.max_output_tokens = None
    fake.set("sonnet", reply="ok", overhead_tokens=80, out_tokens=800)
    s = Settings()
    led = Ledger(s.total_budget_usd, s.max_cost_per_request_usd)
    gw = Gateway({"sonnet": paid}, s, led, hx.AsyncClient(transport=hx.ASGITransport(app=fake.app)))
    req = led.open_request()
    prompt = "x" * 11_000
    await gw.complete(step="analyze", chain=["sonnet"], system=SYS, user="q" * 400, max_tokens=1200, temperature=0.0, request=req)
    await asyncio.gather(*(gw.complete(step="extract", chain=["sonnet"], system=SYS, user=prompt,
                                       max_tokens=2200, temperature=0.0, request=req) for _ in range(8)))
    await gw.complete(step="draft", chain=["sonnet"], system=SYS, user=prompt, max_tokens=4500, temperature=0.0, request=req)
    await gw.complete(step="verify", chain=["sonnet"], system=SYS, user="v" * 1200, max_tokens=1200, temperature=0.0, request=req)
    assert 0.15 <= req.cost_usd <= s.max_cost_per_request_usd
    assert led.reserved == 0
