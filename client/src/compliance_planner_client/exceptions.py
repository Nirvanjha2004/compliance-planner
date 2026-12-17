"""Typed exceptions. Every server error body {"error": {"type", "message"}} maps to one subclass."""
from __future__ import annotations


class PlannerClientError(Exception):
    """Base class. `type` is the server's error type, `status` the HTTP status (None if no response)."""
    type = "client_error"

    def __init__(self, message: str, status: int | None = None, request_id: str | None = None):
        super().__init__(message)
        self.message, self.status, self.request_id = message, status, request_id


class InvalidRequestError(PlannerClientError):
    type = "invalid_request"          # 422: bad input, never retried


class BudgetExceededError(PlannerClientError):
    type = "budget_exceeded"          # 402: per-request cap or total budget; never retried


class RateLimitedError(PlannerClientError):
    type = "rate_limited"             # 429: retried with backoff


class UpstreamTimeoutError(PlannerClientError):
    type = "timeout"                  # 504


class UpstreamError(PlannerClientError):
    type = "upstream_error"           # 502


class ServerError(PlannerClientError):
    type = "internal"                 # 500 or an unparsable error body


class ConnectionFailed(PlannerClientError):
    type = "connection_failed"        # network connect error before request is accepted


ERRORS: dict[str, type[PlannerClientError]] = {
    c.type: c for c in (InvalidRequestError, BudgetExceededError, RateLimitedError, UpstreamTimeoutError,
                        UpstreamError, ServerError)}
# Timeouts (UpstreamTimeoutError / client read timeout) are NOT retried: the server already ran LLM calls, so retrying would pay twice.
RETRYABLE = (RateLimitedError, UpstreamError, ConnectionFailed)
