import httpx
import pytest

from compliance_planner_client import (DEFAULT_TIMEOUT_S, AsyncPlannerClient, BudgetExceededError, ConnectionFailed,
                                       InvalidRequestError, PlanRequest, PlannerClient, RateLimitedError, ServerError,
                                       UpstreamError, UpstreamTimeoutError)

OK = {"plan": [{"step": "s", "why": "w", "citations": [{"document": "d.pdf", "page": 2, "quote": "q"}]}],
      "not_allowed": [], "open_questions": [],
      "usage": {"cost_usd": 0.001, "input_tokens": 10, "output_tokens": 5, "latency_ms": 12,
                "models": [{"step": "draft", "model": "m"}]}}


def err(status, typ, msg="boom"):
    return httpx.Response(status, json={"error": {"type": typ, "message": msg}}, headers={"X-Request-Id": "r1"})


def scripted(*responses):
    calls = []

    def handler(request):
        calls.append(request)
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        if isinstance(r, Exception):
            raise r
        return r
    return handler, calls


def sync_client(*responses, **kw):
    h, calls = scripted(*responses)
    return PlannerClient("http://x", transport=httpx.MockTransport(h), backoff_base=0, **kw), calls


def test_success_parses_typed_response_and_sends_body():
    c, calls = sync_client(httpx.Response(200, json=OK))
    r = c.plan("hello", max_cost_usd=0.05)
    assert r.plan[0].citations[0].page == 2 and r.usage.models[0].model == "m"
    assert calls[0].url.path == "/v1/plan" and b'"max_cost_usd":0.05' in calls[0].content.replace(b" ", b"")


def test_max_cost_omitted_when_none():
    c, calls = sync_client(httpx.Response(200, json=OK))
    c.plan("hello")
    assert b"max_cost" not in calls[0].content


@pytest.mark.parametrize("status,typ,exc", [(422, "invalid_request", InvalidRequestError),
                                           (402, "budget_exceeded", BudgetExceededError)])
def test_non_retryable_errors_raise_once(status, typ, exc):
    c, calls = sync_client(err(status, typ, "nope"))
    with pytest.raises(exc) as e:
        c.plan("x")
    assert len(calls) == 1 and e.value.status == status and e.value.request_id == "r1" and "nope" in str(e.value)


def test_retries_429_then_succeeds():
    c, calls = sync_client(err(429, "rate_limited"), err(502, "upstream_error"), httpx.Response(200, json=OK))
    assert c.plan("x").usage.input_tokens == 10 and len(calls) == 3


def test_gives_up_after_max_retries():
    c, calls = sync_client(err(429, "rate_limited"), max_retries=2)
    with pytest.raises(RateLimitedError):
        c.plan("x")
    assert len(calls) == 3


def test_connection_error_is_typed_and_retried():
    c, calls = sync_client(httpx.ConnectError("down"), httpx.Response(200, json=OK))
    assert c.plan("x") and len(calls) == 2
    c, calls = sync_client(httpx.ConnectError("down"), max_retries=1)
    with pytest.raises(ConnectionFailed):
        c.plan("x")
    assert len(calls) == 2


def test_unparsable_error_body_is_server_error():
    c, _ = sync_client(httpx.Response(500, text="<html>oops</html>"), max_retries=0)
    with pytest.raises(ServerError):
        c.plan("x")


def test_unknown_error_type_falls_back_to_server_error():
    c, _ = sync_client(err(500, "something_new"), max_retries=0)
    with pytest.raises(ServerError):
        c.plan("x")


async def test_async_success_retry_and_errors():
    h, calls = scripted(err(502, "upstream_error"), httpx.Response(200, json=OK))
    async with AsyncPlannerClient("http://x", transport=httpx.MockTransport(h), backoff_base=0) as c:
        assert (await c.plan("x")).plan[0].step == "s" and len(calls) == 2
    h, calls = scripted(err(502, "upstream_error"))
    async with AsyncPlannerClient("http://x", transport=httpx.MockTransport(h), backoff_base=0, max_retries=1) as c:
        with pytest.raises(UpstreamError):
            await c.plan("x")
    assert len(calls) == 2
    h, calls = scripted(err(402, "budget_exceeded"))
    async with AsyncPlannerClient("http://x", transport=httpx.MockTransport(h)) as c:
        with pytest.raises(BudgetExceededError):
            await c.plan("x")
    assert len(calls) == 1


def test_typed_plan_request_object_works_in_sync_and_validates():
    req = PlanRequest(scenario="  A broker wants API access  ", max_cost_usd=0.25)
    assert req.scenario == "A broker wants API access" and req.max_cost_usd == 0.25
    with pytest.raises(ValueError):
        PlanRequest(scenario="   ")
    with pytest.raises(ValueError):
        PlanRequest(scenario="ok", max_cost_usd=0)
    c, calls = sync_client(httpx.Response(200, json=OK))
    res = c.plan(req)
    assert res.plan[0].step == "s" and b'"max_cost_usd":0.25' in calls[0].content.replace(b" ", b"")


async def test_typed_plan_request_object_works_in_async():
    h, calls = scripted(httpx.Response(200, json=OK))
    async with AsyncPlannerClient("http://x", transport=httpx.MockTransport(h)) as c:
        res = await c.plan(PlanRequest(scenario="async test", max_cost_usd=0.15))
    assert res.plan[0].step == "s" and len(calls) == 1


def test_default_client_timeout_exceeds_service_timeout():
    import re
    from pathlib import Path
    app_cfg = Path(__file__).resolve().parent.parent.parent / "config" / "app.yaml"
    m = re.search(r"request_timeout_s:\s*([0-9.]+)", app_cfg.read_text(encoding="utf-8")) if app_cfg.exists() else None
    svc_timeout = float(m.group(1)) if m else 300.0
    c = PlannerClient("http://x")
    ac = AsyncPlannerClient("http://x")
    try:
        assert DEFAULT_TIMEOUT_S > svc_timeout
        assert c.timeout > svc_timeout and ac.timeout > svc_timeout
    finally:
        c.close()


def test_read_timeout_and_504_raise_timeout_error_and_do_not_retry_to_avoid_paying_twice():
    """SHOULD 11: ReadTimeout is reported as UpstreamTimeoutError (not ConnectionFailed) and NEVER retried."""
    c, calls = sync_client(httpx.ReadTimeout("timed out"), httpx.Response(200, json=OK), max_retries=2)
    with pytest.raises(UpstreamTimeoutError) as e:
        c.plan("x")
    assert len(calls) == 1 and "timed out" in str(e.value)

    c2, calls2 = sync_client(err(504, "timeout", "server deadline"), httpx.Response(200, json=OK), max_retries=2)
    with pytest.raises(UpstreamTimeoutError):
        c2.plan("x")
    assert len(calls2) == 1

    # By contrast, a ConnectTimeout happened before the server got the request, so retrying is safe
    c3, calls3 = sync_client(httpx.ConnectTimeout("syn timeout"), httpx.Response(200, json=OK), max_retries=2)
    assert c3.plan("x").plan[0].step == "s" and len(calls3) == 2
