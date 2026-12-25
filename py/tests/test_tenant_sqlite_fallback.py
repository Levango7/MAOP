"""SQLite fallback for TenantManager keeps lifecycle state across workers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("maop.enterprise.tenant", reason="enterprise tenant package required")

from maop.dashboard.services import tenant_service
from maop.dashboard.services.tenant_sqlite import TenantSqliteStore

_REPO_PY = Path(__file__).resolve().parents[1]
_WORKER = Path(__file__).with_name("_tenant_sqlite_worker.py")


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


def _run_workers(tmp_path: Path, mode: str, count: int = 4) -> list[str]:
    """Run independent interpreters at a common barrier against one data dir."""
    env = os.environ.copy()
    pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(_REPO_PY) + (os.pathsep + pythonpath if pythonpath else "")
    env["MAOP_DATA_DIR"] = str(tmp_path)
    env["MAOP_DB_PER_MODULE"] = "0"
    env["PYTEST_CURRENT_TEST"] = "tenant-sqlite-cross-process"
    env.pop("MAOP_STORAGE_BACKEND", None)
    env.pop("MAOP_QUOTA_STORAGE_BACKEND", None)

    procs = [
        subprocess.Popen(
            [sys.executable, str(_WORKER), str(tmp_path), mode, str(worker)],
            cwd=str(_REPO_PY), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for worker in range(count)
    ]
    try:
        deadline = time.monotonic() + 120.0
        while not all((tmp_path / f"ready-{i}").exists() for i in range(count)):
            for i, proc in enumerate(procs):
                if proc.poll() is not None:
                    out, err = proc.communicate(timeout=10)
                    raise AssertionError(
                        f"tenant worker {i} ({mode}) exited early rc={proc.returncode} "
                        f"stdout={out[-500:]} stderr={err[-1000:]}"
                    )
            if time.monotonic() >= deadline:
                raise AssertionError(f"tenant workers ({mode}) did not reach the barrier")
            time.sleep(0.01)
        (tmp_path / "go").write_text("1", encoding="utf-8")
        results = [proc.communicate(timeout=120) for proc in procs]
        for i, proc in enumerate(procs):
            assert proc.returncode == 0, (
                f"tenant worker {i} ({mode}) rc={proc.returncode} "
                f"stdout={results[i][0][-500:]} stderr={results[i][1][-1000:]}"
            )
        return [
            json.loads((tmp_path / f"outcome-{i}.json").read_text(encoding="utf-8"))
            for i in range(count)
        ]
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


def test_concurrent_first_open_initializes_store_for_every_worker(tmp_path: Path) -> None:
    """Fresh multi-worker start: SQLITE_BUSY from the WAL switch is transient."""
    outcomes = _run_workers(tmp_path, "init", count=4)
    assert outcomes == ["ok"] * 4


def test_concurrent_create_same_tenant_is_serialized_across_processes(tmp_path: Path) -> None:
    """Exactly one worker may create a tenant; the rest must see it as existing."""
    outcomes = _run_workers(tmp_path, "create", count=4)
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count("exists") == 3, outcomes

    manager = tenant_service._get_manager()
    assert manager.get_tenant("acme") is not None
    store = manager._maop_tenant_store
    assert store is not None
    assert [payload["tenant_id"] for payload, _usage in store.load_rows()] == ["acme"]


def test_write_failure_aborts_and_reloads_last_committed_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed durable write must not leave an unsaved mutation in memory."""
    import sqlite3

    tenant_service.create_tenant("acme", "Acme Corp", "starter", 100, 10)
    manager = tenant_service._get_manager()
    store = manager._maop_tenant_store
    assert store is not None
    status_before = manager.get_tenant("acme").status

    def _fail_save(*_args: object, **_kwargs: object) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(store, "save_tenant", _fail_save)
    with pytest.raises(sqlite3.OperationalError):
        tenant_service.suspend_tenant("acme")
    assert manager.get_tenant("acme").status == status_before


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
