"""Object-level ownership and separation-of-duties checks for governance actions."""

from __future__ import annotations

from typing import Any

from maop.core.security.governance_rbac import GovernanceAction, has_governance_action
from maop.dashboard.services.delegation_governance import request_actor


def decision_actor(request: Any, rows: list[dict[str, Any]]) -> str:
    """Return the decision actor, rejecting self-approval/rejection when known.

    A deployment with no authenticated identity has an empty actor string; in
    that legacy no-auth mode separation of duties cannot be evaluated and the
    pre-existing behaviour is preserved.
    """
    from fastapi import HTTPException

    actor = request_actor(request)
    if actor and any(str(row.get("requested_by") or "") == actor for row in rows):
        raise HTTPException(
            status_code=403,
            detail=(
                "separation of duties: the submitter cannot approve or reject "
                "their own delegation"
            ),
        )
    return actor


def _can_cancel_any(request: Any) -> bool:
    roles = getattr(getattr(request, "state", None), "auth_roles", None) or []
    return (
        has_governance_action(roles, GovernanceAction.DELEGATION_APPROVE)
        or has_governance_action(roles, GovernanceAction.DAG_APPROVE)
    )


def cancel_dispatched_if_owner(
    request: Any, ledger: Any, delegation_id: str,
    row: dict[str, Any], tenant_id: str,
) -> bool:
    """Cancel a dispatched delegation only for its owner or an admin/superadmin."""
    from fastapi import HTTPException

    if not _can_cancel_any(request):
        actor = request_actor(request)
        owner = str(row.get("requested_by") or "")
        if actor != owner:
            raise HTTPException(
                status_code=403,
                detail=(
                    "object ownership: only the submitter, an admin or a "
                    "superadmin may cancel this delegation"
                ),
            )
    return ledger.cancel_dispatched(delegation_id, tenant_id)


def _is_governance_admin(request: Any) -> bool:
    roles = getattr(getattr(request, "state", None), "auth_roles", None) or []
    return has_governance_action(roles, GovernanceAction.DELEGATION_APPROVE)


def owner_read_scope(request: Any) -> tuple[bool, str]:
    """Return ``(restricted, actor)`` for the opt-in owner-only read mode."""
    from maop.config.settings import get_settings

    if not get_settings().governance_owner_only or _is_governance_admin(request):
        return False, ""
    return True, request_actor(request)


def can_read_row(request: Any, row: dict[str, Any]) -> bool:
    """Whether the authenticated caller may read one delegation/DAG row."""
    restricted, actor = owner_read_scope(request)
    if not restricted:
        return True
    return bool(actor) and str(row.get("requested_by") or "") == actor


def visible_rows(request: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    restricted, actor = owner_read_scope(request)
    if not restricted:
        return rows
    if not actor:
        return []
    return [row for row in rows if str(row.get("requested_by") or "") == actor]


def visible_recent(request: Any, ledger: Any, *, limit: int, tenant_id: str) -> list[dict[str, Any]]:
    restricted, actor = owner_read_scope(request)
    if restricted:
        if not actor:
            return []
        return ledger.list_recent(limit=limit, tenant_id=tenant_id, requested_by=actor)
    return ledger.list_recent(limit=limit, tenant_id=tenant_id)


def visible_stats(request: Any, ledger: Any, tenant_id: str) -> dict[str, Any]:
    restricted, actor = owner_read_scope(request)
    if restricted:
        if not actor:
            return {
                "total": 0, "by_status": {}, "completed": 0, "failed": 0,
                "dispatched": 0, "pending_approval": 0,
            }
        return ledger.stats(tenant_id, requested_by=actor)
    return ledger.stats(tenant_id)


__all__ = [
    "can_read_row", "cancel_dispatched_if_owner", "decision_actor",
    "owner_read_scope", "visible_recent", "visible_rows", "visible_stats",
]
