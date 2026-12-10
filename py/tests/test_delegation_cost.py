"""C 成本归属钉测：usage → USD 现算（定价来自 models.yaml，测试 mock registry）。

判据不依赖真实定价表（mock ``ModelRegistry.get_model`` 返回固定单价），
避免 models.yaml 调价导致测试漂移。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from maop.dashboard.routers import engine_router


def _fake_registry(model_def: object, missing: tuple[str, ...] = ()) -> object:
    def get_model(name: str) -> object:
        return None if name in missing else model_def

    return lambda **kw: SimpleNamespace(get_model=get_model)


_PRICED = SimpleNamespace(cost_per_1k_input=0.001, cost_per_1k_output=0.002)


def test_usage_cost_usd_prices_from_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry", _fake_registry(_PRICED)
    )
    usage = {"prompt_tokens": 1000, "completion_tokens": 500, "model": "m1"}
    # 1000/1000*0.001 + 500/1000*0.002 = 0.002
    assert engine_router._usage_cost_usd(usage) == pytest.approx(0.002)


def test_usage_cost_usd_legacy_tokens_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry", _fake_registry(_PRICED)
    )
    usage = {"input_tokens": 1000, "output_tokens": 500, "model": "m1"}
    assert engine_router._usage_cost_usd(usage) == pytest.approx(0.002)


def test_usage_cost_usd_unpriced_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry",
        _fake_registry(_PRICED, missing=("unknown",)),
    )
    assert engine_router._usage_cost_usd(None) is None
    assert engine_router._usage_cost_usd({}) is None
    assert engine_router._usage_cost_usd({"prompt_tokens": 5}) is None  # 缺 model
    assert (
        engine_router._usage_cost_usd({"prompt_tokens": 5, "model": "unknown"}) is None
    )


def test_usage_cost_usd_registry_error_is_unpriced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom(**kw: object) -> object:
        raise OSError("models.yaml missing")

    monkeypatch.setattr("maop.model.registry.ModelRegistry", _boom)
    # 读定价失败 → 未计价（None），不是异常、不是 $0。
    assert engine_router._usage_cost_usd({"prompt_tokens": 1, "model": "m1"}) is None
