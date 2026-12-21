"""Governance action permissions independent of the blanket admin role.

Existing ``require_admin`` grants every admin action to admin/superadmin but
cannot distinguish who may submit a delegation from who may approve it. This
module defines the governance-specific action vocabulary and the default role
map. It consumes ``request.state.auth_roles`` (credential roles unioned with
RBACManager grants by AuthMiddleware), so no MAOS integrity-signed file needs
to change for the new permission values.

Role map (default):
  viewer     read-only delegation/DAG/stats queries
  operator   viewer + submit, cancel own actions through the normal API surface
  admin      operator + approve/reject (single and DAG)
  superadmin all governance actions
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum
from typing import Any


class GovernanceAction(str, Enum):
    DELEGATION_SUBMIT = "governance:delegation:submit"
    DELEGATION_READ = "governance:delegation:read"
    DELEGATION_APPROVE = "governance:delegation:approve"
    DELEGATION_REJECT = "governance:delegation:reject"
    DELEGATION_CANCEL = "governance:delegation:cancel"
    DELEGATION_STATS_READ = "governance:stats:read"
    DAG_SUBMIT = "governance:dag:submit"
    DAG_APPROVE = "governance:dag:approve"
    DAG_READ = "governance:dag:read"


_READ: frozenset[GovernanceAction] = frozenset({
    GovernanceAction.DELEGATION_READ,
    GovernanceAction.DELEGATION_STATS_READ,
    GovernanceAction.DAG_READ,
})
_OPERATOR: frozenset[GovernanceAction] = _READ | frozenset({
    GovernanceAction.DELEGATION_SUBMIT,
    GovernanceAction.DELEGATION_CANCEL,
    GovernanceAction.DAG_SUBMIT,
})
_ADMIN: frozenset[GovernanceAction] = _OPERATOR | frozenset({
    GovernanceAction.DELEGATION_APPROVE,
    GovernanceAction.DELEGATION_REJECT,
    GovernanceAction.DAG_APPROVE,
})

GOVERNANCE_ROLE_PERMISSIONS: dict[str, frozenset[GovernanceAction]] = {
    "viewer": _READ,
    "operator": _OPERATOR,
    "admin": _ADMIN,
    "superadmin": frozenset(GovernanceAction),
}


def governance_actions_for_roles(roles: Iterable[Any] | None) -> frozenset[GovernanceAction]:
    """Union the governance permissions implied by effective role names."""
    allowed: set[GovernanceAction] = set()
    for raw in roles or []:
        role = str(getattr(raw, "value", raw)).strip().lower()
        allowed.update(GOVERNANCE_ROLE_PERMISSIONS.get(role, frozenset()))
    return frozenset(allowed)


def has_governance_action(roles: Iterable[Any] | None, action: GovernanceAction) -> bool:
    return action in governance_actions_for_roles(roles)


def require_governance_action(request: Any, action: GovernanceAction) -> None:
    """Raise HTTP 403 when the request's effective roles lack ``action``."""
    roles = getattr(getattr(request, "state", None), "auth_roles", None) or []
    if not has_governance_action(roles, action):
        from fastapi import HTTPException

        raise HTTPException(
            status_code=403,
            detail=f"Governance permission denied: {action.value}",
        )


__all__ = [
    "GOVERNANCE_ROLE_PERMISSIONS",
    "GovernanceAction",
    "governance_actions_for_roles",
    "has_governance_action",
    "require_governance_action",
]
