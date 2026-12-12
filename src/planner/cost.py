"""Cost ledger. Money is integer micro-dollars (1 USD = 1_000_000), so sums are exact.

Because prices are USD per million tokens, "USD per million tokens" equals "micro-dollars per token".
Every call is reserved before it is made (worst case) and settled afterwards, so the ledger can
refuse a call that could cross a cap. See SPEC section Phase 2.5.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from decimal import Decimal

from .errors import BudgetExceeded

MICRO = 1_000_000


def usd_to_micro(usd: float | Decimal) -> int:
    return int(math.floor(Decimal(str(usd)) * MICRO))


def micro_to_usd(micro: int) -> float:
    return micro / MICRO


def call_cost_micro(in_tokens: int, out_tokens: int, price_in: Decimal, price_out: Decimal) -> int:
    """Cost of a call in micro-dollars, rounded up."""
    return int(math.ceil(Decimal(in_tokens) * price_in + Decimal(out_tokens) * price_out))


@dataclass
class CallRecord:
    step: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_micro: int
    attempts: int = 1
    estimated: bool = False


@dataclass
class Reservation:
    amount: int
    done: bool = False


class Ledger:
    """Process-wide spend tracker with a total budget."""

    def __init__(self, total_budget_usd: float, per_request_cap_usd: float):
        self.total_budget = usd_to_micro(total_budget_usd)
        self.per_request_cap = usd_to_micro(per_request_cap_usd)
        self.spent = 0
        self.reserved = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.overruns = 0  # settled cost exceeded its reservation (estimate was low)
        self._lock = threading.Lock()

    def open_request(self, max_cost_usd: float | None = None) -> "RequestLedger":
        cap = self.per_request_cap
        if max_cost_usd is not None:  # a request may lower its cap, never raise it
            cap = min(cap, usd_to_micro(max_cost_usd))
        return RequestLedger(self, cap)

    def snapshot(self) -> dict:
        with self._lock:
            return {"total_budget_usd": micro_to_usd(self.total_budget), "spent_usd": micro_to_usd(self.spent),
                    "reserved_usd": micro_to_usd(self.reserved), "input_tokens": self.input_tokens,
                    "output_tokens": self.output_tokens, "overruns": self.overruns}


class RequestLedger:
    """Per-request sub-ledger. Rolls every settled amount into the global ledger."""

    def __init__(self, parent: Ledger, cap_micro: int):
        self.parent = parent
        self.cap = cap_micro
        self.spent = 0
        self.reserved = 0
        self.calls: list[CallRecord] = []
        self._lock = threading.Lock()

    def reserve(self, amount: int) -> Reservation:
        p = self.parent
        with p._lock, self._lock:
            if self.spent + self.reserved + amount > self.cap:
                raise BudgetExceeded("request", micro_to_usd(self.cap), micro_to_usd(self.spent + self.reserved),
                                     micro_to_usd(amount))
            if p.spent + p.reserved + amount > p.total_budget:
                raise BudgetExceeded("total", micro_to_usd(p.total_budget), micro_to_usd(p.spent + p.reserved),
                                     micro_to_usd(amount))
            self.reserved += amount
            p.reserved += amount
            return Reservation(amount)

    def release(self, res: Reservation) -> None:
        """Give back a reservation for a call that cost nothing."""
        with self.parent._lock, self._lock:
            if res.done:
                return
            res.done = True
            self.reserved -= res.amount
            self.parent.reserved -= res.amount

    def settle(self, res: Reservation, record: CallRecord) -> None:
        p = self.parent
        with p._lock, self._lock:
            if res.done:
                return
            res.done = True
            self.reserved -= res.amount
            p.reserved -= res.amount
            self.spent += record.cost_micro
            p.spent += record.cost_micro
            p.input_tokens += record.input_tokens
            p.output_tokens += record.output_tokens
            if record.cost_micro > res.amount:
                p.overruns += 1
            self.calls.append(record)

    # read-only views for the response `usage` block
    @property
    def cost_usd(self) -> float:
        return micro_to_usd(self.spent)

    @property
    def input_tokens(self) -> int:
        return sum(c.input_tokens for c in self.calls)

    @property
    def output_tokens(self) -> int:
        return sum(c.output_tokens for c in self.calls)
