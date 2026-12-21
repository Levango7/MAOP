"""RBAC grants are additive to credential roles (user-confirmed union)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from maop.core.security.middleware import AuthMiddleware
from maop.dashboard.services import rbac_service


def test_rbac_disabled_returns_base_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.config import edition

    monkeypatch.setattr(edition, "has_feature", lambda *a, **k: False)
    assert rbac_service.effective_roles_with_rbac("alice", "t1", ["read"]) == ["read"]


def test_rbac_grants_are_additive_and_deduped(monkeypatch: pytest.MonkeyPatch) -> None:
    from maop.config import edition

    seen: dict[str, Any] = {}

    class _Mgr:
        def user_roles(self, user_id: str, tenant_id: str) -> list[Any]:
            seen["args"] = (user_id, tenant_id)
            return [SimpleNamespace(value="read"), SimpleNamespace(value="admin")]

    monkeypatch.setattr(edition, "has_feature", lambda *a, **k: True)
    monkeypatch.setattr(rbac_service, "get_rbac_manager", lambda: _Mgr())
    merged = rbac_service.effective_roles_with_rbac("alice", "t1", ["read", "owner"])
    assert merged == ["read", "owner", "admin"]
    assert seen["args"] == ("alice", "t1")


def test_middleware_merges_grants_for_bearer_session(monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()

    @app.get("/api/whoami")
    async def whoami(request: Request) -> dict[str, Any]:
        return {"roles": request.state.auth_roles, "identity": request.state.auth_identity}

    app.add_middleware(AuthMiddleware, enabled=True, public_paths=["/api/health"])
    app.state.jwt_auth = SimpleNamespace(
        validate_token=lambda token: SimpleNamespace(
            authenticated=True, identity="alice", roles=["read"], error="", tenant_id="t1"
        )
    )

    def _merge(user_id: str, tenant_id: str, base_roles: list[str]) -> list[str]:
        assert (user_id, tenant_id) == ("alice", "t1")
        return [*base_roles, "admin"]

    monkeypatch.setattr(rbac_service, "effective_roles_with_rbac", _merge)
    resp = TestClient(app).get("/api/whoami", headers={"Authorization": "Bearer tok"})
    assert resp.status_code == 200
    assert resp.json() == {"roles": ["read", "admin"], "identity": "alice"}
