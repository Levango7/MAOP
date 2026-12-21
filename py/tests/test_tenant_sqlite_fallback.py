"""SQLite fallback for TenantManager keeps lifecycle state across workers."""

from __future__ import annotations

from pathlib import Path

import pytest

from maop.dashboard.services import tenant_service
from maop.dashboard.services.tenant_sqlite import TenantSqliteStore


@pytest.fixture(autouse=True)
def _enterprise_sqlite_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from maop.config.edition import Edition, reset_edition, set_edition

    reset_edition()
    set_edition(Edition.ENTERPRISE)
    monkeypatch.setenv("MAOP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAOP_DB_PER_MODULE", "0")
    monkeypatch.delenv("MAOP_STORAGE_BACKEND", raising=False)
    monkeypatch.delenv("MAOP_QUOTA_STORAGE_BACKEND", raising=False)
    monkeypatch.setattr(tenant_service, "_tenant_manager", None)
    monkeypatch.setattr(tenant_service, "_tenant_manager_refreshed_at", 0.0)
    yield
    reset_edition()


def test_create_survives_new_worker_and_store_is_written(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_service.create_tenant("acme", "Acme Corp", "starter", 100, 10)
    manager = tenant_service._get_manager()
    assert getattr(manager, "_maop_tenant_store", None) is not None
    assert Path(manager._maop_tenant_store.path).exists()
    assert manager.get_tenant("acme") is not None

    # New worker process: fresh manager, fresh tenant_service global, same SQLite.
    monkeypatch.setattr(tenant_service, "_tenant_manager", None)
    monkeypatch.setattr(tenant_service, "_tenant_manager_refreshed_at", 0.0)
    assert tenant_service.get_tenant("acme")["tenant"]["name"] == "Acme Corp"
    fresh = tenant_service._get_manager()
    assert fresh is not manager
    assert fresh.get_tenant("acme") is not None


def test_suspend_persists_and_blocks_governance_after_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_service.create_tenant("acme", "Acme Corp", "starter", 100, 10)
    tenant_service.suspend_tenant("acme")

    monkeypatch.setattr(tenant_service, "_tenant_manager", None)
    monkeypatch.setattr(tenant_service, "_tenant_manager_refreshed_at", 0.0)
    assert tenant_service.execution_block_reason("acme") == "tenant 'acme' is suspended"
    tenant_service.activate_tenant("acme")
    assert tenant_service.execution_block_reason("acme") is None


def test_delete_persists(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_service.create_tenant("gone", "Gone", "starter", 100, 10)
    tenant_service.delete_tenant("gone")
    monkeypatch.setattr(tenant_service, "_tenant_manager", None)
    monkeypatch.setattr(tenant_service, "_tenant_manager_refreshed_at", 0.0)
    assert tenant_service._get_manager().get_tenant("gone") is None


def test_ttl_reload_sees_another_workers_sqlite_write(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("maop.enterprise.tenant", reason="enterprise tenant package required")
    tenant_service.create_tenant("local", "Local", "starter", 100, 10)
    manager = tenant_service._get_manager()
    store = manager._maop_tenant_store
    assert store is not None

    # A different worker writes directly through its own store connection.
    from maop.enterprise.tenant import Tenant, TenantQuota, TenantStatus

    other = Tenant(
        tenant_id="remote", name="Remote", status=TenantStatus.ACTIVE,
        plan="starter", quota=TenantQuota(),
    )
    TenantSqliteStore(store.path).save_tenant(other, None)
    assert manager.get_tenant("remote") is None

    monkeypatch.setenv("MAOP_TENANT_RELOAD_TTL_S", "30")
    monkeypatch.setattr(tenant_service, "_tenant_manager_refreshed_at", 0.0)
    assert tenant_service._get_manager().get_tenant("remote") is not None


def test_pg_backed_manager_is_not_given_sqlite_fallback() -> None:
    from maop.dashboard.services.tenant_sqlite import attach_sqlite_fallback

    class _PgManager:
        _pg = object()

    assert attach_sqlite_fallback(_PgManager()) is None
