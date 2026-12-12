"""HTTP service:  POST /v1/plan,  GET /healthz,  GET /v1/usage.   Run: uvicorn planner.api:app"""
from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .config import ModelCfg, Settings, load_dotenv, load_models
from .cost import Ledger
from .errors import PlannerError, UpstreamTimeout
from .gateway import Gateway
from .pipeline import Pipeline, PipelineConfig, load_step_models
from .registry import Registry
from .schemas import PlanRequest

log = logging.getLogger("planner")


@dataclass
class AppState:
    settings: Settings
    ledger: Ledger
    gateway: Gateway
    pipeline: Pipeline
    timeout_s: float


def build_state() -> AppState:
    from .ingest import ensure_index
    from .retrieval import Retriever
    load_dotenv()
    ensure_index()
    settings = Settings.from_env()
    models = load_models()
    ledger = Ledger(settings.total_budget_usd, settings.max_cost_per_request_usd)
    http = httpx.AsyncClient(limits=httpx.Limits(max_connections=200, max_keepalive_connections=50))
    gateway = Gateway(models, settings, ledger, http)
    cfg = PipelineConfig.load()
    pipeline = Pipeline(gateway, Retriever(), Registry.load(), cfg, load_step_models(gateway, cfg.steps))
    return AppState(settings, ledger, gateway, pipeline, cfg.request_timeout_s)


def create_app(state: AppState | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.s = state or build_state()
        yield
        await app.state.s.gateway.aclose()

    app = FastAPI(title="Compliance Planner", lifespan=lifespan)

    def err(status: int, type_: str, message: str, rid: str | None = None) -> JSONResponse:
        return JSONResponse({"error": {"type": type_, "message": message}}, status,
                            headers={"X-Request-Id": rid} if rid else None)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        return err(422, "invalid_request", f"{loc}: {first.get('msg', 'invalid request')}".strip(": "))

    @app.exception_handler(PlannerError)
    async def _planner(request: Request, exc: PlannerError):
        return err(exc.status, exc.type, exc.message)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        log.exception("unhandled error")
        return err(500, "internal", "internal error; see server logs")

    @app.post("/v1/plan")
    async def plan(body: PlanRequest, request: Request):
        s: AppState = request.app.state.s
        rid = uuid.uuid4().hex[:12]
        req = s.ledger.open_request(body.max_cost_usd)
        try:
            result, trace = await asyncio.wait_for(s.pipeline.run(body.scenario, req), s.timeout_s)
        except asyncio.TimeoutError:
            raise UpstreamTimeout(f"request exceeded {s.timeout_s:.0f}s") from None
        log.info("plan rid=%s cost=%.6f dropped_claims=%d dropped_evidence=%d", rid, result.usage.cost_usd,
                 len(trace.dropped_claims), trace.dropped_evidence)
        return JSONResponse(result.model_dump(), headers={"X-Request-Id": rid})

    @app.get("/healthz")
    async def healthz(request: Request):
        return {"status": "ok", "chunks": len(request.app.state.s.pipeline.retriever.chunks)}

    @app.get("/v1/usage")
    async def usage(request: Request):
        return request.app.state.s.ledger.snapshot()

    return app


def __getattr__(name: str):  # `uvicorn planner.api:app` builds the real app lazily
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
