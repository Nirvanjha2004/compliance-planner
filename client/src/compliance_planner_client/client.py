from __future__ import annotations

import asyncio
import random
import time
from typing import Any

import httpx

from .exceptions import (ERRORS, RETRYABLE, ConnectionFailed, PlannerClientError, ServerError)
from .models import PlanResponse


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


def _payload(scenario: str, max_cost_usd: float | None) -> dict[str, Any]:
    body: dict[str, Any] = {"scenario": scenario}
    if max_cost_usd is not None:
        body["max_cost_usd"] = max_cost_usd
    return body


def _delay(attempt: int, base: float, cap: float, err: PlannerClientError) -> float:
    return random.uniform(0, min(cap, base * 2 ** attempt))  # full jitter


class _Base:
    def __init__(self, base_url: str, timeout: float, max_retries: int, backoff_base: float, backoff_cap: float):
        self.base_url = base_url.rstrip("/")
        self.timeout, self.max_retries = timeout, max_retries
        self.backoff_base, self.backoff_cap = backoff_base, backoff_cap


class PlannerClient(_Base):
    """Synchronous client. Retries 429/502/504/connection errors with backoff; never retries 402/422."""

    def __init__(self, base_url: str = "http://localhost:8000", *, timeout: float = 300.0, max_retries: int = 2,
                 backoff_base: float = 0.5, backoff_cap: float = 8.0, transport: httpx.BaseTransport | None = None):
        super().__init__(base_url, timeout, max_retries, backoff_base, backoff_cap)
        self._http = httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport)

    def plan(self, scenario: str, max_cost_usd: float | None = None) -> PlanResponse:
        for attempt in range(self.max_retries + 1):
            try:
                try:
                    resp = self._http.post("/v1/plan", json=_payload(scenario, max_cost_usd))
                except httpx.HTTPError as e:
                    raise ConnectionFailed(f"{type(e).__name__}: {e}") from e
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

    def __init__(self, base_url: str = "http://localhost:8000", *, timeout: float = 300.0, max_retries: int = 2,
                 backoff_base: float = 0.5, backoff_cap: float = 8.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        super().__init__(base_url, timeout, max_retries, backoff_base, backoff_cap)
        self._http = httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=transport)

    async def plan(self, scenario: str, max_cost_usd: float | None = None) -> PlanResponse:
        for attempt in range(self.max_retries + 1):
            try:
                try:
                    resp = await self._http.post("/v1/plan", json=_payload(scenario, max_cost_usd))
                except httpx.HTTPError as e:
                    raise ConnectionFailed(f"{type(e).__name__}: {e}") from e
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
