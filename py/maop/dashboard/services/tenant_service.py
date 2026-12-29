"""Enterprise tenant service layer.

Encapsulates business logic for tenant CRUD and lifecycle operations
(list / create / get / suspend / activate / delete / usage). Extracted
from the tenant router so the router only does parameter parsing +
auth + feature-flag guard + service call + response formatting.

The service is intentionally framework-agnostic: it does not import
FastAPI and can be unit-tested or invoked without an HTTP context.

The ``TenantManager`` singleton is cached module-level with a
double-checked locking pattern (P1-18) to mirror the original router
behaviour.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

_tenant_manager: Any = None
_tenant_manager_lock = threading.Lock()
_tenant_manager_refreshed_at: float = 0.0


def _reload_tenant_cache(manager: Any) -> None:
    """Refresh a PG-backed TenantManager from its source of truth.

    MAOS 5.2.4 only loads PG once in TenantManager.__init__; another worker's
    suspend/activate/create would otherwise stay invisible until restart.
    The enterprise module is integrity-signed, so this MAOP-side wrapper
    clears the cache under the manager's lock and calls its loader.
    """
    sqlite_store = getattr(manager, "_maop_tenant_store", None)
    if sqlite_store is not None:
        from maop.dashboard.services.tenant_sqlite import load_into_manager

        with manager._lock:
            load_into_manager(manager, sqlite_store)
        return
    loader = getattr(manager, "_load_from_pg", None)
    if not callable(loader) or getattr(manager, "_pg", None) is None:
        return
    lock = getattr(manager, "_lock", None)
    if lock is None:
        return
    with lock:
        tenants = getattr(manager, "_tenants", None)
        usage = getattr(manager, "_usage", None)
        if isinstance(tenants, dict):
            tenants.clear()
        if isinstance(usage, dict):
            usage.clear()
        loader()


def _get_manager() -> Any:
    """Lazy singleton TenantManager (double-checked locking, P1-18)."""
    global _tenant_manager, _tenant_manager_refreshed_at
    if _tenant_manager is None:
        with _tenant_manager_lock:
            if _tenant_manager is None:
                from maop.enterprise.tenant import TenantManager
                _tenant_manager = TenantManager()
                if getattr(_tenant_manager, "_pg", None) is None:
                    from maop.dashboard.services.tenant_sqlite import attach_sqlite_fallback
                    attach_sqlite_fallback(_tenant_manager)
                _tenant_manager_refreshed_at = time.monotonic()
    try:
        ttl = float(os.environ.get("MAOP_TENANT_RELOAD_TTL_S", "30") or "30")
    except ValueError:
        ttl = 30.0
    if ttl > 0 and time.monotonic() - _tenant_manager_refreshed_at >= ttl:
        _reload_tenant_cache(_tenant_manager)
        _tenant_manager_refreshed_at = time.monotonic()
    return _tenant_manager


def try_get_manager() -> Any | None:
    """同 :func:`_get_manager`，但在"这台部署根本没有租户注册表"时返回 ``None``。

    "没有注册表"有**两种**形态，实测踩过只挡一种的版本：

    1. ``maop-enterprise`` 未安装 → ``ImportError``；
    2. **装了包但 edition 未开 ``tenant_isolation``** → ``TenantManager()``
       构造即抛 ``FeatureNotAvailable``。开发机上"MAOS 在 sys.path 里 + 跑在
       个人版"是常见形态，只挡 ① 会把每一次 DAG 执行变成 500。

    返回 ``None`` 的含义是"无从检查"，**不是**"检查通过" —— 调用方必须自己区分。
    """
    from maop.config.edition import FeatureFlag, has_feature

    if not has_feature(FeatureFlag.TENANT_ISOLATION):
        return None
    try:
        return _get_manager()
    except ImportError:
        return None


def execution_block_reason(tenant_id: str) -> str | None:
    """租户生命周期门：返回拒绝原因，``None`` 表示放行。

    三种**故意**放行的情形，每种都不是"检查通过了"而是"无从检查"：

    1. ``tenant_id`` 为空 —— 个人版或认证关闭时不存在租户边界（身份由 JWT claim
       来，见 ``core/tenant/context.py``，所以空串不是"调用方没填"而是"确实没有"）；
    2. 企业租户能力不可用（未装包，或装了但 edition 未开 ``tenant_isolation``）——
       压根没有注册表；
    3. **注册表为空** —— 没配 PG 时 ``TenantManager`` 载入零个租户，此时"查不到"
       不等于"不许"。据此拒绝会把所有未接租户库的部署一律打死（对准空集合的门
       比没有门更糟：它看起来在工作，实际只制造恒拒绝）。

    注册表非空时才做真实判定：未登记的租户拒绝（配置里已有租户表却查不到这个
    身份，说明它不属于任何已知租户）、``suspended`` / ``terminated`` 拒绝。
    """
    from maop.config.edition import FeatureFlag, has_feature

    tenant_enabled = has_feature(FeatureFlag.TENANT_ISOLATION)
    if not tenant_id:
        return "tenant_id is required when tenant isolation is enabled" if tenant_enabled else None
    mgr = try_get_manager()
    if mgr is None:
        return None
    if not mgr.list_tenants():
        return "tenant registry is empty" if tenant_enabled else None
    tenant = mgr.get_tenant(tenant_id)
    if tenant is None:
        return f"tenant '{tenant_id}' is not registered"
    status_value = getattr(tenant.status, "value", tenant.status)
    if status_value in ("suspended", "terminated"):
        return f"tenant '{tenant_id}' is {status_value}"
    return None


def _normalize_allowlist(field: str, values: list[str] | None) -> list[str] | None:
    if values is None:
        return None
    if not isinstance(values, list):
        raise TypeError(f"{field} must be a list of strings")
    normalized: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise TypeError(f"{field} must contain only strings")
        name = value.strip()
        if not name:
            continue
        if len(name) > 200:
            raise ValueError(f"{field} entries must be at most 200 characters")
        if name not in normalized:
            normalized.append(name)
    return normalized


def update_tenant_policy(
    tenant_id: str,
    allowed_agents: list[str] | None = None,
    allowed_models: list[str] | None = None,
) -> dict[str, Any]:
    """Set agent/model allowlists in Tenant.metadata; None keeps a field, [] clears it."""
    mgr = _get_manager()
    tenant = mgr.get_tenant(tenant_id)
    if tenant is None:
        raise KeyError(tenant_id)
    metadata = getattr(tenant, "metadata", None)
    if not isinstance(metadata, dict):
        raise TypeError("tenant metadata must be a JSON object")
    next_metadata = dict(metadata)
    agents = _normalize_allowlist("allowed_agents", allowed_agents)
    models = _normalize_allowlist("allowed_models", allowed_models)
    if agents is not None:
        next_metadata["allowed_agents"] = agents
    if models is not None:
        next_metadata["allowed_models"] = models
    updated = mgr.update_tenant(tenant_id, metadata=next_metadata)
    return {"status": "ok", "tenant": updated.model_dump()}


def _allowlist_block_reason(
    tenant_id: str, kind: str, actual: str, allowed: Any,
) -> str | None:
    if allowed is None:
        return None
    if not isinstance(allowed, list) or any(not isinstance(item, str) for item in allowed):
        return f"tenant '{tenant_id}' has invalid allowed_{kind}s policy"
    names = {item.strip() for item in allowed if item.strip()}
    if not names:
        return None
    if kind == "model" and not actual:
        return f"tenant '{tenant_id}' has a model allowlist but the dispatch model is unknown"
    if actual not in names:
        return f"tenant '{tenant_id}' is not allowed to use {kind} '{actual}'"
    return None


def tenant_policy_block_reason(
    tenant_id: str, agent: str, model: str | None = None,
) -> str | None:
    """Return a denial reason for per-tenant agent/model ACL; None means allowed."""
    from maop.config.edition import FeatureFlag, has_feature
    from maop.config.settings import get_settings

    if not getattr(get_settings(), "tenant_acl_enforce", False):
        return None
    if not has_feature(FeatureFlag.TENANT_ISOLATION):
        return None
    if not tenant_id:
        return "tenant context is required when tenant ACL enforcement is enabled"
    mgr = try_get_manager()
    if mgr is None:
        return "tenant registry is unavailable when tenant ACL enforcement is enabled"
    tenant = mgr.get_tenant(tenant_id)
    if tenant is None:
        return f"tenant '{tenant_id}' is not registered"
    metadata = getattr(tenant, "metadata", None)
    if not isinstance(metadata, dict):
        return f"tenant '{tenant_id}' has invalid metadata"
    reason = _allowlist_block_reason(tenant_id, "agent", agent, metadata.get("allowed_agents"))
    if reason:
        return reason
    if model is None:
        return None
    return _allowlist_block_reason(tenant_id, "model", model, metadata.get("allowed_models"))


# ════════════════════════════════════════════════════════════════════════════
# Tenant CRUD + lifecycle
# ════════════════════════════════════════════════════════════════════════════

def list_tenants(status: str = "") -> dict[str, Any]:
    """List all tenants, optionally filtered by status.

    Raises ``ValueError`` if ``status`` is a non-empty string that does
    not match any ``TenantStatus`` value (router maps to 400).
    """
    from maop.enterprise.tenant import TenantStatus

    mgr = _get_manager()
    status_filter = None
    if status:
        try:
            status_filter = TenantStatus(status)
        except ValueError as exc:
            raise ValueError(
                f"Invalid status '{status}'. Valid: {[s.value for s in TenantStatus]}"
            ) from exc

    tenants = mgr.list_tenants(status=status_filter)
    result = []
    for t in tenants:
        d = t.model_dump()
        try:
            d["usage"] = mgr.get_usage(t.tenant_id).model_dump()
        except Exception:
            d["usage"] = {}
        result.append(d)
    return {
        "status": "ok",
        "tenants": result,
        "count": len(tenants),
    }


def create_tenant(
    tenant_id: str,
    name: str,
    plan: str,
    max_api_calls_per_day: int,
    max_storage_mb: int,
) -> dict[str, Any]:
    """Create a new tenant. Returns the created tenant dict."""
    from maop.enterprise.tenant import TenantQuota

    quota = TenantQuota(
        max_api_calls_per_day=max_api_calls_per_day,
        max_storage_mb=max_storage_mb,
    )
    mgr = _get_manager()
    tenant = mgr.create_tenant(tenant_id, name, plan=plan, quota=quota)
    return {"status": "ok", "tenant": tenant.model_dump()}


def get_tenant(tenant_id: str) -> dict[str, Any]:
    """Get a single tenant by ID.

    Raises ``KeyError`` if the tenant does not exist (router maps to 404).
    """
    mgr = _get_manager()
    tenant = mgr.get_tenant(tenant_id)
    if tenant is None:
        raise KeyError(tenant_id)
    return {"status": "ok", "tenant": tenant.model_dump()}


def suspend_tenant(tenant_id: str) -> dict[str, Any]:
    """Suspend a tenant.

    Raises ``KeyError`` if the tenant does not exist (router maps to 404).
    """
    mgr = _get_manager()
    suspended = mgr.suspend_tenant(tenant_id)
    if not suspended:
        raise KeyError(tenant_id)
    return {"status": "ok", "suspended": suspended}


def activate_tenant(tenant_id: str) -> dict[str, Any]:
    """Activate a suspended tenant.

    Raises ``KeyError`` if the tenant does not exist (router maps to 404).
    """
    mgr = _get_manager()
    activated = mgr.activate_tenant(tenant_id)
    if not activated:
        raise KeyError(tenant_id)
    return {"status": "ok", "activated": activated}


def delete_tenant(tenant_id: str) -> dict[str, Any]:
    """Delete a tenant.

    Raises ``KeyError`` if the tenant does not exist (router maps to 404).
    """
    mgr = _get_manager()
    deleted = mgr.delete_tenant(tenant_id)
    if not deleted:
        raise KeyError(tenant_id)
    return {"status": "ok", "deleted": deleted}


def get_tenant_usage(tenant_id: str) -> dict[str, Any]:
    """Get resource usage for a tenant."""
    mgr = _get_manager()
    usage = mgr.get_usage(tenant_id)
    return {"status": "ok", "usage": usage.model_dump()}
