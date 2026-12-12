from __future__ import annotations

from pydantic import BaseModel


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
