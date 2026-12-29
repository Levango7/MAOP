"""C 成本归属钉测：usage → USD 现算（定价来自 models.yaml，测试 mock registry）。

判据不依赖真实定价表（mock ``ModelRegistry.get_model`` 返回固定单价），
避免 models.yaml 调价导致测试漂移。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from maop.core.agent.delegation.pricing import usage_cost_usd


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
    assert usage_cost_usd(usage) == pytest.approx(0.002)


def test_usage_cost_usd_legacy_tokens_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry", _fake_registry(_PRICED)
    )
    usage = {"input_tokens": 1000, "output_tokens": 500, "model": "m1"}
    assert usage_cost_usd(usage) == pytest.approx(0.002)


def test_usage_cost_usd_unpriced_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry",
        _fake_registry(_PRICED, missing=("unknown",)),
    )
    assert usage_cost_usd(None) is None
    assert usage_cost_usd({}) is None
    assert usage_cost_usd({"prompt_tokens": 5}) is None  # 缺 model
    assert (
        usage_cost_usd({"prompt_tokens": 5, "model": "unknown"}) is None
    )


def test_usage_cost_usd_registry_error_is_unpriced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom(**kw: object) -> object:
        raise OSError("models.yaml missing")

    monkeypatch.setattr("maop.model.registry.ModelRegistry", _boom)
    # 读定价失败 → 未计价（None），不是异常、不是 $0。
    assert usage_cost_usd({"prompt_tokens": 1, "model": "m1"}) is None


def test_usage_cost_usd_falls_back_to_provider_cost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """models.yaml 查不到模型 → 回落 CLI 自报成本（provider_cost_usd）。

    opencode ``--format json`` 的事件流不带 model 名（model 是 ``auto``）——
    它的 ``step_finish.cost`` 是唯一可用定价来源（2026-12-29 实测）。
    """
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry",
        _fake_registry(_PRICED, missing=("unknown", "auto")),
    )
    assert usage_cost_usd(
        {"prompt_tokens": 100, "model": "unknown", "provider_cost_usd": 0.0}
    ) == 0.0
    assert usage_cost_usd(
        {"prompt_tokens": 100, "model": "auto", "provider_cost_usd": 0.012}
    ) == pytest.approx(0.012)


def test_usage_cost_usd_registry_price_wins_over_provider_cost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """models.yaml 有的模型按现算走（CLI 自报成本只在登记缺失时兜底）。"""
    monkeypatch.setattr("maop.model.registry.ModelRegistry", _fake_registry(_PRICED))
    usage = {
        "prompt_tokens": 1000, "completion_tokens": 500,
        "model": "m1", "provider_cost_usd": 99.0,
    }
    assert usage_cost_usd(usage) == pytest.approx(0.002)


def test_usage_cost_usd_invalid_provider_cost_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """provider_cost_usd 无效（bool/字符串/负数）不得充当定价。"""
    monkeypatch.setattr(
        "maop.model.registry.ModelRegistry",
        _fake_registry(_PRICED, missing=("unknown",)),
    )
    for bad in (True, "0.5", -1, None):
        assert usage_cost_usd(
            {"prompt_tokens": 1, "model": "unknown", "provider_cost_usd": bad}
        ) is None
