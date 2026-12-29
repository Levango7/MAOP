"""Per-tenant dispatch quota gate backed by the existing enterprise QuotaManager."""

from __future__ import annotations

import logging
import sqlite3

logger = logging.getLogger(__name__)

#: Dedicated quota resource; not the HTTP ``api_calls`` resource (already consumed by middleware).
DISPATCH_QUOTA_RESOURCE = "dispatches"


def tenant_dispatch_quota_block_reason(
    *, agent: str, trace_id: str = "", routing_key: str = "",
) -> str | None:
    """Consume one dispatch quota unit and return a denial reason (None = allowed)."""
    from maop.config.settings import get_settings

    if not getattr(get_settings(), "tenant_quota_enforce", False):
        return None
    from maop.config.edition import FeatureFlag, has_feature

    if not has_feature(FeatureFlag.TENANT_ISOLATION):
        return None
    from maop.core.tenant.context import current_tenant

    tenant_id = current_tenant()
    if not tenant_id:
        reason = "tenant context is required when tenant dispatch quota enforcement is enabled"
    else:
        try:
            from maop.dashboard.services import billing_service

            outcome = billing_service.consume_quota(
                tenant_id, DISPATCH_QUOTA_RESOURCE, amount=1
            )
        except (ImportError, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            logger.warning("[tenant-quota] check failed (fail-closed): %s", exc)
            reason = f"tenant quota check failed (fail-closed): {exc}"
        else:
            if outcome.get("allowed") is True:
                return None
            reason = str(outcome.get("reason") or "tenant dispatch quota exceeded")
    logger.warning("[tenant-quota] DENY tenant=%s agent=%s reason=%s", tenant_id, agent, reason)
    try:
        from maop.core.security.dispatch_gate import _record_policy

        _record_policy(trace_id, agent, "tenant_quota", "deny", reason)
    except (ImportError, OSError, ValueError) as exc:
        logger.warning("[tenant-quota] run.policy audit failed: %s", exc)
    return reason


__all__ = ["DISPATCH_QUOTA_RESOURCE", "tenant_dispatch_quota_block_reason"]
