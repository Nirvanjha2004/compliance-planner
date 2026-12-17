"""Model configuration (config/models.yaml) and runtime settings (environment variables)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import yaml

from .errors import PlannerError

ROOT = Path(__file__).resolve().parent.parent.parent


class ConfigError(PlannerError):
    type, status = "config_error", 500


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader. Existing environment variables win. Never prints values."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if m and not line.lstrip().startswith("#"):
            os.environ.setdefault(m.group(1), m.group(2).strip("'\""))


_OPENAI_REASONING_RE = re.compile(r"^(?:openai/)?(?:o[134](?:[-_]|$)|gpt-5(?:[-_]|$))", re.IGNORECASE)


def is_openai_reasoning_model(model_name: str) -> bool:
    """True for OpenAI reasoning / GPT-5 series models that reject `max_tokens` and non-default `temperature`."""
    return bool(_OPENAI_REASONING_RE.match(model_name.strip()))


@dataclass
class ModelCfg:
    id: str
    api: str  # openai | anthropic
    base_url: str
    api_key_env: str
    model: str
    price_in: Decimal  # USD per million input tokens
    price_out: Decimal
    rpm: int
    tpm: int
    rpd: int | None = None
    timeout_s: float = 35.0
    max_output_tokens: int | None = None
    supports_temperature: bool | None = None
    max_tokens_param: str | None = None
    extra_body: dict = field(default_factory=dict)
    fallback: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        reasoning = self.api == "openai" and is_openai_reasoning_model(self.model)
        if self.supports_temperature is None:
            self.supports_temperature = not reasoning
        if self.max_tokens_param is None:
            self.max_tokens_param = "max_completion_tokens" if reasoning else "max_tokens"

    @property
    def price_sum(self) -> Decimal:
        return self.price_in + self.price_out


def load_models(path: Path | str | None = None) -> dict[str, ModelCfg]:
    path = Path(path or os.environ.get("MODELS_CONFIG") or ROOT / "config" / "models.yaml")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ConfigError(f"cannot read model config {path}: {e}") from e
    entries = (raw or {}).get("models")
    if not entries:
        raise ConfigError(f"{path}: no 'models' list found")
    models: dict[str, ModelCfg] = {}
    for i, e in enumerate(entries):
        where = f"{path.name} models[{i}] ({e.get('id', '?')})"
        for req in ("id", "api", "base_url", "api_key_env", "model", "price_per_million_tokens", "limits"):
            if req not in e:
                raise ConfigError(f"{where}: missing required field '{req}'")
        if e["api"] not in ("openai", "anthropic"):
            raise ConfigError(f"{where}: api must be 'openai' or 'anthropic', got {e['api']!r}")
        if e["id"] in models:
            raise ConfigError(f"{where}: duplicate model id")
        max_param = e.get("max_tokens_param")
        if max_param is not None and max_param not in ("max_tokens", "max_completion_tokens"):
            raise ConfigError(f"{where}: max_tokens_param must be 'max_tokens' or 'max_completion_tokens'")
        try:
            price = e["price_per_million_tokens"]
            lim = e["limits"]
            max_out = int(e["max_output_tokens"]) if e.get("max_output_tokens") is not None else None
            sup_temp = bool(e["supports_temperature"]) if "supports_temperature" in e else None
            models[e["id"]] = ModelCfg(
                id=e["id"], api=e["api"], base_url=e["base_url"].rstrip("/"), api_key_env=e["api_key_env"],
                model=e["model"], price_in=Decimal(str(price["input"])), price_out=Decimal(str(price["output"])),
                rpm=int(lim["requests_per_minute"]), tpm=int(lim["tokens_per_minute"]),
                rpd=int(lim["requests_per_day"]) if lim.get("requests_per_day") else None,
                timeout_s=float(e.get("timeout_s", 35)), max_output_tokens=max_out,
                supports_temperature=sup_temp, max_tokens_param=max_param,
                extra_body=dict(e.get("extra_body") or {}), fallback=list(e.get("fallback") or []),
            )
        except (KeyError, ValueError, TypeError) as ex:
            raise ConfigError(f"{where}: bad price/limits ({ex})") from ex
    for m in models.values():
        for f in m.fallback:
            if f not in models:
                raise ConfigError(f"model {m.id}: fallback {f!r} is not a configured model id")
    return models


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass
class Settings:
    max_cost_per_request_usd: float = 1.00
    total_budget_usd: float = 25.00
    max_concurrency: int = 25
    max_attempts: int = 3
    backoff_base_s: float = 0.5
    backoff_cap_s: float = 8.0
    rate_fallback_wait_s: float = 8.0   # pass 1: how long to queue on one model before trying the next
    rate_wait_max_s: float = 240.0      # pass 2: if every model was merely busy, queue this long on the first choice
    breaker_threshold: int = 3
    breaker_cool_s: float = 30.0
    rate_window_s: float = 60.0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            max_cost_per_request_usd=_f("MAX_COST_PER_REQUEST_USD", 1.00),
            total_budget_usd=_f("TOTAL_BUDGET_USD", 25.00),
            max_concurrency=int(_f("MAX_CONCURRENCY", 25)),
            max_attempts=int(_f("MAX_ATTEMPTS", 3)),
            backoff_base_s=_f("BACKOFF_BASE_S", 0.5),
            backoff_cap_s=_f("BACKOFF_CAP_S", 8.0),
            rate_fallback_wait_s=_f("RATE_FALLBACK_WAIT_S", 8.0),
            rate_wait_max_s=_f("RATE_WAIT_MAX_S", 240.0),
            breaker_threshold=int(_f("BREAKER_THRESHOLD", 3)),
            breaker_cool_s=_f("BREAKER_COOL_S", 30.0),
        )
