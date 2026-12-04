"""ADR-031：自研 LLM 子 agent 默认停用（定位落文的回归测试）。

背景：MAOP 定位为**外部 CLI agent 的编排与治理层**，不提供 agent 运行时。
``SubAgentManager.spawn`` → ``_execute_agent`` → ``_invoke_llm`` 这条"用 MAOP 自带
LLM 跑子 agent"的路径，默认必须停用；逃生舱 ``MAOP_SUBAGENT_LLM=1``。

⚠️ 不受影响的路径：``SubAgentDelegate.spawn_child``（同步层级委派，只登记子 agent 行与
深度控制、**不调用 LLM**）—— 派发链正在使用它（``delegate/dispatch_impl.py``），
本文件第 3 个用例专门钉住这一点。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from maop.core.agent.delegation import subagent_lifecycle as sub_lifecycle


def _settings(**overrides):
    """构造 settings 替身（只带本文件用到的字段）。"""
    base = {"subagent_llm": False}
    base.update(overrides)
    return SimpleNamespace(**base)


def test_llm_subagent_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings())
    assert sub_lifecycle.llm_subagent_enabled() is False

    mgr = sub_lifecycle.SubAgentManager(root_dir=".")
    with pytest.raises(RuntimeError) as exc:
        asyncio.run(mgr.spawn(config=sub_lifecycle.AgentConfig(name="x", model="m"), task="t"))
    assert "ADR-031" in str(exc.value)


def test_llm_subagent_can_be_reenabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings(subagent_llm=True))
    assert sub_lifecycle.llm_subagent_enabled() is True


def test_spawn_child_is_not_affected(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """派发链用的 ``spawn_child``（只登记、不调 LLM）不受 ADR-031 影响。"""
    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings())
    mgr = sub_lifecycle.SubAgentManager(root_dir=str(tmp_path))
    info = mgr.spawn_child(parent="parent", agent="child", task="t")
    assert info.id
