import asyncio
import random
import threading
from decimal import Decimal

import pytest

from planner.cost import CallRecord, Ledger, call_cost_micro, usd_to_micro
from planner.errors import BudgetExceeded


def test_cost_is_exact_integer_micro_dollars():
    # $0.15 / M input, $0.60 / M output: 1000 in + 500 out = 150 + 300 micro-dollars
    assert call_cost_micro(1000, 500, Decimal("0.15"), Decimal("0.60")) == 450
    assert call_cost_micro(1, 1, Decimal("0.075"), Decimal("0.30")) == 1  # rounds up, never down


def test_reserve_then_settle_moves_money_from_reserved_to_spent():
    led = Ledger(1.0, 0.5)
    req = led.open_request()
    res = req.reserve(300_000)
    assert led.reserved == 300_000 and led.spent == 0
    req.settle(res, CallRecord("s", "m", 10, 5, 120_000))
    assert led.reserved == 0 and led.spent == 120_000 and req.spent == 120_000
    assert led.input_tokens == 10 and led.output_tokens == 5


def test_release_returns_the_reservation():
    led = Ledger(1.0, 0.5)
    req = led.open_request()
    res = req.reserve(400_000)
    req.release(res)
    req.release(res)  # idempotent
    assert led.reserved == 0 and req.reserved == 0


def test_per_request_cap_blocks_and_names_scope():
    led = Ledger(10.0, 0.001)  # cap of 1000 micro-dollars
    req = led.open_request()
    req.reserve(600)
    with pytest.raises(BudgetExceeded) as ei:
        req.reserve(600)
    assert ei.value.scope == "request" and "per-request" in ei.value.message


def test_total_budget_blocks_across_requests():
    led = Ledger(0.001, 1.0)  # total 1000 micro-dollars
    a, b = led.open_request(), led.open_request()
    a.reserve(700)
    with pytest.raises(BudgetExceeded) as ei:
        b.reserve(700)
    assert ei.value.scope == "total"


def test_request_can_lower_its_cap_but_not_raise_it():
    led = Ledger(10.0, 0.01)
    assert led.open_request(0.001).cap == usd_to_micro(0.001)
    assert led.open_request(5.0).cap == usd_to_micro(0.01)


def test_spend_never_exceeds_cap_when_many_threads_race():
    led = Ledger(0.01, 1.0)  # total 10_000 micro-dollars
    cost, ok = 37, []

    def worker():
        req = led.open_request()
        for _ in range(100):
            try:
                res = req.reserve(cost)
            except BudgetExceeded:
                return
            req.settle(res, CallRecord("s", "m", 1, 1, cost))
            ok.append(cost)

    ts = [threading.Thread(target=worker) for _ in range(16)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert led.spent == sum(ok) <= led.total_budget
    assert led.spent > led.total_budget - cost  # and it used (almost) all of it
    assert led.reserved == 0


async def test_totals_are_exact_under_1000_concurrent_settles():
    led = Ledger(1000.0, 1000.0)
    rnd = random.Random(7)
    plan = [(rnd.randint(1, 500), rnd.randint(1, 500)) for _ in range(1000)]

    async def one(i, o):
        req = led.open_request()
        res = req.reserve(10_000)
        await asyncio.sleep(0)
        req.settle(res, CallRecord("s", "m", i, o, i + 2 * o))
        return req

    reqs = await asyncio.gather(*(one(i, o) for i, o in plan))
    assert led.spent == sum(i + 2 * o for i, o in plan) == sum(r.spent for r in reqs)
    assert led.input_tokens == sum(i for i, _ in plan)
    assert led.output_tokens == sum(o for _, o in plan)
    assert led.reserved == 0
