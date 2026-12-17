from __future__ import annotations

import asyncio
import random
import time
from typing import Any

import httpx

from .exceptions import (ERRORS, RETRYABLE, ConnectionFailed, PlannerClientError, ServerError, UpstreamTimeoutError)
from .models import PlanRequest, PlanResponse

# Wait longer than the service's 300s request_timeout_s so the server's structured timeout wins instead of cutting off early.
DEFAULT_TIMEOUT_S = 360.0


def _raise_for(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    rid = resp.headers.get("X-Request-Id")
    try:
        err = resp.json()["error"]
        cls = ERRORS.get(err["type"], ServerError)
        raise cls(str(err["message"]), resp.status_code, rid)
    except (ValueError, KeyError, TypeError):
        raise ServerError(f"unparsable error body (HTTP {resp.status_code})", resp.status_code, rid) from None


def _to_request(request_or_scenario: PlanRequest | str, max_cost_usd: float | None) -> PlanRequest:
    if isinstance(request_or_scenario, PlanRequest):
        if max_cost_usd is not None:
            return PlanRequest(scenario=request_or_scenario.scenario, max_cost_usd=max_cost_usd)
        return request_or_scenario
    return PlanRequest(scenario=request_or_scenario, max_cost_usd=max_cost_usd)


def _payload(req: PlanRequest) -> dict[str, Any]:
    return req.model_dump(exclude_none=True)


def _map_transport_error(e: httpx.HTTPError, timeout: float) -> PlannerClientError:
    if isinstance(e, httpx.ConnectTimeout):
        return ConnectionFailed(f"ConnectTimeout: {e}")
    if isinstance(e, httpx.TimeoutException):
        return UpstreamTimeoutError(f"request timed out after {timeout:.0f}s ({type(e).__name__})")
    return ConnectionFailed(f"{type(e).__name__}: {e}")


def _delay(attempt: int, base: float, cap: float, err: PlannerClientError) -> float:
    return random.uniform(0, min(cap, base * 2 ** attempt))  # full jitter


class _Base:
    def __init__(self, base_url: str, timeout: float, max_retries: int, backoff_base: float, backoff_cap: float):
        self.base_url = base_url.rstrip("/")
        self.timeout, self.max_retries = timeout, max_retries
        self.backoff_base, self.backoff_cap = backoff_base, backoff_cap


class PlannerClient(_Base):
    """Synchronous client. Retries 429/502/connect errors with backoff; never retries 402/422/timeouts."""

    def __init__(self, base_url: str = "http://localhost:8000", *, timeout: float = DEFAULT_TIMEOUT_S,
                 max_retries: int = 2, backoff_base: float = 0.5, backoff_cap: float = 8.0,
                 transport: httpx.BaseTransport | None = None):
        super().__init__(base_url, timeout, max_retries, backoff_base, backoff_cap)
        self._http = httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport)

    def plan(self, scenario: PlanRequest | str, max_cost_usd: float | None = None) -> PlanResponse:
        req = _to_request(scenario, max_cost_usd)
        for attempt in range(self.max_retries + 1):
            try:
                try:
                    resp = self._http.post("/v1/plan", json=_payload(req))
                except httpx.HTTPError as e:
                    raise _map_transport_error(e, self.timeout) from e
                _raise_for(resp)
                return PlanResponse.model_validate(resp.json())
            except RETRYABLE as e:
                if attempt == self.max_retries:
                    raise
                time.sleep(_delay(attempt, self.backoff_base, self.backoff_cap, e))
        raise AssertionError("unreachable")

    def health(self) -> dict:
        resp = self._http.get("/healthz")
        _raise_for(resp)
        return resp.json()

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "PlannerClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class AsyncPlannerClient(_Base):
    """Async twin of PlannerClient."""

    def __init__(self, base_url: str = "http://localhost:8000", *, timeout: float = DEFAULT_TIMEOUT_S,
                 max_retries: int = 2, backoff_base: float = 0.5, backoff_cap: float = 8.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        super().__init__(base_url, timeout, max_retries, backoff_base, backoff_cap)
        self._http = httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=transport)

    async def plan(self, scenario: PlanRequest | str, max_cost_usd: float | None = None) -> PlanResponse:
        req = _to_request(scenario, max_cost_usd)
        for attempt in range(self.max_retries + 1):
            try:
                try:
                    resp = await self._http.post("/v1/plan", json=_payload(req))
                except httpx.HTTPError as e:
                    raise _map_transport_error(e, self.timeout) from e
                _raise_for(resp)
                return PlanResponse.model_validate(resp.json())
            except RETRYABLE as e:
                if attempt == self.max_retries:
                    raise
                await asyncio.sleep(_delay(attempt, self.backoff_base, self.backoff_cap, e))
        raise AssertionError("unreachable")

    async def health(self) -> dict:
        resp = await self._http.get("/healthz")
        _raise_for(resp)
        return resp.json()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "AsyncPlannerClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()
