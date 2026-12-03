"""派发安全门（`core/security/dispatch_gate.py`）与它的**接线**测试。

背景：这套检查原先只在 `maop/maop_execute.py::_check_permission_and_hooks` 里，而
`maop_execute()` 全仓零生产调用方 ⇒ 三个真实入口（CLI run / dashboard DAG / chat 回退）
全都绕过权限判断与 `pre_dispatch` 钩子。现在门接在唯一漏斗 `Dispatcher.dispatch()` 上。

本文件有两层，缺一不可：

* **策略层**：开关语义（**默认开** = ADR-031 之后；`MAOP_PERMISSION_ENFORCE=0` 可关闭）、
  无规则命中 = 放行并记账（implicit）、deny/ask/异常一律 fail-closed、钩子否决。
* **接线层**：`Dispatcher.dispatch` 真的会调用它，且在门拒绝时**根本不进入
  `_dispatch_impl`**（= 不落任何 driver / 子进程）。只测策略层的话，把 dispatch 里那几行
  删掉照样全绿 —— 本仓栽过同形的坑（函数对但没人调用）。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from maop.core.reliability.error_schema import new_result
from maop.core.security.dispatch_gate import (
    PERMISSION_DENIED_EXIT_CODE,
    check_dispatch_gate,
)
from maop.delegate.dispatcher import Dispatcher, DispatchResult


class _FakePM:
    """替身：只回答一次 check()，用于钉判定分支。"""

    def __init__(self, decision: str, reason: str = "", matched_rule: str = "r1") -> None:
        self._check = SimpleNamespace(
            decision=decision, reason=reason, matched_rule=matched_rule,
            allowed=(decision == "allow"),
        )

    def check(self, agent: str, action: str = "*"):
        return self._check


def _set_enforce(monkeypatch: pytest.MonkeyPatch, on: bool) -> None:
    """切换 `MAOP_PERMISSION_ENFORCE`（真实读取点：settings 单例）。"""
    monkeypatch.setattr(
        "maop.config.settings.get_settings",
        lambda: SimpleNamespace(permission_enforce=on),
    )


def _gate(**kw):
    params = {"agent": "a", "task": "t", "routing_key": "codegen", "trace_id": "tr-1"}
    params.update(kw)
    return asyncio.run(check_dispatch_gate(**params))


# ── 策略层 ───────────────────────────────────────────────────────────


def test_gate_is_bypassed_when_enforcement_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """逃生舱：``MAOP_PERMISSION_ENFORCE=0`` 时门完全不动任何行为。

    ADR-031（2026-12-01）把默认改成了"门默认开"，但**必须**保留一键回退：
    显式 deny 规则会在升级后立即生效，没有逃生舱就等于把用户锁死。
    """
    _set_enforce(monkeypatch, False)
    # 即便存在一条 deny 规则，关闭时也必须放行（门不动任何行为）
    assert _gate(permission_manager=_FakePM("deny")) is None


def test_gate_denies_on_deny_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_enforce(monkeypatch, True)
    blocked = _gate(permission_manager=_FakePM("deny", reason="nope"))
    assert blocked is not None
    assert blocked.exit_code == PERMISSION_DENIED_EXIT_CODE
    assert "Permission denied" in (blocked.error or "") and "nope" in (blocked.error or "")


def test_gate_asks_human_and_denies_until_approved(monkeypatch: pytest.MonkeyPatch) -> None:
    """`ask` 不是放行：建人工审批请求，并按拒绝返回（fail-closed）。"""
    _set_enforce(monkeypatch, True)
    created: list[dict] = []

    import maop.core.agent.delegation.human_proxy as hp_mod

    class _HP:
        def __init__(self, **_kw) -> None: ...
        def request(self, **kw):
            created.append(kw)
            return "req-123"

    monkeypatch.setattr(hp_mod, "HumanProxy", _HP)
    blocked = _gate(permission_manager=_FakePM("ask"))
    assert blocked is not None and blocked.exit_code == PERMISSION_DENIED_EXIT_CODE
    assert "pending human approval" in (blocked.error or "")
    assert created, "ask 必须真的建了人工审批请求，否则人工永远看不到"


def test_gate_fails_closed_when_permission_check_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """安全检查崩溃绝不能等于放行。"""
    _set_enforce(monkeypatch, True)

    class _BoomPM:
        def check(self, agent: str, action: str = "*"):
            raise RuntimeError("rule table corrupted")

    blocked = _gate(permission_manager=_BoomPM())
    assert blocked is not None and blocked.exit_code == PERMISSION_DENIED_EXIT_CODE
    assert "fail" in (blocked.error or "").lower()


def test_gate_allows_when_rule_allows(monkeypatch: pytest.MonkeyPatch) -> None:
    """正对照：allow 时放行 —— 否则上面的拒绝用例可能因为"总是拒绝"而假绿。"""
    _set_enforce(monkeypatch, True)
    assert _gate(permission_manager=_FakePM("allow")) is None


def test_gate_allows_by_default_when_no_rule_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    """真实 PermissionManager：无匹配规则 = **放行（隐式）**，不是拒绝。

    ADR-031（2026-12-01）改了默认语义：原先"无匹配规则 → ask → 拒绝"会让
    "权限门默认开"等同于"开箱即用的派发全被拒"（实测：门默认开时
    ``tests/test_budget_gate.py`` 5 个用例由期望 -6 变成 126 全红）。
    现在"能否被派发"交回 agent 解析层（未注册/未安装 → not found），
    权限门只管"允许做什么动作"：无规则 = 放行，但**必须记账**（implicit）。
    """
    _set_enforce(monkeypatch, True)
    from maop.core.security.permission import PermissionManager

    pm = PermissionManager(root_dir=".")
    assert _gate(agent="never-configured-agent", permission_manager=pm) is None
    # 语义断言：无规则命中时判定为 allow + implicit（便于审计区分"规则允许"与"默认允许"）
    check = pm.check(agent="never-configured-agent", action="execute")
    assert check.decision == "allow"
    assert check.implicit is True


def test_gate_allows_after_an_allow_rule_is_added(monkeypatch: pytest.MonkeyPatch) -> None:
    """补上 allow 规则后同一 agent 放行 —— 证明上一条不是"永远放行"。"""
    _set_enforce(monkeypatch, True)
    from maop.core.security.permission import PermissionManager

    pm = PermissionManager(root_dir=".")
    pm.add_rule(agent="configured-agent", action="*", decision="allow", reason="seed")
    assert _gate(agent="configured-agent", permission_manager=pm) is None
    check = pm.check(agent="configured-agent", action="*")
    assert check.decision == "allow"
    assert check.implicit is False  # 显式规则命中，不是隐式放行


def test_rule_action_matches_the_routing_key_not_the_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """`action` 维度取的是**派发 routing_key**，不是 agent 名。

    启用权限门时最容易写错的就是这条：规则里把 agent 名当 action 填，门永远判 `ask` ⇒
    整个开关看起来"配了但没生效"。上面几条用例一律用 `action="*"`，恰好把这根轴遮住了，
    所以这里用真实 PermissionManager 两个方向都钉一遍。
    """
    _set_enforce(monkeypatch, True)
    from maop.core.security.permission import PermissionManager

    pm = PermissionManager(root_dir=".", default_decision="ask")
    pm.add_rule(
        agent="rk-agent", action="code.generate", decision="allow", reason="按 routing_key 放行",
    )

    # 命中：routing_key 与规则 action 一致
    assert _gate(agent="rk-agent", routing_key="code.generate", permission_manager=pm) is None
    # 不命中：换了 routing_key，同 agent 仍被拒（而不是"agent 有规则就放行"）
    blocked = _gate(agent="rk-agent", routing_key="code.other", permission_manager=pm)
    assert blocked is not None and blocked.exit_code == PERMISSION_DENIED_EXIT_CODE
    # 拿 agent 名当 action 填 —— 这就是运维最容易犯的错，必须判不出来
    wrong_way = _gate(agent="rk-agent", routing_key="rk-agent", permission_manager=pm)
    assert wrong_way is not None, "把 agent 名当 action 也能过，说明 action 这根轴没被真正使用"


def test_default_action_is_execute_when_routing_key_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """`routing_key` 为空时门用 `"execute"` 兜底（`dispatch_gate.py` 的 `routing_key or "execute"`）。"""
    _set_enforce(monkeypatch, True)
    from maop.core.security.permission import PermissionManager

    pm = PermissionManager(root_dir=".", default_decision="ask")
    pm.add_rule(agent="nokey-agent", action="execute", decision="allow", reason="默认动作放行")

    assert _gate(agent="nokey-agent", routing_key="", permission_manager=pm) is None
    blocked = _gate(agent="nokey-agent", routing_key="something", permission_manager=pm)
    assert blocked is not None and blocked.exit_code == PERMISSION_DENIED_EXIT_CODE


def test_pre_dispatch_hook_can_veto(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_enforce(monkeypatch, True)
    import maop.core.agent.plugins_hooks.hook_manager as hm_mod

    async def _trigger(_event, _payload):
        return [SimpleNamespace(decision="deny", hook_id="hook-x", error="forbidden by policy")]

    monkeypatch.setattr(hm_mod, "get_hook_manager", lambda: SimpleNamespace(trigger=_trigger))
    blocked = _gate(permission_manager=_FakePM("allow"))
    assert blocked is not None and blocked.exit_code == PERMISSION_DENIED_EXIT_CODE
    assert "hook-x" in (blocked.error or "")


# ── 接线层：门必须在唯一漏斗上，且在 driver 之前 ──────────────────────


def _spy_impl(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """把 `_dispatch_impl` 换成哨兵：只记录"有没有被走到"。"""
    reached: list[tuple] = []

    async def _impl(self, agent, task, **kw):
        reached.append((agent, task))
        return DispatchResult(
            result=new_result(agent=agent, task=task, exit_code=0, stdout="ran"),
        )

    monkeypatch.setattr(Dispatcher, "_dispatch_impl", _impl)
    return reached


def test_dispatch_denies_before_reaching_the_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    """核心接线证明：门拒绝时**不进入** `_dispatch_impl`（于是不落任何 driver）。"""
    _set_enforce(monkeypatch, True)
    reached = _spy_impl(monkeypatch)
    from maop.core.security.permission import PermissionManager

    PermissionManager(root_dir=".").add_rule(
        agent="blocked-agent", action="*", decision="deny", reason="unit-test deny",
    )

    res = asyncio.run(Dispatcher().dispatch(agent="blocked-agent", task="t"))
    assert res.result.exit_code == PERMISSION_DENIED_EXIT_CODE, res.result
    assert "Permission denied" in (res.result.error or "")
    assert reached == [], "门拒绝了却仍然走到了 driver —— 接线没生效"


def test_dispatch_proceeds_when_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """正对照：allow 时必须真的走到 `_dispatch_impl`。

    没有这条，`test_dispatch_denies_before_reaching_the_driver` 在"dispatch 里根本没接
    门、而是被别的原因短路"时也可能绿。
    """
    _set_enforce(monkeypatch, True)
    reached = _spy_impl(monkeypatch)
    from maop.core.security.permission import PermissionManager

    PermissionManager(root_dir=".").add_rule(
        agent="ok-agent", action="*", decision="allow", reason="unit-test allow",
    )

    res = asyncio.run(Dispatcher().dispatch(agent="ok-agent", task="t"))
    assert res.result.exit_code == 0, res.result
    assert reached == [("ok-agent", "t")], "allow 了却没到 driver"


def test_dispatch_unchanged_when_gate_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """默认关 + 存在 deny 规则 ⇒ 行为与历史一致（仍会走到 driver）。"""
    _set_enforce(monkeypatch, False)
    reached = _spy_impl(monkeypatch)
    from maop.core.security.permission import PermissionManager

    PermissionManager(root_dir=".").add_rule(
        agent="whatever-agent", action="*", decision="deny", reason="should be ignored",
    )

    res = asyncio.run(Dispatcher().dispatch(agent="whatever-agent", task="t"))
    assert res.result.exit_code == 0, res.result
    assert reached == [("whatever-agent", "t")]


def test_denied_dispatch_is_not_recorded_as_agent_performance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """被拒的派发没到过 driver，不该污染自适应路由的性能统计。"""
    _set_enforce(monkeypatch, True)
    _spy_impl(monkeypatch)
    recorded: list[str] = []
    monkeypatch.setattr(
        Dispatcher, "_record_agent_performance",
        lambda self, agent, routing_key, result: recorded.append(agent),
    )
    from maop.core.security.permission import PermissionManager

    PermissionManager(root_dir=".").add_rule(
        agent="blocked-agent", action="*", decision="deny", reason="unit-test deny",
    )
    asyncio.run(Dispatcher().dispatch(agent="blocked-agent", task="t"))
    assert recorded == [], "被拒的派发被记进了 agent 性能统计"
