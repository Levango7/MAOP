"""委托账本统计（治理记分牌，2026-12-16 从 engine_router 拆出）。

只导出 schema + handler + ``register()``；注册由 engine_router 在**顶部**
调用 ``register(router)`` 完成（必须早于 ``/delegations/{delegation_id}``——
否则 "stats" 会被路径参数捕获成 id）。

注：不用 ``include_router``——FastAPI 0.141 起它会生成 ``_IncludedRouter``
包装对象，与路径参数路由的匹配顺序在该版本下实测失效（stats 被 {id} 捕获）。
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from pydantic import BaseModel, Field

from maop.core.security.governance_rbac import GovernanceAction, require_governance_action
from maop.dashboard.error_handler import handle_api_errors
from maop.dashboard.services import governance_ownership as _own
from maop.dashboard.services.delegation_store import (
    get_delegation_ledger,
    request_tenant_id,
)

#: 路由前缀（声明用：本模块的路径是相对路径，实际挂在 engine_router 的
#: ``APIRouter(prefix="/api/engine")`` 下；契约扫描脚本读这个常量）。
ROUTER_PREFIX = "/api/engine"


class DelegationStatsResponse(BaseModel):
    """治理记分牌：委托账本的聚合视图。"""

    total: int = 0
    completed: int = 0
    failed: int = 0
    dispatched: int = 0
    pending_approval: int = 0
    by_status: dict[str, int] = Field(default_factory=dict)


@handle_api_errors("Delegation stats")
async def api_delegation_stats(request: Request) -> dict[str, Any]:
    """治理记分牌：委托总数 / 按状态 / 待审批（租户 / owner-only 与列表同口径）。"""
    require_governance_action(request, GovernanceAction.DELEGATION_STATS_READ)
    ledger = get_delegation_ledger()
    return _own.visible_stats(request, ledger, request_tenant_id(request))


def register(router: Any) -> None:
    """把 stats 路由挂到给定 router（调用方保证注册顺序在 {id} 之前）。"""
    router.add_api_route(
        "/delegations/stats",
        api_delegation_stats,
        methods=["GET"],
        response_model=DelegationStatsResponse,
    )
