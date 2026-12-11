"""派发前的统一安全门：权限规则 + ``agent.pre_dispatch`` 钩子。

## 为什么要有这个模块

这套检查原先只写在 ``maop/maop_execute.py::_check_permission_and_hooks`` 里，
而 ``maop_execute()`` **全仓零生产调用方** —— 三个真实入口（CLI ``run``、
dashboard DAG、chat 回退）全都直接走 ``Dispatcher.dispatch``。于是
``PermissionManager`` 的 fail-closed 判断、``ask`` 转人工、以及 ``pre_dispatch``
钩子否决，在生产路径上一次都没有执行过：``maop run`` 可以派发任意 agent 而没有任何
RBAC。这是一个"函数是对的、但接线在没人走的那条路上"的典型。

现在检查点落在**唯一漏斗** ``Dispatcher.dispatch()`` 上，所以三个入口自动共享同一条门；
``maop_execute`` 也改成调用本模块，避免安全逻辑出现第二份拷贝（本仓有过"同一 bug
只修了一份拷贝"的先例）。

## 默认生效（ADR-031，2026-12-01）

门**默认开启**（``MAOP_PERMISSION_ENFORCE=1`` 是默认）：显式 deny 规则、ask 人工审批、
``pre_dispatch`` 钩子否决**默认全部有效**；每次判定写一条 ``run.policy`` 审计事件。

无匹配规则时**默认放行并记账**（``implicit=True``），不再是"默认 ask → 派发被拒"。
理由：原"默认关"的唯一原因是 ``PermissionManager`` 无匹配规则时返回 ``ask``，
直接开会把没配过规则的用户的所有派发都拒掉（实测 ``tests/test_budget_gate.py``
5 个用例由期望 -6 变成 126）。现在"能否被派发"由 agent 解析层负责
（未注册 / 未安装 → not found），权限门只管"允许做什么动作"。

逃生舱：``MAOP_PERMISSION_ENFORCE=0`` → 回到旧的"门关闭 = 直接放行"行为
（连 ``pre_dispatch`` 钩子也一并跳过）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from maop.core.reliability.error_schema import MaopResult, new_result

logger = logging.getLogger(__name__)

#: 权限拒绝 / 待批准 / 检查失败统一用这个退出码（沿用 maop_execute 的历史取值）。
PERMISSION_DENIED_EXIT_CODE = 126


def _implicit(perm: Any) -> bool:
    """兼容鸭子类型：测试里的 check() 替身可能没有 ``implicit`` 字段。"""
    return bool(getattr(perm, "implicit", False))


def _record_policy(
    trace_id: str,
    agent: str,
    gate: str,
    decision: str,
    reason: str = "",
    matched_rule: str = "",
    implicit: bool = False,
) -> None:
    """把一次治理判定写进 ``run_events``（ADR-031：每次派发都要留痕）。

    ``record_run_event`` 内部对存储失败只记日志不抛异常，因此这里不会影响判定流程。
    """
    if not trace_id:
        return
    try:
        from maop.core.run_events import record_run_event

        record_run_event(
            trace_id,
            "run.policy",
            agent=agent,
            payload={
                "gate": gate,
                "decision": decision,
                "reason": reason[:2000],
                "matched_rule": matched_rule,
                "implicit": implicit,
            },
        )
    except (OSError, ValueError, ImportError) as exc:
        # 审计写不进去不该影响派发本身；记日志即可（不吞异常语义以外的错误）
        logger.warning("[dispatch-gate] run.policy 审计写入失败: %s", exc)


def _project_root() -> Path:
    """仓库根（``py/maop/core/security/dispatch_gate.py`` → 上溯 4 层）。"""
    return Path(__file__).resolve().parents[3]


def permission_enforced() -> bool:
    """当前是否启用派发权限门（``MAOP_PERMISSION_ENFORCE``，默认开）。"""
    from maop.config.settings import get_settings

    return bool(get_settings().permission_enforce)


def _denied(agent: str, task: str, routing_key: str, trace_id: str, error: str) -> MaopResult:
    return new_result(
        agent=agent, task=task,
        exit_code=PERMISSION_DENIED_EXIT_CODE,
        error=error,
        trace_id=trace_id, routing_key=routing_key,
    )


async def check_dispatch_gate(
    *,
    agent: str,
    task: str,
    routing_key: str = "",
    trace_id: str = "",
    permission_manager: Any = None,
) -> MaopResult | None:
    """派发前的安全门。

    Returns
    -------
    MaopResult | None
        ``None`` = 放行；否则是应当直接返回给调用方的拒绝结果。

    门默认开启（``permission_enforce`` 默认 True，ADR-031）。仅在
    显式设 ``MAOP_PERMISSION_ENFORCE=0`` 时**立即返回 None**，回到
    旧的"门关闭=直接放行"行为（逃生舱）。
    """
    if not permission_enforced():
        return None

    # 1) 权限规则：deny 直接拒；ask 建人工审批请求并按拒处理（fail-closed）；
    #    任何异常同样 fail-closed —— 安全检查崩溃绝不能等于放行。
    try:
        from maop.core.security.permission import PermissionManager

        pm = permission_manager if permission_manager is not None else PermissionManager(
            root_dir=str(_project_root())
        )
        perm = pm.check(agent=agent, action=routing_key or "execute")
        if perm.decision == "deny":
            reason = perm.reason or f"rule={perm.matched_rule}"
            logger.warning("[dispatch-gate] DENY agent=%s action=%s (%s)", agent, routing_key, reason)
            _record_policy(trace_id, agent, "permission", "deny", reason, perm.matched_rule, _implicit(perm))
            return _denied(agent, task, routing_key, trace_id, f"Permission denied: {reason}")
        if perm.decision == "ask":
            from maop.core.agent.delegation.human_proxy import HumanProxy

            req_id = HumanProxy(root_dir=str(_project_root())).request(
                task=task, agent=agent, priority="high",
                reason=f"Permission check: agent={agent} action={routing_key or 'execute'}",
                metadata={"routing_key": routing_key, "trace_id": trace_id},
            )
            logger.warning(
                "[dispatch-gate] ASK agent=%s action=%s → 人工审批 %s 挂起，先按拒绝处理",
                agent, routing_key, req_id,
            )
            _record_policy(trace_id, agent, "permission", "ask",
                           f"pending approval request={req_id}", perm.matched_rule, _implicit(perm))
            return _denied(
                agent, task, routing_key, trace_id,
                f"Permission pending human approval (request={req_id}): "
                f"{perm.reason or 'agent=' + agent}",
            )
        # allow：显式规则放行，或"无匹配规则"的默认放行（ADR-031）。
        # 一律记账，便于区分"规则允许"与"默认允许（尚未被规则覆盖）"。
        _record_policy(
            trace_id, agent, "permission", "allow",
            perm.reason or ("implicit allow (no matching rule)" if _implicit(perm) else ""),
            perm.matched_rule, _implicit(perm),
        )
    except Exception as exc:
        logger.error("[dispatch-gate] 权限检查异常（fail-closed）：%s", exc)
        _record_policy(trace_id, agent, "permission", "error", f"permission check failed: {exc}")
        return _denied(agent, task, routing_key, trace_id, f"Permission check failed: {exc}")

    # 2) pre_dispatch 钩子：任一钩子 decision="deny" 即否决整次派发。
    try:
        from maop.core.agent.plugins_hooks.hook_manager import LifecycleEvent, get_hook_manager

        results = await get_hook_manager().trigger(LifecycleEvent.AGENT_PRE_DISPATCH, {
            "agent": agent, "task": task, "routing_key": routing_key, "trace_id": trace_id,
        })
        for hr in results:
            if hr.decision == "deny":
                logger.warning("[dispatch-gate] 钩子否决 agent=%s hook=%s", agent, hr.hook_id)
                _record_policy(trace_id, agent, "pre_dispatch_hook", "deny",
                               f"hook={hr.hook_id} reason={hr.error or 'denied'}", hr.hook_id)
                return _denied(
                    agent, task, routing_key, trace_id,
                    f"Hook vetoed dispatch: hook={hr.hook_id} reason={hr.error or 'denied'}",
                )
    except Exception as exc:
        logger.error("[dispatch-gate] pre_dispatch 钩子异常（fail-closed）：%s", exc)
        return _denied(agent, task, routing_key, trace_id, f"Hook pre_dispatch error (fail-closed): {exc}")

    return None
