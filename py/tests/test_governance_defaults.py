"""治理默认生效的回归测试（ADR-031，2026-12-01）。

覆盖四件事，每条都对应设计文档里的验收标准：

1. **权限门**：默认开；无匹配规则 = 放行但记账（implicit）；显式 deny/ask 仍然拦截；
   每次判定写一条 `run.policy` 审计事件。
3. **预算**：限额从 settings 读（可配）；未计价调用带 `cost_source="unpriced"`。
4. **派发环境**：默认完整继承；严格模式按允许清单裁剪；环境变量**名字**可审计；
   5 处子进程启动一律 `stdin=DEVNULL`（不抢 MAOP 的终端输入）。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from maop.core.security.dispatch_gate import (
    PERMISSION_DENIED_EXIT_CODE,
    check_dispatch_gate,
)
from maop.core.security.permission import PermissionManager


def _settings(**overrides):
    """构造 settings 替身（只带本文件用到的字段）。"""
    base = {
        "permission_enforce": True,
        "subagent_llm": False,
        "env_strict": False,
        "unpriced_call_cost_usd": 0.0,
        "budget_daily_limit_usd": 0.0,
        "budget_monthly_limit_usd": 0.0,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


# ── 2. 权限门默认开 + 无规则放行并记账 ─────────────────────────────────


def test_permission_enforce_defaults_to_true() -> None:
    from maop.config.settings import get_settings

    assert get_settings().permission_enforce is True


def test_no_rule_means_allow_and_implicit(tmp_path) -> None:
    pm = PermissionManager(root_dir=str(tmp_path))
    check = pm.check(agent="never-configured-agent", action="execute")
    assert check.decision == "allow"
    assert check.allowed is True
    assert check.implicit is True


def test_explicit_deny_still_denies(tmp_path) -> None:
    pm = PermissionManager(root_dir=str(tmp_path))
    pm.add_rule(agent="a", action="*", decision="deny", reason="nope")
    check = pm.check(agent="a", action="execute")
    assert check.decision == "deny"
    assert check.allowed is False
    assert check.implicit is False


def test_gate_records_run_policy_event(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """每次判定都要留痕（run.policy），否则"治理默认开"只是口头承诺。"""
    events: list[tuple] = []

    def _record(trace_id, kind, agent="", **kw):
        events.append((trace_id, kind, agent, kw.get("payload", {})))

    monkeypatch.setattr("maop.core.run_events.record_run_event", _record)
    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings())

    pm = PermissionManager(root_dir=str(tmp_path))
    result = asyncio.run(check_dispatch_gate(
        agent="a", task="t", routing_key="codegen", trace_id="tr-1", permission_manager=pm,
    ))
    assert result is None  # 无规则 → 放行
    kinds = [e[1] for e in events]
    assert "run.policy" in kinds
    policy = next(e[3] for e in events if e[1] == "run.policy")
    assert policy["gate"] == "permission"
    assert policy["decision"] == "allow"
    assert policy["implicit"] is True


def test_gate_denies_on_explicit_deny_rule(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings())
    pm = PermissionManager(root_dir=str(tmp_path))
    pm.add_rule(agent="a", action="*", decision="deny", reason="nope")
    blocked = asyncio.run(check_dispatch_gate(
        agent="a", task="t", routing_key="codegen", trace_id="tr-2", permission_manager=pm,
    ))
    assert blocked is not None
    assert blocked.exit_code == PERMISSION_DENIED_EXIT_CODE


def test_gate_bypass_switch(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """逃生舱：门关闭时完全放行（连 deny 规则也不看）。"""
    monkeypatch.setattr("maop.config.settings.get_settings",
                        lambda: _settings(permission_enforce=False))
    pm = PermissionManager(root_dir=str(tmp_path))
    pm.add_rule(agent="a", action="*", decision="deny", reason="nope")
    assert asyncio.run(check_dispatch_gate(
        agent="a", task="t", routing_key="codegen", trace_id="tr-3", permission_manager=pm,
    )) is None


# ── 3. 预算可配 + 未计价可观测 ────────────────────────────────────────


def test_budget_limits_read_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.delegate.dispatch_core import _configured_budget_limits

    monkeypatch.setattr("maop.config.settings.get_settings",
                        lambda: _settings(budget_daily_limit_usd=3.5, budget_monthly_limit_usd=40.0))
    daily, monthly = _configured_budget_limits()
    assert daily == 3.5
    assert monthly == 40.0


def test_budget_limits_fall_back_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """两个限额都是 0（不限）时回落既有默认值，行为不变。"""
    from maop.delegate.dispatch_core import _configured_budget_limits

    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings())
    assert _configured_budget_limits() == (None, None)


def test_unpriced_call_cost_default_is_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.cost_reconciliation import _unpriced_call_cost_usd

    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings())
    assert _unpriced_call_cost_usd() == 0.0

    monkeypatch.setattr("maop.config.settings.get_settings",
                        lambda: _settings(unpriced_call_cost_usd=0.05))
    assert _unpriced_call_cost_usd() == 0.05


# ── 4. 派发环境 ────────────────────────────────────────────────────────


def test_env_defaults_to_full_inheritance(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.delegate import env_policy

    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings())
    cfg = SimpleNamespace(env={})
    env = env_policy.build_agent_env(cfg)
    # 关键基础变量必须在（严格模式漏一个就会打挂外部 CLI）
    assert "PATH" in env
    assert env_policy.env_key_names(env)


def test_env_strict_mode_keeps_required_and_maop_switches(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.delegate import env_policy

    monkeypatch.setattr("maop.config.settings.get_settings", lambda: _settings(env_strict=True))
    monkeypatch.setenv("MAOP_PERMISSION_ENFORCE", "1")
    monkeypatch.setenv("SOME_IRRELEVANT_VAR", "x")
    cfg = SimpleNamespace(env={"ADAPTER_DECLARED": "1"})
    env = env_policy.build_agent_env(cfg)
    assert "PATH" in env
    assert env.get("MAOP_PERMISSION_ENFORCE") == "1"   # 治理开关必须透传
    assert env.get("ADAPTER_DECLARED") == "1"          # 适配器声明优先
    assert "SOME_IRRELEVANT_VAR" not in env            # 无关变量被裁掉


def test_env_key_names_exposes_names_only() -> None:
    from maop.delegate.env_policy import env_key_names

    names = env_key_names({"A": "1", "B": "2"})
    assert names == ["A", "B"]
    assert all("=" not in n for n in names)


def test_drivers_use_devnull_stdin() -> None:
    """5 处子进程启动都显式接管 stdin（否则外部 CLI 会抢 MAOP 的终端输入）。

    ADR-031 默认语义 = DEVNULL；切片10 的 task_via_stdin 是唯一例外——显式
    PIPE 且严格受 ``stdin_data is not None`` 条件约束（条件不存在时不得留
    裸 PIPE，否则长任务路径会退化为永远等待 stdin）。
    """
    from pathlib import Path

    import maop.delegate.drivers as drivers_mod

    src = Path(drivers_mod.__file__).read_text(encoding="utf-8")
    assert src.count("create_subprocess_exec") == 5
    # 每处 create 都必须显式给 stdin（不许回到继承父进程终端）。
    assert src.count("stdin=") == 5
    # 默认 DEVNULL：5 处（4 处直接 + 条件分支的 else）。
    assert src.count("asyncio.subprocess.DEVNULL") == 5
    # 唯一的 stdin PIPE 是切片10 例外：单行条件 if stdin_data ... else DEVNULL。
    assert (
        src.count(
            "stdin=asyncio.subprocess.PIPE if stdin_data is not None else asyncio.subprocess.DEVNULL"
        )
        == 1
    )
    assert src.count("else asyncio.subprocess.DEVNULL") == 1
    assert "if stdin_data is not None" in src
