"""委托账本访问的共享入口（2026-12-15 从 engine_router 抽出的职责）。

路由端点（批准/拒绝/取消/DAG）与 server 生命周期（启动对账 / stale 清扫）
必须用**同一构造口径**访问账本——此前两边各写一份
``DelegationLedger(get_db_path(...))``，拆分后单点维护。

``request_tenant_id`` 是委托链写/读/审批的统一过滤依据：统一走
``maop.core.tenant.context.tenant_id_from_request``——路由层不得直读
``request.state``（分层门禁 test_tenant_context 守）；空串 = 个人版单租户
回退，跨租户的 id 在账本层视为不存在（404）。
"""

from __future__ import annotations

from typing import Any


def get_delegation_ledger() -> Any:
    """构造委托账本实例（默认库路径 ``delegation_ledger``）。"""
    from maop.core.agent.delegation.ledger import DelegationLedger
    from maop.core.backends.db_utils import get_db_path
    from maop.dashboard.services.delegation_governance import emit_automatic_transition

    return DelegationLedger(
        get_db_path("delegation_ledger"),
        auto_transition_sink=emit_automatic_transition,
    )


def request_tenant_id(request: Any) -> str:
    """当前请求的租户 id（委托链统一过滤依据）。"""
    from maop.core.tenant.context import tenant_id_from_request

    return tenant_id_from_request(request)


def node_with_cost(row: dict[str, Any]) -> dict[str, Any]:
    """DAG 节点行补充 ``usage`` 与现算 ``cost_usd``（null=未计价，与 $0 区分）。"""
    import json

    from maop.core.agent.delegation.pricing import usage_cost_usd

    usage: dict[str, Any] = {}
    raw = row.get("usage_json") or ""
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = {}
        if isinstance(parsed, dict):
            usage = parsed
    node = dict(row)
    node["usage"] = usage
    node["cost_usd"] = usage_cost_usd(usage) if usage else None
    return node


__all__ = ["get_delegation_ledger", "node_with_cost", "request_tenant_id"]
