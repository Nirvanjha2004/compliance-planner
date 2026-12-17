"""Provider adapters: one HTTP call, normalised result, failures mapped to ProviderError."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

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
    detail = resp.text[:500].replace("\n", " ")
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


def openai_url(base_url: str) -> str:
    """Resolve OpenAI Chat Completions URL whether base_url has `/v1`, a custom path, or bare host."""
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    if urlsplit(base).path in ("", "/"):
        return f"{base}/v1/chat/completions"
    return f"{base}/chat/completions"


def anthropic_url(base_url: str) -> str:
    """Resolve Anthropic Messages URL whether base_url ends with `/v1` (section 4.1 format) or bare host."""
    base = base_url.rstrip("/")
    if base.endswith("/messages"):
        return base
    if base.endswith("/v1"):
        return f"{base}/messages"
    return f"{base}/v1/messages"


def _adapt_param_rejection(cfg: ModelCfg, err: ProviderError) -> bool:
    """If a provider rejects `max_tokens` / `max_completion_tokens` or `temperature` with HTTP 400, update `cfg`
    in memory and return True so the caller immediately retries with the accepted parameter shape."""
    if err.status != 400:
        return False
    msg = err.message.lower()
    changed = False
    bad_words = ("unsupported", "not supported", "does not support", "unknown", "unrecognized",
                 "extra inputs", "not permitted", "only the default", "invalid", "instead")
    if "max_completion_tokens" in msg and cfg.max_tokens_param != "max_completion_tokens":
        cfg.max_tokens_param = "max_completion_tokens"
        changed = True
    elif "max_tokens" in msg and cfg.max_tokens_param == "max_tokens" and any(w in msg for w in bad_words):
        cfg.max_tokens_param = "max_completion_tokens"
        changed = True
    elif ("max_completion_tokens" in msg and cfg.max_tokens_param == "max_completion_tokens"
          and any(w in msg for w in bad_words)):
        cfg.max_tokens_param = "max_tokens"
        changed = True
    if "temperature" in msg and cfg.supports_temperature and any(w in msg for w in bad_words):
        cfg.supports_temperature = False
        changed = True
    return changed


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
    headers = {"Authorization": f"Bearer {_key(cfg)}", "Content-Type": "application/json"}
    url = openai_url(cfg.base_url)
    for _ in range(3):
        token_key = cfg.max_tokens_param or "max_tokens"
        body: dict = {"model": cfg.model, token_key: max_tokens,
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if cfg.supports_temperature:
            body["temperature"] = temperature
        body.update(cfg.extra_body)
        try:
            data = await _post(http, url, headers, body, cfg.timeout_s)
            break
        except ProviderError as err:
            if cfg.api == "openai" and _adapt_param_rejection(cfg, err):
                continue
            raise
    try:
        content = data["choices"][0]["message"].get("content")
        if isinstance(content, list):
            text = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        else:
            text = content or ""
        usage = data.get("usage") or {}
        tin, tout = parse_openai_usage(usage)
        return RawResult(text, tin, tout)
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        raise ProviderError("server", "malformed OpenAI-style response") from e


async def call_anthropic(http, cfg: ModelCfg, system: str, user: str, max_tokens: int, temperature: float) -> RawResult:
    headers = {"x-api-key": _key(cfg), "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
    url = anthropic_url(cfg.base_url)
    for _ in range(2):
        body: dict = {"model": cfg.model, "max_tokens": max_tokens, "system": system,
                      "messages": [{"role": "user", "content": user}]}
        if cfg.supports_temperature:
            body["temperature"] = temperature
        body.update(cfg.extra_body)
        try:
            data = await _post(http, url, headers, body, cfg.timeout_s)
            break
        except ProviderError as err:
            if _adapt_param_rejection(cfg, err):
                continue
            raise
    try:
        text = "".join(b.get("text", "") for b in data["content"] if isinstance(b, dict) and b.get("type") == "text")
        usage = data.get("usage") or {}
        return RawResult(text, usage.get("input_tokens"), usage.get("output_tokens"))
    except (KeyError, TypeError, AttributeError) as e:
        raise ProviderError("server", "malformed Anthropic-style response") from e


ADAPTERS = {"openai": call_openai, "anthropic": call_anthropic}
