import pytest

from planner.errors import ProviderError, PromptTooLarge
from planner.limiter import RateLimiter


class Clock:
    """Virtual time: sleeping advances the clock instantly, so tests run in microseconds."""

    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    async def sleep(self, s):
        self.t += s


def make(rpm=3, tpm=1000, rpd=None):
    c = Clock()
    return RateLimiter(rpm, tpm, rpd, 60.0, clock=c.now, sleep=c.sleep), c


async def test_requests_within_rpm_do_not_wait():
    lim, c = make(rpm=3)
    for _ in range(3):
        await lim.acquire(10, 5)
    assert c.t == 0


async def test_fourth_request_waits_for_the_window_to_roll():
    lim, c = make(rpm=3)
    for _ in range(3):
        await lim.acquire(10, 100)
    await lim.acquire(10, 100)
    assert 62.9 <= c.t <= 64.5


async def test_tpm_limit_waits_for_tokens_to_expire():
    lim, c = make(rpm=100, tpm=1000)
    await lim.acquire(600, 100)
    await lim.acquire(300, 100)
    await lim.acquire(300, 100)  # 600+300+300 > 1000: must wait until the first slot expires
    assert 62.9 <= c.t <= 64.5


async def test_settling_to_actual_tokens_frees_capacity():
    lim, c = make(rpm=100, tpm=1000)
    slot = await lim.acquire(900, 100)
    lim.settle(slot, 50)  # the real answer was tiny
    await lim.acquire(900, 100)
    assert c.t == 0


async def test_gives_up_when_the_wait_exceeds_the_deadline():
    lim, c = make(rpm=1)
    await lim.acquire(10, 5)
    with pytest.raises(ProviderError) as ei:
        await lim.acquire(10, 5)
    assert ei.value.kind == "rate_limit"


async def test_prompt_larger_than_tpm_is_rejected_at_once():
    lim, _ = make(tpm=1000)
    with pytest.raises(PromptTooLarge):
        await lim.acquire(1001, 100)


async def test_daily_cap_blocks():
    lim, c = make(rpm=1000, rpd=2)
    await lim.acquire(1, 5)
    await lim.acquire(1, 5)
    with pytest.raises(ProviderError):
        await lim.acquire(1, 5)


async def test_cancel_returns_the_slot():
    lim, c = make(rpm=1)
    s = await lim.acquire(10, 5)
    lim.cancel(s)
    await lim.acquire(10, 5)
    assert c.t == 0
