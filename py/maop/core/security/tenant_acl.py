"""Central tenant agent/model ACL gate for Dispatcher dispatch.

Default-off (``MAOP_TENANT_ACL_ENFORCE=0``). When enabled and the enterprise
tenant feature is active, evaluate allowlists stored in ``Tenant.metadata``
against the current ``tenant_context()`` and the model resolved for this
dispatch. The denial is recorded as a ``run.policy(gate=tenant_acl)`` event.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def tenant_acl_block_reason(
    *, agent: str, model: str | None = None, trace_id: str = "", routing_key: str = "",
) -> str | None:
    """Return a denial reason, or None when the dispatch may proceed."""
    from maop.config.settings import get_settings

    if not getattr(get_settings(), "tenant_acl_enforce", False):
        return None
    try:
        from maop.core.tenant.context import current_tenant
        from maop.dashboard.services import tenant_service

        reason = tenant_service.tenant_policy_block_reason(current_tenant(), agent, model)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        logger.warning("[tenant-acl] check failed (fail-closed): %s", exc)
        reason = f"tenant ACL check failed (fail-closed): {exc}"
    if not reason:
        return None
    logger.warning(
        "[tenant-acl] DENY agent=%s model=%s reason=%s", agent, model, reason,
    )
    _record_tenant_policy_deny(trace_id, agent, routing_key, reason)
    return reason


def _record_tenant_policy_deny(
    trace_id: str, agent: str, routing_key: str, reason: str,
) -> None:
    try:
        from maop.core.security.dispatch_gate import _record_policy

        _record_policy(trace_id, agent, "tenant_acl", "deny", reason)
    except (ImportError, OSError, ValueError) as exc:
        logger.warning("[tenant-acl] run.policy audit failed: %s", exc)


__all__ = ["tenant_acl_block_reason"]
