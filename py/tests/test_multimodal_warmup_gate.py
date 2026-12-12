"""启动多模态预热闸门回归（2026-12-12 warmup 导入死锁热修）。

背景：warmup daemon 线程的 sklearn→pandas→pyarrow 导入链会与首次 engine
派发的模块导入交错成 per-module 死锁，导致所有 /api/engine/* 请求整
timeout（无线程活动、无子进程）。修复 = 默认关闭，MAOP_MULTIMODAL_WARMUP=1 显式
opt-in；本测试钉住闸门矩阵与默认值，防止回退成"默认开"。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import maop.dashboard.server as server_mod


def _settings_with(warmup: bool) -> SimpleNamespace:
    return SimpleNamespace(multimodal_warmup=warmup)


@pytest.mark.parametrize(
    "bg_enabled,warmup,expected",
    [
        (True, True, True),
        (True, False, False),
        (False, True, False),
        (False, False, False),
    ],
)
def test_warm_gate_matrix(monkeypatch, bg_enabled, warmup, expected):
    monkeypatch.setattr(
        server_mod, "_get_settings", lambda: _settings_with(warmup)
    )
    assert server_mod._should_warm_multimodal(bg_enabled) is expected


def test_settings_default_is_off(monkeypatch):
    """默认必须是关闭——开启会复现导入死锁（回归防线）。"""
    monkeypatch.delenv("MAOP_MULTIMODAL_WARMUP", raising=False)
    from maop.config.settings import MAOPSettings

    assert MAOPSettings().multimodal_warmup is False


def test_settings_env_opt_in(monkeypatch):
    monkeypatch.setenv("MAOP_MULTIMODAL_WARMUP", "1")
    from maop.config.settings import MAOPSettings

    assert MAOPSettings().multimodal_warmup is True
