"""MAOP Dashboard — Agent Bridge API endpoints.

业务逻辑已提取至 ``maop.dashboard.services.agent_service``（§3）。
本 router 仅保留：路由定义 / 请求参数解析 / 权限检查 /
service 调用 / 响应格式化 / 错误处理。
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from maop.core.security.middleware import require_admin
from maop.dashboard.error_handler import handle_api_errors
from maop.dashboard.services import agent_service

from .state import MAOP_ROOT

logger = logging.getLogger(__name__)

router = APIRouter()


# ── Pydantic 请求模型 (H-3 fix: 输入校验) ──────────────────────────
class BridgeCallRequest(BaseModel):
    """POST /api/bridge/call 请求体。"""
    adapter: str = Field(default="", max_length=256)
    task: str = Field(default="", max_length=10000)
    kwargs: dict[str, Any] = Field(default_factory=dict)
    scopes: list[str] | None = Field(
        default=None,
        description="可选请求权限声明；提供时做 AgentCard 子集校验并按 read-only 规则执行",
    )


class BridgeSyncConfigRequest(BaseModel):
    """POST /api/bridge/sync-config 请求体。"""
    adapter: str = Field(default="", max_length=256)
    config: dict[str, Any] = Field(default_factory=dict)


# ── 单例转发（供测试注入，转发到 service 层）──────────────────────
def _get_bridge() -> Any:
    return agent_service._get_bridge(MAOP_ROOT)


def _set_bridge(bridge: Any) -> None:
    agent_service._set_bridge(bridge)


@router.get("/api/bridge/adapters")
@handle_api_errors("Bridge adapters", error_value={"adapters": [], "count": 0, "error": "List failed"})
async def api_bridge_adapters(request: Request) -> dict[str, Any]:
    """List available bridge adapters."""
    require_admin(request)
    # 确保 bridge 单例用 MAOP_ROOT 初始化
    agent_service._get_bridge(MAOP_ROOT)
    result = agent_service.bridge_adapters()
    return {"status": "ok", **result}


@router.post("/api/bridge/call")
@handle_api_errors("Bridge call", error_value={"status": "error", "error": "Call failed"})
async def api_bridge_call(body: BridgeCallRequest, request: Request) -> dict[str, Any]:
    """Proxy a call through the governed dispatcher.

    This used to call ``CLIAdapter.execute()`` directly, bypassing the permission
    gate, budget checks and run.policy audit.  Keep the legacy URL for callers,
    but route every invocation through ``Dispatcher.dispatch()``.
    """
    require_admin(request)
    adapter_name = body.adapter
    task = body.task
    if not adapter_name or not task:
        raise HTTPException(400, "missing adapter or task")
    # The old bridge accepted arbitrary adapter kwargs.  Dispatcher has
    # explicit governed inputs; reject unknown kwargs instead of silently
    # dropping them or recreating an ungoverned adapter path.
    unknown = sorted(set(body.kwargs) - {"workdir"})
    if unknown:
        raise HTTPException(400, f"unsupported bridge kwargs: {', '.join(unknown)}")

    from maop.core.tenant.context import tenant_context, tenant_id_from_request
    from maop.dashboard.services import tenant_service
    from maop.dashboard.services.delegation_governance import (
        legacy_scope_required_reason,
        validate_agent_scopes,
    )

    tenant_id = tenant_id_from_request(request)
    block_reason = tenant_service.execution_block_reason(tenant_id)
    if block_reason:
        raise HTTPException(403, block_reason)
    if body.scopes is None:
        scope_reason = legacy_scope_required_reason()
        if scope_reason:
            raise HTTPException(400, scope_reason)
    else:
        if not body.scopes:
            raise HTTPException(400, "scopes must be non-empty when provided")
        validate_agent_scopes(adapter_name, list(body.scopes))

    from maop.config.loader import ConfigLoader
    from maop.delegate.dispatch_core import Dispatcher

    trace_id = uuid.uuid4().hex
    workdir = str(body.kwargs.get("workdir") or "")
    dispatcher = Dispatcher(ConfigLoader().load())
    with tenant_context(tenant_id):
        if body.scopes is None:
            from maop.core.run_events import record_run_event

            logger.warning(
                "[governance.scope] legacy_unscoped: route=%s adapter=%s tenant=%r — "
                "scopes 省略，旧入口按兼容路径不受限执行"
                "（设 MAOP_LEGACY_SCOPES_REQUIRED=1 可拒绝）",
                "/api/bridge/call", adapter_name, tenant_id,
            )
            record_run_event(
                trace_id, "run.policy", status="legacy_unscoped",
                payload={"gate": "scope", "decision": "legacy_unscoped",
                         "route": "/api/bridge/call"},
            )
            dr = await dispatcher.dispatch(
                agent=adapter_name, task=task, workdir=workdir, trace_id=trace_id,
            )
        else:
            from maop.dashboard.services.scope_enforcement import (
                ScopeEnforcementError,
                scoped_execution,
            )

            try:
                with scoped_execution(
                    workdir, [list(body.scopes)], trace_id, tenant_id, [adapter_name],
                ) as effective:
                    dr = await dispatcher.dispatch(
                        agent=adapter_name, task=task,
                        workdir=effective, trace_id=trace_id,
                    )
            except ScopeEnforcementError as exc:
                raise HTTPException(409, detail=str(exc)) from exc
    if not dr.result.ok:
        logger.warning(
            "[bridge] governed dispatch failed code=%s error=%s",
            dr.result.exit_code, dr.result.error,
        )
        raise HTTPException(502, "Bridge call failed")
    return {"status": "ok", "result": dr.result.stdout, "trace_id": trace_id}


@router.get("/api/bridge/health")
@handle_api_errors("Bridge health", error_value={"health": {}, "error": "Health check failed"})
async def api_bridge_health(request: Request) -> dict[str, Any]:
    """Check bridge adapter health status."""
    require_admin(request)
    agent_service._get_bridge(MAOP_ROOT)
    health = agent_service.bridge_health()
    return {"status": "ok", "health": health}


@router.post("/api/bridge/sync-config")
@handle_api_errors("Bridge sync-config", error_value={"status": "error", "error": "Sync failed"})
async def api_bridge_sync_config(body: BridgeSyncConfigRequest, request: Request) -> dict[str, Any]:
    """Sync bridge adapter configuration."""
    require_admin(request)
    # H-3 fix: 用 Pydantic BridgeSyncConfigRequest 替代 await request.json()，
    # 由 FastAPI 自动校验请求体（adapter/config 字段类型）。
    adapter_name = body.adapter
    config = body.config
    if not adapter_name:
        raise HTTPException(400, "missing adapter")
    agent_service._get_bridge(MAOP_ROOT)
    try:
        agent_service.bridge_sync_config(adapter_name, config)
        return {"status": "ok"}
    except KeyError as exc:
        # 批次3A: 脱敏——KeyError 细节不暴露给客户端，仅日志记录。
        logger.warning("[bridge] sync-config adapter not found: %s", exc)
        raise HTTPException(404, "Bridge adapter not found")
