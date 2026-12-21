"""执行后的成本对账 —— 从 ``maop_loop_phases`` 拆出的独立模块。

2026-11-08 拆出：``maop_loop_phases.py`` 已卡在 800 行规模门禁线上
（``py/scripts/check_file_size.py``；``ALLOWED_OVERSIZE`` 已归零，既定方向是
不加白名单），任何新增都会判红。成本对账与 phase 编排无耦合，只依赖项目根目录，
因此独立成模块。

职责：把一次执行的 token 用量写成 ``cost_entries`` 行 + ``run.cost`` 事件，
并标注来源（measured / estimated / mixed）与缓存明细（cache_read / cache_write）。

ADR-031（2026-12-01）两处变化：
  1. 成本对账从"只挂在 MaopLoop 的 execute phase"扩展为**派发层也调用**
     （``reconcile_cost``）—— 此前 dashboard DAG / chat 回退 / A2A / 调度器
     这些直派路径**根本不记账**，预算门看着在跑、账面上却是空的。
  2. 未计价模型（不在 ``config/models.yaml`` 计价表内）不再无声记 $0：
     模型名兜底 ``unknown``，``run.cost`` 带 ``cost_source=unpriced``，
     并可按 ``settings.unpriced_call_cost_usd`` 记兜底单价（默认 0 = 保持既有记账）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from maop.core.run_events import record_run_event

logger = logging.getLogger(__name__)


def _unpriced_call_cost_usd() -> float:
    """未计价适配器的兜底单价（USD/次）。

    ADR-031：默认 0（保持既有记账行为 —— 未计价调用仍记 $0，但 ``cost_source``
    标成 ``unpriced``，可被统计）；显式设置 ``MAOP_UNPRICED_CALL_COST_USD`` 后，
    未计价调用按每次固定金额计入预算，预算门才对其生效。
    """
    try:
        from maop.config.settings import get_settings

        return float(get_settings().unpriced_call_cost_usd)
    except (OSError, ValueError) as exc:  # pydantic ValidationError 继承 ValueError
        logger.warning("[cost] 读取 settings.unpriced_call_cost_usd 失败，按 0 处理: %s", exc)
        return 0.0


def _record_reconcile_error(trace_id: str, agent: str, reason: str) -> None:
    """把成本对账失败写进 ``run.policy``（ADR-031：与预算门 bypass_error 对称）。

    对账是 best-effort 记账，失败不阻断派发；但"看不见的失败"会让成本
    数据静默漂移。记一条 ``run.policy``（``gate="cost"``）让运维在审计链
    里能查到"本次花费因对账故障未入账"。``record_run_event`` 内部对存储
    失败只记日志不抛异常。
    """
    if not trace_id:
        return
    try:
        record_run_event(
            trace_id, "run.policy", agent=agent,
            payload={"gate": "cost", "decision": "reconcile_error",
                     "reason": reason[:2000]},
        )
    except (OSError, ValueError, ImportError) as exc:
        logger.warning("[cost] run.policy(cost) 审计写入失败: %s", exc)


def reconcile_cost(root: str | Path, exec_result: Any, trace_id: str) -> None:
    """把一次执行的 token 用量写成 ``cost_entries`` 行 + ``run.cost`` 事件。

    ``root`` 为项目根目录（``str`` 或 ``Path``）。best-effort：记账失败只记日志。
    """
    if not exec_result:
        return
    # GAP-5 硬化（2026-11-05，M-SIM M1 Temporal 腿）：此前 model 为空即
    # 整条放弃——即便实测 usage 在手也静默缺行（run_events 无 run.cost、
    # 成本表缺行且无任何线索）。改为：有实测 usage 就记账（model 留空时
    # 与启发式路径的 ``model_name or ""`` 同形归档）；两者皆缺才返回。
    _usage = getattr(exec_result, "usage", None)
    _has_usage = isinstance(_usage, dict) and bool(_usage)
    if not exec_result.model and not _has_usage:
        return
    try:
        from maop.core.cost_tracker import CostTracker
        from maop.model.registry import ModelRegistry

        # ADR-031：模型名为空时兜底为 "unknown"，避免账面上留下"无名调用"
        # （空模型名既查不到单价，也无法在成本页归因）。
        model_name = exec_result.model or "unknown"
        usage = getattr(exec_result, "usage", None) or {}
        if isinstance(usage, dict):
            est_tokens_in = usage.get("prompt_tokens", 0)
            est_tokens_out = usage.get("completion_tokens", 0)
            # 缓存明细只在 CLI 原生 usage 出口提供（见 usage_protocol.
            # parse_usage_file）；协议行与启发式路径没有该键，取 0 即可。
            cache_read = int(usage.get("cache_read_tokens", 0) or 0)
            cache_write = int(usage.get("cache_write_tokens", 0) or 0)
        else:
            est_tokens_in = 0
            est_tokens_out = 0
            cache_read = 0
            cache_write = 0
        # 来源标记（2026-11-08）：实测与启发式估算必须可区分。此前两种
        # 数值都写进 cost_entries 的 prompt_tokens/completion_tokens，
        # 台账上无法判断真伪；同一次运行控制台打
        # `[USAGE] tokens=0 source=estimated`、台账却写 5/31，看上去是
        # 自相矛盾（其实前者是「实测口径为 0」，后者是「估算值」）。
        measured_in = bool(est_tokens_in)
        measured_out = bool(est_tokens_out)
        if not est_tokens_in:
            logger.warning("[maop_loop] No prompt_tokens reported by provider — using heuristic estimate, cost accuracy is UNKNOWN")
            cjk = sum(1 for ch in exec_result.task if '一' <= ch <= '鿿')
            est_tokens_in = cjk * 2 + (len(exec_result.task) - cjk) // 4
        if not est_tokens_out:
            logger.warning("[maop_loop] No completion_tokens reported by provider — using heuristic estimate, cost accuracy is UNKNOWN")
            cjk = sum(1 for ch in exec_result.stdout if '一' <= ch <= '鿿')
            est_tokens_out = cjk * 2 + (len(exec_result.stdout) - cjk) // 4
        if measured_in and measured_out:
            tokens_source = "measured"
        elif measured_in or measured_out:
            tokens_source = "mixed"
        else:
            tokens_source = "estimated"

        registry = ModelRegistry(project_root=root)
        model_def = registry.get_model(model_name)
        provider = model_def.provider if model_def else ""
        estimated_cost = 0.0
        if model_def:
            estimated_cost = (
                model_def.cost_per_1k_input * est_tokens_in / 1000
                + model_def.cost_per_1k_output * est_tokens_out / 1000
            )
        else:
            # ADR-031：模型没有登记单价（models.yaml 只收录 6 个模型；多数
            # 外部 CLI 适配器用 auto/native/built-in/n/a 或未登记模型）时，
            # 成本原本恒为 $0 —— 预算门因此几乎永不触发，且账面上看不出
            # "这次调用根本没计价"。现在：模型名兜底为 unknown（不再留空），
            # 并按 settings.unpriced_call_cost_usd 记兜底单价（默认 0 = 保持
            # 既有记账行为，显式设置后才计入预算）。
            estimated_cost = _unpriced_call_cost_usd()

        tracker = CostTracker(root_dir=root)
        tracker.record_actual_cost(
            trace_id=trace_id, model=model_name, provider=provider,
            actual_tokens_in=est_tokens_in, actual_tokens_out=est_tokens_out,
            estimated_cost=estimated_cost,
            # M-X3 归属：成本条目带上 agent 与执行阶段，供三维成本归因聚合；
            # 此前这两维在账面上是空的（聚合侧只能记 unattributed）。
            agent=exec_result.agent or "", phase="execute",
            tokens_source=tokens_source,
            # priced 判据见下方 run.cost 事件（models.yaml 未收录 ⇒ False）。
            priced=bool(model_def),
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            latency_ms=int(getattr(exec_result, "duration_ms", 0) or 0),
        )
        record_run_event(
            trace_id, "run.cost", agent=exec_result.agent or "",
            payload={
                "model": model_name,
                "provider": provider,
                "tokens_in": est_tokens_in,
                "tokens_out": est_tokens_out,
                # 金额是否可信：models.yaml 未收录该模型时 priced=False，
                # cost_usd 只能是 0.0，不能当成"这次真的免费"。
                "priced": bool(model_def),
                # ADR-031：新增成本来源档位。priced=已登记单价；
                # unpriced=没有登记单价（金额可能是 0，也可能来自兜底单价）。
                "cost_source": "priced" if model_def else "unpriced",
                "unpriced_fallback_usd": round(estimated_cost, 6) if not model_def else 0.0,
                "tokens_source": tokens_source,
                "cache_read_tokens": cache_read,
                "cache_write_tokens": cache_write,
                "estimated_cost": round(estimated_cost, 6),
            },
        )
    except Exception as exc:
        logger.warning("[MAOP-loop] Budget reconciliation failed: %s", exc)
        # ADR-031：对账失败不能是"看不见的失败" —— 记一条
        # run.policy（gate=cost），与预算门 bypass_error 对称，
        # 让"本次花费因对账故障未入账"在审计里可查。
        _record_reconcile_error(
            trace_id,
            getattr(exec_result, "agent", "") or "",
            f"cost reconciliation failed: {exc}",
        )


class CostReconciliationMixin:
    """成本对账 mixin —— 宿主必须提供 ``self._root``（项目根目录）。

    保留 mixin 形态是为了兼容既有调用方（``maop_loop_phases`` 的 execute phase），
    实际逻辑在模块级 :func:`reconcile_cost`。
    """

    _root: str

    def _budget_reconciliation(self, exec_result: Any, trace_id: str) -> None:
        """Record actual cost after execution (best-effort).

        P2-1 成本双写统一: writes to ``CostTracker`` (SQLite ``maop.db``)
        directly instead of the legacy JSON ``budget_ledger.json`` via
        ``model.budget.BudgetGuard``, eliminating the dual-write split.
        """
        reconcile_cost(self._root, exec_result, trace_id)
