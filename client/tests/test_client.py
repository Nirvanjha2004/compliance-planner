import httpx
import pytest

from compliance_planner_client import (AsyncPlannerClient, BudgetExceededError, ConnectionFailed,
                                       InvalidRequestError, PlannerClient, RateLimitedError, ServerError,
                                       UpstreamError)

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
