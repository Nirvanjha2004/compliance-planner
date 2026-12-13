"""A fake LLM provider speaking both the OpenAI Chat Completions and the Anthropic Messages APIs.

Used by the tests, the load test and `docker compose --profile fake up`. Behaviour is scripted per
model name: latency, queued one-off faults, a permanent fault, and its own rate limits (so a test can
prove the gateway never triggers them). Run standalone:  python -m planner.fake_provider
"""
from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response


@dataclass
class Behavior:
    latency_s: float = 0.0
    reply: str = '{"ok": true}'
    reply_fn: object = None           # optional callable(request_body: dict) -> str, for scripted pipelines
    in_tokens: int | None = None      # fixed usage; None = derive from the prompt length
    overhead_tokens: int = 0          # added to derived usage, like a provider's chat-template tokens
    out_tokens: int = 20
    faults: deque = field(default_factory=deque)  # one-off: "429" "500" "hang" "bad_json" "empty" "401"
    always: str | None = None         # permanent fault applied to every request
    rpm: int | None = None            # the provider's own limit; breaches are counted as violations
    tpm: int | None = None
    window_s: float = 60.0


class FakeProvider:
    def __init__(self) -> None:
        self.behaviors: dict[str, Behavior] = {}
        self.log: list[tuple[float, str]] = []           # (time, model) of every accepted request
        self.served_tokens: dict[str, list[int]] = {}      # model -> [input, output] actually returned in `usage`
        self.violations: dict[str, int] = {}              # requests that exceeded the model's own limits
        self.in_flight = 0
        self.max_in_flight = 0
        self._recent: dict[str, deque] = {}
        self.app = self._build()

    def set(self, model: str, **kw) -> Behavior:
        b = self.behaviors.setdefault(model, Behavior())
        for k, v in kw.items():
            setattr(b, k, deque(v) if k == "faults" else v)
        return b

    def _check_limits(self, model: str, b: Behavior, tokens: int) -> bool:
        now = time.monotonic()
        q = self._recent.setdefault(model, deque())
        while q and now - q[0][0] >= b.window_s:
            q.popleft()
        over = (b.rpm is not None and len(q) >= b.rpm) or (b.tpm is not None and sum(t for _, t in q) + tokens > b.tpm)
        if over:
            self.violations[model] = self.violations.get(model, 0) + 1
            return False
        q.append((now, tokens))
        return True

    async def _handle(self, kind: str, request: Request):
        body = await request.json()
        model = body.get("model", "")
        b = self.behaviors.setdefault(model, Behavior())
        text_in = json.dumps(body.get("messages", [])) + str(body.get("system", ""))
        in_tok = b.in_tokens if b.in_tokens is not None else max(1, len(text_in) // 4) + b.overhead_tokens
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            fault = b.faults.popleft() if b.faults else b.always
            if b.latency_s:
                await asyncio.sleep(b.latency_s)
            if fault == "hang":
                await asyncio.sleep(3600)
            if fault == "429":
                return JSONResponse({"error": "rate limited"}, 429, headers={"retry-after": "0.05"})
            if fault == "500":
                return JSONResponse({"error": "boom"}, 500)
            if fault == "401":
                return JSONResponse({"error": "bad key"}, 401)
            if fault == "bad_json":
                return Response(content="<html>not json", media_type="text/plain")
            if not self._check_limits(model, b, in_tok + b.out_tokens):
                return JSONResponse({"error": "provider limit exceeded"}, 429, headers={"retry-after": "0.05"})
            self.log.append((time.monotonic(), model))
            t = self.served_tokens.setdefault(model, [0, 0])
            t[0] += in_tok
            t[1] += b.out_tokens
            reply = "" if fault == "empty" else (b.reply_fn(body) if b.reply_fn else b.reply)
            if kind == "openai":
                return {"choices": [{"message": {"role": "assistant", "content": reply}}],
                        "usage": {"prompt_tokens": in_tok, "completion_tokens": b.out_tokens}}
            return {"content": [{"type": "text", "text": reply}],
                    "usage": {"input_tokens": in_tok, "output_tokens": b.out_tokens}}
        finally:
            self.in_flight -= 1

    def _build(self) -> FastAPI:
        app = FastAPI()

        @app.post("/v1/chat/completions")
        async def chat(request: Request):
            return await self._handle("openai", request)

        @app.post("/v1/messages")
        async def messages(request: Request):
            return await self._handle("anthropic", request)

        return app


if __name__ == "__main__":
    import uvicorn
    fp = FakeProvider()
    uvicorn.run(fp.app, host="0.0.0.0", port=9000)
