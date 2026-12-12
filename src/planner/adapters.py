"""Provider adapters: one HTTP call, normalised result, failures mapped to ProviderError."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass

import httpx

from .config import ModelCfg
from .errors import ProviderError


@dataclass
class RawResult:
    text: str
    input_tokens: int | None
    output_tokens: int | None


def _retry_after(resp: httpx.Response) -> float | None:
    v = resp.headers.get("retry-after")
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


def _map_status(resp: httpx.Response) -> ProviderError | None:
    code = resp.status_code
    if code < 400:
        return None
    detail = resp.text[:200].replace("\n", " ")
    if code == 429:
        return ProviderError("rate_limit", f"HTTP 429: {detail}", code, _retry_after(resp))
    if code in (408, 409) or code >= 500:
        return ProviderError("server", f"HTTP {code}: {detail}", code, _retry_after(resp))
    return ProviderError("client", f"HTTP {code}: {detail}", code)  # bad key, bad request: do not retry


def _key(cfg: ModelCfg) -> str:
    key = os.environ.get(cfg.api_key_env)
    if not key:
        raise ProviderError("client", f"environment variable {cfg.api_key_env} is not set (model {cfg.id})")
    return key


def parse_openai_usage(usage: dict) -> tuple[int | None, int | None]:
    """(input, output) tokens. Gemini counts hidden thinking tokens in total_tokens but not in completion_tokens,
    so output is taken as total - prompt when that is larger (otherwise the ledger would undercount spend)."""
    tin, tout, total = usage.get("prompt_tokens"), usage.get("completion_tokens"), usage.get("total_tokens")
    if tin is not None and tout is not None and total is not None and total - tin > tout:
        tout = total - tin
    return tin, tout


async def _post(http: httpx.AsyncClient, url: str, headers: dict, body: dict, timeout: float) -> dict:
    try:  # wait_for is a hard wall-clock deadline for the whole call, whatever the transport does
        resp = await asyncio.wait_for(http.post(url, headers=headers, json=body, timeout=timeout), timeout)
    except (httpx.TimeoutException, asyncio.TimeoutError) as e:
        raise ProviderError("timeout", f"timed out after {timeout:.0f}s") from e
    except httpx.TransportError as e:
        raise ProviderError("connection", f"connection error: {type(e).__name__}") from e
    err = _map_status(resp)
    if err:
        raise err
    try:
        return resp.json()
    except ValueError as e:
        raise ProviderError("server", "provider returned a non-JSON body", resp.status_code) from e


async def call_openai(http, cfg: ModelCfg, system: str, user: str, max_tokens: int, temperature: float) -> RawResult:
    body = {"model": cfg.model, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if cfg.supports_temperature:
        body["temperature"] = temperature
    body.update(cfg.extra_body)
    data = await _post(http, f"{cfg.base_url}/chat/completions",
                       {"Authorization": f"Bearer {_key(cfg)}", "Content-Type": "application/json"}, body, cfg.timeout_s)
    try:
        text = data["choices"][0]["message"].get("content") or ""
        usage = data.get("usage") or {}
        tin, tout = parse_openai_usage(usage)
        return RawResult(text, tin, tout)
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        raise ProviderError("server", "malformed OpenAI-style response") from e


async def call_anthropic(http, cfg: ModelCfg, system: str, user: str, max_tokens: int, temperature: float) -> RawResult:
    body = {"model": cfg.model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": user}]}
    if cfg.supports_temperature:
        body["temperature"] = temperature
    body.update(cfg.extra_body)
    data = await _post(http, f"{cfg.base_url}/v1/messages",
                       {"x-api-key": _key(cfg), "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
                       body, cfg.timeout_s)
    try:
        text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        usage = data.get("usage") or {}
        return RawResult(text, usage.get("input_tokens"), usage.get("output_tokens"))
    except (KeyError, TypeError, AttributeError) as e:
        raise ProviderError("server", "malformed Anthropic-style response") from e


ADAPTERS = {"openai": call_openai, "anthropic": call_anthropic}
