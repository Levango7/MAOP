"""Delegation governance helpers: actor identity, spec rebuild, lifecycle events.

Kept outside ``engine_router.py`` so that the 800-line router file can stay under
the repository's file-size ratchet while approval/cancel paths record who made
the decision.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


LEGACY_SCOPES_REQUIRED_DETAIL = (
    "scopes is required for legacy DAG/bridge entrypoints; set "
    "MAOP_LEGACY_SCOPES_REQUIRED=0 only to restore temporary compatibility"
)


def legacy_scope_required_reason() -> str | None:
    """Return the 400 detail when legacy scope strict mode is enabled."""
    from maop.config.settings import get_settings

    return LEGACY_SCOPES_REQUIRED_DETAIL if get_settings().legacy_scopes_required else None


def request_actor(request: Any) -> str:
    """Return the authenticated principal for a FastAPI request.

    ``auth_identity`` is populated by AuthMiddleware from JWT/API-key auth;
    ``auth_key_id`` is a fallback for key-authenticated requests that carry no
    human-readable name. Empty means the deployment is in the no-auth/null-
    tenant path (recorded as empty rather than inventing a name).
    """
    state = getattr(request, "state", None)
    identity = str(getattr(state, "auth_identity", "") or "").strip()
    if identity:
        return identity
    key_id = str(getattr(state, "auth_key_id", "") or "").strip()
    return f"api-key:{key_id}" if key_id else ""


def spec_from_row(row: dict[str, Any]) -> Any:
    """Rebuild a DelegationSpec from a delegation_ledger row for events."""
    import json

    from maop.core.agent.delegation.spec import DelegationSpec

    return DelegationSpec(
        delegation_id=row["delegation_id"],
        delegator=row.get("delegator") or "",
        delegatee_app=row.get("delegatee_app") or "",
        delegatee_subagent=row.get("delegatee_subagent") or "",
        task=row.get("task") or "",
        scopes=json.loads(row.get("scopes") or "[]"),
        timeout=row.get("timeout") or 300,
        depends_on=json.loads(row.get("depends_on") or "[]"),
        parent_delegation_id=row.get("parent_delegation_id") or "",
        workdir=row.get("workdir") or "",
        trace_id=row.get("trace_id") or "",
        dag_id=row.get("dag_id") or "",
        node_id=row.get("node_id") or "",
        idempotency_key=row.get("idempotency_key") or "",
    )


def validate_delegatee(spec: Any) -> None:
    """AgentCard 能力校验 + scopes 准入子集校验（不构成运行时权限）。"""
    from fastapi import HTTPException

    from maop.core.agent.delegation.agent_card import load_agent_cards
    from maop.core.backends.db_utils import find_project_root

    cards = load_agent_cards(str(find_project_root() / "config" / "agents.yaml"))
    card = cards.get(spec.delegatee_app)
    if card is None:
        raise HTTPException(status_code=400, detail=f"unknown delegatee_app: {spec.delegatee_app}")
    subagent = card.find_subagent(spec.delegatee_subagent)
    if subagent is None:
        raise HTTPException(
            status_code=400,
            detail=f"unknown subagent '{spec.delegatee_subagent}' in app {spec.delegatee_app}",
        )
    if not subagent.healthy:
        raise HTTPException(status_code=409, detail=f"subagent '{subagent.id}' is unhealthy")
    # scope 准入校验：请求 scopes 必须是 subagent 声明范围的子集，超出即拒绝。
    # 这只校验「声明」，不构成运行时权限（外部 CLI 仍以宿主权限执行）。
    unauthorized = [s for s in spec.scopes if s not in subagent.scopes]
    if unauthorized:
        raise HTTPException(
            status_code=403,
            detail=(
                f"scopes {unauthorized} not permitted for subagent '{subagent.id}' "
                f"(allowed: {subagent.scopes})"
            ),
        )
    read_only_request = bool(spec.scopes) and set(spec.scopes) <= {"read"}
    allowed_read_enforcement = ("readonly_workdir_shadow", "os_sandbox_unshare")
    if read_only_request and getattr(subagent, "read_enforcement", "") not in allowed_read_enforcement:
        raise HTTPException(
            status_code=403,
            detail=(
                f"subagent '{subagent.id}' cannot enforce read-only scopes "
                f"(allowed read_enforcement: {allowed_read_enforcement})"
            ),
        )


def validate_agent_scopes(agent: str, scopes: list[str], subagent_id: str = "") -> None:
    """Validate a scopes list for one adapter without constructing a delegation."""
    from types import SimpleNamespace

    validate_delegatee(SimpleNamespace(
        delegatee_app=agent, delegatee_subagent=subagent_id, scopes=list(scopes),
    ))


def emit_delegation_event(
    spec: Any,
    kind: str,
    extra: dict[str, Any] | None = None,
    *,
    tenant_id: str = "",
) -> None:
    """Write one unified delegation lifecycle event to run_events and audit chain."""
    from maop.core.run_events import record_run_event

    payload: dict[str, Any] = {
        "delegation_id": spec.delegation_id,
        "delegator": spec.delegator,
        "delegatee_app": spec.delegatee_app,
        "delegatee_subagent": spec.delegatee_subagent,
        "scopes": spec.scopes,
        "parent_delegation_id": spec.parent_delegation_id,
    }
    if extra:
        payload.update(extra)
    if tenant_id:
        payload.setdefault("tenant_id", tenant_id)
    record_run_event(
        spec.trace_id or spec.delegation_id,
        kind,
        agent=spec.delegatee_app,
        status=kind,
        payload=payload,
    )
    _mirror_delegation_audit(spec, kind, payload, tenant_id)


def emit_automatic_transition(
    trigger: str, previous_status: str, row: dict[str, Any],
) -> None:
    """Emit one governance event for a row changed by an automatic convergence."""
    tenant_id = str(row.get("tenant_id") or "")
    new_status = str(row.get("status") or "")
    emit_delegation_event(
        spec_from_row(row),
        "auto_transition",
        {
            "actor": "system",
            "trigger": trigger,
            "from_status": previous_status,
            "to_status": new_status,
            "result": "failure" if new_status in {"failed", "canceled"} else "success",
            "tenant_id": tenant_id,
        },
        tenant_id=tenant_id,
    )


def _mirror_delegation_audit(
    spec: Any, kind: str, payload: dict[str, Any], tenant_id: str
) -> None:
    """Mirror a governance lifecycle event into the enterprise hash-chained audit store.

    Community edition (or enterprise without AUDIT_LOG) skips the mirror. The
    enterprise logger itself handles PG/SQLite persistence and its own chain.
    """
    from maop.config.edition import FeatureFlag, has_feature

    if not has_feature(FeatureFlag.AUDIT_LOG):
        return
    from maop.core.security.audit_chain import install_audit_value_normalizer
    from maop.dashboard.services.observability_service import _get_enterprise_logger
    from maop.enterprise.audit import AuditAction, AuditRiskLevel, AuditSeverity
    install_audit_value_normalizer()
    decision = str(payload.get("decision") or "")
    audit = _get_enterprise_logger()
    result = str(payload.get("result") or ("failure" if decision == "rejected" else "success"))
    audit.log(
        AuditAction.AGENT_EXECUTE,
        actor=str(payload.get("actor") or spec.delegator or ""),
        tenant_id=tenant_id,
        resource=spec.delegation_id,
        detail=kind,
        result=result,
        severity=AuditSeverity.INFO,
        metadata={**payload, "event_kind": kind, "dag_id": spec.dag_id, "node_id": spec.node_id},
        risk_level=(
            AuditRiskLevel.MEDIUM
            if kind in {"approval_recorded", "canceled", "auto_transition"} else AuditRiskLevel.LOW
        ),
        category="delegation",
        tags=["delegation", kind],
    )


__all__ = [
    "emit_automatic_transition", "emit_delegation_event", "request_actor",
    "spec_from_row", "validate_delegatee",
]
