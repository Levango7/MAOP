"""RBAC HTTP grant/revoke 必须把认证调用方角色传给 RBACManager 的升级守卫。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.dashboard.routers import rbac as rbac_router
from maop.dashboard.services import rbac_service


def _client(monkeypatch: pytest.MonkeyPatch, manager: Any) -> TestClient:
    monkeypatch.setattr(rbac_router, "has_feature", lambda *a, **k: True)
    monkeypatch.setattr(rbac_router, "require_admin", lambda request: None)
    monkeypatch.setattr(rbac_service, "_rbac_manager", manager)
    app = FastAPI()

    @app.middleware("http")
    async def _inject(request: Any, call_next: Any) -> Any:
        raw = request.headers.get("X-Test-Roles", "")
        request.state.auth_roles = [r for r in raw.split(",") if r]
        request.state.auth_identity = request.headers.get("X-Test-Identity", "")
        request.state.tenant_id = request.headers.get("X-Test-Tenant", "")
        return await call_next(request)

    app.include_router(rbac_router.router)
    return TestClient(app)


class _Mgr:
    def __init__(self, Role: Any) -> None:
        self.Role = Role
        self.calls: list[dict[str, Any]] = []

    def grant_role(
        self, user_id: str, role: Any, *, granted_by: str = "", tenant_id: str = "",
        _caller_roles: frozenset[Any] | None = None,
    ) -> Any:
        self.calls.append({
            "user_id": user_id, "role": role, "granted_by": granted_by,
            "tenant_id": tenant_id, "caller_roles": _caller_roles,
        })
        if role in (self.Role.ADMIN, self.Role.SUPERADMIN) and (
            _caller_roles is None or self.Role.SUPERADMIN not in _caller_roles
        ):
            raise PermissionError("caller lacks SUPERADMIN privilege")
        return SimpleNamespace(model_dump=lambda: {
            "user_id": user_id, "role": role.value, "tenant_id": tenant_id,
            "granted_by": granted_by, "granted_at": 1.0, "expires_at": None,
        })

    def revoke_role(self, user_id: str, role: Any, tenant_id: str = "", *,
                    _caller_roles: frozenset[Any] | None = None) -> bool:
        self.calls.append({
            "user_id": user_id, "role": role, "tenant_id": tenant_id,
            "caller_roles": _caller_roles, "revoke": True,
        })
        return True


def test_admin_cannot_grant_admin_without_superadmin_caller_role(monkeypatch) -> None:
    eb = pytest.importorskip("maop.enterprise.rbac")
    mgr = _Mgr(eb.Role)
    client = _client(monkeypatch, mgr)
    resp = client.post(
        "/api/rbac/grant",
        json={"user_id": "new-admin", "role": "admin", "granted_by": "spoofed"},
        headers={"X-Test-Roles": "admin", "X-Test-Identity": "alice"},
    )
    assert resp.status_code == 403
    assert mgr.calls[0]["caller_roles"] == frozenset({eb.Role.ADMIN})
    assert mgr.calls[0]["granted_by"] == "alice"


def test_superadmin_can_grant_admin_via_http(monkeypatch) -> None:
    eb = pytest.importorskip("maop.enterprise.rbac")
    mgr = _Mgr(eb.Role)
    client = _client(monkeypatch, mgr)
    resp = client.post(
        "/api/rbac/grant",
        json={"user_id": "new-admin", "role": "admin"},
        headers={"X-Test-Roles": "superadmin", "X-Test-Identity": "root"},
    )
    assert resp.status_code == 200, resp.text
    assert mgr.calls[0]["caller_roles"] == frozenset({eb.Role.SUPERADMIN})
    assert mgr.calls[0]["granted_by"] == "root"
    assert resp.json()["grant"]["role"] == "admin"


def test_superadmin_can_revoke_admin_via_http(monkeypatch) -> None:
    eb = pytest.importorskip("maop.enterprise.rbac")
    mgr = _Mgr(eb.Role)
    client = _client(monkeypatch, mgr)
    resp = client.post(
        "/api/rbac/revoke",
        json={"user_id": "old-admin", "role": "admin"},
        headers={"X-Test-Roles": "superadmin", "X-Test-Identity": "root"},
    )
    assert resp.status_code == 200, resp.text
    assert mgr.calls[0]["caller_roles"] == frozenset({eb.Role.SUPERADMIN})
    assert mgr.calls[0]["revoke"] is True
