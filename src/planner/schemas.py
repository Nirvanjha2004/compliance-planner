"""API request/response models (exactly the shape in the assignment, section 4.4)."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class PlanRequest(BaseModel):
    scenario: str = Field(..., max_length=4000)
    max_cost_usd: float | None = Field(default=None)

    @field_validator("scenario")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("scenario must not be empty")
        return v.strip()

    @field_validator("max_cost_usd")
    @classmethod
    def _positive(cls, v):
        if v is not None and v <= 0:
            raise ValueError("max_cost_usd must be greater than 0")
        return v


class Citation(BaseModel):
    document: str
    page: int
    quote: str


class PlanStep(BaseModel):
    step: str
    why: str
    citations: list[Citation]


class NotAllowed(BaseModel):
    what: str
    alternative: str
    citations: list[Citation]


class OpenQuestion(BaseModel):
    question: str
    why_unclear: str


class ModelUse(BaseModel):
    step: str
    model: str


class Usage(BaseModel):
    cost_usd: float
    input_tokens: int
    output_tokens: int
    latency_ms: int
    models: list[ModelUse]


class PlanResponse(BaseModel):
    plan: list[PlanStep]
    not_allowed: list[NotAllowed]
    open_questions: list[OpenQuestion]
    usage: Usage
