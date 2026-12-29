"""MAOP Delegate Dispatcher — Core Dispatcher class & decision record.

Split out from ``dispatcher.py`` for maintainability. This module hosts
the :class:`Dispatcher` class (config-driven agent dispatch with
circuit-breaker protection). The class is composed from three mixins:

- :class:`DispatchPriorityMixin` (dispatch_priority.py) — priority queue
- :class:`DispatchRecordingMixin` (dispatch_recording.py) — SLA & perf
- :class:`DispatchImplMixin` (dispatch_impl.py) — init, config, _dispatch_impl

This module retains :meth:`dispatch` and :meth:`_dispatch_impl_inner` (the
two largest methods) because tests patch ``otel_span`` on this module and
check source for ``CostTracker`` — moving them would break those contracts.

The :func:`_record_dispatcher_decision` helper is re-exported from
``dispatch_impl.py`` so that ``from maop.delegate.dispatch_core import
Dispatcher, _record_dispatcher_decision`` continues to work.

These symbols are re-exported from ``maop.delegate.dispatcher`` so that
existing callers (``from maop.delegate.dispatcher import Dispatcher``)
continue to work without changes.

Implementation is unchanged — only the module location has moved. The
logger name is pinned to ``maop.delegate.dispatcher`` to preserve log
output exactly as before the split.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from maop.core.monitoring.otel import get_tracer
from maop.core.monitoring.otel import span as otel_span
from maop.core.reliability.dry_run import DRY_RUN_PREAMBLE
from maop.core.reliability.error_schema import new_result
from maop.core.security.dispatch_gate import (
    PERMISSION_DENIED_EXIT_CODE,
    check_dispatch_gate,
)
from maop.core.security.scope_sandbox import active_sealed_scope
from maop.core.security.tenant_acl import tenant_acl_block_reason
from maop.core.security.tenant_quota import tenant_dispatch_quota_block_reason
from maop.delegate.dispatch_impl import (
    DispatchImplMixin,
    _record_dispatcher_decision,
)
from maop.delegate.dispatch_priority import DispatchPriorityMixin
from maop.delegate.dispatch_recording import DispatchRecordingMixin
from maop.delegate.drivers import DRIVERS as _DRIVERS
from maop.delegate.models import DispatchResult


def _configured_budget_limits() -> tuple[float | None, float | None]:
    """读取配置化预算限额（ADR-031）。

    返回 ``(daily, monthly)``；任一为 ``None`` 表示**该维度不限**
    （settings 中 0 或缺省 = 无限额，文档语义）。

    来源：``settings.budget_daily_limit_usd`` / ``budget_monthly_limit_usd``
    （env ``MAOP_BUDGET_DAILY_LIMIT_USD`` / ``MAOP_BUDGET_MONTHLY_LIMIT_USD``，
    也可在 Dashboard「成本追踪」页配置）。
    """
    try:
        from maop.config.settings import get_settings

        s = get_settings()
        daily = float(s.budget_daily_limit_usd)
        monthly = float(s.budget_monthly_limit_usd)
    except (OSError, ValueError) as exc:  # pydantic ValidationError 继承 ValueError
        logger.warning("[dispatch] 读取预算限额失败，沿用默认: %s", exc)
        return None, None
    return (daily if daily > 0 else None, monthly if monthly > 0 else None)


def _configured_usage_budget() -> tuple[int | None, float | None, str]:
    """Read call-count, cumulative wall-clock and unpriced-model budget policy."""
    try:
        from maop.config.settings import get_settings

        s = get_settings()
        calls = int(s.budget_daily_call_limit)
        wall = float(s.budget_daily_wall_seconds)
        policy = str(getattr(s, "budget_unpriced_policy", "deny"))
    except (OSError, ValueError) as exc:
        logger.warning("[dispatch] 读取非货币预算限额失败，沿用默认: %s", exc)
        return None, None, "deny"
    return (calls if calls > 0 else None, wall if wall > 0 else None, policy)


def _budget_fail_closed() -> bool:
    try:
        from maop.config.settings import get_settings

        return bool(get_settings().budget_fail_closed)
    except (OSError, ValueError):
        return False


def _has_registered_model_price(model_name: str, root: Any) -> bool:
    """True when the model has a positive per-token price in models.yaml."""
    from maop.model.registry import ModelRegistry

    model = ModelRegistry(project_root=root or None).get_model(model_name)
    if model is None:
        return False
    return bool(
        (getattr(model, "cost_per_1k_input", 0) or 0) > 0
        or (getattr(model, "cost_per_1k_output", 0) or 0) > 0
    )


def _reconcile_dispatch_cost(root: str, exec_result: Any, trace_id: str) -> None:
    """派发完成后记一次成本（ADR-031）。

    记账失败不影响派发结果（``reconcile_cost`` 内部是 best-effort）。
    """
    try:
        from maop.cost_reconciliation import reconcile_cost

        reconcile_cost(root, exec_result, trace_id)
    except (OSError, ValueError, ImportError) as exc:
        logger.warning("[dispatch] 成本对账调用失败（不影响派发结果）: %s", exc)


def _record_budget_policy(trace_id: str, agent: str, decision: str, reason: str) -> None:
    """把预算判定写进 ``run_events``（ADR-031：放行也要留痕）。

    ``record_run_event`` 内部对存储失败只记日志不抛异常。
    """
    if not trace_id:
        return
    try:
        from maop.core.run_events import record_run_event

        record_run_event(trace_id, "run.policy", agent=agent,
                         payload={"gate": "budget", "decision": decision, "reason": reason[:2000]})
    except (OSError, ValueError, ImportError) as exc:
        logger.warning("[dispatch] run.policy(budget) 审计写入失败: %s", exc)

# NOTE: ``_get_load_balancer`` / ``_get_subagent_manager`` are NOT imported
# at module scope here. They are re-exported by ``dispatcher.py`` and tests
# patch them via ``patch("maop.delegate.dispatcher._get_subagent_manager")``.
# For those patches to take effect inside Dispatcher methods, the helpers
# must be resolved through the ``maop.delegate.dispatcher`` namespace at
# call time — hence the in-method lazy imports below (call syntax unchanged).

# Pinned to the original module name so log records are identical to the
# pre-split behaviour (tests / dashboards key on this logger name).
logger = logging.getLogger("maop.delegate.dispatcher")

# P3-fix: _DEFAULT_PRIORITY retained for backward compatibility; the other
# constants now live in dispatch_impl.py next to their consumers.
_DEFAULT_PRIORITY: int = 3               # 默认调度优先级（1=最高, 5=最低）


# ── Dispatcher ────────────────────────────────────────────────

class Dispatcher(DispatchPriorityMixin, DispatchRecordingMixin, DispatchImplMixin):
    """Config-driven agent dispatcher with circuit-breaker protection.

    职责边界（阶段2 P1-1）：
      * 只负责 **单 agent 的同步/异步任务分发**：输入 agent 名 + task，通过 driver
        直接执行并返回 DispatchResult。
      * 不负责 DAG 分层、Redis Streams 入队、多 worker 负载均衡、失败自动重排——
        这些属于 :class:`~maop.core.scheduling.distributed_scheduler.DistributedScheduler`。
      * 两者不互相调用：Dispatcher 不向 DistributedScheduler 入队，
        DistributedScheduler 不调用 Dispatcher.driver。

    Resolution order:
      1. YAML config (agents.yaml / workflows)
      2. AgentRegistry + CapabilityMatcher (auto-discovered agents)

    Usage::

        from maop.delegate import Dispatcher
        from maop.config.loader import ConfigLoader

        loader = ConfigLoader()
        config = loader.load()
        dispatcher = Dispatcher(config)

        result = await dispatcher.dispatch(
            agent="claude", task="write a function",
            routing_key="codegen", trace_id="abc123",
        )
    """


    async def dispatch(
        self,
        agent: str,
        task: str,
        *,
        routing_key: str = "",
        workdir: str = "",
        timeout_seconds: int | None = None,
        trace_id: str = "",
        streamer: Any | None = None,
        priority: int = 3,
        deadline_ms: int | None = None,
        dry_run: bool = False,
        _slot_reserved: bool = False,
        reconcile_cost: bool = True,
    ) -> DispatchResult:
        """Dispatch a task to the specified agent.

        Steps
        -----
        1. Resolve agent config from YAML.
        2. Check circuit-breaker — reject if open.
        3. Execute via the appropriate driver.
        4. Record result in circuit-breaker.
        5. Return DispatchResult envelope.

        dry_run : bool
            T2.1: when True, the plan requested a rehearsal. Sets
            ``MAOP_DRY_RUN=1`` on the driver subprocess env and — for
            agents declaring ``dry_run_supported`` — prepends the
            dry-run preamble (no side effects + emit the marker) to
            the task text. The verify gate remains the arbiter.

        Phase γ-1 SLA parameters
        ------------------------
        priority : int
            Scheduling priority 1 (highest) .. 5 (lowest). Default 3 (normal).
        deadline_ms : int | None
            Absolute deadline timestamp in milliseconds since epoch.
            None means no explicit deadline (best-effort).

        Phase γ-4: the dispatch is wrapped in an outer
        ``routing.dispatcher.dispatch`` span (parent span for the
        routing decision chain) plus the existing inner ``dispatch.{agent}``
        span. A :class:`RoutingDecisionRecord` is persisted so the
        dashboard can explain the dispatch decision.
        """
        _start = time.monotonic()
        sla_tier = self._sla.tier_from_priority(priority)
        # H8 修复：记录委派总数指标
        try:
            from maop.core.monitoring.monitoring import MAOP_DELEGATIONS_TOTAL

            MAOP_DELEGATIONS_TOTAL.inc()
        except Exception:
            # 指标更新失败不应影响业务逻辑
            logger.debug("inc MAOP_DELEGATIONS_TOTAL failed", exc_info=True)
        routing_tracer = get_tracer("maop.routing.dispatcher")
        with otel_span(
            routing_tracer, "routing.dispatcher.dispatch", trace_id=trace_id,
            attributes={
                "routing.agent": agent,
                "routing.routing_key": routing_key,
                "sla.priority": priority,
                "sla.tier": sla_tier,
                "sla.deadline_ms": deadline_ms or 0,
            },
        ) as _routing_span:
            tracer = get_tracer("maop.dispatch")
            with otel_span(tracer, f"dispatch.{agent}", trace_id=trace_id,
                           attributes={"agent": agent, "task": task[:80], "routing_key": routing_key,
                                       "sla.priority": priority, "sla.deadline_ms": deadline_ms or 0}):
                # 派发前安全门（权限规则 + pre_dispatch 钩子），见
                # core/security/dispatch_gate.py。这里是**唯一漏斗**，三个真实入口
                # （CLI run / dashboard DAG / chat 回退）都经此，故门一次接线全覆盖。
                # 默认关闭（MAOP_PERMISSION_ENFORCE 未设时立即返回 None，不改变行为）。
                tenant_gate_block = tenant_acl_block_reason(
                    agent=agent, model=None, trace_id=trace_id, routing_key=routing_key,
                )
                gate_block = (
                    new_result(
                        agent=agent, task=task, exit_code=PERMISSION_DENIED_EXIT_CODE,
                        error=tenant_gate_block, trace_id=trace_id, routing_key=routing_key,
                    )
                    if tenant_gate_block is not None
                    else await check_dispatch_gate(
                        agent=agent, task=task, routing_key=routing_key, trace_id=trace_id,
                    )
                )
                if gate_block is not None:
                    # 被拒的派发没到过 driver：不记 agent 性能（那不是 agent 的执行
                    # 结果，混进去会污染自适应路由/演化分析的统计）。
                    result = DispatchResult(result=gate_block, breaker_tripped=False)
                else:
                    quota_block = tenant_dispatch_quota_block_reason(
                        agent=agent, trace_id=trace_id, routing_key=routing_key,
                    )
                    if quota_block is not None:
                        gate_block = new_result(
                            agent=agent, task=task, exit_code=PERMISSION_DENIED_EXIT_CODE,
                            error=quota_block, trace_id=trace_id, routing_key=routing_key,
                        )
                        result = DispatchResult(result=gate_block, breaker_tripped=False)
                    else:
                        result = await self._dispatch_impl(agent, task, routing_key=routing_key,
                                                            workdir=workdir, timeout_seconds=timeout_seconds,
                                                            trace_id=trace_id, streamer=streamer,
                                                            priority=priority, deadline_ms=deadline_ms,
                                                            dry_run=dry_run,
                                                            _slot_reserved=_slot_reserved)
                        # ADR-031：成本记账下沉到派发层。此前只挂在 MaopLoop 的
                        # execute phase，于是 dashboard DAG / chat 回退 / A2A /
                        # 调度器这些直派路径**根本不记账** —— 预算门看着在跑，
                        # 账面上却是空的。MaopLoop 自己在 phase 层对聚合结果记账，
                        # 所以那条路径传 reconcile_cost=False，避免重复计费。
                        if reconcile_cost and result.result is not None:
                            _reconcile_dispatch_cost(
                                self._root_dir or "", result.result, trace_id or ""
                            )

            # Phase γ-4: set span attributes + persist decision record.
            # The dispatcher span is the PARENT of the routing chain —
            # route_scorer / load_balancer / model_selector spans opened
            # inside _dispatch_impl (via ModelSelector.select_for_routing_key)
            # are children of the inner dispatch.{agent} span, which is
            # itself a child of this routing.dispatcher.dispatch span.
            selected_model = ""
            if self._effective_model is not None:
                selected_model = getattr(self._effective_model, "model_name", "") or ""
            try:
                _routing_span.set_attribute("routing.selected_agent", agent)
                _routing_span.set_attribute("routing.selected_model", selected_model)
                _routing_span.set_attribute("routing.sla_tier", sla_tier)
            except Exception as exc:
                # H10 fix (Phase R7): span 属性设置失败不应静默
                logger.debug("routing span attribute set failed: %s", exc)
            _record_dispatcher_decision(
                trace_id=trace_id, agent=agent, routing_key=routing_key,
                priority=priority, sla_tier=sla_tier, deadline_ms=deadline_ms,
                selected_model=selected_model,
                duration_ms=(time.monotonic() - _start) * 1000.0,
            )
            # C1 fix: 主路径记录 agent 执行性能数据（此前 record() 从不被调用，
            # 自适应路由/演化分析的 agent_performance 表长期为空）
            # 被安全门拒掉的派发没到过 driver，不算一次"agent 执行"，跳过记录。
            if gate_block is None:
                self._record_agent_performance(agent, routing_key, result)
            # H8 修复：记录委派耗时指标
            try:
                from maop.core.monitoring.monitoring import (
                    MAOP_DELEGATION_DURATION,
                )

                MAOP_DELEGATION_DURATION.observe(time.monotonic() - _start)
            except Exception:
                # 指标更新失败不应影响业务逻辑
                logger.debug("observe MAOP_DELEGATION_DURATION failed", exc_info=True)
            return result


    async def _dispatch_impl_inner(
        self,
        agent: str,
        task: str,
        *,
        routing_key: str = "",
        workdir: str = "",
        timeout_seconds: int | None = None,
        trace_id: str = "",
        streamer: Any | None = None,
        priority: int = 3,
        deadline_ms: int | None = None,
        sla_tier: str = "standard",
        _failover_depth: int = 0,
        dry_run: bool = False,
        _slot_reserved: bool = False,
    ) -> DispatchResult:
        """Inner dispatch implementation (Phase γ-1).

        Split out from ``_dispatch_impl`` so the outer method can wrap
        the call in a ``try/finally`` for SLA metric cleanup. SLA params
        are in scope for LoadBalancer SLA recording — see ``lb.record_start``
        below.

        ``_slot_reserved``（2026-11-09）：由 :meth:`_dispatch_impl` 传入，表示
        并发槽位已由队列排空路径代为申请。inner 本身不使用它——它只保证签名
        能接收，防止调用方多传一个关键字就 TypeError。
        """
        # Resolve lazy-subsystem helper through the dispatcher namespace so
        # that ``patch("maop.delegate.dispatcher._get_load_balancer")`` in
        # tests takes effect (call syntax unchanged from pre-split code).
        from maop.delegate.dispatcher import _get_load_balancer

        # 1. Resolve agent config
        config = self._resolve_agent(agent)

        # 1.1. Fallback: capability-based matching when agent not in config
        if config is None:
            matched = self.match_agent(task)
            if matched is not None:
                logger.info(
                    "[dispatch] Agent '%s' not in config, matched '%s' via capability scoring",
                    agent, matched.name,
                )
                config = matched
                agent = matched.name

        if config is None:
            result = new_result(
                agent=agent, task=task,
                exit_code=-2, error=f"Agent '{agent}' not found in config or registry",
                trace_id=trace_id, routing_key=routing_key,
            )
            return DispatchResult(result=result, breaker_tripped=False)

        # 1.2. Health gate — reject dispatch to unhealthy/drained agents.
        try:
            from maop.core.agent.registry.agent_catalog import AgentCatalog
            from maop.core.scheduling.failure_detector import (
                get_failure_detector,
            )
            _catalog = AgentCatalog.default()
            _desc = _catalog.get(agent)
            if _desc is not None and not _desc.healthy:
                result = new_result(
                    agent=agent, task=task,
                    exit_code=-7, error=f"Agent '{agent}' is unhealthy — dispatch rejected",
                    trace_id=trace_id, routing_key=routing_key,
                )
                return DispatchResult(result=result, breaker_tripped=False)
            _detector = get_failure_detector()
            if _detector.get_weight(agent) <= 0.0:
                result = new_result(
                    agent=agent, task=task,
                    exit_code=-7, error=f"Agent '{agent}' is drained (weight=0) — dispatch rejected",
                    trace_id=trace_id, routing_key=routing_key,
                )
                return DispatchResult(result=result, breaker_tripped=False)
        except Exception as exc:
            logger.debug("[dispatch] Health gate check unavailable (non-blocking): %s", exc)

        # 1.1. Guardrail check — reject if input violates safety rules
        # P2-fix: guardrail 参数名统一为 `guardrail`（与 guardrail.py 模块名一致），
        # 调用 gr.check() 的关键字参数 content/agent/task 与 Guardrail.check 签名完全匹配。
        try:
            from maop.core.security.guardrail import Guardrail
            gr = Guardrail()
            check = gr.check(content=task, agent=agent, task=routing_key)
            if not check.passed:
                blocked = [v.message for v in check.violations if v.action == "block"]
                result = new_result(
                    agent=agent, task=task,
                    exit_code=-4, error=f"Guardrail BLOCKED: {'; '.join(blocked)}",
                    trace_id=trace_id, routing_key=routing_key,
                )
                return DispatchResult(result=result, breaker_tripped=False)
        except Exception as exc:
            # Fail-closed: any guardrail crash (init/check) must NOT propagate;
            # return a blocked result instead of letting dispatch crash.
            logger.warning("[dispatch] Guardrail check failed (fail-closed): %s", exc)
            result = new_result(
                agent=agent, task=task,
                exit_code=-4, error=f"Guardrail check error (fail-closed): {exc}",
                trace_id=trace_id, routing_key=routing_key,
            )
            return DispatchResult(result=result, breaker_tripped=False)

        # 1.5. Resolve effective model via ModelSelector (mandatory when configured)
        model_resolved = True
        if self._model_selector is not None:
            try:
                em = self._model_selector.select_for_routing_key(
                    routing_key=routing_key or (config.capabilities[0] if config.capabilities else ""),
                    agent_model=config.model or "",
                    policy_name=routing_key or "",
                )
                self._effective_model = em
                # 只有「MAOP 自己发 API 请求」的 agent 才该被改写模型名。
                # provider 为空 = 纯外部驱动（cli / wrapper / powershell…），
                # 执行模型由 CLI 自己选，MAOP 既不下发也不知知情
                # （drivers.py 只把 cli_args 拼进 argv，config.model 从不进入
                # 命令行）。此前无条件注入，使 copilot 的 `model: gpt-5.4`
                # （不在 models.yaml）解析失败后回落到 best_model('codegen')，
                # config.model 被改写成 `agnes-2.5-pro`，成本台账据此记账——
                # 记录了一个从未执行的模型（trace 6032ef98：
                # run.cost.model=agnes-2.5-pro，实际执行模型为 Copilot 自报的
                # MAI-Code-1.1-Flash）。
                # 路由决策不会丢：selector 已把 selected_model 写入
                # `routing_decisions`（model/selector.py:_record_selector_decision）。
                if not config.provider:
                    logger.debug(
                        "[dispatch] agent=%s has no direct provider; keeping declared "
                        "model=%r, routed model=%r recorded in routing_decisions only",
                        agent, config.model, em.model_name,
                    )
                else:
                    # Inject resolved model name into config (strong contract)
                    config.model = em.model_name
            except Exception as exc:
                # ModelSelector configured but resolution failed — contract violation
                model_resolved = False
                logger.warning(
                    "ModelSelector resolution FAILED for agent=%s routing_key=%s: %s. "
                    "Falling back to agent-config model=%s.",
                    agent, routing_key, exc, config.model,
                )
                self._effective_model = None

        tenant_model = ""
        if self._effective_model is not None:
            tenant_model = str(getattr(self._effective_model, "model_name", "") or "")
        if not tenant_model:
            tenant_model = str(getattr(config, "model", "") or "")
        tenant_block = tenant_acl_block_reason(
            agent=agent, model=tenant_model, trace_id=trace_id, routing_key=routing_key,
        )
        if tenant_block is not None:
            result = new_result(
                agent=agent, task=task, exit_code=PERMISSION_DENIED_EXIT_CODE,
                error=tenant_block, trace_id=trace_id, routing_key=routing_key,
            )
            return DispatchResult(result=result, breaker_tripped=False)

        # 2. Circuit-breaker check
        if not await self._breaker.ais_available(agent):
            # P1-11 fix: failover 深度限制，防止递归栈溢出/无限循环
            _MAX_FAILOVER_DEPTH = 3
            if _failover_depth >= _MAX_FAILOVER_DEPTH:
                logger.warning(
                    "[dispatch] Failover depth %d >= max %d for '%s' — giving up",
                    _failover_depth, _MAX_FAILOVER_DEPTH, agent,
                )
                result = new_result(
                    agent=agent, task=task,
                    exit_code=-3,
                    error=f"Circuit breaker OPEN for '{agent}' and failover depth limit reached ({_failover_depth})",
                    trace_id=trace_id, routing_key=routing_key,
                )
                return DispatchResult(result=result, breaker_tripped=True)
            # Attempt failover to a fallback agent before giving up.
            try:
                failover = self._breaker.resolve_failover(agent)
            except Exception as exc:
                logger.warning("[dispatch] resolve_failover raised for '%s': %s", agent, exc)
                failover = None
            if failover is not None and failover.agent:
                logger.info(
                    "[dispatch] Circuit OPEN for '%s', failing over to '%s' (degraded=%s)",
                    agent, failover.agent, failover.degraded,
                )
                # Phase γ-1: propagate SLA context to the failover attempt so
                # its in-flight gauges + violation check are recorded too.
                return await self._dispatch_impl(
                    failover.agent, task,
                    routing_key=routing_key, workdir=workdir,
                    timeout_seconds=timeout_seconds, trace_id=trace_id,
                    streamer=streamer,
                    priority=priority, deadline_ms=deadline_ms,
                    _failover_depth=_failover_depth + 1,  # P1-11 fix: 增加深度
                    dry_run=dry_run,
                )
            result = new_result(
                agent=agent, task=task,
                exit_code=-3, error=f"Circuit breaker OPEN for '{agent}'",
                trace_id=trace_id, routing_key=routing_key,
            )
            return DispatchResult(result=result, breaker_tripped=True)

        # 2.5. Budget check - reject if daily/monthly budget already exceeded.
        # Non-blocking: any failure in BudgetGuard itself must NOT prevent
        # normal dispatch (only log a warning).
        try:
            # P0-3 止血（remediation-plan-v5.1.0）：原实现读 JSON
            # budget_ledger.json，但该账本已无写入方（maop_loop 迁移至
            # CostTracker SQLite，model/budget.py docstring 自述废弃）→ 花费恒 0
            # → 准入拦截静默失效（对外宣称的预算管控实际永远放行）。
            # 改用 CostTracker 聚合 SQLite cost_entries 当日/当月真实花费对比
            # 限额（与 maop_loop 同一 get_db_path("cost_tracker") 库）。
            # 限额仍取自 self._config.budget（BudgetConfig），与原实现同配置源。
            from maop.core.cost_tracker import CostTracker
            from maop.model.schema import BudgetConfig
            _bg_config = getattr(self._config, "budget", None) or BudgetConfig()
            # ADR-031：限额改从 settings 读（MAOP_BUDGET_DAILY_LIMIT_USD /
            # MAOP_BUDGET_MONTHLY_LIMIT_USD，或 Dashboard「成本追踪」页配置）。
            # 0/未配置 = 不限（文档语义）：两个限额都为空 ⇒ 预算门关闭
            # （hard_stop=False）；仅一个为空 ⇒ 该维度不设硬顶（inf）。
            # 此前实现把 0 回落 BudgetConfig() 硬编码 5 USD/天、100 USD/月
            # 且 hard_stop=True，与「0=不限」文档相反，默认部署实际启用硬顶。
            _daily_limit, _monthly_limit = _configured_budget_limits()
            _call_limit, _wall_limit, _unpriced_policy = _configured_usage_budget()
            _has_usage_limit = any(
                limit is not None for limit in (_daily_limit, _monthly_limit, _call_limit, _wall_limit)
            )
            if not _has_usage_limit:
                _bg_config = _bg_config.model_copy(update={"hard_stop": False})
            else:
                _bg_config = _bg_config.model_copy(update={
                    "daily_limit": _daily_limit if _daily_limit is not None else float("inf"),
                    "monthly_limit": _monthly_limit if _monthly_limit is not None else float("inf"),
                })
            if _bg_config.hard_stop:
                _tracker = CostTracker(
                    root_dir=self._root_dir,
                    daily_limit_usd=_bg_config.daily_limit,
                    monthly_limit_usd=_bg_config.monthly_limit,
                    alert_threshold=_bg_config.alert_threshold,
                )
                _budget_status = _tracker.budget_status()
                _budget_reason = ""
                if _budget_status.daily_over_budget or _budget_status.monthly_over_budget:
                    _budget_reason = "daily or monthly cost limit reached"
                elif _call_limit is not None and _budget_status.daily_calls >= _call_limit:
                    _budget_reason = (
                        f"daily call limit reached ({_budget_status.daily_calls}/{_call_limit})"
                    )
                elif _wall_limit is not None and _budget_status.daily_wall_seconds >= _wall_limit:
                    _budget_reason = (
                        f"daily wall-clock limit reached ({_budget_status.daily_wall_seconds:.1f}s/"
                        f"{_wall_limit}s)"
                    )
                if not _budget_reason and _unpriced_policy == "deny" and (
                    _daily_limit is not None or _monthly_limit is not None
                ):
                    _model_name = str(getattr(config, "model", "") or "")
                    if not _has_registered_model_price(_model_name, self._root_dir):
                        _budget_reason = (
                            f"model '{_model_name or 'unknown'}' has no registered price "
                            "(budget_unpriced_policy=deny)"
                        )
                if _budget_reason:
                    logger.warning(
                        "[dispatch] Budget EXCEEDED for agent='%s' (%s) - rejecting task (trace_id=%s)",
                        agent, _budget_reason, trace_id,
                    )
                    result = new_result(
                        agent=agent, task=task,
                        exit_code=-6, error=f"Budget EXCEEDED - {_budget_reason}",
                        trace_id=trace_id, routing_key=routing_key,
                    )
                    _record_budget_policy(trace_id, agent, "deny", f"budget: {_budget_reason}")
                    return DispatchResult(result=result, breaker_tripped=False)
                _record_budget_policy(
                    trace_id, agent, "allow",
                    f"daily={_budget_status.daily_spent_usd:.4f}/{_bg_config.daily_limit} "
                    f"monthly={_budget_status.monthly_spent_usd:.4f}/{_bg_config.monthly_limit} "
                    f"calls={_budget_status.daily_calls}/{_call_limit} "
                    f"wall={_budget_status.daily_wall_seconds:.1f}s/{_wall_limit}",
                )
        except Exception as exc:
            # Conservative: budget check failure must not block dispatch.
            logger.warning("[dispatch] BudgetGuard check unavailable (non-blocking): %s", exc)
            # ADR-031：放行不能是"看不见的放行" —— 记一条 run.policy，
            # 让"预算检查失效导致本次未受预算约束"在审计里可查。
            _record_budget_policy(trace_id, agent, "bypass_error", f"budget check failed: {exc}")
            if _budget_fail_closed():
                result = new_result(
                    agent=agent, task=task,
                    exit_code=-6, error=f"Budget check failed (fail-closed): {exc}",
                    trace_id=trace_id, routing_key=routing_key,
                )
                return DispatchResult(result=result, breaker_tripped=False)

        # 3. Determine timeout
        timeout = timeout_seconds or config.timeout_s

        # 4. Execute via driver
        if active_sealed_scope() is not None and config.driver != "cli":
            result = new_result(
                agent=agent, task=task, exit_code=-2,
                error=f"os_sandbox_unshare requires driver=cli (got {config.driver})",
                trace_id=trace_id, routing_key=routing_key,
            )
            return DispatchResult(result=result, breaker_tripped=False)
        driver_fn = _DRIVERS.get(config.driver)
        if driver_fn is None:
            result = new_result(
                agent=agent, task=task,
                exit_code=-2, error=f"Unknown driver: {config.driver}",
                trace_id=trace_id, routing_key=routing_key,
            )
            await self._breaker.arecord_failure(agent)
            self._notify_route_scorer(agent, success=False)
            return DispatchResult(result=result, breaker_tripped=False)

        # 4. Execute via driver — wrap in try/except to ensure failures are recorded
        # in circuit-breaker and route scorer cooldown (P0-3 + P1-7 fix)
        _dispatch_start = time.monotonic()
        # P2-7 fix: record task start to LoadBalancer for adaptive scoring.
        # Phase γ-1: SLA context (priority, deadline_ms) is in scope here
        # for a future LoadBalancer enhancement that weights SLA when
        # computing agent load. The current lb.record_start API does not
        # yet consume these kwargs — the parameter chain is plumbed so
        # the LB call site can use them once it accepts them.
        try:
            lb = _get_load_balancer()
            if lb:
                lb.record_start(agent, trace_id or task[:32])
        except Exception as exc:
            logger.debug("LoadBalancer record failed: %s", exc)
        # T2.1: dry-run wiring — per-task, no process-global state.
        #   (a) env channel: MAOP_DRY_RUN=1 rides the driver subprocess
        #       env (merged by drivers._agent_env). The in-repo
        #       doc-pipeline adapter auto-detects it and performs a real
        #       rehearsal instead of executing.
        #   (b) task channel: agents declaring dry_run_supported get
        #       the dry-run preamble prepended — agentic CLIs comply by
        #       printing the MAOP_DRY_RUN_MARKER line. The verify gate
        #       (maop_verify._gate_dry_run) arbitrates whether the run
        #       really rehearsed; a non-compliant agent fails closed.
        if dry_run:
            config = config.model_copy(
                update={"env": {**config.env, "MAOP_DRY_RUN": "1"}},
            )
            if config.dry_run_supported:
                task = DRY_RUN_PREAMBLE + "\n\n" + task
                logger.info(
                    "[dispatch] dry-run preamble injected for agent=%s "
                    "(routing_key=%s)", agent, routing_key,
                )
        try:
            # P2 fix: acquire semaphore to limit concurrent dispatches
            async with self._semaphore:
                result = await driver_fn(config, task, timeout, workdir, trace_id, streamer=streamer)
            result.routing_key = routing_key
        except Exception as exc:
            result = new_result(
                agent=agent, task=task,
                exit_code=-5, error=f"Driver exception: {exc}",
                trace_id=trace_id, routing_key=routing_key,
            )
            logger.error("[dispatch] Driver '%s' raised: %s", config.driver, exc)

        # P2-7 fix: record task finish to LoadBalancer
        try:
            lb = _get_load_balancer()
            if lb:
                lb.record_finish(
                    agent, trace_id or task[:32],
                    duration_ms=(time.monotonic() - _dispatch_start) * 1000,
                    success=result.is_success(),
                )
        except Exception as exc:
            logger.debug("LoadBalancer record failed: %s", exc)

        # 5. Record in circuit-breaker and route scorer cooldown
        if result.is_success():
            # P1-16 fix: use async breaker methods to avoid blocking event loop
            await self._breaker.arecord_success(agent)
            self._notify_route_scorer(agent, success=True)
            # H8 修复：记录委派成功指标
            try:
                from maop.core.monitoring.monitoring import MAOP_DELEGATIONS_SUCCESS

                MAOP_DELEGATIONS_SUCCESS.inc()
            except Exception:
                # 指标更新失败不应影响业务逻辑
                logger.debug("inc MAOP_DELEGATIONS_SUCCESS failed", exc_info=True)
        else:
            await self._breaker.arecord_failure(agent)
            self._notify_route_scorer(agent, success=False)
            # H8 修复：记录委派失败指标
            try:
                from maop.core.monitoring.monitoring import MAOP_DELEGATIONS_FAILED

                MAOP_DELEGATIONS_FAILED.inc()
            except Exception:
                # 指标更新失败不应影响业务逻辑
                logger.debug("inc MAOP_DELEGATIONS_FAILED failed", exc_info=True)


        return DispatchResult(
            result=result,
            driver_used=config.driver,
            breaker_tripped=False,
            model_resolved=model_resolved,
        )
