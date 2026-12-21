"""MAOP helpers for appending API-write events to the enterprise audit chain.

The signed MAOS 5.2.4 ``EnterpriseAuditLogger.log`` passes Enum objects to
its store; ``save_event`` hashes ``str(enum)`` while the DB reads back the
plain enum value, breaking ``verify_chain``. This module owns the enum
normalization shim at the store boundary and the HTTP-write audit mirror.

Only HTTP write requests (POST/PUT/PATCH/DELETE) are mirrored here. They are
stored as ``action=api_call`` with category ``http_write`` and carry method,
path, status, latency and identity — NOT request bodies or query strings.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_AUDIT_NORMALIZER_INSTALLED = False


def install_audit_value_normalizer() -> None:
    """Normalize enum fields before MAOS audit stores hash/save them."""
    global _AUDIT_NORMALIZER_INSTALLED
    if _AUDIT_NORMALIZER_INSTALLED:
        return
    from maop.enterprise.audit import SqliteAuditStore

    store_classes: list[Any] = [SqliteAuditStore]
    try:
        from maop.enterprise.pg_persist import PgAuditStore
    except ImportError:  # silent-ok: optional-dep — PgAuditStore may be unavailable
        pass
    else:
        store_classes.append(PgAuditStore)
    for store_cls in store_classes:
        original = store_cls.save_event
        if getattr(original, "_maop_enum_value_shim", False):
            continue

        def save_event(self: Any, event: dict[str, Any], _original: Any = original) -> None:
            normalized = dict(event)
            for key in ("action", "severity", "risk_level"):
                value = normalized.get(key)
                if value is not None and hasattr(value, "value"):
                    normalized[key] = value.value
            _original(self, normalized)

        save_event._maop_enum_value_shim = True  # type: ignore[attr-defined]
        store_cls.save_event = save_event
    _AUDIT_NORMALIZER_INSTALLED = True


def record_http_write_audit(
    *,
    method: str,
    path: str,
    status_code: int,
    latency_ms: float,
    actor: str = "",
    tenant_id: str = "",
    roles: list[str] | None = None,
    ip_address: str = "",
    user_agent: str = "",
) -> None:
    """Append one hash-chained audit event for an HTTP write request.

    No-op outside enterprise AUDIT_LOG deployments. Caller must not pass
    request bodies, authorization headers or URL query strings into this API.
    """
    from maop.config.edition import FeatureFlag, has_feature

    if not has_feature(FeatureFlag.AUDIT_LOG):
        return
    from maop.dashboard.services.observability_service import _get_enterprise_logger
    from maop.enterprise.audit import AuditAction, AuditRiskLevel, AuditSeverity

    install_audit_value_normalizer()
    status = int(status_code or 0)
    ok = status < 400
    audit = _get_enterprise_logger()
    audit.log(
        AuditAction.API_CALL,
        actor=actor or "",
        tenant_id=tenant_id or "",
        resource=path,
        detail=f"{method} {path}",
        result="success" if ok else "failure",
        severity=AuditSeverity.INFO if ok else AuditSeverity.WARNING,
        ip_address=ip_address or "",
        user_agent=user_agent or "",
        metadata={
            "http_method": method,
            "http_path": path,
            "status_code": status,
            "latency_ms": round(float(latency_ms or 0), 2),
            "roles": list(roles or []),
        },
        risk_level=(
            AuditRiskLevel.MEDIUM
            if method.upper() in {"PUT", "PATCH", "DELETE"} or not ok
            else AuditRiskLevel.LOW
        ),
        category="http_write",
        tags=["http_write", method.lower()],
    )


__all__ = ["install_audit_value_normalizer", "record_http_write_audit"]
