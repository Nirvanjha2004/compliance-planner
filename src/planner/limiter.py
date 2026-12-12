"""Per-model sliding-window limiter for requests per minute (RPM), tokens per minute (TPM)
and an optional requests-per-day cap. Tokens are reserved at an estimate and corrected to the
actual figure after the call, so a quick, small answer frees its capacity straight away."""
from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable

from .errors import ProviderError, PromptTooLarge


@dataclass
class Slot:
    t: float
    tokens: int


class RateLimiter:
    def __init__(self, rpm: int, tpm: int, rpd: int | None = None, window_s: float = 60.0,
                 clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep):
        self.rpm, self.tpm, self.rpd = rpm, tpm, rpd
        # A request is stamped when admitted but reaches the provider a little later, so the provider's
        # window can disagree with ours by network jitter. Hold each slot slightly longer than the window.
        self.window = window_s + max(0.05, 0.05 * window_s)
        self._clock, self._sleep = clock, sleep
        self._slots: deque[Slot] = deque()   # requests inside the minute window
        self._day: deque[float] = deque()    # request times inside the day window
        self._queue = asyncio.Lock()          # FIFO: waiters are served in arrival order

    def _prune(self, now: float) -> None:
        while self._slots and now - self._slots[0].t >= self.window:
            self._slots.popleft()
        while self._day and now - self._day[0] >= 86400:
            self._day.popleft()

    def _wait_needed(self, now: float, tokens: int) -> float:
        """Seconds until a request of `tokens` fits, or 0 if it fits now."""
        if self.rpd is not None and len(self._day) >= self.rpd:
            return self._day[0] + 86400 - now
        wait = 0.0
        if len(self._slots) >= self.rpm:
            wait = max(wait, self._slots[len(self._slots) - self.rpm].t + self.window - now)
        used = sum(s.tokens for s in self._slots)
        if used + tokens > self.tpm:
            freed = used
            for s in self._slots:  # oldest first: how long until enough tokens expire?
                freed -= s.tokens
                if freed + tokens <= self.tpm:
                    wait = max(wait, s.t + self.window - now)
                    break
        return max(wait, 0.0)

    async def acquire(self, tokens: int, max_wait_s: float) -> Slot:
        if tokens > self.tpm:
            raise PromptTooLarge(f"request needs about {tokens} tokens but the model allows {self.tpm} per minute")
        start = self._clock()
        async with self._queue:
            while True:
                now = self._clock()
                self._prune(now)
                wait = self._wait_needed(now, tokens)
                if wait <= 0:
                    slot = Slot(now, tokens)
                    self._slots.append(slot)
                    self._day.append(now)
                    return slot
                if now - start + wait > max_wait_s:
                    raise ProviderError("rate_limit", f"would wait {wait:.1f}s for rate-limit capacity (max {max_wait_s:.0f}s)", local=True)
                await self._sleep(min(wait, 1.0) + 0.001)

    def settle(self, slot: Slot, actual_tokens: int) -> None:
        slot.tokens = actual_tokens

    def cancel(self, slot: Slot) -> None:
        """A request that never reached the provider does not count against it."""
        try:
            self._slots.remove(slot)
            if self._day:
                self._day.pop()
        except ValueError:
            pass
