"""Typed errors. API-facing errors carry the error `type` and HTTP status (SPEC D9)."""
from __future__ import annotations


class PlannerError(Exception):
    type = "internal"
    status = 500

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message

    def to_body(self) -> dict:
        return {"error": {"type": self.type, "message": self.message}}


class InvalidRequest(PlannerError):
    type, status = "invalid_request", 422


class BudgetExceeded(PlannerError):
    type, status = "budget_exceeded", 402

    def __init__(self, scope: str, cap_usd: float, spent_usd: float, needed_usd: float):
        self.scope, self.cap_usd, self.spent_usd, self.needed_usd = scope, cap_usd, spent_usd, needed_usd
        label = "per-request" if scope == "request" else "total"
        super().__init__(
            f"{label} cost cap of ${cap_usd:.6f} would be exceeded "
            f"(spent or reserved ${spent_usd:.6f}, next call needs up to ${needed_usd:.6f}); request stopped"
        )


class RateLimited(PlannerError):
    type, status = "rate_limited", 429


class UpstreamTimeout(PlannerError):
    type, status = "timeout", 504


class UpstreamError(PlannerError):
    type, status = "upstream_error", 502


class ProviderError(Exception):
    """One failed attempt against one provider. Internal to the gateway."""

    RETRYABLE = {"rate_limit", "timeout", "server", "connection"}

    def __init__(self, kind: str, message: str, status: int | None = None, retry_after: float | None = None,
                 local: bool = False):
        super().__init__(message)
        self.kind, self.message, self.status, self.retry_after = kind, message, status, retry_after
        self.local = local  # True: our own limiter said "busy"; the provider was never contacted

    @property
    def retryable(self) -> bool:
        return self.kind in self.RETRYABLE


class PromptTooLarge(ProviderError):
    """The request alone exceeds a model's tokens-per-minute limit. Retrying cannot help."""

    def __init__(self, message: str):
        super().__init__("too_large", message)
