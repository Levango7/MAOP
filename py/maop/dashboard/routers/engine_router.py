"""MAOP Dashboard — Engine execution endpoints (M0 L0.1).

Provides REST endpoints for the workflow engine, including distributed
execution via the Redis Streams backend (requires Redis / Enterprise).

Endpoints
---------
- ``POST /api/engine/run``     — submit a single task for local execution
  (multi-loop via WorkerPool, backward-compatible).
- ``POST /api/engine/run-distributed`` — submit a DAG of steps for
  distributed execution via Redis Streams. Falls back to local backend
  when Redis is unavailable.

Authentication: run endpoints require admin; delegation endpoints require a
governance action (see ``maop.core.security.governance_rbac``).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from maop.core.security.governance_rbac import GovernanceAction, require_governance_action
from maop.core.security.middleware import require_admin
from maop.dashboard.error_handler import handle_api_errors
from maop.dashboard.services import governance_ownership as _own
from maop.dashboard.services.delegation_governance import (
    emit_delegation_event as _emit,
)
from maop.dashboard.services.delegation_governance import (
    request_actor,
    spec_from_row,
)
from maop.dashboard.services.delegation_governance import (
    validate_delegatee as _validate_delegatee,
)
from maop.dashboard.services.delegation_runtime import active_delegation, request_cancel

# 账本构造与租户解析抽到 services（2026-12-15）：路由与 server 生命周期（启动对账 / stale 清扫）共用同一构造口径。alias 保持既有调用点不变。
from maop.dashboard.services.delegation_store import (
    get_delegation_ledger as _get_ledger,
)
from maop.dashboard.services.delegation_store import node_with_cost
from maop.dashboard.services.delegation_store import (
    request_tenant_id as _tenant,
)
from maop.dashboard.services.scope_enforcement import run_with_scope_enforcement
from maop.dashboard.services.tenant_service import execution_block_reason as _tenant_block_reason

# ``StepType`` 成员名；请求里出现未知值时回退到 AGENT（与两个端点一致）。
_STEP_TYPES = ("plan", "agent", "dag", "verify", "condition", "terminal")
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/engine", tags=["engine"])

# 治理记分牌（2026-12-16）：须在任何 /delegations/{id} 之前注册，否则 "stats" 会被路径参数捕获；handler/schema/register 在 delegation_stats.py（800 行门拆分）。
from maop.dashboard.routers import delegation_stats as _delegation_stats

_delegation_stats.register(router)


# ── Request models ────────────────────────────────────────────


class EngineStepRequest(BaseModel):
    """A single workflow step for the engine."""

    id: str = Field(..., max_length=200)
    type: str = Field(default="agent")
    agent: str = Field(default="", max_length=200)
    task: str = Field(default="")
    depends_on: list[str] = Field(default_factory=list)
    retry: int = Field(default=0, ge=0)
    timeout: int = Field(default=120, ge=1)
    on_failure: str = Field(default="", max_length=50)


class EngineRunRequest(BaseModel):
    """POST /api/engine/run-distributed request body."""

    steps: list[EngineStepRequest] = Field(..., min_length=1)
    context: dict[str, Any] = Field(default_factory=dict)
    workdir: str = Field(default="", max_length=500)
    trace_id: str = Field(default="")


# ── Singleton (for dependency injection in tests) ──────────────

_engine_instance: Any = None


def _get_engine(
    redis_client: Any = None,
    step_executor: Any = None,
) -> Any:
    """Return the process-wide Engine instance (singleton).

    When ``redis_client`` is not provided but Redis is explicitly
    configured (``MAOP_REDIS_URL`` / settings ``redis_url``), a Redis
    client is created automatically so the engine can use the
    distributed TaskBackend.
    """
    global _engine_instance
    if _engine_instance is None:
        from maop.engine import Engine

        if redis_client is None:
            redis_client = _create_redis_client_from_env()
        _engine_instance = Engine(
            redis_client=redis_client,
            step_executor=step_executor,
        )
    return _engine_instance


def _create_redis_client_from_env() -> Any:
    """Create a Redis client from the settings module (single source).

    Reads ``MAOPSettings.redis_url`` (env ``MAOP_REDIS_URL``). A client is
    only built when the operator **explicitly** configured ``redis_url``
    (``model_fields_set``); the built-in default
    (``redis://localhost:6379/0``) is treated as "not configured" so
    Personal-edition deployments without Redis keep the clean local
    fallback instead of wiring a backend that cannot connect.

    Returns ``None`` when Redis is not configured or explicitly blanked
    (set ``MAOP_REDIS_URL=`` as the escape hatch).
    """
    from maop.config.settings import get_settings

    settings = get_settings()
    if "redis_url" not in settings.model_fields_set:
        return None
    url = (settings.redis_url or "").strip()
    if not url:
        return None
    try:
        import redis

        return redis.from_url(url, decode_responses=False)
    except Exception as exc:
        logger.warning("[engine_router] redis client init failed: %s", exc)
        return None


def set_engine_for_tests(engine: Any) -> None:
    """Inject a mock Engine for unit tests."""
    global _engine_instance
    _engine_instance = engine


# ── Endpoints ──────────────────────────────────────────────────


@router.post("/run")
@handle_api_errors("Engine run (local)")
async def api_engine_run(
    body: EngineStepRequest,
    request: Request,
) -> dict[str, Any]:
    """Submit a single task for local multi-loop execution.

    Wraps the step in a single-node DAG and executes it locally.
    """
    require_admin(request)
    from maop.dashboard.services.execution_service import _default_step_executor
    engine = _get_engine(step_executor=_default_step_executor)

    # 单节点 DAG 里任何依赖都不可能满足：宁可拒绝，也不要静默丢掉后跑出一个
    # "看起来执行了但其实没等依赖"的结果。
    if body.depends_on:
        raise HTTPException(
            status_code=400,
            detail="depends_on is not supported on the single-step endpoint; use run-distributed instead",
        )

    from maop.engine_types import StepType, WorkflowStep
    step = WorkflowStep(
        id=body.id or f"step-{uuid.uuid4().hex[:8]}",
        type=StepType(body.type) if body.type in _STEP_TYPES else StepType.AGENT,
        agent=body.agent,
        task=body.task,
        retry=body.retry,
        timeout=body.timeout,
        on_failure=body.on_failure,
    )
    result = await engine.run(
        steps=[step],
        context={},
        workdir="",
    )
    return {
        "status": "ok" if result.success else "error",
        "trace_id": result.trace_id,
        "result": result.model_dump(),
    }


@router.post("/run-distributed")
@handle_api_errors("Engine run (distributed)")
async def api_engine_run_distributed(
    body: EngineRunRequest,
    request: Request,
) -> dict[str, Any]:
    """Submit a DAG of steps for distributed execution via Redis Streams.

    Steps are dispatched to the Redis Streams task queue
    (``maop:sched:tasks``) and executed by one or more workers in the
    ``maop_workers`` consumer group.

    The endpoint accepts an optional ``trace_id``; when omitted a UUID is
    generated. The returned ``trace_id`` can be used to query execution
    status (see ``GET /api/scheduling/results/{trace_id}`` — M1).

    **Fallback**: if no Redis client is configured (Personal edition),
    the endpoint falls back to local execution and logs a warning.
    """
    require_admin(request)
    from maop.dashboard.services.execution_service import _default_step_executor
    engine = _get_engine(step_executor=_default_step_executor)

    from maop.engine_types import StepType, WorkflowStep
    steps = []
    for s in body.steps:
        steps.append(WorkflowStep(
            id=s.id,
            type=StepType(s.type) if s.type in _STEP_TYPES else StepType.AGENT,
            agent=s.agent,
            task=s.task,
            depends_on=list(s.depends_on),
            retry=s.retry,
            timeout=s.timeout,
            on_failure=s.on_failure,
        ))

    result = await engine.run(
        steps=steps,
        context=dict(body.context),
        workdir=body.workdir,
        trace_id=body.trace_id or uuid.uuid4().hex,
        distributed=True,
    )
    return {
        "status": "ok" if result.success else "error",
        "trace_id": result.trace_id,
        "result": result.model_dump(),
    }


# ── Delegation（治理控制平面：规格编译/审批前置/委托链追溯）─────────────


class DelegateRequest(BaseModel):
    """POST /api/engine/delegate 的委托规格输入。"""

    delegator: str = Field(default="external", max_length=100)
    delegatee_app: str = Field(..., max_length=100)
    delegatee_subagent: str = Field(default="", max_length=100)
    task: str = Field(default="")
    scopes: list[str] = Field(default_factory=list, description="requested scopes; admission check; read-only requests use a disposable read-only shadow workdir")
    approval_required: bool = False
    timeout: int = Field(default=300, ge=1)
    depends_on: list[str] = Field(default_factory=list)
    parent_delegation_id: str = Field(default="", max_length=64)
    workdir: str = Field(default="", max_length=500)
    trace_id: str = Field(default="", max_length=64)
    idempotency_key: str = Field(default="", max_length=200)


class DelegationRow(BaseModel):
    """delegation_ledger 行（只读追溯视图）。extra=allow 容忍动态列。"""

    model_config = {"extra": "allow"}

    delegation_id: str = ""
    parent_delegation_id: str | None = None
    delegator: str = ""
    delegatee_app: str = ""
    delegatee_subagent: str | None = None
    task: str = ""
    scopes: str | None = None      # ledger 存 JSON string
    approval_state: str = ""
    status: str = ""
    artifact_id: str | None = None
    artifact_owner: str | None = None
    trace_id: str | None = None
    timeout: int | None = None
    depends_on: str | None = None  # JSON string
    workdir: str | None = None
    dag_id: str | None = None       # 非空 = 属于某个多步委托 DAG
    node_id: str | None = None      # DAG 内节点名
    created: str | None = None
    updated: str | None = None


class DelegationListResponse(BaseModel):
    """GET /api/engine/delegations 响应。"""

    model_config = {"extra": "allow"}

    status: str = "ok"
    delegations: list[DelegationRow] = Field(default_factory=list)
    count: int = 0


class DelegationDetailResponse(BaseModel):
    """GET /api/engine/delegations/{id} 响应：单条 + parent 授权链 + 成本现算。"""

    model_config = {"extra": "allow"}

    delegation: DelegationRow = Field(default_factory=DelegationRow)
    chain: list[DelegationRow] = Field(default_factory=list)
    # C 成本归属：按 models.yaml 现算；None = 未计价（不是 $0）。
    cost_usd: float | None = None


class DelegationActionResponse(BaseModel):
    """approve/reject 响应（extra=allow 容忍 result 等附加字段）。"""

    model_config = {"extra": "allow"}

    status: str = ""
    delegation_id: str = ""


class DelegationDAGNode(BaseModel):
    """委托 DAG 内的一个节点（一步委托）。"""

    node_id: str = Field(..., min_length=1, max_length=100)
    delegatee_app: str = Field(..., max_length=100)
    delegatee_subagent: str = Field(default="", max_length=100)
    task: str = ""
    scopes: list[str] = Field(default_factory=list, description="requested scopes; admission check; read-only requests use a disposable read-only shadow workdir")
    depends_on: list[str] = Field(default_factory=list)
    timeout: int = Field(default=300, ge=1)


class DelegationDAGRequest(BaseModel):
    """POST /api/engine/delegate-dag 请求：一个多步委托 DAG。"""

    delegator: str = Field(default="external", max_length=100)
    nodes: list[DelegationDAGNode] = Field(..., min_length=1, max_length=50)
    workdir: str = Field(default="", max_length=500)
    trace_id: str = Field(default="", max_length=64)
    # DAG 级幂等键（与单笔对称）：同租户同键的重复提交返回已有 dag_id。
    idempotency_key: str = Field(default="", max_length=200)


class DelegationDAGResponse(BaseModel):
    """委托 DAG 提交/审批/查询响应。"""

    model_config = {"extra": "allow"}

    status: str = ""
    dag_id: str = ""
    node_ids: list[str] = Field(default_factory=list)
    nodes: list[DelegationRow] = Field(default_factory=list)

async def _execute_spec(spec: Any, ledger: Any, tenant_id: str = "") -> dict[str, Any]:
    """把批准的委托规格交给目标应用运行时执行，并登记委托链与产物归属。"""
    from maop.dashboard.services.execution_service import _default_step_executor
    from maop.engine_types import StepType, WorkflowStep

    engine = _get_engine(step_executor=_default_step_executor)
    step = WorkflowStep(
        id=spec.delegation_id,
        type=StepType.AGENT,
        agent=spec.delegatee_app,
        task=spec.task,
        timeout=spec.timeout,
        depends_on=list(spec.depends_on),
    )
    async with active_delegation(spec.delegation_id, ledger):
        ledger.mark_status(spec.delegation_id, "dispatched")
        _emit(spec, "dispatched", {"tenant_id": tenant_id})
        result = await run_with_scope_enforcement(
            engine, [step], spec.workdir, [spec.scopes],
            spec.trace_id or spec.delegation_id, tenant_id)
        step_result = result.steps[0]
        output = step_result.output or step_result.error or ""
        # usage 快照带 model（成本换算按模型定价）；为空时保持空，不落只有 model 的空快照。
        usage_payload: dict[str, Any] = dict(getattr(result, "usage", None) or {})
        if usage_payload and getattr(result, "model", None):
            usage_payload["model"] = result.model
        ledger.mark_status(
            spec.delegation_id,
            "completed" if result.success else "failed",
            artifact_output=output,
            artifact_owner=spec.delegatee_app,
            usage=usage_payload or None,
        )
        _emit(spec, "artifact_recorded", {"tenant_id": tenant_id})
        return {
            "status": "ok" if result.success else "error",
            "delegation_id": spec.delegation_id,
            "result": result.model_dump(),
        }


@router.post("/delegate")
@handle_api_errors("Delegate (control plane)")
async def api_delegate(body: DelegateRequest, request: Request) -> dict[str, Any]:
    """编译委托规格：权限/审批前置，批准后交给目标应用运行时执行。

    请求 scopes 为空表示「未声明请求权限范围」——跨应用委托默认需审批
    （pending_approval，不执行）；审批通过走 /delegate/{id}/approve。
    """
    require_governance_action(request, GovernanceAction.DELEGATION_SUBMIT)
    from maop.core.agent.delegation.spec import DelegationSpec

    ledger = _get_ledger()
    tenant_id = _tenant(request)
    block = _tenant_block_reason(tenant_id)
    if block:
        raise HTTPException(status_code=403, detail=block)
    # 幂等（切片9）：非空 idempotency_key 且已有同键委托 ⇒ 返回已有，
    # 不重复登记/执行（网络重试安全）。空键不参与幂等（每次新委托）。
    # 幂等键为租户内唯一（B+C：跨租户同键各自独立）。
    if body.idempotency_key:
        existing = ledger.find_by_idempotency_key(body.idempotency_key, tenant_id)
        if existing is not None:
            return {
                "status": "duplicate",
                "delegation_id": existing["delegation_id"],
                "detail": "idempotent replay: same idempotency_key already exists",
            }
    spec = DelegationSpec(**body.model_dump())
    _validate_delegatee(spec)
    created, duplicate = ledger.record_or_get(
        spec, tenant_id=tenant_id, requested_by=request_actor(request)
    )
    if not created:
        return {
            "status": "duplicate",
            "delegation_id": duplicate["delegation_id"],
            "detail": "idempotent replay: same idempotency_key already exists",
        }
    _emit(spec, "spec_compiled", {"tenant_id": tenant_id, "actor": request_actor(request)})
    if spec.requires_approval():
        _emit(spec, "approval_required", {"tenant_id": tenant_id, "actor": request_actor(request)})
        return {
            "status": "pending_approval",
            "delegation_id": spec.delegation_id,
            "detail": "Approval required before dispatch. "
                      "POST /api/engine/delegate/{id}/approve after human approval.",
        }
    return await _execute_spec(spec, ledger, tenant_id)


@router.post("/delegate/{delegation_id}/approve", response_model=DelegationActionResponse)
@handle_api_errors("Delegate approve")
async def api_delegate_approve(delegation_id: str, request: Request) -> dict[str, Any]:
    """人工审批通过后执行委托（从账本重建规格）。"""
    require_governance_action(request, GovernanceAction.DELEGATION_APPROVE)
    block = _tenant_block_reason(_tenant(request))
    if block:
        raise HTTPException(status_code=403, detail=block)
    ledger = _get_ledger()
    row = ledger.get(delegation_id, _tenant(request))
    if row is None:
        raise HTTPException(status_code=404, detail="delegation not found")
    # 状态机加固：只有 pending（待审批）的委托可被批准——completed/canceled/
    # not_required 的一律 409，杜绝「重复批准导致重复执行」。
    if row["approval_state"] != "pending":
        raise HTTPException(
            status_code=409,
            detail=f"delegation is not pending approval (state={row['approval_state']})",
        )
    actor = _own.decision_actor(request, [row])
    # CAS（P0 竞态修复）：get→check 只是友好提示，原子判据在 UPDATE 的
    # WHERE approval_state='pending'——并发 approve 只有唯一赢家能执行。
    if not ledger.transition_if_pending(
        delegation_id, "approved", _tenant(request), actor=actor
    ):
        raise HTTPException(
            status_code=409,
            detail="delegation approval raced: another request already transitioned it",
        )
    spec = spec_from_row(row)
    _emit(spec, "approval_recorded", {"decision": "approved", "actor": actor, "tenant_id": _tenant(request)})
    return await _execute_spec(spec, ledger, _tenant(request))


@router.post("/delegate/{delegation_id}/reject", response_model=DelegationActionResponse)
@handle_api_errors("Delegate reject")
async def api_delegate_reject(delegation_id: str, request: Request) -> dict[str, Any]:
    """人工拒绝待审批委托：approval_state=rejected + status=canceled（终态），不执行。

    与 approve 对称，同样只允许 pending（待审批）状态——已批准/已完成/已拒绝
    的一律 409，保证审批状态机单向、不可回绕。
    """
    require_governance_action(request, GovernanceAction.DELEGATION_REJECT)
    ledger = _get_ledger()
    row = ledger.get(delegation_id, _tenant(request))
    if row is None:
        raise HTTPException(status_code=404, detail="delegation not found")
    if row["approval_state"] != "pending":
        raise HTTPException(
            status_code=409,
            detail=f"delegation is not pending approval (state={row['approval_state']})",
        )
    actor = _own.decision_actor(request, [row])
    # CAS 对称（approve × reject 也可能并发）：唯一赢家推进状态机。
    if not ledger.transition_if_pending(
        delegation_id, "rejected", _tenant(request), actor=actor
    ):
        raise HTTPException(
            status_code=409,
            detail="delegation rejection raced: another request already transitioned it",
        )
    ledger.mark_status(delegation_id, "canceled")
    spec = spec_from_row(row)
    _emit(spec, "approval_recorded", {"decision": "rejected", "actor": actor, "tenant_id": _tenant(request)})
    return {"status": "rejected", "delegation_id": delegation_id}


@router.post("/delegate/{delegation_id}/cancel", response_model=DelegationActionResponse)
@handle_api_errors("Delegate cancel")
async def api_delegate_cancel(delegation_id: str, request: Request) -> dict[str, Any]:
    """取消执行中的委托（dispatched → canceled，CAS；2026-12-15）。

    孤儿 dispatched（执行器死亡）的人工兜底：只有 ``dispatched`` 可取消，
    completed/failed/canceled（终态）与 pending_approval（走 reject）一律 409。
    取消会清空 idempotency_key；本进程 task.cancel() 清理进程树；跨 worker 由执行方轮询账本后取消（cancel_signal=false）。
    """
    require_governance_action(request, GovernanceAction.DELEGATION_CANCEL)
    ledger = _get_ledger()
    row = ledger.get(delegation_id, _tenant(request))
    if row is None:
        raise HTTPException(status_code=404, detail="delegation not found")
    if not _own.cancel_dispatched_if_owner(request, ledger, delegation_id, row, _tenant(request)):
        raise HTTPException(
            status_code=409,
            detail=f"delegation cannot be canceled (status={row['status']})",
        )
    signaled = request_cancel(delegation_id)
    _emit(spec_from_row(row), "canceled", {"actor": request_actor(request), "cancel_signal": signaled, "tenant_id": _tenant(request)})
    return {"status": "canceled", "delegation_id": delegation_id, "cancel_signal": signaled}


# ── 多步委托 DAG（切片6：多个委托节点 + depends_on + 整链审批 + 拓扑执行）──


async def _execute_dag(dag_id: str, ledger: Any, tenant_id: str = "") -> dict[str, Any]:
    """按 DAG 拓扑执行一个委托 DAG，逐节点登记状态与产物归属。

    节点间数据流经 engine 的 context（下游 task 用 ``{{node_id}}`` 引用上游产物）；
    executor 错误按 StepResult.id 映射回节点，部分失败也如实登记 failed。
    ``tenant_id`` 透传到账本查询：跨租户同 dag_id 的节点绝不参与执行。
    usage：有则经 StepResult.usage 落该节点 usage_json；GET /delegate-dags/{dag_id} 现算 cost_usd。
    """
    import json as _json

    from maop.core.run_events import record_run_usage
    from maop.dashboard.services.execution_service import _default_step_executor
    from maop.engine_types import StepType, WorkflowStep

    tenant = tenant_id or None
    rows = ledger.list_by_dag(dag_id, tenant)
    non_executable = [
        r for r in rows
        if r["approval_state"] not in ("approved", "not_required")
    ]
    if non_executable:
        raise HTTPException(
            status_code=409,
            detail="delegation DAG has non-approved node(s): "
            + ", ".join(r["node_id"] for r in non_executable),
        )
    engine = _get_engine(step_executor=_default_step_executor)
    steps = [
        WorkflowStep(
            id=r["node_id"],
            type=StepType.AGENT,
            agent=r["delegatee_app"],
            task=r["task"],
            depends_on=_json.loads(r["depends_on"] or "[]"),
            timeout=r["timeout"] or 300,
        )
        for r in rows
    ]
    for r in rows:
        ledger.mark_status(r["delegation_id"], "dispatched")
    for r in rows: _emit(spec_from_row(r), "dispatched", {"tenant_id": tenant_id})
    scopes_list = [_json.loads(r["scopes"] or "[]") for r in rows]
    result = await run_with_scope_enforcement(
        engine, steps, (rows[0]["workdir"] if rows else "") or "", scopes_list,
        (rows[0]["trace_id"] if rows else "") or dag_id, tenant_id)
    by_id = {sr.id: sr for sr in result.steps}
    for r in rows:
        sr = by_id.get(r["node_id"])
        output = (sr.output or sr.error or "") if sr is not None else ""
        ok = sr is not None and sr.exit_code == 0
        ledger.mark_status(
            r["delegation_id"],
            "completed" if ok else "failed",
            artifact_output=output,
            artifact_owner=r["delegatee_app"],
            # 逐节点 usage（adapter 提供时非空）→ 节点 cost_usd 可现算；无则保持未计价。
            usage=getattr(sr, "usage", None) if sr is not None else None,
        )
    for r in rows: _emit(spec_from_row(r), "artifact_recorded", {"tenant_id": tenant_id})
    record_run_usage((rows[0]["trace_id"] if rows else "") or dag_id)
    return {
        "status": "ok" if result.success else "error",
        "dag_id": dag_id,
        "nodes": ledger.list_by_dag(dag_id, tenant),
        "result": result.model_dump(),
    }


@router.post("/delegate-dag", response_model=DelegationDAGResponse)
@handle_api_errors("Delegate DAG (control plane)")
async def api_delegate_dag(body: DelegationDAGRequest, request: Request) -> dict[str, Any]:
    """编译一个多步委托 DAG：节点唯一性/依赖引用校验 + 整链审批前置。

    任一节点未声明 scopes（需审批）⇒ 整链 pending_approval，不执行；
    全部节点有 scopes ⇒ 直接按拓扑执行。
    """
    require_governance_action(request, GovernanceAction.DAG_SUBMIT)
    from maop.core.agent.delegation.spec import DelegationSpec

    node_ids = [n.node_id for n in body.nodes]
    if len(set(node_ids)) != len(node_ids):
        raise HTTPException(status_code=400, detail="duplicate node_id in delegation DAG")
    idset = set(node_ids)
    for n in body.nodes:
        unknown = [d for d in n.depends_on if d not in idset]
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"node '{n.node_id}' depends on unknown node(s): {unknown}",
            )

    dag_id = uuid.uuid4().hex
    ledger = _get_ledger()
    tenant_id = _tenant(request)
    block = _tenant_block_reason(tenant_id)
    if block:
        raise HTTPException(status_code=403, detail=block)
    # DAG 级幂等（与单笔对称）：同租户同键重复提交返回已有 dag，不重复登记/执行。
    # 键存**首节点**的 idempotency_key 列（该列本就存在，一行一键、无冲突）。
    if body.idempotency_key:
        existing = ledger.find_by_idempotency_key(body.idempotency_key, tenant_id)
        if existing is not None:
            if existing.get("dag_id"):
                return {
                    "status": "duplicate",
                    "dag_id": existing["dag_id"],
                    "detail": "idempotent replay: same DAG idempotency_key already exists",
                }
            raise HTTPException(
                status_code=409,
                detail="idempotency_key already used by a single delegation",
            )
    specs = []
    for idx, n in enumerate(body.nodes):
        spec = DelegationSpec(
            delegator=body.delegator,
            delegatee_app=n.delegatee_app,
            delegatee_subagent=n.delegatee_subagent,
            task=n.task,
            scopes=list(n.scopes),
            depends_on=list(n.depends_on),
            timeout=n.timeout,
            workdir=body.workdir,
            trace_id=body.trace_id,
            dag_id=dag_id,
            node_id=n.node_id,
            idempotency_key=(body.idempotency_key if idx == 0 else ""),
        )
        _validate_delegatee(spec)
        specs.append(spec)
    created, duplicate = ledger.record_many_or_get(
        specs, tenant_id=tenant_id, requested_by=request_actor(request)
    )
    if not created and duplicate is not None:
        if duplicate.get("dag_id"):
            return {
                "status": "duplicate",
                "dag_id": duplicate["dag_id"],
                "detail": "idempotent replay: same DAG idempotency_key already exists",
            }
        raise HTTPException(
            status_code=409,
            detail="idempotency_key already used by a single delegation",
        )
    for spec in specs:
        _emit(spec, "spec_compiled", {"tenant_id": tenant_id, "actor": request_actor(request)})

    if any(s.requires_approval() for s in specs):
        for s in specs:
            _emit(s, "approval_required", {"tenant_id": tenant_id, "actor": request_actor(request)})
        return {
            "status": "pending_approval",
            "dag_id": dag_id,
            "node_ids": node_ids,
            "nodes": ledger.list_by_dag(dag_id, _tenant(request)),
        }
    return await _execute_dag(dag_id, ledger, _tenant(request))


@router.post("/delegate-dag/{dag_id}/approve", response_model=DelegationDAGResponse)
@handle_api_errors("Delegate DAG approve")
async def api_delegate_dag_approve(dag_id: str, request: Request) -> dict[str, Any]:
    """审批整链后按拓扑执行委托 DAG。"""
    require_governance_action(request, GovernanceAction.DAG_APPROVE)
    block = _tenant_block_reason(_tenant(request))
    if block:
        raise HTTPException(status_code=403, detail=block)
    ledger = _get_ledger()
    rows = ledger.list_by_dag(dag_id, _tenant(request))
    if not rows:
        raise HTTPException(status_code=404, detail="delegation DAG not found")
    pending = [r for r in rows if r["approval_state"] == "pending"]
    if not pending:
        raise HTTPException(
            status_code=409,
            detail="delegation DAG has no pending nodes (already approved/rejected)",
        )
    rejected = [r for r in rows if r["approval_state"] in ("rejected", "canceled")]
    if rejected:
        raise HTTPException(
            status_code=409,
            detail="delegation DAG has rejected/canceled node(s): "
            + ", ".join(r["node_id"] for r in rejected),
        )
    actor = _own.decision_actor(request, pending)
    # 整链 CAS：并发 DAG 审批只有一份请求能把 pending 节点全部推进（唯一执行者）。
    if ledger.approve_pending_in_dag(dag_id, _tenant(request), actor=actor) == 0:
        raise HTTPException(
            status_code=409,
            detail="delegation DAG approval raced: no pending nodes left",
        )
    for row in pending:
        _emit(spec_from_row(row), "approval_recorded", {"decision": "approved", "actor": actor, "tenant_id": _tenant(request)})
    return await _execute_dag(dag_id, ledger, _tenant(request))


@router.get("/delegate-dags/{dag_id}", response_model=DelegationDAGResponse)
@handle_api_errors("Delegation DAG query")
async def api_delegate_dag_get(dag_id: str, request: Request) -> dict[str, Any]:
    """查询一个委托 DAG 的全部节点（含状态/审批/产物归属 + 逐节点 usage/cost_usd）。"""
    require_governance_action(request, GovernanceAction.DAG_READ)
    ledger = _get_ledger()
    rows = ledger.list_by_dag(dag_id, _tenant(request))
    if not rows or not all(_own.can_read_row(request, r) for r in rows):
        raise HTTPException(status_code=404, detail="delegation DAG not found")
    return {"status": "ok", "dag_id": dag_id, "nodes": [node_with_cost(r) for r in rows]}


@router.get("/delegations", response_model=DelegationListResponse)
@handle_api_errors("Delegation list")
async def api_delegation_list(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """委托列表：控制平面追溯，按登记倒序返回最近委托（委托链视图数据面）。

    复用 ``DelegationLedger.list_recent``（SQL 已参数绑定）；``limit`` 经
    ``Query(ge=1, le=200)`` 在 schema 层强制边界，防无界拉取。
    """
    require_governance_action(request, GovernanceAction.DELEGATION_READ)
    ledger = _get_ledger()
    rows = _own.visible_recent(request, ledger, limit=limit, tenant_id=_tenant(request))
    return {"status": "ok", "delegations": rows, "count": len(rows)}


@router.get("/delegations/{delegation_id}", response_model=DelegationDetailResponse)
@handle_api_errors("Delegation query")
async def api_delegation_get(delegation_id: str, request: Request) -> dict[str, Any]:
    """委托链查询：单条委托 + 沿 parent 链回溯到根的完整授权路径 + 成本现算。"""
    require_governance_action(request, GovernanceAction.DELEGATION_READ)
    ledger = _get_ledger()
    tenant = _tenant(request)
    row = ledger.get(delegation_id, tenant)
    if row is None or not _own.can_read_row(request, row):
        raise HTTPException(status_code=404, detail="delegation not found")
    usage: dict[str, Any] = {}
    usage_raw = row.get("usage_json") or ""
    if usage_raw:
        try:
            import json as _json
            usage = _json.loads(usage_raw)
        except ValueError as exc:
            logger.debug("[engine_router] invalid usage_json for %s: %s", delegation_id, exc)
    from maop.core.agent.delegation.pricing import usage_cost_usd

    return {
        "delegation": row,
        "chain": _own.visible_rows(request, ledger.chain(delegation_id, tenant)),
        "cost_usd": usage_cost_usd(usage),
    }


__all__ = ["router", "set_engine_for_tests"]
