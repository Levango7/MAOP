"""Delegation governance helpers: actor identity, spec rebuild, lifecycle events.

Kept outside ``engine_router.py`` so that the 800-line router file can stay under
the repository's file-size ratchet while approval/cancel paths record who made
the decision.
"""

from __future__ import annotations

from typing import Any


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


def emit_delegation_event(
    spec: Any,
    kind: str,
    extra: dict[str, Any] | None = None,
) -> None:
    """Write one unified delegation lifecycle event to run_events."""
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
    record_run_event(
        spec.trace_id or spec.delegation_id,
        kind,
        agent=spec.delegatee_app,
        status=kind,
        payload=payload,
    )


__all__ = ["emit_delegation_event", "request_actor", "spec_from_row", "validate_delegatee"]
