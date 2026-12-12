from decimal import Decimal

import httpx
import pytest

from planner.config import ModelCfg, Settings
from planner.cost import Ledger
from planner.fake_provider import FakeProvider
from planner.gateway import Gateway


def make_cfg(model_id: str, api: str = "openai", price=(1.0, 2.0), rpm=1000, tpm=10**7, timeout_s=1.0, **kw) -> ModelCfg:
    base = "http://fake/v1" if api == "openai" else "http://fake"
    return ModelCfg(id=model_id, api=api, base_url=base, api_key_env="FAKE_KEY", model=model_id,
                    price_in=Decimal(str(price[0])), price_out=Decimal(str(price[1])), rpm=rpm, tpm=tpm,
                    timeout_s=timeout_s, **kw)


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("FAKE_KEY", "test-key")


@pytest.fixture
def fake():
    return FakeProvider()


@pytest.fixture
def build(fake):
    """build(models, **settings) -> (gateway, ledger). Talks to the fake provider in-process."""
    made = []

    def _build(models, total_budget=100.0, per_request=10.0, **settings):
        s = Settings(max_cost_per_request_usd=per_request, total_budget_usd=total_budget,
                     backoff_base_s=0.001, backoff_cap_s=0.005, **settings)
        ledger = Ledger(total_budget, per_request)
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app))
        gw = Gateway({m.id: m for m in models}, s, ledger, http)
        made.append(gw)
        return gw, ledger

    yield _build
