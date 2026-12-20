"""Enterprise tenant lifecycle + quota hooks on governance endpoints."""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.dashboard.services import tenant_service


class _StubManager:
    def __init__(self, tenants: dict[str, Any]) -> None:
        self._tenants = tenants

    def list_tenants(self) -> list[Any]:
        return list(self._tenants)

    def get_tenant(self, tenant_id: str) -> Any:
        status = self._tenants.get(tenant_id)
        return None if status is None else SimpleNamespace(
            tenant_id=tenant_id, status=SimpleNamespace(value=status)
        )


def test_enterprise_mode_requires_a_tenant_id(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.config import edition

    monkeypatch.setattr(edition, "has_feature", lambda flag: True)
    assert tenant_service.execution_block_reason("") == (
        "tenant_id is required when tenant isolation is enabled"
    )


def test_enterprise_empty_registry_is_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.config import edition

    monkeypatch.setattr(edition, "has_feature", lambda flag: True)
    monkeypatch.setattr(tenant_service, "try_get_manager", lambda: _StubManager({}))
    assert tenant_service.execution_block_reason("acme") == "tenant registry is empty"


def test_ttl_reload_replaces_cached_tenant_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeManager:
        _pg = object()
        _lock = threading.RLock()

        def __init__(self) -> None:
            self.load_calls = 0
            self._tenants = {"old": object()}
            self._usage = {"old": object()}

        def _load_from_pg(self) -> None:
            self.load_calls += 1
            self._tenants["new"] = object()

    manager = _FakeManager()
    monkeypatch.setattr(tenant_service, "_tenant_manager", manager)
    monkeypatch.setattr(tenant_service, "_tenant_manager_refreshed_at", 0.0)
    monkeypatch.setenv("MAOP_TENANT_RELOAD_TTL_S", "30")
    assert tenant_service._get_manager() is manager
    assert manager.load_calls == 1
    assert set(manager._tenants) == {"new"}
    assert tenant_service._get_manager() is manager
    assert manager.load_calls == 1


def test_quota_middleware_covers_engine_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("maop.enterprise.quota_middleware")
    from maop.enterprise import quota_middleware

    from maop.dashboard import _middleware_stack

    monkeypatch.setattr(quota_middleware, "has_feature", lambda *a, **k: True)
    consumes: list[tuple[str, str, int]] = []

    class _QuotaManager:
        def consume(self, tenant_id: str, resource: str, amount: int = 1) -> Any:
            consumes.append((tenant_id, resource, amount))
            return SimpleNamespace(allowed=True, warning="", alert_id="")

    app = FastAPI()

    @app.post("/api/engine/delegate")
    async def _delegate() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/engine/delegations")
    async def _delegations() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(
        quota_middleware.QuotaMiddleware,
        quota_manager=_QuotaManager(),
        path_patterns=_middleware_stack._quota_path_patterns(),
    )

    @app.middleware("http")
    async def _tenant_state(request: Any, call_next: Any) -> Any:
        request.state.tenant_id = "tenant-a"
        return await call_next(request)

    client = TestClient(app)
    assert client.post("/api/engine/delegate").status_code == 200
    assert consumes == [("tenant-a", "api_calls", 1)]
    # Reads are not quota-consumed; only writes go through the middleware gate.
    assert client.get("/api/engine/delegations").status_code == 200
    assert consumes == [("tenant-a", "api_calls", 1)]
