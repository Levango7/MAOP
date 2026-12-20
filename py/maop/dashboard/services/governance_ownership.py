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


__all__ = ["cancel_dispatched_if_owner", "decision_actor"]
