"""LLM gateway: every model call in the system goes through `Gateway.complete`.

Order of operations for one call to one model:
  reserve budget -> wait for rate-limit capacity -> take a concurrency slot -> HTTP call
  -> settle real cost.  Failures are retried with backoff, then fall back to the next model.
"""
from __future__ import annotations

import asyncio
import math
import random
import time
from dataclasses import dataclass
from decimal import Decimal

import httpx

from .adapters import ADAPTERS
from .config import ModelCfg, Settings
from .cost import CallRecord, Ledger, RequestLedger, call_cost_micro
from .errors import (BudgetExceeded, PlannerError, ProviderError, PromptTooLarge, RateLimited, UpstreamError,
                     UpstreamTimeout)
from .limiter import RateLimiter

CHARS_PER_TOKEN = 3.0   # deliberately pessimistic for English text: over-reserve, never under-reserve
SAFETY = 1.3            # extra headroom on the input estimate before the first real usage is seen
OVERHEAD = 100          # providers add chat-template tokens to every prompt (gpt-oss on Groq: about 60)


def estimate_tokens(*texts: str, scale: float = 1.0) -> int:
    """Pessimistic prompt size: chars/3 x scale + fixed template overhead."""
    return math.ceil(sum(len(t) for t in texts) / CHARS_PER_TOKEN * scale) + OVERHEAD


@dataclass
class LLMResult:
    text: str
    model_id: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    attempts: int
    fell_back: bool


class Breaker:
    """After N consecutive failures a model rests for a while, so parallel requests skip it."""

    def __init__(self, threshold: int, cool_s: float, clock=time.monotonic):
        self.threshold, self.cool_s, self.clock = threshold, cool_s, clock
        self.fails = 0
        self.until = 0.0

    def cooling(self) -> bool:
        return self.clock() < self.until

    def ok(self) -> None:
        self.fails = 0

    def fail(self) -> None:
        self.fails += 1
        if self.fails >= self.threshold:
            self.until = self.clock() + self.cool_s
            self.fails = 0

    def trip(self, min_cool_s: float = 0.0) -> None:
        """Open the breaker immediately (used when a primary model hangs and a fallback exists)."""
        self.until = self.clock() + max(self.cool_s, min_cool_s)
        self.fails = 0


class Gateway:
    def __init__(self, models: dict[str, ModelCfg], settings: Settings, ledger: Ledger,
                 http: httpx.AsyncClient | None = None, sleep=asyncio.sleep):
        self.models, self.settings, self.ledger = models, settings, ledger
        self.http = http or httpx.AsyncClient()
        self._sleep = sleep
        self._sem = asyncio.Semaphore(settings.max_concurrency)
        self.limiters = {m.id: RateLimiter(m.rpm, m.tpm, m.rpd, settings.rate_window_s, sleep=sleep) for m in models.values()}
        self.breakers = {m.id: Breaker(settings.breaker_threshold, settings.breaker_cool_s) for m in models.values()}
        # Per-model calibration: the worst ratio of real prompt tokens to our estimate seen so far.
        self.input_scale = {m.id: SAFETY for m in models.values()}
        # Evaluation sets this so a step is answered only by the model it was assigned (no silent substitution).
        self.strict_chain = False

    def chain_for(self, primary: str, fallbacks: list[str] | None = None) -> list[str]:
        """primary, then explicit fallbacks, then the model's own list, then the rest cheapest first."""
        if primary not in self.models:
            raise PlannerError(f"unknown model id {primary!r}")
        if self.strict_chain:
            return list(dict.fromkeys(i for i in [primary, *(fallbacks or [])] if i in self.models))
        order = [primary] + (fallbacks or []) + self.models[primary].fallback
        rest = sorted((m for m in self.models.values() if m.id not in order), key=lambda m: m.price_sum)
        order += [m.id for m in rest]
        return list(dict.fromkeys(i for i in order if i in self.models))

    async def complete(self, *, step: str, chain: list[str], system: str, user: str, max_tokens: int,
                       temperature: float, request: RequestLedger) -> LLMResult:
        errors: list[str] = []
        kinds: list[str] = []
        only_busy = True  # every failure so far was our own limiter saying "busy", not a provider fault
        usable = [m for m in chain if not self.breakers[m].cooling()] or list(chain)  # all cooling: try anyway
        for pos, model_id in enumerate(usable):
            cfg = self.models[model_id]
            has_fallback = pos < len(usable) - 1
            try:
                return await self._call_model(cfg, step, system, user, max_tokens, temperature, request, pos > 0,
                                              self.settings.rate_fallback_wait_s, has_fallback=has_fallback)
            except ProviderError as e:
                errors.append(f"{model_id}: {e.kind}: {e.message}")
                kinds.append(e.kind)
                only_busy = only_busy and e.kind == "rate_limit" and e.local
        if kinds and only_busy:  # nothing is broken, just busy: queue across usable models instead of failing
            est_in = estimate_tokens(system, user)
            ordered = sorted(range(len(usable)),
                             key=lambda i: self.limiters[usable[i]]._wait_needed(time.monotonic(), est_in + min(max_tokens, self.models[usable[i]].max_output_tokens or max_tokens)))
            for idx in ordered:
                mid = usable[idx]
                try:
                    return await self._call_model(self.models[mid], step, system, user, max_tokens, temperature,
                                                  request, idx > 0, self.settings.rate_wait_max_s,
                                                  has_fallback=(idx != ordered[-1]))
                except ProviderError as e:
                    errors.append(f"{mid} (queued): {e.kind}: {e.message}")
                    kinds.append(e.kind)
                    if not (e.kind == "rate_limit" and e.local):
                        break
        detail = "; ".join(errors)
        if kinds and all(k == "rate_limit" for k in kinds):
            raise RateLimited(f"all models are rate limited for step '{step}': {detail}")
        if kinds and all(k == "timeout" for k in kinds):
            raise UpstreamTimeout(f"all models timed out for step '{step}': {detail}")
        raise UpstreamError(f"all models failed for step '{step}': {detail}")

    async def _call_model(self, cfg: ModelCfg, step, system, user, max_tokens, temperature, request, fell_back,
                          max_wait: float, *, has_fallback: bool = False) -> LLMResult:
        s = self.settings
        if cfg.max_output_tokens is not None:
            max_tokens = min(max_tokens, cfg.max_output_tokens)
        est_in = estimate_tokens(system, user, scale=self.input_scale[cfg.id])
        if est_in + max_tokens > cfg.tpm and cfg.tpm - est_in >= 256:
            max_tokens = min(max_tokens, cfg.tpm - est_in)
        worst = call_cost_micro(est_in, max_tokens, cfg.price_in, cfg.price_out)
        limiter, breaker = self.limiters[cfg.id], self.breakers[cfg.id]
        last: ProviderError | None = None
        for attempt in range(1, s.max_attempts + 1):
            reservation = request.reserve(worst)  # BudgetExceeded propagates: no retry, no fallback
            try:
                slot = await limiter.acquire(est_in + max_tokens, max_wait)
            except ProviderError:  # local limiter gave up: not the provider's fault, so no breaker strike
                request.release(reservation)
                raise
            sent = False
            settled_already = False
            t0 = time.monotonic()
            try:
                async with self._sem:
                    sent = True
                    raw = await ADAPTERS[cfg.api](self.http, cfg, system, user, max_tokens, temperature)
                if not raw.text.strip():
                    # Provider processed the call and consumed tokens even though text is empty: bill real usage!
                    estimated = raw.input_tokens is None or raw.output_tokens is None
                    tin = raw.input_tokens if raw.input_tokens is not None else est_in
                    tout = raw.output_tokens if raw.output_tokens is not None else 0
                    limiter.settle(slot, tin + tout)
                    cost = call_cost_micro(tin, tout, cfg.price_in, cfg.price_out)
                    request.settle(reservation, CallRecord(step, cfg.id, tin, tout, cost, attempt, estimated))
                    settled_already = True
                    raise ProviderError("server", "empty completion (token limit reached before any answer)")
            except ProviderError as e:
                last = e
                if not settled_already:
                    limiter.settle(slot, est_in + (max_tokens if e.kind == "timeout" else 0))
                    if e.kind == "timeout" and sent:
                        # the provider may have processed the prompt: bill the input side, conservatively
                        cost = call_cost_micro(est_in, 0, cfg.price_in, cfg.price_out)
                        request.settle(reservation, CallRecord(step, cfg.id, est_in, 0, cost, attempt, True))
                    else:
                        request.release(reservation)
                if e.kind == "timeout" and has_fallback:
                    # Do not retry a hanging model 3x when a backup model is ready; cool it so later steps skip it too.
                    breaker.trip(min_cool_s=120.0)
                    raise
                breaker.fail()
                if not e.retryable or attempt == s.max_attempts:
                    raise
                delay = self._backoff(attempt, e.retry_after)
                if delay is None:
                    raise  # provider asked us to wait longer than we are willing to: fall back instead
                await self._sleep(delay)
                continue
            except BaseException:
                if sent and not reservation.done:
                    limiter.settle(slot, est_in)
                    cost = call_cost_micro(est_in, 0, cfg.price_in, cfg.price_out)
                    request.settle(reservation, CallRecord(step, cfg.id, est_in, 0, cost, attempt, True))
                else:
                    request.release(reservation)
                    limiter.cancel(slot)
                raise
            if raw.input_tokens is not None:  # learn from real usage so the next reservation is not low
                base = max(1.0, (len(system) + len(user)) / CHARS_PER_TOKEN)
                needed = (raw.input_tokens - OVERHEAD) / base
                if base >= 200 and needed < self.input_scale[cfg.id]:
                    # A tiny prompt (e.g. preflight "ok") can overestimate per-char scale due to fixed chat overhead;
                    # let large prompts recalibrate downward toward observed reality (never below SAFETY).
                    self.input_scale[cfg.id] = max(SAFETY, needed)
                else:
                    self.input_scale[cfg.id] = max(self.input_scale[cfg.id], needed)
            estimated = raw.input_tokens is None or raw.output_tokens is None
            tin = raw.input_tokens if raw.input_tokens is not None else est_in
            tout = raw.output_tokens if raw.output_tokens is not None else max(1, math.ceil(len(raw.text) / 3))
            limiter.settle(slot, tin + tout)
            cost = call_cost_micro(tin, tout, cfg.price_in, cfg.price_out)
            request.settle(reservation, CallRecord(step, cfg.id, tin, tout, cost, attempt, estimated))
            breaker.ok()
            return LLMResult(raw.text, cfg.id, tin, tout, int((time.monotonic() - t0) * 1000), attempt, fell_back)
        raise last or ProviderError("server", "no attempts made")

    def _backoff(self, attempt: int, retry_after: float | None) -> float | None:
        s = self.settings
        if retry_after is not None:
            return retry_after if retry_after <= s.rate_fallback_wait_s else None
        return random.uniform(0, min(s.backoff_cap_s, s.backoff_base_s * 2 ** (attempt - 1)))

    async def aclose(self) -> None:
        await self.http.aclose()
